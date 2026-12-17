#!/usr/bin/env python3
"""gate_schwartz_awareness.py — Tier-0 Schwartz Awareness Bridge, Copy Compliance & LinkTwin Title Gate (18%)."""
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
    EN_FB_PAGES,
    ES_FB_PAGES,
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    load_linktwin_slug_map,
    read_json,
)

MAX_BIO_CHARS = 150
MAYA_RE = re.compile(r"\bmaya\b", re.I)
MEDICAL_CLAIM_RE = re.compile(
    r"\b(cura(?:r|s|n)?|sana(?:r|s|n)?|medicamento|medicina|tratamiento(?:\s+m[eé]dico)?|diagn[oó]stico|"
    r"diabetes|diabetis|diavetes|prediabetes|diab[eé]tic[oa]s?|insulina|metformina|metformin|ozempic|"
    r"mounjaro|wegovy|warfarin|blood\s+thinner|tiroides|enfermedad|presi[oó]n\s+(?:arterial|alta)|"
    r"hipertensi[oó]n|colesterol|glucosa|glucemia|glicemia|az[uú]car\s+en\s+la\s+sangre|blood\s+sugar|"
    r"h[ií]gado\s+graso|remedio|adelgazar|bajar\s+de\s+peso|perder\s+peso|weight\s+loss|lose\s+weight|"
    r"fat\s+loss|reseta|receta\s+m[eé]dica|cure|cures|treat\s+diabetes|replaces\s+medicine)\b",
    re.I,
)
BANNED_CTA_RE = re.compile(
    r"(comenta\s+[«\"']?(?:precio|link|rutina|info|detalles|quiero)|comment\s+[«\"']?(?:link|price|info)|"
    r"te\s+mando\s+el\s+(?:enlace|link)|dm\s+me(?:\s+for)?|m[aá]ndame\s+mensaje|manda\s+mensaje)",
    re.I,
)
URL_IN_BIO_RE = re.compile(r"(https?://|www\.|linktw\.in|linktwin\.co|amzn\.to|bit\.ly)", re.I)
GENDERED_VOCATIVE_RE = re.compile(
    r"(?:^|[\s,¡!¿?*\"'])(?:amig[oa]|compa|mij[oa]|coraz[oó]n|mi\s+vida|hij[oa]|reina|guap[oa]|campe[oó]n|caballero)(?=[\s,!.?*\"']|$)",
    re.I,
)
GENERIC_TITLES = frozenset({"", "amazon.com", "amazon", "untitled", "none"})


