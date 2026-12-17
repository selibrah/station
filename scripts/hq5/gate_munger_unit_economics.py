#!/usr/bin/env python3
"""gate_munger_unit_economics.py — Tier-0 Charlie Munger Unit Economics & Attribution Reality Gate (20%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import (
    BIO_PAYOUT_PER_ORDER_USD,
    FLOW_LIVE_RUNWAY_BASELINE_CR,
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    NORTH_STAR_BIO_ORDERS,
    NORTH_STAR_MONTHLY_USD,
    REPO_ROOT,
    VAMPIRE_ATC_THRESHOLD_PCT,
    build_gate_result,
    check_morocco_dev_clicks_lock,
    clamp_score,
    read_json,
)


def evaluate_munger_unit_economics(
    repo_root: Path = REPO_ROOT,
    *,
    waterfall_override: dict[str, Any] | None = None,
    telemetry_override: dict[str, Any] | None = None,
    hq1_override: dict[str, Any] | None = None,
    flow_balance_override: dict[str, Any] | None = None,
    munger_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = munger_overrides or {}
    wf_doc = waterfall_override if waterfall_override is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    tel_doc = telemetry_override if telemetry_override is not None else read_json(repo_root / "plans" / "ceo_unified_telemetry.json", {})
    hq1_doc = hq1_override if hq1_override is not None else read_json(repo_root / "scratch" / "hq1_daily_scorecard.json", {})
    flow_doc = flow_balance_override if flow_balance_override is not None else read_json(repo_root / "scratch" / "live_flow_balance_20261216_1545z.json", {})
    runway_doc = read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    immune_doc = read_json(repo_root / "plans" / "immune_status.json", {})

    wf = wf_doc.get("waterfall") or {}
    money = tel_doc.get("money_funnel") or {}
    asin = (tel_doc.get("fleet_heartbeat") or {}).get("asin_canary") or {}
    hormozi_metrics = {}
    for g in hq1_doc.get("gates") or []:
        if isinstance(g, dict) and g.get("agent") == "Hormozi":
            hormozi_metrics = g.get("metrics") or {}
            break

    if "morocco_dev_clicks" in ov:
        ma_val = int(ov["morocco_dev_clicks"])
        ma_ok = ma_val == MOROCCO_DEV_CLICKS_LOCK
        ma_obs = {"override": ma_val}
    else:
        ma_ok, ma_obs = check_morocco_dev_clicks_lock(
            waterfall=wf_doc, runway_receipt=runway_doc, immune_status=immune_doc
        )

    bio_share = float(ov.get("bio_click_share_pct", hormozi_metrics.get("bio_click_share_pct") or 97.4))
    dm_share = float(ov.get("dm_click_share_pct", hormozi_metrics.get("dm_click_share_pct") or 2.56))
    orders_30d = int(ov.get("orders_30d", wf.get("lens_orders") or money.get("orders_30d") or 0))
    net_comm = float(ov.get("net_comm_150_usd", wf.get("est_net_comm_150_usd") or money.get("net_comm_150_usd") or 0.0))
    net_epc = float(ov.get("net_epc_us_click_usd", wf.get("net_epc_us_click_usd") or 0.0))
    us_atc_pct = float(ov.get("us_click_to_atc_pct", ((wf_doc.get("surrogate_kpis_95ci") or {}).get("us_click_to_atc") or {}).get("pct") or money.get("us_atc_rate_pct") or 0.0))

    live_credits = int(ov.get("live_flow_credits", flow_doc.get("live_credits_remaining") or FLOW_LIVE_RUNWAY_BASELINE_CR))
    asin_in_stock = bool(ov.get("asin_in_stock", asin.get("in_stock", True)))
    buybox_price = float(ov.get("buybox_price_usd", asin.get("price_usd") or 39.99))
    cash_spend = float(ov.get("cash_spend_usd", (tel_doc.get("hard_locks") or {}).get("cash_spend_usd", 0.0)))

    vampires = hormozi_metrics.get("vampire_videos") or []
    if "vampire_count" in ov:
        vampire_count = int(ov["vampire_count"])
    else:
        vampire_count = len(vampires)

    attainment_pct = round(100.0 * orders_30d / float(NORTH_STAR_BIO_ORDERS), 2)
    score = 0.0
    failing_items: list[dict[str, Any]] = []
    veto = False

    if not ma_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-MUN-ZERO-CLICK-280",
                "severity": "CRITICAL",
                "owner": "Munger",
                "detail": f"morocco_dev_clicks lock breached ({ma_obs}); expected {MOROCCO_DEV_CLICKS_LOCK}.",
            }
        )
    else:
        score += 10.0

    # 25 pts: Bio 150% ($68.93/order) vs DM 50% margin discipline + BuyBox
    if bio_share >= 90.0:
        score += 15.0
    elif bio_share >= 75.0:
        score += 9.0
        failing_items.append(
            {
                "code": "MUN_DM_50PCT_MARGIN_DILUTION",
                "severity": "MEDIUM",
                "owner": "Munger",
                "detail": f"Bio click share {bio_share:.1f}% < 90%; DM 50% tier cuts unit payout by 3x vs $68.93 Bio.",
            }
        )
    else:
        failing_items.append(
            {
                "code": "MUN_BIO_150_LOCK_BREACHED",
                "severity": "HIGH",
                "owner": "Munger",
                "detail": f"Bio click share collapsed to {bio_share:.1f}% (DM share {dm_share:.1f}%).",
            }
        )

    if asin_in_stock and buybox_price >= 34.99 and cash_spend == 0.0:
        score += 10.0
    else:
        failing_items.append(
            {
                "code": "MUN_BUYBOX_OR_CASH_SPEND_ALERT",
                "severity": "HIGH",
                "owner": "Munger",
                "detail": f"in_stock={asin_in_stock}, price=${buybox_price:.2f}, cash_spend=${cash_spend:.2f}.",
            }
        )

    # 20 pts: Live Flow credit runway (11,460 baseline / 11,604 snapshot)
    if live_credits >= FLOW_LIVE_RUNWAY_BASELINE_CR:
        score += 20.0
    elif live_credits >= 2000:
        score += 14.0
        failing_items.append(
            {
                "code": "MUN_FLOW_RUNWAY_BELOW_BASELINE",
                "severity": "LOW",
                "owner": "Munger",
                "detail": f"Live Flow runway {live_credits} cr < {FLOW_LIVE_RUNWAY_BASELINE_CR} cr baseline.",
            }
        )
    else:
        score += 5.0
        failing_items.append(
            {
                "code": "MUN_FLOW_RUNWAY_LOW",
                "severity": "HIGH",
                "owner": "Munger",
                "detail": f"Live Flow runway critically low ({live_credits} cr); enforce 0cr/5cr austerity.",
            }
        )

    # 20 pts: US EPC & Click->ATC efficiency
    if net_epc >= 2.0:
        score += 10.0
    else:
        score += max(0.0, round(10.0 * net_epc / 2.0, 2))
        failing_items.append(
            {
                "code": "MUN_LOW_US_NET_EPC",
                "severity": "MEDIUM",
                "owner": "Munger",
                "detail": f"Net EPC per US click ${net_epc:.2f} < $2.00 floor.",
            }
        )
    if us_atc_pct >= 20.0:
        score += 10.0
    else:
        score += max(0.0, round(10.0 * us_atc_pct / 20.0, 2))
        failing_items.append(
            {
                "code": "MUN_US_ATC_UNDER_20PCT",
                "severity": "MEDIUM",
                "owner": "Munger",
                "detail": f"US Click->ATC {us_atc_pct:.2f}% < 20.0% target.",
            }
        )

    # 15 pts: Vampire traffic freedom
    if vampire_count == 0:
        score += 15.0
    else:
        score += max(0.0, 15.0 - 7.5 * vampire_count)
        failing_items.append(
            {
                "code": "MUN_VAMPIRE_INTENT_LEAK",
                "severity": "HIGH",
                "owner": "Munger",
                "detail": f"{vampire_count} Vampire page(s) below {VAMPIRE_ATC_THRESHOLD_PCT}% Click->ATC (e.g. carlos 3.14%).",
            }
        )

    # 10 pts: Honest North-Star 581 Bio orders attainment ($40,000/mo)
    score += round(min(10.0, 10.0 * (orders_30d / float(NORTH_STAR_BIO_ORDERS))), 2)
    if orders_30d < NORTH_STAR_BIO_ORDERS:
        failing_items.append(
            {
                "code": "MUN_NORTH_STAR_581_GAP",
                "severity": "HIGH",
                "owner": "Munger",
                "detail": f"Real 30d orders {orders_30d}/{NORTH_STAR_BIO_ORDERS} Bio orders ({attainment_pct}% of $40k/mo @ ${BIO_PAYOUT_PER_ORDER_USD}/order; net=${net_comm:.2f}).",
            }
        )

    final_score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if final_score >= 80.0 else ("WARN" if final_score >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Munger",
        gate_id="gate_munger_unit_economics",
        weight=GATE_WEIGHTS["Munger"],
        score=final_score,
        status=status,
        veto=veto,
        checks={
            "morocco_dev_clicks_280_ok": ma_ok,
            "bio_150_dominant_gte_90pct": bio_share >= 90.0,
            "flow_runway_healthy_gte_1000cr": live_credits >= 1000,
            "vampire_free": vampire_count == 0,
            "buybox_in_stock_ok": asin_in_stock and buybox_price >= 34.99,
        },
        failing_items=failing_items,
        metrics={
            "bio_payout_per_order_usd": BIO_PAYOUT_PER_ORDER_USD,
            "bio_commission_pct": 150.0,
            "dm_commission_pct": 50.0,
            "bio_click_share_pct": bio_share,
            "dm_click_share_pct": dm_share,
            "north_star_monthly_usd": NORTH_STAR_MONTHLY_USD,
            "north_star_bio_orders_needed": NORTH_STAR_BIO_ORDERS,
            "orders_30d": orders_30d,
            "net_comm_150_usd": net_comm,
            "north_star_attainment_pct": attainment_pct,
            "net_epc_us_click_usd": net_epc,
            "us_click_to_atc_pct": us_atc_pct,
            "live_flow_runway_credits": live_credits,
            "flow_runway_baseline_credits": FLOW_LIVE_RUNWAY_BASELINE_CR,
            "vampire_pages_count": vampire_count,
            "morocco_dev_clicks_observed": ma_obs,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Munger Unit Economics Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_munger_unit_economics()
    print(json.dumps(res, indent=2) if args.json else f"Munger: {res['score']}/100 ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
