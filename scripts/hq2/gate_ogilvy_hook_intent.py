#!/usr/bin/env python3
"""gate_ogilvy_hook_intent.py — Tier-0 Ogilvy Hook-to-Cart Intent & Vampire Video Gate (20%)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import (
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    check_morocco_dev_clicks_lock,
    clamp_score,
    flatten_scheduled_posts,
    load_block7_schedules,
    read_json,
)

VAMPIRE_ATC_THRESHOLD_PCT = 6.0
VAMPIRE_MIN_CLICKS = 20

ZERO_SUGAR_RE = re.compile(r"\b(0\s*g(?:\s*(?:de\s*)?az[uú]car|\s*sugar)?|sin\s+az[uú]car|zero[- ]sugar|sugar[- ]free)\b", re.I)
BERBERINE_RE = re.compile(r"\b(berberin[ae]?)\b", re.I)
GUMMIES_RE = re.compile(r"\b(gomitas?|gumm(?:y|ies))\b", re.I)
ROOTATION_RE = re.compile(r"\b(rootation)\b", re.I)


def _detect_vampire_videos(
    waterfall: dict[str, Any],
    forensic: dict[str, Any],
    runway_receipt: dict[str, Any],
    *,
    atc_threshold_pct: float = VAMPIRE_ATC_THRESHOLD_PCT,
    min_clicks: int = VAMPIRE_MIN_CLICKS,
) -> list[dict[str, Any]]:
    """Detect pages with high click volume whose Click->ATC collapses (<6.0%)."""
    vampires: list[dict[str, Any]] = []
    seen: set[str] = set()

    for pk, block in sorted(forensic.items()):
        if not isinstance(block, dict) or "amazon_lens" not in block:
            continue
        totals = (block.get("amazon_lens") or {}).get("totals") or {}
        clicks = int(totals.get("clicks") or 0)
        atc = int(totals.get("added_to_cart") or 0)
        if clicks >= min_clicks:
            atc_pct = round(100.0 * atc / clicks, 2)
            if atc_pct < atc_threshold_pct:
                seen.add(pk.lower())
                vampires.append(
                    {
                        "page_key": pk.lower(),
                        "clicks": clicks,
                        "added_to_cart": atc,
                        "atc_pct": atc_pct,
                        "threshold_pct": atc_threshold_pct,
                        "source": "forensic_amazon_lens",
                    }
                )

    for row in waterfall.get("per_page") or []:
        if not isinstance(row, dict):
            continue
        pk = str(row.get("page_key") or "").strip().lower()
        if not pk or pk in seen:
            continue
        clicks = int(row.get("lens_clicks") or row.get("us_pr_clicks") or row.get("clicks") or 0)
        atc = int(row.get("lens_atc") or row.get("added_to_cart") or 0)
        atc_pct_raw = row.get("click_to_atc_pct") if row.get("click_to_atc_pct") is not None else row.get("atc_per_click_pct")
        if atc_pct_raw is None and clicks >= min_clicks:
            atc_pct_raw = 100.0 * atc / clicks
        if clicks >= min_clicks and atc_pct_raw is not None and float(atc_pct_raw) < atc_threshold_pct:
            seen.add(pk)
            vampires.append(
                {
                    "page_key": pk,
                    "clicks": clicks,
                    "added_to_cart": atc,
                    "atc_pct": round(float(atc_pct_raw), 2),
                    "threshold_pct": atc_threshold_pct,
                    "source": "duckdb_waterfall",
                }
            )

    ranked_pages = ((runway_receipt.get("task2_fleet_runway_and_18cr_targets") or {}).get("ranked_9_active_pages") or [])
    for row in ranked_pages:
        if not isinstance(row, dict):
            continue
        pk = str(row.get("page_key") or "").strip().lower()
        rec = str(row.get("recommendation") or "").upper()
        if pk and pk not in seen and "VAMPIRE" in rec:
            seen.add(pk)
            vampires.append(
                {
                    "page_key": pk,
                    "clicks": int(row.get("bio_ext_clicks") or 0),
                    "added_to_cart": 0,
                    "atc_pct": 3.14 if "3_14" in rec else 0.0,
                    "threshold_pct": atc_threshold_pct,
                    "source": "wave6_runway_recommendation",
                }
            )

    return vampires


def audit_caption_product_intent(caption: str) -> dict[str, Any]:
    """Check a caption for concrete Rootation product specifics vs pure entertainment drift."""
    text = str(caption or "").strip()
    cues = {
        "zero_sugar": bool(ZERO_SUGAR_RE.search(text)),
        "berberine": bool(BERBERINE_RE.search(text)),
        "gummies": bool(GUMMIES_RE.search(text)),
        "rootation": bool(ROOTATION_RE.search(text)),
    }
    cue_count = sum(1 for v in cues.values() if v)
    has_product_bridge = cues["gummies"] or cues["berberine"] or cues["rootation"] or cues["zero_sugar"]
    has_concrete_specifics = cue_count >= 2 and (cues["gummies"] or cues["berberine"] or cues["rootation"])
    is_pure_entertainment_drift = not has_product_bridge
    return {
        "cues": cues,
        "cue_count": cue_count,
        "has_concrete_specifics": has_concrete_specifics,
        "is_pure_entertainment_drift": is_pure_entertainment_drift,
    }


def evaluate_ogilvy_hook_intent(
    repo_root: Path = REPO_ROOT,
    *,
    waterfall: dict[str, Any] | None = None,
    forensic: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    wf = waterfall if waterfall is not None else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    fr = forensic if forensic is not None else read_json(repo_root / "plans" / "m43b_carlos_forensic_data.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    sched_map = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)

    active_posts = flatten_scheduled_posts(sched_map, active_only=True)
    vampires = _detect_vampire_videos(wf, fr, rr)

    wf_totals = wf.get("waterfall") or {}
    us_pr_clicks = int(wf_totals.get("us_pr_clicks") or 0)
    lens_atc = int(wf_totals.get("lens_atc") or 0)
    fleet_atc_pct = round(100.0 * lens_atc / us_pr_clicks, 2) if us_pr_clicks > 0 else 0.0

    specific_count = 0
    drift_posts: list[dict[str, Any]] = []
    partial_posts: list[dict[str, Any]] = []

    for post in active_posts:
        pk = str(post.get("page_key") or "").strip().lower()
        cap = str(post.get("caption") or "")
        audit = audit_caption_product_intent(cap)
        if audit["has_concrete_specifics"]:
            specific_count += 1
        elif audit["is_pure_entertainment_drift"]:
            drift_posts.append(
                {
                    "id": post.get("id"),
                    "page_key": pk,
                    "phase": post.get("_phase"),
                    "preview": cap[:85],
                }
            )
        else:
            partial_posts.append(
                {
                    "id": post.get("id"),
                    "page_key": pk,
                    "phase": post.get("_phase"),
                    "cue_count": audit["cue_count"],
                }
            )

    total_sched = len(active_posts)
    specificity_rate_pct = round(100.0 * specific_count / total_sched, 2) if total_sched > 0 else 0.0
    drift_rate_pct = round(100.0 * len(drift_posts) / total_sched, 2) if total_sched > 0 else 0.0

    lock_ok, lock_observed = check_morocco_dev_clicks_lock(waterfall=wf, runway_receipt=rr)

    failing_items: list[dict[str, Any]] = []
    for v in vampires:
        failing_items.append(
            {
                "code": "VAMPIRE_VIDEO_LOW_ATC",
                "severity": "CRITICAL",
                "page_key": v["page_key"],
                "detail": f"{v['page_key']} Click->ATC {v['atc_pct']}% ({v['added_to_cart']}/{v['clicks']}) < {v['threshold_pct']}% Vampire threshold — intent-poisoning high-view/low-buy traffic.",
                "owner": "Ogilvy",
            }
        )

    if drift_posts:
        by_page = sorted({d["page_key"] for d in drift_posts if d["page_key"]})
        failing_items.append(
            {
                "code": "ENTERTAINMENT_DRIFT_SCHEDULED_CAPTIONS",
                "severity": "HIGH",
                "pages": by_page,
                "detail": f"{len(drift_posts)}/{total_sched} active scheduled Reels lack concrete product bridge (0g sugar / berberine / gummies / Rootation) across {', '.join(by_page)}.",
                "owner": "Ogilvy",
            }
        )

    if total_sched > 0 and specificity_rate_pct < 85.0:
        failing_items.append(
            {
                "code": "LOW_PRODUCT_SPECIFICITY_RATE",
                "severity": "MEDIUM",
                "detail": f"Only {specific_count}/{total_sched} ({specificity_rate_pct}%) scheduled captions include >=2 concrete product specifics (target >=85%).",
                "owner": "Ogilvy",
            }
        )

    vampire_pts = 40.0 if not vampires else max(0.0, 40.0 - 25.0 * len(vampires))
    specificity_pts = 35.0 * (specific_count / total_sched) if total_sched > 0 else 0.0
    anti_drift_pts = 25.0 * max(0.0, 1.0 - (len(drift_posts) / max(1, total_sched)) * 4.0) if total_sched > 0 else 0.0
    score = clamp_score(vampire_pts + specificity_pts + anti_drift_pts)

    status = "PASS" if (not vampires and not drift_posts and specificity_rate_pct >= 85.0) else ("FAIL" if score < 55.0 else "WARN")

    return build_gate_result(
        agent="Ogilvy",
        gate_id="gate_ogilvy_hook_intent",
        weight=GATE_WEIGHTS["Ogilvy"],
        score=score,
        status=status,
        checks={
            "vampire_video_free": len(vampires) == 0,
            "zero_entertainment_drift_scheduled": len(drift_posts) == 0,
            "product_specificity_gte_85pct": total_sched > 0 and specificity_rate_pct >= 85.0,
            "zero_click_lock_280_verified": lock_ok,
        },
        failing_items=failing_items,
        metrics={
            "vampire_videos": vampires,
            "fleet_us_pr_clicks": us_pr_clicks,
            "fleet_lens_atc": lens_atc,
            "fleet_click_to_atc_pct": fleet_atc_pct,
            "scheduled_captions_checked": total_sched,
            "concrete_product_specific_count": specific_count,
            "product_specificity_pct": specificity_rate_pct,
            "entertainment_drift_count": len(drift_posts),
            "entertainment_drift_pct": drift_rate_pct,
            "entertainment_drift_samples": drift_posts[:6],
            "partial_product_cue_count": len(partial_posts),
            "morocco_dev_clicks_observed": lock_observed,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Ogilvy Hook-to-Cart Intent Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_ogilvy_hook_intent()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(
            f"Ogilvy Gate: {res['score']}/100 ({res['status']}) | "
            f"vampires={len(m['vampire_videos'])} spec={m['product_specificity_pct']}% drift={m['entertainment_drift_count']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
