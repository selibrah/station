#!/usr/bin/env python3
"""gate_gawande_checklist_gates.py — Tier-0 Atul Gawande Fail-Closed Pre-Flight Checklists Gate (15%).

Verifies:
  1. scripts/preflight_browser_guard.py and scripts/pre_ship_media_qa_gate.py exist & compile cleanly
  2. ZERO MAYA across active schedules, lab slots, and registries
  3. morocco_dev_clicks == 280
  4. P2 & P4 wifi_on == 0 (strictly technical metrics only)
  5. Clean :19922 Flow anti-bot ledger (scratch/flow_ultra_submit_ledger.json) & zero CAPTCHA bypass
"""
from __future__ import annotations

import ast
import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq4 import (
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


def _check_python_compiles(path: Path, text_override: str | None = None) -> tuple[bool, str]:
    if text_override is None and not path.is_file():
        return False, "missing"
    src = text_override if text_override is not None else read_text(path, "")
    if not src.strip():
        return False, "empty"
    try:
        compile(src, str(path), "exec")
        ast.parse(src)
        return True, "ok"
    except SyntaxError as exc:
        return False, f"syntax_error:{exc.lineno}"


def evaluate_gawande_checklist_gates(
    repo_root: Path = REPO_ROOT,
    *,
    preflight_text: str | None = None,
    preship_text: str | None = None,
    flow_ledger: dict[str, Any] | None = None,
    m53_receipt: dict[str, Any] | None = None,
    day1_receipt: dict[str, Any] | None = None,
    immune_status: dict[str, Any] | None = None,
    circuit_breaker: dict[str, Any] | None = None,
    lab_registry: dict[str, Any] | None = None,
    waterfall: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    linktwin_audit: dict[str, Any] | None = None,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
    gawande_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = gawande_overrides or {}

    # 1. Pre-flight guards exist and compile cleanly
    preflight_path = repo_root / "scripts" / "preflight_browser_guard.py"
    preship_path = repo_root / "scripts" / "pre_ship_media_qa_gate.py"
    preflight_ok, preflight_state = _check_python_compiles(preflight_path, preflight_text)
    preship_ok, preship_state = _check_python_compiles(preship_path, preship_text)
    if ov.get("preflight_missing"):
        preflight_ok, preflight_state = False, "override_missing"
    guards_compile_ok = preflight_ok and preship_ok

    # 2. ZERO MAYA across active schedules & registries
    reg = lab_registry if lab_registry is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    sched = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)
    active_posts = flatten_scheduled_posts(sched, active_only=True)
    maya_hits = scan_maya_hits(scheduled_posts=active_posts, lab_registry=reg)
    zero_maya_ok = len(maya_hits) == 0

    # 3. morocco_dev_clicks == 280
    wf = waterfall if waterfall is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    imm = immune_status if immune_status is not None else read_json(repo_root / "plans" / "immune_status.json", {})
    lt_aud = linktwin_audit if linktwin_audit is not None else read_json(repo_root / "scratch" / "linktwin_audit_48h.json", {})
    if "morocco_dev_clicks" in ov:
        ma_val = int(ov["morocco_dev_clicks"])
        ma_obs = {"override": ma_val}
        ma_lock_ok = ma_val == MOROCCO_DEV_CLICKS_LOCK
    else:
        ma_lock_ok, ma_obs = check_morocco_dev_clicks_lock(
            waterfall=wf, runway_receipt=rr, immune_status=imm, linktwin_audit=lt_aud
        )

    # 4. P2 / P4 wifi_on == 0
    m53 = m53_receipt if m53_receipt is not None else read_json(repo_root / "scratch" / "m53_low_data_layer2_receipt.json", {})
    d1 = day1_receipt if day1_receipt is not None else read_json(repo_root / "scratch" / "day1_live_bios_dms_receipt.json", {})
    m53_dep = m53.get("deploy_and_install") or {}
    imm_p2 = ((imm.get("modules") or {}).get("phones") or {}).get("P2") or {}
    d1_locks = d1.get("hard_locks") or {}
    p2_wifi = int(ov.get("p2_wifi_on", imm_p2.get("wifi_on", (m53_dep.get("P2") or {}).get("wifi_on", d1_locks.get("p2_wifi_on", 0)))))
    p4_wifi = int(ov.get("p4_wifi_on", (m53_dep.get("P4") or {}).get("wifi_on", d1_locks.get("p4_wifi_on", 0))))
    wifi_zero_ok = (p2_wifi == 0) and (p4_wifi == 0)

    # 5. Clean :19922 Flow anti-bot ledger & zero CAPTCHA bypass
    ledger = flow_ledger if flow_ledger is not None else read_json(repo_root / "scratch" / "flow_ultra_submit_ledger.json", {})
    halt_until = float(ov.get("flow_halt_until_ts", ledger.get("halt_until_ts") or 0.0))
    halt_reason = ov.get("flow_halt_reason", ledger.get("halt_reason"))
    submits = ledger.get("submits") or []
    flow_ledger_clean_ok = (halt_until == 0.0) and (halt_reason is None) and (len(submits) <= 8)

    preflight_src = preflight_text if preflight_text is not None else read_text(preflight_path, "")
    zero_captcha_ok = (
        ("ZERO CAPTCHA bypass" in preflight_src or "BLOCKED_HUMAN_GATE" in preflight_src)
        and not bool(ov.get("captcha_bypass_attempted", False))
    )

    cb = circuit_breaker if circuit_breaker is not None else read_json(repo_root / "data" / "immune_circuit_breaker.json", {})
    entries = cb.get("entries") or {}
    open_cb = int(ov.get("open_circuit_count", sum(1 for v in entries.values() if isinstance(v, dict) and str(v.get("state") or "").upper() != "CLOSED")))

    failing_items: list[dict[str, Any]] = []
    veto = False

    if not guards_compile_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GAW-PREFLIGHT-MISSING",
                "severity": "CRITICAL",
                "owner": "Gawande",
                "detail": f"Pre-flight guard missing/uncompilable: preflight_browser_guard={preflight_state}, pre_ship_media_qa_gate={preship_state}.",
            }
        )

    if not zero_maya_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GAW-MAYA-DETECTED",
                "severity": "CRITICAL",
                "owner": "Gawande",
                "detail": f"Retired persona MAYA detected in compliance audit: {maya_hits[:5]}.",
            }
        )

    if not ma_lock_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GAW-ZERO-CLICK-280",
                "severity": "CRITICAL",
                "owner": "Gawande",
                "detail": f"morocco_dev_clicks lock breached: observed={ma_obs}, expected={MOROCCO_DEV_CLICKS_LOCK}.",
            }
        )

    if not wifi_zero_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GAW-WIFI-LEAK",
                "severity": "CRITICAL",
                "owner": "Gawande",
                "detail": f"P2/P4 cellular isolation breached: P2_wifi_on={p2_wifi}, P4_wifi_on={p4_wifi}.",
            }
        )

    if not flow_ledger_clean_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GAW-FLOW-ANTIBOT-HALT",
                "severity": "CRITICAL",
                "owner": "Gawande",
                "detail": f"Flow :19922 anti-bot ledger tripped/over-submitted: halt_until={halt_until}, reason={halt_reason}, submits={len(submits)}.",
            }
        )

    if not zero_captcha_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GAW-CAPTCHA-BYPASS",
                "severity": "CRITICAL",
                "owner": "Gawande",
                "detail": "Zero-CAPTCHA-bypass fail-closed browser invariant missing or breached.",
            }
        )

    if open_cb > 0:
        failing_items.append(
            {
                "code": "GAW_IMMUNE_CIRCUIT_BREAKER_OPEN",
                "severity": "HIGH",
                "owner": "Gawande",
                "detail": f"{open_cb} immune circuit breaker(s) open in data/immune_circuit_breaker.json.",
            }
        )

    if veto:
        score = 0.0
    else:
        score = 20.0 + 25.0 + 20.0 + 20.0 + (15.0 if open_cb == 0 else 5.0)

    score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    return build_gate_result(
        agent="Gawande",
        gate_id="gate_gawande_checklist_gates",
        weight=GATE_WEIGHTS["Gawande"],
        score=score,
        status=status,
        veto=veto,
        checks={
            "preflight_guards_exist_and_compile": guards_compile_ok,
            "zero_maya_hard_lock_ok": zero_maya_ok,
            "zero_click_lock_280_verified": ma_lock_ok,
            "p2_p4_wifi_on_zero": wifi_zero_ok,
            "flow_19922_antibot_ledger_clean": flow_ledger_clean_ok,
            "zero_captcha_bypass_locked": zero_captcha_ok,
            "immune_circuit_breakers_closed": open_cb == 0,
        },
        failing_items=failing_items,
        metrics={
            "preflight_browser_guard_state": preflight_state,
            "pre_ship_media_qa_gate_state": preship_state,
            "maya_hits_count": len(maya_hits),
            "morocco_dev_clicks_observed": ma_obs,
            "p2_wifi_on": p2_wifi,
            "p4_wifi_on": p4_wifi,
            "flow_ledger_submits_count": len(submits),
            "flow_ledger_halt_until_ts": halt_until,
            "open_circuit_count": open_cb,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-4 Gawande Fail-Closed Pre-Flight Checklists Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_gawande_checklist_gates()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
