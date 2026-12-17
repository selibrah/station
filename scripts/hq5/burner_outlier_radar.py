#!/usr/bin/env python3
"""burner_outlier_radar.py — Path A: Zero-Login Public Outlier Radar & HQ-2 Brief Translator.

$0.00 USD / 0 Flow credits. Zero Meta/FB/IG/TikTok authentication. Zero CAPTCHA bypass.
Fail-closed Zero-Click Attribution Lock: REJECTS linktw.in/*, linktwin.co/*, amazon.com/*, amzn.to/*.

Ingests & normalizes from:
  1. Local competitor corpus (ceo-visual-cinema/data/competitors_probe.json)
  2. Public YouTube via yt-dlp --flat-playlist --dump-json (bounded timeouts, graceful offline fallback)
     covering Mathis's 6 starter accounts, 5 exact search queries, and 4 cross-niche outlier lanes
  3. Human-ingested manual burner finds (scratch/burner_manual_ingested.json, if present)

Outputs:
  - scratch/hq5_outlier_radar_latest.json
  - plans/hq5_to_hq2_hook_briefs.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import (
    CROSS_NICHE_LANES,
    EN_FB_PAGES,
    ES_FB_PAGES,
    MATHIS_SEARCH_QUERIES,
    MATHIS_STARTER_ACCOUNTS,
    REPO_ROOT,
    ZeroClickAttributionViolation,
    assert_zero_click_safe_url,
    find_fda_medical_claims,
    find_gendered_viewer_vocatives,
    is_blocked_external_url,
    MAYA_RE,
    read_json,
)

ARCHETYPES: tuple[str, ...] = (
    "reaction_recipe",
    "store_walkthrough",
    "bad_better_best",
    "bystander_movie",
    "strange_symptom",
    "contrarian_callout",
)

CROSS_NICHE_PUBLIC_QUERIES: tuple[tuple[str, str], ...] = (
    ("supplements/recipes", "cinnamon apple cider vinegar gummy recipe test"),
    ("skincare", "I stopped buying expensive serums sugar face"),
    ("fitness", "how to beat the 3pm crash after lunch"),
    ("money_gossip", "cheap costco finds vs overpriced wellness"),
)

# Rootation-compliant Content Puzzle translation templates (0 FDA claims, 0 Maya, 0 gendered vocatives)
ARCHETYPE_PUZZLE_TEMPLATES: dict[str, dict[str, Any]] = {
    "reaction_recipe": {
        "render_type": "TYPE_A_NATIVE_SPEECH",
        "puzzle_dial": "reaction_to_routine_bridge",
        "pain_point": "morning_prep_friction_and_cravings",
        "hook_en": "I tested that viral cinnamon and apple cider vinegar morning drink for seven days — here is what actually stuck.",
        "hook_es": "Probé esa bebida viral de canela y vinagre por siete días y te digo qué sí funcionó en mi rutina.",
        "bridge_en": "Great ingredients, zero patience for vinegar shots every morning — two 0g-sugar Rootation berberine gummies before my main meal.",
        "bridge_es": "Buenos ingredientes, pero nadie aguanta tomar vinagre diario: dos gomitas Rootation sin azúcar con canela de Ceilán antes de comer.",
        "cta_en": "You can find it on Amazon by searching Rootation berberine gummies, or tap the link in my bio.",
        "cta_es": "Lo encuentras en Amazon buscando Rootation berberine gummies, o en el enlace de mi perfil.",
        "target_pages_es": ["sofia", "elena", "lupita"],
        "target_pages_en": ["grace", "denise"],
    },
    "store_walkthrough": {
        "render_type": "TYPE_B_PURE_BROLL",
        "puzzle_dial": "grocery_aisle_cart_swap",
        "pain_point": "overpriced_separate_bottles",
        "hook_en": "Everything I put back on the grocery shelf once I checked the added sugar label on the back.",
        "hook_es": "Todo lo que devolví al estante del súper cuando revisé la etiqueta de azúcar añadida atrás.",
        "bridge_en": "Instead of buying five separate bottles of cinnamon, ACV, milk thistle, and fiber, I keep one 0g-sugar red jar in my kitchen.",
        "bridge_es": "En vez de comprar cinco frascos separados de canela, vinagre, cardo mariano y fibra, tengo un solo frasco rojo con 0g de azúcar.",
        "cta_en": "You can find it on Amazon by searching Rootation berberine gummies, or tap the link in my bio.",
        "cta_es": "Lo encuentras en Amazon buscando Rootation berberine gummies, o en el enlace de mi perfil.",
        "target_pages_es": ["carlos", "hector", "sofia"],
        "target_pages_en": ["grace", "ray"],
    },
    "bad_better_best": {
        "render_type": "TYPE_B_PURE_BROLL",
        "puzzle_dial": "bad_better_best_ranking",
        "pain_point": "3pm_sweet_cravings",
        "hook_en": "BAD, BETTER, BEST for late-afternoon sweet cravings — option one is why people quit by Thursday.",
        "hook_es": "MALO, MEJOR, EXCELENTE para los antojos de dulce de la tarde — la primera opción es por la que todos fallan.",
        "bridge_en": "BAD: pastry at 3 PM. BETTER: black tea and a 10-minute walk. BEST: two 0g-sugar Rootation gummies before your biggest meal.",
        "bridge_es": "MALO: pan dulce a las 3 PM. MEJOR: té sin azúcar y caminar diez minutos. EXCELENTE: dos gomitas Rootation sin azúcar antes de tu comida fuerte.",
        "cta_en": "You can find it on Amazon by searching Rootation berberine gummies, or tap the link in my bio.",
        "cta_es": "Lo encuentras en Amazon buscando Rootation berberine gummies, o en el enlace de mi perfil.",
        "target_pages_es": ["sofia", "carlos", "hector"],
        "target_pages_en": ["denise", "ray"],
    },
    "bystander_movie": {
        "render_type": "TYPE_A_NATIVE_SPEECH",
        "puzzle_dial": "jealous_bystander_family_table",
        "pain_point": "holiday_dessert_table_temptation",
        "hook_en": "She walked past the dessert tray three times at dinner and didn't touch a single cookie — what changed?",
        "hook_es": "Pasó tres veces frente a la charola de galletas en la cena y no agarró ni una — ¿qué cambió en su rutina?",
        "bridge_en": "Calm answer: no extreme rules, just consistent meals and two 0g-sugar Rootation berberine gummies before dinner.",
        "bridge_es": "Respuesta tranquila: sin dietas extremas, solo comidas balanceadas y dos gomitas Rootation sin azúcar antes de cenar.",
        "cta_en": "You can find it on Amazon by searching Rootation berberine gummies, or tap the link in my bio.",
        "cta_es": "Lo encuentras en Amazon buscando Rootation berberine gummies, o en el enlace de mi perfil.",
        "target_pages_es": ["lupita", "elena", "sofia"],
        "target_pages_en": ["grace", "denise"],
    },
    "strange_symptom": {
        "render_type": "TYPE_A_NATIVE_SPEECH",
        "puzzle_dial": "post_lunch_slump_and_puffy_morning",
        "pain_point": "post_meal_heaviness_and_late_snacking",
        "hook_en": "If you need a nap twenty minutes after pasta lunch, look at your post-meal routine before buying another coffee.",
        "hook_es": "Si te da sueño veinte minutos después de almorzar pasta, revisa tu rutina antes de pedir otro café.",
        "bridge_en": "Pairing protein first, a short walk, and two 0g-sugar Rootation gummies with berberine and Ceylon cinnamon keeps the routine simple.",
        "bridge_es": "Priorizar proteína, caminar un poco y sumar dos gomitas Rootation con berberina, canela de Ceilán y 0g de azúcar simplifica la rutina.",
        "cta_en": "You can find it on Amazon by searching Rootation berberine gummies, or tap the link in my bio.",
        "cta_es": "Lo encuentras en Amazon buscando Rootation berberine gummies, o en el enlace de mi perfil.",
        "target_pages_es": ["elena", "sofia", "carlos"],
        "target_pages_en": ["grace", "denise"],
    },
    "contrarian_callout": {
        "render_type": "TYPE_A_NATIVE_SPEECH",
        "puzzle_dial": "stop_buying_sugary_gummies",
        "pain_point": "hidden_sugar_in_wellness_gummies",
        "hook_en": "Stop buying wellness gummies without flipping the jar around — most pack three grams of syrup per serving.",
        "hook_es": "Deja de comprar gomitas de bienestar sin voltear el frasco — muchas esconden jarabe y azúcar en cada porción.",
        "bridge_en": "Rootation keeps 0g sugar on the label with 500mg berberine HCL, Ceylon cinnamon, ACV, milk thistle, and inulin fiber.",
        "bridge_es": "Rootation mantiene 0g de azúcar en la etiqueta con berberina 500mg, canela de Ceilán, vinagre, cardo mariano y fibra de inulina.",
        "cta_en": "You can find it on Amazon by searching Rootation berberine gummies, or tap the link in my bio.",
        "cta_es": "Lo encuentras en Amazon buscando Rootation berberine gummies, o en el enlace de mi perfil.",
        "target_pages_es": ["hector", "carlos", "sofia"],
        "target_pages_en": ["ray", "grace"],
    },
}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def classify_hook_archetype(text: str, *, default: str = "reaction_recipe") -> str:
    low = (text or "").lower()
    if any(k in low for k in ("bad", "better", "best", "rank", "vs", "worse", "malo", "mejor", "score")):
        return "bad_better_best"
    if any(k in low for k in ("costco", "walmart", "whole foods", "sephora", "aisle", "store", "cart", "grocery", "súper", "carrito", "shelf")):
        return "store_walkthrough"
    if any(k in low for k in ("wife", "husband", "sister", "coworker", "table", "dinner", "cookie", "galleta", "party", "abuela", "bystander")):
        return "bystander_movie"
    if any(k in low for k in ("3pm", "3am", "sleepy", "nap", "bloated", "puffy", "crash", "skin", "neck", "fog", "symptom", "craving", "antojo")):
        return "strange_symptom"
    if any(k in low for k in ("stop buying", "worth the hype", "wrong", "scam", "overpriced", "don't buy", "secret", "nobody tells", "remedio", "libro")):
        return "contrarian_callout"
    if any(k in low for k in ("recipe", "tried", "viral", "high protein", "volume eating", "muffin", "egg", "drink", "review", "test")):
        return "reaction_recipe"
    return default


def infer_cross_niche_lane(text: str, explicit_lane: str = "") -> str:
    if explicit_lane in CROSS_NICHE_LANES:
        return explicit_lane
    low = (text or "").lower()
    if any(k in low for k in ("skin", "serum", "acne", "sephora", "beauty", "face", "aging")):
        return "skincare"
    if any(k in low for k in ("protein", "shred", "gym", "workout", "volume eating", "cardio", "fitness")):
        return "fitness"
    if any(k in low for k in ("$", "dollar", "cheap", "expensive", "spent", "bet", "costco", "receipt", "money")):
        return "money_gossip"
    return "supplements/recipes"


def _compute_outlier_metrics(
    *,
    views: int | None,
    likes: int | None,
    comments: int | None,
    baseline_views: float,
    age_days: float | None,
) -> dict[str, Any]:
    v = int(views or 0)
    lk = int(likes or 0)
    cm = int(comments or 0)
    effective_metric = float(v) if v > 0 else float(lk + 3 * cm)
    denom = max(100.0, float(baseline_views))
    ratio = round(effective_metric / denom, 3)
    if age_days is not None and age_days <= 30.0:
        recency_boost = 1.5
        is_recent_30d = True
    elif age_days is not None and age_days <= 60.0:
        recency_boost = 1.25
        is_recent_30d = False
    else:
        recency_boost = 1.0
        is_recent_30d = False
    outlier_score = round(min(100.0, max(5.0, ratio * recency_boost * 18.0)), 2)
    return {
        "metric_basis": "views" if v > 0 else "engagement_proxy_likes_3x_comments",
        "effective_metric": round(effective_metric, 2),
        "baseline_denominator": round(denom, 2),
        "views_to_baseline_ratio": ratio,
        "recency_boost": recency_boost,
        "is_recent_30d": is_recent_30d,
        "outlier_score": outlier_score,
    }


def load_local_competitors(repo_root: Path, now_ts: float) -> list[dict[str, Any]]:
    path = repo_root / "ceo-visual-cinema" / "data" / "competitors_probe.json"
    raw = read_json(path, [])
    if not isinstance(raw, list):
        return []
    proxies = [
        float(int((r.get("info") or {}).get("like_count") or 0) + 3 * int((r.get("info") or {}).get("comment_count") or 0))
        for r in raw
        if isinstance(r, dict) and isinstance(r.get("info"), dict) and ((r.get("info") or {}).get("like_count") or (r.get("info") or {}).get("comment_count"))
    ]
    baseline = statistics.median(proxies) if proxies else 25000.0
    candidates: list[dict[str, Any]] = []
    for idx, row in enumerate(raw):
        if not isinstance(row, dict):
            continue
        info = row.get("info") if isinstance(row.get("info"), dict) else {}
        title = str(info.get("title") or row.get("file") or f"competitor_{idx}").strip()
        desc = str(info.get("description") or "").strip()
        ts = info.get("timestamp")
        age_days = max(0.0, round((now_ts - float(ts)) / 86400.0, 1)) if ts else None
        combined_text = f"{title} {desc}"
        # Zero-Click lock: scrub/verify we never propagate blocked URLs even in text metadata
        if is_blocked_external_url(combined_text):
            continue
        metrics = _compute_outlier_metrics(
            views=info.get("view_count"),
            likes=info.get("like_count"),
            comments=info.get("comment_count"),
            baseline_views=baseline,
            age_days=age_days,
        )
        fda_hits = find_fda_medical_claims(combined_text)
        candidates.append(
            {
                "candidate_id": f"local_{Path(str(row.get('file') or idx)).stem}",
                "source": "local_competitors_probe",
                "platform": "instagram_local_archive",
                "creator": str(info.get("uploader") or Path(str(row.get("file") or "unknown")).stem),
                "title": title[:160],
                "hook_excerpt": (desc.splitlines()[0] if desc else title)[:160],
                "url": f"local://{row.get('file') or idx}",
                "views": info.get("view_count"),
                "likes": info.get("like_count"),
                "comments": info.get("comment_count"),
                "age_days": age_days,
                "duration_sec": row.get("dur"),
                "hook_archetype": classify_hook_archetype(combined_text),
                "niche_lane": infer_cross_niche_lane(combined_text),
                "fda_ftc_risk": "HIGH" if fda_hits else "LOW",
                "fda_flagged_terms": sorted(set(x.lower() for x in fda_hits)),
                **metrics,
            }
        )
    return candidates


def load_manual_burner_finds(repo_root: Path, now_ts: float) -> list[dict[str, Any]]:
    path = repo_root / "scratch" / "burner_manual_ingested.json"
    data = read_json(path, {})
    items = data.get("items") if isinstance(data, dict) else []
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, row in enumerate(items):
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        assert_zero_click_safe_url(url)
        text = f"{row.get('title', '')} {row.get('hook_text', '')} {row.get('notes', '')}"
        assert_zero_click_safe_url(text)
        followers = max(500, int(row.get("followers") or 10000))
        age_days = float(row["age_days"]) if row.get("age_days") is not None else None
        metrics = _compute_outlier_metrics(
            views=row.get("views"),
            likes=row.get("likes"),
            comments=row.get("comments"),
            baseline_views=float(followers),
            age_days=age_days,
        )
        fda_hits = find_fda_medical_claims(text)
        out.append(
            {
                "candidate_id": str(row.get("item_id") or f"manual_{idx}"),
                "source": "manual_burner_ingested",
                "platform": str(row.get("platform") or "manual_burner"),
                "creator": str(row.get("creator") or "burner_find"),
                "title": str(row.get("title") or row.get("hook_text") or url)[:160],
                "hook_excerpt": str(row.get("hook_text") or row.get("notes") or "")[:160],
                "url": url,
                "views": row.get("views"),
                "likes": row.get("likes"),
                "comments": row.get("comments"),
                "followers": row.get("followers"),
                "age_days": age_days,
                "hook_archetype": str(row.get("hook_archetype") or classify_hook_archetype(text)),
                "niche_lane": infer_cross_niche_lane(text, str(row.get("niche_lane") or "")),
                "fda_ftc_risk": "HIGH" if fda_hits else "LOW",
                "fda_flagged_terms": sorted(set(x.lower() for x in fda_hits)),
                **metrics,
            }
        )
    return out


def _run_ytdlp_flat_query(query_spec: str, *, timeout_sec: float = 4.0) -> list[dict[str, Any]]:
    """Run zero-login yt-dlp --flat-playlist --dump-json with strict timeout and graceful fallback."""
    ytdlp_bin = shutil.which("yt-dlp")
    if not ytdlp_bin:
        return []
    assert_zero_click_safe_url(query_spec)
    cmd = [
        ytdlp_bin,
        "--flat-playlist",
        "--dump-json",
        "--no-warnings",
        "--ignore-errors",
        "--socket-timeout",
        "3",
        query_spec,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except Exception:
        return []
    entries: list[dict[str, Any]] = []
    for line in (proc.stdout or "").splitlines():
        s = line.strip()
        if not s or not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                entries.append(obj)
        except Exception:
            continue
    return entries


def fetch_public_youtube_outliers(
    *,
    now_ts: float,
    max_total_sec: float = 18.0,
    per_query_timeout_sec: float = 3.5,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query public YouTube search/starter handles via yt-dlp --flat-playlist without login."""
    t0 = time.monotonic()
    queries_plan: list[tuple[str, str, str]] = []
    for q in MATHIS_SEARCH_QUERIES:
        queries_plan.append(("mathis_query", "supplements/recipes", f"ytsearch3:{q}"))
    for handle in MATHIS_STARTER_ACCOUNTS:
        queries_plan.append(("mathis_starter", "supplements/recipes", f"ytsearch2:{handle}"))
    for lane, q in CROSS_NICHE_PUBLIC_QUERIES:
        queries_plan.append(("cross_niche", lane, f"ytsearch2:{q}"))

    raw_rows: list[tuple[str, str, str, dict[str, Any]]] = []
    queries_executed = 0
    queries_with_hits = 0

    for kind, lane, spec in queries_plan:
        if time.monotonic() - t0 >= max_total_sec:
            break
        remaining = max(1.0, min(per_query_timeout_sec, max_total_sec - (time.monotonic() - t0)))
        hits = _run_ytdlp_flat_query(spec, timeout_sec=remaining)
        queries_executed += 1
        if hits:
            queries_with_hits += 1
            for h in hits:
                raw_rows.append((kind, lane, spec, h))

    view_vals = [float(r[3].get("view_count") or 0) for r in raw_rows if (r[3].get("view_count") or 0) > 0]
    baseline = statistics.median(view_vals) if view_vals else 25000.0

    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for idx, (kind, lane, spec, item) in enumerate(raw_rows):
        vid = str(item.get("id") or f"yt_{idx}")
        url = str(item.get("url") or item.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}")
        if not url.startswith("http"):
            url = f"https://www.youtube.com/watch?v={vid}"
        if is_blocked_external_url(url) or url in seen_urls:
            continue
        seen_urls.add(url)
        title = str(item.get("title") or "").strip()
        desc = str(item.get("description") or "").strip()
        if is_blocked_external_url(f"{title} {desc}"):
            continue
        upload_date = str(item.get("upload_date") or "").strip()
        age_days: float | None = None
        if len(upload_date) == 8 and upload_date.isdigit():
            try:
                parsed_d = dt.datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=dt.timezone.utc)
                age_days = max(0.0, round((now_ts - parsed_d.timestamp()) / 86400.0, 1))
            except Exception:
                age_days = None
        text = f"{title} {desc}"
        metrics = _compute_outlier_metrics(
            views=item.get("view_count"),
            likes=item.get("like_count"),
            comments=item.get("comment_count"),
            baseline_views=baseline,
            age_days=age_days,
        )
        fda_hits = find_fda_medical_claims(text)
        candidates.append(
            {
                "candidate_id": f"yt_{vid}",
                "source": f"youtube_public_{kind}",
                "platform": "youtube_public",
                "query_tag": spec,
                "creator": str(item.get("uploader") or item.get("channel") or "youtube_creator"),
                "title": title[:160],
                "hook_excerpt": title[:160],
                "url": url,
                "views": item.get("view_count"),
                "likes": item.get("like_count"),
                "comments": item.get("comment_count"),
                "age_days": age_days,
                "duration_sec": item.get("duration"),
                "hook_archetype": classify_hook_archetype(text),
                "niche_lane": infer_cross_niche_lane(text, lane),
                "fda_ftc_risk": "HIGH" if fda_hits else "LOW",
                "fda_flagged_terms": sorted(set(x.lower() for x in fda_hits)),
                **metrics,
            }
        )

    meta = {
        "live_ytdlp_available": shutil.which("yt-dlp") is not None,
        "queries_planned": len(queries_plan),
        "queries_executed": queries_executed,
        "queries_with_hits": queries_with_hits,
        "elapsed_sec": round(time.monotonic() - t0, 2),
    }
    return candidates, meta


