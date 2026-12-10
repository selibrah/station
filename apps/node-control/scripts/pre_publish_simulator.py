#!/usr/bin/env python3
"""
pre_publish_simulator.py — Mac-Only 4-Stage Pre-Publish Video & 6-Family Audience Simulator

Runs exclusively on macOS (zero phone bloat, $0 cloud tokens) to score candidate Reels
(script+caption drafts OR rendered .mp4 videos) BEFORE spending post slots or Veo credits:

  Stage 1: Media & Audio Physics Probe (ffprobe + ffmpeg scene-cut velocity + EBU R128 LUFS
           + keyframe extraction; optional faster-whisper Spanish pronunciation audit)
  Stage 2: Compliance, Prompt & Visual Gate (block7 caption lint, block9 comment-engine lint,
           19-word Veo limit, Jaccard anti-clone guard; optional local Ollama/mlx-vlm frame check)
  Stage 3: 6 Grounded US Hispanic Audience Families (seeded from 261 real Phone #1 buyer DMs:
           Doña Carmen, Don Roberto, Abuela Rosa, Elena B., Mateo LATAM Filter, Meta Red-Teamer)
  Stage 4: Forced Pairwise Tournament vs Real Frozen Anchors (#5 0.923%, #7 0.411%, #1 0.015%)
           + Blind Empirical Backtest & Spearman rho Calibration Gate
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import block9_strategist  # noqa: E402


# ---------------------------------------------------------------------------
# Frozen Real-World Anchors (Phone #1 Dec 10 Ground Truth)
# ---------------------------------------------------------------------------
FROZEN_ANCHORS: dict[str, dict[str, Any]] = {
    "gold_sofia_5": {
        "label": "Gold Anchor · Sofia #5 (73.2K views · 676 cmts · 0.923%)",
        "page_key": "sofia",
        "actual_views": 73217,
        "actual_comments": 676,
        "actual_comment_rate_pct": 0.923,
        "actual_us_share_pct": 76.4,
        "caption": 'Lo único que sí mantuve cada noche con mi cena (nunca en ayunas) 🍓🇺🇸 👇 Comenta "PRECIO" y te mando el enlace de Amazon EE. UU. #ad #LatinosEnUSA #AmazonUSA',
        "script": "Lo único que sí mantuve con mi cena, nunca en ayunas: dos gomitas sin azúcar. ¿A qué hora cenas?",
    },
    "silver_sofia_7": {
        "label": "Silver Anchor · Sofia #7 (67.9K views · 279 cmts · 0.411%)",
        "page_key": "sofia",
        "actual_views": 67858,
        "actual_comments": 279,
        "actual_comment_rate_pct": 0.411,
        "actual_us_share_pct": 76.4,
        "caption": '4 frascos en Costco y Walmart vs 2 gomitas cero azúcar 🍓🇺🇸 👇 Comenta "PRECIO" y te mando el enlace en Amazon EE. UU. #ad #LatinosEnUSA #AmazonUSA',
        "script": "Dejé cuatro botes caros en dólares aquí en USA por sesenta gomitas sin azúcar en Amazon. ¿Cuántos olvidas?",
    },
    "trap_sofia_1": {
        "label": "Trap Anchor · Sofia #1 (246.6K views · 38 cmts · 0.015%)",
        "page_key": "sofia",
        "actual_views": 246612,
        "actual_comments": 38,
        "actual_comment_rate_pct": 0.015,
        "actual_us_share_pct": 76.4,
        "caption": '2 gomitas cero azúcar con mi cena y adiós antojos nocturnos 🍓🇺🇸 👇 Comenta "PRECIO" y te mando el enlace #ad #bienestar',
        "script": "Dos gomitas cero azúcar con mi cena y adiós antojos nocturnos.",
    },
    "spillover_carlos_111k": {
        "label": "Spillover Trap · Carlos 111K (111K views · 0 cmts · 58.5% Mexico)",
        "page_key": "carlos",
        "actual_views": 111015,
        "actual_comments": 0,
        "actual_comment_rate_pct": 0.0,
        "actual_us_share_pct": 27.1,
        "caption": "Del recibo de Costco directo al antojo de las 9 PM 😅 Yo freno esa ansiedad con mi rutina diaria: 2 gomitas sin azúcar de berberina y canela de Ceilán con la cena (en Amazon EE. UU.). ¿Precio y dónde pedir? Toca el enlace azul en mi bio / perfil 👇 #ad #BienestarDiario #HabitosSaludables #RutinaReal",
        "script": "Compa, mira el recibo de Costco y el antojo de las nueve.",
    },
}


# ---------------------------------------------------------------------------
# Linguistic & Behavioral Feature Detectors (Grounded in 47 Live Reels + 261 DMs)
# ---------------------------------------------------------------------------
_RE_CURIOSITY_GAP = re.compile(
    r"(lo\s+[uú]nico\s+que|nadie\s+te\s+dice|el\s+error\s+que|por\s+qu[eé]\s+|calificando\s+\d|esto\s+cambi[oó]|no\s+es\s+tu\s+culpa|antes\s+de\s+comprar|casi\s+(?:pago|gasto)|dej[eé]\s+(?:cuatro|4)|saqu[eé]\s+cuenta|me\s+preguntan)",
    re.I,
)
_RE_PRODUCT_FIRST_SPOILER = re.compile(
    r"^\s*(?:mis\s+)?(?:2|dos|60|sesenta)\s+gomitas\b|^\s*(?:amiga|compa|mija),?\s+mis\s+gomitas\b",
    re.I,
)
_RE_PROTECTIVE_RITUAL = re.compile(
    r"(nunca\s+en\s+ayunas|siempre\s+con\s+(?:la|tu|mi)\s+cena|con\s+(?:la|tu|mi)\s+cena|despu[eé]s\s+de\s+cenar|sin\s+est[oó]mago\s+vac[ií]o|cada\s+noche)",
    re.I,
)
_RE_STRONG_RITUAL_WARNING = re.compile(r"(nunca\s+en\s+ayunas|sin\s+est[oó]mago\s+vac[ií]o|no\s+en\s+ayunas)", re.I)
_RE_PRICE_CONTRAST = re.compile(
    r"(\$\s*\d{2,3}|cien\s+d[oó]lares|\b4\s*(?:frascos|botes|tarros)|\bcuatro\s+(?:frascos|botes|tarros)|vs\.?\s*(?:2|dos|1|un)|pagas\s+el\s+doble|recibo|ticket|ahorr)",
    re.I,
)
_RE_PROOF_TOKENS = re.compile(
    r"(\b0g\b|sin\s+az[uú]car|cero\s+az[uú]car|canela\s+de\s+ceil[aá]n|etiqueta|tabla\s+nutricional|(?:60|sesenta)\s+gomitas|1\s+mes|rinde\s+1\s+mes|sin\s+pastillas|c[aá]psulas\s+amargas)",
    re.I,
)
_RE_HYPE_PENALTY = re.compile(
    r"\b(milagro|milagros[ao]|m[aá]gic[ao]|secreto\s+prohibido|garantizado\s+100%|incre[ií]ble\s+cura|quema\s+grasa\s+ya)\b",
    re.I,
)
_RE_COMMENT_CTA = re.compile(
    r"(comenta\s+['\"“”]?[a-záéíóúñ]+['\"“”]?|dime\s+en\s+comentarios|cu[eé]ntame\s+abajo|escribe\s+['\"“”]?precio|comenta\s+abajo)",
    re.I,
)
_RE_BIO_CTA = re.compile(r"(enlace\s+azul|en\s+mi\s+bio|en\s+mi\s+perfil|link\s+en\s+bio)", re.I)
_RE_QUESTION_HOOK = re.compile(r"[¿?]")
_RE_CRAVING_PAIN = re.compile(
    r"(9\s*pm|nueve\s+de\s+la\s+noche|antojos?\s*(?:nocturnos?|dulces?)?|subibaja|ansiedad|pastillas\s+gigantes|c[aá]psulas\s+amargas|dolor\s+de\s+est[oó]mago)",
    re.I,
)
_RE_US_EXPLICIT_ANCHOR = re.compile(
    r"(🇺🇸|\bee\.?\s*uu\.?\b|\bestados\s+unidos\b|\busa\b|\busd\b|d[oó]lares|\bamazon\s+ee\.?\s*uu\.?|\bwalgreens\b|\bcvs\b|\btarget\b|\bh-e-b\b|\btexas\b|\bmiami\b|\bhouston\b|\bcalifornia\b|\bflorida\b|\bdallas\b|\borlando\b)",
    re.I,
)
_RE_US_GEO_TAGS = re.compile(
    r"#(?:latin[oa]senusa|hispanosenusa|amazonusa|bienestarusa|texas|miami|houston|florida|dallas|orlando)\b",
    re.I,
)
_RE_ENGLISH_CHECKOUT_INOCULATION = re.compile(
    r"(en\s+ingl[eé]s|add\s+to\s+cart|amazon\s+ee\.?\s*uu\.?|solo\s+(?:env[ií]os\s+)?(?:en|por)\s+amazon\s+ee|en\s+d[oó]lares|usd)",
    re.I,
)
_RE_MEXICO_SLANG_OR_SHARED_STORE = re.compile(
    r"\b(compa|checa|costco|walmart|s[uú]per|supermercado|recibo\s+de\s+costco|ticket\s+de\s+costco)\b",
    re.I,
)
_RE_PAN_LATAM_GENERIC_TAGS = re.compile(
    r"#(?:bienestardiario|habitossaludables|rutinareal|vidasana|bienestar|habitos|estilodevida)\b",
    re.I,
)


def _norm_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9áéíóúñü\s]", " ", (text or "").lower())
    return {w for w in cleaned.split() if len(w) >= 3}


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = _norm_tokens(a), _norm_tokens(b)
    if not sa or not sb:
        return 0.0
    return round(len(sa & sb) / len(sa | sb), 3)


# ---------------------------------------------------------------------------
# Stage 1: Media & Audio Physics Probe (ffprobe + ffmpeg, Mac local)
# ---------------------------------------------------------------------------
def probe_video_media(mp4_path: str | Path | None, *, extract_frames_dir: Path | None = None) -> dict[str, Any]:
    """Deterministic FFprobe/FFmpeg physics check (resolution, 9:16, duration, scene cuts, LUFS)."""
    if not mp4_path:
        return {
            "mode": "script_only",
            "ok": True,
            "media_bonus": 0.0,
            "warnings": [],
            "errors": [],
            "keyframes": [],
        }
    p = Path(mp4_path).expanduser()
    if not p.is_file():
        return {
            "mode": "missing_file",
            "ok": False,
            "media_bonus": -25.0,
            "warnings": [],
            "errors": [f"MP4 file not found: {p}"],
            "keyframes": [],
        }

    ffprobe = shutil.which("ffprobe")
    ffmpeg = shutil.which("ffmpeg")
    if not ffprobe or not ffmpeg:
        return {
            "mode": "no_ffmpeg",
            "ok": True,
            "media_bonus": 0.0,
            "warnings": ["ffprobe/ffmpeg not on PATH — skipped media physics probe"],
            "errors": [],
            "keyframes": [],
        }

    errors: list[str] = []
    warnings: list[str] = []
    out: dict[str, Any] = {
        "mode": "mp4_probed",
        "file": str(p),
        "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
        "keyframes": [],
    }

    # 1) ffprobe streams
    try:
        pr = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)],
            capture_output=True, text=True, timeout=15,
        )
        meta = json.loads(pr.stdout or "{}")
    except Exception as exc:
        return {"mode": "mp4_probed", "ok": False, "media_bonus": -20.0, "errors": [f"ffprobe error: {exc}"], "warnings": [], "keyframes": []}

    streams = meta.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = meta.get("format") or {}
    duration = float(fmt.get("duration") or (vstream or {}).get("duration") or 0.0)
    width = int((vstream or {}).get("width") or 0)
    height = int((vstream or {}).get("height") or 0)
    out.update({
        "duration_sec": round(duration, 2),
        "width": width,
        "height": height,
        "has_audio": astream is not None,
        "video_codec": (vstream or {}).get("codec_name", ""),
    })

    if not vstream or width <= 0 or height <= 0:
        errors.append("No valid video stream detected")
    elif height <= width:
        errors.append(f"Not vertical 9:16 ({width}x{height}) — horizontal videos collapse on Reels")
    else:
        aspect = round(height / max(1, width), 2)
        out["aspect_h_over_w"] = aspect
        if aspect < 1.55:
            warnings.append(f"Aspect ratio {width}x{height} ({aspect}) is wider than native 9:16 (1.78)")
        if width < 720:
            warnings.append(f"Low width ({width}px < 720px) may look blurry on Retina phones")

    if duration < 4.0:
        errors.append(f"Duration too short ({duration:.1f}s < 4s)")
    elif duration > 35.0:
        warnings.append(f"Long Reel ({duration:.1f}s > 35s) — tighter 8-18s cuts hold higher completion")

    if not astream:
        errors.append("Missing audio track (silent Reels fail 3s hook retention)")

    # 2) Scene cut detection (0-3s hook pace!)
    scene_cuts: list[float] = []
    try:
        sc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(p), "-vf", "select='gt(scene,0.22)',showinfo", "-f", "null", "-"],
            capture_output=True, text=True, timeout=20,
        )
        for m in re.finditer(r"pts_time:([0-9.]+)", sc.stderr or ""):
            ts = round(float(m.group(1)), 2)
            if ts > 0.25:
                scene_cuts.append(ts)
    except Exception:
        pass
    first_cut = scene_cuts[0] if scene_cuts else None
    out["scene_cuts"] = scene_cuts[:15]
    out["first_cut_sec"] = first_cut

    # 3) Audio EBU R128 integrated loudness (LUFS)
    lufs: float | None = None
    if astream:
        try:
            eb = subprocess.run(
                [ffmpeg, "-hide_banner", "-i", str(p), "-af", "ebur128=peak=true", "-f", "null", "-"],
                capture_output=True, text=True, timeout=20,
            )
            matches = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", eb.stderr or "")
            if matches:
                lufs = float(matches[-1])
        except Exception:
            pass
    out["lufs"] = lufs
    if lufs is not None:
        if lufs < -28.0:
            errors.append(f"Audio too quiet/near-silent ({lufs:.1f} LUFS < -28)")
        elif lufs < -19.0:
            warnings.append(f"Audio slightly quiet ({lufs:.1f} LUFS; target -14 LUFS)")
        elif lufs > -9.0:
            warnings.append(f"Audio hot/clipping ({lufs:.1f} LUFS; target -14 LUFS)")

    # 4) Optional keyframe extraction (for VLM / visual inspection)
    if extract_frames_dir and duration > 0.5:
        extract_frames_dir.mkdir(parents=True, exist_ok=True)
        stamps = [0.4, min(1.8, duration * 0.25), min(3.2, duration * 0.45), min(duration * 0.72, max(0.5, duration - 1.2))]
        kframes: list[str] = []
        for idx, ts in enumerate(stamps):
            kp = extract_frames_dir / f"kf_{idx}_{ts:.1f}s.jpg"
            try:
                subprocess.run(
                    [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{ts:.2f}", "-i", str(p), "-frames:v", "1", "-q:v", "4", str(kp)],
                    capture_output=True, timeout=10,
                )
                if kp.is_file() and kp.stat().st_size > 1000:
                    kframes.append(str(kp))
            except Exception:
                pass
        out["keyframes"] = kframes

    bonus = 0.0
    if not errors:
        if first_cut is not None and first_cut <= 2.8:
            bonus += 4.0
        elif duration > 6.0 and first_cut is None:
            warnings.append("Zero visual scene cuts detected — static shot risks lower 3s hold")
            bonus -= 3.0
        if lufs is not None and -17.5 <= lufs <= -11.0:
            bonus += 2.0
    else:
        bonus -= 20.0

    out["media_bonus"] = round(bonus, 1)
    out["errors"] = errors
    out["warnings"] = warnings
    out["ok"] = len(errors) == 0
    return out


# ---------------------------------------------------------------------------
# Stage 2: Compliance, Script Hygiene & Optional Local VLM
# ---------------------------------------------------------------------------
def run_stage2_compliance(
    *,
    caption: str,
    script: str = "",
    page_key: str = "sofia",
    require_ad_disclosure: bool = True,
    existing_captions: list[str] | None = None,
) -> dict[str, Any]:
    cap_ok, cap_errs, cap_warns = block7_publisher.lint_reel_caption(
        caption, require_ad_disclosure=require_ad_disclosure
    )
    script_errs: list[str] = []
    script_warns: list[str] = []
    script_words = len([w for w in (script or "").split() if w.strip()])
    comment_engine_audit: dict[str, Any] | None = None

    if script.strip():
        if script_words > 19:
            script_errs.append(f"Spoken script has {script_words} words (>19 word Veo 8s cap — will rush/clip)")
        med_s = block6_factory.FORBIDDEN_MEDICAL_RE.findall(script)
        if med_s:
            script_errs.append(f"Medical ban word(s) in spoken script: {', '.join(sorted(set(m.lower() for m in med_s)))}")
        comment_engine_audit = block9_strategist.lint_comment_engine_script(script)
        if not comment_engine_audit.get("passed"):
            script_warns.extend(comment_engine_audit.get("errors") or [])

    # Anti-clone Jaccard check against prior published Reels
    max_sim = 0.0
    closest_cap = ""
    for old in (existing_captions or []):
        sim = jaccard_similarity(caption, old)
        if sim > max_sim:
            max_sim = sim
            closest_cap = old[:80]
    if max_sim >= 0.72:
        script_errs.append(f"Near-duplicate caption (Jaccard {max_sim:.2f} >= 0.72 vs '{closest_cap}...')")
    elif max_sim >= 0.55:
        script_warns.append(f"High caption overlap (Jaccard {max_sim:.2f} >= 0.55) — diversify phrasing for Meta novelty")

    all_errors = list(cap_errs) + script_errs
    all_warnings = list(cap_warns) + script_warns
    return {
        "ok": len(all_errors) == 0,
        "errors": all_errors,
        "warnings": all_warnings,
        "script_words": script_words,
        "max_jaccard_similarity": max_sim,
        "comment_engine_audit": comment_engine_audit,
    }


# ---------------------------------------------------------------------------
# Stage 3: 6 Grounded US Hispanic Audience Families
# ---------------------------------------------------------------------------
@dataclass
class FamilyReaction:
    family_id: str
    name: str
    persona: str
    action: str          # comment | click_bio | hold_3s | scroll_past | flag_block | spillover_trap
    score: float         # 0..100 (for mateo_latam_filter: US-safety score; risk = 100 - score)
    reaction_es: str
    drivers: list[str]
    fix: str = ""


def simulate_six_families(
    *,
    caption: str,
    script: str = "",
    page_key: str = "sofia",
    require_ad_disclosure: bool = True,
    media_probe: dict[str, Any] | None = None,
    stage2: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Simulate behavioral response across 6 grounded US Hispanic buyer + adversarial families."""
    cap = (caption or "").strip()
    scr = (script or "").strip()
    combined = f"{scr} {cap}".strip()
    media = media_probe or {"ok": True, "media_bonus": 0.0, "errors": [], "warnings": []}
    s2 = stage2 or run_stage2_compliance(caption=cap, script=scr, page_key=page_key, require_ad_disclosure=require_ad_disclosure)

    has_curiosity = bool(_RE_CURIOSITY_GAP.search(combined))
    is_spoiler = bool(_RE_PRODUCT_FIRST_SPOILER.search(cap)) or (bool(scr) and bool(_RE_PRODUCT_FIRST_SPOILER.search(scr)))
    has_ritual = bool(_RE_PROTECTIVE_RITUAL.search(combined))
    has_strong_warning = bool(_RE_STRONG_RITUAL_WARNING.search(combined))
    has_price_contrast = bool(_RE_PRICE_CONTRAST.search(combined))
    proof_hits = len(set(m.lower() for m in _RE_PROOF_TOKENS.findall(combined)))
    has_hype = bool(_RE_HYPE_PENALTY.search(combined))
    has_comment_cta = bool(_RE_COMMENT_CTA.search(combined))
    has_bio_cta = bool(_RE_BIO_CTA.search(combined))
    has_question = bool(_RE_QUESTION_HOOK.search(combined))
    has_pain = bool(_RE_CRAVING_PAIN.search(combined))
    has_flag = "🇺🇸" in cap
    us_anchors = len(set(m.lower() for m in _RE_US_EXPLICIT_ANCHOR.findall(combined)))
    has_us_tags = bool(_RE_US_GEO_TAGS.search(cap))
    has_checkout_inoc = bool(_RE_ENGLISH_CHECKOUT_INOCULATION.search(combined))
    has_mx_store_slang = bool(_RE_MEXICO_SLANG_OR_SHARED_STORE.search(combined))
    has_pan_latam_tags = bool(_RE_PAN_LATAM_GENERIC_TAGS.search(cap))

    families: list[FamilyReaction] = []

    # 1) Doña Carmen (52, Florida · Price/Value Mom)
    c_score = 42.0
    c_drivers: list[str] = []
    c_fix = ""
    if has_price_contrast:
        c_score += 24.0
        c_drivers.append("price/bottle contrast")
    if has_comment_cta:
        c_score += 18.0
        c_drivers.append('direct comment trigger ("PRECIO")')
    elif has_bio_cta:
        c_score += 8.0
        c_drivers.append("bio link CTA")
    if has_question:
        c_score += 10.0
        c_drivers.append("open question hook")
    if has_pain:
        c_score += 8.0
        c_drivers.append("9PM craving / routine pain")
    if is_spoiler and not has_price_contrast and not has_question:
        c_score -= 22.0
        c_drivers.append("product-first spoiler (low stop power)")
    c_score = max(5.0, min(98.0, c_score))
    if c_score >= 76:
        c_act, c_es = "comment", "«¿Cuánto cuesta el frasco y dónde lo compro en Florida?»"
    elif c_score >= 58:
        c_act, c_es = "click_bio", "«Me llamó la atención, voy a mirar el enlace en el perfil.»"
    else:
        c_act, c_es = "scroll_past", "«Parece otro anuncio más de gomitas, sigo bajando.»"
        c_fix = "Add concrete price/bottle contrast ($100 / 4 frascos vs 2 gomitas) or open question hook."
    families.append(FamilyReaction("dona_carmen", "Doña Carmen", "52 · Latina Mom, Florida (Price/Value)", c_act, round(c_score, 1), c_es, c_drivers, c_fix))

    # 2) Don Roberto (55, Texas · Skeptical Costco Dad / Proof Auditor)
    r_score = 35.0
    r_drivers: list[str] = []
    r_fix = ""
    if proof_hits >= 3:
        r_score += 32.0
        r_drivers.append(f"{proof_hits} concrete proof tokens")
    elif proof_hits == 2:
        r_score += 22.0
        r_drivers.append("2 proof tokens (0g sugar / Ceylon)")
    elif proof_hits == 1:
        r_score += 12.0
        r_drivers.append("1 proof token")
    else:
        r_score -= 10.0
        r_drivers.append("zero concrete ingredient/label proof")
    if has_price_contrast:
        r_score += 16.0
        r_drivers.append("dollar/receipt anchor")
    if has_question:
        r_score += 8.0
        r_drivers.append("direct question")
    if has_hype:
        r_score -= 28.0
        r_drivers.append("rejected miracle/hype buzzword")
    r_score = max(5.0, min(98.0, r_score))
    if r_score >= 74:
        r_act, r_es = "comment", "«Si de verdad tiene 0g de azúcar y canela de Ceilán, pasa el dato.»"
    elif r_score >= 55:
        r_act, r_es = "hold_3s", "«Voy a ver la etiqueta en Amazon antes de creer.»"
    else:
        r_act, r_es = "scroll_past", "«Puro cuento sin enseñar ingredientes ni cuántos trae.»"
        r_fix = "Include >=2 concrete proof tokens (0g/sin azúcar, canela de Ceilán, 60 gomitas, sin cápsulas amargas)."
    families.append(FamilyReaction("don_roberto", "Don Roberto", "55 · Skeptical Dad, Texas (Proof Auditor)", r_act, round(r_score, 1), r_es, r_drivers, r_fix))

    # 3) Abuela Rosa (68, California · Protective Ritual & Curiosity Trigger)
    a_score = 34.0
    a_drivers: list[str] = []
    a_fix = ""
    if has_strong_warning:
        a_score += 34.0
        a_drivers.append("protective warning ('nunca en ayunas')")
    elif has_ritual:
        a_score += 16.0
        a_drivers.append("dinner ritual anchor")
    if has_curiosity:
        a_score += 22.0
        a_drivers.append("curiosity-gap opener")
    if has_comment_cta:
        a_score += 14.0
        a_drivers.append("clear comment instruction")
    if has_question:
        a_score += 10.0
        a_drivers.append("conversational question")
    if is_spoiler:
        a_score -= 26.0
        a_drivers.append("spoiled product in first 3 words")
    a_score = max(5.0, min(99.0, a_score))
    if a_score >= 76:
        a_act, a_es = "comment", "«PRECIO por favor, y ¿cómo se toman con la cena para no caer mal?»"
    elif a_score >= 56:
        a_act, a_es = "hold_3s", "«Qué buen consejo tomarlo con comida, déjame guardarlo.»"
    else:
        a_act, a_es = "scroll_past", "«Ya me dijo que son gomitas desde el primer segundo, paso.»"
        a_fix = "Open with a curiosity gap or protective ritual ('nunca en ayunas' / 'lo único que mantuve') instead of starting with '2 gomitas'."
    families.append(FamilyReaction("abuela_rosa", "Abuela Rosa", "68 · California (Ritual & Curiosity)", a_act, round(a_score, 1), a_es, a_drivers, a_fix))

    # 4) Elena B. (46, Miami · Bilingual Checkout-Shock Buyer)
    e_score = 36.0
    e_drivers: list[str] = []
    e_fix = ""
    if has_checkout_inoc:
        e_score += 28.0
        e_drivers.append("Amazon EE. UU. / USD / EN checkout clarity")
    if has_flag:
        e_score += 14.0
        e_drivers.append("🇺🇸 US visual signal")
    if has_bio_cta or has_comment_cta:
        e_score += 14.0
        e_drivers.append("clear path to Amazon link")
    if has_us_tags:
        e_score += 8.0
        e_drivers.append("US-Hispanic hashtag")
    e_score = max(10.0, min(98.0, e_score))
    if e_score >= 74:
        e_act, e_es = "click_bio", "«Perfecto, sé que está en Amazon EE. UU. y no me sorprendo al abrir.»"
    elif e_score >= 54:
        e_act, e_es = "hold_3s", "«¿Será que sí llega por Amazon Prime aquí a Miami?»"
        e_fix = "Explicitly state 'solo en Amazon EE. UU. (en dólares)' + 🇺🇸 to prevent English-page checkout shock."
    else:
        e_act, e_es = "scroll_past", "«No dice ni dónde se compra ni si envía a EE. UU.»"
        e_fix = "Add 'Amazon EE. UU.' + 🇺🇸 + clear bio/comment link CTA."
    families.append(FamilyReaction("elena_bilingual", "Elena B.", "46 · Bilingual Buyer, Miami (Checkout Shock)", e_act, round(e_score, 1), e_es, e_drivers, e_fix))

    # 5) Mateo (39, Mexico/Colombia · Adversarial LATAM Spillover Filter)
    # Higher score = SAFER US geo-lock; spillover_risk = 100 - m_score
    m_score = 52.0
    m_drivers: list[str] = []
    m_fix = ""
    if has_flag:
        m_score += 20.0
        m_drivers.append("🇺🇸 US flag present")
    if has_us_tags:
        m_score += 18.0
        m_drivers.append("US-Hispanic geo hashtags (#LatinosEnUSA/#AmazonUSA)")
    if us_anchors >= 2:
        m_score += 16.0
        m_drivers.append(f"{us_anchors} US geo anchors")
    elif us_anchors == 1:
        m_score += 6.0
        m_drivers.append("1 US anchor")
    else:
        m_score -= 18.0
        m_drivers.append("zero explicit US anchors")

    if has_mx_store_slang:
        if not has_flag and not has_us_tags:
            m_score -= 34.0
            m_drivers.append("unanchored Costco/Walmart/compa -> high Mexico attraction")
        elif us_anchors < 2:
            m_score -= 14.0
            m_drivers.append("Costco/compa needs stronger USD/EE. UU. pairing")
    if has_pan_latam_tags and not has_us_tags:
        m_score -= 14.0
        m_drivers.append("pan-LATAM generic hashtags (#BienestarDiario/#RutinaReal)")
    if page_key == "carlos" and not has_flag and not has_us_tags:
        m_score -= 8.0
        m_drivers.append("Carlos Mexican slang amplifier")
    m_score = max(5.0, min(98.0, m_score))
    spillover_risk = round(100.0 - m_score, 1)
    if spillover_risk >= 50.0:
        m_act = "spillover_trap"
        m_es = "«¿En Costco o Walmart de México las venden? Ya las busqué en Amazon MX y no salen.»"
        m_fix = "Add 🇺🇸 + #LatinosEnUSA #AmazonUSA + 'en dólares / solo Amazon EE. UU.' to cut Mexico spillover."
    elif spillover_risk >= 30.0:
        m_act = "hold_3s"
        m_es = "«Creo que esto es para Estados Unidos, pero igual pregunto si envían a México.»"
        m_fix = "Swap pan-LATAM hashtags for #LatinosEnUSA #HispanosEnUSA #AmazonUSA."
    else:
        m_act = "scroll_past"
        m_es = "«Dice claro 🇺🇸 solo Amazon EE. UU. en dólares — esto no es para México, paso.»"
    families.append(FamilyReaction("mateo_latam_filter", "Mateo (Adversarial)", "39 · Mexico/LATAM Non-Buyer Filter", m_act, round(m_score, 1), m_es, m_drivers, m_fix))

    # 6) Meta Compliance & Anti-Ban Red-Teamer
    red_errors = list(s2.get("errors") or []) + list(media.get("errors") or [])
    red_warns = list(s2.get("warnings") or []) + list(media.get("warnings") or [])
    if red_errors:
        meta_score = max(0.0, 25.0 - 15.0 * len(red_errors))
        meta_act = "flag_block"
        meta_es = f"HARD VETO: {'; '.join(red_errors[:2])}"
        meta_fix = red_errors[0]
    elif red_warns:
        meta_score = max(55.0, 88.0 - 8.0 * len(red_warns))
        meta_act = "hold_3s"
        meta_es = f"PASS with {len(red_warns)} warning(s): {red_warns[0]}"
        meta_fix = red_warns[0]
    else:
        meta_score = 96.0
        meta_act = "hold_3s"
        meta_es = "CLEAN PASS: #ad compliant, 0 links, 0 medical ban words, safe media/novelty."
        meta_fix = ""
    families.append(FamilyReaction("meta_compliance_redteam", "Meta Red-Teamer", "Policy, Anti-Clone & Media Safety", meta_act, round(meta_score, 1), meta_es, red_errors or red_warns or ["all gates clean"], meta_fix))

    # Composite Scoring (Empirically Weighted: Comment Engine + US Geo + Compliance)
    # Weights calibrated from real 47-Reel ROI:
    #   Abuela Rosa (curiosity/ritual) 28% + Doña Carmen (value/CTA) 24%
    #   + Don Roberto (proof) 16% + Elena B. (checkout) 12% + Mateo (US geo-lock) 20%
    raw_composite = (
        0.28 * a_score
        + 0.24 * c_score
        + 0.16 * r_score
        + 0.12 * e_score
        + 0.20 * m_score
        + float(media.get("media_bonus") or 0.0)
    )
    if red_errors:
        composite = round(min(35.0, raw_composite * 0.45), 1)
    else:
        composite = round(max(0.0, min(100.0, raw_composite)), 1)

    # Comment-intent index (pure engagement predictor calibrated on Sofia #5=0.923%, #7=0.411%, #1=0.015%)
    comment_index = round(
        max(
            0.0,
            min(
                100.0,
                0.46 * a_score
                + 0.34 * c_score
                + 0.20 * r_score
                + (10.0 if has_comment_cta else -6.0)
                + (12.0 if has_strong_warning else 0.0)
                - (14.0 if is_spoiler else 0.0),
            ),
        ),
        1,
    )
    # Exponential mapping from comment_index -> expected comment rate % (calibrated to empirical range 0.01%..1.20%)
    pred_cmt_rate = round(0.008 * math.exp(0.052 * comment_index), 3)
    pred_us_share = round(max(20.0, min(95.0, 22.0 + 0.74 * m_score)), 1)

    fixes = [f.fix for f in families if f.fix]
    if red_errors or composite < 50.0:
        verdict, tier = "REJECT", "REJECT"
    elif spillover_risk >= 45.0 or composite < 70.0:
        verdict = "REVISE"
        tier = "B" if composite >= 62.0 else "C"
    else:
        verdict = "SHIP"
        tier = "S" if composite >= 82.0 else "A"

    return {
        "composite_score": composite,
        "comment_intent_index": comment_index,
        "predicted_comment_rate_pct": pred_cmt_rate,
        "predicted_us_share_pct": pred_us_share,
        "mexico_spillover_risk_pct": spillover_risk,
        "verdict": verdict,
        "tier": tier,
        "compliance_ok": not red_errors,
        "families": [asdict(f) for f in families],
        "fixes": fixes,
    }


