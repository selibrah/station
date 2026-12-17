#!/usr/bin/env python3
"""gate_bezos_input_metrics.py — Tier-0 Bezos Controllable Input Metrics Gate (17%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq1 import (
    AB_CONTROL_PAGES,
    AB_TREATMENT_PAGE,
    ACTIVE_FB_PAGES,
    EN_FB_PAGES,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    load_active_page_links,
    load_linktwin_slug_map,
    parse_live_bios_map,
    read_json,
)
from scripts.linktwin_domain_guard import (
    LinkTwinDomainGuardError,
    extract_linktwin_domain,
    normalize_linktwin_domain,
)


def _is_es_pdp_url(longurl: str) -> bool:
    return "/-/es/dp/B0GSP9ZCBF" in longurl or "/es/dp/B0GSP9ZCBF" in longurl


def _is_clean_og_title(rec: dict[str, Any]) -> bool:
    effective = str(rec.get("custom_title") or rec.get("title") or "").strip().lower()
    if effective in ("", "amazon.com", "amazon", "untitled", "none"):
        return False
    if "advanced options" in effective or effective.startswith("settings"):
        return False
    return True


def _tap_count_ok(rec: dict[str, Any]) -> bool:
    longurl = str(rec.get("longurl") or "")
    if "amazon.com" not in longurl.lower() or "B0GSP9ZCBF" not in longurl:
        return False
    bridge_page = int(rec.get("bridge_page") or 0)
    auto_redirect = rec.get("bridge_auto_redirect")
    # Splash auto-redirect bridge_page=0 -> 1 tap from FB profile to Amazon PDP (<=2 taps)
    if bridge_page > 1:
        return False
    if auto_redirect is not None and int(auto_redirect) != 1 and str(rec.get("type") or "") == "splash":
        return False
    return True


def evaluate_bezos_input_metrics(
    repo_root: Path = REPO_ROOT,
    *,
    upgrades: dict[str, Any] | None = None,
    live_bios_receipt: dict[str, Any] | None = None,
    linktwin_slugs: dict[str, dict[str, Any]] | None = None,
    ab_eval: dict[str, Any] | None = None,
    expected_page_links: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    up = upgrades if upgrades is not None else read_json(repo_root / "plans" / "m43d_ready_cta_upgrades.json", {})
    fb_pages = up.get("fb_pages") or {}
    live_rec = live_bios_receipt if live_bios_receipt is not None else read_json(repo_root / "scratch" / "day1_live_bios_dms_receipt.json", {})
    lt_map = linktwin_slugs if linktwin_slugs is not None else load_linktwin_slug_map(repo_root)
    ab = ab_eval if ab_eval is not None else read_json(repo_root / "scratch" / "marisol_48h_eval_post.json", {})
    page_links = expected_page_links if expected_page_links is not None else load_active_page_links(repo_root)
    require_recorded_shorturl = linktwin_slugs is None

    ab_verdict = str(((ab.get("decision") or {}).get("verdict")) or "HOLD_COLLECTING_DATA")
    ab_holding = ab_verdict.startswith("HOLD")

    deployed_map: dict[str, bool] = parse_live_bios_map(live_rec)

    failing_items: list[dict[str, Any]] = []
    unshipped_pages = [pk for pk in ACTIVE_FB_PAGES if not deployed_map.get(pk, False)]
    if unshipped_pages:
        failing_items.append(
            {
                "code": "UNSHIPPED_LIVE_FB_BIOS",
                "severity": "CRITICAL",
                "pages": unshipped_pages,
                "detail": f"{len(unshipped_pages)}/9 FB pages still lack live deployed m43d Bio copy: {', '.join(unshipped_pages)}.",
                "owner": "Bezos",
            }
        )

    og_clean_count = 0
    og_total = 0
    lang_aligned_count = 0
    tap_ok_count = 0
    control_hold_intact = True
    domain_parity_checked = 0
    domain_parity_matched = 0
    domain_drift_slugs: list[dict[str, str]] = []

    for pk in ACTIVE_FB_PAGES:
        entry = fb_pages.get(pk) or {}
        bio_slug = str(entry.get("bio_slug") or "").lower()
        dm_slug = str(entry.get("dm_slug") or "").lower()
        bio_rec = lt_map.get(bio_slug, {})
        dm_rec = lt_map.get(dm_slug, {})
        pk_links = page_links.get(pk) or {}

        for kind_key, sl, rec in (("bio_link", bio_slug, bio_rec), ("dm_link", dm_slug, dm_rec)):
            expected_url = str(pk_links.get(kind_key) or "").strip()
            if not sl or not expected_url:
                continue
            has_recorded = bool(str(rec.get("shorturl") or "").strip() or str(rec.get("domain") or "").strip())
            if not has_recorded and not require_recorded_shorturl:
                continue
            domain_parity_checked += 1
            try:
                expected_dom = normalize_linktwin_domain(expected_url)
                recorded_dom = extract_linktwin_domain(rec)
            except LinkTwinDomainGuardError as exc:
                domain_drift_slugs.append(
                    {
                        "page_key": pk,
                        "kind": kind_key,
                        "slug": sl,
                        "expected_domain": expected_url,
                        "recorded_domain": str(rec.get("shorturl") or rec.get("domain") or ""),
                        "error": str(exc),
                    }
                )
                failing_items.append(
                    {
                        "code": "LINKTWIN_DOMAIN_DRIFT",
                        "severity": "CRITICAL",
                        "page_key": pk,
                        "slug": sl,
                        "detail": f"{pk} {kind_key} ({sl}) LinkTwin domain check failed: {exc}",
                        "owner": "Bezos",
                    }
                )
                continue
            if recorded_dom == expected_dom:
                domain_parity_matched += 1
            else:
                domain_drift_slugs.append(
                    {
                        "page_key": pk,
                        "kind": kind_key,
                        "slug": sl,
                        "expected_domain": expected_dom,
                        "recorded_domain": recorded_dom,
                    }
                )
                failing_items.append(
                    {
                        "code": "LINKTWIN_DOMAIN_DRIFT",
                        "severity": "CRITICAL",
                        "page_key": pk,
                        "slug": sl,
                        "detail": f"{pk} {kind_key} ({sl}) domain drift: pages_registry={expected_dom} vs cache={recorded_dom} ({rec.get('shorturl') or ''}).",
                        "owner": "Bezos",
                    }
                )

        for sl, rec in ((bio_slug, bio_rec), (dm_slug, dm_rec)):
            if sl:
                og_total += 1
                if rec and _is_clean_og_title(rec):
                    og_clean_count += 1
                else:
                    failing_items.append(
                        {
                            "code": "DIRTY_OR_MISSING_OG_TITLE",
                            "severity": "HIGH",
                            "page_key": pk,
                            "slug": sl,
                            "detail": f"{pk} ({sl}) LinkTwin OG title missing or generic 'Amazon.com'.",
                            "owner": "Bezos",
                        }
                    )

        bio_url = str(bio_rec.get("longurl") or "")
        dm_url = str(dm_rec.get("longurl") or "")
        bio_is_es = _is_es_pdp_url(bio_url)
        dm_is_es = _is_es_pdp_url(dm_url)

        if pk in AB_CONTROL_PAGES:
            if ab_holding and (bio_is_es or dm_is_es):
                control_hold_intact = False
                failing_items.append(
                    {
                        "code": "PREMATURE_AB_CONTROL_FLIP",
                        "severity": "CRITICAL",
                        "page_key": pk,
                        "detail": f"{pk} flipped to ES PDP prematurely while ab_es_pdp_marisol_20261214 is in {ab_verdict}.",
                        "owner": "Bezos",
                    }
                )
            else:
                lang_aligned_count += 1
        elif pk == AB_TREATMENT_PAGE:
            if bio_is_es and dm_is_es:
                lang_aligned_count += 1
            else:
                failing_items.append(
                    {
                        "code": "MARISOL_ES_PDP_MISMATCH",
                        "severity": "HIGH",
                        "page_key": pk,
                        "detail": f"marisol bio/dm must both route to /-/es/dp/B0GSP9ZCBF (bio_es={bio_is_es}, dm_es={dm_is_es}).",
                        "owner": "Bezos",
                    }
                )
        elif pk in EN_FB_PAGES:
            if (not bio_is_es) and (not dm_is_es) and bio_url and dm_url:
                lang_aligned_count += 1
            else:
                failing_items.append(
                    {
                        "code": "EN_PAGE_PDP_MISMATCH",
                        "severity": "HIGH",
                        "page_key": pk,
                        "detail": f"EN page {pk} must stay on EN /dp/B0GSP9ZCBF.",
                        "owner": "Bezos",
                    }
                )
        else:
            # P1 ES pages (sofia, carlos, lupita): aligned if already flipped post-A/B OR held intentionally on EN while A/B collects data
            if bio_is_es and dm_is_es:
                lang_aligned_count += 1
            elif ab_holding and bio_url and dm_url:
                lang_aligned_count += 1
            else:
                failing_items.append(
                    {
                        "code": "ES_PAGE_MISSING_LINK_URL",
                        "severity": "MEDIUM",
                        "page_key": pk,
                        "detail": f"{pk} missing verified Amazon destination URL.",
                        "owner": "Bezos",
                    }
                )

        if bio_rec and _tap_count_ok(bio_rec):
            tap_ok_count += 1
        else:
            failing_items.append(
                {
                    "code": "TAP_COUNT_EXCEEDS_2_OR_BROKEN_BRIDGE",
                    "severity": "HIGH",
                    "page_key": pk,
                    "slug": bio_slug,
                    "detail": f"{pk} ({bio_slug}) fails <=2-tap direct Amazon PDP bridge check.",
                    "owner": "Bezos",
                }
            )

    domain_parity_ok = len(domain_drift_slugs) == 0

    deployed_count = len(ACTIVE_FB_PAGES) - len(unshipped_pages)
    bio_pts = 45.0 * (deployed_count / len(ACTIVE_FB_PAGES))
    og_pts = 20.0 * (og_clean_count / og_total) if og_total > 0 else 0.0
    lang_pts = 20.0 * (lang_aligned_count / len(ACTIVE_FB_PAGES))
    tap_pts = 15.0 * (tap_ok_count / len(ACTIVE_FB_PAGES))
    score = clamp_score(bio_pts + og_pts + lang_pts + tap_pts)
    if not control_hold_intact or not domain_parity_ok:
        score = min(score, 40.0)

    status = (
        "PASS"
        if (deployed_count == 9 and og_clean_count == og_total and control_hold_intact and tap_ok_count == 9 and domain_parity_ok)
        else ("FAIL" if deployed_count == 0 or not control_hold_intact or not domain_parity_ok else "WARN")
    )

    return build_gate_result(
        agent="Bezos",
        gate_id="gate_bezos_input_metrics",
        weight=GATE_WEIGHTS["Bezos"],
        score=score,
        status=status,
        veto=(not control_hold_intact) or (not domain_parity_ok),
        checks={
            "live_bios_deployed_9_of_9": deployed_count == len(ACTIVE_FB_PAGES),
            "linktwin_og_titles_clean": og_total > 0 and og_clean_count == og_total,
            "ab_control_hold_respected": control_hold_intact,
            "destination_language_aligned": lang_aligned_count == len(ACTIVE_FB_PAGES),
            "tap_count_le_2_all_pages": tap_ok_count == len(ACTIVE_FB_PAGES),
            "linktwin_domains_parity_ok": domain_parity_ok,
        },
        failing_items=failing_items,
        metrics={
            "live_bios_deployed_count": deployed_count,
            "live_bios_total": len(ACTIVE_FB_PAGES),
            "unshipped_pages": unshipped_pages,
            "og_titles_clean": og_clean_count,
            "og_titles_total": og_total,
            "lang_aligned_pages": lang_aligned_count,
            "tap_ok_pages": tap_ok_count,
            "ab_verdict": ab_verdict,
            "domain_parity_checked": domain_parity_checked,
            "domain_parity_matched": domain_parity_matched,
            "domain_drift_slugs": domain_drift_slugs,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Bezos Input Metrics Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_bezos_input_metrics()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(f"Bezos Gate: {res['score']}/100 ({res['status']}) | live_bios={m['live_bios_deployed_count']}/9 og={m['og_titles_clean']}/{m['og_titles_total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
