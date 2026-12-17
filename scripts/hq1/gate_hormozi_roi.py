#!/usr/bin/env python3
"""gate_hormozi_roi.py — Tier-0 Hormozi North-Star, Bio-Share, Vampire-Video & EV/Credit Gate (20%)."""
from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq1 import (
    GATE_WEIGHTS,
    NORTH_STAR_MONTHLY_USD,
    ORDERS_NEEDED_MONTHLY,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    parse_live_bios_count,
    read_json,
)

VAMPIRE_ATC_THRESHOLD_PCT = 6.0
VAMPIRE_MIN_CLICKS = 20
P2_BIO_CTR_HEALTHY_PCT = 2.5
MIN_MATURE_AGE_HOURS = 48.0
ORDERS_ATTRIBUTION_LAG_HOURS = 48
FORENSIC_STALE_MAX_HOURS = 24.0


def _compute_forensic_snapshot_staleness(
    forensic: dict[str, Any],
    forensic_path: Path,
    *,
    loaded_from_disk: bool,
    now_ts: float,
) -> tuple[float | None, bool]:
    """Compute age (hours) & staleness flag for plans/m43b_carlos_forensic_data.json."""
    ts: float | None = None
    for key in ("generated_at_utc", "captured_at_utc", "ts_utc"):
        raw = forensic.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                ts = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
                break
            except ValueError:
                pass
    if ts is None:
        nc = forensic.get("nexus_cache") or {}
        for key in ("nexus_updated_ts", "updated_ts", "linktwin_updated_ts"):
            val = nc.get(key)
            if isinstance(val, (int, float)) and float(val) > 0:
                ts = float(val)
                break
    if ts is None and loaded_from_disk and forensic_path.is_file():
        ts = float(forensic_path.stat().st_mtime)
    if ts is None:
        return None, False
    age_h = round(max(0.0, (now_ts - ts) / 3600.0), 2)
    return age_h, age_h > FORENSIC_STALE_MAX_HOURS


def _extract_cohort_age_hours(obj: dict[str, Any], fallback: dict[str, Any] | None = None) -> float | None:
    for src in (obj, fallback or {}):
        for k in ("cohort_age_hours", "click_window_age_hours", "mature_age_hours"):
            v = src.get(k)
            if v is not None and not isinstance(v, bool):
                try:
                    return float(v)
                except (TypeError, ValueError):
                    pass
    return None


