#!/usr/bin/env python3
"""gate_cialdini_social_proof.py — Tier-0 Cialdini Pinned FAQ, Block4 Safety & Engagement SLA Gate (15%)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq1 import (
    ACTIVE_FB_PAGES,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    parse_live_pinned_faqs,
    read_json,
)

SILENCE_SLA_MINUTES = 60.0
BANNED_COMMENT_RE = re.compile(
    r"(comment\s+[«\"']?link|comenta\s+[«\"']?precio|comenta\s+[«\"']?link|dm\s+me|te\s+mando\s+el\s+enlace|"
    r"https?://|www\.|linktw\.in|linktwin\.co|amzn\.to)",
    re.I,
)
MEDICAL_COMMENT_RE = re.compile(
    r"\b(diabetes|diabetis|insulina|metformina|ozempic|cura(?:r|s|n)?|medicamento|medicina|bajar\s+de\s+peso|weight\s+loss)\b",
    re.I,
)


def _check_reply_safety(text: str) -> list[str]:
    issues: list[str] = []
    clean = (text or "").strip()
    if not clean:
        return ["empty_text"]
    if BANNED_COMMENT_RE.search(clean):
        issues.append("banned_cta_or_url")
    if MEDICAL_COMMENT_RE.search(clean):
        issues.append("medical_or_wl_claim")
    if len(clean) > 160:
        issues.append(f"exceeds_160_chars({len(clean)})")
    return issues


def _audit_block16_pinned_faq(repo_root: Path, upgrades: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    """Audit block16_official_api.generate_pinned_faq across all 9 active pages."""
    node_ctrl = repo_root / "apps" / "node-control"
    if str(node_ctrl) not in sys.path:
        sys.path.insert(0, str(node_ctrl))
    up_path = repo_root / "plans" / "m43d_ready_cta_upgrades.json"

    failing: list[dict[str, Any]] = []
    passed = 0
    try:
        import block16_official_api  # type: ignore

        for pk in ACTIVE_FB_PAGES:
            res = block16_official_api.generate_pinned_faq(
                pk,
                seed="hq1_gate_check",
                upgrades_file=up_path if up_path.is_file() else None,
            )
            txt = str(res.get("pinned_faq_text") or "")
            safety_issues = _check_reply_safety(txt)
            if res.get("ok") and res.get("lint_ok") and not safety_issues:
                passed += 1
            else:
                failing.append(
                    {
                        "code": "BLOCK16_PINNED_FAQ_DEFECT",
                        "severity": "HIGH",
                        "page_key": pk,
                        "detail": f"block16 generate_pinned_faq failed for {pk}: {res.get('lint_issues') or safety_issues}",
                        "owner": "Cialdini",
                    }
                )
    except Exception as exc:
        fb_pages = upgrades.get("fb_pages") or {}
        for pk in ACTIVE_FB_PAGES:
            variants = (fb_pages.get(pk) or {}).get("upgraded_pinned_comments") or []
            if variants and not any(_check_reply_safety(v) for v in variants):
                passed += 1
            else:
                failing.append(
                    {
                        "code": "BLOCK16_IMPORT_OR_TEMPLATE_ERROR",
                        "severity": "HIGH",
                        "page_key": pk,
                        "detail": f"block16 check fallback error ({exc}) on {pk}.",
                        "owner": "Cialdini",
                    }
                )
    return passed, failing


def _audit_block4_replies(upgrades: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
    fb_pages = upgrades.get("fb_pages") or {}
    failing: list[dict[str, Any]] = []
    passed = 0
    for pk in ACTIVE_FB_PAGES:
        replies = (fb_pages.get(pk) or {}).get("upgraded_block4_public_replies") or {}
        pool = list(replies.get("c2dm_queued_true") or []) + list(replies.get("c2dm_queued_false") or [])
        if not pool:
            failing.append(
                {
                    "code": "MISSING_BLOCK4_REPLIES",
                    "severity": "HIGH",
                    "page_key": pk,
                    "detail": f"{pk} missing upgraded_block4_public_replies.",
                    "owner": "Cialdini",
                }
            )
            continue
        bad = []
        for sample in pool:
            issues = _check_reply_safety(sample.replace("{fn}", "Maria"))
            if issues:
                bad.append(f"{sample[:40]}... ({','.join(issues)})")
        if bad:
            failing.append(
                {
                    "code": "UNSAFE_BLOCK4_REPLY_TEMPLATE",
                    "severity": "CRITICAL",
                    "page_key": pk,
                    "detail": f"{pk} unsafe block4 template: {bad[0]}",
                    "owner": "Cialdini",
                }
            )
        else:
            passed += 1
    return passed, failing


def evaluate_cialdini_social_proof(
    repo_root: Path = REPO_ROOT,
    *,
    upgrades: dict[str, Any] | None = None,
    sentinel_status: dict[str, Any] | None = None,
    live_bios_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    up = upgrades if upgrades is not None else read_json(repo_root / "plans" / "m43d_ready_cta_upgrades.json", {})
    sent = sentinel_status if sentinel_status is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    live_rec = live_bios_receipt if live_bios_receipt is not None else read_json(repo_root / "scratch" / "day1_live_bios_dms_receipt.json", {})

    b16_passed, b16_fails = _audit_block16_pinned_faq(repo_root, up)
    b4_passed, b4_fails = _audit_block4_replies(up)
    failing_items: list[dict[str, Any]] = [*b16_fails, *b4_fails]

    live_pinned_deployed, live_posted_faqs = parse_live_pinned_faqs(live_rec)
    if live_pinned_deployed < len(ACTIVE_FB_PAGES):
        failing_items.append(
            {
                "code": "LIVE_PINNED_FAQ_NOT_DEPLOYED",
                "severity": "MEDIUM" if live_posted_faqs >= len(ACTIVE_FB_PAGES) else "HIGH",
                "detail": f"Live Reel Pinned FAQs verified pinned on {live_pinned_deployed}/9 active pages ({live_posted_faqs}/9 live-posted).",
                "owner": "Cialdini",
            }
        )

    max_silence_min = 0.0
    silence_pages: dict[str, float] = {}
    for phone in sent.get("phones") or []:
        if not isinstance(phone, dict):
            continue
        eng = phone.get("engagement_24h") or {}
        for pk, stats in eng.items():
            if pk == "unknown" or not isinstance(stats, dict):
                continue
            age = stats.get("last_reply_age_min")
            if age is not None:
                age_f = float(age)
                silence_pages[pk] = age_f
                if age_f > max_silence_min:
                    max_silence_min = age_f

    incidents = sent.get("incidents") or []
    has_silence_incident = any(str(i.get("code") or "") == "ENGAGEMENT_SILENCE" for i in incidents if isinstance(i, dict))
    sla_breached = has_silence_incident or max_silence_min > SILENCE_SLA_MINUTES
    if sla_breached:
        breachers = {pk: age for pk, age in silence_pages.items() if age > SILENCE_SLA_MINUTES}
        failing_items.append(
            {
                "code": "ENGAGEMENT_SILENCE_SLA_BREACH",
                "severity": "HIGH",
                "detail": f"Comment reply silence {max_silence_min:.1f}m > {SILENCE_SLA_MINUTES:.0f}m SLA (pages={breachers or 'ENGAGEMENT_SILENCE'}).",
                "owner": "Cialdini",
            }
        )

    unanswered_dms = int(sent.get("unanswered_dms_total") or 0)
    if unanswered_dms > 0:
        by_page: dict[str, int] = {}
        for ph in sent.get("phones") or []:
            for pk, cnt in (ph.get("unanswered_dms_by_page") or {}).items():
                by_page[pk] = by_page.get(pk, 0) + int(cnt or 0)
        failing_items.append(
            {
                "code": "UNRESOLVED_DM_BACKLOG",
                "severity": "MEDIUM" if unanswered_dms <= 5 else "HIGH",
                "detail": f"{unanswered_dms} unresolved DM/comment buyer threads blocking social proof ({by_page}).",
                "owner": "Cialdini",
            }
        )

    code_pts = 35.0 * ((b16_passed + b4_passed) / (2.0 * len(ACTIVE_FB_PAGES)))
    live_pin_pts = 20.0 * min(1.0, live_pinned_deployed / len(ACTIVE_FB_PAGES))
    if not sla_breached and silence_pages:
        sla_pts = 25.0
    elif max_silence_min <= 240.0 and not has_silence_incident and silence_pages:
        sla_pts = 10.0
    else:
        sla_pts = 0.0
    backlog_pts = max(0.0, 20.0 - unanswered_dms * 1.5)
    score = clamp_score(code_pts + live_pin_pts + sla_pts + backlog_pts)

    status = "PASS" if (score >= 85.0 and not sla_breached and live_pinned_deployed >= 9) else ("FAIL" if score < 45.0 else "WARN")

    return build_gate_result(
        agent="Cialdini",
        gate_id="gate_cialdini_social_proof",
        weight=GATE_WEIGHTS["Cialdini"],
        score=score,
        status=status,
        checks={
            "block16_pinned_faq_code_9_of_9": b16_passed == len(ACTIVE_FB_PAGES),
            "block4_replies_safe_9_of_9": b4_passed == len(ACTIVE_FB_PAGES),
            "live_pinned_faqs_deployed_9_of_9": live_pinned_deployed >= len(ACTIVE_FB_PAGES),
            "engagement_silence_within_60m": not sla_breached,
            "zero_unanswered_dms": unanswered_dms == 0,
        },
        failing_items=failing_items,
        metrics={
            "block16_pinned_faq_passed": b16_passed,
            "block4_replies_safe": b4_passed,
            "live_pinned_faqs_deployed": live_pinned_deployed,
            "max_reply_silence_min": round(max_silence_min, 1),
            "silence_sla_target_min": SILENCE_SLA_MINUTES,
            "silence_by_page_min": silence_pages,
            "unanswered_dms_total": unanswered_dms,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Cialdini Social Proof & Engagement SLA Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_cialdini_social_proof()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(f"Cialdini Gate: {res['score']}/100 ({res['status']}) | silence={m['max_reply_silence_min']}m dms={m['unanswered_dms_total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
