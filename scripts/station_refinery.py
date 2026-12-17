#!/usr/bin/env python3
"""
station_refinery.py — Yegge Refinery Atomic `flock` Serialized Lock Manager CLI.

Prevents concurrent agent collisions across physical phones, Chrome CDP profiles,
git commits, and Block 7 scheduling queues. Supports atomic acquire, release, status,
and automatic stale-TTL recovery with zero external dependencies.

Managed resources:
  P1, P2, P4, chrome-19922, git-commit, block7-schedule
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK_DIR = DEFAULT_REPO_ROOT / "scratch" / "refinery_locks"
MANAGED_RESOURCES = ("P1", "P2", "P4", "chrome-19922", "git-commit", "block7-schedule")


def _lock_paths(lock_dir: Path, resource: str) -> tuple[Path, Path]:
    safe = resource.replace("/", "_")
    return lock_dir / f"{safe}.flock", lock_dir / f"{safe}.lock.json"


def _read_meta(meta_path: Path) -> dict[str, Any] | None:
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_meta_atomic(meta_path: Path, payload: dict[str, Any]) -> None:
    tmp = meta_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, meta_path)


def acquire_lock(
    lock_dir: Path,
    resource: str,
    *,
    owner: str,
    ttl_sec: float = 300.0,
    purpose: str = "",
) -> tuple[int, dict[str, Any]]:
    if resource not in MANAGED_RESOURCES:
        return 2, {"ok": False, "acquired": False, "error": f"Unknown resource '{resource}'", "managed": list(MANAGED_RESOURCES)}
    if ttl_sec <= 0:
        return 2, {"ok": False, "acquired": False, "error": "ttl_sec must be > 0"}

    lock_dir.mkdir(parents=True, exist_ok=True)
    flock_path, meta_path = _lock_paths(lock_dir, resource)
    now = time.time()

    with open(flock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            existing = _read_meta(meta_path)
            recovered_stale = False
            refreshed = False

            if existing is not None:
                exp = float(existing.get("expires_at_ts") or 0.0)
                holder = str(existing.get("owner") or "")
                if exp > now and holder and holder != owner:
                    return 2, {
                        "ok": False,
                        "acquired": False,
                        "reason": "LOCK_HELD",
                        "resource": resource,
                        "holder": holder,
                        "holder_pid": existing.get("pid"),
                        "purpose": existing.get("purpose", ""),
                        "ttl_remaining_sec": round(exp - now, 2),
                    }
                if holder == owner and exp > now:
                    refreshed = True
                elif exp <= now:
                    recovered_stale = True

            record = {
                "resource": resource,
                "owner": owner,
                "pid": os.getpid(),
                "purpose": purpose,
                "acquired_at_ts": round(now, 3),
                "expires_at_ts": round(now + ttl_sec, 3),
                "ttl_sec": ttl_sec,
            }
            _write_meta_atomic(meta_path, record)
            return 0, {
                "ok": True,
                "acquired": True,
                "refreshed": refreshed,
                "recovered_stale": recovered_stale,
                **record,
            }
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def release_lock(
    lock_dir: Path,
    resource: str,
    *,
    owner: str,
    force: bool = False,
) -> tuple[int, dict[str, Any]]:
    if resource not in MANAGED_RESOURCES:
        return 2, {"ok": False, "released": False, "error": f"Unknown resource '{resource}'"}

    lock_dir.mkdir(parents=True, exist_ok=True)
    flock_path, meta_path = _lock_paths(lock_dir, resource)

    with open(flock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            existing = _read_meta(meta_path)
            if existing is None:
                return 0, {"ok": True, "released": True, "already_free": True, "resource": resource}
            holder = str(existing.get("owner") or "")
            if not force and holder and holder != owner:
                return 2, {
                    "ok": False,
                    "released": False,
                    "reason": "NOT_OWNER",
                    "resource": resource,
                    "holder": holder,
                    "requested_owner": owner,
                }
            meta_path.unlink(missing_ok=True)
            return 0, {"ok": True, "released": True, "forced": force, "resource": resource, "previous_owner": holder}
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def status_locks(lock_dir: Path, resource: str | None = None) -> tuple[int, dict[str, Any]]:
    targets = [resource] if resource else list(MANAGED_RESOURCES)
    for r in targets:
        if r not in MANAGED_RESOURCES:
            return 2, {"ok": False, "error": f"Unknown resource '{r}'", "managed": list(MANAGED_RESOURCES)}

    now = time.time()
    out: dict[str, dict[str, Any]] = {}
    for r in targets:
        _, meta_path = _lock_paths(lock_dir, r)
        existing = _read_meta(meta_path)
        if existing is None:
            out[r] = {"state": "FREE", "owner": None, "ttl_remaining_sec": 0.0, "purpose": ""}
        else:
            exp = float(existing.get("expires_at_ts") or 0.0)
            rem = round(exp - now, 2)
            state = "HELD" if rem > 0 else "STALE_EXPIRED"
            out[r] = {
                "state": state,
                "owner": existing.get("owner"),
                "pid": existing.get("pid"),
                "ttl_remaining_sec": max(0.0, rem),
                "purpose": existing.get("purpose", ""),
            }
    return 0, {"ok": True, "lock_dir": str(lock_dir), "resources": out}


def main() -> int:
    ap = argparse.ArgumentParser(description="Station v2 Refinery Atomic flock Lock Manager")
    ap.add_argument("--lock-dir", type=Path, default=DEFAULT_LOCK_DIR)
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_acq = sub.add_parser("acquire", help="Atomically acquire a resource lock")
    p_acq.add_argument("resource", choices=MANAGED_RESOURCES)
    p_acq.add_argument("--owner", required=True)
    p_acq.add_argument("--ttl", type=float, default=300.0)
    p_acq.add_argument("--purpose", default="")

    p_rel = sub.add_parser("release", help="Release a held resource lock")
    p_rel.add_argument("resource", choices=MANAGED_RESOURCES)
    p_rel.add_argument("--owner", required=True)
    p_rel.add_argument("--force", action="store_true")

    p_st = sub.add_parser("status", help="Inspect lock status")
    p_st.add_argument("resource", nargs="?", default=None)

    args = ap.parse_args()
    lock_dir = args.lock_dir.resolve()

    if args.cmd == "acquire":
        rc, payload = acquire_lock(lock_dir, args.resource, owner=args.owner, ttl_sec=args.ttl, purpose=args.purpose)
    elif args.cmd == "release":
        rc, payload = release_lock(lock_dir, args.resource, owner=args.owner, force=args.force)
    else:
        rc, payload = status_locks(lock_dir, resource=args.resource)

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        if args.cmd == "status":
            for r, info in payload.get("resources", {}).items():
                print(f"{r:16s} {info['state']:13s} owner={info['owner'] or '-'} ttl={info['ttl_remaining_sec']}s {info['purpose']}")
        else:
            print(json.dumps(payload))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
