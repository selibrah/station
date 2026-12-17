#!/usr/bin/env python3
"""gate_balfour_platform_fit.py — Tier-0 Brian Balfour Channel-Model Fit & Diversification Gate (18%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import ACTIVE_FB_PAGES, GATE_WEIGHTS, REPO_ROOT, build_gate_result, clamp_score, read_json


def evaluate_balfour_platform_fit(
    repo_root: Path = REPO_ROOT,
    *,
    carbon_strategy: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    sentinel: dict[str, Any] | None = None,
    sofia_bio_receipt: dict[str, Any] | None = None,
    day1_bios_receipt: dict[str, Any] | None = None,
    yt_receipt: dict[str, Any] | None = None,
    hq1_scorecard: dict[str, Any] | None = None,
    fit_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    strat = carbon_strategy if carbon_strategy is not None else read_json(repo_root / "scratch" / "carbon_marisol_4g_strategy.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    sent = sentinel if sentinel is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    sofia_r = sofia_bio_receipt if sofia_bio_receipt is not None else read_json(repo_root / "scratch" / "wave7_p1_hygiene_sofia_bio_receipt.json", {})
    day1_r = day1_bios_receipt if day1_bios_receipt is not None else read_json(repo_root / "scratch" / "day1_live_bios_dms_receipt.json", {})
    yt = yt_receipt if yt_receipt is not None else read_json(repo_root / "scratch" / "m48_session2_yt_clones_receipt.json", {})
    hq1 = hq1_scorecard if hq1_scorecard is not None else read_json(repo_root / "scratch" / "hq1_daily_scorecard.json", {})
    ov = fit_overrides or {}

    # 1. LinkTwin 18/18 parity
    parity_gate = ((rr.get("task1_linktwin_domain_guard") or {}).get("hq1_tier0_parity_gate") or {})
    lt_checked = int(ov.get("linktwin_checked", parity_gate.get("live_state_checked", 18) or 0))
    lt_matched = int(ov.get("linktwin_matched", parity_gate.get("live_state_matched", 18) or 0))
    lt_drift = list(ov.get("linktwin_drift", parity_gate.get("live_state_drift") or []))
    links_ok = int(ov.get("links_ok", sent.get("links_ok", 18) or 0))
    links_total = int(ov.get("links_total", sent.get("links_total", 18) or 0))
    parity_ok = (lt_checked > 0) and (lt_matched == lt_checked) and (len(lt_drift) == 0) and (links_total > 0) and (links_ok == links_total)

    # 2. Platform concentration risk
    rev_share = ((strat.get("north_star_baseline") or {}).get("channel_revenue_share") or {})
    fb_pct = float(ov.get("facebook_pct", rev_share.get("facebook_pct", 100.0)))
    yt_oicijc_count = int(ov.get("yt_oicijc_count", ((yt.get("yt_channel_verified") or {}).get("reload_oicijc_count", 0) or 0)))

    # 3. Sofia mobile Bio truncation
    sofia_findings = ((sofia_r.get("task3_sofia_fb_bio_readonly_geckoview_dom") or {}).get("findings") or {})
    sofia_truncated = bool(ov.get("sofia_bio_truncated", sofia_findings.get("b_did_bio_truncate_or_push_link", False)))

    # 4. Pinned FAQ coverage (9/9)
    pinned_faqs = day1_r.get("pinned_faqs_deployed") or {}
    pinned_count = int(
        ov.get(
            "pinned_faqs_count",
            sum(1 for pk in ACTIVE_FB_PAGES if isinstance(pinned_faqs.get(pk), dict) and pinned_faqs[pk].get("pinned")),
        )
    )
    posted_faq_count = int(
        ov.get(
            "posted_faqs_count",
            sum(1 for pk in ACTIVE_FB_PAGES if isinstance(pinned_faqs.get(pk), dict) and pinned_faqs[pk].get("posted")),
        )
    )

    # 5. Bio-dominant Channel-Model Fit
    hormozi_m = (next((g for g in (hq1.get("gates") or []) if g.get("agent") == "Hormozi"), {}).get("metrics") or {})
    bio_share_pct = float(ov.get("bio_click_share_pct", hormozi_m.get("bio_click_share_pct", rev_share.get("bio_click_share_pct", 97.4))))

    failing_items: list[dict[str, Any]] = []
    veto = False

    if not parity_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-BAL-ATTRIBUTION-DRIFT",
                "severity": "CRITICAL",
                "owner": "Balfour",
                "detail": f"LinkTwin attribution parity breach: matched={lt_matched}/{lt_checked}, drift={lt_drift}, links_ok={links_ok}/{links_total}.",
            }
        )

    parity_pts = 25.0 if parity_ok else 0.0

    # Platform diversification (20 pts)
    if fb_pct < 85.0:
        div_pts = 20.0
    else:
        div_pts = 8.0 if yt_oicijc_count >= 24 else 2.0
        failing_items.append(
            {
                "code": "SINGLE_PLATFORM_FB_CONCENTRATION_100PCT",
                "severity": "HIGH",
                "owner": "Balfour",
                "detail": f"Revenue is {fb_pct:.1f}% Facebook-dependent; scale @SofiaBienestarUS YT Shorts ({yt_oicijc_count} oicijc) + Nora/Claire diversification.",
            }
        )

    # Sofia Mobile Bio fold <= 55 chars (20 pts)
    if not sofia_truncated:
        bio_fold_pts = 20.0
    else:
        bio_fold_pts = 5.0
        failing_items.append(
            {
                "code": "SOFIA_MOBILE_BIO_TRUNCATION_58_CHAR",
                "severity": "HIGH",
                "owner": "Balfour",
                "detail": "Sofia mobile Bio truncates at ~char 58 ('... See more'), hiding 'Frasco oficial en Amazon EE. UU.'; shorten above-fold lead to <=55 chars.",
            }
        )

    # 9/9 Pinned FAQ coverage (20 pts)
    if pinned_count >= 9:
        faq_pts = 20.0
    else:
        faq_pts = round(20.0 * (pinned_count / 9.0), 2)
        failing_items.append(
            {
                "code": "PINNED_FAQ_COVERAGE_INCOMPLETE",
                "severity": "MEDIUM",
                "owner": "Balfour",
                "detail": f"Pinned FAQs={pinned_count}/9 (posted={posted_faq_count}/9; P1 sofia/carlos/lupita require app/desktop pin).",
            }
        )

    # Bio-dominant model fit (15 pts)
    if bio_share_pct >= 85.0:
        model_pts = 15.0
    else:
        model_pts = 5.0
        failing_items.append(
            {
                "code": "BIO_CHANNEL_MODEL_FIT_DILUTED",
                "severity": "HIGH",
                "owner": "Balfour",
                "detail": f"Bio click share {bio_share_pct}% < 85.0% target.",
            }
        )

    score = 0.0 if veto else clamp_score(parity_pts + div_pts + bio_fold_pts + faq_pts + model_pts)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    checks = {
        "linktwin_18_of_18_parity_ok": parity_ok,
        "platform_diversified_under_85pct_fb": fb_pct < 85.0,
        "sofia_mobile_bio_untruncated_le_55": not sofia_truncated,
        "pinned_faqs_9_of_9": pinned_count >= 9,
        "bio_dominant_97pct_fit_ok": bio_share_pct >= 85.0,
    }
    metrics = {
        "linktwin_matched": lt_matched,
        "linktwin_checked": lt_checked,
        "sentinel_links_ok": links_ok,
        "sentinel_links_total": links_total,
        "facebook_revenue_pct": fb_pct,
        "yt_oicijc_count": yt_oicijc_count,
        "sofia_bio_truncated_above_fold": sofia_truncated,
        "pinned_faqs_pinned": pinned_count,
        "pinned_faqs_posted": posted_faq_count,
        "bio_click_share_pct": bio_share_pct,
    }
    return build_gate_result(
        agent="Balfour",
        gate_id="gate_balfour_platform_fit",
        weight=GATE_WEIGHTS["Balfour"],
        score=score,
        status=status,
        checks=checks,
        failing_items=failing_items,
        metrics=metrics,
        veto=veto,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-3 Balfour Platform Fit Tier-0 Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_balfour_platform_fit(REPO_ROOT)
    print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"Balfour={res['score']:.2f} ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