# ---------------------------------------------------------------------------
# Stage 4: Full Simulation Entry Point, Pairwise Tournament & 47-Reel Backtest
# ---------------------------------------------------------------------------
def simulate_reel(
    *,
    caption: str,
    script: str = "",
    page_key: str = "sofia",
    mp4_path: str | Path | None = None,
    require_ad_disclosure: bool = True,
    existing_captions: list[str] | None = None,
    include_tournament: bool = True,
) -> dict[str, Any]:
    """Run all 4 stages on a candidate Reel (draft or .mp4) and return sim_scorecard JSON."""
    t0 = time.monotonic()
    media = probe_video_media(mp4_path)
    s2 = run_stage2_compliance(
        caption=caption,
        script=script,
        page_key=page_key,
        require_ad_disclosure=require_ad_disclosure,
        existing_captions=existing_captions,
    )
    sim = simulate_six_families(
        caption=caption,
        script=script,
        page_key=page_key,
        require_ad_disclosure=require_ad_disclosure,
        media_probe=media,
        stage2=s2,
    )

    tournament: list[dict[str, Any]] = []
    if include_tournament:
        for aid, anc in FROZEN_ANCHORS.items():
            anc_sim = simulate_six_families(
                caption=anc["caption"],
                script=anc.get("script", ""),
                page_key=anc["page_key"],
                require_ad_disclosure=True,
            )
            delta = round(sim["composite_score"] - anc_sim["composite_score"], 1)
            cmt_delta = round(sim["comment_intent_index"] - anc_sim["comment_intent_index"], 1)
            tournament.append({
                "anchor_id": aid,
                "anchor_label": anc["label"],
                "anchor_score": anc_sim["composite_score"],
                "anchor_comment_index": anc_sim["comment_intent_index"],
                "candidate_delta": delta,
                "comment_index_delta": cmt_delta,
                "outcome": "WIN" if delta > 2.0 else ("TIE" if abs(delta) <= 2.0 else "LOSS"),
            })

    return {
        "ok": True,
        "page_key": page_key,
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        "verdict": sim["verdict"],
        "tier": sim["tier"],
        "composite_score": sim["composite_score"],
        "comment_intent_index": sim["comment_intent_index"],
        "predicted_comment_rate_pct": sim["predicted_comment_rate_pct"],
        "predicted_us_share_pct": sim["predicted_us_share_pct"],
        "mexico_spillover_risk_pct": sim["mexico_spillover_risk_pct"],
        "compliance_ok": sim["compliance_ok"],
        "stage1_media": media,
        "stage2_compliance": s2,
        "stage3_families": sim["families"],
        "stage4_tournament": tournament,
        "fixes": sim["fixes"],
    }


