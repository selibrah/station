#!/usr/bin/env python3
"""Tier-0 Amazon Attribution Cohort-Lag & External-Click Hygiene Quant Model (0 LLM Tokens).

Solves two real distortion bugs discovered in Dec 6-9 live telemetry:
  1. Amazon Creator Connections / Lens has a 2-3 day purchase settlement lag. Naive
     `total_purchases / total_atcs` mixes settled Wave #1 orders with unsettled Wave #2 ATCs
     (making real ~24-26% ATC->Buy look like 16%!).
  2. LinkTwin total clicks include Casablanca/Morocco operator dev clicks (78/641 = 12.2%),
     depressing apparent Click->ATC unless stripped first.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from typing import Any


def strip_dev_clicks(
    total_clicks: int,
    morocco_dev_clicks: int = 0,
    us_clicks: int = 0,
) -> dict[str, Any]:
    raw = max(0, int(total_clicks))
    dev = max(0, min(raw, int(morocco_dev_clicks)))
    ext = max(0, raw - dev)
    us = max(0, int(us_clicks))
    return {
        "raw_total_clicks": raw,
        "morocco_dev_clicks": dev,
        "dev_noise_pct": round(100.0 * dev / raw, 1) if raw > 0 else 0.0,
        "external_clicks": ext,
        "us_clicks": us,
        "us_share_external_pct": round(100.0 * us / ext, 1) if ext > 0 else 0.0,
    }


def compute_cohort_adjusted_funnel(
    daily_rows: list[dict[str, Any]],
    *,
    as_of_date: str | None = None,
    lag_days: int = 2,
    morocco_dev_clicks: int = 0,
    commission_rate: float = 0.20,
) -> dict[str, Any]:
    """Compute naive vs settled-cohort funnel KPIs and expected pending Wave #2 orders.

    Each row in `daily_rows` should contain:
      {"date": "YYYY-MM-DD", "clicks": int, "atcs": int, "purchases": int, "sales_usd": float}
    """
    clean = [r for r in (daily_rows or []) if isinstance(r, dict) and r.get("date")]
    if not clean:
        return {"ok": False, "error": "No daily_rows provided"}

    clean.sort(key=lambda r: str(r["date"]))
    ref_day = date.fromisoformat(as_of_date) if as_of_date else date.fromisoformat(str(clean[-1]["date"]))

    settled_rows: list[dict[str, Any]] = []
    unsettled_rows: list[dict[str, Any]] = []
    for r in clean:
        d = date.fromisoformat(str(r["date"]))
        age = (ref_day - d).days
        if age >= int(lag_days):
            settled_rows.append(r)
        else:
            unsettled_rows.append(r)

    def _agg(rows: list[dict[str, Any]]) -> dict[str, float]:
        return {
            "clicks": float(sum(int(r.get("clicks") or 0) for r in rows)),
            "atcs": float(sum(int(r.get("atcs") or 0) for r in rows)),
            "purchases": float(sum(int(r.get("purchases") or 0) for r in rows)),
            "sales_usd": round(sum(float(r.get("sales_usd") or 0.0) for r in rows), 2),
        }

    tot = _agg(clean)
    stl = _agg(settled_rows)
    uns = _agg(unsettled_rows)

    ext_clicks = max(0.0, tot["clicks"] - max(0, int(morocco_dev_clicks)))
    naive_atc_buy = round(100.0 * tot["purchases"] / tot["atcs"], 1) if tot["atcs"] > 0 else 0.0
    settled_atc_buy = round(100.0 * stl["purchases"] / stl["atcs"], 1) if stl["atcs"] > 0 else naive_atc_buy
    click_to_atc = round(100.0 * tot["atcs"] / ext_clicks, 1) if ext_clicks > 0 else 0.0

    aov = round(tot["sales_usd"] / tot["purchases"], 2) if tot["purchases"] > 0 else 44.78
    expected_unsettled_total_orders = round(uns["atcs"] * (settled_atc_buy / 100.0), 1)
    expected_pending_orders = max(0.0, round(expected_unsettled_total_orders - uns["purchases"], 1))
    expected_pending_sales = round(expected_pending_orders * aov, 2)
    projected_total_sales = round(tot["sales_usd"] + expected_pending_sales, 2)

    return {
        "ok": True,
        "as_of_date": ref_day.isoformat(),
        "lag_days": int(lag_days),
        "raw_clicks": int(tot["clicks"]),
        "external_clicks": int(ext_clicks),
        "morocco_dev_clicks": int(morocco_dev_clicks),
        "total_atcs": int(tot["atcs"]),
        "total_purchases_reported": int(tot["purchases"]),
        "total_sales_reported_usd": tot["sales_usd"],
        "aov_usd": aov,
        "click_to_atc_external_pct": click_to_atc,
        "naive_atc_to_buy_pct": naive_atc_buy,
        "settled_cohort": {
            "days": len(settled_rows),
            "atcs": int(stl["atcs"]),
            "purchases": int(stl["purchases"]),
            "sales_usd": stl["sales_usd"],
            "settled_atc_to_buy_pct": settled_atc_buy,
        },
        "unsettled_lag_window": {
            "days": len(unsettled_rows),
            "atcs": int(uns["atcs"]),
            "purchases_so_far": int(uns["purchases"]),
            "expected_pending_orders": expected_pending_orders,
            "expected_pending_sales_usd": expected_pending_sales,
        },
        "projected_total_sales_usd": projected_total_sales,
        "projected_commission_usd": round(projected_total_sales * float(commission_rate), 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Amazon Attribution Cohort-Lag Quant CLI")
    ap.add_argument("--input", required=True, help="JSON file with daily_rows list")
    ap.add_argument("--lag-days", type=int, default=2)
    ap.add_argument("--dev-clicks", type=int, default=0)
    args = ap.parse_args()
    with open(args.input, encoding="utf-8") as fh:
        raw = json.load(fh)
    rows = raw["daily_rows"] if isinstance(raw, dict) and "daily_rows" in raw else raw
    res = compute_cohort_adjusted_funnel(rows, lag_days=args.lag_days, morocco_dev_clicks=args.dev_clicks)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