def translate_outliers_to_hq2_briefs(candidates: list[dict[str, Any]], *, max_briefs: int = 8) -> list[dict[str, Any]]:
    """Translate top outliers into Rootation-safe ES & EN Content Puzzle hook briefs (0 FDA, 0 Maya)."""
    ordered = sorted(candidates, key=lambda c: (-float(c.get("outlier_score") or 0.0), str(c.get("candidate_id") or "")))
    chosen_by_archetype: dict[str, dict[str, Any]] = {}
    for cand in ordered:
        arch = str(cand.get("hook_archetype") or "reaction_recipe")
        if arch not in chosen_by_archetype:
            chosen_by_archetype[arch] = cand

    # Ensure every core archetype gets represented for balanced HQ-2 puzzle testing
    briefs: list[dict[str, Any]] = []
    for idx, arch in enumerate(ARCHETYPES, start=1):
        src = chosen_by_archetype.get(arch) or (ordered[0] if ordered else None)
        tpl = ARCHETYPE_PUZZLE_TEMPLATES[arch]
        hook_en = tpl["hook_en"]
        hook_es = tpl["hook_es"]
        bridge_en = tpl["bridge_en"]
        bridge_es = tpl["bridge_es"]
        cta_en = tpl["cta_en"]
        cta_es = tpl["cta_es"]

        full_blob = " ".join([hook_en, hook_es, bridge_en, bridge_es, cta_en, cta_es])
        assert not MAYA_RE.search(full_blob), "Zero-Maya Lock violation in generated brief"
        assert not find_fda_medical_claims(full_blob), f"FDA claim leak in generated brief: {find_fda_medical_claims(full_blob)}"
        assert not find_gendered_viewer_vocatives(hook_es + " " + bridge_es + " " + cta_es), "Gendered vocative leak"
        assert not is_blocked_external_url(full_blob), "Blocked URL leak in brief"

        target_es = [p for p in tpl["target_pages_es"] if p in ES_FB_PAGES]
        target_en = [p for p in tpl["target_pages_en"] if p in EN_FB_PAGES]
        briefs.append(
            {
                "brief_id": f"HQ5-BRIEF-{idx:02d}-{arch.upper()}",
                "source_candidate_id": src.get("candidate_id") if src else f"archetype_seed_{arch}",
                "source_platform": src.get("platform") if src else "coach_playbook_seed",
                "source_outlier_score": src.get("outlier_score") if src else 50.0,
                "source_fda_risk_stripped": (src.get("fda_ftc_risk") == "HIGH") if src else False,
                "hook_archetype": arch,
                "niche_lane": src.get("niche_lane") if src else "supplements/recipes",
                "render_type": tpl["render_type"],
                "content_puzzle_dial": tpl["puzzle_dial"],
                "pain_point": tpl["pain_point"],
                "cta_funnel": "BIO_150_PCT",
                "jar_visibility_min_sec": 10,
                "require_ai_label": True,
                "hook_en": hook_en,
                "hook_es": hook_es,
                "product_bridge_en": bridge_en,
                "product_bridge_es": bridge_es,
                "cta_en": cta_en,
                "cta_es": cta_es,
                "target_pages_es": target_es,
                "target_pages_en": target_en,
                "compliance_verified": {
                    "zero_fda_claims": True,
                    "zero_maya": True,
                    "zero_gendered_vocatives_es": True,
                    "zero_click_urls_safe": True,
                    "zero_1to1_copy": True,
                },
            }
        )
        if len(briefs) >= max_briefs:
            break
    return briefs


