#!/usr/bin/env python3
"""mathis_creative_rules.py — Tier-0 Mathis Dec 16 Creative & Safety Rule Engine (G-14).

Codifies Mathis's Dec 16 Zoom + Iteration Week + Course L19 rules structurally for Wave 7/8
prompt/spec generation and preflight validation ($0.00, 0 LLM tokens):
  1. No Dollar Tree / low-AOV store filter in sales scripts (use Costco, Whole Foods, GNC,
     Vitamin Shoppe, Vitamin World, Sephora, Sprouts).
  2. Way 2 Cross-Niche UGC hook sourcing vs stale >5-day Way 1 AI-wellness trend rejection.
  3. 2 Growth : 1 Sales daily cadence & no-missed-upload-day validator.
  4. Iteration Content Puzzle anti-duplicate-first-3s pre-hook batch validator.
  5. L19 hook/anti-cut motion lock, <10% US / <200-view 7-10d burn-and-replace diagnostic,
     and >=2,000 follower floor before enabling FB US country restriction (prevents 30K->2K drop).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

PREMIUM_US_STORES: tuple[str, ...] = (
    "Costco",
    "Whole Foods",
    "GNC",
    "Vitamin Shoppe",
    "Vitamin World",
    "Sephora",
    "Sprouts",
)

DOLLAR_STORE_RE = re.compile(
    r"\b(dollar\s+tree|dollar\s+store|dollar\s+general|99\s+cents\s+only|family\s+dollar)\b",
    re.I,
)

STATIC_OPENING_RE = re.compile(
    r"\b(stands?\s+still|standing\s+still|static\s+camera|static\s+talking[- ]head|"
    r"no\s+movement|remains?\s+motionless|frozen\s+posture|zero\s+motion)\b",
    re.I,
)

L24_FILLER_OPENERS_EN = (
    "wait",
    "okay",
    "honestly",
    "look",
    "real talk",
    "listen",
    "be honest",
)
L24_FILLER_OPENERS_ES = (
    "oye",
    "mira",
    "espera",
    "en serio",
    "te digo algo",
    "escúchame",
    "escuchame",
)

MUSTAPHA_150_VERBATIM_RE = re.compile(
    r"\b(?:searching|buscando)\s+rootation\s+berberine\s+gummies\b",
    re.I,
)

WAVE7_PLUS_RE = re.compile(r"\b(?:wave[_ -]?([7-9]|\d{2,})|w([7-9]|\d{2,})[_-])", re.I)

VALID_WAY2_NICHES = frozenset(
    {"skincare", "fitness", "grocery", "gossip", "beauty", "cooking", "parenting", "lifestyle", "ugc_cross_niche"}
)

MAX_WAY1_TREND_AGE_DAYS = 5.0
MIN_FOLLOWERS_FOR_US_GEO_LIMIT = 2000
L19_MIN_US_AUDIENCE_PCT = 10.0
L19_MIN_VIEWS_FLOOR = 200
L19_EVAL_DAYS_MIN = 7


def _is_wave7_plus_job(job: dict[str, Any]) -> bool:
    if job.get("enforce_mathis_rules") is True:
        return True
    wave_num = job.get("wave")
    if not isinstance(wave_num, bool) and isinstance(wave_num, (int, float)) and float(wave_num) >= 7.0:
        return True
    for k in ("mission_id", "plan_id", "batch_id", "wave_id", "clip_id"):
        if WAVE7_PLUS_RE.search(str(job.get(k) or "")):
            return True
    return False


def validate_mathis_job_rules(
    job: dict[str, Any],
    *,
    hook_txt: str = "",
    body_txt: str = "",
    cta_txt: str = "",
    all_script_txt: str = "",
    clips: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Return list of {code, severity, detail} failures for Mathis creative & safety rules."""
    failures: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(code: str, detail: str, severity: str = "BLOCK") -> None:
        if code not in seen:
            seen.add(code)
            failures.append({"code": code, "severity": severity, "detail": detail})

    clip_list = list(clips or [])
    slot_type = str(job.get("slot_type") or job.get("content_type") or "sales").strip().lower()
    is_sales = slot_type not in ("growth", "pure_growth", "daily_life", "growth_no_cta")

    text_surface = "\n".join(
        s
        for s in (
            all_script_txt,
            hook_txt,
            body_txt,
            cta_txt,
            str(job.get("caption") or ""),
            str(job.get("store_anchor") or ""),
            " ".join(str(c.get("flow_prompt") or "") for c in clip_list),
            " ".join(str(c.get("angle") or "") for c in clip_list),
        )
        if s and s.strip()
    )

    # 1. No Dollar Tree / low-AOV dollar-store hooks in sales-CTA scripts
    dollar_hit = DOLLAR_STORE_RE.search(text_surface)
    if is_sales and dollar_hit:
        _add(
            "FAIL_MATHIS_DOLLAR_TREE_STORE",
            f"Low-AOV store '{dollar_hit.group(0)}' forbidden in sales scripts (Mathis Dec 16); "
            f"use premium US stores: {', '.join(PREMIUM_US_STORES)}.",
        )

    # 2. Way 1 (>5d dead AI trend) vs Way 2 (Cross-Niche UGC) rule
    mathis_meta = job.get("mathis_rules") if isinstance(job.get("mathis_rules"), dict) else {}
    hook_way = str(job.get("hook_source_way") or mathis_meta.get("hook_source_way") or "").strip().lower()
    trend_age_raw = job.get("trend_age_days")
    if trend_age_raw is None:
        trend_age_raw = mathis_meta.get("trend_age_days")
    trend_age: float | None = None
    if not isinstance(trend_age_raw, bool) and isinstance(trend_age_raw, (int, float)):
        trend_age = float(trend_age_raw)

    if hook_way in ("way_1", "way1", "ai_wellness_remake") and trend_age is not None and trend_age > MAX_WAY1_TREND_AGE_DAYS:
        _add(
            "FAIL_MATHIS_STALE_WAY1_TREND",
            f"Way 1 AI-wellness trend age {trend_age:.1f}d > {MAX_WAY1_TREND_AGE_DAYS:.0f}d dead threshold; "
            "switch to Way 2 cross-niche real UGC hook stealing (skincare/fitness/grocery).",
        )

    # 3. L19 premature US geo-restriction guard (Mathis 30K -> 2K drop on <2k followers)
    us_geo_on = bool(job.get("enable_us_geo_restriction") or mathis_meta.get("enable_us_geo_restriction"))
    followers_raw = job.get("account_followers")
    if followers_raw is None:
        followers_raw = mathis_meta.get("account_followers")
    if us_geo_on and not isinstance(followers_raw, bool) and isinstance(followers_raw, (int, float)):
        if int(followers_raw) < MIN_FOLLOWERS_FOR_US_GEO_LIMIT:
            _add(
                "FAIL_L19_PREMATURE_US_GEO_LIMIT",
                f"Enabling US geo-restriction at {int(followers_raw)} followers (<{MIN_FOLLOWERS_FOR_US_GEO_LIMIT}) "
                "kills organic reach (Mathis 30K->2K warning); wait until >=2,000 followers.",
            )

    # 4. L19 / L20 anti-cut & opening motion check (never static talking head in opening 0-3s)
    if clip_list:
        first_prompt = str(clip_list[0].get("flow_prompt") or "")
        static_hit = STATIC_OPENING_RE.search(first_prompt)
        if static_hit:
            _add(
                "FAIL_L19_STATIC_OPENING_NO_MOTION",
                f"Opening clip prompt contains static directive '{static_hit.group(0)}'; "
                "Mathis L20/L19 requires continuous physical movement in the first 3 seconds.",
            )

    # 5. Strict Wave 7/8 enforcement when wave >= 7 or enforce_mathis_rules=True
    if _is_wave7_plus_job(job):
        if hook_way not in ("way_2", "way2", "way_1", "way1"):
            _add(
                "FAIL_MATHIS_MISSING_WAY2_DECLARATION",
                "Wave 7/8 specs must declare hook_source_way ('way_2' cross-niche UGC preferred, or 'way_1' with trend_age_days <= 5).",
            )
        elif hook_way in ("way_1", "way1") and trend_age is None:
            _add(
                "FAIL_MATHIS_WAY1_MISSING_TREND_AGE",
                "Way 1 AI-wellness remakes must declare numeric trend_age_days <= 5.",
            )
        frame1_action = str(
            job.get("frame1_action")
            or mathis_meta.get("frame1_action")
            or (clip_list[0].get("frame1_action") if clip_list else "")
            or ""
        ).strip()
        if not frame1_action:
            _add(
                "FAIL_L19_MISSING_FRAME1_ACTION",
                "Wave 7/8 specs require explicit non-empty frame1_action (L20 <3s physical motion).",
            )
        if is_sales:
            norm_all = " ".join(all_script_txt.lower().split())
            if norm_all and ("amazon" not in norm_all or not MUSTAPHA_150_VERBATIM_RE.search(norm_all)):
                _add(
                    "FAIL_MUSTAPHA_150_VERBATIM_CTA_MISSING",
                    "Wave 7/8 sales spec must speak the verbatim Mustapha 150% Amazon search CTA "
                    "('searching Rootation berberine gummies' / 'buscando Rootation berberine gummies').",
                )
            min_jar_sec = job.get("jar_visible_target_sec")
            if min_jar_sec is None:
                min_jar_sec = mathis_meta.get("jar_visible_target_sec")
            if not isinstance(min_jar_sec, bool) and isinstance(min_jar_sec, (int, float)) and float(min_jar_sec) < 10.0:
                _add(
                    "FAIL_MUSTAPHA_150_JAR_UNDER_10S",
                    f"Wave 7/8 sales spec jar_visible_target_sec={float(min_jar_sec):.2f}s < 10.0s Mustapha 150% lock.",
                )

    return failures


