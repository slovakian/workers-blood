# Spec Conformance Matrix (`workers-rs` -> `workers-blood`)

Baseline reference: [`cloudflare/workers-rs`](https://github.com/cloudflare/workers-rs) commit `9ccf53969bf3a1724705e8a6f0a879a18440f9a9` (tracked in [`UPSTREAM.json`](UPSTREAM.json)).

## Status Legend

- **Implemented**: Feature-complete Blood port verified by native `blood test` (`Host.Memory`), real Wasm E2E (`test/e2e/worker.test.mjs`), and/or `blood-anything` differential checks.
- **Idiomatic Blood Replacement**: Rust-specific mechanism replaced by a native Blood design with equivalent Worker capabilities.
- **Out of Scope (Rust-only)**: Rust-ecosystem-only crate or target that does not apply to freestanding Blood Wasm.

## Workspace Crates

| `workers-rs` Crate | `workers-blood` Package | Status | Notes |
|---|---|---|---|
| `worker-sys` | [`worker-sys`](worker-sys/) + [`worker-wasm`](worker-wasm/) | Implemented | Split into pure `caps: []` wire/simulator package (`worker-sys`) and isolated Wasm FFI leaf (`worker-wasm`) so native `blood test` works without Wasm linker flags. |
| `worker` | [`worker`](worker/) | Implemented | Full HTTP, routing, streams/crypto, and Cloudflare Workers bindings with zero FFI (`caps: []`). |
| `worker-macros` | [`worker/entry.blood`](worker/entry.blood) + [`worker-wasm/bridge.blood`](worker-wasm/bridge.blood) | Idiomatic Blood Replacement | Typed dispatchers (`dispatch_fetch`, `dispatch_scheduled`, `dispatch_queue`, `dispatch_email`, `dispatch_connect_tcp`, `dispatch_connect_udp`, `dispatch_durable_*`) + `worker_wasm.run_export`. |
| `worker-codegen` | [`worker-codegen`](worker-codegen/) | Implemented | Pure Blood WIT lexer/parser with line/col diagnostics and Blood Workers RPC client code generator (`Fetcher` & `Stub`). |
| `worker-build` | [`worker-build`](worker-build/) | Implemented | Native Blood CLI compiling `wasm32-unknown-unknown`, merging Wasm `producers` custom section, parsing Export Section 7, and emitting `index.js`, `index_bg.js`, `worker/shim.mjs`, `package.json`. |

## Core `worker` Modules

| `workers-rs` Module | `workers-blood` File | Native Tests | Wasm E2E | Differential (`blood-anything`) | Status |
|---|---|---|---|---|---|
| `error.rs` | [`worker/error.blood`](worker/error.blood) | Yes | Yes (500) | Yes | Implemented |
| `http.rs` (`Method`, incl. `QUERY`) | [`worker/method.blood`](worker/method.blood) | Yes | Yes | Yes (`router`, `cors_headers`) | Implemented |
| `headers.rs` | [`worker/headers.blood`](worker/headers.blood) | Yes | Yes | Yes (`cors_headers`) | Implemented |
| `cors.rs` | [`worker/cors.blood`](worker/cors.blood) | Yes | Yes | Yes (`cors_headers`, 100 fuzz) | Implemented |
| `url` helpers | [`worker/url.blood`](worker/url.blood) | Yes | Yes | Yes (`router`) | Implemented |
| `cf.rs` (`Cf`, `TlsClientAuth`, `CfProperties`) | [`worker/cf.blood`](worker/cf.blood) | Yes | Yes | — | Implemented |
| `abort.rs` (`AbortController`, `AbortSignal`) | [`worker/abort.blood`](worker/abort.blood) | Yes | — | — | Implemented |
| `formdata.rs` (urlencoded & RFC 7578 multipart) | [`worker/formdata.blood`](worker/formdata.blood) | Yes | — | — | Implemented |
| `request_init.rs` | [`worker/request_init.blood`](worker/request_init.blood) | Yes | Yes | — | Implemented |
| `request.rs` | [`worker/request.blood`](worker/request.blood) | Yes | Yes | Yes (`router`) | Implemented |
| `response.rs` | [`worker/response.blood`](worker/response.blood) | Yes | Yes | Yes (`cors_headers`) | Implemented |
| `router.rs` | [`worker/router.blood`](worker/router.blood) | Yes | Yes | Yes (`router`, 100 fuzz) | Implemented |
| `env.rs` (`Env`, `Var`, `Secret`, `ObjectVar`) | [`worker/env.blood`](worker/env.blood) | Yes | Yes | — | Implemented |
| `context.rs` (`Context`, `ScheduleContext`, `props`) | [`worker/context.blood`](worker/context.blood) | Yes | Yes | — | Implemented |
| `console_*`, `date.rs`, `delay.rs`, `signal.rs`, `version.rs`, `abort_isolate` | [`worker/runtime_utils.blood`](worker/runtime_utils.blood) | Yes | Yes | — | Implemented |
| `streams.rs` (`ByteStream`, `FixedLengthStream`), `crypto.rs` (`DigestStream`) | [`worker/streams_crypto.blood`](worker/streams_crypto.blood) | Yes | Yes (SHA-256) | — | Implemented |

## Cloudflare Bindings

| `workers-rs` Binding | `workers-blood` File | Native Tests (`Host.Memory`) | Wasm E2E (`test/sandbox`) | Status |
|---|---|---|---|---|
| Workers KV (`KvStore`, metadata, bulk get, list) | [`worker/kv.blood`](worker/kv.blood) | Yes | Yes (`examples/kv`, `test/sandbox`) | Implemented |
| R2 Object Storage (`Bucket`, ranges, conditionals, list delimiter, multipart) | [`worker/r2.blood`](worker/r2.blood) | Yes | Yes (`test/sandbox`) | Implemented |
| D1 SQL (`D1Database`, sessions, bookmarks, batch, raw, dump) | [`worker/d1.blood`](worker/d1.blood) | Yes | Yes (`test/sandbox`) | Implemented |
| Durable Objects (`ObjectNamespace`, `Stub`, `Storage`, alarms, SQLite `±(2^53-1)` safe-int bounds, hibernatable WebSockets) | [`worker/durable.blood`](worker/durable.blood) | Yes | Yes (`examples/durable-counter`, `test/sandbox`) | Implemented |
| Queues (`Queue`, `MessageBatch`, `RawMessage`, `QueueMetrics`, ack/retry) | [`worker/queue.blood`](worker/queue.blood) | Yes | Yes (`test/sandbox`) | Implemented |
| Cache API (`Cache.default`, `Cache.open`) | [`worker/cache_fetch.blood`](worker/cache_fetch.blood) | Yes | Yes (`test/sandbox`) | Implemented |
| Outbound `Fetch`, Service/Assets `Fetcher`, `DynamicDispatcher` | [`worker/cache_fetch.blood`](worker/cache_fetch.blood) | Yes | Yes (`test/sandbox`) | Implemented |
| WebSockets (`WebSocketPair`, `WebSocket`, attachments) | [`worker/net_bindings.blood`](worker/net_bindings.blood) | Yes | — (wire op implemented in `index_bg.js`) | Implemented |
| TCP & UDP Sockets (`Socket`, `UdpSocket`, `ConnectionBuilder`, `startTls`) | [`worker/net_bindings.blood`](worker/net_bindings.blood) | Yes | — (wire op implemented in `index_bg.js`) | Implemented |
| Cloudflare Containers (`Container`) & `Hyperdrive` | [`worker/net_bindings.blood`](worker/net_bindings.blood) | Yes | — (wire op implemented in `index_bg.js`) | Implemented |
| Cron `ScheduledEvent`, Email (`SendEmail`, `ForwardableEmailMessage`) | [`worker/platform_bindings.blood`](worker/platform_bindings.blood) | Yes | Yes (Cron `scheduled`) | Implemented |
| Workers AI (`Ai`), Analytics Engine, Rate Limiter, Secrets Store, Spans | [`worker/platform_bindings.blood`](worker/platform_bindings.blood) | Yes | Yes (Rate Limiter) | Implemented |

## Tooling & Codegen

| `workers-rs` Component | `workers-blood` File | Verification | Status |
|---|---|---|---|
| `worker-build/src/producers.rs` | [`worker-build/producers.blood`](worker-build/producers.blood) | Unit tests + `blood-anything` byte-for-byte differential (5 cases + 100 fuzz + 11 unseen gate) | Implemented |
| `worker-build/src/wasm_util.rs` | [`worker-build/wasm_util.blood`](worker-build/wasm_util.blood) | Unit tests + real `.wasm` export inspection | Implemented |
| `worker-build` JS shim generator (`index.js`, `index_bg.js`, `worker/shim.mjs`) | [`worker-build/js_runtime.blood`](worker-build/js_runtime.blood), [`worker-build/shim.blood`](worker-build/shim.blood) | Unit tests + 5 compiled Wasm Workers executed in Bun | Implemented |
| `worker-codegen/src/wit.rs` | [`worker-codegen/wit.blood`](worker-codegen/wit.blood) | Unit tests + generated `examples/rpc/calculator_rpc.blood` compiled & tested + `blood-anything` differential (5 cases + 100 fuzz + 11 unseen gate) | Implemented |

## Intentionally Out of Scope (Rust-only)

| `workers-rs` Feature | Reason |
|---|---|
| `wasm-bindgen` / `js-sys` / `web-sys` FFI re-exports | Rust/JS interop crates; Blood uses `worker_sys.Host` + `worker_wasm.WasmBridge`. |
| `axum` / `tower-service` / `http` crate feature flags (`--features http,axum`) | Rust ecosystem crates; `workers-blood` provides typed `worker.Router<R, D>`. |
| `wasm32-unknown-emscripten` build mode in `worker-build` | Emscripten C/Rust toolchain target; Blood compiles directly to freestanding `wasm32-unknown-unknown`. |
| `sqlx` / `postgres` Rust driver integrations | Rust crate adapters; Blood Workers use `Hyperdrive` connection metadata or `Socket` directly. |
| `send.rs` (`SendWrapper` / `SendFuture`) | Rust `Send`/`Sync` single-threaded Wasm workaround; not needed in Blood's ownership model. |