def _check_bio_awareness_bridge(page_key: str, entry: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    bio = str(entry.get("upgraded_bio_text") or "").strip()
    lang = str(entry.get("language") or "").strip().lower()
    if not bio:
        return ["missing_upgraded_bio_text"]

    low = bio.lower()
    if MAYA_RE.search(bio):
        issues.append("maya_persona_leak")
    if len(bio) > MAX_BIO_CHARS:
        issues.append(f"bio_exceeds_{MAX_BIO_CHARS}_chars({len(bio)})")
    if MEDICAL_CLAIM_RE.search(bio):
        issues.append("medical_or_weight_loss_claim")
    if BANNED_CTA_RE.search(bio):
        issues.append("banned_dm_bait_cta")
    if URL_IN_BIO_RE.search(bio):
        issues.append("raw_url_inside_bio_text")
    if GENDERED_VOCATIVE_RE.search(bio):
        issues.append("gendered_vocative")

    has_product_cue = any(k in low for k in ("gomita", "gumm", "0g", "zero-sugar", "zero sugar", "sin azúcar", "frasco", "jar"))
    has_amazon_cue = "amazon" in low
    if not has_product_cue:
        issues.append("missing_explicit_mechanism_or_product_cue")
    if not has_amazon_cue:
        issues.append("missing_amazon_destination_cue")

    if page_key in ES_FB_PAGES:
        if lang != "es_us":
            issues.append(f"language_mismatch_expected_es_us_got_{lang}")
        if not any(w in low for w in ("gomitas", "azúcar", "frasco", "ee. uu.", "cena", "comer")):
            issues.append("es_language_parity_missing")
    elif page_key in EN_FB_PAGES:
        if lang != "en_us":
            issues.append(f"language_mismatch_expected_en_us_got_{lang}")
        if not any(w in low for w in ("gummies", "sugar", "jar", "amazon us", "dinner")):
            issues.append("en_language_parity_missing")

    return issues


def _has_clean_linktwin_title(rec: dict[str, Any]) -> tuple[bool, str]:
    custom_title = str(rec.get("custom_title") or "").strip()
    title = str(rec.get("title") or "").strip()
    effective = custom_title or title
    low = effective.lower()
    if low in GENERIC_TITLES:
        return False, f"generic_or_empty_title({effective!r})"
    if "advanced options" in low or low.startswith("settings"):
        return False, f"broken_settings_og_title({effective!r})"
    return True, effective


def evaluate_schwartz_awareness(
    repo_root: Path = REPO_ROOT,
    *,
    upgrades: dict[str, Any] | None = None,
    linktwin_slugs: dict[str, dict[str, Any]] | None = None,
    roster_pages: list[str] | None = None,
) -> dict[str, Any]:
    up = upgrades if upgrades is not None else read_json(repo_root / "plans" / "m43d_ready_cta_upgrades.json", {})
    fb_pages = up.get("fb_pages") or {}
    lt_map = linktwin_slugs if linktwin_slugs is not None else load_linktwin_slug_map(repo_root)

    if roster_pages is None:
        discovered: list[str] = []
        for ph in ("phone1", "phone2", "phone4"):
            reg = read_json(
                repo_root / "fleet-performance-viewer" / "data" / "duckdb_sync" / ph / "station-node-control" / "data" / "pages_registry.json",
                [],
            )
            rows = reg if isinstance(reg, list) else (reg.get("pages") or [])
            for row in rows:
                pk = str(row.get("page_key") or "").strip().lower()
                if pk:
                    discovered.append(pk)
        apps_reg = read_json(repo_root / "apps" / "node-control" / "data" / "pages_registry.json", [])
        apps_rows = apps_reg if isinstance(apps_reg, list) else (apps_reg.get("pages") or [])
        for row in apps_rows:
            pk = str(row.get("page_key") or "").strip().lower()
            if pk:
                discovered.append(pk)
        roster_pages = sorted(set(discovered))

    maya_detected = ("maya" in fb_pages) or ("maya" in roster_pages) or any(
        MAYA_RE.search(str((fb_pages.get(pk) or {}).get("upgraded_bio_text") or "")) for pk in fb_pages
    )

    failing_items: list[dict[str, Any]] = []
    if maya_detected:
        failing_items.append(
            {
                "code": "MAYA_PERSONA_CONTAMINATION",
                "severity": "CRITICAL",
                "detail": "Retired MAYA persona detected in active roster or m43d Bio copy (MUST be 0 Maya).",
                "owner": "Schwartz",
            }
        )

    missing_pages = [pk for pk in ACTIVE_FB_PAGES if pk not in fb_pages]
    for pk in missing_pages:
        failing_items.append(
            {
                "code": "MISSING_M43D_PAGE",
                "severity": "CRITICAL",
                "page_key": pk,
                "detail": f"Active FB page {pk!r} missing from m43d_ready_cta_upgrades.json.",
                "owner": "Schwartz",
            }
        )

    bio_passed = 0
    bio_details: dict[str, Any] = {}
    for pk in ACTIVE_FB_PAGES:
        entry = fb_pages.get(pk) or {}
        issues = _check_bio_awareness_bridge(pk, entry) if entry else ["missing_page"]
        if not issues:
            bio_passed += 1
        else:
            failing_items.append(
                {
                    "code": "BIO_AWARENESS_DEFECT",
                    "severity": "HIGH",
                    "page_key": pk,
                    "detail": f"{pk} Bio failed awareness/compliance checks: {', '.join(issues)}.",
                    "owner": "Schwartz",
                }
            )
        bio_details[pk] = {"ok": len(issues) == 0, "char_count": len(str(entry.get("upgraded_bio_text") or "").strip()), "issues": issues}

    lt_checked = 0
    lt_clean = 0
    lt_title_details: dict[str, Any] = {}
    for pk in ACTIVE_FB_PAGES:
        entry = fb_pages.get(pk) or {}
        for kind in ("bio_slug", "dm_slug"):
            slug = str(entry.get(kind) or "").strip().lower()
            if not slug:
                continue
            lt_checked += 1
            rec = lt_map.get(slug)
            if not rec:
                failing_items.append(
                    {
                        "code": "MISSING_LINKTWIN_SNAPSHOT",
                        "severity": "MEDIUM",
                        "page_key": pk,
                        "slug": slug,
                        "detail": f"No local LinkTwin cache found for {pk} {kind}={slug}.",
                        "owner": "Schwartz",
                    }
                )
                lt_title_details[slug] = {"ok": False, "reason": "missing_snapshot"}
                continue
            ok_t, title_info = _has_clean_linktwin_title(rec)
            lt_title_details[slug] = {"ok": ok_t, "title": title_info}
            if ok_t:
                lt_clean += 1
            else:
                failing_items.append(
                    {
                        "code": "GENERIC_OR_BROKEN_LINKTWIN_TITLE",
                        "severity": "HIGH",
                        "page_key": pk,
                        "slug": slug,
                        "detail": f"{pk} ({slug}) has non-compliant LinkTwin title: {title_info}.",
                        "owner": "Schwartz",
                    }
                )

    roster_score = 15.0 if (not maya_detected and not missing_pages) else 0.0
    bio_score = 55.0 * (bio_passed / len(ACTIVE_FB_PAGES))
    lt_score = 30.0 * (lt_clean / lt_checked) if lt_checked > 0 else 0.0
    score = 0.0 if maya_detected else clamp_score(roster_score + bio_score + lt_score)

    status = "FAIL" if (maya_detected or score < 60.0) else ("PASS" if score >= 95.0 else "WARN")

    return build_gate_result(
        agent="Schwartz",
        gate_id="gate_schwartz_awareness",
        weight=GATE_WEIGHTS["Schwartz"],
        score=score,
        status=status,
        veto=maya_detected,
        checks={
            "zero_maya_confirmed": not maya_detected,
            "all_9_active_pages_present": len(missing_pages) == 0,
            "bios_awareness_compliant_9_of_9": bio_passed == len(ACTIVE_FB_PAGES),
            "linktwin_titles_clean": lt_checked > 0 and lt_clean == lt_checked,
        },
        failing_items=failing_items,
        metrics={
            "bios_compliant_count": bio_passed,
            "bios_total": len(ACTIVE_FB_PAGES),
            "linktwin_titles_clean_count": lt_clean,
            "linktwin_titles_checked": lt_checked,
            "maya_detected": maya_detected,
            "bio_details": bio_details,
            "linktwin_title_details": lt_title_details,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Schwartz Awareness & Copy Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_schwartz_awareness()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(f"Schwartz Gate: {res['score']}/100 ({res['status']}) | bios={m['bios_compliant_count']}/9 lt={m['linktwin_titles_clean_count']}/{m['linktwin_titles_checked']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