def validate_2g1s_cadence(
    schedule_items: list[dict[str, Any]],
    *,
    min_growth_to_sales_ratio: float = 1.5,
    target_ratio: float = 2.0,
) -> dict[str, Any]:
    """Validate Evan/Mathis 2 Growth : 1 Sales cadence and zero missed upload days."""
    growth_count = 0
    sales_count = 0
    dates_seen: set[str] = set()
    for item in schedule_items:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("slot_type") or item.get("content_type") or "sales").strip().lower()
        if kind in ("growth", "pure_growth", "trojan_growth", "daily_life"):
            growth_count += 1
        else:
            sales_count += 1
        d_raw = str(item.get("publish_date") or item.get("scheduled_date") or "").strip()[:10]
        if len(d_raw) == 10 and d_raw[4] == "-" and d_raw[7] == "-":
            dates_seen.add(d_raw)

    missed_days: list[str] = []
    if len(dates_seen) >= 2:
        parsed = sorted(dt.date.fromisoformat(d) for d in dates_seen)
        cur = parsed[0]
        while cur < parsed[-1]:
            cur += dt.timedelta(days=1)
            if cur.isoformat() not in dates_seen:
                missed_days.append(cur.isoformat())

    ratio = round(growth_count / sales_count, 3) if sales_count > 0 else float(growth_count)
    issues: list[str] = []
    if sales_count > 0 and ratio < min_growth_to_sales_ratio:
        issues.append(
            f"Growth:Sales ratio {ratio:.2f}:1 below Mathis/Evan 2G:1S floor ({min_growth_to_sales_ratio:.1f}:1; "
            f"growth={growth_count}, sales={sales_count})"
        )
    if missed_days:
        issues.append(f"Missed upload day(s) detected (views cliff risk): {missed_days}")

    return {
        "ok": len(issues) == 0,
        "growth_count": growth_count,
        "sales_count": sales_count,
        "ratio_growth_to_sales": ratio,
        "target_ratio": target_ratio,
        "missed_upload_days": missed_days,
        "issues": issues,
    }


