#!/usr/bin/env python3
"""gate_taleb_risk_asymmetry.py — Tier-0 Nassim Nicholas Taleb Barbell Risk-Budget & Ruin Gate (15%).

Protects Tier-1 Cash Cows (sofia, hector, elena, lupita, marisol) from ruin and keeps
Marisol /es/dp/ A/B clean, while enabling bounded, reversible, kill-switched experiments
on isolated Tier-2 pages so we neither blow up accounts nor choke upside out of paranoia.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq4 import (
    GATE_WEIGHTS,
    REPO_ROOT,
    TIER1_PROTECTED_CASH_COWS,
    build_gate_result,
    clamp_score,
    flatten_scheduled_posts,
    load_block7_schedules,
    read_json,
)


def evaluate_taleb_risk_asymmetry(
    repo_root: Path = REPO_ROOT,
    *,
    marisol_ab: dict[str, Any] | None = None,
    lab_registry: dict[str, Any] | None = None,
    carbon_strategy: dict[str, Any] | None = None,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
    taleb_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ab = marisol_ab if marisol_ab is not None else read_json(repo_root / "plans" / "ab_test_es_pdp_marisol.json", {})
    reg = lab_registry if lab_registry is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    strat = carbon_strategy if carbon_strategy is not None else read_json(repo_root / "scratch" / "carbon_marisol_4g_strategy.json", {})
    sched = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)
    ov = taleb_overrides or {}

    # 1. Tier-1 Cash Cows ruin shield (sofia, hector, elena, lupita, marisol)
    protected_personas = {str(p).lower() for p in (reg.get("protected_personas") or [])}
    tier1_shielded_in_registry = all(cow in protected_personas for cow in TIER1_PROTECTED_CASH_COWS) if reg else False
    active_posts = flatten_scheduled_posts(sched, active_only=True)
    tier1_untested_lab_hits = [
        str(p.get("id") or "?")
        for p in active_posts
        if str(p.get("page_key") or "").lower() in TIER1_PROTECTED_CASH_COWS
        and any(tok in (str(p.get("filename") or "") + " " + str(p.get("gene_id") or "")).lower() for tok in ("clv2", "wild_lab", "exp-0", "m47_en"))
    ]
    if ov.get("tier1_experiment_injected"):
        tier1_untested_lab_hits.append(str(ov["tier1_experiment_injected"]))

    marisol_new_ai = int(ov.get("marisol_new_ai_reels_scheduled", 0))
    tier1_ruin_shield_ok = tier1_shielded_in_registry and (len(tier1_untested_lab_hits) == 0) and (marisol_new_ai == 0)

    # 2. Marisol /es/dp/ A/B test cleanliness & rollback verification
    ab_treatment_ok = str(ab.get("treatment_page") or "").lower() == "marisol" and "/-/es/dp/" in str(ab.get("treatment_longurl") or "")
    controls_blob = " ".join(str(x).lower() for x in (ab.get("control_pages_same_phone") or []))
    ab_controls_ok = ("elena" in controls_blob) and ("hector" in controls_blob) and ("/-/es/dp/" not in str(ab.get("original_longurl") or ""))
    ab_rollback_ok = bool(str(ab.get("rollback_note") or "").strip()) and bool(ab.get("zero_click_verified", False))
    ab_clean_ok = ab_treatment_ok and ab_controls_ok and ab_rollback_ok and not bool(ov.get("ab_control_contaminated", False))

    # 3. Tier-2 Controlled Experiment Sandboxes: isolated, bounded, kill-switched (and NOT choked!)
    slots = reg.get("slots") or {}
    protected_ports = set(int(p) for p in (reg.get("protected_ports") or []))
    slot_ports: list[int] = []
    tier2_armed_count = 0
    tier2_kill_switch_ok = True
    tier2_tier1_overlap = False

    for sname, s in slots.items():
        if not isinstance(s, dict):
            continue
        pers = str(s.get("persona") or "").lower()
        if any(pers == cow or pers.startswith(cow + "_") for cow in TIER1_PROTECTED_CASH_COWS):
            tier2_tier1_overlap = True
        if s.get("daemon_port") is not None:
            slot_ports.append(int(s["daemon_port"]))
        if s.get("bridge_port") is not None:
            slot_ports.append(int(s["bridge_port"]))
        if "red_gate_active" not in s:
            tier2_kill_switch_ok = False
        if bool(s.get("red_gate_active", False)) and bool(s.get("ready_for_live", False)):
            tier2_kill_switch_ok = False
        if s.get("egress_verified", False) and not bool(s.get("red_gate_active", False)):
            tier2_armed_count += 1

    port_isolated = (not (protected_ports & set(slot_ports))) and (len(slot_ports) == len(set(slot_ports)))
    tier2_sandbox_ok = bool(slots) and port_isolated and tier2_kill_switch_ok and (not tier2_tier1_overlap) and not bool(ov.get("tier2_sandbox_leak", False))
    upside_not_choked = (tier2_armed_count >= 1) and not bool(ov.get("choke_all_tier2_experiments", False))

    # 4. Bounded loss budget (72cr 3-clip ban + IG 0cr cap)
    superseded = set(int(x) for x in ((reg.get("ultra_wallet") or {}).get("superseded_legacy_budget_caps") or []))
    ig_cap = int(ov.get("ig_flow_credits_cap", 0))
    strat_blob = json.dumps(strat, ensure_ascii=False)
    legacy_72cr_banned = ("72cr" in strat_blob or "72 cr" in strat_blob) or (480 in superseded)
    bounded_loss_ok = legacy_72cr_banned and ig_cap == 0 and ab_rollback_ok

    failing_items: list[dict[str, Any]] = []
    veto = False

    if len(tier1_untested_lab_hits) > 0 or (reg and not tier1_shielded_in_registry) or tier2_tier1_overlap or bool(ov.get("tier2_sandbox_leak", False)):
        veto = True
        failing_items.append(
            {
                "code": "VETO-TLB-TIER1-RUIN",
                "severity": "CRITICAL",
                "owner": "Taleb",
                "detail": f"Tier-1 Cash Cow ruin shield breached: lab_hits={tier1_untested_lab_hits}, shielded={tier1_shielded_in_registry}, overlap={tier2_tier1_overlap}.",
            }
        )

    if not ab_clean_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-TLB-AB-CONTAMINATION",
                "severity": "CRITICAL",
                "owner": "Taleb",
                "detail": f"Marisol A/B integrity compromised: treatment_ok={ab_treatment_ok}, controls_ok={ab_controls_ok}, rollback_ok={ab_rollback_ok}.",
            }
        )

    if marisol_new_ai > 0:
        failing_items.append(
            {
                "code": "TLB_MARISOL_STEP2_3_QUARANTINE_BREACH",
                "severity": "HIGH",
                "owner": "Taleb",
                "detail": f"Marisol has {marisol_new_ai} new AI Reels scheduled while under FB Step 2/3 review quarantine.",
            }
        )

    if not tier2_sandbox_ok:
        failing_items.append(
            {
                "code": "TLB_TIER2_SANDBOX_ISOLATION_OR_KILLSWITCH_GAP",
                "severity": "HIGH",
                "owner": "Taleb",
                "detail": f"Tier-2 sandbox check failed: slots={len(slots)}, port_isolated={port_isolated}, kill_switch_ok={tier2_kill_switch_ok}.",
            }
        )

    if not upside_not_choked:
        failing_items.append(
            {
                "code": "TLB_BARBELL_UPSIDE_CHOKED",
                "severity": "MEDIUM",
                "owner": "Taleb",
                "detail": f"Barbell right-tail choked: armed_tier2_sandboxes={tier2_armed_count} (need >=1 isolated kill-switched sandbox).",
            }
        )

    if not bounded_loss_ok:
        failing_items.append(
            {
                "code": "TLB_UNBOUNDED_EXPERIMENT_BUDGET",
                "severity": "MEDIUM",
                "owner": "Taleb",
                "detail": f"Bounded loss guard incomplete: legacy_72cr_banned={legacy_72cr_banned}, ig_cap={ig_cap}, ab_rollback={ab_rollback_ok}.",
            }
        )

    if veto:
        score = 0.0
    else:
        score = 0.0
        if tier1_ruin_shield_ok:
            score += 25.0
        if ab_clean_ok:
            score += 25.0
        if tier2_sandbox_ok:
            score += 20.0
        if upside_not_choked:
            score += 15.0
        if bounded_loss_ok:
            score += 15.0

    score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    return build_gate_result(
        agent="Taleb",
        gate_id="gate_taleb_risk_asymmetry",
        weight=GATE_WEIGHTS["Taleb"],
        score=score,
        status=status,
        veto=veto,
        checks={
            "tier1_cash_cows_ruin_shield_ok": tier1_ruin_shield_ok,
            "marisol_ab_test_clean_ok": ab_clean_ok,
            "tier2_sandboxes_isolated_killswitched_ok": tier2_sandbox_ok,
            "barbell_upside_not_choked_ok": upside_not_choked,
            "bounded_loss_and_rollback_ok": bounded_loss_ok,
        },
        failing_items=failing_items,
        metrics={
            "tier1_cash_cows": list(TIER1_PROTECTED_CASH_COWS),
            "tier1_shielded_in_registry": tier1_shielded_in_registry,
            "tier1_untested_lab_hits": tier1_untested_lab_hits,
            "marisol_ab_experiment_id": ab.get("experiment_id"),
            "marisol_new_ai_reels_scheduled": marisol_new_ai,
            "tier2_slots_total": len(slots),
            "tier2_armed_sandboxes": tier2_armed_count,
            "ig_flow_credits_cap": ig_cap,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-4 Taleb Barbell Risk-Budget Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_taleb_risk_asymmetry()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
