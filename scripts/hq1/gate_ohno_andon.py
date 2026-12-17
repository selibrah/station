#!/usr/bin/env python3
"""gate_ohno_andon.py — Tier-0 Ohno Lean Muda, Retry-Cap, Sentinel, USB-ADB & Wi-Fi Guard Gate (15%)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq1 import (
    ACTIVE_FB_PAGES,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    is_patty_montero_resolved,
    parse_live_bios_count,
    read_json,
    read_sqlite_ro,
)

SENTINEL_TARGET_SCORE = 88
RETRY_CAP_THRESHOLD = 3
P4_USB_SSH_HOST = "jazolino-phone4-usb"


def _check_ledger_retry_loops(
    repo_root: Path,
    *,
    ledger_rows: list[dict[str, Any]] | None = None,
    day1_infra_receipt: dict[str, Any],
    p0_receipt: dict[str, Any],
    live_bios_receipt: dict[str, Any],
) -> list[dict[str, Any]]:
    loops: list[dict[str, Any]] = []
    if ledger_rows is not None:
        for row in ledger_rows:
            attempts = int(row.get("attempt_count") or 0)
            status = str(row.get("status") or "").lower()
            if attempts >= RETRY_CAP_THRESHOLD and status not in ("dead_letter", "sent", "done", "skipped"):
                loops.append(
                    {
                        "author": row.get("author") or "unknown",
                        "page_key": row.get("page_key") or "unknown",
                        "attempt_count": attempts,
                        "status": status or "pending",
                    }
                )
        return loops

    # Read-only check against any local ledger DB if present
    for db_cand in (
        repo_root / "apps" / "node-control" / "data" / "engagement_ledger.db",
        repo_root / "data" / "engagement_ledger.db",
    ):
        if db_cand.is_file():
            rows = read_sqlite_ro(
                db_cand,
                "SELECT page_key, author, status, attempt_count FROM engagement_items WHERE attempt_count >= ? AND status NOT IN ('dead_letter','sent','done','skipped')",
                (RETRY_CAP_THRESHOLD,),
            )
            loops.extend(rows)

    # Also check open P2 blocker documented in receipts until Phase-2 resolution clears it
    if not is_patty_montero_resolved(live_bios_receipt):
        for rec in (day1_infra_receipt, p0_receipt):
            blob = json.dumps(rec, ensure_ascii=False)
            m = re.search(r"Patty Montero.*?attempt_count=(\d+)", blob)
            if m and int(m.group(1)) >= RETRY_CAP_THRESHOLD:
                loops.append(
                    {
                        "author": "Patty Montero",
                        "page_key": "marisol",
                        "attempt_count": int(m.group(1)),
                        "status": "pending_c2dm_loop",
                    }
                )
                break
    return loops


def evaluate_ohno_andon(
    repo_root: Path = REPO_ROOT,
    *,
    sentinel_status: dict[str, Any] | None = None,
    sentinel_db_path: Path | None = None,
    day1_infra_receipt: dict[str, Any] | None = None,
    p0_receipt: dict[str, Any] | None = None,
    live_bios_receipt: dict[str, Any] | None = None,
    ledger_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    sent = sentinel_status if sentinel_status is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    infra = day1_infra_receipt if day1_infra_receipt is not None else read_json(repo_root / "scratch" / "day1_plumbing_infra_code_receipt.json", {})
    p0 = p0_receipt if p0_receipt is not None else read_json(repo_root / "scratch" / "fleet_p0_finish_receipt.json", {})
    live_rec = live_bios_receipt if live_bios_receipt is not None else read_json(repo_root / "scratch" / "day1_live_bios_dms_receipt.json", {})

    db_path = sentinel_db_path if sentinel_db_path is not None else (repo_root / "fleet-sentinel" / "sentinel.db")
    db_rows = read_sqlite_ro(db_path, "SELECT health_score, overall_status, ts FROM sweeps ORDER BY id DESC LIMIT 1")
    sentinel_score = int(sent.get("health_score") or (db_rows[0]["health_score"] if db_rows else 0) or 0)
    sentinel_state = str(sent.get("overall_status") or (db_rows[0]["overall_status"] if db_rows else "UNKNOWN"))

    # 1. Muda: approved m43d Bios vs live deployed
    deployed_bios = parse_live_bios_count(live_rec)
    muda_unshipped = len(ACTIVE_FB_PAGES) - min(len(ACTIVE_FB_PAGES), deployed_bios)

    # 2. Retry cap infinite loops (attempt_count >= 3)
    retry_loops = _check_ledger_retry_loops(
        repo_root,
        ledger_rows=ledger_rows,
        day1_infra_receipt=infra,
        p0_receipt=p0,
        live_bios_receipt=live_rec,
    )

    # 3. P4 USB control plane + P2/P4 wifi_on == 0
    phones = {str(p.get("id") or ""): p for p in (sent.get("phones") or []) if isinstance(p, dict)}
    p2_phone = phones.get("phone2") or {}
    p4_phone = phones.get("phone4") or {}

    p4_ssh_host = str(p4_phone.get("ssh_host") or (infra.get("sentinel_score_after") or {}).get("p4_ssh_host") or "")
    p4_usb_ok = p4_ssh_host == P4_USB_SSH_HOST

    p2_wifi_on = infra.get("p2_wifi_on")
    if p2_wifi_on is None:
        p2_wifi_on = 0 if ((p2_phone.get("sim_status") or {}).get("connection_type") == "4g_sim" and (p2_phone.get("telephony") or {}).get("data_state") == "connected") else None
    p4_wifi_on = infra.get("p4_wifi_on")
    if p4_wifi_on is None:
        p4_wifi_on = 0 if ((p4_phone.get("sim_status") or {}).get("connection_type") == "4g_sim" and (p4_phone.get("telephony") or {}).get("data_state") == "connected") else None

    wifi_lock_ok = (p2_wifi_on == 0) and (p4_wifi_on == 0)

    # 4. Binary / parity drift == 0
    deploy_apply = str((infra.get("deploy_gate_status") or {}).get("apply_p1_p2_p4") or "")
    parity_str = str((infra.get("deploy_gate_status") or {}).get("check_fleet_parity") or (p0.get("verification_runs") or {}).get("p4_restart_and_parity") or "")
    drift_ok = ("drift=0" in deploy_apply or "drift=0" in parity_str) and ("drift=1" not in parity_str) and ("apple_junk=0" in parity_str or not parity_str)

    failing_items: list[dict[str, Any]] = []
    andon_reasons: list[str] = []

    if not wifi_lock_ok:
        andon_reasons.append(f"WIFI_HARD_LOCK_BREACH(p2={p2_wifi_on},p4={p4_wifi_on})")
        failing_items.append(
            {
                "code": "ANDON_WIFI_HARD_LOCK_BREACH",
                "severity": "CRITICAL",
                "detail": f"P2/P4 wifi_on must be 0 (p2={p2_wifi_on}, p4={p4_wifi_on}).",
                "owner": "Ohno",
            }
        )
    if not p4_usb_ok:
        andon_reasons.append(f"P4_USB_CONTROL_PLANE_MISSING({p4_ssh_host})")
        failing_items.append(
            {
                "code": "ANDON_P4_NOT_ON_USB_ADB",
                "severity": "CRITICAL",
                "detail": f"P4 ssh_host={p4_ssh_host!r}, expected {P4_USB_SSH_HOST!r}.",
                "owner": "Ohno",
            }
        )
    if retry_loops:
        andon_reasons.append(f"BLOCK4_RETRY_CAP_LOOP({len(retry_loops)})")
        failing_items.append(
            {
                "code": "ANDON_RETRY_CAP_LOOP",
                "severity": "HIGH",
                "detail": f"block4 retry loop >= {RETRY_CAP_THRESHOLD} attempts detected: {retry_loops}.",
                "owner": "Ohno",
            }
        )
    if muda_unshipped > 0:
        andon_reasons.append(f"UNSHIPPED_M43D_MUDA({muda_unshipped}/9)")
        failing_items.append(
            {
                "code": "ANDON_UNSHIPPED_M43D_MUDA",
                "severity": "HIGH",
                "detail": f"Inventory Muda: {muda_unshipped}/9 approved m43d Bios sitting in JSON unshipped to live FB pages.",
                "owner": "Ohno",
            }
        )
    if sentinel_score < SENTINEL_TARGET_SCORE:
        failing_items.append(
            {
                "code": "SENTINEL_BELOW_88",
                "severity": "MEDIUM" if sentinel_score >= 80 else "HIGH",
                "detail": f"Sentinel :8805 health_score={sentinel_score} ({sentinel_state}) < {SENTINEL_TARGET_SCORE} target.",
                "owner": "Ohno",
            }
        )
    if not drift_ok:
        andon_reasons.append("FLEET_PARITY_DRIFT")
        failing_items.append(
            {
                "code": "ANDON_BINARY_PARITY_DRIFT",
                "severity": "CRITICAL",
                "detail": "Fleet parity check did not confirm 0 drift across P1/P2/P4.",
                "owner": "Ohno",
            }
        )

    andon_cord_pulled = len(andon_reasons) > 0

    infra_pts = (15.0 if wifi_lock_ok else 0.0) + (15.0 if p4_usb_ok else 0.0) + (15.0 if drift_ok else 0.0)
    sentinel_pts = 20.0 * min(1.0, sentinel_score / float(SENTINEL_TARGET_SCORE))
    muda_pts = 20.0 * (deployed_bios / len(ACTIVE_FB_PAGES))
    retry_pts = 15.0 if not retry_loops else 0.0
    score = clamp_score(infra_pts + sentinel_pts + muda_pts + retry_pts)
    if not wifi_lock_ok or not drift_ok:
        score = min(score, 35.0)

    status = "FAIL" if (not wifi_lock_ok or not p4_usb_ok or not drift_ok or score < 50.0) else ("PASS" if not andon_cord_pulled and sentinel_score >= SENTINEL_TARGET_SCORE else "WARN")

    return build_gate_result(
        agent="Ohno",
        gate_id="gate_ohno_andon",
        weight=GATE_WEIGHTS["Ohno"],
        score=score,
        status=status,
        veto=andon_cord_pulled,
        checks={
            "andon_cord_pulled": andon_cord_pulled,
            "zero_muda_9_of_9_shipped": muda_unshipped == 0,
            "zero_retry_cap_loops": len(retry_loops) == 0,
            "sentinel_ge_88": sentinel_score >= SENTINEL_TARGET_SCORE,
            "p4_usb_control_plane_ok": p4_usb_ok,
            "p2_p4_wifi_on_0": wifi_lock_ok,
            "zero_parity_drift": drift_ok,
        },
        failing_items=failing_items,
        metrics={
            "andon_cord_pulled": andon_cord_pulled,
            "andon_reasons": andon_reasons,
            "muda_unshipped_pages": muda_unshipped,
            "retry_loops": retry_loops,
            "sentinel_health_score": sentinel_score,
            "sentinel_overall_status": sentinel_state,
            "sentinel_target": SENTINEL_TARGET_SCORE,
            "p4_ssh_host": p4_ssh_host,
            "p2_wifi_on": p2_wifi_on,
            "p4_wifi_on": p4_wifi_on,
            "parity_drift_zero": drift_ok,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Ohno Lean Muda & Andon Cord Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_ohno_andon()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(f"Ohno Gate: {res['score']}/100 ({res['status']}) | andon={m['andon_cord_pulled']} sentinel={m['sentinel_health_score']} muda={m['muda_unshipped_pages']}/9")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
