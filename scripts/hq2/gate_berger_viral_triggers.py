#!/usr/bin/env python3
"""gate_berger_viral_triggers.py — Tier-0 Jonah Berger STEPPS & Zero Engagement-Bait Gate (17%)."""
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
    clamp_score,
    flatten_scheduled_posts,
    load_block7_schedules,
)

DAILY_TRIGGER_RE = re.compile(
    r"\b(3\s*pm|3:00|cena|dinner|almuerzo|lunch|turno|shift|desayuno|caf[eé]|coffee|"
    r"amazon|costco|walmart|noche|tarde|ma[ñn]ana|domingo|s[aá]bado|breakroom|lonche|"
    r"estacionamiento|bus\s+escolar|grocery|medianoche)\b",
    re.I,
)
PRACTICAL_VALUE_RE = re.compile(
    r"\b(0\s*g|sin\s+az[uú]car|zero[- ]sugar|sugar[- ]free|2\s+gomitas|two\s+.*gummies|"
    r"60\s*(?:gomitas|unidades|ct)|canela|cinnamon|vinagre|vinegar|berberin[ae]?|"
    r"pasos|truco|f[aá]cil|sin\s+c[aá]psulas|no\s+bitter|tarjeta\s+prepagada|"
    r"en\s+espa[ñn]ol|cuesta[n]?|menos\s+que|frasco)\b",
    re.I,
)
STORY_EMOTION_RE = re.compile(
    r"\b(mi\s+|mis\s+|antes|ahora|confiesa|esposa|esposo|nietos|donas|donuts|galletas|"
    r"baj[oó]n|cravings|sue[ñn]o|recliner|impulse\s+snacks|me\s+cach[oó]|pensaba\s+igual|"
    r"si\s+vives\s+en)\b",
    re.I,
)
ENGAGEMENT_BAIT_RE = re.compile(
    r"(comenta\s+[«\"']?(?:precio|link|rutina|info|detalles|quiero|abajo)|"
    r"comment\s+[«\"']?(?:link|price|info|below)|"
    r"te\s+mando\s+el\s+(?:enlace|link)|dm\s+me(?:\s+for)?|"
    r"m[aá]ndame\s+(?:un\s+)?mensaje|manda\s+mensaje)",
    re.I,
)


def score_caption_stepps(caption: str) -> dict[str, Any]:
    """Deterministically score a caption on STEPPS cues and engagement-bait compliance."""
    text = str(caption or "").strip()
    triggers = bool(DAILY_TRIGGER_RE.search(text))
    practical = bool(PRACTICAL_VALUE_RE.search(text))
    story = bool(STORY_EMOTION_RE.search(text))
    has_question = ("?" in text) or ("¿" in text)
    bait_matches = ENGAGEMENT_BAIT_RE.findall(text)

    stepps_cues = sum([triggers, practical, story, has_question])
    return {
        "daily_trigger": triggers,
        "practical_value": practical,
        "relatable_story": story,
        "organic_question": has_question,
        "stepps_cue_count": stepps_cues,
        "engagement_bait_hits": bait_matches,
    }


