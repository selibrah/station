#!/usr/bin/env python3
"""Air-Gapped 4G Cellular OPSEC Linter & Runtime Guard (Zero-Token Tier-0).

Enforces the Hard OPSEC Iron Law:
  - Phone #2 accounts (`elena`, `hector`, `marisol`) and future Phone #3 accounts MUST NEVER
    appear in Mac / Home-Wi-Fi browser configs, Phone #1 ManyChat phase-2 allowlists,
    or live Casablanca LinkTw.in HTTP GET probe paths.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

PHONE1_WIFI_ACCOUNTS = frozenset({"sofia", "sofia_ig", "carlos", "lupita"})
PHONE2_4G_AIRGAP_ACCOUNTS = frozenset({"elena", "hector", "marisol"})


def assert_account_allowed_on_host(page_key: str, *, host_zone: str) -> tuple[bool, str]:
    """Fail-closed OPSEC gate: reject any Meta/FB/IG browser action for Phone #2 on Mac/Home-Wi-Fi."""
    pk = str(page_key or "").strip().lower()
    zone = str(host_zone or "").strip().lower()
    if zone in ("mac", "home_wifi", "phone1", "s20fe", "station_cdp"):
        if pk in PHONE2_4G_AIRGAP_ACCOUNTS:
            return (
                False,
                f"OPSEC_VIOLATION: Air-gapped 4G account '{pk}' is strictly forbidden on host_zone='{zone}'!",
            )
    if zone in ("phone2", "redmi13c_4g"):
        if pk in PHONE1_WIFI_ACCOUNTS:
            return (
                False,
                f"OPSEC_VIOLATION: Phone #1 Wi-Fi account '{pk}' is strictly forbidden on host_zone='{zone}'!",
            )
    return True, "ok"


def audit_airgap_invariants(
    *,
    phase2_allowed_pages: list[str] | None = None,
    mac_browser_pages: list[str] | None = None,
    check_linktwin_guard: bool = True,
) -> dict[str, Any]:
    """Run static & config OPSEC checks verifying clean separation between Wi-Fi and 4G zones."""
    violations: list[str] = []

    for pk in (phase2_allowed_pages or []):
        ok, msg = assert_account_allowed_on_host(pk, host_zone="phone1")
        if not ok:
            violations.append(f"phase2_manychat: {msg}")

    for pk in (mac_browser_pages or []):
        ok, msg = assert_account_allowed_on_host(pk, host_zone="mac")
        if not ok:
            violations.append(f"mac_browser: {msg}")

    if check_linktwin_guard:
        import block5_links  # noqa: PLC0415

        res = block5_links.verify_shortlink_health("https://linktw.in/lpsneg")
        if res.get("method") != "blocked_phantom_click_guard":
            violations.append(
                f"linktwin_probe_leak: verify_shortlink_health did not block live GET (method={res.get('method')})"
            )

    return {
        "ok": len(violations) == 0,
        "violations": violations,
        "wifi_zone": sorted(PHONE1_WIFI_ACCOUNTS),
        "cellular_4g_airgap_zone": sorted(PHONE2_4G_AIRGAP_ACCOUNTS),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Air-Gapped 4G OPSEC Auditor")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    rep = audit_airgap_invariants()
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(f"OPSEC_AIRGAP ok={rep['ok']} violations={len(rep['violations'])}")
        for v in rep["violations"]:
            print("  FAIL:", v)
    return 0 if rep["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
