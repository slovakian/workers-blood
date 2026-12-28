# Porting Contract (`cloudflare/workers-rs` -> `workers-blood`)

How changes from [`cloudflare/workers-rs`](https://github.com/cloudflare/workers-rs) translate into `workers-blood`. Module-to-module mapping and intentionally out-of-scope Rust features live in [`SPEC-CONFORMANCE.md`](../SPEC-CONFORMANCE.md); the pinned upstream watermark lives in [`UPSTREAM.json`](../UPSTREAM.json).

## Core Rule

**The upstream Rust source is the behavioral specification.** Read the actual diff and surrounding code in `.upstream/workers-rs` rather than porting from memory or commit titles.

- **Match runtime semantics**: preserve edge cases, option fields, default values, header/status handling, error variants, wire serialization shapes, and Cloudflare Workers JS binding calls.
- **Translate into Blood's layered architecture**: replace Rust-specific mechanisms (`wasm-bindgen`, `js-sys`/`web-sys`, proc macros, `SendWrapper`, Rust ecosystem adapters) with idiomatic, safe, capability-isolated Blood.
- **Keep sync commits faithful**: port the upstream behavior cleanly; keep unrelated refactors or speculative redesigns out of sync commits so diffs stay auditable.

## Vertical Slice Map

Most upstream feature or binding changes touch a predictable vertical slice across `workers-blood`. Walk every layer that applies:

1. **Pure SDK logic (`worker/<module>.blood`)**:
   - Port HTTP/routing/CORS/URL/form/crypto/binding types, builders, and methods.
   - Maintain `caps: []` and zero FFI imports (`bandage.toml` rejects any `worker -> worker_wasm` import).
2. **Wire protocol & in-memory simulator (`worker-sys/`)** *(when crossing the JS host boundary)*:
   - Allocate opcodes in the matching range in [`worker-sys/op.blood`](../worker-sys/op.blood) (`100..` console, `200..` env/ctx/time, `300..` fetch/RPC, `400..` KV, `500..` R2, `600..` D1, `700..` DO/SQLite/WS, `800..` Queues, `900..` Cache, `1000..` WS/Sockets/Containers, `1100..` platform/observability).
   - Add or extend `@derive(std.Json)` wire DTOs in [`worker-sys/wire.blood`](../worker-sys/wire.blood) with backwards-compatible defaults where optional fields are added.
   - Implement matching deterministic simulation in [`worker-sys/memory.blood`](../worker-sys/memory.blood) / [`worker-sys/memory_storage.blood`](../worker-sys/memory_storage.blood) so native `blood test` exercises the new behavior without JS.
3. **JS runtime bridge & entrypoints (`worker-build/` + `worker/entry.blood`)** *(when adding/changing host ops or Worker event kinds)*:
   - Implement the real `workerd` / Workers runtime call for each new or changed opcode in [`worker-build/js_runtime.blood`](../worker-build/js_runtime.blood).
   - Update [`worker/entry.blood`](../worker/entry.blood) and [`worker-build/shim.blood`](../worker-build/shim.blood) when upstream adds a new Worker entrypoint or event dispatch shape.
   - Keep [`worker-wasm/bridge.blood`](../worker-wasm/bridge.blood) unchanged unless the low-level `wb_*` Wasm ABI itself changes.
4. **Codegen & build tooling (`worker-codegen/`, `worker-build/`)** *(when upstream changes WIT parsing, RPC emission, `producers` metadata, or Wasm export scanning)*:
   - Port WIT grammar/RPC updates in [`worker-codegen/wit.blood`](../worker-codegen/wit.blood) and verify `examples/rpc/calculator_rpc.blood` stays reproducible via `worker-build codegen`.
   - Port Wasm section/metadata updates in [`worker-build/producers.blood`](../worker-build/producers.blood) or [`worker-build/wasm_util.blood`](../worker-build/wasm_util.blood).
5. **Tests at every layer**:
   - Port upstream unit/regression cases into `worker/core_tests.blood`, `worker/bindings_tests.blood`, `worker-sys/sys_tests.blood`, `worker-codegen/wit_tests.blood`, or `worker-build/build_tests.blood`.
   - Extend [`test/sandbox/main.blood`](../test/sandbox/main.blood) and [`test/e2e/worker.test.mjs`](../test/e2e/worker.test.mjs) whenever adding or modifying a wire opcode, JS runtime shim path, or entrypoint.
6. **Conformance ledger**:
   - Update [`SPEC-CONFORMANCE.md`](../SPEC-CONFORMANCE.md) with new modules, methods, test coverage, or out-of-scope decisions.

## Blood Invariants

Every ported change must satisfy these repo invariants:

- **Zero `unsafe`**, explicit `pub`/`priv` visibility, and Blood lexicon naming (`blood guide naming`).
- **Replay safety across async host ops**: because `worker-wasm` and `index_bg.js` replay Wasm handlers on `STATUS_SUSPEND`, code executing before an async `worker_sys.Host.call` must be deterministic and free of non-idempotent local side effects.
- **Capability isolation**: `worker_sys`, `worker`, and `worker_codegen` remain `caps: []` with zero FFI; `bandage.toml` complexity stays `<= 25` and duplication stays under threshold.
- **Idiomatic translation**:
  - Rust `#[event(...)]` / `#[durable_object]` proc macros -> typed `worker.dispatch_*` functions + `worker_wasm.run_export`.
  - Rust `Result<T, worker::Error>` -> Blood `fails { worker.Error }` (converting `worker_sys.HostError` cleanly, preserving `.Suspended`).
  - Rust `Option<T>` / builder methods -> Blood `Option<T>` and fluent builder structs.
  - Rust `js_sys` / `web_sys` bindings -> JSON wire DTOs over `worker_sys.call_json` + JS execution in `worker-build/js_runtime.blood`.

## Commit Provenance

Keep one focused commit per upstream commit (or cohesive vertical slice when an upstream PR splits tightly coupled commits). End every ported commit message with git trailers:

```text
feat(kv): add cacheTtl validation for KV list requests

Upstream-Commit: <40-char-upstream-sha>
Upstream-PR: #<number>
```

Include `Upstream-PR:` when the upstream commit references a PR number. When a single local commit ports multiple tightly coupled upstream commits, include one `Upstream-Commit:` trailer line per upstream commit.
