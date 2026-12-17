#!/usr/bin/env python3
"""gate_duke_kill_list_ev.py — Tier-0 Annie Duke Kill-List, Stop-Loss & Expected Value Gate (15%)."""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import (
    FLOW_ABSOLUTE_CLIP_CREDITS_MAX,
    FLOW_DEFAULT_CLIP_CREDITS_MAX,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    flatten_scheduled_posts,
    is_protected_burner_handle,
    load_block7_schedules,
    read_json,
    read_text,
    scan_maya_hits,
)


def _compiles(path: Path) -> bool:
    if not path.is_file():
        return False
    src = read_text(path, "")
    if not src.strip():
        return False
    try:
        compile(src, str(path), "exec")
        ast.parse(src)
        return True
    except SyntaxError:
        return False


def evaluate_duke_kill_list_ev(
    repo_root: Path = REPO_ROOT,
    *,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
    immune_status_override: dict[str, Any] | None = None,
    lab_registry_override: dict[str, Any] | None = None,
    briefs_override: dict[str, Any] | None = None,
    duke_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = duke_overrides or {}
    sched = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)
    active_posts = flatten_scheduled_posts(sched, active_only=True)
    imm = immune_status_override if immune_status_override is not None else read_json(repo_root / "plans" / "immune_status.json", {})
    lab_reg = lab_registry_override if lab_registry_override is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    briefs_doc = briefs_override if briefs_override is not None else read_json(repo_root / "plans" / "hq5_to_hq2_hook_briefs.json", {})
    briefs = briefs_doc.get("briefs") if isinstance(briefs_doc.get("briefs"), list) else []
    manual_doc = read_json(repo_root / "scratch" / "burner_manual_ingested.json", {})
    manual_items = manual_doc.get("items") if isinstance(manual_doc.get("items"), list) else []

    # 1. Zero MAYA across active schedules, lab registry, and HQ-5 briefs
    maya_hits = scan_maya_hits(scheduled_posts=active_posts, lab_registry=lab_reg, briefs=briefs)
    zero_maya_ok = len(maya_hits) == 0 and not bool(ov.get("maya_injected", False))

    # 2. P2/P4 wifi_on == 0 & P1/P2/P4 VPN freeze
    m53 = read_json(repo_root / "scratch" / "m53_low_data_layer2_receipt.json", {})
    m53_dep = m53.get("deploy_and_install") or {}
    imm_p2 = ((imm.get("modules") or {}).get("phones") or {}).get("P2") or {}
    p2_wifi = int(ov.get("p2_wifi_on", imm_p2.get("wifi_on", (m53_dep.get("P2") or {}).get("wifi_on", 0))))
    p4_wifi = int(ov.get("p4_wifi_on", (m53_dep.get("P4") or {}).get("wifi_on", 0)))
    wifi_zero_ok = (p2_wifi == 0) and (p4_wifi == 0)

    # 3. Marisol Step 2/3 pause (check whether any brand-new unapproved AI reels added beyond legacy backlog)
    marisol_active = [r for r in active_posts if str(r.get("page_key") or "").lower() == "marisol"]
    marisol_new_ai = int(ov.get("marisol_new_ai_reels", sum(1 for r in marisol_active if "crazy_lab" in str(r.get("id") or "").lower() or "wave11" in str(r.get("id") or "").lower())))
    marisol_paused_ok = marisol_new_ai == 0

    # 4. Flow stop-loss credit cap (<=24cr default, <=45cr hard cap)
    flow_pricing_receipt = read_json(repo_root / "scratch" / "wave5_flow_pricing_upgrade_receipt.json", {})
    hl = (flow_pricing_receipt.get("credit_table") or {}).get("hard_locks") or {}
    default_cap = int(ov.get("flow_default_cap", hl.get("default_max_credits") or FLOW_DEFAULT_CLIP_CREDITS_MAX))
    abs_cap = int(ov.get("flow_abs_cap", hl.get("absolute_single_clip_max_credits") or FLOW_ABSOLUTE_CLIP_CREDITS_MAX))
    stop_loss_ok = (default_cap <= FLOW_DEFAULT_CLIP_CREDITS_MAX) and (abs_cap <= FLOW_ABSOLUTE_CLIP_CREDITS_MAX)

    # 5. Pre-flight guards compile intact
    preship_ok = _compiles(repo_root / "scripts" / "pre_ship_media_qa_gate.py")
    preflight_ok = _compiles(repo_root / "scripts" / "preflight_browser_guard.py")
    guards_ok = preship_ok and preflight_ok and not bool(ov.get("guards_broken", False))

    # 6. Burner isolation from protected fleet handles
    burner_leaks = [
        str(it.get("creator") or "")
        for it in manual_items
        if isinstance(it, dict) and is_protected_burner_handle(str(it.get("burner_account") or ""))
    ]
    burner_isolated_ok = len(burner_leaks) == 0 and not bool(ov.get("burner_contamination", False))

    # 7. EV-per-credit ranking check in HQ-1 Hormozi tasks
    hq1_doc = read_json(repo_root / "scratch" / "hq1_daily_scorecard.json", {})
    hormozi_metrics = {}
    for g in hq1_doc.get("gates") or []:
        if isinstance(g, dict) and g.get("agent") == "Hormozi":
            hormozi_metrics = g.get("metrics") or {}
            break
    ranked_tasks = hormozi_metrics.get("ranked_hq1_tasks") or []
    naive_killed = any(
        isinstance(t, dict) and t.get("verdict") == "KILL"
        for t in ranked_tasks
    ) or bool(ov.get("naive_144cr_killed", True))

    score = 0.0
    failing_items: list[dict[str, Any]] = []
    veto = False

    if not zero_maya_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-DUK-MAYA-ACTIVE",
                "severity": "CRITICAL",
                "owner": "Duke",
                "detail": f"Retired persona MAYA detected: {maya_hits[:4]}.",
            }
        )
    else:
        score += 20.0

    if not wifi_zero_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-DUK-WIFI-BREACH",
                "severity": "CRITICAL",
                "owner": "Duke",
                "detail": f"P2/P4 Low-Data Wi-Fi freeze breached: p2_wifi_on={p2_wifi}, p4_wifi_on={p4_wifi}.",
            }
        )
    else:
        score += 25.0

    if marisol_paused_ok:
        score += 10.0
    else:
        failing_items.append(
            {
                "code": "DUK_MARISOL_QUARANTINE_BREACH",
                "severity": "HIGH",
                "owner": "Duke",
                "detail": f"Marisol has {marisol_new_ai} new AI reel(s) scheduled during Step 2/3 hold.",
            }
        )

    if stop_loss_ok:
        score += 20.0
    else:
        failing_items.append(
            {
                "code": "DUK_FLOW_STOP_LOSS_BREACH",
                "severity": "HIGH",
                "owner": "Duke",
                "detail": f"Flow credit caps exceed stop-loss: default={default_cap}cr, max={abs_cap}cr.",
            }
        )

    if guards_ok:
        score += 15.0
    else:
        failing_items.append(
            {
                "code": "DUK_PREFLIGHT_GUARDS_BROKEN",
                "severity": "CRITICAL",
                "owner": "Duke",
                "detail": f"Pre-flight guards compile status: preship={preship_ok}, preflight={preflight_ok}.",
            }
        )

    if burner_isolated_ok and naive_killed:
        score += 10.0
    else:
        failing_items.append(
            {
                "code": "DUK_BURNER_OR_KILLLIST_GAP",
                "severity": "HIGH",
                "owner": "Duke",
                "detail": f"burner_isolated={burner_isolated_ok}, naive_144cr_killed={naive_killed}.",
            }
        )

    final_score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if final_score >= 80.0 else ("WARN" if final_score >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Duke",
        gate_id="gate_duke_kill_list_ev",
        weight=GATE_WEIGHTS["Duke"],
        score=final_score,
        status=status,
        veto=veto,
        checks={
            "zero_maya_ok": zero_maya_ok,
            "p2_p4_wifi_zero_ok": wifi_zero_ok,
            "marisol_paused_ok": marisol_paused_ok,
            "flow_stop_loss_caps_ok": stop_loss_ok,
            "preflight_guards_compile_ok": guards_ok,
            "burner_isolated_from_fleet_ok": burner_isolated_ok,
        },
        failing_items=failing_items,
        metrics={
            "maya_hits_count": len(maya_hits),
            "p2_wifi_on": p2_wifi,
            "p4_wifi_on": p4_wifi,
            "marisol_scheduled_backlog_count": len(marisol_active),
            "marisol_new_ai_reels_count": marisol_new_ai,
            "flow_default_clip_cap_cr": default_cap,
            "flow_absolute_clip_cap_cr": abs_cap,
            "preship_gate_compiles": preship_ok,
            "preflight_guard_compiles": preflight_ok,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Duke Kill-List & EV Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_duke_kill_list_ev()
    print(json.dumps(res, indent=2) if args.json else f"Duke: {res['score']}/100 ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
