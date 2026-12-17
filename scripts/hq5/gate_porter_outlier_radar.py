#!/usr/bin/env python3
"""gate_porter_outlier_radar.py — Tier-0 Michael Porter Competitive Intelligence & Outlier Radar Gate (20%)."""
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


def evaluate_porter_outlier_radar(
    repo_root: Path = REPO_ROOT,
    *,
    radar_override: dict[str, Any] | None = None,
    briefs_override: dict[str, Any] | None = None,
    manual_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    radar = radar_override if radar_override is not None else read_json(repo_root / "scratch" / "hq5_outlier_radar_latest.json", {})
    briefs_doc = briefs_override if briefs_override is not None else read_json(repo_root / "plans" / "hq5_to_hq2_hook_briefs.json", {})
    manual_doc = manual_override if manual_override is not None else read_json(repo_root / "scratch" / "burner_manual_ingested.json", {})
    competitors_raw = read_json(repo_root / "ceo-visual-cinema" / "data" / "competitors_probe.json", [])

    candidates = radar.get("candidates") if isinstance(radar.get("candidates"), list) else []
    briefs = briefs_doc.get("briefs") if isinstance(briefs_doc.get("briefs"), list) else []
    manual_items = manual_doc.get("items") if isinstance(manual_doc.get("items"), list) else []

    # 1. Zero-click URL sanitizer check across radar candidates & briefs
    blocked_url_hits: list[str] = []
    for c in candidates:
        if isinstance(c, dict):
            u = str(c.get("url") or "")
            if is_blocked_external_url(u):
                blocked_url_hits.append(u)
    for b in briefs:
        if isinstance(b, dict):
            blob = json.dumps(b, ensure_ascii=False)
            if is_blocked_external_url(blob):
                blocked_url_hits.append(str(b.get("brief_id") or "brief"))

    # 2. FDA / Maya / Gendered vocative hygiene in HQ-5 -> HQ-2 briefs
    brief_fda_hits: list[str] = []
    brief_maya_hits: list[str] = []
    brief_vocative_hits: list[str] = []
    for b in briefs:
        if not isinstance(b, dict):
            continue
        bid = str(b.get("brief_id") or "brief")
        en_es_blob = " ".join(
            str(b.get(k) or "")
            for k in ("hook_en", "hook_es", "product_bridge_en", "product_bridge_es", "cta_en", "cta_es")
        )
        if find_fda_medical_claims(en_es_blob):
            brief_fda_hits.append(bid)
        if MAYA_RE.search(json.dumps(b, ensure_ascii=False)):
            brief_maya_hits.append(bid)
        es_blob = " ".join(str(b.get(k) or "") for k in ("hook_es", "product_bridge_es", "cta_es"))
        if find_gendered_viewer_vocatives(es_blob):
            brief_vocative_hits.append(bid)

    zero_click_ok = len(blocked_url_hits) == 0
    briefs_hygiene_ok = (len(brief_fda_hits) == 0) and (len(brief_maya_hits) == 0) and (len(brief_vocative_hits) == 0)

    archetypes = sorted({str(c.get("hook_archetype") or "") for c in candidates if isinstance(c, dict) and c.get("hook_archetype")})
    lanes = sorted({str(c.get("niche_lane") or "") for c in candidates if isinstance(c, dict) and c.get("niche_lane")})
    yt_count = sum(1 for c in candidates if isinstance(c, dict) and str(c.get("source") or "").startswith("youtube_public"))

    score = 0.0
    failing_items: list[dict[str, Any]] = []
    veto = False

    if not zero_click_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-POR-ZERO-CLICK-BREACH",
                "severity": "CRITICAL",
                "owner": "Porter",
                "detail": f"Blocked attribution/Amazon URL detected in radar or briefs: {blocked_url_hits[:3]}.",
            }
        )
    else:
        score += 15.0

    if not briefs_hygiene_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-POR-FDA-BRIEF-LEAK",
                "severity": "CRITICAL",
                "owner": "Porter",
                "detail": f"Unsafe brief content: fda={brief_fda_hits}, maya={brief_maya_hits}, voc={brief_vocative_hits}.",
            }
        )
    else:
        score += 15.0

    # 25 pts: Radar corpus & live public YouTube coverage
    if len(candidates) >= 15:
        score += 20.0
    elif len(candidates) >= 12:
        score += 15.0
        failing_items.append(
            {
                "code": "POR_RADAR_LOCAL_ONLY_OR_SMALL",
                "severity": "MEDIUM",
                "owner": "Porter",
                "detail": f"Radar has {len(candidates)} candidates (<15); public YouTube sweep returned {yt_count} live candidates.",
            }
        )
    else:
        failing_items.append(
            {
                "code": "POR_RADAR_CORPUS_INSUFFICIENT",
                "severity": "HIGH",
                "owner": "Porter",
                "detail": f"Radar candidate count {len(candidates)} < 12 minimum.",
            }
        )
    if yt_count >= 3:
        score += 5.0
    elif len(candidates) > 0:
        failing_items.append(
            {
                "code": "POR_YT_PUBLIC_OFFLINE_OR_EMPTY",
                "severity": "LOW",
                "owner": "Porter",
                "detail": f"Public YouTube probe yielded {yt_count} hits (offline/rate-limited fallback active).",
            }
        )

    # 20 pts: Archetype (>=4) and cross-niche (>=2) diversity
    arch_pts = min(12.0, len(archetypes) * 3.0)
    lane_pts = min(8.0, len(lanes) * 2.5)
    score += arch_pts + lane_pts
    if len(archetypes) < 4:
        failing_items.append(
            {
                "code": "POR_NARROW_ARCHETYPE_MIX",
                "severity": "MEDIUM",
                "owner": "Porter",
                "detail": f"Only {len(archetypes)} structural archetypes detected ({archetypes}); target >=4.",
            }
        )

    # 15 pts: HQ-5 -> HQ-2 bilingual briefs ready
    if len(briefs) >= 6:
        score += 15.0
    elif len(briefs) > 0:
        score += 8.0
        failing_items.append(
            {
                "code": "POR_BRIEFS_UNDER_TARGET",
                "severity": "MEDIUM",
                "owner": "Porter",
                "detail": f"Only {len(briefs)} HQ-2 briefs generated (target >=6).",
            }
        )
    else:
        failing_items.append(
            {
                "code": "POR_NO_HQ2_BRIEFS_GENERATED",
                "severity": "HIGH",
                "owner": "Porter",
                "detail": "plans/hq5_to_hq2_hook_briefs.json missing or empty.",
            }
        )

    # 10 pts: Honest Path B manual burner feed check
    if len(manual_items) >= 3:
        score += 10.0
    elif len(manual_items) >= 1:
        score += 5.0
        failing_items.append(
            {
                "code": "POR_MANUAL_BURNER_LOW_VOLUME",
                "severity": "LOW",
                "owner": "Porter",
                "detail": f"Path B manual burner ingested {len(manual_items)} item(s); target >=3 daily finds.",
            }
        )
    else:
        failing_items.append(
            {
                "code": "POR_MANUAL_BURNER_EMPTY",
                "severity": "MEDIUM",
                "owner": "Porter",
                "detail": "Path B manual burner inbox not yet populated (0 items in scratch/burner_manual_ingested.json).",
            }
        )

    final_score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if final_score >= 80.0 else ("WARN" if final_score >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Porter",
        gate_id="gate_porter_outlier_radar",
        weight=GATE_WEIGHTS["Porter"],
        score=final_score,
        status=status,
        veto=veto,
        checks={
            "zero_click_urls_safe": zero_click_ok,
            "briefs_fda_maya_vocative_clean": briefs_hygiene_ok,
            "radar_min_12_candidates": len(candidates) >= 12,
            "archetype_diversity_gte_4": len(archetypes) >= 4,
            "hq5_to_hq2_briefs_gte_6": len(briefs) >= 6,
            "manual_burner_feed_active": len(manual_items) >= 1,
        },
        failing_items=failing_items,
        metrics={
            "local_competitors_corpus_count": len(competitors_raw) if isinstance(competitors_raw, list) else 0,
            "radar_total_candidates": len(candidates),
            "youtube_public_candidates": yt_count,
            "manual_burner_ingested_count": len(manual_items),
            "distinct_archetypes": archetypes,
            "distinct_niche_lanes": lanes,
            "hq5_to_hq2_briefs_count": len(briefs),
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Porter Outlier Radar Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_porter_outlier_radar()
    print(json.dumps(res, indent=2) if args.json else f"Porter: {res['score']}/100 ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
