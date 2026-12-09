#!/usr/bin/env python3
"""Layer 4 — Post-Deploy Read-Only Live Canary Verification Across Both Phone Nodes.

STRICTLY READ-ONLY (0 clicks, 0 sends, 0 Facebook writes -> 0% Meta ban risk).
Never logs, prints, or transmits secrets; authenticates locally on-node via SSH.

Verifies after every deploy:
  1. Both Phone #1 (S20 FE) and Phone #2 (Redmi 13C) respond HTTP 200 on public Tailscale /api/v1/health.
  2. Live Block 4 status exposes current `classifier_version` and ZERO critical canary alerts.
  3. Phone #2 maintains strict 3-page custom roster lock (['elena', 'hector', 'marisol']) & Phone #1 ['carlos', 'lupita', 'sofia'].
  4. /api/v1/reels/fleet unifies all 6 accounts and exposes `reason` / `skip_summary` on skipped comments.
"""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import intent_classifier  # noqa: E402

NODES = [
    {
        "name": "Phone #1 (jazolino-s20fe)",
        "ssh_host": "jazolino-s20fe",
        "public_health_url": "https://jazolino-pocket.taile2f93c.ts.net/node-control/api/v1/health",
        "expected_roster": ["sofia", "carlos", "lupita"],
    },
    {
        "name": "Phone #2 (jazolino-phone2)",
        "ssh_host": "jazolino-phone2",
        "public_health_url": "https://jazolino-phone2.taile2f93c.ts.net/node-control/api/v1/health",
        "expected_roster": ["elena", "hector", "marisol"],
    },
]

_REMOTE_PROBE_PY = r"""
import json, pathlib, sys, urllib.request

path = sys.argv[1]
headers = {"Accept": "application/json"}
for cand in [
    pathlib.Path.home() / "station-node-control" / "data" / "auth.json",
    pathlib.Path.home() / "station-node-control" / "data" / "passphrase.txt",
]:
    if cand.exists():
        try:
            raw = cand.read_text(encoding="utf-8").strip()
            if cand.suffix == ".json":
                obj = json.loads(raw)
                tok = obj.get("token") or obj.get("bearer") or obj.get("passphrase") or ""
            else:
                tok = raw
            if tok:
                headers["Authorization"] = f"Bearer {tok}"
                break
        except Exception:
            pass

req = urllib.request.Request(f"http://127.0.0.1:19840{path}", headers=headers)
with urllib.request.urlopen(req, timeout=25.0) as resp:
    sys.stdout.write(resp.read().decode("utf-8"))
"""


def _public_get_json(url: str, timeout: float = 12.0) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} on {url}")
        return json.loads(resp.read().decode("utf-8"))


def _node_local_get_json(ssh_host: str, path: str) -> dict:
    proc = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=8", ssh_host, f"python3 - {shlex.quote(path)}"],
        input=_REMOTE_PROBE_PY,
        text=True,
        capture_output=True,
        timeout=35,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"SSH local probe {path} failed: {(proc.stderr or proc.stdout).strip()[:200]}")
    return json.loads(proc.stdout)


