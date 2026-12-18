#!/usr/bin/env python3
"""
git_checkpoint.py — Station Memory OS P2 Serialized Git Checkpoint Helper ($0.00, 0 daemons).

Acquires the `git-commit` Refinery lock via scripts/station_refinery.py, runs
mandatory fail-closed pre-commit verification gates, guarantees 0B diff on
immutable guard scripts, NEVER pushes to origin/main (or any remote), and
ALWAYS releases the `git-commit` lock in a `finally:` block.

Modes:
  --check            Acquire lock -> run all pre-commit gates -> release lock (no git write)
  --dry-run          (Default) Acquire lock -> run gates + preview staged/paths commit -> release lock
  --commit -m MSG    Acquire lock -> run gates -> optional explicit --paths stage -> git commit -> release lock
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(DEFAULT_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEFAULT_REPO_ROOT))

from scripts.station_refinery import acquire_lock, release_lock  # noqa: E402

IMMUTABLE_GUARDS: tuple[str, ...] = (
    "scripts/preflight_browser_guard.py",
    "scripts/pre_ship_media_qa_gate.py",
)
# Pinned SHA-256 baselines for defense-in-depth when an immutable guard is currently untracked in git.
IMMUTABLE_GUARD_PINNED_SHA256: dict[str, str] = {
    "scripts/preflight_browser_guard.py": "ab443ded84a53025d3fc73800eaa13f167e06e499aa4e0d97b39686406864667",
    "scripts/pre_ship_media_qa_gate.py": "fd31b830ad33c5f368fce37c3d0fd133b55ea839b4a4b86de18a774810f2a382",
}
BLOCKED_BRANCHES = frozenset({"main", "master"})
BAD_STAGED_RE = re.compile(
    r"(^|/)\.env($|\.)|"
    r"\.(pem|key|mp4|mov|wav|flock)$|"
    r"(^|/)scratch/refinery_locks(/|$)|"
    r"(^|/)state/\.leases\.json\.lock$|"
    r"(^|/)state/leases\.json$",
    re.IGNORECASE,
)


def _iso_utc() -> str:
    return datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env["ELEMENTAL_NO_CLIPBOARD"] = "1"
    return env


def _run_cmd(cmd: list[str], cwd: Path, timeout: int = 120) -> tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=_clean_env(),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _expand_candidate_paths(repo_root: Path, paths: list[str] | None) -> list[str]:
    """Read-only expansion of CLI pathspecs (including dirs like `.`) into concrete relative paths."""
    cleaned = [p.strip() for p in (paths or []) if p.strip()]
    if not cleaned:
        return []
    expanded: set[str] = set(cleaned)
    proc = subprocess.run(
        ["git", "status", "--porcelain", "-z", "-uall", "--", *cleaned],
        cwd=str(repo_root),
        env=_clean_env(),
        capture_output=True,
        timeout=60,
    )
    if proc.returncode == 0 and proc.stdout:
        tokens = proc.stdout.split(b"\x00")
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            i += 1
            if len(tok) < 4:
                continue
            status = tok[:2].decode("utf-8", errors="replace")
            path_str = tok[3:].decode("utf-8", errors="replace")
            if status != "!!" and path_str:
                expanded.add(path_str)
            # Renames / copies emit an extra NUL-terminated source path
            if status[0] in ("R", "C") or status[1] in ("R", "C"):
                if i < len(tokens):
                    orig = tokens[i].decode("utf-8", errors="replace")
                    if orig:
                        expanded.add(orig)
                    i += 1
    return sorted(expanded)


def _restore_index(repo_root: Path, pre_add_tree: str | None) -> bool:
    """Cleanly restore git index to its pre-`git add` tree without touching working-tree files."""
    if pre_add_tree:
        rc, _, _ = _run_cmd(["git", "read-tree", pre_add_tree], cwd=repo_root)
        if rc == 0:
            return True
    rc_fb, _, _ = _run_cmd(["git", "reset", "--mixed", "HEAD"], cwd=repo_root)
    return rc_fb == 0


def _check_immutable_guards(repo_root: Path) -> dict[str, Any]:
    """
    Fail-closed guard integrity audit covering:
      1. Tracked unstaged diffs (`git diff`) and staged diffs/additions (`git diff --cached`),
      2. Name-level staged/unstaged status (`--name-only --diff-filter=ACMRDT`),
      3. Untracked guard files on disk verified against pinned SHA-256 baseline.
    """
    countersigned = os.environ.get("ROOT_COUNTERSIGN", "0") == "1"
    rc_w, out_w, _ = _run_cmd(["git", "diff", "--", *IMMUTABLE_GUARDS], cwd=repo_root)
    rc_s, out_s, _ = _run_cmd(["git", "diff", "--cached", "--", *IMMUTABLE_GUARDS], cwd=repo_root)
    rc_wn, out_wn, _ = _run_cmd(
        ["git", "diff", "--name-only", "--diff-filter=ACMRDT", "--", *IMMUTABLE_GUARDS],
        cwd=repo_root,
    )
    rc_sn, out_sn, _ = _run_cmd(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRDT", "--", *IMMUTABLE_GUARDS],
        cwd=repo_root,
    )
    unstaged_bytes = len(out_w.encode("utf-8"))
    staged_bytes = len(out_s.encode("utf-8"))
    unstaged_guard_files = [ln.strip() for ln in out_wn.splitlines() if ln.strip()] if rc_wn == 0 else []
    staged_guard_files = [ln.strip() for ln in out_sn.splitlines() if ln.strip()] if rc_sn == 0 else []

    untracked_violations: list[dict[str, Any]] = []
    untracked_pinned_ok: list[str] = []
    untracked_violation_bytes = 0

    for guard_rel in IMMUTABLE_GUARDS:
        rc_ls, out_ls, _ = _run_cmd(["git", "ls-files", "--", guard_rel], cwd=repo_root)
        is_tracked_in_index = (rc_ls == 0) and bool(out_ls.strip())
        if is_tracked_in_index:
            continue
        guard_path = repo_root / guard_rel
        if guard_path.is_symlink():
            untracked_violations.append({"path": guard_rel, "reason": "untracked_guard_is_symlink"})
            untracked_violation_bytes += 1
            continue
        if guard_path.is_file():
            actual_sha = _sha256_file(guard_path)
            expected_sha = IMMUTABLE_GUARD_PINNED_SHA256.get(guard_rel)
            if expected_sha and actual_sha == expected_sha:
                untracked_pinned_ok.append(guard_rel)
            else:
                untracked_violations.append(
                    {
                        "path": guard_rel,
                        "reason": "untracked_guard_sha256_mismatch",
                        "actual_sha256": actual_sha,
                        "expected_sha256": expected_sha,
                    }
                )
                untracked_violation_bytes += max(1, guard_path.stat().st_size)

    git_diff_bytes = unstaged_bytes + staged_bytes
    diff_bytes = git_diff_bytes + untracked_violation_bytes
    has_violation = (
        diff_bytes > 0
        or bool(staged_guard_files)
        or bool(unstaged_guard_files)
        or bool(untracked_violations)
    )
    cmds_ok = (rc_w == 0 and rc_s == 0 and rc_wn == 0 and rc_sn == 0)
    ok = cmds_ok and (not has_violation or countersigned)
    return {
        "ok": ok,
        "diff_bytes": diff_bytes,
        "git_diff_bytes": git_diff_bytes,
        "unstaged_bytes": unstaged_bytes,
        "staged_bytes": staged_bytes,
        "unstaged_guard_files": unstaged_guard_files,
        "staged_guard_files": staged_guard_files,
        "untracked_violations": untracked_violations,
        "untracked_pinned_ok": untracked_pinned_ok,
        "countersigned": countersigned,
        "guards": list(IMMUTABLE_GUARDS),
    }


def _select_pytest_cmd(repo_root: Path, test_files: list[str]) -> list[str] | None:
    check = subprocess.run(
        [sys.executable, "-c", "import pytest, duckdb, yaml"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    if check.returncode == 0:
        return [sys.executable, "-m", "pytest", "-q", "--tb=short", *test_files]
    for uv_cand in (Path.home() / ".local" / "bin" / "uv", Path("/opt/homebrew/bin/uv")):
        if uv_cand.is_file() and os.access(uv_cand, os.X_OK):
            return [
                str(uv_cand),
                "run",
                "--offline",
                "--with",
                "pytest",
                "--with",
                "duckdb",
                "--with",
                "pyyaml",
                "pytest",
                "-q",
                "--tb=short",
                *test_files,
            ]
    return None


def run_git_checkpoint(
    repo_root: Path = DEFAULT_REPO_ROOT,
    *,
    mode: str = "dry_run",
    message: str = "",
    paths: list[str] | None = None,
    owner: str | None = None,
    ttl_sec: float = 300.0,
    skip_pytest: bool = False,
) -> dict[str, Any]:
    """
    Execute serialized git checkpoint under Refinery `git-commit` lock.
    ALWAYS releases the lock in `finally:` if acquired by this call.
    NEVER calls `git push` or commits on `main`/`master`.
    """
    repo_root = repo_root.resolve()
    lock_dir = repo_root / "scratch" / "refinery_locks"
    leases_file = repo_root / "state" / "leases.json"
    eff_owner = (owner or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or f"git_checkpoint_{os.getpid()}").strip()

    report: dict[str, Any] = {
        "schema_version": "git_checkpoint.v1",
        "as_of_utc": _iso_utc(),
        "mode": mode,
        "repo_root": str(repo_root),
        "owner": eff_owner,
        "branch": None,
        "lock_acquired": False,
        "lock_released": False,
        "git_push_allowed": False,
        "gates": {},
        "immutable_guards_diff_bytes": None,
        "staged_files": [],
        "commit_sha": None,
        "errors": [],
        "ok": False,
    }

    if mode not in ("check", "dry_run", "commit"):
        report["errors"].append(f"Unsupported mode: {mode}")
        return report

    if mode == "commit" and not message.strip():
        report["errors"].append("COMMIT_MESSAGE_REQUIRED: --commit requires non-empty -m/--message")
        return report

    t0 = time.monotonic()
    rc_acq, acq_payload = acquire_lock(
        lock_dir,
        "git-commit",
        owner=eff_owner,
        ttl_sec=ttl_sec,
        purpose=f"git_checkpoint:{mode}",
        leases_file=leases_file,
    )
    if rc_acq != 0 or not acq_payload.get("acquired"):
        report["errors"].append(f"REFINERY_LOCK_HELD: {acq_payload.get('error') or acq_payload}")
        report["lock_detail"] = acq_payload
        return report

    report["lock_acquired"] = True
    try:
        # 1. Branch safety lock (NEVER allow commits on main/master)
        rc_br, br_out, br_err = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
        if rc_br != 0:
            report["errors"].append(f"NOT_A_GIT_REPO: {br_err}")
            return report
        branch = br_out.strip()
        report["branch"] = branch
        branch_ok = branch not in BLOCKED_BRANCHES
        report["gates"]["branch_safety"] = {"ok": branch_ok, "branch": branch}
        if not branch_ok:
            report["errors"].append(f"BRANCH_MAIN_BLOCKED: direct checkpoint on '{branch}' is forbidden")

        # 2. Immutable guard scripts 0B diff check
        guard_res = _check_immutable_guards(repo_root)
        report["gates"]["immutable_guards"] = guard_res
        report["immutable_guards_diff_bytes"] = guard_res["diff_bytes"]
        if not guard_res["ok"]:
            report["errors"].append(
                f"IMMUTABLE_GUARD_MODIFIED: {guard_res['diff_bytes']}B diff without ROOT_COUNTERSIGN=1"
            )

        # 3. Preview/check staged + expanded explicit paths for secrets, media binaries, or lockfiles
        rc_st, st_out, _ = _run_cmd(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRD"], cwd=repo_root)
        staged_existing = [ln.strip() for ln in st_out.splitlines() if ln.strip()] if rc_st == 0 else []
        expanded_paths = _expand_candidate_paths(repo_root, paths)
        candidate_staged = sorted(set(staged_existing + expanded_paths))
        bad_files = [f for f in candidate_staged if BAD_STAGED_RE.search(f)]
        report["staged_files"] = candidate_staged
        report["gates"]["secret_and_media_guard"] = {"ok": len(bad_files) == 0, "blocked_files": bad_files}
        if bad_files:
            report["errors"].append(f"SECRET_OR_MEDIA_STAGED: {bad_files}")

        # 4. Architecture & Hard-Lock Linter
        linter = repo_root / "scripts" / "station_arch_linter.py"
        if linter.is_file():
            rc_l, out_l, err_l = _run_cmd([sys.executable, str(linter)], cwd=repo_root)
            report["gates"]["station_arch_linter"] = {
                "ok": rc_l == 0,
                "rc": rc_l,
                "output": (out_l or err_l)[:300],
            }
            if rc_l != 0:
                report["errors"].append(f"ARCH_LINTER_FAILED (rc={rc_l})")
        else:
            report["gates"]["station_arch_linter"] = {"ok": True, "skipped": "not_present_in_repo"}

        # 5. Gold Replay Eval
        replay = repo_root / "evals" / "replay_eval.py"
        if replay.is_file():
            rc_r, out_r, err_r = _run_cmd([sys.executable, str(replay)], cwd=repo_root)
            report["gates"]["replay_eval"] = {
                "ok": rc_r == 0,
                "rc": rc_r,
                "output": (out_r or err_r)[:300],
            }
            if rc_r != 0:
                report["errors"].append(f"REPLAY_EVAL_FAILED (rc={rc_r})")
        else:
            report["gates"]["replay_eval"] = {"ok": True, "skipped": "not_present_in_repo"}

        # 6. Pre-commit pytest suites (if present and not --skip-pytest)
        req_tests = [
            t
            for t in (
                "tests/test_48h_attribution_lag_lock.py",
                "tests/test_no_edge_tts_native_flow_audio.py",
            )
            if (repo_root / t).is_file()
        ]
        if not skip_pytest and req_tests:
            pytest_cmd = _select_pytest_cmd(repo_root, req_tests)
            if pytest_cmd is None:
                report["gates"]["precommit_pytest"] = {"ok": False, "error": "pytest runner unavailable"}
                report["errors"].append("PRECOMMIT_PYTEST_UNAVAILABLE")
            else:
                rc_p, out_p, err_p = _run_cmd(pytest_cmd, cwd=repo_root, timeout=180)
                tail = "\n".join((out_p or err_p).splitlines()[-5:])
                report["gates"]["precommit_pytest"] = {"ok": rc_p == 0, "rc": rc_p, "output": tail[:300]}
                if rc_p != 0:
                    report["errors"].append(f"PRECOMMIT_PYTEST_FAILED (rc={rc_p})")
        else:
            report["gates"]["precommit_pytest"] = {
                "ok": True,
                "skipped": "skip_pytest_flag" if skip_pytest else "not_present_in_repo",
            }

        # 7. Commit ONLY in explicit --commit mode with 0 gate errors
        if mode == "commit" and not report["errors"]:
            pre_add_tree: str | None = None
            did_stage = False
            if paths:
                rc_wt, wt_out, _ = _run_cmd(["git", "write-tree"], cwd=repo_root)
                pre_add_tree = wt_out.strip() if (rc_wt == 0 and wt_out.strip()) else None
                rc_add, _, err_add = _run_cmd(["git", "add", "--", *paths], cwd=repo_root)
                did_stage = True
                if rc_add != 0:
                    report["index_restored"] = _restore_index(repo_root, pre_add_tree)
                    report["errors"].append(f"GIT_ADD_FAILED: {err_add}")
                    return report

            # ALWAYS re-verify the ACTUAL staged index against BOTH BAD_STAGED_RE and immutable guards
            rc_st2, st_out2, _ = _run_cmd(
                ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRD"],
                cwd=repo_root,
            )
            staged_now = [ln.strip() for ln in st_out2.splitlines() if ln.strip()] if rc_st2 == 0 else []
            bad_after_add = [f for f in staged_now if BAD_STAGED_RE.search(f)]
            post_guard = _check_immutable_guards(repo_root)
            if bad_after_add or not post_guard["ok"]:
                if did_stage:
                    report["index_restored"] = _restore_index(repo_root, pre_add_tree)
                if bad_after_add:
                    report["gates"]["secret_and_media_guard"] = {
                        "ok": False,
                        "blocked_files": bad_after_add,
                    }
                    report["errors"].append(f"SECRET_OR_MEDIA_STAGED_AFTER_ADD: {bad_after_add}")
                if not post_guard["ok"]:
                    report["gates"]["immutable_guards"] = post_guard
                    report["immutable_guards_diff_bytes"] = post_guard["diff_bytes"]
                    report["errors"].append("IMMUTABLE_GUARD_STAGED_AFTER_ADD")
                rc_post, post_out, _ = _run_cmd(
                    ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRD"],
                    cwd=repo_root,
                )
                report["staged_files"] = [ln.strip() for ln in post_out.splitlines() if ln.strip()] if rc_post == 0 else []
                return report

            report["staged_files"] = staged_now
            if not staged_now:
                report["errors"].append("NOTHING_STAGED_TO_COMMIT")
                return report
            rc_c, out_c, err_c = _run_cmd(["git", "commit", "-m", message.strip()], cwd=repo_root)
            if rc_c != 0:
                report["errors"].append(f"GIT_COMMIT_FAILED: {(err_c or out_c)[:300]}")
                return report
            rc_sha, sha_out, _ = _run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root)
            report["commit_sha"] = sha_out.strip() if rc_sha == 0 else None

        report["ok"] = len(report["errors"]) == 0
        return report
    finally:
        rc_rel, rel_payload = release_lock(
            lock_dir,
            "git-commit",
            owner=eff_owner,
            leases_file=leases_file,
        )
        report["lock_released"] = bool(rc_rel == 0 and rel_payload.get("released"))
        report["elapsed_ms"] = round((time.monotonic() - t0) * 1000.0, 1)


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")
    ap = argparse.ArgumentParser(
        description="Station v2 Serialized Git Checkpoint Helper (acquires & releases Refinery git-commit lock; never pushes)"
    )
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    mode_grp = ap.add_mutually_exclusive_group()
    mode_grp.add_argument("--check", action="store_true", help="Run all pre-commit gates under git-commit lock (read-only)")
    mode_grp.add_argument("--dry-run", action="store_true", help="Preview checkpoint + gates under git-commit lock (default)")
    mode_grp.add_argument("--commit", action="store_true", help="Execute local git commit after all gates pass (NEVER pushes)")
    ap.add_argument("-m", "--message", default="", help="Commit message (required for --commit)")
    ap.add_argument("--paths", nargs="*", default=None, help="Optional explicit file paths to stage for --commit")
    ap.add_argument("--owner", default=None, help="Refinery lock owner id")
    ap.add_argument("--ttl", type=float, default=300.0, help="Lock TTL seconds")
    ap.add_argument("--skip-pytest", action="store_true", help="Skip pre-commit pytest step (for minimal isolated repos)")
    ap.add_argument("--json", action="store_true", help="Emit JSON summary")
    args = ap.parse_args(argv)

    mode = "commit" if args.commit else ("check" if args.check else "dry_run")
    res = run_git_checkpoint(
        repo_root=args.repo_root,
        mode=mode,
        message=args.message,
        paths=args.paths,
        owner=args.owner,
        ttl_sec=args.ttl,
        skip_pytest=args.skip_pytest,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        st = "PASS" if res["ok"] else "FAIL"
        print(
            f"GIT_CHECKPOINT {st} | mode={res['mode']} branch={res['branch']} "
            f"lock_acquired={res['lock_acquired']} lock_released={res['lock_released']} "
            f"guards_diff={res['immutable_guards_diff_bytes']}B commit={res['commit_sha']}"
        )
        for err in res.get("errors", []):
            print(f"  ERROR: {err}", file=sys.stderr)
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
