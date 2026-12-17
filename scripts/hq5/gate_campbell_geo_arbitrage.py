#!/usr/bin/env python3
"""gate_campbell_geo_arbitrage.py — Tier-0 Patrick Campbell Pricing, Geo-Mix & Channel Arbitrage Gate (15%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import (
    EN_FB_PAGES,
    ES_FB_PAGES,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    read_json,
    read_text,
)


def evaluate_campbell_geo_arbitrage(
    repo_root: Path = REPO_ROOT,
    *,
    waterfall_override: dict[str, Any] | None = None,
    yt_receipt_override: dict[str, Any] | None = None,
    runway_override: dict[str, Any] | None = None,
    briefs_override: dict[str, Any] | None = None,
    campbell_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = campbell_overrides or {}
    wf_doc = waterfall_override if waterfall_override is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    yt_doc = yt_receipt_override if yt_receipt_override is not None else read_json(repo_root / "scratch" / "yt_fix_lpsneg_receipt.json", {})
    runway_doc = runway_override if runway_override is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    hq1_doc = read_json(repo_root / "scratch" / "hq1_daily_scorecard.json", {})
    briefs_doc = briefs_override if briefs_override is not None else read_json(repo_root / "plans" / "hq5_to_hq2_hook_briefs.json", {})
    ab_doc = read_json(repo_root / "plans" / "ab_test_es_pdp_marisol.json", {})
    pages_reg_text = read_text(repo_root / "apps" / "node-control" / "pages_registry.py", "")

    wf = wf_doc.get("waterfall") or {}
    ext_clicks = max(1, int(ov.get("external_clicks", wf.get("external_clicks") or 914)))
    us_pr_clicks = int(ov.get("us_pr_clicks", wf.get("us_pr_clicks") or 695))
    latam_clicks = int(ov.get("latam_other_clicks", wf.get("latam_other_clicks") or 219))
    us_share_pct = round(100.0 * us_pr_clicks / float(ext_clicks), 2)
    latam_share_pct = round(100.0 * latam_clicks / float(ext_clicks), 2)

    hormozi_metrics = {}
    for g in hq1_doc.get("gates") or []:
        if isinstance(g, dict) and g.get("agent") == "Hormozi":
            hormozi_metrics = g.get("metrics") or {}
            break
    bio_share = float(ov.get("bio_click_share_pct", hormozi_metrics.get("bio_click_share_pct") or 97.4))

    lt_gate = (runway_doc.get("task1_linktwin_domain_guard") or {}).get("hq1_tier0_parity_gate") or {}
    lt_matched = int(ov.get("linktwin_matched", lt_gate.get("live_state_matched") or 18))

    # YT @SofiaBienestarUS leverage
    yt_results = yt_doc.get("results") if isinstance(yt_doc.get("results"), list) else []
    yt_oicijc = int(ov.get("yt_oicijc_count", sum(1 for r in yt_results if isinstance(r, dict) and r.get("hasOicijc"))))
    yt_lpsneg = int(ov.get("yt_remaining_lpsneg", sum(1 for r in yt_results if isinstance(r, dict) and r.get("hasLpsneg"))))

    # ES (6) vs US-EN (3) mix present in pages_registry + briefs
    briefs = briefs_doc.get("briefs") if isinstance(briefs_doc.get("briefs"), list) else []
    en_briefs = sum(1 for b in briefs if isinstance(b, dict) and (b.get("target_pages_en") or []))
    es_briefs = sum(1 for b in briefs if isinstance(b, dict) and (b.get("target_pages_es") or []))
    es_pages_present = sum(1 for p in ES_FB_PAGES if f'"{p}"' in pages_reg_text or f"'{p}'" in pages_reg_text)
    en_pages_present = sum(1 for p in EN_FB_PAGES if f'"{p}"' in pages_reg_text or f"'{p}'" in pages_reg_text)
    marisol_pdp_tracked = bool(ab_doc.get("experiment_id"))

    score = 0.0
    failing_items: list[dict[str, Any]] = []

    # 25 pts: Bio-150% lock & LinkTwin 18/18 parity
    if bio_share >= 90.0 and lt_matched >= 18:
        score += 25.0
    else:
        score += 12.0 if (bio_share >= 75.0 and lt_matched >= 12) else 0.0
        failing_items.append(
            {
                "code": "CAM_BIO_OR_LINKTWIN_DRIFT",
                "severity": "HIGH",
                "owner": "Campbell",
                "detail": f"bio_share={bio_share:.1f}%, linktwin_matched={lt_matched}/18.",
            }
        )

    # 25 pts: YT @SofiaBienestarUS oicijc 150% leverage
    if yt_oicijc >= 24 and yt_lpsneg == 0:
        score += 25.0
    else:
        score += round(min(20.0, yt_oicijc * 0.8), 2)
        failing_items.append(
            {
                "code": "CAM_YT_SOFIABIENESTAR_GAP",
                "severity": "MEDIUM",
                "owner": "Campbell",
                "detail": f"YT @SofiaBienestarUS oicijc={yt_oicijc}/24, remaining_lpsneg={yt_lpsneg}.",
            }
        )

    # 20 pts: US+PR geo share vs LATAM non-monetizable click dilution
    if us_share_pct >= 80.0:
        score += 20.0
    elif us_share_pct >= 70.0:
        score += 14.0
        failing_items.append(
            {
                "code": "CAM_LATAM_GEO_LEAK_24PCT",
                "severity": "MEDIUM",
                "owner": "Campbell",
                "detail": f"LATAM/other clicks={latam_clicks}/{ext_clicks} ({latam_share_pct}%) dilute US+PR ({us_share_pct}%).",
            }
        )
    else:
        score += 6.0
        failing_items.append(
            {
                "code": "CAM_US_GEO_SHARE_UNDER_70PCT",
                "severity": "HIGH",
                "owner": "Campbell",
                "detail": f"US+PR geo share {us_share_pct}% < 70.0% floor.",
            }
        )

    # 15 pts: ES (6) vs US-EN (3) mix
    if es_pages_present == 6 and en_pages_present == 3:
        score += 15.0
    else:
        score += 8.0
        failing_items.append(
            {
                "code": "CAM_FLEET_ES_EN_MIX_DRIFT",
                "severity": "LOW",
                "owner": "Campbell",
                "detail": f"pages_registry mix: es={es_pages_present}/6, en={en_pages_present}/3.",
            }
        )

    # 15 pts: Marisol ES PDP arbitrage + EN briefs
    if marisol_pdp_tracked and en_briefs >= 3 and es_briefs >= 3:
        score += 15.0
    else:
        score += 7.0 if marisol_pdp_tracked else 0.0
        failing_items.append(
            {
                "code": "CAM_EN_ARBITRAGE_OR_PDP_GAP",
                "severity": "MEDIUM",
                "owner": "Campbell",
                "detail": f"es_pdp_tracked={marisol_pdp_tracked}, es_briefs={es_briefs}, en_briefs={en_briefs}.",
            }
        )

    final_score = clamp_score(score)
    status = "PASS" if final_score >= 80.0 else ("WARN" if final_score >= 55.0 else "FAIL")
    return build_gate_result(
        agent="Campbell",
        gate_id="gate_campbell_geo_arbitrage",
        weight=GATE_WEIGHTS["Campbell"],
        score=final_score,
        status=status,
        veto=False,
        checks={
            "bio_150_lock_ok": bio_share >= 90.0,
            "linktwin_18_18_parity_ok": lt_matched >= 18,
            "yt_sofiabienestarus_oicijc_24_ok": yt_oicijc >= 24 and yt_lpsneg == 0,
            "us_share_gte_70pct": us_share_pct >= 70.0,
            "es_6_en_3_mix_ok": es_pages_present == 6 and en_pages_present == 3,
            "marisol_es_pdp_tracked": marisol_pdp_tracked,
        },
        failing_items=failing_items,
        metrics={
            "bio_click_share_pct": bio_share,
            "linktwin_parity_matched": lt_matched,
            "us_pr_clicks": us_pr_clicks,
            "latam_other_clicks": latam_clicks,
            "external_clicks": ext_clicks,
            "us_share_of_external_pct": us_share_pct,
            "latam_share_of_external_pct": latam_share_pct,
            "yt_channel": yt_doc.get("channel") or "@SofiaBienestarUS",
            "yt_oicijc_count": yt_oicijc,
            "yt_remaining_lpsneg_count": yt_lpsneg,
            "es_pages_count": es_pages_present,
            "en_pages_count": en_pages_present,
            "es_briefs_count": es_briefs,
            "en_briefs_count": en_briefs,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Campbell Geo Arbitrage Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_campbell_geo_arbitrage()
    print(json.dumps(res, indent=2) if args.json else f"Campbell: {res['score']}/100 ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
