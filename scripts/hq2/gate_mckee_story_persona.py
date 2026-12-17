#!/usr/bin/env python3
"""gate_mckee_story_persona.py — Tier-0 Robert McKee Persona Lock, 9-Page Roster & Compliance Gate (15%)."""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import (
    ACTIVE_FB_PAGES,
    ES_FB_PAGES,
    GATE_WEIGHTS,
    MAYA_RE,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    flatten_scheduled_posts,
    load_block7_schedules,
    read_json,
)

AI_CLICHE_RE = re.compile(
    r"\b(revolutionary|revolucionari[oa]s?|miracle|milagro(?:s[oa]s?)?|game[- ]changer|"
    r"secret\s+hack|life[- ]changing|magic\s+pill|p[ií]ldora\s+m[aá]gica|biohack|"
    r"unlock\s+your|supercharge)\b",
    re.I,
)
MEDICAL_CLAIM_RE = re.compile(
    r"\b(cura(?:r|s|n)?|sana(?:r|s|n)?|medicamento|medicina|tratamiento(?:\s+m[eé]dico)?|diagn[oó]stico|"
    r"diabetes|diabetis|diavetes|prediabetes|diab[eé]tic[oa]s?|insulina|metformina|metformin|ozempic|"
    r"mounjaro|wegovy|warfarin|blood\s+thinner|tiroides|enfermedad|presi[oó]n\s+(?:arterial|alta)|"
    r"hipertensi[oó]n|colesterol|glucosa|glucemia|glicemia|az[uú]car\s+en\s+la\s+sangre|blood\s+sugar|"
    r"h[ií]gado\s+graso|remedio|adelgazar|bajar\s+de\s+peso|perder\s+peso|weight\s+loss|lose\s+weight|"
    r"fat\s+loss|reseta|receta\s+m[eé]dica|cure|cures|treat\s+diabetes|replaces\s+medicine|"
    r"a1c|hba1c|mg/dl)\b|\b(?:lost|lose|baj[eé]|perdí)\s+\d+\s*(?:lbs?|pounds|kilos|kg|libras)\b",
    re.I,
)
GENDERED_VOCATIVE_RE = re.compile(
    r"(?:^|[\s,¡!¿?*\"'])(?:amig[oa]|compa|mij[oa]|coraz[oó]n|mi\s+vida|hij[oa]s?|reina|guap[oa]|campe[oó]n|caballero)(?=[\s,!.?*\"']|$)",
    re.I,
)
_FAMILY_POSSESSIVE_PREFIX_RE = re.compile(
    r"(?:^|[\s¡!¿?*\"'(.,;:\-])(?:mi|tu|su|mis|tus|sus|nuestr[oa]s?|la|el|una|un|esa|ese|esta|este)$",
    re.I,
)


def find_gendered_vocatives(caption: str) -> list[str]:
    """Return gendered viewer vocatives while excluding non-vocative family references (mi/tu/su hija, mis hijas)."""
    hits: list[str] = []
    text = caption or ""
    for m in GENDERED_VOCATIVE_RE.finditer(text):
        tok = m.group(0).strip(" \t\r\n,¡!¿?*\"'")
        if tok.lower() in ("hija", "hijo", "hijas", "hijos"):
            prefix = text[: m.start()].rstrip()
            if _FAMILY_POSSESSIVE_PREFIX_RE.search(prefix):
                continue
        hits.append(m.group(0))
    return hits


def _load_active_roster_pages(repo_root: Path, runway_receipt: dict[str, Any]) -> list[str]:
    discovered: set[str] = set()
    pr_path = repo_root / "apps" / "node-control" / "pages_registry.py"
    if pr_path.is_file():
        try:
            tree = ast.parse(pr_path.read_text(encoding="utf-8", errors="replace"))
            for node in tree.body:
                name = None
                val_node = None
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    name = node.target.id
                    val_node = node.value
                elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    name = node.targets[0].id
                    val_node = node.value
                if name == "DEFAULT_PAGES" and val_node is not None:
                    rows = ast.literal_eval(val_node)
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, dict) and row.get("page_key"):
                                discovered.add(str(row["page_key"]).strip().lower())
        except Exception:
            pass

    for row in ((runway_receipt.get("task2_fleet_runway_and_18cr_targets") or {}).get("ranked_9_active_pages") or []):
        if isinstance(row, dict) and row.get("page_key"):
            discovered.add(str(row["page_key"]).strip().lower())

    return sorted(discovered)


