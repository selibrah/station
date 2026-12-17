#!/usr/bin/env python3
"""caption_above_fold.py — Deterministic Above-the-Fold Bio-CTA (<=110 chars) & HQ-2/HQ-4 Caption Gate."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import (
    EN_FB_PAGES,
    ES_FB_PAGES,
    MAYA_RE,
    REPO_ROOT,
    flatten_scheduled_posts,
    load_block7_schedules,
)
from scripts.hq2.gate_berger_viral_triggers import score_caption_stepps
from scripts.hq2.gate_mckee_story_persona import (
    AI_CLICHE_RE,
    MEDICAL_CLAIM_RE,
    find_gendered_vocatives,
)
from scripts.hq2.gate_ogilvy_hook_intent import audit_caption_product_intent

ABOVE_FOLD_LIMIT = 110

BIO_CTA_WORD_RE = re.compile(r"\b(?:bio|perfil|profile|enlace|link)\b", re.I)
PRODUCT_BRIDGE_IN_FOLD_RE = re.compile(
    r"\b(?:rootation|berberin[ae]?|gomitas?|gumm(?:y|ies)|0\s*g(?:\s*(?:de\s*)?az[uú]car|\s*sugar)?|"
    r"sin\s+az[uú]car|zero[- ]sugar|amazon)\b",
    re.I,
)
FORBIDDEN_URL_RE = re.compile(r"(?:https?://|www\.|linktw\.in|linktwin\.co|amazon\.com|amzn\.to)", re.I)

_ES_ABOVE_FOLD_LEADS: dict[str, tuple[str, ...]] = {
    "carlos": (
        "🇺🇸 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU. · enlace en mi bio 👆",
        "🇺🇸 2 gomitas 0g azúcar al día: Rootation Berberine Gummies (Amazon EE. UU.) en mi bio 👆",
        "🇺🇸 Pide Rootation Berberine Gummies (0g azúcar, Amazon EE. UU.) en el enlace de mi bio 👆",
    ),
    "sofia": (
        "🇺🇸 Enlace en mi bio 👆 Rootation Berberine Gummies (0g azúcar) directo en Amazon EE. UU.",
        "🇺🇸 Rutina diaria con Rootation Berberine Gummies (0g azúcar, Amazon EE. UU.) · enlace en mi bio 👆",
        "🇺🇸 Toca el enlace de mi bio 👆 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU.",
    ),
    "lupita": (
        "🇺🇸 Enlace en mi bio 👆 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU.",
        "🇺🇸 Mis 2 gomitas 0g azúcar: Rootation Berberine Gummies en Amazon EE. UU. · link en mi bio 👆",
        "🇺🇸 Mira en mi bio 👆 Rootation Berberine Gummies (0g azúcar) directo en Amazon EE. UU.",
    ),
    "elena": (
        "🇺🇸 Enlace en mi bio 👆 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU.",
        "🇺🇸 2 gomitas 0g azúcar en turno: Rootation Berberine Gummies (Amazon EE. UU.) en mi bio 👆",
        "🇺🇸 Toca mi perfil / bio 👆 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU.",
    ),
    "hector": (
        "🇺🇸 Enlace en mi bio 👆 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU.",
        "🇺🇸 Sin cápsulas: Rootation Berberine Gummies (0g azúcar, Amazon EE. UU.) en mi bio 👆",
        "🇺🇸 En mi perfil / bio 👆 Rootation Berberine Gummies (0g azúcar) directo en Amazon EE. UU.",
    ),
    "marisol": (
        "🇺🇸 Enlace en mi bio 👆 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU.",
        "🇺🇸 Mi rutina 0g azúcar: Rootation Berberine Gummies (Amazon EE. UU.) · enlace en mi bio 👆",
        "🇺🇸 Toca el enlace en mi bio 👆 Rootation Berberine Gummies (0g azúcar) en Amazon EE. UU.",
    ),
}

_EN_ABOVE_FOLD_LEADS: tuple[str, ...] = (
    "🇺🇸 Tap the link in my bio ⬆️ Rootation Berberine Gummies (0g sugar) on Amazon US.",
    "🇺🇸 Link in my bio ⬆️ Rootation Berberine Gummies (0g sugar, 2 gummies/day) on Amazon US.",
    "🇺🇸 Check my bio link ⬆️ Rootation Berberine Gummies (0g sugar) on Amazon US.",
)

_MEDICAL_SANITIZERS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"ayudan\s+a\s+mantener\s+el\s+az[uú]car\s+en\s+la\s+sangre\s+saludable", re.I),
        "acompañan mi rutina diaria después de comer",
    ),
    (re.compile(r"az[uú]car\s+en\s+la\s+sangre", re.I), "rutina después de comer"),
    (re.compile(r"blood\s+sugar", re.I), "daily meal routine"),
    (re.compile(r"\b(diabetes|diabetis|diavetes|prediabetes|diab[eé]tic[oa]s?)\b", re.I), "rutina diaria"),
    (re.compile(r"\b(insulina|metformina|metformin|ozempic|mounjaro|wegovy)\b", re.I), "hábito diario"),
    (re.compile(r"\b(adelgazar|bajar\s+de\s+peso|perder\s+peso|weight\s+loss|lose\s+weight|fat\s+loss)\b", re.I), "rutina ligera"),
    (re.compile(r"\b(cura(?:r|s|n)?|sana(?:r|s|n)?|tratamiento(?:\s+m[eé]dico)?|remedio)\b", re.I), "hábito"),
    (re.compile(r"\b(colesterol|glucosa|glucemia|glicemia|hipertensi[oó]n|presi[oó]n\s+(?:arterial|alta)|h[ií]gado\s+graso)\b", re.I), "bienestar diario"),
)


def validate_caption_above_fold(caption: str, *, page_key: str = "") -> dict[str, Any]:
    """Validate a single caption against Wave12C Above-the-Fold Bio-CTA and HQ-2/HQ-4 compliance."""
    text = str(caption or "").strip()
    pk = str(page_key or "").strip().lower()
    fold = text[:ABOVE_FOLD_LIMIT]

    has_bio_in_fold = bool(BIO_CTA_WORD_RE.search(fold))
    has_product_in_fold = bool(PRODUCT_BRIDGE_IN_FOLD_RE.search(fold))
    above_fold_ok = has_bio_in_fold and has_product_in_fold

    meds = MEDICAL_CLAIM_RE.findall(text)
    cliches = AI_CLICHE_RE.findall(text)
    maya_hits = MAYA_RE.findall(text)
    gends = find_gendered_vocatives(text) if (pk in ES_FB_PAGES or not pk) else []
    ogilvy = audit_caption_product_intent(text)
    stepps = score_caption_stepps(text)
    urls = FORBIDDEN_URL_RE.findall(text)

    issues: list[str] = []
    if not above_fold_ok:
        issues.append("missing_bio_cta_or_product_in_first_110_chars")
    if meds:
        issues.append(f"medical_claims:{','.join(meds)}")
    if cliches:
        issues.append(f"ai_cliches:{','.join(cliches)}")
    if maya_hits:
        issues.append("maya_detected")
    if gends:
        issues.append(f"gendered_vocative:{','.join(gends)}")
    if ogilvy["is_pure_entertainment_drift"]:
        issues.append("entertainment_drift")
    if not ogilvy["has_concrete_specifics"]:
        issues.append("insufficient_product_specifics")
    if stepps["engagement_bait_hits"]:
        issues.append(f"engagement_bait:{','.join(stepps['engagement_bait_hits'])}")
    if urls:
        issues.append(f"forbidden_url:{','.join(urls)}")

    return {
        "ok": len(issues) == 0,
        "issues": issues,
        "above_fold_ok": above_fold_ok,
        "has_bio_in_fold": has_bio_in_fold,
        "has_product_in_fold": has_product_in_fold,
        "fold_preview": fold,
        "ogilvy": ogilvy,
        "stepps": stepps,
    }


def _strip_leading_above_fold_prefix(text: str) -> str:
    """Remove any existing Wave12C above-the-fold lead so upgrades stay idempotent."""
    all_leads = [*_EN_ABOVE_FOLD_LEADS]
    for tup in _ES_ABOVE_FOLD_LEADS.values():
        all_leads.extend(tup)
    cleaned = text.strip()
    for lead in sorted(all_leads, key=len, reverse=True):
        if cleaned.startswith(lead):
            cleaned = cleaned[len(lead):].lstrip(" —-:\n")
            break
    return cleaned


def _sanitize_body(text: str, *, page_key: str) -> str:
    out = _strip_leading_above_fold_prefix(text)
    for pat, repl in _MEDICAL_SANITIZERS:
        out = pat.sub(repl, out)
    # Clean gendered vocatives (e.g., "Mija, a mis 64..." -> "A mis 64...")
    if page_key in ES_FB_PAGES or not page_key:
        out = re.sub(r"(?i)^\s*(?:🇺🇸\s*)?mij[oa]\s*,\s*", lambda m: "🇺🇸 A " if "🇺🇸" in m.group(0) else "", out)
        # Capitalize first letter if we stripped "Mija, a..."
        out = re.sub(r"^(?:🇺🇸\s*)?([a-z])", lambda m: m.group(0)[:-1] + m.group(1).upper(), out)
        out = re.sub(r"(?i)\b(?:mij[oa]|compa)\b[:,!]?\s*", "", out)
    # Strip redundant leading flag before appending after our lead
    out = re.sub(r"^\s*🇺🇸\s*", "", out).strip()
    # Ensure #ad tag on sponsored product captions if missing
    if "#ad" not in out.lower():
        out = f"{out} #ad"
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def upgrade_caption_above_fold(caption: str, *, page_key: str = "", item_id: str = "") -> str:
    """Deterministically upgrade a scheduled caption with <=110-char Bio-CTA & full compliance."""
    pk = str(page_key or "").strip().lower()
    body = _sanitize_body(str(caption or ""), page_key=pk)

    digest = hashlib.sha256(f"{pk}:{item_id}:{body[:40]}".encode("utf-8")).digest()
    idx = digest[0]
    if pk in EN_FB_PAGES:
        lead = _EN_ABOVE_FOLD_LEADS[idx % len(_EN_ABOVE_FOLD_LEADS)]
    else:
        pool = _ES_ABOVE_FOLD_LEADS.get(pk) or _ES_ABOVE_FOLD_LEADS["sofia"]
        lead = pool[idx % len(pool)]

    assert len(lead) <= ABOVE_FOLD_LIMIT, f"Lead exceeds {ABOVE_FOLD_LIMIT} chars: {len(lead)}"
    upgraded = f"{lead} {body}".strip() if body else lead

    # Ensure concrete product specifics & zero drift in final caption
    aud = audit_caption_product_intent(upgraded)
    if not aud["has_concrete_specifics"] or aud["is_pure_entertainment_drift"]:
        bridge = (
            " 2 zero-sugar gummies daily (Rootation Berberine Gummies on Amazon US)."
            if pk in EN_FB_PAGES
            else " 2 gomitas sin azúcar al día (Rootation Berberine Gummies en Amazon EE. UU.)."
        )
        upgraded = f"{lead}{bridge} {body}".strip()

    return upgraded


def upgrade_schedule_rows(
    rows: list[dict[str, Any]],
    *,
    active_only: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Upgrade captions in a schedule list in a copy-safe manner and return stats."""
    out: list[dict[str, Any]] = []
    stats = {"total_rows": len(rows), "targeted": 0, "upgraded": 0, "validated_ok": 0}
    for row in rows:
        if not isinstance(row, dict):
            out.append(row)
            continue
        rec = dict(row)
        status = str(rec.get("status") or "").strip().lower()
        is_target = (status in {"mbs_scheduled", "scheduled"}) if active_only else True
        if is_target:
            stats["targeted"] += 1
            pk = str(rec.get("page_key") or "").strip().lower()
            iid = str(rec.get("id") or rec.get("video_id") or "")
            old_cap = str(rec.get("caption") or "")
            new_cap = upgrade_caption_above_fold(old_cap, page_key=pk, item_id=iid)
            if new_cap != old_cap:
                stats["upgraded"] += 1
            rec["caption"] = new_cap
            v = validate_caption_above_fold(new_cap, page_key=pk)
            if v["ok"]:
                stats["validated_ok"] += 1
            else:
                raise ValueError(f"Upgraded caption failed validation for {pk}/{iid}: {v['issues']}")
        out.append(rec)
    return out, stats


