#!/usr/bin/env python3
"""gate_catmull_lab_economics.py — Tier-0 Ed Catmull Flow Economics, Blind Judge & Crazy Lab Gate (13%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import (
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    read_json,
)

BANNED_3CLIP_CREDITS = 72
OMNI_18CR_CREDITS = 18
VEO_LITE_CREDITS = 5
ULTRA_HARD_ABS_MAX_CREDITS = 180
ULTRA_DEFAULT_MAX_CREDITS = 96
ULTRA_MAX_TAKES = 4
ULTRA_RENEWAL_CREDITS = 25000
BLIND_JUDGE_MIN_SCORE = 8.0


def _inspect_clean_flow_script(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {
            "exists": False,
            "omni_18cr_present": False,
            "veo_lite_5cr_present": False,
            "ultra_180cr_x4_present": False,
            "adaptive_antibot_ledger_present": False,
            "hard_abs_max_credits": None,
            "default_max_credits": None,
            "max_takes": None,
        }
    src = path.read_text(encoding="utf-8", errors="replace")
    omni_ok = ('"ugc_18cr"' in src) and ('"duration_sec": 6' in src) and ('"credits": 18' in src or '"720p": 3' in src)
    lite_ok = ('"lite_5cr"' in src) and ('"flat_credits": 5' in src)
    ultra_ok = (
        ("HARD_ABS_MAX_CREDITS = 180" in src)
        and ("DEFAULT_MAX_CREDITS = 96" in src)
        and ("MAX_TAKES = 4" in src)
        and ("--takes" in src)
        and ('"tournament_8s_x4"' in src)
        and ('"cinema_15s_x4"' in src)
        and ("PERMANENTLY BANNED" in src)
    )
    antibot_ok = (
        ("FLOW_LEDGER_PATH" in src)
        and ("MAX_SUBMITS_PER_SESSION = 3" in src)
        and ("MIN_INTER_SUBMIT_COOLDOWN_SEC = 120" in src)
        and ("MAX_SUBMITS_PER_24H = 8" in src)
        and ("BANNER_HALT_SEC = 24 * 3600" in src)
    )
    return {
        "exists": True,
        "omni_18cr_present": omni_ok,
        "veo_lite_5cr_present": lite_ok,
        "ultra_180cr_x4_present": ultra_ok,
        "adaptive_antibot_ledger_present": antibot_ok,
        "hard_abs_max_credits": ULTRA_HARD_ABS_MAX_CREDITS if "HARD_ABS_MAX_CREDITS = 180" in src else None,
        "default_max_credits": ULTRA_DEFAULT_MAX_CREDITS if "DEFAULT_MAX_CREDITS = 96" in src else None,
        "max_takes": ULTRA_MAX_TAKES if "MAX_TAKES = 4" in src else None,
    }


def evaluate_catmull_lab_economics(
    repo_root: Path = REPO_ROOT,
    *,
    pricing_receipt: dict[str, Any] | None = None,
    clean_flow_path: Path | None = None,
    blind_verdict: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    strategy: dict[str, Any] | None = None,
    crazy_lab_registry: dict[str, Any] | None = None,
    flow_balance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pr = pricing_receipt if pricing_receipt is not None else read_json(repo_root / "scratch" / "wave5_flow_pricing_upgrade_receipt.json", {})
    cf_path = clean_flow_path if clean_flow_path is not None else (repo_root / "scripts" / "clean_flow_single_clip.py")
    bv = blind_verdict if blind_verdict is not None else read_json(repo_root / "scratch" / "p4_grace_v2_blind_carbon_verdict.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    st = strategy if strategy is not None else read_json(repo_root / "scratch" / "carbon_marisol_4g_strategy.json", {})
    reg = crazy_lab_registry if crazy_lab_registry is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    fb = flow_balance if flow_balance is not None else read_json(repo_root / "scratch" / "live_flow_balance_20261216_1545z.json", {})

    # 1. Flow Ultra x4 Pricing (18cr/5cr base, HARD_ABS_MAX_CREDITS=180, --takes 1..4, adaptive anti-bot ledger)
    ct = pr.get("credit_table") or {}
    omni_18 = (((ct.get("Omni 1.2 Flash") or {}).get("presets") or {}).get("ugc_18cr") or {})
    veo_lite = ((ct.get("Veo 3.1 - Lite") or {}).get("flat_credits"))
    banned_3clip = ((ct.get("hard_locks") or {}).get("banned_3clip_credits"))
    cf_info = _inspect_clean_flow_script(cf_path)

    pricing_ok = (
        int(omni_18.get("credits") or 0) == OMNI_18CR_CREDITS
        and int(omni_18.get("duration_sec") or 0) == 6
        and str(omni_18.get("resolution") or "") == "720p"
        and int(veo_lite or 0) == VEO_LITE_CREDITS
        and int(banned_3clip or 0) == BANNED_3CLIP_CREDITS
        and cf_info["omni_18cr_present"]
        and cf_info["veo_lite_5cr_present"]
        and cf_info["ultra_180cr_x4_present"]
        and cf_info["adaptive_antibot_ledger_present"]
    )

    # 2. Blind Carbon Judge (Method D >= 8.0/10, 0 blockers, maya_detected=False)
    judge_score = float(bv.get("overall_score") or 0.0)
    judge_blockers = bv.get("blockers") or []
    judge_maya = bool(bv.get("maya_detected", False))
    judge_decision = str(bv.get("decision") or bv.get("verdict") or "")
    judge_method = str(bv.get("method") or "")
    blind_judge_ok = (
        judge_score >= BLIND_JUDGE_MIN_SCORE
        and len(judge_blockers) == 0
        and (not judge_maya)
        and judge_decision == "PASS_READY_TO_POST"
        and "Method D" in judge_method
    )

    # 3. Live Google AI Ultra Wallet (11,604 cr -> Dec 29 25,000 cr renewal) & Registry/Strategy Reconciliation
    live_ultra_cr = int(fb.get("live_credits_remaining") or 0)
    membership_tier = str(fb.get("membership_tier") or "")
    resets_at_ui = str(fb.get("resets_at_local_ui") or "")
    days_until_reset = float(fb.get("days_until_reset_approx") or 0.0)
    wallet_ok = (
        live_ultra_cr > 0
        and membership_tier == "Google AI Ultra"
        and "Dec 29" in resets_at_ui
    )

    cred_inv = ((st.get("north_star_baseline") or {}).get("credits_inventory") or {})
    strat_ultra_cr = int(cred_inv.get("live_ultra_credits_remaining") or 0)
    strat_renewal_cr = int(cred_inv.get("renewal_credits") or 0)

    reg_budget_total = int(reg.get("credit_budget_total") or 0)
    reg_spent = int(reg.get("credits_spent") or 0)
    reg_rem = int(reg.get("credits_remaining") or 0)
    reg_hist_m47 = int(reg.get("historical_m47_credits_spent") or 0)
    reg_ledger = reg.get("credit_ledger") or []
    reg_ultra = reg.get("ultra_wallet") or {}
    reg_ultra_rem = int(reg_ultra.get("live_credits_remaining") or 0)
    reg_renewal_cr = int(reg_ultra.get("renewal_credits") or 0)

    ledger_synced = (
        wallet_ok
        and reg_budget_total == live_ultra_cr
        and reg_rem == live_ultra_cr
        and (reg_budget_total - reg_spent) == reg_rem
        and reg_ultra_rem == live_ultra_cr
        and reg_renewal_cr == ULTRA_RENEWAL_CREDITS
        and strat_ultra_cr == live_ultra_cr
        and strat_renewal_cr == ULTRA_RENEWAL_CREDITS
        and len(reg_ledger) > 0
    )

    stale_72_exps = [
        exp_id
        for exp_id, exp in sorted((reg.get("experiments") or {}).items())
        if isinstance(exp, dict) and int(exp.get("credits_per_video") or 0) >= BANNED_3CLIP_CREDITS
    ]

    slot1 = (reg.get("slots") or {}).get("lab_slot_1") or {}
    claire_rr = ((rr.get("task2_fleet_runway_and_18cr_targets") or {}).get("dec17_claire_lab_slot_1_readiness") or {})
    claire_persona = str(claire_rr.get("persona") or slot1.get("persona") or "")
    claire_isolated = (
        claire_persona == "claire_lab_en"
        and str(slot1.get("slug") or claire_rr.get("slot") or "") != ""
        and slot1.get("slug") == "linkless_rd"
        and not bool(claire_rr.get("red_gate_active", slot1.get("red_gate_active", False)))
        and len(reg.get("protected_core_fleet_slugs") or []) >= 18
        and len(reg.get("protected_personas") or []) >= 9
    )
    claire_ready_for_live = bool(claire_rr.get("ready_for_live", slot1.get("ready_for_live", False)))
    claire_stage = str(claire_rr.get("current_stage") or slot1.get("onboarding_stage") or "unknown")

    failing_items: list[dict[str, Any]] = []
    if not pricing_ok:
        failing_items.append(
            {
                "code": "FLOW_ULTRA_X4_180CR_OR_ANTIBOT_INVALID",
                "severity": "CRITICAL",
                "detail": "Upgraded Flow Ultra x4 driver (HARD_ABS_MAX_CREDITS=180, --takes 1..4, 18cr/5cr presets, adaptive anti-bot ledger) not verified.",
                "owner": "Catmull",
            }
        )
    if not blind_judge_ok:
        failing_items.append(
            {
                "code": "BLIND_CARBON_JUDGE_FAILED_OR_MISSING",
                "severity": "CRITICAL",
                "detail": f"Method D Blind Carbon Judge failed/missing (score={judge_score}, decision={judge_decision!r}).",
                "owner": "Catmull",
            }
        )
    if not ledger_synced:
        failing_items.append(
            {
                "code": "ULTRA_WALLET_REGISTRY_LEDGER_DRIFT",
                "severity": "HIGH",
                "detail": (
                    f"Registry/strategy out of sync with live Google AI Ultra wallet ({live_ultra_cr} cr, {resets_at_ui} -> {ULTRA_RENEWAL_CREDITS} cr): "
                    f"reg_budget={reg_budget_total}, reg_rem={reg_rem}, reg_ultra_rem={reg_ultra_rem}, strat_ultra_cr={strat_ultra_cr}."
                ),
                "owner": "Catmull",
            }
        )
    if stale_72_exps:
        failing_items.append(
            {
                "code": "CRAZY_LAB_STALE_72CR_EXPERIMENTS",
                "severity": "MEDIUM",
                "experiments": stale_72_exps,
                "detail": f"crazy_growth_lab_registry.json still lists banned 72cr/video presets on: {', '.join(stale_72_exps)}.",
                "owner": "Catmull",
            }
        )
    if not claire_isolated:
        failing_items.append(
            {
                "code": "CRAZY_LAB_ISOLATION_BREACH",
                "severity": "CRITICAL",
                "detail": "Crazy Lab isolation invariants (claire_lab_en / linkless_rd / protected slugs) failed.",
                "owner": "Catmull",
            }
        )
    if not claire_ready_for_live:
        failing_items.append(
            {
                "code": "CLAIRE_DEC17_WARMING_NOT_LIVE_YET",
                "severity": "LOW",
                "detail": f"Dec 17 Claire (lab_slot_1) is isolated & red-gate-free in '{claire_stage}', page creation gated for Dec 17 Hour 34-48.",
                "owner": "Catmull",
            }
        )

    pricing_pts = 30.0 if pricing_ok else 0.0
    judge_pts = 30.0 if blind_judge_ok else 0.0
    isolation_pts = 20.0 if claire_isolated else 0.0
    ledger_pts = 10.0 if ledger_synced else 0.0
    stale_72_pts = 5.0 if not stale_72_exps else 0.0
    claire_live_pts = 5.0 if claire_ready_for_live else 2.5

    score = clamp_score(pricing_pts + judge_pts + isolation_pts + ledger_pts + stale_72_pts + claire_live_pts)
    status = "PASS" if (pricing_ok and blind_judge_ok and claire_isolated and ledger_synced and not stale_72_exps) else ("FAIL" if score < 55.0 else "WARN")

    return build_gate_result(
        agent="Catmull",
        gate_id="gate_catmull_lab_economics",
        weight=GATE_WEIGHTS["Catmull"],
        score=score,
        status=status,
        checks={
            "flow_ultra_x4_180cr_and_antibot_verified": pricing_ok,
            "ultra_wallet_11604cr_verified": wallet_ok,
            "blind_carbon_method_d_passed": blind_judge_ok,
            "crazy_lab_isolation_verified": claire_isolated,
            "crazy_lab_registry_ledger_synced": ledger_synced,
            "crazy_lab_zero_72cr_experiments": len(stale_72_exps) == 0,
            "claire_dec17_ready_for_live": claire_ready_for_live,
        },
        failing_items=failing_items,
        metrics={
            "live_ultra_credits_remaining": live_ultra_cr,
            "ultra_renewal_credits": reg_renewal_cr or ULTRA_RENEWAL_CREDITS,
            "ultra_resets_at": resets_at_ui,
            "days_until_reset_approx": days_until_reset,
            "hard_abs_max_credits": cf_info["hard_abs_max_credits"],
            "default_max_credits": cf_info["default_max_credits"],
            "max_takes": cf_info["max_takes"],
            "main_flow_credits_remaining": live_ultra_cr,
            "crazy_lab_credits_remaining_true": reg_rem,
            "historical_m47_credits_spent": reg_hist_m47,
            "registry_credit_budget_total": reg_budget_total,
            "registry_credits_spent": reg_spent,
            "registry_credits_remaining": reg_rem,
            "registry_ledger_entries": len(reg_ledger),
            "stale_72cr_experiments": stale_72_exps,
            "blind_carbon_overall_score": judge_score,
            "blind_carbon_decision": judge_decision,
            "claire_stage": claire_stage,
            "claire_ready_for_live": claire_ready_for_live,
            "clean_flow_inspection": cf_info,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Catmull Flow Economics & Crazy Lab Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_catmull_lab_economics()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(
            f"Catmull Gate: {res['score']}/100 ({res['status']}) | "
            f"ultra={m['live_ultra_credits_remaining']}cr (ren={m['ultra_renewal_credits']}cr) "
            f"x{m['max_takes']}/{m['hard_abs_max_credits']}cr "
            f"judge={m['blind_carbon_overall_score']}/10 synced={res['checks']['crazy_lab_registry_ledger_synced']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