def validate_content_puzzle_batch(specs: list[dict[str, Any]]) -> dict[str, Any]:
    """Enforce Mathis Iteration Content Puzzle: locked body allowed, identical first-3s pre-hooks BLOCKED."""
    seen_hooks: dict[str, str] = {}
    duplicates: list[dict[str, str]] = []
    for idx, spec in enumerate(specs):
        if not isinstance(spec, dict):
            continue
        label = str(spec.get("clip_id") or spec.get("mission_id") or f"spec[{idx}]")
        puzzle = spec.get("puzzle_pieces") if isinstance(spec.get("puzzle_pieces"), dict) else {}
        pre_hook = str(
            spec.get("pre_hook")
            or puzzle.get("pre_hook")
            or puzzle.get("first_3s_hook")
            or spec.get("hook")
            or ""
        ).strip()
        if not pre_hook:
            continue
        norm = " ".join(re.sub(r"[^\w\s]", "", pre_hook.lower()).split())
        if norm in seen_hooks:
            duplicates.append({"spec": label, "duplicate_of": seen_hooks[norm], "pre_hook": pre_hook[:100]})
        else:
            seen_hooks[norm] = label
    return {
        "ok": len(duplicates) == 0,
        "unique_pre_hooks": len(seen_hooks),
        "duplicate_first_3s_hooks": duplicates,
    }


