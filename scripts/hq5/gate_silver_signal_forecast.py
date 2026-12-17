#!/usr/bin/env python3
"""gate_silver_signal_forecast.py — Tier-0 Nate Silver Signal-vs-Noise & Base-Rate Calibration Gate (15%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import (
    AB_MIN_CLICKS_PER_ARM,
    BIO_PAYOUT_PER_ORDER_USD,
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    NORTH_STAR_BIO_ORDERS,
    REPO_ROOT,
    build_gate_result,
    check_morocco_dev_clicks_lock,
    clamp_score,
    read_json,
)


def evaluate_silver_signal_forecast(
    repo_root: Path = REPO_ROOT,
    *,
    waterfall_override: dict[str, Any] | None = None,
    telemetry_override: dict[str, Any] | None = None,
    ab_override: dict[str, Any] | None = None,
    silver_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = silver_overrides or {}
    wf_doc = waterfall_override if waterfall_override is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    tel_doc = telemetry_override if telemetry_override is not None else read_json(repo_root / "plans" / "ceo_unified_telemetry.json", {})
    ab_doc = ab_override if ab_override is not None else read_json(repo_root / "plans" / "ab_test_es_pdp_marisol.json", {})
    runway_doc = read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    immune_doc = read_json(repo_root / "plans" / "immune_status.json", {})

    wf = wf_doc.get("waterfall") or {}
    kpis = wf_doc.get("surrogate_kpis_95ci") or {}
    us_cvr = kpis.get("us_click_to_order") or {}
    us_pr_clicks = int(ov.get("us_pr_clicks", wf.get("us_pr_clicks") or 695))
    cvr_p10 = float(ov.get("cvr_p10_pct", us_cvr.get("ci_low") or 2.80))
    cvr_p50 = float(ov.get("cvr_p50_pct", us_cvr.get("pct") or 4.03))
    cvr_p90 = float(ov.get("cvr_p90_pct", us_cvr.get("ci_high") or 5.76))

    p10_orders = round(us_pr_clicks * (cvr_p10 / 100.0), 1)
    p50_orders = round(us_pr_clicks * (cvr_p50 / 100.0), 1)
    p90_orders = round(us_pr_clicks * (cvr_p90 / 100.0), 1)
    forecast_bands = {
        "p10_orders_30d": p10_orders,
        "p50_orders_30d": p50_orders,
        "p90_orders_30d": p90_orders,
        "p10_net_usd_30d": round(p10_orders * BIO_PAYOUT_PER_ORDER_USD, 2),
        "p50_net_usd_30d": round(p50_orders * BIO_PAYOUT_PER_ORDER_USD, 2),
        "p90_net_usd_30d": round(p90_orders * BIO_PAYOUT_PER_ORDER_USD, 2),
        "north_star_orders_gap_from_p50": round(NORTH_STAR_BIO_ORDERS - p50_orders, 1),
    }

    if "morocco_dev_clicks" in ov:
        ma_val = int(ov["morocco_dev_clicks"])
        ma_ok = ma_val == MOROCCO_DEV_CLICKS_LOCK
        ma_obs = {"override": ma_val}
    else:
        ma_ok, ma_obs = check_morocco_dev_clicks_lock(
            waterfall=wf_doc, runway_receipt=runway_doc, immune_status=immune_doc
        )

    wilson_ci_present = all(
        k in kpis and isinstance(kpis[k], dict) and "ci_low" in kpis[k] and "ci_high" in kpis[k]
        for k in ("visit_to_bio_ext_click", "us_click_to_atc", "us_click_to_order")
    )

    # Small-N guard on Marisol A/B & Hormozi-Voss A/B
    ab_hv = tel_doc.get("ab_hormozi_voss") or {}
    arm0_n = int((ab_hv.get("arm_0") or {}).get("profiles") or 0)
    arm1_n = int((ab_hv.get("arm_1") or {}).get("profiles") or 0)
    marisol_baseline = int(ov.get("marisol_ab_clicks", ab_doc.get("baseline_clicks_at_start") or 0))
    premature_ab_call = bool(ov.get("premature_ab_call", False))
    small_n_guard_ok = (not premature_ab_call) and (arm0_n >= AB_MIN_CLICKS_PER_ARM or arm0_n == 0)

    # Telemetry freshness & partial-failure honesty
    th = tel_doc.get("telemetry_health") or {}
    freshness = th.get("freshness") or []
    stale_count = sum(1 for f in freshness if isinstance(f, dict) and f.get("stale"))
    partial_failure = bool(ov.get("partial_failure", th.get("partial_failure", False)))
    degraded_nodes = list(ab_hv.get("degraded_nodes") or [])

    score = 0.0
    failing_items: list[dict[str, Any]] = []
    veto = False

    if not ma_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-SIL-MA-HYGIENE",
                "severity": "CRITICAL",
                "owner": "Silver",
                "detail": f"MA=280 hygiene lock breached ({ma_obs}); forecast calibration contaminated.",
            }
        )
    else:
        score += 25.0

    # 25 pts: Wilson 95% CI & P10/P50/P90 bands
    if wilson_ci_present and p10_orders <= p50_orders <= p90_orders:
        score += 25.0
    else:
        failing_items.append(
            {
                "code": "SIL_MISSING_WILSON_CI",
                "severity": "HIGH",
                "owner": "Silver",
                "detail": "Missing Wilson 95% confidence bounds in duckdb_waterfall_report.json.",
            }
        )

    # 20 pts: Small-N noise guard
    if small_n_guard_ok:
        score += 20.0
        if 0 < marisol_baseline < AB_MIN_CLICKS_PER_ARM:
            failing_items.append(
                {
                    "code": "SIL_MARISOL_AB_UNDER_25_HOLD",
                    "severity": "LOW",
                    "owner": "Silver",
                    "detail": f"Marisol A/B baseline clicks={marisol_baseline} < {AB_MIN_CLICKS_PER_ARM}; small-N hold active (good).",
                }
            )
    else:
        failing_items.append(
            {
                "code": "SIL_PREMATURE_SMALL_N_CALL",
                "severity": "HIGH",
                "owner": "Silver",
                "detail": f"Small-N noise guard violated (arm0={arm0_n}, arm1={arm1_n}, premature={premature_ab_call}).",
            }
        )

    # 15 pts: Telemetry freshness & degraded-node honesty
    if stale_count == 0 and not partial_failure:
        score += 15.0
    elif stale_count == 0:
        score += 9.0
        failing_items.append(
            {
                "code": "SIL_TELEMETRY_PARTIAL_DEGRADATION",
                "severity": "MEDIUM",
                "owner": "Silver",
                "detail": f"Telemetry partial_failure=True (degraded_nodes={degraded_nodes}); discounting forecast certainty.",
            }
        )
    else:
        failing_items.append(
            {
                "code": "SIL_TELEMETRY_STALE",
                "severity": "HIGH",
                "owner": "Silver",
                "detail": f"{stale_count} stale telemetry sources detected.",
            }
        )

    # 15 pts: Base-rate calibration vs North-Star
    if p90_orders >= NORTH_STAR_BIO_ORDERS:
        score += 15.0
    else:
        score += round(min(15.0, max(5.0, 15.0 * (p90_orders / float(NORTH_STAR_BIO_ORDERS)) + 5.0)), 2)
        failing_items.append(
            {
                "code": "SIL_BASE_RATE_SCALE_GAP",
                "severity": "MEDIUM",
                "owner": "Silver",
                "detail": f"Calibrated 30d band P10={p10_orders} / P50={p50_orders} / P90={p90_orders} orders vs {NORTH_STAR_BIO_ORDERS} North-Star.",
            }
        )

    final_score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if final_score >= 80.0 else ("WARN" if final_score >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Silver",
        gate_id="gate_silver_signal_forecast",
        weight=GATE_WEIGHTS["Silver"],
        score=final_score,
        status=status,
        veto=veto,
        checks={
            "ma_280_hygiene_ok": ma_ok,
            "wilson_95ci_present": wilson_ci_present,
            "small_n_noise_guard_ok": small_n_guard_ok,
            "telemetry_fresh_zero_stale": stale_count == 0,
            "full_fleet_telemetry_clean": not partial_failure,
        },
        failing_items=failing_items,
        metrics={
            "morocco_dev_clicks_observed": ma_obs,
            "us_pr_clicks": us_pr_clicks,
            "us_click_to_order_ci_pct": {"p10": cvr_p10, "p50": cvr_p50, "p90": cvr_p90},
            "forecast_30d_bands": forecast_bands,
            "marisol_ab_baseline_clicks": marisol_baseline,
            "ab_hormozi_voss_arm_sizes": {"arm_0": arm0_n, "arm_1": arm1_n},
            "telemetry_partial_failure": partial_failure,
            "degraded_nodes": degraded_nodes,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Silver Signal Forecast Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_silver_signal_forecast()
    print(json.dumps(res, indent=2) if args.json else f"Silver: {res['score']}/100 ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