def evaluate_berger_viral_triggers(
    repo_root: Path = REPO_ROOT,
    *,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    sched_map = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)
    active_posts = flatten_scheduled_posts(sched_map, active_only=True)
    total = len(active_posts)

    trigger_hits = 0
    practical_hits = 0
    story_hits = 0
    question_hits = 0
    stepps_3plus = 0
    bait_violations: list[dict[str, Any]] = []

    for post in active_posts:
        cap = str(post.get("caption") or "")
        pk = str(post.get("page_key") or "").strip().lower()
        res = score_caption_stepps(cap)
        if res["daily_trigger"]:
            trigger_hits += 1
        if res["practical_value"]:
            practical_hits += 1
        if res["relatable_story"]:
            story_hits += 1
        if res["organic_question"]:
            question_hits += 1
        if res["stepps_cue_count"] >= 3:
            stepps_3plus += 1
        if res["engagement_bait_hits"]:
            bait_violations.append(
                {
                    "id": post.get("id"),
                    "page_key": pk,
                    "phase": post.get("_phase"),
                    "hits": res["engagement_bait_hits"],
                }
            )

    trigger_pct = round(100.0 * trigger_hits / total, 2) if total > 0 else 0.0
    practical_pct = round(100.0 * practical_hits / total, 2) if total > 0 else 0.0
    story_pct = round(100.0 * story_hits / total, 2) if total > 0 else 0.0
    question_pct = round(100.0 * question_hits / total, 2) if total > 0 else 0.0

    failing_items: list[dict[str, Any]] = []
    if bait_violations:
        failing_items.append(
            {
                "code": "P0_META_ENGAGEMENT_BAIT_DETECTED",
                "severity": "CRITICAL",
                "violations": bait_violations,
                "detail": f"P0 VETO: {len(bait_violations)} scheduled captions contain banned Meta engagement-bait CTA (Comment LINK / Comenta PRECIO / DM me).",
                "owner": "Berger",
            }
        )
    if total > 0 and question_pct < 35.0:
        failing_items.append(
            {
                "code": "LOW_ORGANIC_QUESTION_RATE",
                "severity": "MEDIUM",
                "detail": f"Only {question_hits}/{total} ({question_pct}%) scheduled captions end/engage with an organic '?' conversation trigger (target >=35%).",
                "owner": "Berger",
            }
        )
    if total > 0 and trigger_pct < 75.0:
        failing_items.append(
            {
                "code": "LOW_DAILY_TRIGGER_RATE",
                "severity": "MEDIUM",
                "detail": f"Only {trigger_hits}/{total} ({trigger_pct}%) scheduled captions anchor a Daily Trigger (3 PM / dinner / Amazon).",
                "owner": "Berger",
            }
        )

    if bait_violations:
        score = 0.0
        veto = True
    elif total == 0:
        score = 0.0
        veto = False
    else:
        veto = False
        bait_pts = 35.0
        trigger_pts = 25.0 * min(1.0, trigger_hits / total)
        practical_pts = 20.0 * min(1.0, practical_hits / total)
        story_pts = 10.0 * min(1.0, story_hits / total)
        question_pts = 10.0 * min(1.0, (question_hits / total) / 0.35)
        score = clamp_score(bait_pts + trigger_pts + practical_pts + story_pts + question_pts)

    status = "FAIL" if (veto or score < 55.0) else ("PASS" if score >= 85.0 else "WARN")

    return build_gate_result(
        agent="Berger",
        gate_id="gate_berger_viral_triggers",
        weight=GATE_WEIGHTS["Berger"],
        score=score,
        status=status,
        veto=veto,
        checks={
            "zero_meta_engagement_bait_p0": len(bait_violations) == 0,
            "daily_trigger_coverage_gte_75pct": total > 0 and trigger_pct >= 75.0,
            "practical_value_coverage_gte_75pct": total > 0 and practical_pct >= 75.0,
            "organic_question_rate_gte_35pct": total > 0 and question_pct >= 35.0,
        },
        failing_items=failing_items,
        metrics={
            "scheduled_captions_checked": total,
            "daily_trigger_count": trigger_hits,
            "daily_trigger_pct": trigger_pct,
            "practical_value_count": practical_hits,
            "practical_value_pct": practical_pct,
            "relatable_story_count": story_hits,
            "relatable_story_pct": story_pct,
            "organic_question_count": question_hits,
            "organic_question_pct": question_pct,
            "stepps_3plus_cues_count": stepps_3plus,
            "engagement_bait_violations": bait_violations,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Berger STEPPS & Zero Engagement-Bait Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_berger_viral_triggers()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(
            f"Berger Gate: {res['score']}/100 ({res['status']}) | "
            f"trig={m['daily_trigger_pct']}% prac={m['practical_value_pct']}% q={m['organic_question_pct']}% bait={len(m['engagement_bait_violations'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