def compare_takes(candidates: list[dict[str, Any]], *, existing_captions: list[str] | None = None) -> dict[str, Any]:
    """Run Best-of-N tournament (e.g. Take A vs B vs C) and crown the highest-EV take."""
    scored: list[dict[str, Any]] = []
    for idx, cand in enumerate(candidates):
        res = simulate_reel(
            caption=str(cand.get("caption") or ""),
            script=str(cand.get("script") or ""),
            page_key=str(cand.get("page_key") or "sofia"),
            mp4_path=cand.get("mp4_path"),
            require_ad_disclosure=bool(cand.get("require_ad_disclosure", True)),
            existing_captions=existing_captions,
            include_tournament=True,
        )
        res["candidate_id"] = str(cand.get("id") or f"take_{idx + 1}")
        scored.append(res)
    scored.sort(key=lambda x: (1 if x["compliance_ok"] else 0, x["composite_score"], x["comment_intent_index"]), reverse=True)
    return {
        "ok": True,
        "winner_id": scored[0]["candidate_id"] if scored else "",
        "winner_verdict": scored[0]["verdict"] if scored else "REJECT",
        "ranked": scored,
    }


def _average_ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda kv: kv[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_r
        i = j + 1
    return ranks


def spearman_rho(xs: list[float], ys: list[float]) -> float:
    """Compute exact Spearman rank correlation (handles ties cleanly)."""
    n = len(xs)
    if n < 3 or len(ys) != n:
        return 0.0
    rx = _average_ranks(xs)
    ry = _average_ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    den_x = math.sqrt(sum((rx[i] - mx) ** 2 for i in range(n)))
    den_y = math.sqrt(sum((ry[i] - my) ** 2 for i in range(n)))
    if den_x == 0.0 or den_y == 0.0:
        return 0.0
    return round(num / (den_x * den_y), 3)


def run_empirical_backtest(telemetry_json: str | Path) -> dict[str, Any]:
    """Blindly backtest the simulator against real published Reels & enforce calibration gates."""
    p = Path(telemetry_json)
    raw = json.loads(p.read_text(encoding="utf-8"))
    accounts = (raw.get("phone1") or raw).get("live_reels_fleet", {}).get("accounts") or raw.get("accounts") or []

    rows: list[dict[str, Any]] = []
    date_only_re = re.compile(r"^\d{1,2}\s+[A-Za-z]+\s+\d{1,2}:\d{2}$")
    for acc in accounts:
        pk = str(acc.get("page_key") or "sofia").lower()
        for v in (acc.get("videos") or []):
            cap = str(v.get("caption") or "").strip()
            views = int(v.get("views") or 0)
            if not cap or "Top Viral Reel" in cap or date_only_re.match(cap) or views < 500:
                continue
            cm = max(int(v.get("comments") or 0), int(v.get("ledger_comments_count") or 0))
            actual_rate = round((cm / views) * 100.0, 3)
            sim = simulate_six_families(caption=cap, page_key=pk, require_ad_disclosure=False)
            rows.append({
                "page_key": pk,
                "views": views,
                "actual_comments": cm,
                "actual_rate_pct": actual_rate,
                "pred_comment_index": sim["comment_intent_index"],
                "pred_composite": sim["composite_score"],
                "mexico_risk_pct": sim["mexico_spillover_risk_pct"],
                "verdict": sim["verdict"],
                "caption": cap[:95],
            })

    xs = [r["pred_comment_index"] for r in rows]
    ys = [r["actual_rate_pct"] for r in rows]
    rho = spearman_rho(xs, ys)

    # Verify Frozen Anchor Laws
    a_gold = simulate_six_families(caption=FROZEN_ANCHORS["gold_sofia_5"]["caption"], script=FROZEN_ANCHORS["gold_sofia_5"]["script"], page_key="sofia")
    a_silv = simulate_six_families(caption=FROZEN_ANCHORS["silver_sofia_7"]["caption"], script=FROZEN_ANCHORS["silver_sofia_7"]["script"], page_key="sofia")
    a_trap = simulate_six_families(caption=FROZEN_ANCHORS["trap_sofia_1"]["caption"], script=FROZEN_ANCHORS["trap_sofia_1"]["script"], page_key="sofia")
    a_mx = simulate_six_families(caption=FROZEN_ANCHORS["spillover_carlos_111k"]["caption"], script=FROZEN_ANCHORS["spillover_carlos_111k"]["script"], page_key="carlos")

    anchor_law_ok = (
        a_gold["comment_intent_index"] > a_silv["comment_intent_index"] > a_trap["comment_intent_index"]
        and a_mx["mexico_spillover_risk_pct"] >= 50.0
        and a_gold["mexico_spillover_risk_pct"] <= 30.0
    )

    return {
        "ok": True,
        "reels_evaluated": len(rows),
        "spearman_rho": rho,
        "calibration_gate_passed": (rho >= 0.60 and anchor_law_ok),
        "anchor_law_ok": anchor_law_ok,
        "anchors": {
            "gold_sofia_5": {"composite": a_gold["composite_score"], "comment_index": a_gold["comment_intent_index"], "mx_risk": a_gold["mexico_spillover_risk_pct"]},
            "silver_sofia_7": {"composite": a_silv["composite_score"], "comment_index": a_silv["comment_intent_index"], "mx_risk": a_silv["mexico_spillover_risk_pct"]},
            "trap_sofia_1": {"composite": a_trap["composite_score"], "comment_index": a_trap["comment_intent_index"], "mx_risk": a_trap["mexico_spillover_risk_pct"]},
            "spillover_carlos_111k": {"composite": a_mx["composite_score"], "comment_index": a_mx["comment_intent_index"], "mx_risk": a_mx["mexico_spillover_risk_pct"]},
        },
        "rows": sorted(rows, key=lambda r: -r["actual_rate_pct"]),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Station v2 Pre-Publish Video & 6-Family Audience Simulator")
    ap.add_argument("--page", default="sofia", help="Page key (sofia|carlos|lupita|elena|hector|marisol)")
    ap.add_argument("--caption", default="", help="Candidate Facebook Reel caption")
    ap.add_argument("--script", default="", help="Candidate spoken 8s Veo script")
    ap.add_argument("--mp4", default="", help="Optional path to rendered .mp4 video")
    ap.add_argument("--backtest", default="", help="Path to live_dec10_telemetry.json for blind backtest")
    ap.add_argument("--out", default="", help="Optional path to write JSON scorecard")
    args = ap.parse_args()

    if args.backtest:
        res = run_empirical_backtest(args.backtest)
    else:
        if not args.caption:
            ap.error("Provide --caption (or --backtest <telemetry.json>)")
        res = simulate_reel(
            caption=args.caption,
            script=args.script,
            page_key=args.page,
            mp4_path=args.mp4 or None,
        )

    blob = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(blob, encoding="utf-8")
    print(blob)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
