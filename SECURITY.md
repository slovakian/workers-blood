# Security Policy

## Pre-Alpha Status & Cryptography Notice

`workers-blood` targets the pre-alpha [Blood](https://github.com/anomalyco/blood) programming language (`0.0.25`). Per upstream Blood guidance, `std.crypto` primitives (used by `worker.DigestStream` for SHA-1/SHA-256/SHA-384/SHA-512) are unaudited and should not be relied upon as audited production cryptography.

## Capability & FFI Isolation

- `worker_sys`, `worker`, and `worker_codegen` declare `caps: []` and zero FFI imports.
- All WebAssembly host imports (`wb_*`) and `--allow-undefined` linker flags are isolated to the leaf package `worker_wasm`.
- `worker_build` declares explicit CLI capabilities `caps: [.Fs, .Env, .Process, .Stdio]` to invoke `blood build` and emit Cloudflare Workers artifacts.

## Reporting a Vulnerability

Please report security issues privately using GitHub Security Advisories rather than opening a public issue:

- https://github.com/slovakian/workers-blood/security/advisories/new

Include reproduction steps, the affected package (`worker_sys`, `worker_wasm`, `worker`, `worker_codegen`, or `worker_build`), and your Blood compiler version (`blood --version`).
