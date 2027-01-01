# workers-blood

Cloudflare Workers SDK, WIT code generator, and Wasm build CLI rewritten from `cloudflare/workers-rs` in Blood `0.0.30`.

## Setup and build

Install Blood `0.0.30` (and Homebrew `llvm` + `lld` on macOS for `wasm32-unknown-unknown` linking). Run workspace checks and builds from the repository root:

```sh
blood check
blood build worker_build.main -o build/worker-build
```

For WebAssembly builds on macOS, point Blood at Homebrew LLVM/LLD:

```sh
BLOOD_CC=/opt/homebrew/opt/llvm/bin/clang \
BLOOD_WASM_LD=/opt/homebrew/opt/lld/bin/wasm-ld \
  ./build/worker-build examples/hello-world --release
```

## Testing

Run native Blood unit tests (backed by `worker_sys.Host.Memory`, no JS runtime required) and end-to-end Wasm tests in Bun:

```sh
blood test
bun test test/e2e/worker.test.mjs
```

Consult `blood guide` for language rules, `blood guide std` for standard library signatures, and `blood show --sig --docs SYMBOL` for live type details.

## Style and architecture

Follow Blood lexicon naming (`blood guide naming`), explicit `pub`/`priv` visibility, zero `unsafe`, and clean layering enforced by `bandage.toml`:

- `worker_sys`: wire protocol opcodes, `service Host`, and `Host.Memory` test simulator (`caps: []`, no FFI).
- `worker_wasm`: isolated `wasm32-unknown-unknown` FFI bridge (`extern service WasmBridge`, `layer Host`, `--allow-undefined`).
- `worker`: pure-Blood Cloudflare Workers SDK over `worker_sys.Host` (`caps: []`, no FFI).
- `worker_codegen`: WIT parser and Blood RPC code generator (`caps: []`).
- `worker_build`: native CLI that compiles Blood Workers to `.wasm` and emits Cloudflare Workers ESM shims.

Run the compiler lint and static analyzer before finishing:

```sh
blood lint
bandage --fail-on warn
```

## Review and commits

Keep commits focused per package or vertical slice. Before opening a pull request or pushing to `main`:

1. Ensure `blood check`, `blood lint`, `blood test`, `bandage --fail-on warn`, and Wasm E2E tests all pass.
2. Update `SPEC-CONFORMANCE.md` when adding or changing Workers runtime bindings.
3. Run `bandage audit --base origin/main --fail-on warn` to verify no dead code, unused exports, or unexpected manifest capability changes were introduced.

## Upstream sync

Use the [`upstream-sync`](.agents/skills/upstream-sync/SKILL.md) skill when syncing recent changes from `cloudflare/workers-rs`, auditing drift since [`UPSTREAM.json`](UPSTREAM.json), cherry-picking an upstream commit or PR, or revisiting deferred items. Follow [`docs/PORTING.md`](docs/PORTING.md) for Rust-to-Blood vertical-slice rules and `Upstream-Commit:` provenance trailers.