def _detect_vampire_videos_with_maturity(
    forensic: dict[str, Any],
    waterfall: dict[str, Any],
    *,
    atc_threshold_pct: float = VAMPIRE_ATC_THRESHOLD_PCT,
    min_clicks: int = VAMPIRE_MIN_CLICKS,
    min_mature_age_hours: float = MIN_MATURE_AGE_HOURS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Detect pages with high click volume whose Click->ATC collapses, enforcing MIN_MATURE_AGE_HOURS=48."""
    vampires: list[dict[str, Any]] = []
    held_pending: list[dict[str, Any]] = []
    seen: set[str] = set()

    for pk in ("carlos", "sofia", "marisol", "elena", "hector", "lupita", "ray", "denise", "grace"):
        block = forensic.get(pk)
        if not isinstance(block, dict):
            continue
        totals = (block.get("amazon_lens") or {}).get("totals") or {}
        clicks = int(totals.get("clicks") or 0)
        atc = int(totals.get("added_to_cart") or 0)
        dpv = int(totals.get("page_views") or 0)
        age_h = _extract_cohort_age_hours(totals, block)
        mature_lens = bool(
            totals.get("mature_lens_backed")
            or block.get("mature_lens_backed")
            or (age_h is None and dpv > 0 and atc > 0)
        )
        if clicks >= min_clicks:
            atc_pct = round(100.0 * atc / clicks, 2)
            if atc_pct < atc_threshold_pct:
                seen.add(pk)
                if (age_h is not None and age_h < min_mature_age_hours and not mature_lens) or bool(block.get("pending_48h_lag")):
                    held_pending.append(
                        {
                            "page_key": pk,
                            "status": "HOLD_PENDING_48H_LAG",
                            "clicks": clicks,
                            "added_to_cart": atc,
                            "atc_pct": atc_pct,
                            "cohort_age_hours": age_h,
                            "min_mature_age_hours": min_mature_age_hours,
                            "mature_lens_backed": mature_lens,
                            "reason": f"IMMATURE_COHORT_LT_{int(min_mature_age_hours)}H_LAG",
                        }
                    )
                else:
                    vampires.append(
                        {
                            "page_key": pk,
                            "clicks": clicks,
                            "added_to_cart": atc,
                            "atc_pct": atc_pct,
                            "threshold_pct": atc_threshold_pct,
                            "mature_lens_backed": mature_lens,
                            "cohort_age_hours": age_h,
                        }
                    )

    for row in waterfall.get("per_page") or []:
        if not isinstance(row, dict):
            continue
        pk = str(row.get("page_key") or "").lower()
        if not pk or pk in seen:
            continue
        clicks = int(row.get("lens_clicks") or row.get("clicks") or 0)
        atc = int(row.get("lens_atc") or row.get("added_to_cart") or 0)
        dpv = int(row.get("lens_page_views") or row.get("page_views") or 0)
        age_h = _extract_cohort_age_hours(row)
        mature_lens = bool(row.get("mature_lens_backed") or (age_h is None and dpv > 0 and atc > 0))
        atc_pct_raw = row.get("click_to_atc_pct") if row.get("click_to_atc_pct") is not None else row.get("atc_per_click_pct")
        if atc_pct_raw is None and clicks >= min_clicks:
            atc_pct_raw = 100.0 * atc / clicks
        if clicks >= min_clicks and atc_pct_raw is not None and float(atc_pct_raw) < atc_threshold_pct:
            if (age_h is not None and age_h < min_mature_age_hours and not mature_lens) or bool(row.get("pending_48h_lag")):
                held_pending.append(
                    {
                        "page_key": pk,
                        "status": "HOLD_PENDING_48H_LAG",
                        "clicks": clicks,
                        "added_to_cart": atc,
                        "atc_pct": round(float(atc_pct_raw), 2),
                        "cohort_age_hours": age_h,
                        "min_mature_age_hours": min_mature_age_hours,
                        "mature_lens_backed": mature_lens,
                        "reason": f"IMMATURE_COHORT_LT_{int(min_mature_age_hours)}H_LAG",
                    }
                )
            else:
                vampires.append(
                    {
                        "page_key": pk,
                        "clicks": clicks,
                        "added_to_cart": atc,
                        "atc_pct": round(float(atc_pct_raw), 2),
                        "threshold_pct": atc_threshold_pct,
                        "mature_lens_backed": mature_lens,
                        "cohort_age_hours": age_h,
                    }
                )
    return vampires, held_pending


def _detect_vampire_videos(
    forensic: dict[str, Any],
    waterfall: dict[str, Any],
    *,
    atc_threshold_pct: float = VAMPIRE_ATC_THRESHOLD_PCT,
    min_clicks: int = VAMPIRE_MIN_CLICKS,
) -> list[dict[str, Any]]:
    """Detect mature vampire pages with high click volume whose Click->ATC collapses (<6%)."""
    vampires, _ = _detect_vampire_videos_with_maturity(
        forensic, waterfall, atc_threshold_pct=atc_threshold_pct, min_clicks=min_clicks
    )
    return vampires


def _rank_hq1_tasks(strategy: dict[str, Any]) -> list[dict[str, Any]]:
    """Rank candidate HQ-1 initiatives strictly by EV per Flow credit ($0/0cr first)."""
    comp = (strategy.get("executive_verdict") or {}).get("component_decisions") or {}
    candidates = [
        (
            "option_d_fb_bio_150_plumbing_unlock",
            "Deploy 9/9 m43d FB Bios + Pinned FAQs + P2 Block4 Rescue",
            comp.get("option_d_fb_bio_150_plumbing_unlock") or {"verdict": "GO_P0_IMMEDIATE", "credits": 0, "expected_30d_ev_usd": [2961, 5499]},
        ),
        (
            "option_b_strict_persona_quarantine",
            "Enforce Persona Isolation & Zero-Vampire Guard",
            comp.get("option_b_strict_persona_quarantine") or {"verdict": "GO_ENFORCE_LOCK", "credits": 0, "expected_30d_ev_usd": [2397, 4230]},
        ),
        (
            "option_c_24cr_intent_locked_trojan_horse",
            "Gated 24cr 1-Clip Intent-Locked Trojan-Horse Hook",
            comp.get("option_c_24cr_intent_locked_trojan_horse") or {"verdict": "MODIFY_GATED_DAY_2_3", "credits_range": [24, 48], "expected_30d_ev_usd_post_plumbing": [761, 1607]},
        ),
        (
            "option_a_naive_marisol_fooh_recipes_ig",
            "Naive Marisol FOOH / Recipes / IG Split (KILLED)",
            comp.get("option_a_naive_marisol_fooh_recipes_ig") or {"verdict": "KILL", "credits_avoided": [144, 216], "expected_30d_ev_usd": [0, 42]},
        ),
    ]
    ranked: list[dict[str, Any]] = []
    for task_id, label, rec in candidates:
        ev_range = rec.get("expected_30d_ev_usd") or rec.get("expected_30d_ev_usd_post_plumbing") or [0, 0]
        ev_mid = round((float(ev_range[0]) + float(ev_range[-1])) / 2.0, 2)
        cr = rec.get("credits")
        if cr is None:
            cr_range = rec.get("credits_range") or rec.get("credits_avoided") or [0]
            cr = cr_range[0]
        credits = int(cr or 0)
        verdict = str(rec.get("verdict") or "")
        is_killed = verdict == "KILL"
        ev_per_credit = (0.0 if is_killed else float("inf")) if credits == 0 else round(ev_mid / credits, 2)
        ranked.append(
            {
                "task_id": task_id,
                "label": label,
                "verdict": verdict,
                "credits": credits,
                "ev_mid_usd": ev_mid,
                "ev_per_credit_usd": "INF_ZERO_CREDIT" if ev_per_credit == float("inf") else ev_per_credit,
                "_sort_key": (-1 if is_killed else 1, 1 if (credits == 0 and not is_killed) else 0, ev_mid if credits == 0 else ev_per_credit),
            }
        )
    ranked.sort(key=lambda r: r["_sort_key"], reverse=True)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx
        item.pop("_sort_key", None)
    return ranked


def evaluate_hormozi_roi(
    repo_root: Path = REPO_ROOT,
    *,
    waterfall: dict[str, Any] | None = None,
    forensic: dict[str, Any] | None = None,
    strategy: dict[str, Any] | None = None,
    live_bios_receipt: dict[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    now = float(now_ts) if now_ts is not None else time.time()
    forensic_path = repo_root / "plans" / "m43b_carlos_forensic_data.json"
    wf = waterfall if waterfall is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    fr = forensic if forensic is not None else read_json(forensic_path, {})
    st = strategy if strategy is not None else read_json(repo_root / "scratch" / "carbon_marisol_4g_strategy.json", {})
    live_rec = live_bios_receipt if live_bios_receipt is not None else read_json(repo_root / "scratch" / "day1_live_bios_dms_receipt.json", {})
    forensic_age_h, forensic_stale = _compute_forensic_snapshot_staleness(
        fr, forensic_path, loaded_from_disk=(forensic is None), now_ts=now
    )

    wf_totals = wf.get("waterfall") or {}
    ns_base = st.get("north_star_baseline") or {}
    ch_share = ns_base.get("channel_revenue_share") or {}

    current_net_usd = float(
        wf_totals.get("est_net_comm_150_usd")
        or ns_base.get("current_est_net_comm_150_usd")
        or 0.0
    )
    target_usd = float(ns_base.get("target_monthly_net_usd") or NORTH_STAR_MONTHLY_USD)
    attainment_pct = round(100.0 * current_net_usd / target_usd, 2) if target_usd > 0 else 0.0
    lens_orders = int(wf_totals.get("lens_orders") or 0)
    orders_needed = int(wf_totals.get("orders_needed_40k_net") or ns_base.get("orders_needed_monthly") or ORDERS_NEEDED_MONTHLY)

    per_page = {str(r.get("page_key") or "").lower(): r for r in (wf.get("per_page") or []) if isinstance(r, dict)}
    bio_ext_sum = sum(int(r.get("bio_ext_clicks") or 0) for r in per_page.values())
    dm_ext_sum = sum(int(r.get("dm_ext_clicks") or 0) for r in per_page.values())
    if "bio_click_share_pct" in ch_share:
        bio_share_pct = float(ch_share["bio_click_share_pct"])
        dm_share_pct = float(ch_share.get("dm_click_share_pct") or round(100.0 - bio_share_pct, 2))
    elif (bio_ext_sum + dm_ext_sum) > 0:
        bio_share_pct = round(100.0 * bio_ext_sum / (bio_ext_sum + dm_ext_sum), 2)
        dm_share_pct = round(100.0 - bio_share_pct, 2)
    else:
        bio_share_pct, dm_share_pct = 0.0, 0.0

    vampires, vampire_holds = _detect_vampire_videos_with_maturity(fr, wf)
    ranked_tasks = _rank_hq1_tasks(st)

    p2_pages = ("marisol", "elena", "hector")
    p2_visits = sum(int((per_page.get(p) or {}).get("visits") or 0) for p in p2_pages)
    marisol_visits = int((per_page.get("marisol") or {}).get("visits") or 0)
    marisol_bio_ctr_pct = float((per_page.get("marisol") or {}).get("bio_ctr_pct") or 0.0)
    sofia_bio_ctr_pct = float((per_page.get("sofia") or {}).get("bio_ctr_pct") or 0.0)
    live_bios_deployed = parse_live_bios_count(live_rec)

    if p2_visits > 0 and marisol_bio_ctr_pct < P2_BIO_CTR_HEALTHY_PCT and live_bios_deployed < 9:
        primary_constraint = "visit_to_bio_plumbing_collapse"
    elif vampires:
        primary_constraint = "vampire_video_audience_intent_poisoning"
    elif attainment_pct < 50.0:
        primary_constraint = "north_star_us_view_and_order_scale"
    else:
        primary_constraint = "healthy_scaling"

    failing_items: list[dict[str, Any]] = []
    if attainment_pct < 25.0:
        failing_items.append(
            {
                "code": "NORTH_STAR_GAP",
                "severity": "HIGH",
                "detail": f"Est Net Comm ${current_net_usd:,.2f} / ${target_usd:,.0f} ({attainment_pct}% attainment; {lens_orders}/{orders_needed} orders).",
                "owner": "Hormozi",
            }
        )
    for v in vampires:
        failing_items.append(
            {
                "code": "VAMPIRE_VIDEO_LOW_ATC",
                "severity": "HIGH",
                "page_key": v["page_key"],
                "detail": f"{v['page_key']} Click->ATC {v['atc_pct']}% ({v['added_to_cart']}/{v['clicks']}) < {v['threshold_pct']}% Vampire threshold.",
                "owner": "Hormozi",
            }
        )
    if primary_constraint == "visit_to_bio_plumbing_collapse":
        failing_items.append(
            {
                "code": "P2_VISIT_TO_BIO_COLLAPSE",
                "severity": "CRITICAL",
                "detail": f"P2 Visit->Bio CTR collapse (Marisol {marisol_bio_ctr_pct}% on {marisol_visits} visits vs Sofia {sofia_bio_ctr_pct}%) with {live_bios_deployed}/9 live Bios deployed.",
                "owner": "Hormozi",
            }
        )

    ns_pts = min(25.0, attainment_pct * 0.25)
    bio_pts = 20.0 if bio_share_pct >= 90.0 else (10.0 if bio_share_pct >= 70.0 else 0.0)
    vampire_pts = max(0.0, 25.0 - 12.5 * len(vampires))
    if marisol_bio_ctr_pct >= P2_BIO_CTR_HEALTHY_PCT:
        plumbing_pts = 30.0
    elif live_bios_deployed >= 9:
        plumbing_pts = 15.0
    else:
        plumbing_pts = 0.0
    score = clamp_score(ns_pts + bio_pts + vampire_pts + plumbing_pts)

    status = "PASS" if (score >= 75.0 and not vampires and live_bios_deployed >= 9) else ("FAIL" if score < 40.0 else "WARN")

    return build_gate_result(
        agent="Hormozi",
        gate_id="gate_hormozi_roi",
        weight=GATE_WEIGHTS["Hormozi"],
        score=score,
        status=status,
        checks={
            "north_star_attainment_pct": attainment_pct,
            "bio_dominant_funnel": bio_share_pct >= 90.0,
            "vampire_video_free": len(vampires) == 0,
            "p2_plumbing_unlocked": live_bios_deployed >= 9 or marisol_bio_ctr_pct >= P2_BIO_CTR_HEALTHY_PCT,
        },
        failing_items=failing_items,
        metrics={
            "current_est_net_comm_150_usd": current_net_usd,
            "target_monthly_net_usd": target_usd,
            "target_attainment_pct": attainment_pct,
            "lens_orders": lens_orders,
            "orders_needed_monthly": orders_needed,
            "bio_click_share_pct": bio_share_pct,
            "dm_click_share_pct": dm_share_pct,
            "vampire_videos": vampires,
            "vampire_holds_pending_48h_lag": vampire_holds,
            "attribution_lag_hours": ORDERS_ATTRIBUTION_LAG_HOURS,
            "min_mature_age_hours": MIN_MATURE_AGE_HOURS,
            "forensic_snapshot_path": "plans/m43b_carlos_forensic_data.json",
            "forensic_snapshot_age_hours": forensic_age_h,
            "forensic_snapshot_stale": forensic_stale,
            "forensic_snapshot_stale_threshold_hours": FORENSIC_STALE_MAX_HOURS,
            "primary_constraint": primary_constraint,
            "ranked_hq1_tasks": ranked_tasks,
            "top_roi_task": ranked_tasks[0] if ranked_tasks else None,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Hormozi ROI & North-Star Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_hormozi_roi()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Hormozi Gate: {res['score']}/100 ({res['status']}) | constraint={res['metrics']['primary_constraint']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
