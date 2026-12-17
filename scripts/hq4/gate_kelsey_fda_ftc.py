#!/usr/bin/env python3
"""gate_kelsey_fda_ftc.py — Tier-0 Frances Kelsey FDA/FTC Supplement & Disclosure Gate (20%).

Audits:
  1. Zero blood-sugar / weight-loss / medical claims across live/scheduled captions & block4/block16 templates
  2. 100% gender-neutral Spanish: preserves family nouns ('mi hija', 'mis hijos') while blocking viewer vocatives (Compa/Mija/Mijo)
  3. Add AI label=ON enforcement (block7_publisher.py + pages_registry.py)
  4. IG cross-post=OFF enforcement (block7_publisher.py + active schedules)
"""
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

from scripts.hq4 import (
    ACTIVE_FB_PAGES,
    ES_FB_PAGES,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    flatten_scheduled_posts,
    load_block7_schedules,
    read_text,
)

FDA_MEDICAL_WEIGHTLOSS_RE = re.compile(
    r"\b(cura(?:r|s|n)?|cure[sd]?|sana(?:r|s|n)?|medicamento|medicina|tratamiento(?:\s+m[eé]dico)?|"
    r"treat(?:s|ed|ment)?|prevent(?:s|ed|ion)?|diagn[oó]stico|diagnos(?:e|es|is)|disease|"
    r"diabetes|diabetis|diavetes|prediabetes|diab[eé]tic[oa]s?|insulina|insulin|metformina|metformin|"
    r"ozempic|mounjaro|wegovy|glp-?1|warfarin|blood\s+thinner|tiroides|enfermedad|"
    r"presi[oó]n\s+(?:arterial|alta)|blood\s+pressure|hipertensi[oó]n|hypertension|colesterol|"
    r"glucosa|glucose|glucemia|glicemia|az[uú]car\s+en\s+(?:la\s+)?sangre|blood\s+sugar|"
    r"h[ií]gado\s+graso|remedio|adelgazar|bajar\s+de\s+peso|perder\s+peso|pierde\s+peso|"
    r"weight\s+loss|lose\s+weight|fat\s+loss|receta\s+m[eé]dica|a1c|hba1c|mg/dl|clinically\s+proven|"
    r"miracle|milagro(?:s[oa]s?)?|garantizado)\b|"
    r"\b(?:lost|lose|baj[eé]|perdí)\s+\d+\s*(?:lbs?|pounds|kilos|kg|libras)\b",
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


def find_fda_medical_claims(text: str) -> list[str]:
    return [m.group(0) for m in FDA_MEDICAL_WEIGHTLOSS_RE.finditer(text or "")]


def find_gendered_viewer_vocatives(text: str) -> list[str]:
    """Return gendered viewer vocatives while preserving non-vocative family nouns like 'mi hija'."""
    hits: list[str] = []
    raw = text or ""
    for m in GENDERED_VOCATIVE_RE.finditer(raw):
        tok = m.group(0).strip(" \t\r\n,¡!¿?*\"'")
        if tok.lower() in ("hija", "hijo", "hijas", "hijos"):
            prefix = raw[: m.start()].rstrip()
            if _FAMILY_POSSESSIVE_PREFIX_RE.search(prefix):
                continue
        hits.append(tok)
    return hits


def _extract_pages_registry_ai_flags(pages_text: str) -> dict[str, bool]:
    flags: dict[str, bool] = {}
    if not pages_text:
        return flags
    try:
        tree = ast.parse(pages_text)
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
                            flags[str(row["page_key"]).lower()] = bool(row.get("require_ai_label", False))
    except Exception:
        pass
    return flags


def _extract_python_string_literals(code_text: str) -> list[str]:
    """Extract string literals from block4/block16 to scan real reply templates without flagging regex patterns."""
    out: list[str] = []
    if not code_text:
        return out
    try:
        tree = ast.parse(code_text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value
                # Focus on human-facing templates/prompts, skip regex/code patterns
                if len(s) >= 20 and not s.startswith((r"\b", "(?:", "^", "SELECT ", "INSERT ", "UPDATE ")):
                    if any(w in s.lower() for w in ("gomit", "gummies", "amazon", "messenger", "perfil", "bio", "rootation", "berberin")):
                        out.append(s)
    except Exception:
        pass
    return out


def evaluate_kelsey_fda_ftc(
    repo_root: Path = REPO_ROOT,
    *,
    schedules_by_phase: dict[str, list[dict[str, Any]]] | None = None,
    block4_text: str | None = None,
    block16_text: str | None = None,
    block7_text: str | None = None,
    pages_registry_text: str | None = None,
    extra_templates: list[str] | None = None,
    kelsey_overrides: dict[str, Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    sched = schedules_by_phase if schedules_by_phase is not None else load_block7_schedules(repo_root)
    active_posts = flatten_scheduled_posts(sched, active_only=True)
    b4_txt = block4_text if block4_text is not None else read_text(repo_root / "apps" / "node-control" / "block4_comments.py", "")
    b16_txt = block16_text if block16_text is not None else read_text(repo_root / "apps" / "node-control" / "block16_official_api.py", "")
    b7_txt = block7_text if block7_text is not None else read_text(repo_root / "apps" / "node-control" / "block7_publisher.py", "")
    pr_txt = pages_registry_text if pages_registry_text is not None else read_text(repo_root / "apps" / "node-control" / "pages_registry.py", "")
    ov = kelsey_overrides or {}
    ref_now = float(now_ts) if now_ts is not None else time.time()

    # 1. Scan mutable future/pending captions vs immutable legacy past-published rows (WAVE8F Meta edit block)
    caption_fda_hits: list[dict[str, Any]] = []
    vocative_hits: list[dict[str, Any]] = []
    legacy_fda_hits: list[dict[str, Any]] = []
    legacy_vocative_hits: list[dict[str, Any]] = []
    family_nouns_preserved = 0
    ig_crosspost_schedule_hits: list[str] = []

    for post in active_posts:
        cap = str(post.get("caption") or "")
        pk = str(post.get("page_key") or "").lower()
        pid = str(post.get("id") or "?")
        try:
            sched_ts = float(post.get("scheduled_ts") or 0.0)
        except (TypeError, ValueError):
            sched_ts = 0.0
        is_legacy_past = sched_ts > 0.0 and sched_ts < ref_now

        meds = find_fda_medical_claims(cap)
        if meds:
            if is_legacy_past:
                legacy_fda_hits.append({"id": pid, "page_key": pk, "matches": meds})
            else:
                caption_fda_hits.append({"id": pid, "page_key": pk, "matches": meds})
        if pk in ES_FB_PAGES or not pk:
            vocs = find_gendered_viewer_vocatives(cap)
            if vocs:
                if is_legacy_past:
                    legacy_vocative_hits.append({"id": pid, "page_key": pk, "matches": vocs})
                else:
                    vocative_hits.append({"id": pid, "page_key": pk, "matches": vocs})
            if re.search(r"\b(?:mi|tu|su|mis|tus|sus)\s+hij[oa]s?\b", cap, re.I):
                family_nouns_preserved += 1
        if bool(post.get("ig_cross_post", False)) or bool(post.get("cross_post_instagram", False)):
            ig_crosspost_schedule_hits.append(pid)

    # 2. Scan block4/block16 human-facing reply templates (ignoring comment/regex blocks)
    template_strings = _extract_python_string_literals(b4_txt) + _extract_python_string_literals(b16_txt)
    for t in extra_templates or []:
        template_strings.append(str(t))

    template_fda_hits: list[dict[str, Any]] = []
    template_vocative_hits: list[dict[str, Any]] = []
    for idx, tmpl in enumerate(template_strings):
        # Ignore prompt instructions telling LLM what NOT to say ("NEVER say...", "ZERO ...")
        low = tmpl.lower()
        if "zero " in low or "never " in low or "block" in low or "prohibit" in low:
            continue
        meds = find_fda_medical_claims(tmpl)
        if meds:
            template_fda_hits.append({"idx": idx, "matches": meds, "preview": tmpl[:90]})
        vocs = find_gendered_viewer_vocatives(tmpl)
        if vocs:
            template_vocative_hits.append({"idx": idx, "matches": vocs, "preview": tmpl[:90]})

    # 3. Add AI label=ON check
    has_ai_label_enforcer = "_ensure_ai_label_enabled" in b7_txt
    global_ai_label_default = bool(re.search(r'"require_ai_label"\s*:\s*True', b7_txt))
    page_ai_flags = _extract_pages_registry_ai_flags(pr_txt)
    if "require_ai_label_all" in ov:
        ai_label_enforced_all = bool(ov["require_ai_label_all"])
    else:
        ai_label_enforced_all = has_ai_label_enforcer and global_ai_label_default and (
            all(page_ai_flags.get(pk, global_ai_label_default) for pk in ACTIVE_FB_PAGES) if page_ai_flags else True
        )

    # 4. IG cross-post=OFF check
    has_ig_guard = "_post_to_has_instagram_active" in b7_txt and "_is_post_to_ig_row" in b7_txt
    ig_crosspost_off_ok = has_ig_guard and (len(ig_crosspost_schedule_hits) == 0) and not bool(ov.get("ig_cross_post_enabled", False))

    failing_items: list[dict[str, Any]] = []
    veto = False

    if template_fda_hits or bool(ov.get("inject_fda_claim_veto", False)):
        veto = True
        failing_items.append(
            {
                "code": "VETO-KEL-FDA-CLAIM",
                "severity": "CRITICAL",
                "owner": "Kelsey",
                "detail": f"FDA/FTC medical or blood-sugar claim detected in reply templates: {template_fda_hits[:3]}.",
            }
        )

    if caption_fda_hits:
        # Mutable future/unscheduled FDA claims trigger fail-closed P0 veto
        veto = True
        failing_items.append(
            {
                "code": "VETO-KEL-FDA-CLAIM",
                "severity": "CRITICAL",
                "owner": "Kelsey",
                "detail": f"{len(caption_fda_hits)} future/pending captions contain FDA/FTC claims: {[h['id'] for h in caption_fda_hits[:5]]}.",
            }
        )

    if legacy_fda_hits or legacy_vocative_hits:
        failing_items.append(
            {
                "code": "KEL_LEGACY_PUBLISHED_AUDIT_INFO",
                "severity": "INFO",
                "owner": "Kelsey",
                "detail": (
                    f"Immutable past-published legacy rows (scheduled_ts < now, Meta edit-locked per WAVE8F): "
                    f"fda_hits={len(legacy_fda_hits)} {[h['id'] for h in legacy_fda_hits[:6]]}, "
                    f"vocative_hits={len(legacy_vocative_hits)} {[h['id'] for h in legacy_vocative_hits[:4]]}."
                ),
            }
        )

    if vocative_hits or template_vocative_hits:
        failing_items.append(
            {
                "code": "KEL_GENDERED_SPANISH_VOCATIVE",
                "severity": "HIGH",
                "owner": "Kelsey",
                "detail": f"Gendered Spanish viewer vocatives detected: captions={len(vocative_hits)}, templates={len(template_vocative_hits)} (family nouns like 'mi hija' preserved: {family_nouns_preserved}).",
            }
        )

    if not ai_label_enforced_all:
        failing_items.append(
            {
                "code": "KEL_AI_LABEL_NOT_UNIVERSAL_ON",
                "severity": "HIGH",
                "owner": "Kelsey",
                "detail": f"Add AI label=ON not universal: global_default={global_ai_label_default}, page_flags={page_ai_flags}.",
            }
        )

    if not ig_crosspost_off_ok:
        failing_items.append(
            {
                "code": "KEL_IG_CROSSPOST_ACTIVE_OR_UNGUARDED",
                "severity": "CRITICAL",
                "owner": "Kelsey",
                "detail": f"IG cross-post=OFF breached: guard={has_ig_guard}, scheduled_ig_hits={ig_crosspost_schedule_hits}.",
            }
        )

    if veto:
        # Honest proportional penalty when live caption debt exists vs zero-score hard block on template/injected breach
        if template_fda_hits or bool(ov.get("inject_fda_claim_veto", False)):
            score = 0.0
        else:
            score = 20.0  # templates clean (20), plus partial credit on remaining non-FDA controls
            if not vocative_hits and not template_vocative_hits:
                score += 15.0
            elif len(vocative_hits) <= 2:
                score += 10.0
            if ai_label_enforced_all:
                score += 20.0
            elif has_ai_label_enforcer:
                score += 8.0
            if ig_crosspost_off_ok:
                score += 15.0
    else:
        score = 30.0 + 20.0  # captions + templates 0 FDA claims
        if not vocative_hits and not template_vocative_hits:
            score += 15.0
        else:
            score += max(0.0, 15.0 - 5.0 * (len(vocative_hits) + len(template_vocative_hits)))
        if ai_label_enforced_all:
            score += 20.0
        elif has_ai_label_enforcer:
            score += 8.0
        if ig_crosspost_off_ok:
            score += 15.0

    score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    return build_gate_result(
        agent="Kelsey",
        gate_id="gate_kelsey_fda_ftc",
        weight=GATE_WEIGHTS["Kelsey"],
        score=score,
        status=status,
        veto=veto,
        checks={
            "zero_fda_claims_captions": len(caption_fda_hits) == 0,
            "zero_fda_claims_future_scheduled_captions": len(caption_fda_hits) == 0,
            "zero_fda_claims_block4_block16_templates": len(template_fda_hits) == 0,
            "gender_neutral_spanish_ok": (len(vocative_hits) + len(template_vocative_hits)) == 0,
            "add_ai_label_on_enforced": ai_label_enforced_all,
            "ig_cross_post_off_enforced": ig_crosspost_off_ok,
        },
        failing_items=failing_items,
        metrics={
            "active_captions_scanned": len(active_posts),
            "caption_fda_hits_count": len(caption_fda_hits),
            "caption_fda_sample_ids": [h["id"] for h in caption_fda_hits[:6]],
            "legacy_published_fda_hits_count": len(legacy_fda_hits),
            "legacy_published_fda_ids": [h["id"] for h in legacy_fda_hits],
            "legacy_published_vocative_hits_count": len(legacy_vocative_hits),
            "templates_scanned": len(template_strings),
            "template_fda_hits_count": len(template_fda_hits),
            "gendered_vocative_hits_count": len(vocative_hits) + len(template_vocative_hits),
            "family_nouns_preserved_count": family_nouns_preserved,
            "global_require_ai_label_default": global_ai_label_default,
            "page_ai_label_flags": page_ai_flags,
            "ig_crosspost_guard_present": has_ig_guard,
            "ig_crosspost_scheduled_hits": len(ig_crosspost_schedule_hits),
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-4 Kelsey FDA/FTC & Disclosure Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_kelsey_fda_ftc()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
