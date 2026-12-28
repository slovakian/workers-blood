# Upstream Triage Rubric (`cloudflare/workers-rs`)

Use this rubric during Step 2 of `upstream-sync` to classify every commit in `<pinned>..<target>`. Pair it with [`SPEC-CONFORMANCE.md`](../../../../SPEC-CONFORMANCE.md) for the authoritative module mapping and out-of-scope list.

## Classification Buckets

| Bucket | Criteria | Action |
|---|---|---|
| `PORT` | Adds or fixes Cloudflare Workers runtime bindings, HTTP/Router/CORS/URL/FormData/Streams/Crypto semantics, wire options, error variants, WIT parsing/RPC codegen, Wasm `producers`/export tooling, ESM shim fixes, or edge-case tests relevant to Blood Workers. | Implement vertical slice in Step 4 with `Upstream-Commit:` trailer. |
| `SKIP` | Strictly Rust-ecosystem, Rust-toolchain, or out-of-scope changes with zero runtime/API impact on Blood Workers. | Record count & brief rationale in triage report; advance watermark past it. |
| `DEFER` | Real Cloudflare Workers capability that needs a design decision, introduces a major new runtime/wire paradigm, breaks public Blood API compatibility, or is blocked on Blood language/stdlib support. | Record in `UPSTREAM.json` via `upstream.py defer` so future syncs resurface it. |
| `ALREADY-PORTED` | Already tracked in `UPSTREAM.json` `ported_ahead` or present in `git log --grep="Upstream-Commit:"`. | Verify no follow-up delta was missed; count as accounted for when advancing watermark. |

## Path & Topic Heuristics (Verify in Diff)

Inspect the actual diff whenever a commit touches any code crate — titles regularly understate scope.

### Usually `PORT`

- **`worker/src/`** (HTTP, `headers.rs`, `cors.rs`, `router.rs`, `request.rs`, `response.rs`, `formdata.rs`, `cf.rs`, `abort.rs`, `kv/`, `r2/`, `d1/`, `durable.rs`, `queue.rs`, `cache.rs`, `fetch.rs`, `ws.rs`, `socket.rs`, `container.rs`, `hyperdrive.rs`, `email.rs`, `ai.rs`, `analytics_engine.rs`, `rate_limit.rs`, `secret_store.rs`, `observability/`, `signal.rs`, `streams.rs`, `crypto.rs`):
  Check for new options, new methods, bug fixes, status/header edge cases, and serialization fixes.
- **`worker-sys/src/`**:
  Rust `wasm_bindgen` extern definitions mirror Cloudflare `workerd` JS APIs. When upstream adds a new JS method, option field, or binding class here, port the corresponding wire opcode/DTO in `worker-sys/` and JS call in `worker-build/js_runtime.blood`.
- **`worker-codegen/src/`**:
  WIT lexer/parser/AST/RPC client emission fixes and new WIT type/method mappings -> `worker-codegen/wit.blood`.
- **`worker-build/src/producers.rs`, `wasm_util.rs`, JS shim generation**:
  Wasm metadata, export discovery, source-phase import/ESM shim improvements relevant to freestanding `wasm32-unknown-unknown` -> `worker-build/`.
- **`test/` and `worker-sandbox/`**:
  New integration tests and bug regressions -> port the behavioral assertions into `worker/*_tests.blood` (`Host.Memory`) and `test/sandbox` + `test/e2e/worker.test.mjs`.

### Inspect Carefully (Common Traps)

- **`worker-macros/src/`**:
  Rust proc-macro ergonomics, syn/quote upgrades, or lifetime fixes are `SKIP`. **Trap:** a new `#[event(...)]` or `#[worker::entrypoint]` kind signals a new Cloudflare Workers runtime entrypoint -> classify as `PORT` or `DEFER` (implemented via `worker/entry.blood` + `worker-build/shim.blood`).
- **`worker-build/src/`**:
  Emscripten (`--emscripten`), `wasm-pack`, `wasm-bindgen-cli`, or Rust cargo invocation flags are `SKIP`. **Trap:** changes to `workerd` module-graph expectations, `package.json` shim exports, or Wrangler compatibility are `PORT` or `DEFER`.
- **`worker/src/http/` or `axum` / `tower` / `sqlx` / `postgres`**:
  Adapter glue for Rust crates (`--features http,axum`) is `SKIP`. **Trap:** a PR touching `http` feature code sometimes also fixes shared `Request`/`Response`/`Headers` logic -> inspect every hunk.
- **Performance / FFI micro-optimizations**:
  `wasm-bindgen`-specific closure or JsValue allocation tweaks are `SKIP`. **Trap:** algorithmic improvements (router matching, header batching, stream buffering, base64/binary wire encoding) may apply to `workers-blood` -> evaluate whether they improve Blood semantics or Wasm runtime performance cleanly.

### Usually `SKIP`

- `Cargo.toml` / `Cargo.lock` dependency version bumps (`wasm-bindgen`, `js-sys`, `web-sys`, `futures`, `serde`, `tokio`, `axum`, `http`, `syn`, `quote`, `sqlx`).
- `rust-toolchain*`, MSRV bumps, Clippy lints, `rustfmt`, Rust edition upgrades.
- `send.rs` (`SendWrapper` / `SendFuture`), `wasm32-unknown-emscripten` target work.
- Upstream `.github/workflows/`, `CHANGELOG.md`, release tagging commits, and Rust-only README badges.

## Triage Table Format (Step 3 Output)

Present the triage results in chronological (oldest-first) order:

```markdown
### Upstream Triage: `<short-pinned>..<short-target>` (<N> commits)

| # | Commit | Date | Bucket | Affected `workers-blood` Area | Rationale |
|---|---|---|---|---|---|
| 1 | `abc1234` | 2026-01-05 | `PORT` | `worker/d1.blood`, `worker-sys/`, `worker-build/js_runtime.blood` | Adds `D1PreparedStatement.raw_with_column_names` |
| 2 | `def5678` | 2026-01-06 | `DEFER` | `worker/entry.blood`, `worker-build/shim.blood` | New `WorkflowEntrypoint` RPC surface; needs wire design |

**Skipped (<K> commits):** `111aaaa` (Cargo.lock bump), `222bbbb` (clippy lint), ...
**Open deferred items from `UPSTREAM.json` (<M>):** ...
```
