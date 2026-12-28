---
name: upstream-sync
description: >-
  Sync workers-blood with upstream cloudflare/workers-rs. Use when syncing recent
  upstream changes, auditing drift since UPSTREAM.json, cherry-picking an upstream
  commit or PR, or revisiting deferred upstream items.
---

# Upstream Sync (`cloudflare/workers-rs` -> `workers-blood`)

Keep `workers-blood` faithfully aligned with [`cloudflare/workers-rs`](https://github.com/cloudflare/workers-rs) using a pinned **watermark** (`UPSTREAM.json`), commit-by-commit **triage**, complete **vertical slice** ports, explicit commit **provenance**, and full verification gates.

Helper CLI: `python3 .agents/skills/upstream-sync/scripts/upstream.py` (run from repository root).

## Modes

Match the user's request to one mode before starting:

- **Full sync** *(default)*: Steps 1 -> 2 -> 3 (pause at Human Triage Gate) -> 4 -> 5 -> 6.
- **Audit / dry-run** *(check drift, report only)*: Steps 1 -> 2 -> present triage report and stop without editing files.
- **Targeted cherry-pick** *(specific upstream SHA or PR)*: Step 1 -> inspect that commit's diff -> Step 4 -> Step 5 -> Step 6 using `mark-ported-ahead` (preserving the contiguous watermark).
- **Deferred revisit**: Step 1 -> inspect `UPSTREAM.json` `deferred` entries against current Blood/repo state -> confirm which to port -> Steps 4 -> 5 -> 6 (`resolve-deferred`).

## Steps

### 1. Refresh Upstream Reference & Check State

1. Check `git status` in `workers-blood`. Start from a clean working tree (or confirm with the user if uncommitted edits exist) and prefer a dedicated branch (`sync/workers-rs-<short-target-sha>`) when making changes.
2. Run:
   ```sh
   python3 .agents/skills/upstream-sync/scripts/upstream.py fetch
   ```
   This clones or updates the gitignored reference checkout at `.upstream/workers-rs`, validates `UPSTREAM.json`'s `pinned_commit` ancestry, and prints commits behind, `ported_ahead` items, and open `deferred` items.
3. If `upstream.py fetch` reports `0` commits behind and no `deferred` items are requested, report that `workers-blood` is up to date and stop.

**Done when:** `.upstream/workers-rs` is fetched, the exact range `<pinned>..<target>` is established, and all open `deferred` and `ported_ahead` entries are known.

### 2. Triage Every Upstream Commit (Oldest-First)

1. Read [`references/triage-rubric.md`](references/triage-rubric.md) and [`SPEC-CONFORMANCE.md`](../../../SPEC-CONFORMANCE.md).
2. List every commit in `<pinned>..<target>` chronologically (oldest first):
   ```sh
   python3 .agents/skills/upstream-sync/scripts/upstream.py log
   ```
3. Inspect the actual diff (`upstream.py show <sha> --stat`, then `upstream.py show <sha>`) for every commit that touches `worker/`, `worker-sys/`, `worker-build/`, `worker-codegen/`, `worker-macros/`, `worker-sandbox/`, or `test/`. Rely on the code diff rather than the commit title.
4. Classify **every commit** in `<pinned>..<target>` into exactly one bucket:
   - `PORT` — applicable Cloudflare Workers runtime behavior, API/binding improvement, bug fix, codegen/build fix, or regression test.
   - `SKIP` — Rust-only dependency/toolchain churn or explicitly out-of-scope Rust ecosystem integration.
   - `DEFER` — breaking design change, large new runtime paradigm requiring wire/API design, or blocked on Blood toolchain capabilities.
   - `ALREADY-PORTED` — already present in `UPSTREAM.json` `ported_ahead` or `workers-blood` git history (`Upstream-Commit:`).

**Done when:** Every commit in `<pinned>..<target>` is accounted for with its bucket, affected `workers-blood` packages (for `PORT`), and a one-line rationale.

### 3. Human Triage Gate

- **Audit / dry-run mode:** Output the triage table (plus open `deferred` items) and stop.
- **Full sync mode:** Present the triage table (all `PORT` and `DEFER` commits listed individually; `SKIP` commits summarized cleanly with SHAs) and proposed commit order. Wait for the user to confirm or adjust the scope before modifying code, unless the user explicitly asked for end-to-end execution or specified exact commits/PRs up front.

**Done when:** The scope of `PORT` and `DEFER` commits is confirmed.

### 4. Port Accepted Commits (Vertical Slices, Oldest-First)

1. Read [`docs/PORTING.md`](../../../docs/PORTING.md) before writing code.
2. Port accepted upstream commits in **chronological order** so subsequent diffs layer cleanly.
3. For each upstream commit:
   - Read the full Rust diff and surrounding source in `.upstream/workers-rs` as the behavioral specification.
   - Consult `blood guide`, `blood guide std`, or `blood show --sig --docs SYMBOL` when checking Blood language/stdlib details.
   - Implement the complete **vertical slice** across all affected packages (`worker-sys` wire op/DTO/`Host.Memory` -> `worker` SDK -> `worker-build/js_runtime.blood` or `shim.blood` -> `worker-codegen` -> `test/sandbox` + `test/e2e/worker.test.mjs`).
   - Add or port native unit tests (`Host.Memory`) and Wasm E2E assertions covering the new behavior and edge cases.
   - Run fast native checks (`blood check && blood lint && blood test`) until green.
   - Create a focused commit with provenance trailers:
     ```text
     Upstream-Commit: <40-char-sha>
     Upstream-PR: #<number>
     ```
     (omit `Upstream-PR` only when the upstream commit has no PR reference).

**Done when:** Every confirmed `PORT` commit is implemented across its full vertical slice, passes native checks, and is committed with `Upstream-Commit:` provenance.

### 5. Full Verification Gate

Run every repository gate from the workspace root (on macOS, set `BLOOD_CC=/opt/homebrew/opt/llvm/bin/clang` and `BLOOD_WASM_LD=/opt/homebrew/opt/lld/bin/wasm-ld` for Wasm builds):

```sh
blood check
blood lint
blood test
bandage --fail-on warn
bandage complexity
blood build worker_build.main --release -o build/worker-build
./build/worker-build examples/hello-world
./build/worker-build examples/router
./build/worker-build examples/kv
./build/worker-build examples/durable-counter
./build/worker-build test/sandbox
./build/worker-build codegen \
  --input examples/rpc/calculator.wit \
  --output /tmp/calculator_rpc.blood \
  --namespace example_rpc
diff -u examples/rpc/calculator_rpc.blood /tmp/calculator_rpc.blood
bun test test/e2e/worker.test.mjs
bandage audit --base origin/main --fail-on warn
```

If pure algorithmic modules (`worker-build/producers.blood`, `worker/router.blood`, `worker/cors.blood`, `worker-codegen/wit.blood`) changed and `blood-anything` is installed in the environment, run its differential suite too; otherwise note in the final summary that `blood-anything` was not present.

**Done when:** Every runnable gate passes with zero errors and zero warnings.

### 6. Update Conformance Ledger & Watermark

1. Update [`SPEC-CONFORMANCE.md`](../../../SPEC-CONFORMANCE.md) for any added/changed modules, bindings, test coverage, or out-of-scope entries.
2. Record newly deferred or resolved items in `UPSTREAM.json`:
   ```sh
   python3 .agents/skills/upstream-sync/scripts/upstream.py defer <40-char-sha> --reason "<why>"
   python3 .agents/skills/upstream-sync/scripts/upstream.py resolve-deferred <40-char-sha>
   ```
3. Apply the **contiguous watermark rule**:
   - **Full contiguous range accounted for** (`<pinned>..<target>` has zero unreviewed commits): run
     ```sh
     python3 .agents/skills/upstream-sync/scripts/upstream.py advance <40-char-target-sha>
     ```
     and update the baseline commit SHA in [`SPEC-CONFORMANCE.md`](../../../SPEC-CONFORMANCE.md) (40-char) and [`README.md`](../../../README.md) (8-char short SHA).
   - **Out-of-order cherry-pick** (intermediate commits remain unreviewed): keep `pinned_commit` unchanged and record each ported commit with:
     ```sh
     python3 .agents/skills/upstream-sync/scripts/upstream.py mark-ported-ahead <40-char-sha> --local-commit <local-sha>
     ```
4. Verify alignment:
   ```sh
   python3 .agents/skills/upstream-sync/scripts/upstream.py verify-alignment
   ```
5. Commit the ledger/watermark update cleanly (e.g. `chore(sync): advance workers-rs watermark to <short-sha>`).
6. Report a concise summary: synced range (or cherry-picked SHAs), ported commits (local SHA -> upstream SHA), skipped count, deferred items, and verification results.

**Done when:** `upstream.py verify-alignment` exits 0, `git status` is clean, and every commit in scope is reported.