def run_radar(
    repo_root: Path = REPO_ROOT,
    *,
    live: bool = False,
    fixture_candidates: list[dict[str, Any]] | None = None,
    max_live_sec: float = 18.0,
    write_outputs: bool = True,
) -> dict[str, Any]:
    now_ts = time.time()
    local_cands = load_local_competitors(repo_root, now_ts)
    manual_cands = load_manual_burner_finds(repo_root, now_ts)

    yt_cands: list[dict[str, Any]] = []
    yt_meta: dict[str, Any] = {"live_ytdlp_available": shutil.which("yt-dlp") is not None, "queries_executed": 0, "queries_with_hits": 0}
    if live:
        yt_cands, yt_meta = fetch_public_youtube_outliers(now_ts=now_ts, max_total_sec=max_live_sec)

    extra_cands: list[dict[str, Any]] = []
    for idx, row in enumerate(fixture_candidates or []):
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "")
        assert_zero_click_safe_url(url)
        text = f"{row.get('title', '')} {row.get('description', '')}"
        assert_zero_click_safe_url(text)
        m = _compute_outlier_metrics(
            views=row.get("views"),
            likes=row.get("likes"),
            comments=row.get("comments"),
            baseline_views=float(row.get("baseline_views") or 20000.0),
            age_days=row.get("age_days"),
        )
        fda_hits = find_fda_medical_claims(text)
        extra_cands.append(
            {
                "candidate_id": str(row.get("candidate_id") or f"fixture_{idx}"),
                "source": str(row.get("source") or "fixture"),
                "platform": str(row.get("platform") or "public_fixture"),
                "creator": str(row.get("creator") or "creator"),
                "title": str(row.get("title") or "")[:160],
                "hook_excerpt": str(row.get("hook_excerpt") or row.get("title") or "")[:160],
                "url": url,
                "views": row.get("views"),
                "likes": row.get("likes"),
                "comments": row.get("comments"),
                "age_days": row.get("age_days"),
                "hook_archetype": str(row.get("hook_archetype") or classify_hook_archetype(text)),
                "niche_lane": infer_cross_niche_lane(text, str(row.get("niche_lane") or "")),
                "fda_ftc_risk": "HIGH" if fda_hits else "LOW",
                "fda_flagged_terms": sorted(set(x.lower() for x in fda_hits)),
                **m,
            }
        )

    all_cands = local_cands + manual_cands + yt_cands + extra_cands
    for c in all_cands:
        assert_zero_click_safe_url(str(c.get("url") or ""))
    all_cands.sort(key=lambda c: (-float(c.get("outlier_score") or 0.0), str(c.get("candidate_id") or "")))

    briefs = translate_outliers_to_hq2_briefs(all_cands)

    sources_used = sorted({str(c.get("source") or "") for c in all_cands if c.get("source")})
    archetypes_found = sorted({str(c.get("hook_archetype") or "") for c in all_cands if c.get("hook_archetype")})
    lanes_found = sorted({str(c.get("niche_lane") or "") for c in all_cands if c.get("niche_lane")})

    radar_payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": _utc_now_iso(),
        "mode": "live_public_zero_login" if live else "offline_local_snapshot",
        "spend_usd": 0.0,
        "flow_credits_spent": 0,
        "zero_click_lock_verified": True,
        "zero_login_automation_verified": True,
        "mathis_starter_accounts": list(MATHIS_STARTER_ACCOUNTS),
        "mathis_search_queries": list(MATHIS_SEARCH_QUERIES),
        "cross_niche_lanes_configured": list(CROSS_NICHE_LANES),
        "yt_public_probe": yt_meta,
        "summary": {
            "total_candidates": len(all_cands),
            "local_competitor_count": len(local_cands),
            "manual_burner_count": len(manual_cands),
            "youtube_public_count": len(yt_cands),
            "fixture_count": len(extra_cands),
            "sources_used": sources_used,
            "distinct_archetypes": archetypes_found,
            "distinct_niche_lanes": lanes_found,
            "fda_high_risk_flagged_count": sum(1 for c in all_cands if c.get("fda_ftc_risk") == "HIGH"),
            "hq5_to_hq2_briefs_count": len(briefs),
        },
        "top_outliers": all_cands[:15],
        "candidates": all_cands,
    }

    briefs_payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": _utc_now_iso(),
        "producer": "hq5_intelligence/burner_outlier_radar.py",
        "consumer": "hq2_creative",
        "spend_usd": 0.0,
        "zero_click_lock_verified": True,
        "zero_maya_verified": True,
        "zero_fda_claims_verified": True,
        "briefs_count": len(briefs),
        "briefs": briefs,
    }

    if write_outputs:
        radar_path = repo_root / "scratch" / "hq5_outlier_radar_latest.json"
        radar_path.parent.mkdir(parents=True, exist_ok=True)
        radar_path.write_text(json.dumps(radar_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        briefs_path = repo_root / "plans" / "hq5_to_hq2_hook_briefs.json"
        briefs_path.parent.mkdir(parents=True, exist_ok=True)
        briefs_path.write_text(json.dumps(briefs_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {"radar": radar_payload, "briefs": briefs_payload}


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Path A Zero-Login Public Outlier Radar")
    ap.add_argument("--live", action="store_true", help="Query public YouTube via zero-login yt-dlp (<=20s bounded)")
    ap.add_argument("--offline", action="store_true", help="Skip live yt-dlp queries; use local + manual snapshots only")
    ap.add_argument("--max-live-sec", type=float, default=18.0, help="Hard wall-clock budget for live public yt-dlp queries")
    ap.add_argument("--dry-run", action="store_true", help="Compute without writing scratch/ or plans/ files")
    args = ap.parse_args()

    use_live = args.live or (not args.offline)
    res = run_radar(live=use_live, max_live_sec=min(25.0, max(2.0, args.max_live_sec)), write_outputs=not args.dry_run)
    s = res["radar"]["summary"]
    print(
        f"HQ5_RADAR_OK mode={res['radar']['mode']} total={s['total_candidates']} "
        f"(local={s['local_competitor_count']}, yt={s['youtube_public_count']}, manual={s['manual_burner_count']}) "
        f"archetypes={len(s['distinct_archetypes'])} briefs={s['hq5_to_hq2_briefs_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
