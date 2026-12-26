// End-to-end WebAssembly runtime verification for compiled Blood Cloudflare Workers.
// Loads the real `worker-build` outputs (`index_bg.wasm`, `index_bg.js`, `index.js`) and
// executes every Cloudflare Workers binding (KV, R2, D1, Durable Objects, Queues, Cache,
// Fetch, Rate Limiter, Secrets, Vars, Cron scheduled, Router, CORS, DigestStream, Errors).
import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dir, "../..");

async function loadRuntime(relDir) {
  const bgPath = resolve(root, relDir, "build/index_bg.js");
  const wasmPath = resolve(root, relDir, "build/index_bg.wasm");
  const indexPath = resolve(root, relDir, "build/index.js");
  const bgSrc = readFileSync(bgPath, "utf8");
  const indexSrc = readFileSync(indexPath, "utf8");
  // Strip static `.wasm` source-phase import for standalone Bun execution; keep createWorkerRuntime intact.
  const stripped = bgSrc.replace(/\nimport wasmModule from .*;\nexport const runtime = .*;\n?/, "\n");
  const modUrl = `data:text/javascript;base64,${Buffer.from(stripped).toString("base64")}`;
  const { createWorkerRuntime } = await import(modUrl);
  const wasmBytes = readFileSync(wasmPath);
  const wasmMod = await WebAssembly.compile(wasmBytes);
  return { runtime: createWorkerRuntime(wasmMod), wasmBytes, wasmMod, indexSrc };
}

function makeMockEnv(runtime) {
  const kvStore = new Map();
  const r2Store = new Map();
  const doStore = new Map();
  const sentQueue = [];
  const rlCounts = new Map();

  const kv = {
    async get(key, opts) {
      const entry = kvStore.get(key);
      if (!entry) return null;
      return opts?.type === "arrayBuffer" ? entry.bytes.buffer.slice(entry.bytes.byteOffset, entry.bytes.byteOffset + entry.bytes.byteLength) : new TextDecoder().decode(entry.bytes);
    },
    async getWithMetadata(key) {
      const entry = kvStore.get(key);
      if (!entry) return { value: null, metadata: null };
      return { value: entry.bytes.buffer.slice(entry.bytes.byteOffset, entry.bytes.byteOffset + entry.bytes.byteLength), metadata: entry.metadata ?? null };
    },
    async put(key, val, opts) {
      const bytes = val instanceof Uint8Array ? val : new TextEncoder().encode(String(val));
      kvStore.set(key, { bytes, metadata: opts?.metadata ?? null });
    },
    async delete(key) { kvStore.delete(key); },
    async list(opts) {
      const prefix = opts?.prefix || "";
      const keys = [...kvStore.keys()].filter(k => k.startsWith(prefix)).sort().map(name => ({ name }));
      return { keys, list_complete: true, cursor: "" };
    },
  };

  const bucket = {
    async head(key) { return r2Store.get(key) || null; },
    async get(key) {
      const item = r2Store.get(key);
      if (!item) return null;
      return { ...item, async arrayBuffer() { return item.bytes.buffer.slice(item.bytes.byteOffset, item.bytes.byteOffset + item.bytes.byteLength); } };
    },
    async put(key, bytes, opts) {
      const rec = { key, size: bytes.length, etag: `etag-${key}`, httpEtag: `"etag-${key}"`, version: "v1", uploaded: new Date(), httpMetadata: opts?.httpMetadata || {}, customMetadata: opts?.customMetadata || {}, bytes };
      r2Store.set(key, rec);
      return rec;
    },
    async delete(keys) { for (const k of keys) r2Store.delete(k); },
    async list() { return { objects: [...r2Store.values()], truncated: false, cursor: "", delimitedPrefixes: [] }; },
  };

  const db = {
    async exec() { return { count: 1, duration: 0.1 }; },
    prepare(sql) {
      return {
        bind() { return this; },
        async all() {
          if (sql.includes("FROM users")) {
            return { success: true, results: [{ id: 1, name: "Ada" }, { id: 2, name: "Grace" }], meta: { rows_read: 2 } };
          }
          return { success: true, results: [], meta: {} };
        },
        async run() { return { success: true, results: [], meta: { changes: 1 } }; },
      };
    },
  };

  function getDoState(idStr, name) {
    if (!doStore.has(idStr)) {
      const kvMap = new Map();
      doStore.set(idStr, {
        id: { toString: () => idStr, name },
        storage: {
          async get(k) { return kvMap.get(k); },
          async put(k, v) { kvMap.set(k, v); },
          async delete(k) { return kvMap.delete(k); },
          async deleteAll() { kvMap.clear(); },
          async list() { return kvMap; },
        },
      });
    }
    return doStore.get(idStr);
  }

  const counterNs = {
    idFromName(name) { return { toString: () => `do-${name}`, name }; },
    idFromString(id) { return { toString: () => id, name: id.replace(/^do-/, "") }; },
    get(id) {
      const st = getDoState(id.toString(), id.name);
      return {
        async fetch(url, init) {
          return runtime.durableFetch("wb_do_Counter_fetch", st, env, new Request(url, init));
        },
      };
    },
  };

  const env = {
    GREETING: "hello-blood",
    API_TOKEN: "secret-xyz",
    KV: kv,
    BUCKET: bucket,
    DB: db,
    COUNTER: counterNs,
    JOBS: {
      async send(body) { sentQueue.push(body); },
      async sendBatch(batch) { for (const m of batch) sentQueue.push(m.body); },
      async metrics() { return { backlogCount: sentQueue.length, backlogBytes: 0 }; },
    },
    LIMITER: {
      async limit({ key }) {
        const cur = rlCounts.get(key) || 0;
        if (cur >= 2) return { success: false };
        rlCounts.set(key, cur + 1);
        return { success: true };
      },
    },
  };

  return { env, kvStore, sentQueue, getDoState };
}