def evaluate_l19_account_health(
    *,
    us_audience_pct: float,
    days_active: int,
    avg_views: float,
    followers: int,
) -> dict[str, Any]:
    """L19 account viability & early US geo-restriction decision helper."""
    burn_reasons: list[str] = []
    if days_active >= L19_EVAL_DAYS_MIN:
        if us_audience_pct < L19_MIN_US_AUDIENCE_PCT:
            burn_reasons.append(f"us_audience_pct={us_audience_pct:.1f}% < {L19_MIN_US_AUDIENCE_PCT:.0f}% after {days_active}d")
        if avg_views < L19_MIN_VIEWS_FLOOR:
            burn_reasons.append(f"avg_views={avg_views:.1f} < {L19_MIN_VIEWS_FLOOR} after {days_active}d")
    action = "BURN_REPLACE" if burn_reasons else "KEEP_SCALING"
    return {
        "action": action,
        "burn_reasons": burn_reasons,
        "allow_us_geo_restriction": int(followers) >= MIN_FOLLOWERS_FOR_US_GEO_LIMIT,
        "min_followers_for_us_geo_restriction": MIN_FOLLOWERS_FOR_US_GEO_LIMIT,
    }


def build_wave7_mathis_spec(
    *,
    mission_id: str,
    persona: str,
    language: str,
    pre_hook: str,
    locked_body: str,
    store_anchor: str = "Costco",
    frame1_action: str = "Holds Rootation jar chest-high while walking past US grocery aisle shelf",
    source_niche: str = "grocery",
    slot_type: str = "sales",
    jar_visible_target_sec: float = 11.5,
) -> dict[str, Any]:
    """Generate a Wave 7/8 preflight-ready Flow spec compliant with Mathis + Mustapha 150% + Law A."""
    lang = (language or "en-US").strip().lower()
    if lang.startswith("es"):
        cta = "Lo encuentras en Amazon buscando Rootation berberine gummies, enlace azul en mi bio."
    else:
        cta = "You can find it on Amazon by searching Rootation berberine gummies, link in my bio."
    spoken = f"{pre_hook.strip()} {locked_body.strip()} {cta}".strip()
    return {
        "mission_id": mission_id,
        "wave": 7,
        "enforce_mathis_rules": True,
        "video_type": "type_a_native_talking_head",
        "ceo_neon_preflight_approved": True,
        "persona": persona.strip().lower(),
        "language": language,
        "slot_type": slot_type,
        "hook_source_way": "way_2",
        "source_niche": source_niche,
        "store_anchor": store_anchor,
        "frame1_action": frame1_action,
        "jar_visible_target_sec": float(jar_visible_target_sec),
        "pre_hook": pre_hook.strip(),
        "locked_body": locked_body.strip(),
        "cta": cta,
        "expected_spoken_script": spoken,
        "clips": [
            {
                "clip_id": f"{mission_id}_clip1",
                "native_flow_speech": True,
                "frame1_action": frame1_action,
                "spoken_dialogue": f"{pre_hook.strip()} {locked_body.strip()}",
                "flow_prompt": (
                    f"Handheld smartphone selfie in {store_anchor} aisle, {frame1_action}, "
                    f"speaks directly to camera: \"{pre_hook.strip()} {locked_body.strip()}\""
                ),
            },
            {
                "clip_id": f"{mission_id}_clip2",
                "native_flow_speech": True,
                "frame1_action": "Tilts burgundy Rootation jar clearly toward camera showing label",
                "spoken_dialogue": cta,
                "flow_prompt": (
                    f"Continuous handheld close-up holding burgundy Rootation Berberine Gummies jar clearly on screen, "
                    f"speaks directly to camera: \"{cta}\""
                ),
            },
        ],
    }