def evaluate_mckee_story_persona(
    repo_root: Path = REPO_ROOT,
    *,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    roster_pages: list[str] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    sched_map = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)
    active_posts = flatten_scheduled_posts(sched_map, active_only=True)
    roster = roster_pages if roster_pages is not None else _load_active_roster_pages(repo_root, rr)
    effective_now = float(now_ts) if now_ts is not None else time.time()

    maya_hits: list[dict[str, Any]] = []
    if any(MAYA_RE.search(pk) for pk in roster):
        maya_hits.append({"source": "active_roster_config", "detail": "maya present in active roster"})

    scheduled_pages: set[str] = set()
    cliche_hits: list[dict[str, Any]] = []
    medical_hits: list[dict[str, Any]] = []
    gender_hits: list[dict[str, Any]] = []
    published_past_due_count = 0
    future_scheduled_count = 0

    for post in active_posts:
        pk = str(post.get("page_key") or "").strip().lower()
        if pk:
            scheduled_pages.add(pk)
        cap = str(post.get("caption") or "")
        fname = str(post.get("filename") or "")
        asset_id = str(post.get("asset_id") or "")
        sched_ts = post.get("scheduled_ts")
        is_published_locked = (
            str(post.get("status") or "").strip().lower() == "published"
            or (sched_ts is not None and float(sched_ts) < effective_now)
        )
        lifecycle = "published_past_due" if is_published_locked else "future_scheduled"
        if is_published_locked:
            published_past_due_count += 1
        else:
            future_scheduled_count += 1

        if MAYA_RE.search(pk) or MAYA_RE.search(cap) or MAYA_RE.search(fname) or MAYA_RE.search(asset_id):
            maya_hits.append(
                {
                    "source": f"block7_schedule:{post.get('_phase')}",
                    "id": post.get("id"),
                    "page_key": pk,
                    "filename": fname,
                    "lifecycle": lifecycle,
                }
            )
        cliches = AI_CLICHE_RE.findall(cap)
        if cliches:
            cliche_hits.append({"id": post.get("id"), "page_key": pk, "matches": cliches, "lifecycle": lifecycle})
        meds = MEDICAL_CLAIM_RE.findall(cap)
        if meds:
            medical_hits.append({"id": post.get("id"), "page_key": pk, "matches": meds, "lifecycle": lifecycle, "preview": cap[:90]})
        if pk in ES_FB_PAGES or not pk:
            gends = find_gendered_vocatives(cap)
            if gends:
                gender_hits.append({"id": post.get("id"), "page_key": pk, "matches": gends, "lifecycle": lifecycle})

    maya_detected = len(maya_hits) > 0
    roster_missing = [pk for pk in ACTIVE_FB_PAGES if pk not in roster]
    scheduled_missing = [pk for pk in ACTIVE_FB_PAGES if pk not in scheduled_pages]
    scheduled_covered = len(ACTIVE_FB_PAGES) - len(scheduled_missing)

    failing_items: list[dict[str, Any]] = []
    if maya_detected:
        failing_items.append(
            {
                "code": "P0_MAYA_PERSONA_VETO",
                "severity": "CRITICAL",
                "hits": maya_hits,
                "detail": f"HARD P0 VETO: Retired persona 'maya' detected in active scheduled Reels or roster ({len(maya_hits)} hits).",
                "owner": "McKee",
            }
        )
    if roster_missing:
        failing_items.append(
            {
                "code": "ROSTER_COVERAGE_INCOMPLETE",
                "severity": "CRITICAL",
                "missing": roster_missing,
                "detail": f"Active 9-page roster missing pages: {', '.join(roster_missing)}.",
                "owner": "McKee",
            }
        )
    if scheduled_missing:
        failing_items.append(
            {
                "code": "ACTIVE_SCHEDULE_PAGE_GAP",
                "severity": "MEDIUM",
                "missing": scheduled_missing,
                "detail": f"{len(scheduled_missing)}/9 active pages lack active scheduled Reels: {', '.join(scheduled_missing)}.",
                "owner": "McKee",
            }
        )
    if medical_hits:
        pages_med = sorted({m["page_key"] for m in medical_hits if m["page_key"]})
        failing_items.append(
            {
                "code": "FDA_FTC_MEDICAL_OR_WEIGHTLOSS_CLAIM",
                "severity": "HIGH",
                "pages": pages_med,
                "count": len(medical_hits),
                "detail": f"{len(medical_hits)} scheduled captions contain FDA/FTC medical or blood-sugar/weight-loss claims across {', '.join(pages_med)}.",
                "owner": "McKee",
            }
        )
    if cliche_hits:
        failing_items.append(
            {
                "code": "ROBOTIC_AI_CLICHE_DETECTED",
                "severity": "HIGH",
                "count": len(cliche_hits),
                "detail": f"{len(cliche_hits)} scheduled captions contain banned robotic AI clichés (revolutionary/miracle/game-changer/secret hack).",
                "owner": "McKee",
            }
        )
    if gender_hits:
        pages_gen = sorted({g["page_key"] for g in gender_hits if g["page_key"]})
        failing_items.append(
            {
                "code": "GENDERED_SPANISH_VOCATIVE",
                "severity": "MEDIUM",
                "pages": pages_gen,
                "count": len(gender_hits),
                "detail": f"{len(gender_hits)} ES scheduled captions use gendered vocatives (Mija/hija/Compa) on {', '.join(pages_gen)}.",
                "owner": "McKee",
            }
        )

    if maya_detected:
        score = 0.0
    else:
        maya_pts = 25.0
        roster_pts = 20.0 * (scheduled_covered / len(ACTIVE_FB_PAGES)) if not roster_missing else 0.0
        med_pts = 25.0 if not medical_hits else max(0.0, 25.0 - 4.0 * len(medical_hits))
        cliche_pts = 15.0 if not cliche_hits else max(0.0, 15.0 - 5.0 * len(cliche_hits))
        gender_pts = 15.0 if not gender_hits else max(0.0, 15.0 - 5.0 * len(gender_hits))
        score = clamp_score(maya_pts + roster_pts + med_pts + cliche_pts + gender_pts)

    status = "FAIL" if (maya_detected or bool(roster_missing) or score < 55.0) else ("PASS" if (not medical_hits and not cliche_hits and not gender_hits and scheduled_covered == 9) else "WARN")

    return build_gate_result(
        agent="McKee",
        gate_id="gate_mckee_story_persona",
        weight=GATE_WEIGHTS["McKee"],
        score=score,
        status=status,
        veto=maya_detected,
        checks={
            "zero_maya_hard_veto_passed": not maya_detected,
            "active_9_page_roster_complete": len(roster_missing) == 0,
            "all_9_pages_have_scheduled_reels": scheduled_covered == len(ACTIVE_FB_PAGES),
            "zero_ai_cliches": len(cliche_hits) == 0,
            "zero_medical_or_weightloss_claims": len(medical_hits) == 0,
            "gender_neutral_spanish_compliant": len(gender_hits) == 0,
        },
        failing_items=failing_items,
        metrics={
            "maya_detected": maya_detected,
            "maya_hits": maya_hits,
            "roster_pages_count": len(roster),
            "roster_missing": roster_missing,
            "scheduled_pages_covered": scheduled_covered,
            "scheduled_pages_missing": scheduled_missing,
            "scheduled_captions_checked": len(active_posts),
            "published_past_due_checked": published_past_due_count,
            "future_scheduled_checked": future_scheduled_count,
            "medical_claim_hits": len(medical_hits),
            "medical_claim_published_hits": sum(1 for m in medical_hits if m.get("lifecycle") == "published_past_due"),
            "medical_claim_future_hits": sum(1 for m in medical_hits if m.get("lifecycle") == "future_scheduled"),
            "medical_claim_samples": medical_hits[:6],
            "ai_cliche_hits": len(cliche_hits),
            "ai_cliche_samples": cliche_hits[:6],
            "gendered_spanish_hits": len(gender_hits),
            "gendered_spanish_published_hits": sum(1 for g in gender_hits if g.get("lifecycle") == "published_past_due"),
            "gendered_spanish_future_hits": sum(1 for g in gender_hits if g.get("lifecycle") == "future_scheduled"),
            "gendered_spanish_samples": gender_hits[:6],
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 McKee Story, Persona Lock & Compliance Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_mckee_story_persona()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(
            f"McKee Gate: {res['score']}/100 ({res['status']}) | "
            f"maya={m['maya_detected']} roster={m['scheduled_pages_covered']}/9 med={m['medical_claim_hits']} gend={m['gendered_spanish_hits']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
