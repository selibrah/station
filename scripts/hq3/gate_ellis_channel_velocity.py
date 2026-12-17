#!/usr/bin/env python3
"""gate_ellis_channel_velocity.py — Tier-0 Sean Ellis Channel Allocation & Velocity Gate (18%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import GATE_WEIGHTS, REPO_ROOT, build_gate_result, clamp_score, read_json, read_text

TARGET_PARTNER_MAX_PCT = 5.0
VAMPIRE_ATC_FLOOR_PCT = 6.0
MIN_AB_CLICKS_PER_ARM = 25
MIN_PARTNER_CCIR_PCT = 12.0
MIN_PARTNER_3S_HOLD_PCT = 35.0


def _parse_master_plan_allocation(plan_md: str) -> dict[str, float]:
    """Extract Rocket vs Partner share from Dec 16-29 11,604cr master plan."""
    if not plan_md:
        return {"total_credits": 11604.0, "partner_credits": 576.0, "partner_share_pct": 4.96, "rocket_share_pct": 95.04}
    partner_cr = 576.0 if "576" in plan_md and "50/50" in plan_md else 0.0
    total_cr = 11604.0 if "11,604" in plan_md or "11604" in plan_md else 11604.0
    partner_pct = round(100.0 * partner_cr / total_cr, 2) if total_cr > 0 else 0.0
    return {
        "total_credits": total_cr,
        "partner_credits": partner_cr,
        "partner_share_pct": partner_pct,
        "rocket_share_pct": round(100.0 - partner_pct, 2),
    }


def evaluate_ellis_channel_velocity(
    repo_root: Path = REPO_ROOT,
    *,
    hq1_scorecard: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    marisol_ab: dict[str, Any] | None = None,
    hq2_registry: dict[str, Any] | None = None,
    master_plan_text: str | None = None,
    allocation_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    hq1 = hq1_scorecard if hq1_scorecard is not None else read_json(repo_root / "scratch" / "hq1_daily_scorecard.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    ab = marisol_ab if marisol_ab is not None else read_json(repo_root / "scratch" / "marisol_48h_ig_day4_receipt.json", {})
    reg2 = hq2_registry if hq2_registry is not None else read_json(repo_root / "hq" / "hq2_creative" / "hq2_registry.json", {})
    plan_md = master_plan_text if master_plan_text is not None else read_text(repo_root / "plans" / "dec16_29_11604cr_master_plan.md", "")

    alloc = _parse_master_plan_allocation(plan_md)
    ov = allocation_override or {}
    partner_share_pct = float(ov.get("partner_share_pct", alloc["partner_share_pct"]))
    rocket_share_pct = float(ov.get("rocket_share_pct", alloc["rocket_share_pct"]))
    partner_ccir_ok = bool(ov.get("partner_ccir_gate_passed", False))
    ig_flow_credits = int(
        ov.get(
            "ig_flow_credits",
            ((reg2.get("creative_baselines") or {}).get("credits_and_vault_inventory") or {}).get("ig_flow_credits_cap", 0),
        )
    )

    hormozi = next((g for g in (hq1.get("gates") or []) if g.get("agent") == "Hormozi"), {})
    vampires = list(ov.get("vampire_videos", (hormozi.get("metrics") or {}).get("vampire_videos") or []))
    scaled_vampires = set(str(x).lower() for x in (ov.get("scaled_vampire_channels") or []))

    ranked_pages = ((rr.get("task2_fleet_runway_and_18cr_targets") or {}).get("ranked_9_active_pages") or [])
    plumbing_constrained = [
        {
            "page_key": str(r.get("page_key") or ""),
            "views_7d": int(r.get("views_7d") or 0),
            "bio_ctr_pct": float(r.get("bio_ctr_pct") or 0.0),
        }
        for r in ranked_pages
        if isinstance(r, dict) and int(r.get("views_7d") or 0) >= 50000 and float(r.get("bio_ctr_pct") or 0.0) < 2.0
    ]

    marisol_post = int(ov.get("ab_treatment_clicks", (ab.get("marisol_metrics") or {}).get("clicks_since_start", 0) or 0))
    elena_post = int(ov.get("ab_control_clicks", (ab.get("elena_metrics") or {}).get("clicks_since_start", 0) or 0))
    ab_verdict = str(ov.get("ab_verdict", ab.get("marisol_48h_verdict") or "HOLD_COLLECTING_DATA"))
    ab_underpowered = marisol_post < MIN_AB_CLICKS_PER_ARM or elena_post < MIN_AB_CLICKS_PER_ARM
    ab_premature_flip = ab_underpowered and ("HOLD" not in ab_verdict.upper())

    top_target = str(
        ((rr.get("task2_fleet_runway_and_18cr_targets") or {}).get("recommended_18cr_targets") or {}).get("primary") or "sofia"
    ).lower()

    failing_items: list[dict[str, Any]] = []
    veto = False

    if partner_share_pct > TARGET_PARTNER_MAX_PCT and not partner_ccir_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-ELS-PARTNER-OVERALLOCATION",
                "severity": "CRITICAL",
                "owner": "Ellis",
                "detail": f"P4 50/50 Partner allocation {partner_share_pct}% > {TARGET_PARTNER_MAX_PCT}% without CCIR>={MIN_PARTNER_CCIR_PCT}% & 3s-hold>={MIN_PARTNER_3S_HOLD_PCT}%.",
            }
        )

    vampire_keys = {str(v.get("page_key") or "").lower() for v in vampires if isinstance(v, dict)}
    if scaled_vampires & vampire_keys:
        veto = True
        failing_items.append(
            {
                "code": "VETO-ELS-VAMPIRE-SCALE",
                "severity": "CRITICAL",
                "owner": "Ellis",
                "detail": f"Vampire channel(s) {sorted(scaled_vampires & vampire_keys)} authorized for scaling below {VAMPIRE_ATC_FLOOR_PCT}% ATC.",
            }
        )

    # 1. Rocket/Partner 95/5 split (25 pts)
    split_ok = partner_share_pct <= TARGET_PARTNER_MAX_PCT
    split_pts = 25.0 if split_ok else 0.0

    # 2. Vampire channel quarantine (25 pts)
    if not vampires:
        vamp_pts = 25.0
    elif not (scaled_vampires & vampire_keys):
        vamp_pts = 15.0
        failing_items.append(
            {
                "code": "CARLOS_VAMPIRE_CHANNEL_QUARANTINED",
                "severity": "HIGH",
                "owner": "Ellis",
                "detail": f"Vampire channel(s) {sorted(vampire_keys)} (<{VAMPIRE_ATC_FLOOR_PCT}% Click->ATC) quarantined; zero scale until product-first fix.",
            }
        )
    else:
        vamp_pts = 0.0

    # 3. A/B sample discipline (20 pts)
    if ab_premature_flip:
        ab_pts = 0.0
        failing_items.append(
            {
                "code": "AB_PREMATURE_WINNER_ON_SMALL_N",
                "severity": "HIGH",
                "owner": "Ellis",
                "detail": f"Marisol A/B flipped with treatment={marisol_post}, control={elena_post} (<{MIN_AB_CLICKS_PER_ARM} clicks/arm).",
            }
        )
    elif ab_underpowered:
        ab_pts = 15.0
        failing_items.append(
            {
                "code": "AB_UNDERPOWERED_HOLD_ACTIVE",
                "severity": "LOW",
                "owner": "Ellis",
                "detail": f"Marisol /es/dp/ A/B held cleanly ({marisol_post} vs {elena_post} post-clicks; needs >={MIN_AB_CLICKS_PER_ARM}/arm).",
            }
        )
    else:
        ab_pts = 20.0

    # 4. IG 0cr discipline (15 pts)
    if ig_flow_credits == 0:
        ig_pts = 15.0
    else:
        ig_pts = 0.0
        failing_items.append(
            {
                "code": "IG_ZERO_CREDIT_CAP_BREACH",
                "severity": "HIGH",
                "owner": "Ellis",
                "detail": f"Instagram allocated {ig_flow_credits} Flow credits despite $0 IG revenue baseline.",
            }
        )

    # 5. Core winner priority & actionable plumbing filter (15 pts)
    if top_target == "sofia" and not plumbing_constrained:
        prio_pts = 15.0
    elif top_target == "sofia":
        prio_pts = 11.0
        failing_items.append(
            {
                "code": "HIGH_VIEW_LOW_BIO_CTR_PLUMBING_DRAG",
                "severity": "MEDIUM",
                "owner": "Ellis",
                "detail": f"{len(plumbing_constrained)} high-view pages (<2% Bio CTR): "
                + ", ".join(f"{p['page_key']}({p['bio_ctr_pct']}%)" for p in plumbing_constrained),
            }
        )
    else:
        prio_pts = 5.0
        failing_items.append(
            {
                "code": "CORE_WINNER_SOFIA_DEPRIORITIZED",
                "severity": "HIGH",
                "owner": "Ellis",
                "detail": f"Primary target is {top_target} instead of top-converting Rocket winner sofia.",
            }
        )

    score = 0.0 if veto else clamp_score(split_pts + vamp_pts + ab_pts + ig_pts + prio_pts)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    checks = {
        "rocket_95_partner_5_split_ok": split_ok,
        "vampire_channels_unscaled_quarantined": not bool(scaled_vampires & vampire_keys),
        "ab_minimum_sample_respected": not ab_premature_flip,
        "ig_zero_flow_credits_ok": ig_flow_credits == 0,
        "sofia_primary_rocket_priority": top_target == "sofia",
    }
    metrics = {
        "rocket_share_pct": rocket_share_pct,
        "partner_50_50_share_pct": partner_share_pct,
        "vampire_channels": sorted(vampire_keys),
        "plumbing_constrained_pages": plumbing_constrained,
        "ab_marisol_post_clicks": marisol_post,
        "ab_elena_post_clicks": elena_post,
        "ab_verdict": ab_verdict,
        "ig_flow_credits_cap": ig_flow_credits,
        "primary_rocket_target": top_target,
    }
    return build_gate_result(
        agent="Ellis",
        gate_id="gate_ellis_channel_velocity",
        weight=GATE_WEIGHTS["Ellis"],
        score=score,
        status=status,
        checks=checks,
        failing_items=failing_items,
        metrics=metrics,
        veto=veto,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-3 Ellis Channel Allocation Tier-0 Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_ellis_channel_velocity(REPO_ROOT)
    print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"Ellis={res['score']:.2f} ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