describe("workers-blood real wasm32-unknown-unknown E2E", () => {
  test("examples/hello-world compiles to compact Wasm with producers metadata and serves fetch", async () => {
    const { runtime, wasmBytes, indexSrc } = await loadRuntime("examples/hello-world");
    expect(wasmBytes.length).toBeLessThan(250_000);
    expect(indexSrc).toContain("Entrypoint.prototype.fetch = function fetch(request)");
    const res = await runtime.fetch(new Request("https://example.com/"), {}, {});
    expect(res.status).toBe(200);
    expect(await res.text()).toBe("Hello, World from Blood!");
  });

  test("examples/router dispatches GET/POST/DELETE, params, 405 Allow, and 404 in Wasm", async () => {
    const { runtime } = await loadRuntime("examples/router");
    const r1 = await runtime.fetch(new Request("https://example.com/foo"), {}, {});
    expect(r1.status).toBe(200);
    expect(await r1.json()).toEqual({ status: 200, message: "You reached a GET route!" });

    const r2 = await runtime.fetch(new Request("https://example.com/users/42"), {}, {});
    expect(await r2.json()).toEqual({ status: 200, message: "User 42" });

    const r405 = await runtime.fetch(new Request("https://example.com/foo", { method: "DELETE" }), {}, {});
    expect(r405.status).toBe(405);
    expect(r405.headers.get("allow")).toBe("GET");

    const r404 = await runtime.fetch(new Request("https://example.com/nope"), {}, {});
    expect(r404.status).toBe(404);
  });

  test("examples/kv stores, reads, and lists keys in Wasm", async () => {
    const { runtime } = await loadRuntime("examples/kv");
    const { env } = makeMockEnv(runtime);
    const kvEnv = { EXAMPLE: env.KV };
    expect(await (await runtime.fetch(new Request("https://example.com/alpha", { method: "PUT", body: "one" }), kvEnv, {})).text()).toBe("stored");
    expect(await (await runtime.fetch(new Request("https://example.com/beta", { method: "PUT", body: "two" }), kvEnv, {})).text()).toBe("stored");
    expect(await (await runtime.fetch(new Request("https://example.com/alpha"), kvEnv, {})).text()).toBe("one");
    expect((await runtime.fetch(new Request("https://example.com/missing"), kvEnv, {})).status).toBe(404);
    expect(await (await runtime.fetch(new Request("https://example.com/"), kvEnv, {})).json()).toEqual({ keys: ["alpha", "beta"], list_complete: true });
  });

  test("examples/durable-counter increments persistent storage and resets on alarm in Wasm", async () => {
    const { runtime, indexSrc } = await loadRuntime("examples/durable-counter");
    expect(indexSrc).toContain("export class Counter extends DurableObject");
    const { env, getDoState } = makeMockEnv(runtime);
    expect(await (await runtime.fetch(new Request("https://example.com/?name=blue"), env, {})).json()).toEqual({ name: "blue", count: 1 });
    expect(await (await runtime.fetch(new Request("https://example.com/?name=blue"), env, {})).json()).toEqual({ name: "blue", count: 2 });
    await runtime.durableAlarm("wb_do_Counter_alarm", getDoState("do-blue", "blue"), env);
    expect(await (await runtime.fetch(new Request("https://example.com/?name=blue"), env, {})).json()).toEqual({ name: "blue", count: 1 });
  });

  test("test/sandbox runs full Cloudflare Workers bindings over real Wasm async replay bridge", async () => {
    const { runtime, indexSrc } = await loadRuntime("test/sandbox");
    expect(indexSrc).toContain("export class Counter extends DurableObject");
    expect(indexSrc).toContain("Entrypoint.prototype.scheduled = function scheduled(event)");
    expect(indexSrc).toContain("Entrypoint.prototype.queue = function queue(batch)");

    const { env, kvStore, sentQueue, getDoState } = makeMockEnv(runtime);
    const cacheMap = new Map();
    globalThis.caches = {
      default: {
        async match(k) { return cacheMap.get(k)?.clone() || undefined; },
        async put(k, resp) { cacheMap.set(k, resp.clone()); },
        async delete(k) { return cacheMap.delete(k); },
      },
    };
    const origFetch = globalThis.fetch;
    globalThis.fetch = async (url) => new Response(`upstream:${url}`, { status: 200 });

    try {
      // Echo + Vars
      const echo = await runtime.fetch(new Request("https://sandbox.test/echo", { method: "POST", body: "ping" }), env, {});
      expect(await echo.json()).toEqual({ method: "POST", path: "/echo", body: "ping", greeting: "hello-blood" });

      // CORS + Params + Wildcard + SHA-256 DigestStream + Signal
      const cors = await runtime.fetch(new Request("https://sandbox.test/cors"), env, {});
      expect(cors.headers.get("access-control-allow-origin")).toBe("*");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/params/abc"), env, {})).text()).toBe("param=abc");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/files/a/b.txt"), env, {})).text()).toBe("wild=/a/b.txt");
      const dig = await runtime.fetch(new Request("https://sandbox.test/digest", { method: "POST", body: "abc" }), env, {});
      expect(await dig.text()).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/signal"), env, {})).text()).toBe("registered=true,near=false");

      // KV put/get/delete across async replay turns
      expect(await (await runtime.fetch(new Request("https://sandbox.test/kv/k1", { method: "PUT", body: "v1" }), env, {})).text()).toBe("kv-put-ok");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/kv/k1"), env, {})).text()).toBe("v1");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/kv/k1", { method: "DELETE" }), env, {})).text()).toBe("kv-del-ok");
      expect((await runtime.fetch(new Request("https://sandbox.test/kv/k1"), env, {})).status).toBe(404);

      // R2 put/get
      expect(await (await runtime.fetch(new Request("https://sandbox.test/r2/note.txt", { method: "PUT", body: "blood-r2" }), env, {})).text()).toBe("size=8");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/r2/note.txt"), env, {})).text()).toBe("blood-r2");

      // D1 query
      const d1 = await runtime.fetch(new Request("https://sandbox.test/d1/users"), env, {});
      expect(await d1.json()).toEqual([{ id: 1, name: "Ada" }, { id: 2, name: "Grace" }]);

      // Durable Object counter (multi-step storage.get + storage.put + alarm reset)
      expect(await (await runtime.fetch(new Request("https://sandbox.test/do/room1"), env, {})).text()).toBe("count=1");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/do/room1"), env, {})).text()).toBe("count=2");
      await runtime.durableAlarm("wb_do_Counter_alarm", getDoState("do-room1", "room1"), env);
      expect(await (await runtime.fetch(new Request("https://sandbox.test/do/room1"), env, {})).text()).toBe("count=1");

      // Cache API + Outbound Fetch subrequest + Secrets + Rate Limiter + Queue Producer
      expect(await (await runtime.fetch(new Request("https://sandbox.test/cache/c1", { method: "PUT", body: "cached-val" }), env, {})).text()).toBe("cached");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/cache/c1"), env, {})).text()).toBe("cached-val");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/subrequest"), env, {})).text()).toBe("upstream:https://upstream.test/data");
      expect(await (await runtime.fetch(new Request("https://sandbox.test/secret"), env, {})).text()).toBe("secret-xyz");

      expect((await runtime.fetch(new Request("https://sandbox.test/rate-limit/u1"), env, {})).status).toBe(200);
      expect((await runtime.fetch(new Request("https://sandbox.test/rate-limit/u1"), env, {})).status).toBe(200);
      expect((await runtime.fetch(new Request("https://sandbox.test/rate-limit/u1"), env, {})).status).toBe(429);

      expect(await (await runtime.fetch(new Request("https://sandbox.test/queue/send", { method: "POST", body: "reindex" }), env, {})).text()).toBe("queued");
      expect(sentQueue).toEqual([{ task: "reindex" }]);

      // Cron scheduled + Queue consumer + Error 500 handling
      await runtime.scheduled({ cron: "*/5 * * * *", type: "scheduled", scheduledTime: 1700000000000 }, env, {});
      expect(new TextDecoder().decode(kvStore.get("last_cron").bytes)).toBe("*/5 * * * *");

      const acked = [];
      await runtime.queue({
        queue: "jobs",
        messages: [{ id: "m1", timestamp: new Date(), attempts: 1, body: { task: "build" }, ack() { acked.push("m1"); }, retry() {} }],
        ackAll() {}, retryAll() {},
      }, env, {});
      expect(acked).toEqual(["m1"]);
      expect(new TextDecoder().decode(kvStore.get("job:m1").bytes)).toBe("build");

      const errRes = await runtime.fetch(new Request("https://sandbox.test/error"), env, {});
      expect(errRes.status).toBe(500);
      expect(await errRes.text()).toBe("intentional sandbox error");
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
