#!/usr/bin/env python3
"""gate_schneier_opsec_isolation.py — Tier-0 Bruce Schneier Blast-Radius OpSec & Isolation Gate (15%).

Strictly enforces technical-only P2/P4 monitoring (wifi_on == 0, 4G, GeckoView, isolation).
Never reads or emits non-technical carrier ID or desk photo reminders.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import (
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    REPO_ROOT,
    build_gate_result,
    check_morocco_dev_clicks_lock,
    clamp_score,
    flatten_scheduled_posts,
    load_block7_schedules,
    read_json,
    read_text,
    scan_maya_hits,
)


def evaluate_schneier_opsec_isolation(
    repo_root: Path = REPO_ROOT,
    *,
    m53_receipt: dict[str, Any] | None = None,
    day1_receipt: dict[str, Any] | None = None,
    immune_status: dict[str, Any] | None = None,
    circuit_breaker: dict[str, Any] | None = None,
    lab_registry: dict[str, Any] | None = None,
    warmups_receipt: dict[str, Any] | None = None,
    waterfall: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    linktwin_audit: dict[str, Any] | None = None,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
    flow_driver_text: str | None = None,
    extra_distribution_items: list[dict[str, Any]] | None = None,
    opsec_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    m53 = m53_receipt if m53_receipt is not None else read_json(repo_root / "scratch" / "m53_low_data_layer2_receipt.json", {})
    d1 = day1_receipt if day1_receipt is not None else read_json(repo_root / "scratch" / "day1_live_bios_dms_receipt.json", {})
    imm = immune_status if immune_status is not None else read_json(repo_root / "plans" / "immune_status.json", {})
    cb = circuit_breaker if circuit_breaker is not None else read_json(repo_root / "data" / "immune_circuit_breaker.json", {})
    reg = lab_registry if lab_registry is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    warm = warmups_receipt if warmups_receipt is not None else read_json(repo_root / "scratch" / "dec16_warmups_receipt.json", {})
    wf = waterfall if waterfall is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    lt_aud = linktwin_audit if linktwin_audit is not None else read_json(repo_root / "scratch" / "linktwin_audit_48h.json", {})
    sched = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)
    drv_txt = flow_driver_text if flow_driver_text is not None else read_text(repo_root / "scripts" / "clean_flow_single_clip.py", "")
    ov = opsec_overrides or {}

    # 1. P2/P4 wifi_on == 0 check
    m53_deploy = m53.get("deploy_and_install") or {}
    imm_p2 = ((imm.get("modules") or {}).get("phones") or {}).get("P2") or {}
    d1_locks = d1.get("hard_locks") or {}
    p2_wifi = int(ov.get("p2_wifi_on", imm_p2.get("wifi_on", (m53_deploy.get("P2") or {}).get("wifi_on", d1_locks.get("p2_wifi_on", 0)))))
    p4_wifi = int(ov.get("p4_wifi_on", (m53_deploy.get("P4") or {}).get("wifi_on", d1_locks.get("p4_wifi_on", 0))))
    wifi_zero_ok = (p2_wifi == 0) and (p4_wifi == 0)

    # 2. MAYA & Morocco 280 Zero-Click Lock
    active_posts = flatten_scheduled_posts(sched, active_only=True)
    maya_hits = scan_maya_hits(scheduled_posts=active_posts, lab_registry=reg, extra_distribution_items=extra_distribution_items)
    zero_maya_ok = len(maya_hits) == 0

    if "morocco_dev_clicks" in ov:
        ma_val = int(ov["morocco_dev_clicks"])
        ma_obs = {"override": ma_val}
        ma_lock_ok = ma_val == MOROCCO_DEV_CLICKS_LOCK
    else:
        ma_lock_ok, ma_obs = check_morocco_dev_clicks_lock(
            waterfall=wf, runway_receipt=rr, immune_status=imm, linktwin_audit=lt_aud
        )

    # 3. IP / Port / Profile isolation across PC2 slots & protected main ports
    protected_ports = set(int(p) for p in (reg.get("protected_ports") or []))
    slots = reg.get("slots") or {}
    slot_ports: list[int] = []
    slot_ips: list[str] = []
    for _, s in slots.items():
        if isinstance(s, dict):
            if s.get("daemon_port") is not None:
                slot_ports.append(int(s["daemon_port"]))
            if s.get("bridge_port") is not None:
                slot_ports.append(int(s["bridge_port"]))
            if s.get("proxy_host_sha256"):
                slot_ips.append(str(s["proxy_host_sha256"]))
    port_collision = bool(protected_ports & set(slot_ports)) or (len(slot_ports) != len(set(slot_ports)))
    ip_collision = len(slot_ips) != len(set(slot_ips))

    warm_slots = warm.get("slots") or {}
    webrtc_ok = all(bool(warm_slots[k].get("webrtc_blocked", True)) for k in warm_slots if isinstance(warm_slots.get(k), dict))
    remote_dns_ok = all(bool(warm_slots[k].get("remote_dns", True)) for k in warm_slots if isinstance(warm_slots.get(k), dict))
    iso_ok = (not port_collision) and (not ip_collision) and webrtc_ok and remote_dns_ok and not bool(ov.get("isolation_breach", False))

    # 4. Flow anti-bot circuit breaker & zero CAPTCHA bypass
    zero_captcha_bypass_locked = ("ZERO CAPTCHA bypass" in drv_txt or "fail-closed" in drv_txt.lower()) and not bool(
        ov.get("captcha_bypass_attempted", False)
    )
    entries = cb.get("entries") or {}
    open_cb_count = int(ov.get("open_circuit_count", sum(1 for v in entries.values() if isinstance(v, dict) and str(v.get("state") or "").upper() != "CLOSED")))
    cb_ok = open_cb_count == 0 and zero_captcha_bypass_locked

    # 5. Marisol FB Step 2/3 review quarantine
    marisol_new_ai = int(ov.get("marisol_new_ai_reels_scheduled", 0))
    marisol_quarantined_ok = marisol_new_ai == 0

    failing_items: list[dict[str, Any]] = []
    veto = False

    if not wifi_zero_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-SCH-WIFI-LEAK",
                "severity": "CRITICAL",
                "owner": "Schneier",
                "detail": f"P2/P4 cellular isolation breached: P2_wifi_on={p2_wifi}, P4_wifi_on={p4_wifi} (MUST be 0).",
            }
        )

    if not zero_maya_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-SCH-MAYA-RETIRED",
                "severity": "CRITICAL",
                "owner": "Schneier",
                "detail": f"Retired persona MAYA detected in distribution surface(s): {maya_hits[:5]}.",
            }
        )

    if not ma_lock_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-SCH-ZERO-CLICK-280",
                "severity": "CRITICAL",
                "owner": "Schneier",
                "detail": f"morocco_dev_clicks lock breached: observed={ma_obs}, expected={MOROCCO_DEV_CLICKS_LOCK}.",
            }
        )

    if not iso_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-SCH-ISOLATION-BREACH",
                "severity": "CRITICAL",
                "owner": "Schneier",
                "detail": f"Isolation failure: port_collision={port_collision}, ip_collision={ip_collision}, webrtc={webrtc_ok}, remote_dns={remote_dns_ok}.",
            }
        )

    if not zero_captcha_bypass_locked:
        veto = True
        failing_items.append(
            {
                "code": "VETO-SCH-CAPTCHA-BYPASS",
                "severity": "CRITICAL",
                "owner": "Schneier",
                "detail": "Fail-closed anti-bot / zero-CAPTCHA-bypass invariant violated.",
            }
        )

    if open_cb_count > 0:
        failing_items.append(
            {
                "code": "IMMUNE_CIRCUIT_BREAKER_OPEN",
                "severity": "HIGH",
                "owner": "Schneier",
                "detail": f"{open_cb_count} immune circuit breaker(s) open.",
            }
        )

    if not marisol_quarantined_ok:
        failing_items.append(
            {
                "code": "MARISOL_STEP2_3_QUARANTINE_BREACH",
                "severity": "HIGH",
                "owner": "Schneier",
                "detail": f"{marisol_new_ai} new AI Reels queued on marisol while FB Step 2/3 review is pending.",
            }
        )

    score = 0.0 if veto else clamp_score(
        (25.0 if wifi_zero_ok else 0.0)
        + (20.0 if iso_ok else 0.0)
        + (20.0 if (zero_maya_ok and ma_lock_ok) else 0.0)
        + (20.0 if cb_ok else 10.0)
        + (15.0 if marisol_quarantined_ok else 0.0)
    )
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    checks = {
        "p2_p4_wifi_on_zero": wifi_zero_ok,
        "ip_port_profile_isolated": iso_ok,
        "zero_maya_hard_veto_passed": zero_maya_ok,
        "zero_click_lock_280_verified": ma_lock_ok,
        "flow_antibot_zero_bypass_and_cb_closed": cb_ok,
        "marisol_step2_3_quarantined": marisol_quarantined_ok,
    }
    metrics = {
        "p2_wifi_on": p2_wifi,
        "p4_wifi_on": p4_wifi,
        "maya_hits_count": len(maya_hits),
        "morocco_dev_clicks_observed": ma_obs,
        "port_collision": port_collision,
        "ip_collision": ip_collision,
        "webrtc_blocked_all_slots": webrtc_ok,
        "remote_dns_all_slots": remote_dns_ok,
        "open_circuit_count": open_cb_count,
        "marisol_new_ai_reels_scheduled": marisol_new_ai,
    }
    return build_gate_result(
        agent="Schneier",
        gate_id="gate_schneier_opsec_isolation",
        weight=GATE_WEIGHTS["Schneier"],
        score=score,
        status=status,
        checks=checks,
        failing_items=failing_items,
        metrics=metrics,
        veto=veto,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-3 Schneier OpSec & Isolation Tier-0 Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_schneier_opsec_isolation(REPO_ROOT)
    print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"Schneier={res['score']:.2f} ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
