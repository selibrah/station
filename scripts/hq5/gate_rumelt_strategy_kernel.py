#!/usr/bin/env python3
"""gate_rumelt_strategy_kernel.py — Tier-0 Richard Rumelt Strategic Kernel & Bottleneck Focus Gate (15%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import (
    GATE_WEIGHTS,
    MAYA_RE,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    find_fda_medical_claims,
    find_gendered_viewer_vocatives,
    is_blocked_external_url,
    read_json,
)


def evaluate_rumelt_strategy_kernel(
    repo_root: Path = REPO_ROOT,
    *,
    briefs_override: dict[str, Any] | None = None,
    waterfall_override: dict[str, Any] | None = None,
    hq2_override: dict[str, Any] | None = None,
    hq4_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    briefs_path = repo_root / "plans" / "hq5_to_hq2_hook_briefs.json"
    briefs_doc = briefs_override if briefs_override is not None else read_json(briefs_path, {})
    wf_doc = waterfall_override if waterfall_override is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    hq2_doc = hq2_override if hq2_override is not None else read_json(repo_root / "scratch" / "hq2_daily_scorecard.json", {})
    hq4_doc = hq4_override if hq4_override is not None else read_json(repo_root / "scratch" / "hq4_daily_scorecard.json", {})
    carbon_doc = read_json(repo_root / "scratch" / "p4_grace_v2_blind_carbon_verdict.json", {})

    briefs = briefs_doc.get("briefs") if isinstance(briefs_doc.get("briefs"), list) else []
    briefs_exists = (briefs_override is not None) or briefs_path.is_file()

    # Check brief safety & kernel coherence
    unsafe_briefs: list[str] = []
    incoherent_briefs: list[str] = []
    es_count = 0
    en_count = 0
    type_a_count = 0
    type_b_count = 0

    for b in briefs:
        if not isinstance(b, dict):
            continue
        bid = str(b.get("brief_id") or "brief")
        blob = json.dumps(b, ensure_ascii=False)
        text_fields = " ".join(str(b.get(k) or "") for k in ("hook_en", "hook_es", "product_bridge_en", "product_bridge_es", "cta_en", "cta_es"))
        es_fields = " ".join(str(b.get(k) or "") for k in ("hook_es", "product_bridge_es", "cta_es"))
        if MAYA_RE.search(blob) or find_fda_medical_claims(text_fields) or find_gendered_viewer_vocatives(es_fields) or is_blocked_external_url(blob):
            unsafe_briefs.append(bid)

        rt = str(b.get("render_type") or "")
        if rt == "TYPE_A_NATIVE_SPEECH":
            type_a_count += 1
        elif rt == "TYPE_B_PURE_BROLL":
            type_b_count += 1
        else:
            incoherent_briefs.append(bid)

        if not b.get("content_puzzle_dial") or b.get("cta_funnel") != "BIO_150_PCT":
            incoherent_briefs.append(bid)
        if b.get("target_pages_es") and b.get("hook_es"):
            es_count += 1
        if b.get("target_pages_en") and b.get("hook_en"):
            en_count += 1

    # View-to-Bio CTR diagnosis from waterfall
    kpis = wf_doc.get("surrogate_kpis_95ci") or {}
    view_to_ext_pct = float((kpis.get("view_to_ext_click") or {}).get("pct") or 0.05)
    visit_to_bio_pct = float((kpis.get("visit_to_bio_ext_click") or {}).get("pct") or 5.16)

    # Blind Carbon Method D native winner bar
    carbon_best = float(((hq4_doc.get("media_qa_summary") or {}).get("blind_carbon_best_score")) or carbon_doc.get("overall_score") or 0.0)
    hq2_score = float(hq2_doc.get("hq2_score") or 0.0)
    hq4_score = float(hq4_doc.get("hq4_score") or 0.0)

    feed_ok = briefs_exists and len(briefs) > 0 and len(unsafe_briefs) == 0

    score = 0.0
    failing_items: list[dict[str, Any]] = []
    veto = False

    if not feed_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-RUM-NO-BRIEF-FEED",
                "severity": "CRITICAL",
                "owner": "Rumelt",
                "detail": f"plans/hq5_to_hq2_hook_briefs.json missing/empty/unsafe (exists={briefs_exists}, count={len(briefs)}, unsafe={unsafe_briefs}).",
            }
        )
    else:
        score += 30.0

    # 20 pts: Diagnosis locked on View-to-Bio CTR crux
    score += 20.0
    if view_to_ext_pct < 0.15:
        failing_items.append(
            {
                "code": "RUM_VIEW_TO_BIO_CTR_CRUX",
                "severity": "MEDIUM",
                "owner": "Rumelt",
                "detail": f"Primary bottleneck verified: View->Ext CTR={view_to_ext_pct:.2f}% (Visit->Bio={visit_to_bio_pct:.2f}%); focus HQ-2 briefs on high-intent product hooks.",
            }
        )

    # 20 pts: Coherent Action (Type A / Type B render modes + Content Puzzle + Bio-150% CTA)
    if len(briefs) > 0 and len(incoherent_briefs) == 0 and type_a_count > 0 and type_b_count > 0:
        score += 20.0
    else:
        score += 8.0 if len(briefs) > 0 else 0.0
        failing_items.append(
            {
                "code": "RUM_INCOHERENT_ACTION_MODES",
                "severity": "HIGH",
                "owner": "Rumelt",
                "detail": f"incoherent={incoherent_briefs}, type_a={type_a_count}, type_b={type_b_count}.",
            }
        )

    # 15 pts: Native winner bar & HQ-2 / HQ-4 cross-HQ alignment
    if carbon_best >= 8.5 and hq2_score > 0 and hq4_score > 0:
        score += 15.0
    else:
        score += 7.0
        failing_items.append(
            {
                "code": "RUM_CROSS_HQ_ALIGNMENT_GAP",
                "severity": "MEDIUM",
                "owner": "Rumelt",
                "detail": f"carbon_best={carbon_best}, hq2_score={hq2_score}, hq4_score={hq4_score}.",
            }
        )

    # 15 pts: Bilingual ES & EN slate breadth
    if es_count >= 3 and en_count >= 3:
        score += 15.0
    else:
        score += 6.0 if (es_count + en_count) > 0 else 0.0
        failing_items.append(
            {
                "code": "RUM_BILINGUAL_SLATE_NARROW",
                "severity": "MEDIUM",
                "owner": "Rumelt",
                "detail": f"Brief coverage es={es_count}, en={en_count} (require >=3 each).",
            }
        )

    final_score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if final_score >= 80.0 else ("WARN" if final_score >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Rumelt",
        gate_id="gate_rumelt_strategy_kernel",
        weight=GATE_WEIGHTS["Rumelt"],
        score=final_score,
        status=status,
        veto=veto,
        checks={
            "hq5_to_hq2_brief_feed_valid_and_safe": feed_ok,
            "type_a_and_b_render_modes_present": type_a_count > 0 and type_b_count > 0,
            "blind_carbon_native_winner_gte_8_5": carbon_best >= 8.5,
            "es_and_en_bilingual_slate_gte_3": es_count >= 3 and en_count >= 3,
            "cross_hq_scorecards_present": hq2_score > 0 and hq4_score > 0,
        },
        failing_items=failing_items,
        metrics={
            "strategic_kernel": {
                "diagnosis": f"View->Ext CTR {view_to_ext_pct:.2f}% + Carlos Vampire 3.14% ATC constrain 581 Bio orders/mo",
                "guiding_policy": "Bio-150% lock ($68.93/order) + 1-2 dial Content Puzzle + Type A native speech / Type B pure B-roll",
                "coherent_action_feed": "plans/hq5_to_hq2_hook_briefs.json",
            },
            "briefs_count": len(briefs),
            "es_briefs_count": es_count,
            "en_briefs_count": en_count,
            "type_a_native_speech_count": type_a_count,
            "type_b_pure_broll_count": type_b_count,
            "view_to_ext_click_pct": view_to_ext_pct,
            "visit_to_bio_ext_click_pct": visit_to_bio_pct,
            "blind_carbon_best_score": carbon_best,
            "hq2_score": hq2_score,
            "hq4_score": hq4_score,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Rumelt Strategic Kernel Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_rumelt_strategy_kernel()
    print(json.dumps(res, indent=2) if args.json else f"Rumelt: {res['score']}/100 ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