def validate_all_active_schedules(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Validate every active scheduled caption across block7 schedules and plan JSONs."""
    sched_map = load_block7_schedules(repo_root)
    active_posts = flatten_scheduled_posts(sched_map, active_only=True)
    failures: list[dict[str, Any]] = []
    for post in active_posts:
        pk = str(post.get("page_key") or "").strip().lower()
        res = validate_caption_above_fold(str(post.get("caption") or ""), page_key=pk)
        if not res["ok"]:
            failures.append(
                {
                    "source": f"block7_schedule:{post.get('_phase')}",
                    "id": post.get("id"),
                    "page_key": pk,
                    "issues": res["issues"],
                }
            )

    plan_checked = 0
    for rel in ("plans/phone1_block7_schedule_plan.json", "plans/phone2_block7_schedule_plan.json"):
        p = repo_root / rel
        if p.is_file():
            rows = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    plan_checked += 1
                    pk = str(row.get("page_key") or "").strip().lower()
                    res = validate_caption_above_fold(str(row.get("caption") or ""), page_key=pk)
                    if not res["ok"]:
                        failures.append(
                            {
                                "source": rel,
                                "id": row.get("video_id") or row.get("filename"),
                                "page_key": pk,
                                "issues": res["issues"],
                            }
                        )

    return {
        "ok": len(failures) == 0,
        "active_checked": len(active_posts),
        "plan_checked": plan_checked,
        "failures_count": len(failures),
        "failures": failures,
    }


def apply_upgrades(repo_root: Path = REPO_ROOT, *, dry_run: bool = False) -> dict[str, Any]:
    """Upgrade block7 schedule snapshots and plan files cleanly."""
    summary: dict[str, Any] = {"dry_run": dry_run, "files": {}}

    for ph in ("p1", "p2", "p4"):
        p = repo_root / "scratch" / "m41a" / ph / "block7_schedule.json"
        if not p.is_file():
            continue
        rows = json.loads(p.read_text(encoding="utf-8"))
        new_rows, stats = upgrade_schedule_rows(rows, active_only=True)
        if not dry_run:
            p.write_text(json.dumps(new_rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary["files"][str(p.relative_to(repo_root))] = stats

    for rel in ("plans/phone1_block7_schedule_plan.json", "plans/phone2_block7_schedule_plan.json"):
        p = repo_root / rel
        if not p.is_file():
            continue
        rows = json.loads(p.read_text(encoding="utf-8"))
        new_rows, stats = upgrade_schedule_rows(rows, active_only=False)
        if not dry_run:
            p.write_text(json.dumps(new_rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary["files"][rel] = stats

    return summary


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Upgrade and validate Wave12C Above-the-Fold Bio-CTA captions")
    ap.add_argument("--apply", action="store_true", help="Write upgraded captions to local schedule & plan files")
    args = ap.parse_args()
    res = apply_upgrades(dry_run=not args.apply)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if args.apply:
        val = validate_all_active_schedules()
        print("VALIDATION:", json.dumps(val, indent=2, ensure_ascii=False))
        raise SystemExit(0 if val["ok"] else 1)