def main() -> int:
    expected_ver = intent_classifier.CLASSIFIER_VERSION
    failures: list[str] = []

    for node in NODES:
        name = node["name"]
        ssh_host = node["ssh_host"]
        print(f"=== Canary Check: {name} ===")
        try:
            health = _public_get_json(node["public_health_url"])
            if not health.get("ok"):
                failures.append(f"{name}: public /api/v1/health ok!=True")
            else:
                print(f"  [OK] public TLS health: ok=True")
        except Exception as exc:
            failures.append(f"{name}: public /api/v1/health failed: {exc}")
            continue

        try:
            b4 = _node_local_get_json(ssh_host, "/api/v1/block4/status")
            auto = b4.get("auto_comments") or {}
            ver = auto.get("classifier_version") or ""
            canary = auto.get("canary") or {}
            cfg = auto.get("config") or {}
            if ver != expected_ver:
                failures.append(f"{name}: classifier_version mismatch ({ver!r} != {expected_ver!r})")
            else:
                print(f"  [OK] classifier_version={ver} (max_posts_check={cfg.get('max_posts_check')})")
            if canary.get("severity") == "critical":
                failures.append(f"{name}: CRITICAL Block 4 canary alert: {canary.get('alerts')}")
            else:
                print(f"  [OK] canary_severity={canary.get('severity', 'idle')}")
        except Exception as exc:
            failures.append(f"{name}: /api/v1/block4/status failed: {exc}")

        try:
            pages_resp = _node_local_get_json(ssh_host, "/api/v1/pages")
            keys = sorted(
                str(p.get("page_key") or "").strip().lower()
                for p in (pages_resp.get("pages") or [])
                if p.get("enabled", True)
            )
            exp = sorted(node["expected_roster"])
            if keys != exp:
                failures.append(f"{name}: roster mismatch ({keys} != {exp})")
            else:
                print(f"  [OK] roster={keys}")
        except Exception as exc:
            failures.append(f"{name}: /api/v1/pages failed: {exc}")

        try:
            p2 = _node_local_get_json(ssh_host, "/api/v1/phase2/status")
            creds = p2.get("credentials") or {}
            if not (p2.get("ok") and creds.get("secret_configured") and creds.get("verify_token_configured")):
                failures.append(f"{name}: /api/v1/phase2/status credentials not ready")
            else:
                print(f"  [OK] phase2_ready: secret_fp={creds.get('secret_fingerprint')} pages={len(p2.get('pages') or [])}")
        except Exception as exc:
            failures.append(f"{name}: /api/v1/phase2/status failed: {exc}")

    # Phase 2 Sofia Preflight check on Phone #1
    print("=== Phase 2 Sofia Preflight Check ===")
    try:
        pre = _node_local_get_json(NODES[0]["ssh_host"], "/api/v1/phase2/preflight?page=sofia&mode=manychat_webhook")
        if not pre.get("ready"):
            failures.append(f"Sofia Phase 2 preflight NOT ready: {pre.get('checks')}")
        else:
            print(f"  [OK] sofia_preflight: ready=True checks={len(pre.get('checks') or [])}/5 faq_len={pre.get('pinned_faq', {}).get('char_count')}")
    except Exception as exc:
        failures.append(f"Sofia Phase 2 preflight failed: {exc}")

    print("=== Fleet Reels Check (All 6 Accounts) ===")
    try:
        fleet = _node_local_get_json(NODES[0]["ssh_host"], "/api/v1/reels/fleet")
        accs = fleet.get("accounts") or []
        if len(accs) < 6:
            failures.append(f"Fleet reels returned {len(accs)} accounts (< 6)")
        else:
            skipped_with_reason = 0
            skipped_total = 0
            waiting_total = 0
            for a in accs:
                all_c = list(a.get("unmatched_comments") or [])
                for v in a.get("videos") or []:
                    all_c.extend(v.get("comments_list") or [])
                for c in all_c:
                    st = str(c.get("status") or "").lower()
                    if st == "skipped":
                        skipped_total += 1
                        if str(c.get("reason") or c.get("skip_summary") or "").strip():
                            skipped_with_reason += 1
                    elif st == "waiting":
                        waiting_total += 1
            print(
                f"  [OK] fleet accounts={len(accs)}, waiting={waiting_total}, "
                f"skipped_with_reason={skipped_with_reason}/{skipped_total}"
            )
            if skipped_total > 0 and skipped_with_reason == 0:
                failures.append("Fleet reels skipped rows missing reason/skip_summary!")
    except Exception as exc:
        failures.append(f"Fleet reels failed: {exc}")

    if failures:
        print("\nCANARY FAILED:")
        for f in failures:
            print("  -", f)
        return 1
    print("\nALL POST-DEPLOY READ-ONLY CANARIES PASSED (0 FACEBOOK WRITES)!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
