#!/usr/bin/env python3
"""Read-Only Tier-0 Cross-Node Fleet Parity & Hygiene Auditor (Mac <-> Phone #1 <-> Phone #2).

Strictly read-only over Tailscale SSH — safe to run anytime including during a 72h live freeze.
Checks:
  1. SHA-256 parity of production code files (*.py, *.js, *.mjs, *.sh) across Mac and remote nodes.
  2. macOS AppleDouble (._*) junk file contamination.
  3. Empty orphan SQLite files (e.g. data/engagement_ledger.db with 0 tables).
  4. Canonical 7-slug LinkTw.in parity in block5_links.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parents[1]
EXCLUDE_DIRS = {"data", "logs", "__pycache__", ".pytest_cache", "node_modules", ".git", "venv", ".venv", "tests"}
CODE_EXTS = (".py", ".js", ".mjs", ".sh")
REQUIRED_SLUGS = ("sofia", "sofia_ig", "carlos", "lupita", "elena", "hector", "marisol")

REMOTE_SCAN_PY = r"""
import hashlib, json, os, sqlite3
from pathlib import Path

ex = {"data", "logs", "__pycache__", ".pytest_cache", "node_modules", ".git", "venv", ".venv", "tests"}
hashes = {}
apple_junk = []
for dp, dns, fns in os.walk("."):
    dns[:] = sorted(d for d in dns if d not in ex)
    for f in sorted(fns):
        rel = os.path.join(dp, f)[2:]
        if f.startswith("._"):
            apple_junk.append(rel)
            continue
        if f.endswith((".py", ".js", ".mjs", ".sh")):
            try:
                hashes[rel] = hashlib.sha256(open(rel, "rb").read()).hexdigest()[:12]
            except Exception as exc:
                hashes[rel] = f"ERR:{exc}"

orphan_dbs = []
data_dir = Path("data")
if data_dir.is_dir():
    for dbp in sorted(data_dir.glob("*.db")):
        try:
            con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
            tabs = con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            con.close()
            if len(tabs) == 0:
                orphan_dbs.append(dbp.name)
        except Exception:
            pass

print(json.dumps({"hashes": hashes, "apple_junk": apple_junk, "orphan_dbs": orphan_dbs}))
"""


def scan_local_repo(root: Path = APP_DIR) -> dict[str, Any]:
    hashes: dict[str, str] = {}
    apple_junk: list[str] = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in EXCLUDE_DIRS)
        for f in sorted(fns):
            full = Path(dp) / f
            rel = full.relative_to(root).as_posix()
            if f.startswith("._"):
                apple_junk.append(rel)
                continue
            if f.endswith(CODE_EXTS):
                hashes[rel] = hashlib.sha256(full.read_bytes()).hexdigest()[:12]
    return {"hashes": hashes, "apple_junk": apple_junk}


def scan_remote_node(host: str, remote_dir: str = "~/station-node-control", timeout: int = 20) -> dict[str, Any]:
    try:
        res = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host, f"cd {remote_dir} && python3 -"],
            input=REMOTE_SCAN_PY,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if res.returncode != 0:
            return {"ok": False, "error": (res.stderr or res.stdout).strip()[:200]}
        parsed = json.loads(res.stdout.strip())
        parsed["ok"] = True
        return parsed
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


def diff_hash_maps(local_map: dict[str, str], remote_map: dict[str, str], label: str) -> dict[str, Any]:
    same = sorted(k for k in local_map if remote_map.get(k) == local_map[k])
    drift = sorted(
        (
            {"file": k, "local": local_map[k], "remote": remote_map[k]}
            for k in local_map
            if k in remote_map and remote_map[k] != local_map[k]
        ),
        key=lambda x: x["file"],
    )
    only_local = sorted(k for k in local_map if k not in remote_map)
    only_remote = sorted(k for k in remote_map if k not in local_map)
    return {
        "node": label,
        "same_count": len(same),
        "drift_count": len(drift),
        "drift": drift,
        "only_local": only_local,
        "only_remote": only_remote,
    }


def check_local_canonical_slugs(root: Path = APP_DIR) -> dict[str, Any]:
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import block5_links  # noqa: PLC0415

    slugs = dict(getattr(block5_links, "CANONICAL_PAGE_BIO_SLUGS", {}))
    missing = [k for k in REQUIRED_SLUGS if k not in slugs]
    return {"ok": len(missing) == 0, "slugs": slugs, "missing": missing}


def run_parity_audit(hosts: list[tuple[str, str]] | None = None, *, offline_only: bool = False) -> dict[str, Any]:
    local = scan_local_repo(APP_DIR)
    slug_chk = check_local_canonical_slugs(APP_DIR)
    report: dict[str, Any] = {
        "ok": slug_chk["ok"] and len(local["apple_junk"]) == 0,
        "local_files": len(local["hashes"]),
        "local_apple_junk": local["apple_junk"],
        "canonical_slugs": slug_chk,
        "nodes": {},
    }
    if offline_only:
        return report

    targets = hosts or [
        ("phone1", "jazolino-s20fe"),
        ("phone2", "jazolino-phone2"),
    ]
    for label, host in targets:
        rem = scan_remote_node(host)
        if not rem.get("ok"):
            report["nodes"][label] = rem
            report["ok"] = False
            continue
        diff = diff_hash_maps(local["hashes"], rem["hashes"], label)
        diff["apple_junk_count"] = len(rem.get("apple_junk") or [])
        diff["apple_junk"] = rem.get("apple_junk") or []
        diff["orphan_dbs"] = rem.get("orphan_dbs") or []
        diff["in_parity"] = (diff["drift_count"] == 0 and diff["apple_junk_count"] == 0)
        if not diff["in_parity"]:
            report["ok"] = False
        report["nodes"][label] = diff
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only cross-node parity and hygiene auditor")
    ap.add_argument("--offline", action="store_true", help="Audit local Mac repo only (skip SSH)")
    ap.add_argument("--json", action="store_true", help="Emit full JSON output")
    args = ap.parse_args()
    rep = run_parity_audit(offline_only=args.offline)
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(
            f"LOCAL: {rep['local_files']} files | slugs_ok={rep['canonical_slugs']['ok']} "
            f"| local_junk={len(rep['local_apple_junk'])}"
        )
        for label, node in rep["nodes"].items():
            if not node.get("ok", True):
                print(f"  {label}: ERROR {node.get('error')}")
            else:
                print(
                    f"  {label}: same={node['same_count']} drift={node['drift_count']} "
                    f"apple_junk={node['apple_junk_count']} orphan_dbs={node['orphan_dbs']}"
                )
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
