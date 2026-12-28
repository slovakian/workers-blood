#!/usr/bin/env python3
"""Deterministic helper CLI for syncing workers-blood with cloudflare/workers-rs.

Manages the gitignored local reference checkout (.upstream/workers-rs), reads and
validates UPSTREAM.json, lists chronological upstream diffs with provenance
awareness, updates the contiguous watermark or out-of-order cherry-pick/defer
ledgers, and verifies doc alignment across UPSTREAM.json, SPEC-CONFORMANCE.md,
and README.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
UPSTREAM_TRAILER_RE = re.compile(r"^Upstream-Commit:\s*([0-9a-fA-F]{7,40})\b", re.MULTILINE)

# Advisory-only path matcher: commits touching ONLY these paths are flagged
# `rust-only-paths` as a triage hint (never auto-skipped).
RUST_ONLY_EXACT = {
    "Cargo.toml",
    "Cargo.lock",
    "CHANGELOG.md",
    "LICENSE",
    "LICENSE-APACHE",
    "LICENSE-MIT",
    "README.md",
    "CONTRIBUTING.md",
    ".gitignore",
    "rust-toolchain",
    "rust-toolchain.toml",
    "rustfmt.toml",
    "clippy.toml",
    "worker/src/send.rs",
}
RUST_ONLY_PREFIXES = (
    ".github/",
    ".cargo/",
)


def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def run_git(repo_dir: Path, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        die(f"git {' '.join(args)} failed in {repo_dir}: {detail}")
    return proc


def find_repo_root(explicit: str | None) -> Path:
    if explicit:
        root = Path(explicit).resolve()
        if not (root / "UPSTREAM.json").is_file():
            die(f"UPSTREAM.json not found in {root}")
        return root

    cur = Path.cwd().resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / "UPSTREAM.json").is_file():
            return candidate

    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
    )
    if proc.returncode == 0:
        top = Path(proc.stdout.strip()).resolve()
        if (top / "UPSTREAM.json").is_file():
            return top

    die("could not locate UPSTREAM.json; run from inside the workers-blood repository")
    raise AssertionError("unreachable")


def load_config(root: Path) -> dict[str, Any]:
    path = root / "UPSTREAM.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        die(f"failed to parse {path}: {exc}")

    if not isinstance(data, dict):
        die("UPSTREAM.json root must be a JSON object")

    upstream = data.get("upstream")
    if not isinstance(upstream, dict):
        die("UPSTREAM.json missing 'upstream' object")
    for key in ("repo", "url", "branch"):
        if not isinstance(upstream.get(key), str) or not upstream[key]:
            die(f"UPSTREAM.json missing non-empty upstream.{key}")

    pinned = data.get("pinned_commit")
    if not isinstance(pinned, str) or not HEX40_RE.match(pinned):
        die(f"UPSTREAM.json pinned_commit must be a 40-char lowercase hex SHA, got {pinned!r}")

    ref_dir = data.get("ref_dir")
    if not isinstance(ref_dir, str) or not ref_dir:
        die("UPSTREAM.json missing non-empty 'ref_dir'")

    for list_key in ("ported_ahead", "deferred"):
        if not isinstance(data.get(list_key), list):
            die(f"UPSTREAM.json '{list_key}' must be a JSON array")

    return data


def save_config(root: Path, data: dict[str, Any]) -> None:
    path = root / "UPSTREAM.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def ref_repo_path(root: Path, cfg: dict[str, Any]) -> Path:
    ref_dir = Path(cfg["ref_dir"])
    return ref_dir if ref_dir.is_absolute() else (root / ref_dir)


def require_ref_repo(root: Path, cfg: dict[str, Any]) -> Path:
    ref_path = ref_repo_path(root, cfg)
    if not (ref_path / ".git").exists():
        die(f"reference checkout missing at {ref_path}; run 'upstream.py fetch' first")
    return ref_path


def resolve_commit(ref_path: Path, rev: str) -> str:
    proc = run_git(ref_path, ["rev-parse", "--verify", f"{rev}^{{commit}}"])
    sha = proc.stdout.strip().lower()
    if not HEX40_RE.match(sha):
        die(f"could not resolve {rev!r} to a 40-char commit SHA")
    return sha


def commit_date_and_subject(ref_path: Path, sha: str) -> tuple[str, str]:
    proc = run_git(ref_path, ["show", "-s", "--format=%cs%x1f%s", sha])
    parts = proc.stdout.rstrip("\n").split("\x1f", 1)
    if len(parts) != 2:
        return ("", "")
    return (parts[0], parts[1])


def is_ancestor(ref_path: Path, ancestor: str, descendant: str) -> bool:
    proc = run_git(ref_path, ["merge-base", "--is-ancestor", ancestor, descendant], check=False)
    return proc.returncode == 0


def collect_local_ported_shas(root: Path, cfg: dict[str, Any]) -> set[str]:
    ported: set[str] = set()
    for entry in cfg.get("ported_ahead", []):
        sha = entry.get("sha")
        if isinstance(sha, str) and sha:
            ported.add(sha.lower())

    proc = run_git(root, ["log", "--grep=Upstream-Commit:", "--format=%B"], check=False)
    if proc.returncode == 0:
        for match in UPSTREAM_TRAILER_RE.finditer(proc.stdout):
            ported.add(match.group(1).lower())
    return ported


def sha_matches_ported(sha: str, ported: set[str]) -> bool:
    lower = sha.lower()
    if lower in ported:
        return True
    return any(lower.startswith(p) or p.startswith(lower) for p in ported)


def is_rust_only_path(path: str) -> bool:
    if path in RUST_ONLY_EXACT:
        return True
    if any(path.startswith(prefix) for prefix in RUST_ONLY_PREFIXES):
        return True
    if path.endswith("/Cargo.toml") or path.endswith("/Cargo.lock"):
        return True
    return False


def top_areas(paths: list[str]) -> list[str]:
    seen: list[str] = []
    for p in paths:
        head = p.split("/", 1)[0]
        if head not in seen:
            seen.append(head)
    return seen


def today_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def cmd_status(root: Path, cfg: dict[str, Any], _args: argparse.Namespace) -> int:
    upstream = cfg["upstream"]
    pinned = cfg["pinned_commit"]
    ref_path = ref_repo_path(root, cfg)

    print(f"Upstream:       {upstream['repo']} ({upstream['branch']})")
    print(f"Pinned commit:  {pinned}")
    if cfg.get("pinned_date"):
        print(f"Pinned date:    {cfg['pinned_date']}")
    if cfg.get("last_synced_at"):
        print(f"Last synced:    {cfg['last_synced_at']}")
    print(f"Ported ahead:   {len(cfg['ported_ahead'])}")
    print(f"Deferred:       {len(cfg['deferred'])}")

    if (ref_path / ".git").exists():
        branch_ref = f"origin/{upstream['branch']}"
        head_proc = run_git(ref_path, ["rev-parse", "--verify", f"{branch_ref}^{{commit}}"], check=False)
        if head_proc.returncode == 0:
            head_sha = head_proc.stdout.strip().lower()
            head_date, head_subj = commit_date_and_subject(ref_path, head_sha)
            cnt_proc = run_git(
                ref_path,
                ["rev-list", "--first-parent", "--count", f"{pinned}..{head_sha}"],
                check=False,
            )
            behind = cnt_proc.stdout.strip() if cnt_proc.returncode == 0 else "unknown"
            print(f"Ref checkout:   present ({ref_path.relative_to(root) if ref_path.is_relative_to(root) else ref_path})")
            print(f"Upstream HEAD:  {head_sha[:12]} ({head_date}) {head_subj}")
            print(f"Commits behind: {behind} (first-parent)")
        else:
            print(f"Ref checkout:   present, but {branch_ref} not fetched yet")
    else:
        print(f"Ref checkout:   not cloned ({cfg['ref_dir']}; run 'upstream.py fetch')")

    if cfg["ported_ahead"]:
        print("\nPorted ahead of watermark:")
        for item in cfg["ported_ahead"]:
            print(f"  - {item.get('sha', '')[:12]} {item.get('title', '')}")

    if cfg["deferred"]:
        print("\nDeferred items:")
        for item in cfg["deferred"]:
            print(f"  - {item.get('sha', '')[:12]} {item.get('title', '')} — {item.get('reason', '')}")

    proc = run_git(
        root,
        ["log", "-n", "5", "--grep=Upstream-Commit:", "--format=%h %cs %s"],
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        print("\nRecent local commits with Upstream-Commit provenance:")
        for line in proc.stdout.strip().splitlines():
            print(f"  - {line}")
    return 0


def cmd_fetch(root: Path, cfg: dict[str, Any], _args: argparse.Namespace) -> int:
    upstream = cfg["upstream"]
    branch = upstream["branch"]
    url = upstream["url"]
    pinned = cfg["pinned_commit"]
    ref_path = ref_repo_path(root, cfg)

    if not (ref_path / ".git").exists():
        ref_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            ["git", "clone", "--origin", "origin", "--branch", branch, url, str(ref_path)],
            text=True,
            capture_output=True,
        )
        if proc.returncode != 0:
            die(f"git clone {url} failed: {(proc.stderr or proc.stdout).strip()}")
    else:
        run_git(ref_path, ["fetch", "origin", branch, "--tags"])

    branch_ref = f"origin/{branch}"
    head_sha = resolve_commit(ref_path, branch_ref)
    pinned_resolved = resolve_commit(ref_path, pinned)
    pinned_date, pinned_subj = commit_date_and_subject(ref_path, pinned_resolved)
    head_date, head_subj = commit_date_and_subject(ref_path, head_sha)

    if not is_ancestor(ref_path, pinned_resolved, head_sha):
        print(
            f"warning: pinned_commit {pinned_resolved[:12]} is not an ancestor of {branch_ref} ({head_sha[:12]})",
            file=sys.stderr,
        )

    cnt = run_git(ref_path, ["rev-list", "--first-parent", "--count", f"{pinned_resolved}..{head_sha}"]).stdout.strip()
    print(f"Fetched {upstream['repo']} ({branch_ref})")
    print(f"Pinned:         {pinned_resolved[:12]} ({pinned_date}) {pinned_subj}")
    print(f"Upstream HEAD:  {head_sha[:12]} ({head_date}) {head_subj}")
    print(f"Commits behind: {cnt} (first-parent)")
    print(f"Ported ahead:   {len(cfg['ported_ahead'])}")
    print(f"Deferred:       {len(cfg['deferred'])}")
    return 0


def cmd_log(root: Path, cfg: dict[str, Any], args: argparse.Namespace) -> int:
    ref_path = require_ref_repo(root, cfg)
    branch = cfg["upstream"]["branch"]
    from_sha = resolve_commit(ref_path, args.from_ref or cfg["pinned_commit"])
    to_sha = resolve_commit(ref_path, args.to_ref or f"origin/{branch}")

    log_args = ["log", "--reverse", "--format=%H%x1f%cs%x1f%s"]
    if not args.all_commits:
        log_args.append("--first-parent")
    log_args.append(f"{from_sha}..{to_sha}")

    raw = run_git(ref_path, log_args).stdout
    ported = collect_local_ported_shas(root, cfg)
    deferred_shas = {d.get("sha", "").lower() for d in cfg.get("deferred", [])}

    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        if not line:
            continue
        sha, date_str, subject = line.split("\x1f", 2)
        dt_proc = run_git(
            ref_path,
            ["diff-tree", "--no-commit-id", "--name-only", "-r", "-m", "--first-parent", sha],
        )
        files = [f for f in dt_proc.stdout.splitlines() if f]
        if sha_matches_ported(sha, ported):
            hint = "already-ported"
        elif sha.lower() in deferred_shas:
            hint = "deferred"
        elif files and all(is_rust_only_path(f) for f in files):
            hint = "rust-only-paths"
        else:
            hint = "review"

        rows.append(
            {
                "sha": sha,
                "short": sha[:10],
                "date": date_str,
                "subject": subject,
                "areas": top_areas(files),
                "file_count": len(files),
                "hint": hint,
            }
        )

    if args.format == "json":
        print(
            json.dumps(
                {
                    "from": from_sha,
                    "to": to_sha,
                    "count": len(rows),
                    "commits": rows,
                },
                indent=2,
            )
        )
        return 0

    print(f"Range: {from_sha[:10]}..{to_sha[:10]} ({len(rows)} commits, oldest first)\n")
    if not rows:
        print("Up to date — no commits in range.")
        return 0

    print("| # | Commit | Date | Hint (advisory) | Areas | Subject |")
    print("|---|---|---|---|---|---|")
    for idx, r in enumerate(rows, start=1):
        areas = ", ".join(r["areas"][:4])
        if len(r["areas"]) > 4:
            areas += ", ..."
        subj = r["subject"].replace("|", "\\|")
        print(f"| {idx} | `{r['short']}` | {r['date']} | `{r['hint']}` | {areas or '-'} | {subj} |")
    return 0


def cmd_show(root: Path, cfg: dict[str, Any], args: argparse.Namespace) -> int:
    ref_path = require_ref_repo(root, cfg)
    sha = resolve_commit(ref_path, args.sha)
    show_args = ["show", "--first-parent"]
    if args.stat:
        show_args.append("--stat")
    show_args.append(sha)
    proc = run_git(ref_path, show_args)
    sys.stdout.write(proc.stdout)
    return 0


def cmd_advance(root: Path, cfg: dict[str, Any], args: argparse.Namespace) -> int:
    ref_path = require_ref_repo(root, cfg)
    old_pinned = cfg["pinned_commit"]
    new_sha = resolve_commit(ref_path, args.sha)

    if not args.force and not is_ancestor(ref_path, old_pinned, new_sha):
        die(
            f"target {new_sha[:12]} is not a descendant of current pinned_commit {old_pinned[:12]}; "
            "use --force only if upstream rewrote history"
        )

    new_date, new_subj = commit_date_and_subject(ref_path, new_sha)
    cfg["pinned_commit"] = new_sha
    cfg["pinned_date"] = new_date or None
    cfg["last_synced_at"] = today_utc()
    if args.note is not None:
        cfg["pinned_note"] = args.note

    kept_ahead: list[dict[str, Any]] = []
    pruned = 0
    for item in cfg.get("ported_ahead", []):
        item_sha = item.get("sha", "")
        if item_sha and is_ancestor(ref_path, item_sha, new_sha):
            pruned += 1
        else:
            kept_ahead.append(item)
    cfg["ported_ahead"] = kept_ahead

    save_config(root, cfg)
    print(f"Advanced watermark: {old_pinned[:12]} -> {new_sha[:12]} ({new_date}) {new_subj}")
    if pruned:
        print(f"Pruned {pruned} ported_ahead entries now covered by watermark.")
    print("Next: update baseline SHA in SPEC-CONFORMANCE.md and README.md, then run 'upstream.py verify-alignment'.")
    return 0


def cmd_mark_ported_ahead(root: Path, cfg: dict[str, Any], args: argparse.Namespace) -> int:
    ref_path = require_ref_repo(root, cfg)
    sha = resolve_commit(ref_path, args.sha)
    pinned = cfg["pinned_commit"]

    if is_ancestor(ref_path, sha, pinned):
        print(f"Commit {sha[:12]} is already at or behind pinned_commit {pinned[:12]}; no change needed.")
        return 0

    _, subject = commit_date_and_subject(ref_path, sha)
    title = args.title or subject
    entry = {
        "sha": sha,
        "title": title,
        "local_commit": args.local_commit or "",
        "ported_on": today_utc(),
    }

    items = [it for it in cfg["ported_ahead"] if it.get("sha", "").lower() != sha]
    items.append(entry)
    cfg["ported_ahead"] = items
    save_config(root, cfg)
    print(f"Recorded ported_ahead: {sha[:12]} ({title})")
    return 0


def cmd_defer(root: Path, cfg: dict[str, Any], args: argparse.Namespace) -> int:
    ref_path = ref_repo_path(root, cfg)
    if (ref_path / ".git").exists():
        sha = resolve_commit(ref_path, args.sha)
        _, subject = commit_date_and_subject(ref_path, sha)
    else:
        sha = args.sha.lower()
        if not HEX40_RE.match(sha):
            die("provide a full 40-char SHA or run 'upstream.py fetch' first")
        subject = ""

    title = args.title or subject
    entry = {
        "sha": sha,
        "title": title,
        "reason": args.reason,
        "deferred_on": today_utc(),
    }
    items = [it for it in cfg["deferred"] if it.get("sha", "").lower() != sha]
    items.append(entry)
    cfg["deferred"] = items
    save_config(root, cfg)
    print(f"Deferred: {sha[:12]} ({title}) — {args.reason}")
    return 0


def cmd_resolve_deferred(root: Path, cfg: dict[str, Any], args: argparse.Namespace) -> int:
    needle = args.sha.lower()
    matches = [it for it in cfg["deferred"] if it.get("sha", "").lower().startswith(needle)]
    if not matches:
        die(f"no deferred item matches {args.sha!r}")
    if len(matches) > 1:
        die(f"ambiguous SHA prefix {args.sha!r}; matched {len(matches)} deferred items")

    target_sha = matches[0]["sha"].lower()
    cfg["deferred"] = [it for it in cfg["deferred"] if it.get("sha", "").lower() != target_sha]
    save_config(root, cfg)
    print(f"Resolved deferred item: {target_sha[:12]} ({matches[0].get('title', '')})")
    return 0


def cmd_verify_alignment(root: Path, cfg: dict[str, Any], _args: argparse.Namespace) -> int:
    pinned = cfg["pinned_commit"]
    short8 = pinned[:8]
    errors: list[str] = []

    spec_path = root / "SPEC-CONFORMANCE.md"
    if not spec_path.is_file():
        errors.append("SPEC-CONFORMANCE.md is missing")
    else:
        spec_text = spec_path.read_text(encoding="utf-8")
        if pinned not in spec_text:
            errors.append(f"SPEC-CONFORMANCE.md does not contain pinned_commit {pinned}")

    readme_path = root / "README.md"
    if not readme_path.is_file():
        errors.append("README.md is missing")
    else:
        readme_text = readme_path.read_text(encoding="utf-8")
        if short8 not in readme_text:
            errors.append(f"README.md does not contain short pinned_commit {short8}")

    ref_path = ref_repo_path(root, cfg)
    if (ref_path / ".git").exists():
        proc = run_git(ref_path, ["rev-parse", "--verify", f"{pinned}^{{commit}}"], check=False)
        if proc.returncode != 0:
            errors.append(f"pinned_commit {pinned} does not exist in {ref_path}")
        else:
            for item in cfg.get("ported_ahead", []):
                item_sha = item.get("sha", "")
                if item_sha and is_ancestor(ref_path, item_sha, pinned):
                    errors.append(
                        f"ported_ahead entry {item_sha[:12]} is already at or behind pinned_commit {pinned[:12]}"
                    )

    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1

    print(f"OK: UPSTREAM.json ({pinned[:12]}), SPEC-CONFORMANCE.md, and README.md are aligned.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="upstream.py",
        description="Upstream sync helper for workers-blood against cloudflare/workers-rs.",
    )
    parser.add_argument(
        "--repo-root",
        help="Explicit workers-blood repo root (defaults to auto-discovery via UPSTREAM.json).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Show UPSTREAM.json state, local ref lag, and recent provenance commits.")
    sub.add_parser("fetch", help="Clone or fetch the gitignored .upstream/workers-rs reference checkout.")

    p_log = sub.add_parser("log", help="List commits in pinned..upstream chronologically (oldest first).")
    p_log.add_argument("--from", dest="from_ref", help="Start revision (default: UPSTREAM.json pinned_commit).")
    p_log.add_argument("--to", dest="to_ref", help="End revision (default: origin/<branch>).")
    p_log.add_argument("--all-commits", action="store_true", help="Include merged branch commits instead of --first-parent.")
    p_log.add_argument("--format", choices=("md", "json"), default="md", help="Output format (default: md).")

    p_show = sub.add_parser("show", help="Show a commit diff from .upstream/workers-rs.")
    p_show.add_argument("sha", help="Commit SHA or rev in .upstream/workers-rs.")
    p_show.add_argument("--stat", action="store_true", help="Show diffstat only.")

    p_adv = sub.add_parser("advance", help="Advance the contiguous pinned_commit watermark in UPSTREAM.json.")
    p_adv.add_argument("sha", help="New watermark commit SHA or rev (must descend from current pinned_commit).")
    p_adv.add_argument("--note", help="Optional updated pinned_note.")
    p_adv.add_argument("--force", action="store_true", help="Allow non-ancestor move if upstream rewrote history.")

    p_ahead = sub.add_parser("mark-ported-ahead", help="Record an out-of-order cherry-picked commit without moving watermark.")
    p_ahead.add_argument("sha", help="Upstream commit SHA ported ahead of watermark.")
    p_ahead.add_argument("--local-commit", help="Local workers-blood commit SHA.")
    p_ahead.add_argument("--title", help="Override commit title.")

    p_defer = sub.add_parser("defer", help="Record a reviewed-but-deferred upstream commit in UPSTREAM.json.")
    p_defer.add_argument("sha", help="Upstream commit SHA to defer.")
    p_defer.add_argument("--reason", required=True, help="Why this commit is deferred.")
    p_defer.add_argument("--title", help="Override commit title.")

    p_res = sub.add_parser("resolve-deferred", help="Remove a resolved commit from UPSTREAM.json deferred list.")
    p_res.add_argument("sha", help="Full SHA or unique prefix of the deferred entry.")

    sub.add_parser("verify-alignment", help="Verify UPSTREAM.json, SPEC-CONFORMANCE.md, and README.md agree.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = find_repo_root(args.repo_root)
    cfg = load_config(root)

    dispatch = {
        "status": cmd_status,
        "fetch": cmd_fetch,
        "log": cmd_log,
        "show": cmd_show,
        "advance": cmd_advance,
        "mark-ported-ahead": cmd_mark_ported_ahead,
        "defer": cmd_defer,
        "resolve-deferred": cmd_resolve_deferred,
        "verify-alignment": cmd_verify_alignment,
    }
    return dispatch[args.command](root, cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
