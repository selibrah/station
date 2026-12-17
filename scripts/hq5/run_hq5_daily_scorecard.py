#!/usr/bin/env python3
"""run_hq5_daily_scorecard.py — Daily 0-100 HQ-5 Intelligence, Economics & Strategy Scorecard Runner (0 LLM tokens).

Aggregates all 6 deterministic Tier-0 HQ-5 gates (weights sum = 1.00):
  - Porter   (20%): Path A/B outlier radar, Mathis starter & search coverage, FDA/Zero-Click clean briefs
  - Munger   (20%): $68.93/order Bio 150% vs DM 50%, $40k/mo = 581 Bio orders, Flow runway, Vampire check
  - Duke     (15%): Kill-List (Maya retired, Marisol paused, P1/P2/P4 VPN freeze & wifi_on==0, <=24cr/<=45cr cap)
  - Silver   (15%): MA=280 hygiene, calibrated P10/P50/P90 bands, small-N noise guards, telemetry freshness
  - Campbell (15%): ES (6) vs US-EN (3) geo-mix, US share, Bio-150% lock, YT @SofiaBienestarUS leverage
  - Rumelt   (15%): Strategic Kernel (Diagnosis + Guiding Policy + Coherent Action -> hq5_to_hq2_hook_briefs.json)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import GATE_WEIGHTS, MOROCCO_DEV_CLICKS_LOCK, REPO_ROOT, clamp_score
from scripts.hq5.gate_campbell_geo_arbitrage import evaluate_campbell_geo_arbitrage
from scripts.hq5.gate_duke_kill_list_ev import evaluate_duke_kill_list_ev
from scripts.hq5.gate_munger_unit_economics import evaluate_munger_unit_economics
from scripts.hq5.gate_porter_outlier_radar import evaluate_porter_outlier_radar
from scripts.hq5.gate_rumelt_strategy_kernel import evaluate_rumelt_strategy_kernel
from scripts.hq5.gate_silver_signal_forecast import evaluate_silver_signal_forecast

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def render_compact(scorecard: dict[str, Any]) -> str:
    agents_str = " ".join(f"{k[:4]}={v:.1f}" for k, v in scorecard["per_agent_scores"].items())
    lines = [
        f"HQ-5 SCORECARD: {scorecard['hq5_score']:.2f}/100 | {scorecard['status']} | MA={scorecard['morocco_dev_clicks']} | Maya=0:{scorecard['zero_maya_ok']} | Wifi0:{scorecard['p2_p4_wifi_zero_ok']}",
        f"AGENTS: {agents_str}",
        f"RADAR: cands={scorecard['radar_summary']['radar_total_candidates']} (yt={scorecard['radar_summary']['youtube_public_candidates']}, manual={scorecard['radar_summary']['manual_burner_ingested_count']}) | briefs={scorecard['radar_summary']['hq5_to_hq2_briefs_count']}",
        f"ECON: orders={scorecard['unit_economics_summary']['orders_30d']}/{scorecard['unit_economics_summary']['north_star_bio_orders_needed']} | flow={scorecard['unit_economics_summary']['live_flow_runway_credits']}cr | vetoes={len(scorecard['hard_vetoes'])}",
    ]
    for item in scorecard["top_recommendations"][:4]:
        lines.append(f"  - [{item['severity']}][{item['owner']}] {item['code']}: {item['detail'][:105]}")
    lines.append("FILES: scratch/hq5_daily_scorecard.json | plans/hq5_to_hq2_hook_briefs.json")
    return "\n".join(lines[:12])


def run_scorecard(
    repo_root: Path = REPO_ROOT,
    *,
    write_outputs: bool = True,
    gate_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ov = gate_overrides or {}
    gates = [
        ov["Porter"] if "Porter" in ov else evaluate_porter_outlier_radar(repo_root),
        ov["Munger"] if "Munger" in ov else evaluate_munger_unit_economics(repo_root),
        ov["Duke"] if "Duke" in ov else evaluate_duke_kill_list_ev(repo_root),
        ov["Silver"] if "Silver" in ov else evaluate_silver_signal_forecast(repo_root),
        ov["Campbell"] if "Campbell" in ov else evaluate_campbell_geo_arbitrage(repo_root),
        ov["Rumelt"] if "Rumelt" in ov else evaluate_rumelt_strategy_kernel(repo_root),
    ]

    hq5_score = clamp_score(sum(g["score"] * g["weight"] for g in gates))
    per_agent_scores = {g["agent"]: g["score"] for g in gates}

    all_failing: list[dict[str, Any]] = []
    for g in gates:
        all_failing.extend(g["failing_items"])
    all_failing.sort(key=lambda it: (SEVERITY_ORDER.get(str(it.get("severity") or "LOW"), 9), str(it.get("owner") or "")))

    hard_vetoes = [it for it in all_failing if str(it.get("code") or "").startswith("VETO-")]

    porter = next(g for g in gates if g["agent"] == "Porter")
    munger = next(g for g in gates if g["agent"] == "Munger")
    duke = next(g for g in gates if g["agent"] == "Duke")
    silver = next(g for g in gates if g["agent"] == "Silver")
    campbell = next(g for g in gates if g["agent"] == "Campbell")
    rumelt = next(g for g in gates if g["agent"] == "Rumelt")

    ma_obs = list((munger["metrics"].get("morocco_dev_clicks_observed") or {}).values())
    morocco_clicks = ma_obs[0] if ma_obs else MOROCCO_DEV_CLICKS_LOCK
    zero_click_ok = bool(porter["checks"].get("zero_click_urls_safe", False)) and bool(munger["checks"].get("morocco_dev_clicks_280_ok", False))
    zero_maya_ok = bool(duke["checks"].get("zero_maya_ok", False))
    p2_p4_wifi_zero_ok = bool(duke["checks"].get("p2_p4_wifi_zero_ok", False))

    any_veto = any(bool(g.get("veto")) for g in gates)
    if any_veto or (not zero_click_ok) or (not zero_maya_ok) or (not p2_p4_wifi_zero_ok):
        overall_status = "CRITICAL_VETO"
    elif hq5_score >= 80.0:
        overall_status = "PASS"
    elif hq5_score >= 55.0:
        overall_status = "WARN"
    else:
        overall_status = "FAIL"

    scorecard: dict[str, Any] = {
        "schema_version": "1.0.0",
        "hq_id": "hq5_intelligence",
        "generated_at_utc": _utc_now_iso(),
        "hq5_score": hq5_score,
        "weights_sum": round(sum(GATE_WEIGHTS.values()), 4),
        "status": overall_status,
        "morocco_dev_clicks": morocco_clicks,
        "zero_click_lock_ok": zero_click_ok,
        "zero_maya_ok": zero_maya_ok,
        "p2_p4_wifi_zero_ok": p2_p4_wifi_zero_ok,
        "per_agent_scores": per_agent_scores,
        "hard_vetoes": hard_vetoes,
        "gates": gates,
        "failing_items": all_failing,
        "top_recommendations": all_failing[:5],
        "radar_summary": porter["metrics"],
        "unit_economics_summary": munger["metrics"],
        "forecast_summary": silver["metrics"]["forecast_30d_bands"],
        "geo_arbitrage_summary": campbell["metrics"],
        "strategy_kernel_summary": rumelt["metrics"]["strategic_kernel"],
    }

    if write_outputs:
        out_path = repo_root / "scratch" / "hq5_daily_scorecard.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return scorecard


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Daily 0-100 Intelligence & Strategy Scorecard Runner")
    ap.add_argument("--json", action="store_true", help="Print full JSON scorecard")
    ap.add_argument("--compact", action="store_true", help="Print compact <=12-line scorecard")
    ap.add_argument("--dry-run", action="store_true", help="Compute without writing scratch/hq5_daily_scorecard.json")
    args = ap.parse_args()

    sc = run_scorecard(write_outputs=not args.dry_run)
    if args.json:
        print(json.dumps(sc, indent=2, ensure_ascii=False))
    else:
        print(render_compact(sc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
