#!/usr/bin/env python3
"""Layer 4 — Post-Deploy Read-Only Live Canary Verification Across Both Phone Nodes.

STRICTLY READ-ONLY (0 clicks, 0 sends, 0 Facebook writes -> 0% Meta ban risk).
Verifies after every deploy:
  1. Both Phone #1 (S20 FE) and Phone #2 (Redmi 13C) respond HTTP 200 on /api/v1/health.
  2. Live Block 4 status exposes current `classifier_version` and ZERO critical canary alerts.
  3. Phone #2 maintains strict 3-page custom roster lock (['elena', 'hector', 'marisol']).
  4. /api/v1/reels/fleet unifies all 6 accounts and exposes `skip_summary`/`reason` on skipped rows.
"""
from __future__ import annotations

import json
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
        "base_url": "https://jazolino-pocket.taile2f93c.ts.net/node-control",
        "expected_roster": ["sofia", "carlos", "lupita"],
    },
    {
        "name": "Phone #2 (jazolino-phone2)",
        "base_url": "https://jazolino-phone2.taile2f93c.ts.net/node-control",
        "expected_roster": ["elena", "hector", "marisol"],
    },
]


def _get_json(url: str, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} on {url}")
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    expected_ver = intent_classifier.CLASSIFIER_VERSION
    failures: list[str] = []

    for node in NODES:
        name = node["name"]
        base = node["base_url"]
        print(f"=== Canary Check: {name} ===")
        try:
            health = _get_json(f"{base}/api/v1/health")
            if not health.get("ok"):
                failures.append(f"{name}: /api/v1/health ok!=True")
            else:
                print(f"  [OK] health: pid={health.get('pid')} uptime={health.get('uptime_sec')}s")
        except Exception as exc:
            failures.append(f"{name}: /api/v1/health failed: {exc}")
            continue

        try:
            b4 = _get_json(f"{base}/api/v1/block4/status")
            auto = b4.get("auto_comments") or {}
            ver = auto.get("classifier_version") or ""
            canary = auto.get("canary") or {}
            if ver != expected_ver:
                failures.append(f"{name}: classifier_version mismatch ({ver!r} != {expected_ver!r})")
            else:
                print(f"  [OK] classifier_version={ver}")
            if canary.get("severity") == "critical":
                failures.append(f"{name}: CRITICAL Block 4 canary alert: {canary.get('alerts')}")
            else:
                print(f"  [OK] canary_severity={canary.get('severity', 'idle')}")
        except Exception as exc:
            failures.append(f"{name}: /api/v1/block4/status failed: {exc}")

        try:
            pages_resp = _get_json(f"{base}/api/v1/pages")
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

    # Fleet unified check from Phone #1
    print("=== Fleet Reels Check (All 6 Accounts) ===")
    try:
        fleet = _get_json(f"{NODES[0]['base_url']}/api/v1/reels/fleet", timeout=25.0)
        accs = fleet.get("accounts") or []
        if len(accs) < 6:
            failures.append(f"Fleet reels returned {len(accs)} accounts (< 6)")
        else:
            skipped_with_reason = 0
            skipped_total = 0
            for a in accs:
                all_c = list(a.get("unmatched_comments") or [])
                for v in a.get("videos") or []:
                    all_c.extend(v.get("comments_list") or [])
                for c in all_c:
                    if str(c.get("status") or "").lower() == "skipped":
                        skipped_total += 1
                        if str(c.get("reason") or c.get("skip_summary") or "").strip():
                            skipped_with_reason += 1
            print(f"  [OK] fleet accounts={len(accs)}, skipped_with_reason={skipped_with_reason}/{skipped_total}")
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
