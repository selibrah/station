#!/usr/bin/env python3
"""gate_mrbeast_retention_pacing.py — Tier-0 MrBeast 3s-Hold, Viral Velocity & Pacing Gate (20%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import (
    ACTIVE_FB_PAGES,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    check_morocco_dev_clicks_lock,
    clamp_score,
    read_json,
)

HOLD_3S_TARGET_PCT = 35.0
HOLD_3S_WARN_PCT = 32.0
DURATION_MIN_S = 12.0
DURATION_MAX_S = 18.0
VELOCITY_DECAY_RATIO_FLOOR = 0.50


def _extract_hold_3s_by_page(
    runway_receipt: dict[str, Any],
    waterfall: dict[str, Any],
) -> dict[str, float]:
    out: dict[str, float] = {}
    ranked = ((runway_receipt.get("task2_fleet_runway_and_18cr_targets") or {}).get("ranked_9_active_pages") or [])
    for row in ranked:
        if isinstance(row, dict) and row.get("page_key") and row.get("hold_3s_pct") is not None:
            out[str(row["page_key"]).strip().lower()] = float(row["hold_3s_pct"])
    for row in waterfall.get("per_page") or []:
        if isinstance(row, dict) and row.get("page_key") and row.get("hold_3s_pct") is not None:
            pk = str(row["page_key"]).strip().lower()
            out.setdefault(pk, float(row["hold_3s_pct"]))
    return out


def _extract_velocity_decay(
    click_comparison: dict[str, Any],
    lt_1d: dict[str, Any],
) -> dict[str, Any]:
    data_24h = ((click_comparison.get("stats_24h") or {}).get("data") or {})
    chart = data_24h.get("chartData") or []
    daily_map: dict[str, int] = {}
    for row in chart:
        if isinstance(row, dict) and row.get("date"):
            daily_map[str(row["date"])] = int(row.get("clicks") or 0)

    sorted_dates = sorted(daily_map.keys())
    latest_date = sorted_dates[-1] if sorted_dates else None
    prev_date = sorted_dates[-2] if len(sorted_dates) >= 2 else None
    latest_clicks = daily_map.get(latest_date, 0) if latest_date else 0
    prev_clicks = daily_map.get(prev_date, 0) if prev_date else 0

    recent_7 = [daily_map[d] for d in sorted_dates[-8:-1]] if len(sorted_dates) >= 2 else []
    avg_7d_clicks = round(sum(recent_7) / len(recent_7), 2) if recent_7 else 0.0

    lt1d_data = lt_1d.get("data") or {}
    lt1d_total = int(lt1d_data.get("totalClicks") or 0)
    lpsneg_1d_clicks = 0
    for link in lt1d_data.get("topPerformingLinks") or []:
        if isinstance(link, dict) and "lpsneg" in str(link.get("shortUrl") or "").lower():
            lpsneg_1d_clicks = int(link.get("clicks") or 0)
            break

    lpsneg_alltime = 0
    for link in data_24h.get("topPerformingLinks") or []:
        if isinstance(link, dict) and "lpsneg" in str(link.get("shortUrl") or "").lower():
            lpsneg_alltime = int(link.get("clicks") or 0)
            break

    decay_vs_prev = round(latest_clicks / prev_clicks, 3) if prev_clicks > 0 else 1.0
    viral_refill_needed = (prev_clicks > 0 and decay_vs_prev < VELOCITY_DECAY_RATIO_FLOOR) or (
        avg_7d_clicks > 0 and latest_clicks < avg_7d_clicks * 0.40
    )

    return {
        "latest_date": latest_date,
        "latest_day_clicks": latest_clicks,
        "prev_date": prev_date,
        "prev_day_clicks": prev_clicks,
        "prior_7d_daily_avg_clicks": avg_7d_clicks,
        "decay_ratio_vs_prev_day": decay_vs_prev,
        "lt_1d_total_clicks": lt1d_total,
        "lpsneg_1d_clicks": lpsneg_1d_clicks,
        "lpsneg_alltime_clicks": lpsneg_alltime,
        "viral_refill_needed": viral_refill_needed,
    }


def evaluate_mrbeast_retention_pacing(
    repo_root: Path = REPO_ROOT,
    *,
    runway_receipt: dict[str, Any] | None = None,
    waterfall: dict[str, Any] | None = None,
    click_comparison: dict[str, Any] | None = None,
    lt_1d: dict[str, Any] | None = None,
    tail_fix_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    wf = waterfall if waterfall is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    cc = click_comparison if click_comparison is not None else read_json(repo_root / "scratch" / "click_comparison_20261216_1506z.json", {})
    l1 = lt_1d if lt_1d is not None else read_json(repo_root / "scratch" / "lt_1d_now_1506z.json", {})
    tf = tail_fix_receipt if tail_fix_receipt is not None else read_json(repo_root / "scratch" / "p4_grace_v3_tail_fix_receipt.json", {})

    hold_map = _extract_hold_3s_by_page(rr, wf)
    pages_ge_target = [pk for pk in ACTIVE_FB_PAGES if hold_map.get(pk, 0.0) >= HOLD_3S_TARGET_PCT]
    pages_warn_band = [pk for pk in ACTIVE_FB_PAGES if HOLD_3S_WARN_PCT <= hold_map.get(pk, 0.0) < HOLD_3S_TARGET_PCT]
    pages_below_warn = [pk for pk in ACTIVE_FB_PAGES if pk in hold_map and hold_map[pk] < HOLD_3S_WARN_PCT]

    vel = _extract_velocity_decay(cc, l1)
    container = tf.get("container_verified") or {}
    duration_s = float(container.get("duration_s") or 0.0)
    duration_ok = DURATION_MIN_S <= duration_s <= DURATION_MAX_S

    lock_ok, lock_observed = check_morocco_dev_clicks_lock(
        waterfall=wf,
        click_comparison=cc,
        runway_receipt=rr,
    )

    failing_items: list[dict[str, Any]] = []
    if pages_below_warn:
        detail_parts = [f"{pk} {hold_map[pk]:.1f}%" for pk in pages_below_warn]
        failing_items.append(
            {
                "code": "LOW_3S_HOLD_BELOW_WARN_32PCT",
                "severity": "HIGH",
                "pages": pages_below_warn,
                "detail": f"{len(pages_below_warn)}/9 pages below {HOLD_3S_WARN_PCT:.0f}% 3s-hold floor: {', '.join(detail_parts)} (target >= {HOLD_3S_TARGET_PCT:.0f}%).",
                "owner": "MrBeast",
            }
        )
    if pages_warn_band:
        detail_parts = [f"{pk} {hold_map[pk]:.1f}%" for pk in pages_warn_band]
        failing_items.append(
            {
                "code": "HOLD_3S_BELOW_35PCT_TARGET",
                "severity": "MEDIUM",
                "pages": pages_warn_band,
                "detail": f"{len(pages_warn_band)}/9 pages in 32-35% warn band: {', '.join(detail_parts)}.",
                "owner": "MrBeast",
            }
        )
    if vel["viral_refill_needed"]:
        failing_items.append(
            {
                "code": "VIRAL_REFILL_NEEDED",
                "severity": "HIGH",
                "detail": (
                    f"Viral-tail velocity cooling: {vel['latest_date']}={vel['latest_day_clicks']} clicks vs "
                    f"{vel['prev_date']}={vel['prev_day_clicks']} (7d avg {vel['prior_7d_daily_avg_clicks']}); "
                    f"lpsneg 1d={vel['lpsneg_1d_clicks']} (all-time {vel['lpsneg_alltime_clicks']})."
                ),
                "owner": "MrBeast",
            }
        )
    if not duration_ok:
        failing_items.append(
            {
                "code": "RENDER_DURATION_OUTSIDE_SWEET_SPOT",
                "severity": "HIGH",
                "detail": f"Rendered duration {duration_s:.2f}s outside {DURATION_MIN_S:.1f}-{DURATION_MAX_S:.1f}s sweet spot.",
                "owner": "MrBeast",
            }
        )

    hold_pts = 45.0 * ((len(pages_ge_target) + 0.5 * len(pages_warn_band)) / len(ACTIVE_FB_PAGES))
    if not vel["viral_refill_needed"]:
        vel_pts = 30.0
    else:
        vel_pts = 30.0 * min(1.0, vel["decay_ratio_vs_prev_day"])
    dur_pts = 25.0 if duration_ok else 0.0

    score = clamp_score(hold_pts + vel_pts + dur_pts)
    status = "PASS" if (not pages_below_warn and not vel["viral_refill_needed"] and duration_ok and len(pages_ge_target) >= 6) else ("FAIL" if score < 50.0 else "WARN")

    return build_gate_result(
        agent="MrBeast",
        gate_id="gate_mrbeast_retention_pacing",
        weight=GATE_WEIGHTS["MrBeast"],
        score=score,
        status=status,
        checks={
            "all_9_pages_ge_32pct_warn": len(pages_below_warn) == 0 and len(hold_map) >= 9,
            "viral_velocity_healthy": not vel["viral_refill_needed"],
            "rendered_duration_12_to_18s": duration_ok,
            "zero_click_lock_280_verified": lock_ok,
        },
        failing_items=failing_items,
        metrics={
            "hold_3s_by_page": hold_map,
            "pages_ge_35pct_target": pages_ge_target,
            "pages_32_to_35pct_band": pages_warn_band,
            "pages_below_32pct_warn": pages_below_warn,
            "velocity": vel,
            "latest_rendered_duration_s": duration_s,
            "duration_sweet_spot_s": [DURATION_MIN_S, DURATION_MAX_S],
            "morocco_dev_clicks_observed": lock_observed,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 MrBeast 3s-Hold & Retention Pacing Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_mrbeast_retention_pacing()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(
            f"MrBeast Gate: {res['score']}/100 ({res['status']}) | "
            f">=35%={len(m['pages_ge_35pct_target'])}/9 <32%={len(m['pages_below_32pct_warn'])}/9 "
            f"vel={m['velocity']['latest_day_clicks']}/{m['velocity']['prev_day_clicks']} dur={m['latest_rendered_duration_s']}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
