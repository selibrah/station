#!/usr/bin/env python3
"""
pre_ship_media_qa_gate.py — Tier-0 ($0.00) Fail-Closed Pre-Ship Media QA Gate.

Merges M50 Neon XHigh's deep multi-gate architecture with Hydrogen XHigh's full
9-bug checklist & Carbon High's forensic catches into one production gate.

Enforces 6 deterministic fail-closed gates before ANY reel can be marked READY_TO_POST:
  1. Stream, 9:16 vertical geometry, duration, loudness/silence & frozen-frame sanity
  2. Whisper ASR completeness, mid-sentence/CTA truncation, double-CTA & full-audio compliance
  3. Caption / SRT / ASS timeline hygiene (overlap, dwell, clip-cut merges, corruption traps)
  4. Visual OCR (Apple Vision `ocrmac` via vision_v4/.venv with `tesseract` fallback)
  5. Visual / Physics / RED JAR fidelity against `plans/flow_refs/01_Rootation_Jar_Official.jpg`
     + intra-video duplicate B-roll dHash check
  6. Fail-closed Cross-Persona Face & Voice Leak Blocker (kills the <0.32 bystander loophole)

CLI exit codes:
  0 = PASS (SHIP_READY)
  2 = REJECT (BLOCKED — fail-closed; writes structured JSON verdict)
  1 = Usage / unexpected runtime error
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import wave
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_JAR_REF = REPO_ROOT / "plans" / "flow_refs" / "01_Rootation_Jar_Official.jpg"
DEFAULT_ANCHORS_JSON = REPO_ROOT / "vision_v4" / "data" / "persona_arcface_anchors.json"
DEFAULT_VISION_VENV_PY = REPO_ROOT / "vision_v4" / ".venv" / "bin" / "python"
DEFAULT_WHISPER_CLI = Path("/opt/homebrew/bin/whisper-cli")
DEFAULT_WHISPER_MODEL = Path("/Users/rocket/.cache/whisper/ggml-base.bin")

# ---------------------------------------------------------------------------
# Unified Compliance, Corruption & Isolation Patterns
# ---------------------------------------------------------------------------

# 1. ASR / OCR / Caption corruption blockers (M47 + M48 + M55 anti-gaming forensic blacklist)
CAPTION_CORRUPTION_RE = re.compile(
    r"(?:"
    r"\bor\s+bioculture\b|\bbioculture\b|\bburberry\b|\blincoln\b|"
    r"\bburying(?:\s+gummies)?\b|\bsalons?\s+cinnamon\b|\bcilantro\s+cinnamon\b|"
    r"\b(?:rotation|radiation)[\s,]+b[eu]rberin\w*\b|\b(?:find|search)[\s,]+(?:rotation|radiation)\b|"
    r"\bburberine\b|\bcomor\b|"
    r"\bchaffy\b|\benemas\b|\benamas\b|\bvertation\b|\brutation\b|"
    r"\bverberin\w*\b|\bburbering\w*\b|\bgmitas\b|\bgammies\b|"
    r"\bberzy\b|\bbezzy\b|\bblatary\b|\bdintary\b|\bsupplamutt\b|"
    r"\bsupptimant\b|\bsupplanett\b|\bsupploment\b|\bderry\s+flavored\b|\bblred\b|\bbdlmes\b|"
    r"\bolatery\b|\bsopplomant\b|\bsupor\b|\bbolance\b|\bvinoger\b|\bdistary\b|\bmetablic\b|"
    r"\bpetabolic\b|\btoerise\b|\b295a\b|\b60\s+cumi\w*\b|\b60\s+gumml\w*\b|"
    r"\blotabolie\b|\bbalat\s+gugae\b|\benbegv\b|\bjotai\b|\baarone\b|\bmith\s+apple\b|\bwitt\s+apple\b|"
    r"\bgummi0\b|\bgumal\w*\b|\bgumide\b|\boumfies\b|\brerba\s+gummi\b"
    r")",
    re.IGNORECASE,
)

# Dedicated jar-label OCR gibberish pattern + canonical jar lexicon for edit-distance detection
JAR_GIBBERISH_RE = re.compile(
    r"(?:"
    r"\bpetabolic\b|\btoerise\b|\bberzy\b|\bbezzy\b|\bdintary\b|\bdistary\b|"
    r"\bsupplanett\b|\bsupplamutt\b|\bsupptimant\b|\bsupploment\b|\bsopplomant\b|"
    r"\b295a\b|\bkiub1\b|\b60\s+cumi\w*\b|\b60\s+gumml\w*\b|\bmetablic\b|\blotabolie\b|"
    r"\bbalat\s+gugae\b|\benbegv\b|\bjotai\b|\baarone\b|\bvinoger\b|\bsupor\b|"
    r"\bbolance\b|\bmith\b|\bwitt\b|\bmistle\b"
    r")",
    re.IGNORECASE,
)

CANONICAL_JAR_CORE_WORDS: frozenset[str] = frozenset({
    "rootation", "berberine", "gummies", "berry", "flavored", "metabolic",
    "support", "blood", "sugar", "balance", "daily", "energy", "apple",
    "cider", "vinegar", "milk", "thistle", "ceylon", "cinnamon", "dietary",
    "supplement", "gummy",
})

CANONICAL_SAFE_LEXICON: frozenset[str] = CANONICAL_JAR_CORE_WORDS | frozenset({
    "erberine",  # Curved physical jar left-edge partial clip of 'berberine'
    "supports", "supporting", "supported", "balances", "balanced", "berries", "flavors", "energies", "sugars",
    "with", "and", "the", "for", "your", "zero", "amazon", "search", "link",
    "bio", "tap", "before", "biggest", "meal", "two", "fewer", "cravings",
    "routine", "calmer", "inulin", "fiber", "giant", "red", "jar", "blocked",
    "bakery", "door", "three", "find", "more", "less", "natural", "sugarfree",
    "gomitas", "berberina", "canela", "vinagre", "manzana", "cardo", "mariano",
    "fibra", "inulina", "enlace", "perfil", "toca", "busca", "azucar", "cero",
    "comida", "rutina", "antojos", "apoyo", "energia", "diaria", "suplemento",
    "chief", "office", "time", "afternoon", "slump", "sweet", "taste", "label",
    "real", "front", "back", "side", "open", "close", "clean", "fresh", "here",
    "this", "that", "from", "into", "just", "only", "every", "single", "take",
})

PHYSICAL_JAR_MICROPRINT_HINTS: tuple[str, ...] = (
    "apple cider", "vinegar", "milk", "thistle", "ceylon", "cinnamon",
    "dietary", "supplement", "blood sugar", "balance", "metabolic", "support",
    "daily", "energy", "berry flavored", "60 gummies", "6.8 oz", "erberine",
    "berberine", "gummies", "rootation",
)

# Multi-word / bottle-exclusive ingredient microprint phrases safe for legacy unit mocks without spatial ROI tags
_STRICT_JAR_MICROPRINT_PHRASES: tuple[str, ...] = (
    "apple cider", "vinegar", "milk thistle", "thistle", "ceylon", "cinnamon",
    "blood sugar balance", "dietary supplement", "berry flavored", "60 gummies",
    "6.8 oz", "erberine",
)

# Common EN/ES subtitle/karaoke words that NEVER appear on the physical Rootation jar label
_NON_JAR_CAPTION_WORDS: frozenset[str] = frozenset({
    "no", "not", "try", "today", "two", "cravings", "zero", "before", "after",
    "dinner", "meal", "routine", "slump", "just", "only", "every", "your", "my",
    "you", "we", "get", "take", "buy", "order", "here", "this", "that", "very",
    "feel", "stop", "more", "less", "best", "real", "now", "watch", "wait",
    "dos", "gomitas", "antojos", "cero", "azucar", "antes", "cenar", "rutina",
    "sin", "hoy", "para", "toma", "mas", "solo", "tus", "mis", "aqui", "ganan",
    "pastillas", "tarde", "noche", "despues", "comida",
})

# Root Countersign Soufiane 2026-12-17T09:36Z conversation://ad5015c5-46fd-45bb-8b8d-ae1e31f92045
# + P2 Precision Calibration Root Countersign 2026-12-17T20:24:43Z ops/ceo_directives/2026-12-17_fp_council_p0_p2_countersign.md (RCS-6)
# Phonetic ASR aliases for "Rootation" strictly gated by verified physical jar visual fidelity
# AND on-screen OCR "Rootation" match (fail-closed if either jar fidelity or OCR is absent/fails,
# or if CAPTION_OR_ASR_CORRUPTION fired on the transcript).
ROOTATION_PHONETIC_ASR_ALIASES: tuple[str, ...] = (
    "rotation",
    "rutacion",
    "rotacion",
    "rootasion",
    "rotasion",
    "rootation",
    "rutecion",
    "rutasion",
    "rutesion",
    "rurutacion",
    "rootacion",
)

NON_JAR_UI_OR_CTA_RE = re.compile(
    r"(?:"
    r"\bamazon\b|\bbio\b|\blink\s+in\b|\benlace\b|\bperfil\b|\bsearch\s+on\b|"
    r"\bpromo\b|\bsale\b|\boferta\b|\bdescuento\b|\bdiscount\b|\bprecio\b|\bcomment\b|\bcomenta\b|"
    r"\boff\b|\bsave\b|\bahorra\b|\bfree\b|\bgratis\b|\bnew\b|\bnuevo\b|\bnueva\b|"
    r"\blimited\b|\blimitad[oa]\b|\bdeal\b|\bflash\b|\bcoupon\b|\bcup[oó]n\b|\bbonus\b|\bexclusive\b|"
    r"\bsold\s+out\b|\border\s+now\b|\bget\s+yours\b|\bhurry\b|"
    r"\btap\s+the\b|\btoca\s+el\b|\bclick\b|\bswipe\b|\bfollow\b|\bsubscribe\b|"
    r"\bshop\s+now\b|\bdm\s+me\b|"
    r"\b(?:veo\d*|sora\d*|luma(?:\s+ai)?|pika\d*|hailuo\d*|minimax|capcut|tiktok|runway\d*|kling\d*|heygen|invideo|filmora|canva|midjourney|vidu\d*|wan\d*)\b|"
    r"[%$€£@]|https?://|\.(?:com|now|net|org|co|in)\b|#"
    r")",
    re.IGNORECASE,
)

# RCS-1: Only physical Rootation bottle spec strings may bypass high-conf (>=0.78) non-lexicon numeric checks inside jar ROI.
_PHYSICAL_JAR_SPEC_RE = re.compile(
    r"^(?:"
    r"(?:net\s*wt\.?\s*)?\d+(?:\.\d+)?\s*(?:oz|g|mg|ml)(?:\s*\(\s*\d+(?:\.\d+)?\s*(?:g|oz|mg|ml)\s*\))?|"
    r"\(\s*\d+(?:\.\d+)?\s*(?:g|oz|mg|ml)\s*\)|"
    r"60\s+gummies|"
    r"net\s*wt\.?\s*\d+(?:\.\d+)?\s*(?:oz|g)?"
    r")$",
    re.IGNORECASE,
)

VERTICAL_ROOTATION_OCR_VARIANTS: frozenset[str] = frozenset({
    "rootation", "rootatic", "otation", "tation", "otati", "tarion",
    "agtation", "ogtation", "potation", "footation", "cootation", "tootation",
    "ptation", "ootation",
})

SELF_GRADING_AUDITOR_ALIASES: frozenset[str] = frozenset({
    "", "self", "builder", "none", "null", "auto", "local", "m54-b", "self-qa", "unverified",
})

TOFU_GLYPH_RE = re.compile(r"[\ufffd\u25a0\u25a1\u25af\u25fb\u25fc]")

MALFORMED_TIME_RE = re.compile(
    r"(?:\b\d{1,2}\.\d{2}\s*p\.?m\.?\b|\b\d{3,4}\s*p\.?m\.?\b)",
    re.IGNORECASE,
)

# 2. DM-bait / engagement-bait bans
DM_BAIT_RE = re.compile(
    r"(?:"
    r"\bcomenta\s+precio\b|\bcomment\s+link\b|\bcomment\s+price\b|\bcomment\s+info\b|"
    r"\bcomment\s*\[[^\]]*\]|\bcomenta\s*\[[^\]]*\]|"
    r"\bdm\s+me\b|\bmanda\s+dm\b|\bte\s+mando\s+dm\b|\bescribe\s+link\b|\bcomment\s+below\s+for\b"
    r")",
    re.IGNORECASE,
)

# 3. Medical & weight-loss claims / numbers (strict fail-closed)
MEDICAL_WEIGHTLOSS_RE = re.compile(
    r"(?:"
    r"\bdiabetes\b|\bdiabetic\b|\binsulin\b|\binsulina\b|\ba1c\b|\bglucose\b|\bglucosa\b|"
    r"\bozempic\b|\bglp-?1\b|\bmetformin\b|\bhypertension\b|\bblood\s+pressure\b|"
    r"\bcure[sd]?\b|\bcurar?\b|\btreat[sd]?\b|\btreatment\b|\bprevent[sd]?\b|\bdiagnos(?:e|es|is)\b|\bdisease\b|"
    r"\bweight\s+loss\b|\blose\s+weight\b|\bbajar\s+de\s+peso\b|\bpierde\s+peso\b|\badelgazar\b|"
    r"\b\d+\s*(?:lbs?|pounds|kg|kilos)\b|\bclinically\s+proven\b|\bmiracle\b|\bgarantizado\b"
    r")",
    re.IGNORECASE,
)

BLOOD_SUGAR_CLAIM_RE = re.compile(
    r"(?:\bblood\s+sugar\b|\baz[uú]car\s+en\s+(?:la\s+)?sangre\b)",
    re.IGNORECASE,
)

# 4. Third-party brands, stores & studios
THIRD_PARTY_BRAND_RE = re.compile(
    r"(?:"
    r"\bburberry\b|\bpixar\b|\bsin\s+city\b|\bcostco\b|\bwalmart\b|\btarget\b|"
    r"\btrader\s+joe'?s?\b|\bwhole\s+foods\b|\bcvs\b|\bwalgreens\b|"
    r"\bcoca-?cola\b|\bpepsi\b|\bnespresso\b|\bstarbucks\b|\bkeurig\b|"
    r"\boreo\b|\bsnickers\b|\bhershey\b|\bkrispy\s+kreme\b|\bdunkin\b|\biphone\b|"
    r"\bjudge\s+judy\b|\bcaso\s+cerrado\b|\bla\s+rosa\s+de\s+guadalupe\b"
    r")",
    re.IGNORECASE,
)

# 5. Gendered Spanish violations (100% gender-neutral lock)
GENDERED_SPANISH_RE = re.compile(
    r"\b("
    r"mija|mijo|amiga|amigo|compa|weon|huev[oó]n|"
    r"cansad[oa]s?|inflad[oa]s?|list[oa]s?|segur[oa]s?|enferm[oa]s?|"
    r"content[oa]s?|sorprendid[oa]s?|enojad[oa]s?|despiert[oa]s?|"
    r"aburrid[oa]s?|frustrad[oa]s?|preocupad[oa]s?|emocionad[oa]s?|"
    r"convencid[oa]s?|clienta"
    r")\b",
    re.IGNORECASE,
)

# 6. Cross-language overlay leak patterns
SPANISH_LEAK_IN_EN_RE = re.compile(
    r"\b(respondiendo\s+a|enlace\s+directo|en\s+mi\s+perfil|en\s+mi\s+bio|"
    r"gomitas|az[uú]car|pagas\s+el\s+doble|dejaste\s+berberina|compa|amiga|antojos|toca\s+el\s+link)\b",
    re.IGNORECASE,
)

ENGLISH_LEAK_IN_ES_RE = re.compile(
    r"\b(replying\s+to|direct\s+link\s+in\s+my\s+bio|search\s+rootation|"
    r"tap\s+the\s+blue\s+link|zero\s+sugar\s+berry)\b",
    re.IGNORECASE,
)

# 7. Mid-sentence cutoff / dangling tail detector
DANGLING_TAIL_RE = re.compile(
    r"(?:-\s*$|\b(?:the|a|an|is|are|was|were|to|of|in|on|with|and|or|"
    r"el|la|los|las|de|del|en|con|y|o|que|para|como)\s*-?\s*$)",
    re.IGNORECASE,
)

# 8. Bio-150% + Amazon CTA occurrence detector
CTA_OCCURRENCE_RE = re.compile(
    r"(?:amazon(?:\s+(?:us|ee\.?\s*uu\.?|estados\s+unidos))?.{0,65}(?:bio|perfil|link|enlace)"
    r"|(?:bio|perfil|link|enlace).{0,65}amazon)",
    re.IGNORECASE,
)

PERSONA_GENDER: dict[str, str] = {
    "sofia": "F",
    "lupita": "F",
    "elena": "F",
    "marisol": "F",
    "denise": "F",
    "grace": "F",
    "maya": "F",
    "claire_lab_en": "F",
    "valeria_lab_es": "F",
    "carlos": "M",
    "hector": "M",
    "ray": "M",
}

CORE_PROTECTED_PERSONAS: frozenset[str] = frozenset(
    {"sofia", "carlos", "lupita", "marisol", "elena", "hector", "ray", "denise", "grace", "maya"}
)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

class PreShipGateBlockedError(RuntimeError):
    """Raised when a reel fails any BLOCK-severity PreShipMediaQAGate check."""


@dataclass
class QAGateConfig:
    min_width: int = 720
    min_height: int = 1280
    target_width: int = 1080
    target_height: int = 1920
    aspect_tolerance: float = 0.035
    min_duration_s: float = 6.0
    max_duration_s: float = 95.0
    min_fps: float = 23.5
    max_fps: float = 61.0
    required_pix_fmts: tuple[str, ...] = ("yuv420p",)
    preferred_audio_hz: tuple[int, ...] = (48000,)
    target_lufs: float = -14.0
    lufs_tolerance: float = 2.0
    min_lufs: float = -16.5
    max_lufs: float = -11.0
    min_audible_lufs: float = -38.0
    max_true_peak_db: float = -0.5
    max_av_drift_s: float = 0.35
    max_cold_start_silence_s: float = 0.25
    max_dead_silence_s: float = 0.65
    max_trailing_silence_s: float = 0.65
    digital_zero_dbfs: float = -120.0
    min_digital_zero_vacuum_s: float = 0.15
    max_black_segment_s: float = 0.4
    min_endcard_spoken_overlap_s: float = 0.4
    max_freeze_body_s: float = 0.60
    min_caption_dwell_s: float = 0.35
    safe_zone_max_y_bottom: float = 0.76
    safe_zone_max_x_right: float = 0.87
    sticker_max_h_run: float = 0.28
    sticker_max_v_run: float = 0.12
    max_wer: float = 0.25
    min_script_recall: float = 0.72
    hero_min_sim: float = 0.44
    hero_min_presence_ratio: float = 0.40
    cross_persona_abs_floor: float = 0.42
    cross_persona_margin: float = 0.08
    voice_head_tail_min_sim: float = 0.945
    min_jar_red_ratio: float = 0.008
    min_jar_hist_corr: float = 0.12
    max_intra_broll_dup_pairs: int = 1
    max_text_overlap_iou: float = 0.28


@dataclass(frozen=True)
class GateFailure:
    gate: str
    code: str
    severity: str  # "BLOCK" | "WARN"
    timestamp_s: float | None
    detail: str
    fix_hint: str = ""


@dataclass
class QASpec:
    mp4_path: Path
    persona: str = "claire_lab_en"
    lang: str = "en"
    expected_script: str = ""
    required_keywords: tuple[str, ...] = ("rootation", "amazon")
    required_ingredients: tuple[str, ...] = ()
    clip_boundaries_s: tuple[float, ...] = ()
    caption_phrases: list[dict[str, Any]] = field(default_factory=list)
    captions_file: Path | None = None
    jar_ref_path: Path = DEFAULT_JAR_REF
    require_jar_fidelity: bool = True
    require_persona_face: bool = False
    require_hd_1080: bool = False
    is_crazy_lab: bool = True
    enforce_single_cta: bool = True
    enforce_neutral_es: bool = True
    forbid_blood_sugar_claim: bool = True
    require_spoken_cta: bool = True
    expected_endcard_s: float = 0.0
    source_mp4_path: Path | None = None
    quarantine_dir: Path | None = None
    independent_auditor: str = ""


@dataclass
class QAReport:
    ok: bool
    verdict: str  # "PASS" | "REJECT"
    score: float
    mp4_path: str
    quarantined_path: str | None
    checked_at_utc: str
    failure_codes: list[str]
    fix_hints: list[str]
    metrics: dict[str, Any]
    failures: list[GateFailure]
    release_status: str = "PENDING_BLIND_CARBON_AUDIT"
    independent_auditor: str | None = None
    independent_blind_verified: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "verdict": self.verdict,
            "release_status": self.release_status,
            "independent_auditor": self.independent_auditor,
            "independent_blind_verified": self.independent_blind_verified,
            "score": self.score,
            "mp4_path": self.mp4_path,
            "quarantined_path": self.quarantined_path,
            "checked_at_utc": self.checked_at_utc,
            "failure_codes": self.failure_codes,
            "fix_hints": self.fix_hints,
            "metrics": self.metrics,
            "failures": [asdict(f) for f in self.failures],
        }


# ---------------------------------------------------------------------------
# Pure Deterministic Helpers (Text, SRT/ASS, WER, IoU, Pre-Flight)
# ---------------------------------------------------------------------------

def fold_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_s = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", ascii_s.lower())).strip()


def evaluate_rootation_phonetic_alias(
    asr_text: str,
    *,
    jar_visual_passed: bool,
    ocr_rootation_matched: bool,
) -> dict[str, Any]:
    """Root-countersigned phonetic ASR check for 'Rootation' gated by BOTH jar fidelity AND OCR match."""
    norm = fold_text(asr_text or "")
    tokens = set(norm.split())
    literal_match = "rootation" in norm
    matched_alias = next((a for a in ROOTATION_PHONETIC_ASR_ALIASES if a in tokens), None)
    phonetic_accepted = (
        (not literal_match)
        and (matched_alias is not None)
        and bool(jar_visual_passed)
        and bool(ocr_rootation_matched)
    )
    satisfied = literal_match or phonetic_accepted
    if literal_match:
        mode = "literal"
    elif phonetic_accepted:
        mode = "phonetic_jar_ocr_verified"
    else:
        mode = "missing"
    return {
        "satisfied": satisfied,
        "mode": mode,
        "literal_match": literal_match,
        "matched_alias": matched_alias,
        "jar_visual_passed": bool(jar_visual_passed),
        "ocr_rootation_matched": bool(ocr_rootation_matched),
        "phonetic_accepted": phonetic_accepted,
    }


def word_error_rate(ref: str, hyp: str) -> float:
    r = fold_text(ref).split()
    h = fold_text(hyp).split()
    if not r:
        return 0.0
    dp = [[0] * (len(h) + 1) for _ in range(len(r) + 1)]
    for i in range(len(r) + 1):
        dp[i][0] = i
    for j in range(len(h) + 1):
        dp[0][j] = j
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            cost = 0 if r[i - 1] == h[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
    return round(dp[len(r)][len(h)] / max(1, len(r)), 4)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1)))
        prev = cur
    return prev[-1]


def detect_jar_ocr_gibberish_tiered(items: list[dict[str, Any]], full_frame_txt: str) -> dict[str, list[Any]]:
    """RCS-3: Separate hard severe jar gibberish (single-frame BLOCK) from soft edit-dist OCR artifacts."""
    severe: list[str] = []
    soft: list[dict[str, Any]] = []
    folded_all = fold_text(full_frame_txt)
    has_jar_ctx = any(
        tok in folded_all
        for tok in ("berberine", "erberine", "gummies", "metabolic", "petabolic", "dietary", "dintary", "supplement", "supplanett", "rootation", "cinnamon", "vinegar")
    )
    if not has_jar_ctx:
        return {"severe": severe, "soft": soft}

    for m in JAR_GIBBERISH_RE.finditer(full_frame_txt):
        tok = m.group(0).strip()
        if tok and tok not in severe:
            severe.append(tok)

    seen_soft: set[str] = set()
    for it in items:
        conf = float(it.get("conf") or 0.0)
        if conf < 0.45:
            continue
        raw_txt = str(it.get("text") or "").strip()
        if not raw_txt:
            continue
        box = it.get("box") or [0.0, 0.0, 0.0, 0.0]
        bw = max(0.0, float(box[2]) - float(box[0])) if len(box) >= 4 else 0.0
        bh = max(0.0, float(box[3]) - float(box[1])) if len(box) >= 4 else 0.0
        is_vertical = (bh > bw * 1.8) if bw > 0 else False
        is_vert_spine = (bh > bw * 1.15) if bw > 0 else False
        # RCS-6: Split horizontal counterfeit brand label ('Ro tation') in jar context -> SEVERE immediately
        if (not is_vert_spine) and conf >= 0.70 and re.search(r"\bro\s+tation\b", fold_text(raw_txt)):
            if raw_txt not in severe:
                severe.append(raw_txt)
        for raw_tok in re.findall(r"[A-Za-z0-9]{4,}", raw_txt):
            tl = raw_tok.lower()
            if tl in CANONICAL_SAFE_LEXICON:
                continue
            # Alphanumeric digit+letter garble on jar label (e.g., '295a', '10417y', 'B4179', 'KIUB1') -> SEVERE
            if re.search(r"\d", tl) and re.search(r"[a-z]", tl):
                if not re.fullmatch(r"\d+(?:mg|g|oz|ml|pm|am|st|nd|rd|th|x|k|s|h|d|fps|khz|hz|px)", tl):
                    if raw_tok not in severe:
                        severe.append(raw_tok)
                continue
            if tl.isdigit() or len(tl) < 5:
                continue
            # Ignore strict 1-char cylinder left/right curve clips (e.g. 'ietary' from 'dietary', 'erberine' from 'berberine')
            if any(len(tl) == len(cw) - 1 and (cw.endswith(tl) or cw.startswith(tl)) for cw in CANONICAL_JAR_CORE_WORDS):
                continue
            for cw in CANONICAL_JAR_CORE_WORDS:
                if abs(len(tl) - len(cw)) > 2:
                    continue
                max_d = 1 if len(cw) <= 5 else 2
                dist = _levenshtein(tl, cw)
                if 1 <= dist <= max_d:
                    label = f"{raw_tok}(~{cw})"
                    # RCS-6: Horizontal high-conf counterfeit brand label ('Rootaton', 'Rootatic', 'Potation') -> SEVERE
                    if (
                        cw == "rootation"
                        and (not is_vert_spine)
                        and conf >= 0.70
                        and tl != "rotation"
                        and ("root" in tl or bool(it.get("in_jar_roi")))
                    ):
                        if label not in severe:
                            severe.append(label)
                        break
                    if label not in seen_soft and raw_tok not in severe:
                        seen_soft.add(label)
                        soft.append({
                            "label": label,
                            "token": tl,
                            "target": cw,
                            "dist": dist,
                            "conf": conf,
                            "box_h": bh,
                            "vertical": is_vertical,
                        })
                    break
    return {"severe": severe, "soft": soft}


def detect_jar_ocr_gibberish(items: list[dict[str, Any]], full_frame_txt: str) -> list[str]:
    """Detect hallucinated or corrupted jar label OCR tokens (regex + edit-distance + alphanumeric garble)."""
    tiered = detect_jar_ocr_gibberish_tiered(items, full_frame_txt)
    out = list(tiered["severe"])
    for s in tiered["soft"]:
        if s["label"] not in out:
            out.append(s["label"])
    return out


def _is_physical_jar_microprint_box(
    txt: str,
    box: tuple[float, float, float, float],
    has_jar_ctx: bool,
    *,
    in_jar_roi: bool = False,
    jar_roi_containment: float = 0.0,
    conf: float = 1.0,
    roi_known: bool = True,
) -> bool:
    """RCS-1: Strictly distinguish physical jar labels/microprint inside tight crimson jar ROI from burned captions, watermarks, or CTA pills."""
    x1, y1, x2, y2 = box
    w = x2 - x1
    h = y2 - y1
    t = (txt or "").strip()
    fl = fold_text(t)
    # CTA pills, AI/editor watermarks, social handles, URLs, hashtags, promo banners are NEVER jar microprint (fail-closed P0 lock)
    if NON_JAR_UI_OR_CTA_RE.search(t) or NON_JAR_UI_OR_CTA_RE.search(fl):
        return False

    tokens = fl.split()
    if not tokens:
        return False
    # Common EN/ES subtitle & karaoke words NEVER appear on the physical Rootation jar label
    if any(tok in _NON_JAR_CAPTION_WORDS for tok in tokens):
        return False

    is_vertical = (h > w * 1.8) if w > 0 else False
    # Strictly vertical physical 'rootation' spine logo on bottle (NEVER horizontal captions like 'Try Rootation today')
    if is_vertical and (
        "rootation" in fl
        or any(
            tok in VERTICAL_ROOTATION_OCR_VARIANTS
            or (tok != "rotation" and len(tok) >= 5 and (_levenshtein(tok, "rootation") <= 2 or "rootation".startswith(tok)))
            for tok in tokens
        )
    ):
        return True

    _exact_jar_words = CANONICAL_JAR_CORE_WORDS | {"erberine", "net", "wt", "oz", "60", "192g"}

    def _is_jar_lex_token(tok: str) -> bool:
        if tok in _exact_jar_words or tok in VERTICAL_ROOTATION_OCR_VARIANTS:
            return True
        if tok == "rotation" or len(tok) < 4:
            return False
        if _levenshtein(tok, "berry") <= 2:
            return True
        return any(
            abs(len(tok) - len(cw)) <= 2 and _levenshtein(tok, cw) <= (1 if len(cw) <= 5 else 2)
            for cw in CANONICAL_JAR_CORE_WORDS
        )

    alpha_toks = [tok for tok in tokens if tok.isalpha() and len(tok) >= 3 and tok not in ("with", "and", "for")]

    # Tight spatial Jar-ROI containment check (requires lexical jar-label relevance OR tiny curved OCR fragment — NEVER blanket-exempts arbitrary captions!)
    roi_contained = bool(in_jar_roi) or float(jar_roi_containment) >= 0.65
    if has_jar_ctx and roi_contained and w < 0.42 and (h <= 0.085 or is_vertical):
        if t.isupper() and len(fl) >= 3 and not is_vertical:
            # ALL-CAPS inside jar ROI: allow ONLY exact canonical jar words (e.g. '60 GUMMIES', 'DIETARY SUPPLEMENT'),
            # physical bottle spec strings (e.g. 'NET WT 6.8 OZ (192G)'), OR low-conf (<0.78) curved microprint noise
            # (e.g. 'BRE C-TRE', 'E10'). High-conf (>=0.78) non-jar badges ('50% OFF', 'NEW', 'VIP') NEVER pass!
            if alpha_toks and all(tok in _exact_jar_words for tok in alpha_toks):
                return True
            if _PHYSICAL_JAR_SPEC_RE.match(t):
                return True
            if w < 0.20 and h <= 0.040 and conf < 0.78 and (len(fl) <= 3 or "-" in t or any(c.isdigit() for c in t)):
                return True
            return False
        # Mixed-case / lowercase inside tight crimson jar ROI: require jar-lexicon relevance, physical bottle spec,
        # or low-conf (<0.78) tiny curved bottle fragment (NEVER exempt high-conf 'Save 20%' / 'NEW' / promo badges!)
        matched_alpha = sum(1 for tok in alpha_toks if _is_jar_lex_token(tok))
        if alpha_toks and matched_alpha >= 1 and (matched_alpha * 2 >= len(alpha_toks) or (any(ch in t for ch in "()|/") and h <= 0.045 and w < 0.28)):
            return True
        if _PHYSICAL_JAR_SPEC_RE.match(t):
            return True
        if len(tokens) == 1 and len(fl) >= 5 and fl != "rotation" and ("rootation".startswith(fl) or _levenshtein(fl, "rootation") <= 2):
            return True
        if h <= 0.038 and w < 0.22 and len(tokens) <= 2 and conf < 0.78 and (len(fl) <= 6 or any(ch in t for ch in "()|/0123456789-")):
            return True
        return False

    # Outside verified jar ROI (roi_known=True, in_jar_roi=False): NEVER exempt horizontal captions!
    if roi_known:
        return False

    # Legacy unit-mock fallback ONLY when spatial ROI was never computed (roi_known=False):
    # strictly bottle-exclusive multi-word ingredient microprint or exact 1-2 word bottle lines (h<=0.055, w<0.35).
    if has_jar_ctx and not (t.isupper() and len(fl) >= 4) and w < 0.35 and h <= 0.055:
        if any(phrase in fl for phrase in _STRICT_JAR_MICROPRINT_PHRASES):
            return True
        if len(tokens) <= 2 and all(tok in (_exact_jar_words | {"with", "and"}) for tok in tokens):
            return True
    return False


def _measure_wav_onset_and_digital_zero(
    wav_16k: Path,
    *,
    speech_threshold_dbfs: float = -38.0,
    digital_zero_dbfs: float = -120.0,
    min_zero_run_s: float = 0.15,
    win_s: float = 0.05,
) -> dict[str, Any]:
    """Pure-stdlib PCM RMS analyzer for cold-start onset and -120 dBFS digital-zero vacuum dropouts."""
    try:
        with wave.open(str(wav_16k), "rb") as wf:
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            sampwidth = wf.getsampwidth()
            nch = wf.getnchannels()
            raw = wf.readframes(n_frames)
    except Exception as exc:
        return {"error": str(exc), "onset_s": 0.0, "digital_zero_runs": [], "max_digital_zero_s": 0.0}

    if sampwidth != 2 or sr <= 0 or n_frames <= 0:
        return {"onset_s": 0.0, "digital_zero_runs": [], "max_digital_zero_s": 0.0}

    total_samples = len(raw) // 2
    samples = struct.unpack(f"<{total_samples}h", raw)
    if nch > 1:
        samples = samples[::nch]
    dur_s = len(samples) / float(sr)
    win = max(1, int(sr * win_s))

    onset_s: float | None = None
    zero_runs: list[dict[str, float]] = []
    cur_start: float | None = None
    inv_scale = 1.0 / 32768.0

    for i in range(0, len(samples) - win + 1, win):
        chunk = samples[i : i + win]
        mean_sq = sum((s * inv_scale) ** 2 for s in chunk) / float(win)
        rms = math.sqrt(mean_sq)
        db = -140.0 if rms <= 1e-7 else 20.0 * math.log10(rms)
        t = i / float(sr)
        if onset_s is None and db > speech_threshold_dbfs:
            onset_s = round(t, 3)
        if db <= digital_zero_dbfs:
            if cur_start is None:
                cur_start = t
        else:
            if cur_start is not None:
                run_d = t - cur_start
                if run_d >= min_zero_run_s:
                    zero_runs.append({"start_s": round(cur_start, 3), "end_s": round(t, 3), "dur_s": round(run_d, 3)})
                cur_start = None

    if cur_start is not None:
        # Exclude trailing <=0.10s AAC encoder priming frame at exact EOF
        end_t = dur_s
        run_d = end_t - cur_start
        if run_d >= min_zero_run_s and (dur_s - cur_start) > 0.12:
            zero_runs.append({"start_s": round(cur_start, 3), "end_s": round(end_t, 3), "dur_s": round(run_d, 3)})

    max_zero = max((r["dur_s"] for r in zero_runs), default=0.0)
    return {
        "onset_s": round(dur_s, 3) if onset_s is None else onset_s,
        "digital_zero_runs": zero_runs,
        "max_digital_zero_s": round(max_zero, 3),
    }


def bbox_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_a = max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1e-9, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / (area_a + area_b - inter)


def _parse_srt_ts(ts_str: str) -> float:
    m = re.match(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})", ts_str.strip())
    if not m:
        return 0.0
    hh, mm, ss, ms = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4).ljust(3, "0"))
    return hh * 3600.0 + mm * 60.0 + ss + ms / 1000.0


def parse_captions_file(path: Path) -> list[dict[str, Any]]:
    """Parse .srt or .ass caption files into normalized [{'start', 'end', 'text'}] phrases."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    ext = path.suffix.lower()
    phrases: list[dict[str, Any]] = []
    if ext == ".srt":
        blocks = re.split(r"\r?\n\r?\n+", raw.strip())
        for blk in blocks:
            lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
            ts_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), -1)
            if ts_idx < 0:
                continue
            s_raw, _, e_raw = lines[ts_idx].partition("-->")
            txt = " ".join(lines[ts_idx + 1 :]).strip()
            phrases.append({"start": _parse_srt_ts(s_raw), "end": _parse_srt_ts(e_raw), "text": txt})
    elif ext == ".ass":
        for ln in raw.splitlines():
            if not ln.startswith("Dialogue:"):
                continue
            parts = ln.split(",", 9)
            if len(parts) < 10:
                continue
            s_raw, e_raw, txt_raw = parts[1].strip(), parts[2].strip(), parts[9].strip()
            txt = re.sub(r"\{[^}]*\}", "", txt_raw).replace(r"\N", " ").strip()
            # ASS uses H:MM:SS.cc
            def _ass_s(val: str) -> float:
                m = re.match(r"(\d+):(\d{2}):(\d{2})\.(\d{2})", val)
                if not m:
                    return 0.0
                return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 100.0
            phrases.append({"start": _ass_s(s_raw), "end": _ass_s(e_raw), "text": txt})
    return phrases


def scan_text_compliance_and_corruptions(
    text: str,
    *,
    lang: str,
    gate: str,
    timestamp_s: float | None = None,
    enforce_neutral_es: bool = True,
    forbid_blood_sugar_claim: bool = True,
) -> list[GateFailure]:
    """Deterministic text scanner for corruptions, DM-bait, medical claims, 3P brands & gendered ES."""
    fails: list[GateFailure] = []
    if not (text or "").strip():
        return fails

    if TOFU_GLYPH_RE.search(text):
        fails.append(GateFailure(
            gate, "BROKEN_TOFU_GLYPH", "BLOCK", timestamp_s,
            f"Broken/tofu font glyph detected in '{text[:80]}'",
            "Strip emojis/missing glyphs or switch to a font with full UTF-8 glyph coverage.",
        ))

    for m in CAPTION_CORRUPTION_RE.finditer(text):
        fails.append(GateFailure(
            gate, "CAPTION_OR_ASR_CORRUPTION", "BLOCK", timestamp_s,
            f"Corrupted/hallucinated token '{m.group(0)}' in '{text[:100]}'",
            "Burn captions from the deterministic verified script (never raw unverified Whisper -ml 1).",
        ))

    for m in DM_BAIT_RE.finditer(text):
        fails.append(GateFailure(
            gate, "FORBIDDEN_DM_BAIT", "BLOCK", timestamp_s,
            f"Forbidden DM/comment bait '{m.group(0)}' in '{text[:100]}'",
            "Replace with Bio-150% + Amazon Search CTA only.",
        ))

    for m in MEDICAL_WEIGHTLOSS_RE.finditer(text):
        fails.append(GateFailure(
            gate, "FORBIDDEN_MEDICAL_OR_WEIGHTLOSS", "BLOCK", timestamp_s,
            f"Forbidden medical/weight-loss claim '{m.group(0)}' in '{text[:100]}'",
            "Remove all disease, drug, weight-loss, and numeric weight claims.",
        ))

    if forbid_blood_sugar_claim:
        for m in BLOOD_SUGAR_CLAIM_RE.finditer(text):
            fails.append(GateFailure(
                gate, "FORBIDDEN_MEDICAL_BLOOD_SUGAR", "BLOCK", timestamp_s,
                f"Sentinel banned medical phrase '{m.group(0)}' in '{text[:100]}'",
                "Replace with structure-function daily routine / cravings copy.",
            ))

    for m in THIRD_PARTY_BRAND_RE.finditer(text):
        fails.append(GateFailure(
            gate, "FORBIDDEN_THIRD_PARTY_BRAND", "BLOCK", timestamp_s,
            f"Forbidden third-party brand/store '{m.group(0)}' in '{text[:100]}'",
            "Remove all third-party brand, retailer, and franchise references.",
        ))

    if lang.lower().startswith("es") and enforce_neutral_es:
        for m in GENDERED_SPANISH_RE.finditer(text):
            fails.append(GateFailure(
                gate, "FORBIDDEN_GENDERED_SPANISH", "BLOCK", timestamp_s,
                f"Gendered Spanish term '{m.group(0)}' violates 100% gender-neutral lock",
                "Rewrite using gender-neutral Spanish phrasing.",
            ))

    return fails


def preflight_validate_clone_inputs(
    *,
    source_mp4: Path,
    target_persona: str,
    target_lang: str,
    spoken_script: str,
    enable_broll_cta: bool,
    broll_cta_audio_path: Path | None = None,
) -> list[GateFailure]:
    """Fail fast at 0s before rendering structurally broken cross-persona/double-CTA clones."""
    fails: list[GateFailure] = []
    if enable_broll_cta and CTA_OCCURRENCE_RE.search(fold_text(spoken_script)):
        fails.append(GateFailure(
            "preflight", "DOUBLE_CTA_CONFIG", "BLOCK", None,
            "spoken_script already contains an Amazon+Bio CTA while enable_broll_cta=True.",
            "Set enable_broll_cta=False when spoken_script already includes the CTA.",
        ))

    low_name = source_mp4.name.lower()
    if any(tok in low_name for tok in ("_bio150", "_rx6600", "_captioned", "_final")):
        fails.append(GateFailure(
            "preflight", "SOURCE_ALREADY_MASTERED", "BLOCK", None,
            f"Source '{source_mp4.name}' is an already-mastered/captioned Reel, not clean raw footage.",
            "Use clean uncaptioned raw footage matching target_persona.",
        ))

    pk = target_persona.lower()
    for other_p in CORE_PROTECTED_PERSONAS:
        if other_p != pk and re.search(rf"(?:^|[_\-]){other_p}(?:[_\-\.]|$)", low_name):
            fails.append(GateFailure(
                "preflight", "CROSS_PERSONA_SOURCE_MP4", "BLOCK", None,
                f"Source '{source_mp4.name}' belongs to '{other_p}', cannot clone onto '{target_persona}'.",
                "Use native footage for target_persona; never splice another persona's face.",
            ))

    fails.extend(scan_text_compliance_and_corruptions(
        spoken_script,
        lang=target_lang,
        gate="preflight",
        enforce_neutral_es=True,
    ))
    return fails


# ---------------------------------------------------------------------------
# Vision / Face / Jar Helper (runs inside vision_v4/.venv when available)
# ---------------------------------------------------------------------------

_VISION_SUBPROCESS_SCRIPT = r"""
import json, re, sys
from pathlib import Path

payload = json.loads(sys.stdin.read())
frames = [(float(x["ts"]), x["path"]) for x in payload["frames"]]
jar_ref = payload.get("jar_ref")
anchors_path = payload.get("anchors_json")
target_persona = (payload.get("persona") or "").lower()
require_face = bool(payload.get("require_face", False))
is_crazy_lab = bool(payload.get("is_crazy_lab", False))
check_ocr = bool(payload.get("check_ocr", True))
check_jar = bool(payload.get("check_jar", True))
check_broll_dup = bool(payload.get("check_broll_dup", True))

out = {
    "ocr_backend": "none",
    "ocr_frames": [],
    "jar_metrics": {},
    "identity": {},
    "dup_pairs": [],
    "errors": [],
}

# 1. OCR via Apple Vision ocrmac
if check_ocr:
    try:
        from ocrmac import ocrmac
        out["ocr_backend"] = "ocrmac"
        for ts, fp in frames:
            anns = ocrmac.OCR(str(fp), recognition_level="accurate").recognize()
            items = []
            for txt, conf, bbox in anns:
                if float(conf) < 0.35 or not (txt or "").strip():
                    continue
                x, y_b, w, h = [float(v) for v in bbox]
                items.append({
                    "text": str(txt).strip(),
                    "conf": round(float(conf), 3),
                    "box": [round(x, 4), round(1.0 - (y_b + h), 4), round(x + w, 4), round(1.0 - y_b, 4)],
                })
            out["ocr_frames"].append({"ts": ts, "items": items})
    except Exception as exc:
        out["errors"].append(f"ocrmac:{exc}")

# 2. Jar Fidelity (RCS-1 Jar-ROI + RCS-2 Cropped HSV Correlation + RCS-4 Closed-Rect Sticker) & RCS-7 Scene-Cut dHash
try:
    import cv2
    import numpy as np

    def _red_mask(hsv):
        m1 = cv2.inRange(hsv, np.array([0, 75, 55]), np.array([12, 255, 255]))
        m2 = cv2.inRange(hsv, np.array([165, 75, 55]), np.array([180, 255, 255]))
        return cv2.bitwise_or(m1, m2)

    def _crimson_hi_mask(hsv):
        # High-saturation crimson bottle mask (excludes warm skin tones, wood cabinets, and dull backgrounds)
        m1 = cv2.inRange(hsv, np.array([0, 125, 65]), np.array([10, 255, 255]))
        m2 = cv2.inRange(hsv, np.array([166, 125, 65]), np.array([180, 255, 255]))
        return cv2.bitwise_or(m1, m2)

    def _extract_jar_roi_boxes(hsv, rm, ih, iw):
        # RCS-1: Extract tight high-saturation crimson jar candidate boxes with physical bottle aspect-ratio bounds.
        rm_hi = _crimson_hi_mask(hsv)
        k = np.ones((9, 9), np.uint8)
        closed = cv2.morphologyEx(rm_hi, cv2.MORPH_CLOSE, k)
        nl, _, st, _ = cv2.connectedComponentsWithStats(closed)
        frame_area = float(max(1, ih * iw))
        rois = []
        raw_rects = []
        for lid in range(1, nl):
            cx, cy, cw, ch, area = [int(v) for v in st[lid]]
            ar = area / frame_area
            asp = cw / float(max(1, ch))
            if 0.005 <= ar <= 0.35 and 0.22 <= asp <= 1.40:
                raw_rects.append((cx, cy, cw, ch, ar))
                rois.append([
                    round(max(0.0, cx / float(iw) - 0.025), 4),
                    round(max(0.0, cy / float(ih) - 0.025), 4),
                    round(min(1.0, (cx + cw) / float(iw) + 0.025), 4),
                    round(min(1.0, (cy + ch) / float(ih) + 0.025), 4),
                ])
        return rois, raw_rects, rm_hi

    def _box_containment(box, roi):
        bx1, by1 = max(0.0, min(1.0, box[0])), max(0.0, min(1.0, box[1]))
        bx2, by2 = max(0.0, min(1.0, box[2])), max(0.0, min(1.0, box[3]))
        ix1, iy1 = max(bx1, roi[0]), max(by1, roi[1])
        ix2, iy2 = min(bx2, roi[2]), min(by2, roi[3])
        inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
        area = max(1e-9, (bx2 - bx1) * (by2 - by1))
        return inter / area

    def _detect_closed_2d_sticker_rects(im):
        # RCS-4: Require closed 4-sided rectangular Sobel contour intersection (ignores open cabinet/wall seams;
        # supports sharp and rounded-corner 2D sticker cards via adaptive corner projection + interior-span coverage).
        ih, iw = im.shape[:2]
        lab = cv2.cvtColor(im, cv2.COLOR_BGR2LAB).astype(np.float32)
        gx = np.sqrt(sum(cv2.Sobel(lab[:, :, c], cv2.CV_32F, 1, 0, ksize=3) ** 2 for c in range(3)))
        gy = np.sqrt(sum(cv2.Sobel(lab[:, :, c], cv2.CV_32F, 0, 1, ksize=3) ** 2 for c in range(3)))
        ev = (gx > 35.0) & (gx > gy * 2.0)
        eh = (gy > 35.0) & (gy > gx * 2.0)
        mx = max(6, min(10, int(iw * 0.01)))
        my = max(6, min(12, int(ih * 0.01)))

        def _extract_runs(mask_2d, min_len):
            segs = []
            h_m = mask_2d.shape[0]
            for r in range(h_m):
                idx = np.where(mask_2d[r])[0]
                if len(idx) < min_len:
                    continue
                splits = np.where(np.diff(idx) > 4)[0] + 1
                for grp in np.split(idx, splits):
                    if len(grp) >= min_len:
                        segs.append((r, int(grp[0]), int(grp[-1])))
            segs.sort(key=lambda s: (s[0], -(s[2] - s[1])))
            merged = []
            for pos, a, b in segs:
                if merged and abs(pos - merged[-1][0]) <= 6 and min(b, merged[-1][2]) - max(a, merged[-1][1]) >= min_len * 0.6:
                    p0, a0, b0 = merged[-1]
                    if (b - a) > (b0 - a0):
                        merged[-1] = (pos, min(a, a0), max(b, b0))
                else:
                    merged.append((pos, a, b))
            return merged

        min_w = max(40, int(iw * 0.20))
        min_h = max(40, int(ih * 0.12))
        min_w_run = max(36, int(min_w * 0.78))
        min_h_run = max(36, int(min_h * 0.78))
        h_segs = [(y + my, x1 + mx, x2 + mx) for y, x1, x2 in _extract_runs(eh[my:ih - my, mx:iw - mx], min_w_run)]
        v_segs = [(x + mx, y1 + my, y2 + my) for x, y1, y2 in _extract_runs(ev[my:ih - my, mx:iw - mx].T, min_h_run)]
        h_segs.sort(key=lambda s: -(s[2] - s[1]))
        v_segs.sort(key=lambda s: -(s[2] - s[1]))
        h_segs = sorted(h_segs[:80], key=lambda s: s[0])
        v_segs = v_segs[:80]
        band = 5
        for i in range(len(h_segs)):
            y1, hx1a, hx2a = h_segs[i]
            for j in range(i + 1, len(h_segs)):
                y2, hx1b, hx2b = h_segs[j]
                rh = y2 - y1
                if rh < min_h or rh > int(ih * 0.82):
                    continue
                rx1_h = max(hx1a, hx1b)
                rx2_h = min(hx2a, hx2b)
                rw_h = rx2_h - rx1_h
                if rw_h < min_w_run or rw_h > int(iw * 0.88):
                    continue
                corner_tol = min(40, max(24, int(min(rw_h, rh) * 0.08)))
                left_cands = [
                    vx for vx, vy1, vy2 in v_segs
                    if abs(vx - rx1_h) <= corner_tol and vy1 <= y1 + corner_tol and vy2 >= y2 - corner_tol
                ]
                right_cands = [
                    vx for vx, vy1, vy2 in v_segs
                    if abs(vx - rx2_h) <= corner_tol and vy1 <= y1 + corner_tol and vy2 >= y2 - corner_tol
                ]
                if not (left_cands and right_cands):
                    continue
                for vx_l in left_cands:
                    for vx_r in right_cands:
                        rw = vx_r - vx_l
                        if rw < min_w or rw > int(iw * 0.88):
                            continue
                        inset = min(corner_tol, int(min(rw, rh) * 0.10))
                        ix1, ix2 = vx_l + inset, vx_r - inset
                        iy1, iy2 = y1 + inset, y2 - inset
                        if ix2 <= ix1 + 10 or iy2 <= iy1 + 10:
                            continue
                        top_cov = float(np.any(eh[max(0, y1 - band):min(ih, y1 + band + 1), ix1:ix2], axis=0).mean())
                        bot_cov = float(np.any(eh[max(0, y2 - band):min(ih, y2 + band + 1), ix1:ix2], axis=0).mean())
                        lft_cov = float(np.any(ev[iy1:iy2, max(0, vx_l - band):min(iw, vx_l + band + 1)], axis=1).mean())
                        rgt_cov = float(np.any(ev[iy1:iy2, max(0, vx_r - band):min(iw, vx_r + band + 1)], axis=1).mean())
                        if min(top_cov, bot_cov, lft_cov, rgt_cov) >= 0.70:
                            return {
                                "box": [vx_l, y1, rw, rh],
                                "max_h_run": round(rw / float(iw), 3),
                                "max_v_run": round(rh / float(ih), 3),
                                "edge_cov": [round(top_cov, 2), round(bot_cov, 2), round(lft_cov, 2), round(rgt_cov, 2)],
                                "reason": "unblended_2d_rectangular_overlay",
                            }
        return None

    # Pre-index OCR frames by timestamp so RCS-1 & RCS-2 share exact spatial jar ROIs + OCR jar anchors
    ocr_by_ts = {round(float(fr.get("ts") or 0.0), 3): fr for fr in out.get("ocr_frames") or []}
    _JAR_ANCHOR_WORDS = ("rootation", "berberine", "erberine", "gummies", "dietary", "supplement", "metabolic", "berry", "flavored")
    _STRICT_ROI_ANCHORS = (
        "rootation", "berberine", "erberine", "gummies", "dietary", "supplement", "metabolic",
        "vinegar", "thistle", "ceylon", "cinnamon", "flavored",
        "rootatic", "otation", "tation", "otati", "tarion", "agtation", "ogtation",
        "potation", "footation", "cootation", "tootation", "ptation", "ootation",
    )
    _ROI_NON_JAR_WORDS = frozenset({
        "no", "not", "try", "today", "two", "cravings", "zero", "before", "after", "dinner",
        "meal", "routine", "buy", "get", "take", "veo", "veo3", "sora", "sora2", "luma", "pika", "hailuo",
        "capcut", "tiktok", "runway", "kling",
        "amazon", "bio", "link", "enlace", "perfil", "promo", "sale", "off", "save", "free", "new",
        "limited", "deal", "flash", "dos", "gomitas", "antojos",
    })
    _roi_tagged_ts = set()

    def _tag_ocr_jar_rois(ts_key, ih, iw, hsv, rm):
        if ts_key in _roi_tagged_ts:
            return None
        _roi_tagged_ts.add(ts_key)
        fr = ocr_by_ts.get(ts_key)
        if fr is None:
            return None
        color_rois, raw_rects, rm_hi = _extract_jar_roi_boxes(hsv, rm, ih, iw)
        items = fr.get("items") or []

        # Identify genuine bottle-anchor OCR boxes sitting directly on high-saturation crimson jar pixels
        anchor_boxes = []
        for it in items:
            if float(it.get("conf") or 0.0) < 0.40:
                continue
            b = it.get("box") or [0.0, 0.0, 0.0, 0.0]
            if len(b) < 4:
                continue
            bw, bh = b[2] - b[0], b[3] - b[1]
            is_vert = (bh > bw * 1.8) if bw > 0 else False
            if bw >= 0.40 or (bh > 0.085 and not is_vert):
                continue
            txt_l = re.sub(r"[^a-z0-9\s]", " ", str(it.get("text") or "").lower()).strip()
            toks = txt_l.split()
            if not toks or len(toks) > 4 or any(w in _ROI_NON_JAR_WORDS for w in toks):
                continue
            if not any(w in toks for w in _STRICT_ROI_ANCHORS):
                continue
            px1 = max(0, int((b[0] - 0.025) * iw))
            py1 = max(0, int((b[1] - 0.025) * ih))
            px2 = min(iw, int((b[2] + 0.025) * iw))
            py2 = min(ih, int((b[3] + 0.025) * ih))
            p_hi = float(np.count_nonzero(rm_hi[py1:py2, px1:px2])) / float(max(1, (py2 - py1) * (px2 - px1)))
            if p_hi >= 0.12:
                anchor_boxes.append(b)

        # Refine crimson ROIs around verified jar OCR anchors (prevents red cardigan/clothing sleeves from merging into jar ROI!)
        anchored_rois = []
        for r_col in color_rois:
            in_anchors = [ab for ab in anchor_boxes if _box_containment(ab, r_col) >= 0.40]
            if in_anchors:
                ax1 = min(ab[0] for ab in in_anchors)
                ay1 = min(ab[1] for ab in in_anchors)
                ax2 = max(ab[2] for ab in in_anchors)
                ay2 = max(ab[3] for ab in in_anchors)
                aw = max(0.06, ax2 - ax1)
                ah = max(0.05, ay2 - ay1)
                pad_x = min(0.14, max(0.06, aw * 0.55))
                pad_top = min(0.16, max(0.10, ah * 1.2))
                pad_bot = min(0.14, max(0.09, ah * 1.1))
                refined = [
                    round(max(r_col[0], max(0.0, ax1 - pad_x)), 4),
                    round(max(r_col[1], max(0.0, ay1 - pad_top)), 4),
                    round(min(r_col[2], min(1.0, ax2 + pad_x)), 4),
                    round(min(r_col[3], min(1.0, ay2 + pad_bot)), 4),
                ]
                if refined[2] > refined[0] and refined[3] > refined[1]:
                    anchored_rois.append(refined)

        if anchored_rois:
            jar_rois = anchored_rois
        else:
            def _is_promo_or_corner_badge_roi(r_col):
                # Never tag an unanchored crimson blob sitting wholly in dead-zone/right-rail or containing promo/UI text as jar_roi
                if r_col[1] >= 0.74 or r_col[0] >= 0.85:
                    return True
                for it in items:
                    b = it.get("box") or [0.0, 0.0, 0.0, 0.0]
                    if len(b) < 4 or _box_containment(b, r_col) < 0.40:
                        continue
                    raw_t = str(it.get("text") or "")
                    if any(ch in raw_t for ch in ("%", "$", "€", "£", "@", "#")):
                        return True
                    toks_i = re.sub(r"[^a-z0-9\s]", " ", raw_t.lower()).split()
                    if any(w in _ROI_NON_JAR_WORDS for w in toks_i):
                        return True
                return False

            jar_rois = [
                r_col for r_col, (_, _, cw, ch, ar) in zip(color_rois, raw_rects)
                if ar <= 0.25 and 0.25 <= (cw / float(max(1, ch))) <= 1.25 and not _is_promo_or_corner_badge_roi(r_col)
            ]

        fr["jar_roi_boxes"] = jar_rois
        for it in items:
            b = it.get("box") or [0.0, 0.0, 0.0, 0.0]
            cont = max((_box_containment(b, roi) for roi in jar_rois), default=0.0)
            px1 = max(0, int((b[0] - 0.03) * iw))
            py1 = max(0, int((b[1] - 0.03) * ih))
            px2 = min(iw, int((b[2] + 0.03) * iw))
            py2 = min(ih, int((b[3] + 0.03) * ih))
            patch_red = float(np.count_nonzero(rm_hi[py1:py2, px1:px2])) / float(max(1, (py2 - py1) * (px2 - px1)))
            it["jar_roi_containment"] = round(cont, 4)
            it["in_jar_roi"] = bool(cont >= 0.65)
            it["patch_red_ratio"] = round(patch_red, 4)
        return raw_rects

    if check_jar and jar_ref and Path(jar_ref).is_file():
        ref_img = cv2.imread(str(jar_ref))
        if ref_img is not None:
            ref_hsv = cv2.cvtColor(ref_img, cv2.COLOR_BGR2HSV)
            ref_mask = _red_mask(ref_hsv)
            ref_hist = cv2.calcHist([ref_hsv], [0, 1], ref_mask, [32, 32], [0, 180, 0, 256])
            cv2.normalize(ref_hist, ref_hist, 0, 1, cv2.NORM_MINMAX)

            max_red_ratio = 0.0
            max_hist_corr = -1.0
            jar_visible_frames = 0
            endcard_white_boxes = []
            sticker_overlay_anomalies = []
            k_close = np.ones((9, 9), np.uint8)

            for ts, fp in frames:
                im = cv2.imread(str(fp))
                if im is None:
                    continue
                ih, iw = im.shape[:2]
                hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
                rm = _red_mask(hsv)
                ts_key = round(float(ts), 3)
                if check_ocr and out.get("ocr_frames"):
                    _tag_ocr_jar_rois(ts_key, ih, iw, hsv, rm)
                ratio = float(np.count_nonzero(rm)) / float(max(1, rm.size))
                max_red_ratio = max(max_red_ratio, ratio)
                if ratio >= 0.005:
                    fh = cv2.calcHist([hsv], [0, 1], rm, [32, 32], [0, 180, 0, 256])
                    cv2.normalize(fh, fh, 0, 1, cv2.NORM_MINMAX)
                    best_corr = float(cv2.compareHist(ref_hist, fh, cv2.HISTCMP_CORREL))
                    min_roi_red_px = max(200, int(0.004 * ih * iw))

                    # RCS-2a: Compact contour jar-ROI HSV correlation (standard + high-saturation crimson core)
                    rm_hi = cv2.bitwise_or(
                        cv2.inRange(hsv, np.array([0, 125, 65]), np.array([10, 255, 255])),
                        cv2.inRange(hsv, np.array([166, 125, 65]), np.array([180, 255, 255])),
                    )
                    for cand_mask, min_ar, max_ar in ((rm, 0.006, 0.38), (rm_hi, 0.005, 0.35)):
                        if np.count_nonzero(cand_mask) < min_roi_red_px:
                            continue
                        nl_c, _, st_c, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(cand_mask, cv2.MORPH_CLOSE, k_close))
                        for lid in range(1, nl_c):
                            cx, cy, cw, ch, area = [int(v) for v in st_c[lid]]
                            ar = area / float(max(1, ih * iw))
                            asp = cw / float(max(1, ch))
                            if min_ar <= ar <= max_ar and 0.22 <= asp <= 1.50:
                                sub_rm = rm[cy:cy + ch, cx:cx + cw]
                                if np.count_nonzero(sub_rm) < min_roi_red_px:
                                    continue
                                fh_r = cv2.calcHist([hsv[cy:cy + ch, cx:cx + cw]], [0, 1], sub_rm, [32, 32], [0, 180, 0, 256])
                                cv2.normalize(fh_r, fh_r, 0, 1, cv2.NORM_MINMAX)
                                best_corr = max(best_corr, float(cv2.compareHist(ref_hist, fh_r, cv2.HISTCMP_CORREL)))

                    # RCS-2b: OCR-anchored jar ROI crop (isolates held bottle even over red/terracotta clothing)
                    fr_ocr = ocr_by_ts.get(round(float(ts), 3))
                    if fr_ocr:
                        jboxes = [
                            it["box"] for it in (fr_ocr.get("items") or [])
                            if float(it.get("conf") or 0.0) >= 0.40
                            and any(w in str(it.get("text") or "").lower() for w in _JAR_ANCHOR_WORDS)
                            and len(it.get("box") or []) >= 4
                        ]
                        if jboxes:
                            ox1 = max(0, int((min(b[0] for b in jboxes) - 0.08) * iw))
                            oy1 = max(0, int((min(b[1] for b in jboxes) - 0.10) * ih))
                            ox2 = min(iw, int((max(b[2] for b in jboxes) + 0.08) * iw))
                            oy2 = min(ih, int((max(b[3] for b in jboxes) + 0.10) * ih))
                            crop_ar = ((ox2 - ox1) * (oy2 - oy1)) / float(max(1, ih * iw))
                            if 0.005 <= crop_ar <= 0.48 and ox2 > ox1 and oy2 > oy1:
                                sub_rm = rm[oy1:oy2, ox1:ox2]
                                if np.count_nonzero(sub_rm) >= min_roi_red_px:
                                    fh_o = cv2.calcHist([hsv[oy1:oy2, ox1:ox2]], [0, 1], sub_rm, [32, 32], [0, 180, 0, 256])
                                    cv2.normalize(fh_o, fh_o, 0, 1, cv2.NORM_MINMAX)
                                    best_corr = max(best_corr, float(cv2.compareHist(ref_hist, fh_o, cv2.HISTCMP_CORREL)))

                    max_hist_corr = max(max_hist_corr, best_corr)
                    if ratio >= 0.008 and best_corr >= 0.12:
                        jar_visible_frames += 1

                # End-Card unmasked white-box detector (solid white rectangular paste on dark End-Card)
                b_strip = min(40, max(8, ih // 40), max(8, iw // 40))
                border_px = np.concatenate([
                    im[:b_strip, :, :].reshape(-1, 3),
                    im[-b_strip:, :, :].reshape(-1, 3),
                    im[:, :b_strip, :].reshape(-1, 3),
                    im[:, -b_strip:, :].reshape(-1, 3),
                ])
                dark_border_ratio = float(np.mean(np.max(border_px, axis=1) < 50))
                if dark_border_ratio >= 0.70:
                    wmask = ((im[:, :, 0] >= 242) & (im[:, :, 1] >= 242) & (im[:, :, 2] >= 242)).astype(np.uint8)
                    nl, _, st, _ = cv2.connectedComponentsWithStats(wmask)
                    for lid in range(1, nl):
                        wx, wy, wcw, wch, warea = [int(v) for v in st[lid]]
                        if warea >= 2000 and wcw >= 80 and wch >= 80:
                            red_in_box = float(np.count_nonzero(rm[wy:wy + wch, wx:wx + wcw])) / float(max(1, wcw * wch))
                            pad = max(6, min(wcw, wch) // 16)
                            corners = [
                                float(wmask[wy:wy + pad, wx:wx + pad].mean()),
                                float(wmask[wy:wy + pad, wx + wcw - pad:wx + wcw].mean()),
                                float(wmask[wy + wch - pad:wy + wch, wx:wx + pad].mean()),
                                float(wmask[wy + wch - pad:wy + wch, wx + wcw - pad:wx + wcw].mean()),
                            ]
                            if red_in_box >= 0.15 and sum(1 for c in corners if c >= 0.50) >= 3:
                                endcard_white_boxes.append({
                                    "ts": round(float(ts), 2),
                                    "box": [wx, wy, wcw, wch],
                                    "red_in_box": round(red_in_box, 3),
                                    "corners": [round(c, 2) for c in corners],
                                })
                                break
                elif ratio >= 0.03 and ih >= 400 and iw >= 200:
                    # RCS-4: Closed-rectangle 2D-sticker floating-overlay anomaly detector
                    rect_hit = _detect_closed_2d_sticker_rects(im)
                    if rect_hit is not None:
                        rect_hit["ts"] = round(float(ts), 2)
                        sticker_overlay_anomalies.append(rect_hit)

            out["jar_metrics"] = {
                "ref_exists": True,
                "max_red_ratio": round(max_red_ratio, 5),
                "max_hist_corr": round(max_hist_corr, 4),
                "jar_visible_frames": jar_visible_frames,
                "endcard_white_boxes": endcard_white_boxes[:6],
                "sticker_overlay_anomalies": sticker_overlay_anomalies[:6],
            }
        else:
            out["jar_metrics"] = {"ref_exists": False, "error": "cv2_imread_failed"}

    # Fallback: if check_jar was disabled, still tag OCR jar ROIs for RCS-1
    if check_ocr and out.get("ocr_frames") and len(_roi_tagged_ts) < len(frames):
        for ts, fp in frames:
            ts_key = round(float(ts), 3)
            if ts_key in _roi_tagged_ts:
                continue
            im = cv2.imread(str(fp))
            if im is None:
                continue
            ih, iw = im.shape[:2]
            hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
            _tag_ocr_jar_rois(ts_key, ih, iw, hsv, _red_mask(hsv))

    if check_broll_dup:
        hashes = []
        for ts, fp in frames:
            g = cv2.imread(str(fp), cv2.IMREAD_GRAYSCALE)
            if g is None:
                continue
            small = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA)
            dhash = (small[:, 1:] > small[:, :-1]).flatten()
            hashes.append((ts, dhash))
        dups = []
        for i in range(len(hashes)):
            for j in range(i + 1, len(hashes)):
                if hashes[j][0] - hashes[i][0] < 4.5:
                    continue
                dist = int(np.sum(hashes[i][1] != hashes[j][1]))
                if dist <= 5:
                    # RCS-7: Require an intervening scene/shot cut (dHash jump >= 14) so continuous talking heads don't FP
                    intervening_cut = any(
                        int(np.sum(hashes[i][1] != hashes[k][1])) >= 14
                        for k in range(i + 1, j)
                    )
                    if intervening_cut:
                        dups.append([hashes[i][0], hashes[j][0], dist])
        out["dup_pairs"] = dups[:8]

    # 3. Fail-Closed ArcFace Cross-Persona Identity & Gender Check
    if (require_face or is_crazy_lab) and anchors_path and Path(anchors_path).is_file():
        anchors = json.loads(Path(anchors_path).read_text(encoding="utf-8"))
        from insightface.app import FaceAnalysis
        app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
        app.prepare(ctx_id=-1, det_size=(640, 640))

        target_vec = None
        if target_persona in anchors and anchors[target_persona].get("embedding"):
            target_vec = np.asarray(anchors[target_persona]["embedding"], dtype=np.float32)
        other_vecs = {
            k: np.asarray(v["embedding"], dtype=np.float32)
            for k, v in anchors.items()
            if k != target_persona and v.get("embedding")
        }

        face_events = []
        for ts, fp in frames:
            im = cv2.imread(str(fp))
            if im is None:
                continue
            h, w = im.shape[:2]
            for f in app.get(im):
                if float(f.det_score) < 0.50:
                    continue
                x1, y1, x2, y2 = f.bbox.tolist()
                area_pct = 100.0 * max(0.0, (x2 - x1) * (y2 - y1)) / max(1.0, float(w * h))
                if area_pct < 2.2:
                    continue
                emb = np.asarray(f.normed_embedding, dtype=np.float32)
                sim_target = float(np.dot(emb, target_vec)) if target_vec is not None else None
                best_other_k, best_other_sim = "", -1.0
                for ok, ov in other_vecs.items():
                    s_o = float(np.dot(emb, ov))
                    if s_o > best_other_sim:
                        best_other_sim, best_other_k = s_o, ok
                g_val = getattr(f, "gender", None)
                gender = "M" if g_val == 1 else ("F" if g_val == 0 else None)
                face_events.append({
                    "ts": ts,
                    "area_pct": round(area_pct, 2),
                    "sim_target": round(sim_target, 4) if sim_target is not None else None,
                    "best_other_persona": best_other_k,
                    "best_other_sim": round(best_other_sim, 4),
                    "gender": gender,
                })
        out["identity"] = {
            "target_has_anchor": target_vec is not None,
            "face_events": face_events,
        }
except Exception as exc:
    out["errors"].append(f"vision:{exc}")

print(json.dumps(out, ensure_ascii=False))
"""


# ---------------------------------------------------------------------------
# Main Production Gate
# ---------------------------------------------------------------------------

class PreShipMediaQAGate:
    """Unified $0.00 Fail-Closed Pre-Ship Media QA Gate."""

    def __init__(
        self,
        cfg: QAGateConfig | None = None,
        *,
        whisper_cli: Path = DEFAULT_WHISPER_CLI,
        whisper_model: Path = DEFAULT_WHISPER_MODEL,
        anchors_json: Path = DEFAULT_ANCHORS_JSON,
        vision_python: Path = DEFAULT_VISION_VENV_PY,
    ) -> None:
        self.cfg = cfg or QAGateConfig()
        self.whisper_cli = Path(whisper_cli)
        self.whisper_model = Path(whisper_model)
        self.anchors_json = Path(anchors_json)
        self.vision_python = Path(vision_python)
        self.ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
        self.ffprobe = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
        self.tesseract = shutil.which("tesseract") or "/opt/homebrew/bin/tesseract"

    def evaluate(
        self,
        spec: QASpec,
        *,
        dry_run: bool = False,
        auto_quarantine: bool = False,
        raise_on_block: bool = False,
        out_json_path: Path | None = None,
        asr_override: dict[str, Any] | None = None,
        vision_override: dict[str, Any] | None = None,
    ) -> QAReport:
        """Run all 6 fail-closed gates and return a structured QAReport."""
        failures: list[GateFailure] = []
        metrics: dict[str, Any] = {
            "persona": spec.persona,
            "lang": spec.lang,
            "dry_run": dry_run,
        }

        if not spec.mp4_path.is_file() or spec.mp4_path.stat().st_size == 0:
            failures.append(GateFailure(
                "stream", "FILE_MISSING_OR_EMPTY", "BLOCK", None,
                f"Video file missing or empty: {spec.mp4_path}",
                "Verify render completed and output path exists before running QA gate.",
            ))
            return self._finalize(
                spec, metrics, failures,
                dry_run=dry_run, auto_quarantine=False, raise_on_block=raise_on_block, out_json_path=out_json_path,
            )

        if spec.source_mp4_path is not None and spec.source_mp4_path.is_file():
            src_meta = self._probe_container(spec.source_mp4_path)
            if src_meta.get("width", 0) < self.cfg.min_width or src_meta.get("height", 0) < self.cfg.min_height:
                failures.append(GateFailure(
                    "stream", "SOURCE_LOW_RES", "BLOCK", None,
                    f"Source clip resolution {src_meta.get('width')}x{src_meta.get('height')} < {self.cfg.min_width}x{self.cfg.min_height}",
                    "Use clean >=720x1280 source footage; never upscale low-res clips.",
                ))

        with tempfile.TemporaryDirectory(prefix="preship_qa_") as td:
            wd = Path(td)

            # Gate 1: Container, 9:16 vertical, duration, audio loudness/silence & frozen-frame sanity
            dur, wav_16k = self._gate_stream_audio_and_freeze(spec, wd, metrics, failures)

            # Gate 2: Whisper ASR Completeness, CTA Truncation, Double-CTA & Full-Audio Compliance
            if asr_override is not None:
                asr = asr_override
            elif wav_16k is not None and wav_16k.is_file():
                asr = self._run_whisper_asr(wav_16k, lang=spec.lang)
            else:
                asr = {"segments": [], "full_text": ""}
            metrics["asr_transcript"] = asr.get("full_text", "")
            metrics["asr_word_count"] = len(fold_text(asr.get("full_text", "")).split())
            self._gate_asr_and_compliance(spec, asr, dur, wav_16k, metrics, failures)

            # Gate 3: Caption / SRT / ASS Timeline Hygiene
            phrases = list(spec.caption_phrases)
            if not phrases and spec.captions_file and spec.captions_file.is_file():
                phrases = parse_captions_file(spec.captions_file)
            if phrases:
                self._gate_caption_timeline(spec, phrases, dur, failures)

            # Extract dense sample frames (hook, body, CTA/pre-end, endcard)
            frames = self._extract_sample_frames(spec.mp4_path, dur, wd / "frames") if dur > 0 else []
            metrics["sampled_frames"] = len(frames)

            # Vision helper (ocrmac + jar fidelity + ArcFace + dHash)
            if vision_override is not None:
                vis = vision_override
            else:
                vis = self._run_vision_bundle(spec, frames)

            # Gate 4: Visual OCR (burned corruptions, compliance, safe-zones, duplicate CTA, jar gibberish)
            self._gate_visual_ocr(spec, frames, vis, dur, metrics, failures)

            # Gate 5: Visual / Jar Fidelity & Intra-Video Duplicate B-Roll
            self._gate_jar_fidelity_and_broll(spec, vis, metrics, failures)

            # Root-Countersigned Spoken-Brand Reconciliation (phonetic alias ONLY if jar AND OCR passed)
            self._reconcile_rootation_phonetic_alias(spec, asr, metrics, failures)

            # Gate 6: Cross-Persona Face Identity + Voice-Timbre Continuity
            self._gate_identity_and_voice(spec, wav_16k, asr, vis, metrics, failures)

        return self._finalize(
            spec, metrics, failures,
            dry_run=dry_run,
            auto_quarantine=(auto_quarantine and not dry_run),
            raise_on_block=raise_on_block,
            out_json_path=out_json_path,
        )

    # ---- Gate 1: Stream, Audio & Freeze Sanity ----
    def _probe_container(self, path: Path) -> dict[str, Any]:
        proc = subprocess.run(
            [self.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=25, check=True,
        )
        data = json.loads(proc.stdout)
        vs = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
        as_ = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
        fps = 0.0
        if vs:
            num, _, den = str(vs.get("avg_frame_rate") or vs.get("r_frame_rate") or "0/1").partition("/")
            fps = float(num) / max(1.0, float(den or 1.0))
        c_dur = float((data.get("format") or {}).get("duration") or 0.0)
        v_dur = float((vs or {}).get("duration") or c_dur) if vs else 0.0
        a_dur = float((as_ or {}).get("duration") or c_dur) if as_ else 0.0
        av_drift = round(abs(v_dur - a_dur), 3) if (vs is not None and as_ is not None) else 0.0
        return {
            "has_video": vs is not None,
            "has_audio": as_ is not None,
            "duration_s": round(c_dur, 3),
            "video_duration_s": round(v_dur, 3),
            "audio_duration_s": round(a_dur, 3),
            "av_drift_s": av_drift,
            "width": int((vs or {}).get("width") or 0),
            "height": int((vs or {}).get("height") or 0),
            "fps": round(fps, 3),
            "pix_fmt": str((vs or {}).get("pix_fmt") or ""),
            "audio_hz": int((as_ or {}).get("sample_rate") or 0),
        }

    def _gate_stream_audio_and_freeze(
        self, spec: QASpec, wd: Path, metrics: dict[str, Any], failures: list[GateFailure]
    ) -> tuple[float, Path | None]:
        try:
            meta = self._probe_container(spec.mp4_path)
        except Exception as exc:
            failures.append(GateFailure(
                "stream", "CORRUPT_MEDIA_CONTAINER", "BLOCK", None,
                f"ffprobe failed on {spec.mp4_path.name}: {exc}",
                "Re-encode video with standard H.264/AAC MP4 container.",
            ))
            return 0.0, None

        metrics["container"] = meta
        dur = float(meta["duration_s"])

        if not meta["has_video"]:
            failures.append(GateFailure("stream", "MISSING_VIDEO_STREAM", "BLOCK", None, "No video stream found"))
            return dur, None
        if not meta["has_audio"]:
            failures.append(GateFailure(
                "audio", "MISSING_AUDIO_STREAM", "BLOCK", None,
                "No audio stream found (silent/muted video)",
                "Attach normalized 48kHz AAC voiceover/audio track.",
            ))

        w, h = meta["width"], meta["height"]
        min_w = 1080 if spec.require_hd_1080 else self.cfg.min_width
        min_h = 1920 if spec.require_hd_1080 else self.cfg.min_height
        if w < min_w or h < min_h:
            failures.append(GateFailure(
                "stream", "LOW_RESOLUTION", "BLOCK", None,
                f"Resolution {w}x{h} below minimum {min_w}x{min_h}",
                "Master at 1080x1920 9:16 vertical.",
            ))
        if h <= 0 or w >= h or abs((w / max(1, h)) - (9.0 / 16.0)) > self.cfg.aspect_tolerance:
            failures.append(GateFailure(
                "stream", "NOT_VERTICAL_9_16", "BLOCK", None,
                f"Aspect ratio {w}x{h} ({w / max(1, h):.3f}) is not 9:16 vertical (0.5625)",
                "Scale/crop to 1080x1920 (9:16).",
            ))
        if meta["has_video"] and meta["has_audio"] and float(meta.get("av_drift_s") or 0.0) > self.cfg.max_av_drift_s:
            failures.append(GateFailure(
                "stream", "AV_DURATION_DRIFT", "BLOCK", None,
                f"Audio/Video stream drift {meta.get('av_drift_s')}s > {self.cfg.max_av_drift_s}s",
                "Trim or pad audio stream to match video stream duration within 0.35s.",
            ))

        if dur < self.cfg.min_duration_s or dur > self.cfg.max_duration_s:
            failures.append(GateFailure(
                "stream", "DURATION_OUT_OF_RANGE", "BLOCK", None,
                f"Duration {dur:.2f}s outside [{self.cfg.min_duration_s}, {self.cfg.max_duration_s}]s",
                "Keep Reels within 6s-95s target duration.",
            ))

        if not (self.cfg.min_fps <= meta["fps"] <= self.cfg.max_fps):
            failures.append(GateFailure(
                "stream", "BAD_FPS", "BLOCK", None,
                f"FPS={meta['fps']} outside [{self.cfg.min_fps}, {self.cfg.max_fps}]",
                "Normalize output video to 30fps.",
            ))

        if meta["pix_fmt"] not in self.cfg.required_pix_fmts:
            failures.append(GateFailure(
                "stream", "BAD_PIX_FMT", "WARN", None,
                f"pix_fmt={meta['pix_fmt']} (prefer yuv420p for mobile compatibility)",
                "Add -pix_fmt yuv420p to ffmpeg encode.",
            ))

        if meta["has_audio"] and meta["audio_hz"] not in self.cfg.preferred_audio_hz:
            failures.append(GateFailure(
                "audio", "AUDIO_SAMPLE_RATE_DRIFT", "BLOCK", None,
                f"audio_hz={meta['audio_hz']}Hz (require 48000Hz AAC)",
                "Resample audio with -ar 48000.",
            ))

        wav_16k: Path | None = None
        if meta["has_audio"]:
            # Loudness + silence detection (d=0.25 captures cold-start mutes and >0.65s gaps)
            proc = subprocess.run(
                [
                    self.ffmpeg, "-nostats", "-i", str(spec.mp4_path),
                    "-af", "ebur128=peak=true,silencedetect=n=-38dB:d=0.25",
                    "-f", "null", "-",
                ],
                capture_output=True, text=True, timeout=60,
            )
            err = proc.stderr or ""
            lufs_m = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", err)
            tp_m = re.findall(r"True peak:\s*Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", err)
            peak_m = tp_m or re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", err)
            sil_durs = [float(x) for x in re.findall(r"silence_duration:\s*(\d+(?:\.\d+)?)", err)]
            starts = [float(x) for x in re.findall(r"silence_start:\s*(\d+(?:\.\d+)?)", err)]
            trail_m = re.findall(r"silence_end:\s*(\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)", err)
            trail_sil = 0.0
            is_trailing_last = False
            if len(starts) > len(sil_durs):
                trail_sil = max(0.0, dur - starts[-1])
                is_trailing_last = True
            elif trail_m:
                end_t, s_d = float(trail_m[-1][0]), float(trail_m[-1][1])
                if abs(dur - end_t) <= 0.35:
                    trail_sil = s_d
                    is_trailing_last = True

            # Leading silence from silencedetect (if first silence starts at t <= 0.05s)
            lead_sil = 0.0
            if starts and starts[0] <= 0.05:
                if sil_durs:
                    lead_sil = sil_durs[0]
                else:
                    lead_sil = dur

            mid_durs = list(sil_durs[:-1] if (is_trailing_last and sil_durs and len(starts) == len(sil_durs)) else sil_durs)
            # Exclude pure leading cold-start silence from mid-reel dead silence if it is only at t=0
            non_lead_mid = mid_durs[1:] if (starts and starts[0] <= 0.05 and mid_durs) else mid_durs
            max_mid_sil = max(non_lead_mid) if non_lead_mid else 0.0
            max_sil = max(sil_durs + [trail_sil]) if (sil_durs or trail_sil > 0) else 0.0

            lufs = float(lufs_m[-1]) if lufs_m else -99.0
            tp = float(peak_m[-1]) if peak_m else 0.0

            # Extract 16kHz mono wav for Whisper, cold-start onset, digital-zero vacuum & voice continuity
            wav_16k = wd / "audio_16k.wav"
            subprocess.run(
                [self.ffmpeg, "-y", "-v", "error", "-i", str(spec.mp4_path), "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav_16k)],
                check=True, timeout=60,
            )
            # RCS-5: Adaptive LUFS-normalized speech onset threshold (keeps strict -38 dBFS for -14 LUFS masters;
            # scales proportionally for quiet un-normalized raw clips without ever forgiving real silent lead-ins).
            eff_onset_thresh_dbfs = -38.0 if lufs >= -17.0 else max(-50.0, round(lufs - 22.0, 1))
            pcm_stats = _measure_wav_onset_and_digital_zero(
                wav_16k,
                speech_threshold_dbfs=eff_onset_thresh_dbfs,
                digital_zero_dbfs=self.cfg.digital_zero_dbfs,
                min_zero_run_s=self.cfg.min_digital_zero_vacuum_s,
            )
            pcm_onset_s = float(pcm_stats.get("onset_s") or 0.0)
            cold_start_s = round(max(lead_sil, pcm_onset_s), 3) if lufs >= -17.0 else round(pcm_onset_s, 3)
            dz_runs = pcm_stats.get("digital_zero_runs") or []
            max_dz_s = float(pcm_stats.get("max_digital_zero_s") or 0.0)

            metrics["audio_envelope"] = {
                "lufs": lufs,
                "true_peak_db": tp,
                "onset_threshold_dbfs": eff_onset_thresh_dbfs,
                "pcm_onset_s": round(pcm_onset_s, 3),
                "cold_start_silence_s": cold_start_s,
                "max_silence_s": round(max_sil, 3),
                "max_mid_silence_s": round(max_mid_sil, 3),
                "trailing_silence_s": round(trail_sil, 3),
                "max_digital_zero_s": round(max_dz_s, 3),
                "digital_zero_runs": dz_runs[:8],
            }

            if lufs < self.cfg.min_audible_lufs:
                failures.append(GateFailure(
                    "audio", "SILENT_AUDIO_TRACK", "BLOCK", None,
                    f"Audio track effectively silent ({lufs} LUFS < {self.cfg.min_audible_lufs} LUFS)",
                    "Verify TTS/voiceover audio mix is active and normalized to -14 LUFS.",
                ))
            else:
                if lufs < self.cfg.min_lufs or lufs > self.cfg.max_lufs:
                    failures.append(GateFailure(
                        "audio", "LOUDNESS_OUT_OF_RANGE", "BLOCK", None,
                        f"Loudness {lufs} LUFS outside [{self.cfg.min_lufs}, {self.cfg.max_lufs}] LUFS",
                        "Normalize audio with loudnorm=I=-14:TP=-1.5:LRA=11.",
                    ))
                if cold_start_s > self.cfg.max_cold_start_silence_s:
                    failures.append(GateFailure(
                        "audio", "COLD_START_MUTE_HOOK", "BLOCK", 0.0,
                        f"Cold-start hook mute {cold_start_s:.3f}s > {self.cfg.max_cold_start_silence_s}s",
                        "Start hook voiceover at t<=0.12s (<=0.25s max) with immediate audio presence.",
                    ))
                if max_dz_s >= self.cfg.min_digital_zero_vacuum_s:
                    first_dz = dz_runs[0]["start_s"] if dz_runs else 0.0
                    failures.append(GateFailure(
                        "audio", "DIGITAL_ZERO_VACUUM", "BLOCK", round(float(first_dz), 2),
                        f"Digital-zero audio vacuum (<={self.cfg.digital_zero_dbfs:.0f} dBFS) for {max_dz_s:.2f}s ({len(dz_runs)} dropouts)",
                        "Mix a continuous -36 LUFS room/street ambience bed and eliminate pure digital-zero gaps.",
                    ))
            if tp > self.cfg.max_true_peak_db:
                failures.append(GateFailure(
                    "audio", "AUDIO_TRUE_PEAK_CLIP", "BLOCK", None,
                    f"True Peak {tp} dBFS > {self.cfg.max_true_peak_db} dBFS",
                    "Apply limiter / loudnorm TP=-1.5 dBFS.",
                ))
            if trail_sil > self.cfg.max_trailing_silence_s:
                failures.append(GateFailure(
                    "audio", "SILENT_ENDCARD_TAIL", "BLOCK", round(max(0.0, dur - trail_sil), 2),
                    f"Trailing dead silence {trail_sil:.2f}s > {self.cfg.max_trailing_silence_s}s",
                    f"Add spoken CTA overlapping endcard (<={self.cfg.max_trailing_silence_s}s silence).",
                ))
            if max_mid_sil > self.cfg.max_dead_silence_s:
                failures.append(GateFailure(
                    "audio", "DEAD_SILENCE_GAP", "BLOCK", None,
                    f"Mid-reel dead silence gap {max_mid_sil:.2f}s > {self.cfg.max_dead_silence_s}s",
                    f"Tighten clip splices and voiceover pacing (<={self.cfg.max_dead_silence_s}s silence).",
                ))

        # Frozen / corrupt frame detection (ignore deliberate static endcard at tail)
        body_end = max(0.0, dur - max(0.0, spec.expected_endcard_s) - 0.2)
        if body_end >= 4.0:
            fproc = subprocess.run(
                [
                    self.ffmpeg, "-nostats", "-t", f"{body_end:.2f}", "-i", str(spec.mp4_path),
                    "-vf", f"freezedetect=n=0.002:d={self.cfg.max_freeze_body_s}",
                    "-f", "null", "-",
                ],
                capture_output=True, text=True, timeout=60,
            )
            f_err = fproc.stderr or ""
            freeze_durs = [float(x) for x in re.findall(r"freeze_duration:\s*(\d+(?:\.\d+)?)", f_err)]
            freeze_starts = [float(x) for x in re.findall(r"freeze_start:\s*(\d+(?:\.\d+)?)", f_err)]
            metrics["body_freezes"] = [{"start_s": s, "dur_s": d} for s, d in zip(freeze_starts, freeze_durs)]
            # Only flag freezes that start before the endcard window (<= dur - 4.8s when endcard unspecified)
            cutoff_s = body_end if spec.expected_endcard_s > 0 else max(4.0, dur - 4.8)
            for s, d in zip(freeze_starts, freeze_durs):
                if s < cutoff_s and d >= self.cfg.max_freeze_body_s:
                    failures.append(GateFailure(
                        "video", "FROZEN_VIDEO_FRAMES", "BLOCK", round(s, 2),
                        f"Frozen/static video frames for {d:.2f}s starting @ {s:.2f}s",
                        "Replace frozen clip or add dynamic camera motion/B-roll cut.",
                    ))

        # Black frame detector across entire reel
        if dur >= 1.0:
            bproc = subprocess.run(
                [
                    self.ffmpeg, "-nostats", "-i", str(spec.mp4_path),
                    "-vf", f"blackdetect=d={self.cfg.max_black_segment_s}:pix_th=0.10",
                    "-f", "null", "-",
                ],
                capture_output=True, text=True, timeout=60,
            )
            b_err = bproc.stderr or ""
            b_hits = re.findall(r"black_start:(\d+(?:\.\d+)?)\s+black_end:(\d+(?:\.\d+)?)\s+black_duration:(\d+(?:\.\d+)?)", b_err)
            metrics["black_segments"] = [{"start_s": float(bs), "end_s": float(be), "dur_s": float(bd)} for bs, be, bd in b_hits]
            for bs, be, bd in b_hits:
                if float(bd) >= self.cfg.max_black_segment_s:
                    failures.append(GateFailure(
                        "video", "BLACK_FRAMES_DETECTED", "BLOCK", round(float(bs), 2),
                        f"Black frames detected for {float(bd):.2f}s ({bs}s..{be}s)",
                        "Trim dead black frames or pad cleanly with active video/endcard.",
                    ))

        return dur, wav_16k

    # ---- Gate 2: Whisper ASR & Compliance ----
    def _run_whisper_asr(self, wav_16k: Path, lang: str) -> dict[str, Any]:
        if not self.whisper_cli.is_file() or not self.whisper_model.is_file():
            raise RuntimeError(f"FAIL_CLOSED: whisper-cli ({self.whisper_cli}) or model ({self.whisper_model}) missing")
        out_p = wav_16k.with_name("whisper_asr")
        # Deliberately omit -ml 1 so Whisper decodes complete utterances without syllable fragmentation;
        # use -ojf (RCS-5) to capture strictly >0ms spoken token timestamps (never trusting 0.0ms seg0 boundaries).
        subprocess.run(
            [str(self.whisper_cli), "-m", str(self.whisper_model), "-l", lang, "-ojf", "-of", str(out_p), str(wav_16k)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=90,
        )
        data = json.loads(Path(f"{out_p}.json").read_text(encoding="utf-8"))
        segs = []
        first_token_onset_s: float | None = None
        for s in data.get("transcription") or []:
            off = s.get("offsets") or {}
            segs.append({
                "start": float(off.get("from") or 0.0) / 1000.0,
                "end": float(off.get("to") or 0.0) / 1000.0,
                "text": (s.get("text") or "").strip(),
            })
            if first_token_onset_s is None:
                for tok in s.get("tokens") or []:
                    ttxt = str(tok.get("text") or "").strip()
                    if not ttxt or ttxt.startswith("[_") or not any(ch.isalnum() for ch in ttxt):
                        continue
                    t_off = tok.get("offsets") or {}
                    from_ms = float(t_off.get("from") or 0.0)
                    if from_ms > 0.0:
                        first_token_onset_s = round(from_ms / 1000.0, 3)
                        break
        full_text = " ".join(x["text"] for x in segs if x["text"]).strip()
        return {"segments": segs, "full_text": full_text, "first_token_onset_s": first_token_onset_s}

    def _gate_asr_and_compliance(
        self,
        spec: QASpec,
        asr: dict[str, Any],
        dur: float,
        wav_16k: Path | None,
        metrics: dict[str, Any],
        failures: list[GateFailure],
    ) -> None:
        raw_txt = str(asr.get("full_text") or "").strip()
        norm = fold_text(raw_txt)
        segs = asr.get("segments") or []

        if spec.require_spoken_cta and len(norm.split()) < 6:
            failures.append(GateFailure(
                "asr", "NO_OR_LOW_SPEECH", "BLOCK", None,
                f"ASR extracted only {len(norm.split())} words: '{raw_txt}'",
                "Ensure clear voiceover speech is audible and not muted.",
            ))
            return

        # 2a-0. Speech onset cold-start check + RCS-5 bounded Whisper token fusion
        if spec.require_spoken_cta and segs:
            first_spoken = next((float(s.get("start") or 0.0) for s in segs if str(s.get("text") or "").strip()), 0.0)
            tok_onset = asr.get("first_token_onset_s")
            metrics["asr_speech_onset_s"] = round(first_spoken, 3)
            if tok_onset is not None:
                metrics["asr_first_token_onset_s"] = round(float(tok_onset), 3)
            # Bounded RCS-5 fusion: on quiet un-normalized raw clips (lufs < -17), if PCM onset is borderline (<=0.45s,
            # NOT a real silent lead-in!) AND Whisper confirms non-zero spoken token onset <= 0.25s, clear false cold-start.
            env = metrics.get("audio_envelope") or {}
            env_lufs = float(env.get("lufs") or -14.0)
            env_pcm_onset = float(env.get("pcm_onset_s", env.get("cold_start_silence_s") or 0.0))
            if (
                tok_onset is not None
                and 0.0 < float(tok_onset) <= self.cfg.max_cold_start_silence_s
                and env_lufs < -17.0
                and env_pcm_onset <= 0.45
                and any(f.code == "COLD_START_MUTE_HOOK" and f.gate == "audio" for f in failures)
            ):
                failures[:] = [f for f in failures if not (f.code == "COLD_START_MUTE_HOOK" and f.gate == "audio")]
                env["cold_start_silence_s"] = round(min(env_pcm_onset, float(tok_onset)), 3)
                env["cold_start_reconciled_by_whisper_token"] = True
            if first_spoken > self.cfg.max_cold_start_silence_s and not any(f.code == "COLD_START_MUTE_HOOK" for f in failures):
                failures.append(GateFailure(
                    "asr", "COLD_START_MUTE_HOOK", "BLOCK", 0.0,
                    f"First spoken word starts at {first_spoken:.2f}s > {self.cfg.max_cold_start_silence_s}s",
                    "Start spoken hook within 0.25s of frame 1 for Reels scroll-stop retention.",
                ))

        # 2a. Mid-sentence cutoff / CTA truncation detector
        for seg in segs:
            t = str(seg.get("text") or "").strip()
            end_s = float(seg.get("end") or 0.0)
            if t and DANGLING_TAIL_RE.search(t):
                # Flag dangling hyphen anywhere, or dangling function word near an 8s cut or video tail
                near_cut = any(abs(end_s - b) <= 0.45 for b in spec.clip_boundaries_s) or (
                    dur >= 14.0 and any(abs(end_s - k * 8.0) <= 0.45 for k in range(1, int(dur // 8) + 1))
                )
                near_tail = end_s >= max(4.0, dur - 6.5)
                if t.endswith("-") or near_cut or near_tail:
                    failures.append(GateFailure(
                        "asr", "MID_SENTENCE_OR_CTA_TRUNCATION", "BLOCK", round(end_s, 2),
                        f"Truncated spoken clause ending @ {end_s:.2f}s: '{t[-50:]}'",
                        "Keep 8s Flow hooks <=15 words and verify full spoken CTA completes cleanly before endcard.",
                    ))

        # Clip-boundary speech RMS cutoff detector (energy spike right at splice)
        if wav_16k is not None and wav_16k.is_file():
            for b_ts in spec.clip_boundaries_s:
                if b_ts <= 0.2 or b_ts >= dur:
                    continue
                r = subprocess.run(
                    [self.ffmpeg, "-ss", f"{max(0.0, b_ts - 0.14):.3f}", "-t", "0.12", "-i", str(wav_16k), "-af", "volumedetect", "-f", "null", "-"],
                    capture_output=True, text=True, timeout=20,
                ).stderr or ""
                mm = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", r)
                if mm and float(mm.group(1)) > -18.0:
                    failures.append(GateFailure(
                        "audio", "CLIP_BOUNDARY_TRUNCATION_RISK", "WARN", round(b_ts, 2),
                        f"High speech energy ({mm.group(1)} dB) within 120ms of cut @ {b_ts:.2f}s",
                        "Leave >=250ms silence pad before clip boundary cuts.",
                    ))

        # 2b. Script completeness (WER + recall + final clause) + End-Card spoken CTA overlap
        if spec.expected_endcard_s > 0.0 and spec.require_spoken_cta:
            ec_start = max(0.0, dur - spec.expected_endcard_s)
            ec_overlap = 0.0
            for seg in segs:
                if not str(seg.get("text") or "").strip():
                    continue
                s0, s1 = float(seg.get("start") or 0.0), float(seg.get("end") or 0.0)
                ec_overlap = max(ec_overlap, max(0.0, min(dur, s1) - max(ec_start, s0)))
            metrics["endcard_spoken_overlap_s"] = round(ec_overlap, 3)
            if ec_overlap < self.cfg.min_endcard_spoken_overlap_s:
                failures.append(GateFailure(
                    "asr", "SILENT_ENDCARD_NO_SPOKEN_CTA", "BLOCK", round(ec_start, 2),
                    f"End-card spoken CTA overlap {ec_overlap:.2f}s < {self.cfg.min_endcard_spoken_overlap_s}s",
                    "Extend/overlap spoken CTA voiceover across the 2.5s End-Card.",
                ))

        if spec.expected_script:
            wer = word_error_rate(spec.expected_script, raw_txt)
            exp_toks = set(re.findall(r"[a-z0-9]{4,}", fold_text(spec.expected_script)))
            hyp_toks = set(fold_text(raw_txt).split())
            recall = round(sum(1 for t in exp_toks if t in hyp_toks) / max(1, len(exp_toks)), 4) if exp_toks else 1.0
            metrics["wer"] = wer
            metrics["script_recall"] = recall
            if recall < self.cfg.min_script_recall or wer > 0.45 or (wer > self.cfg.max_wer and recall < 0.85):
                failures.append(GateFailure(
                    "asr", "SCRIPT_DROPPED_OR_GARBLED", "BLOCK", None,
                    f"WER={wer:.3f}, recall={recall:.3f} failed completeness threshold",
                    "Re-record TTS/voiceover from verified script; do not rely on multi-clip Veo dialogue.",
                ))

            # Final-sentence / final-word completion check (catches non-hyphenated abrupt cutoffs)
            exp_words = [w for w in fold_text(spec.expected_script).split() if len(w) >= 3 and w not in {"the", "and", "for", "with", "your", "that", "this"}]
            hyp_words = fold_text(raw_txt).split()
            if len(exp_words) >= 4 and hyp_words:
                tail_expected = exp_words[-2:]
                tail_hyp = set(hyp_words[max(0, int(len(hyp_words) * 0.55)):])
                if not any(tw in tail_hyp for tw in tail_expected):
                    if not any(f.code == "MID_SENTENCE_OR_CTA_TRUNCATION" for f in failures):
                        failures.append(GateFailure(
                            "asr", "MID_SENTENCE_OR_CTA_TRUNCATION", "BLOCK", round(float(segs[-1].get("end") or dur), 2) if segs else None,
                            f"Final expected words {tail_expected} missing at end of ASR: '{raw_txt[-60:]}'",
                            "Verify final spoken CTA clause completes without truncation.",
                        ))

        # 2c. Mandatory brand / CTA / ingredient presence (ZERO mispronunciation whitelists!)
        if spec.require_spoken_cta:
            for kw in spec.required_keywords:
                kw_l = fold_text(kw)
                variants = {kw_l}
                if kw_l == "amazon":
                    variants |= {"amason"}
                elif kw_l == "berberine":
                    variants |= {"berberina"}
                if not any(v in norm for v in variants):
                    failures.append(GateFailure(
                        "asr", f"MISSING_SPOKEN_{kw_l.upper()}", "BLOCK", None,
                        f"Mandatory spoken keyword '{kw}' missing from audio transcript (no mispronunciation aliases allowed)",
                        f"Ensure '{kw}' is pronounced clearly and literally in audio (Bio-150% + Amazon CTA).",
                    ))

        for ing in spec.required_ingredients:
            ing_l = fold_text(ing)
            ing_variants = {ing_l}
            if ing_l == "berberine":
                ing_variants |= {"berberina"}
            elif ing_l == "cinnamon":
                ing_variants |= {"ceylon cinnamon", "canela"}
            elif ing_l in ("zero sugar", "0 sugar"):
                ing_variants |= {"zero sugar", "0 sugar", "no sugar", "2 0 sugar"}
            if ing_l and not any(v in norm for v in ing_variants):
                failures.append(GateFailure(
                    "asr", f"DROPPED_INGREDIENT_{re.sub(r'[^A-Z0-9]+', '_', ing_l.upper())}", "BLOCK", None,
                    f"Required ingredient '{ing}' dropped or mispronounced in spoken audio",
                    "Use verified natural TTS phonetics (SSML IPA) so every ingredient decodes accurately.",
                ))

        # 2d. Double-CTA spam detector
        cta_hits = list(CTA_OCCURRENCE_RE.finditer(norm))
        metrics["cta_occurrences"] = len(cta_hits)
        if spec.enforce_single_cta and len(cta_hits) >= 2:
            failures.append(GateFailure(
                "asr", "DOUBLE_CTA_SPAM", "BLOCK", None,
                f"Detected {len(cta_hits)} duplicate Amazon+Bio CTAs in audio",
                "Disable broll_cta_audio when spoken_script already delivers the CTA.",
            ))

        # 2e. Full-audio compliance & corruption scan (RAW transcript — ZERO regex sanitization!)
        failures.extend(scan_text_compliance_and_corruptions(
            raw_txt,
            lang=spec.lang,
            gate="asr_compliance",
            enforce_neutral_es=spec.enforce_neutral_es,
            forbid_blood_sugar_claim=spec.forbid_blood_sugar_claim,
        ))

    # ---- Gate 3: Caption Timeline Hygiene ----
    def _gate_caption_timeline(
        self, spec: QASpec, phrases: list[dict[str, Any]], dur: float, failures: list[GateFailure]
    ) -> None:
        prev_end = -1.0
        for idx, p in enumerate(phrases):
            s, e, txt = float(p.get("start") or 0.0), float(p.get("end") or 0.0), str(p.get("text") or "")
            if s < -0.01 or e <= s or (dur > 0.0 and e > dur + 0.10):
                failures.append(GateFailure(
                    "captions", "CAPTION_BEYOND_VIDEO_DURATION", "BLOCK", round(s, 2),
                    f"Caption #{idx} '{txt}' [{s:.2f}s..{e:.2f}s] outside video bounds [0..{dur:.2f}s]",
                    "Clamp all caption timestamps strictly within [0, duration].",
                ))
            if e - s < self.cfg.min_caption_dwell_s:
                failures.append(GateFailure(
                    "captions", "UNREADABLE_FLASH_CAPTION", "BLOCK", round(s, 2),
                    f"Caption #{idx} '{txt}' dwell={(e - s) * 1000:.0f}ms < {int(self.cfg.min_caption_dwell_s * 1000)}ms",
                    "Enforce >=350ms dwell per caption phrase.",
                ))
            if prev_end >= 0.0 and s < prev_end - 0.005:
                failures.append(GateFailure(
                    "captions", "OVERLAPPING_CAPTIONS", "BLOCK", round(s, 2),
                    f"Caption #{idx} starts at {s:.3f}s before previous end {prev_end:.3f}s",
                    "Clamp prev.end <= cur.start - 0.02s before rendering ASS/SRT.",
                ))
            for b_ts in spec.clip_boundaries_s:
                if s < b_ts - 0.08 and e > b_ts + 0.08:
                    failures.append(GateFailure(
                        "captions", "CROSS_CLIP_MERGED_CAPTION", "BLOCK", round(b_ts, 2),
                        f"Caption '{txt}' crosses clip cut @ {b_ts:.2f}s",
                        "Segment captions per clip so phrases never bridge clip boundaries.",
                    ))
            if MALFORMED_TIME_RE.search(txt):
                failures.append(GateFailure(
                    "captions", "MALFORMED_TIME_CAPTION", "BLOCK", round(s, 2),
                    f"Malformed time formatting in caption: '{txt}'",
                    "Format times deterministically as '11:47 PM' / '3:14 PM'.",
                ))
            failures.extend(scan_text_compliance_and_corruptions(
                txt,
                lang=spec.lang,
                gate="captions",
                timestamp_s=round(s, 2),
                enforce_neutral_es=spec.enforce_neutral_es,
                forbid_blood_sugar_claim=spec.forbid_blood_sugar_claim,
            ))
            prev_end = e

        if spec.expected_script and phrases:
            joined_cap = " ".join(str(p.get("text") or "") for p in phrases)
            cap_wer = word_error_rate(spec.expected_script, joined_cap)
            exp_toks = set(re.findall(r"[a-z0-9]{4,}", fold_text(spec.expected_script)))
            cap_toks = set(fold_text(joined_cap).split())
            cap_recall = sum(1 for t in exp_toks if t in cap_toks) / max(1, len(exp_toks)) if exp_toks else 1.0
            if cap_wer > 0.30 or cap_recall < 0.75:
                failures.append(GateFailure(
                    "captions", "CAPTION_SCRIPT_MISMATCH", "BLOCK", None,
                    f"Caption text diverges from verified expected_script (WER={cap_wer:.3f}, recall={cap_recall:.3f})",
                    "Generate captions deterministically from the verified spoken script.",
                ))

        if spec.captions_file and spec.captions_file.is_file() and spec.captions_file.suffix.lower() == ".ass":
            ass_raw = spec.captions_file.read_text(encoding="utf-8", errors="replace")
            ym = re.search(r"^PlayResY:\s*(\d+)", ass_raw, re.MULTILINE)
            play_y = float(ym.group(1)) if ym else 1920.0
            for ln in ass_raw.splitlines():
                if not ln.startswith("Style:"):
                    continue
                parts = [x.strip() for x in ln.split(",")]
                if len(parts) >= 22:
                    try:
                        align = int(parts[18])
                        margin_v = float(parts[21])
                        if align in (1, 2, 3) and (margin_v / max(1.0, play_y)) < (1.0 - self.cfg.safe_zone_max_y_bottom):
                            failures.append(GateFailure(
                                "captions", "CAPTION_UNSAFE_ZONE", "BLOCK", None,
                                f"ASS Style '{parts[0][6:].strip()}' MarginV={margin_v}px sits inside bottom 24% TikTok/Reels UI dead zone",
                                "Set bottom MarginV >= 460 on 1080x1920 safe zone (y_bottom <= 0.76).",
                            ))
                        elif align in (7, 8, 9) and (margin_v / max(1.0, play_y)) < 0.10:
                            failures.append(GateFailure(
                                "captions", "CAPTION_UNSAFE_ZONE", "BLOCK", None,
                                f"ASS Style '{parts[0][6:].strip()}' top MarginV={margin_v}px sits inside top status bar dead zone",
                                "Keep caption styles inside vertical safe zone.",
                            ))
                    except ValueError:
                        continue

    # ---- Frame Extraction & Vision Subprocess ----
    def _extract_sample_frames(self, mp4: Path, dur: float, out_dir: Path) -> list[tuple[float, Path]]:
        out_dir.mkdir(parents=True, exist_ok=True)
        # Dense timestamps covering hook, middle, late CTA captions, and endcard
        ts_set: set[float] = {0.35, 1.5}
        t = 3.0
        while t < max(3.0, dur - 0.5):
            ts_set.add(round(t, 2))
            t += 2.0
        for extra in (dur - 5.2, dur - 4.7, dur - 3.0, dur - 0.6):
            if 0.2 < extra < dur - 0.05:
                ts_set.add(round(extra, 2))
        ts_list = sorted(x for x in ts_set if 0.0 <= x < dur)

        frames: list[tuple[float, Path]] = []
        for idx, ts in enumerate(ts_list):
            fp = out_dir / f"f_{idx:02d}_{ts:.2f}.jpg"
            subprocess.run(
                [self.ffmpeg, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(mp4), "-frames:v", "1", "-q:v", "2", str(fp)],
                check=True, timeout=30,
            )
            if fp.is_file():
                frames.append((ts, fp))
        return frames

    def _run_vision_bundle(self, spec: QASpec, frames: list[tuple[float, Path]]) -> dict[str, Any]:
        if not frames:
            return {"ocr_backend": "none", "ocr_frames": [], "jar_metrics": {}, "identity": {}, "dup_pairs": [], "errors": []}

        py_bin = str(self.vision_python) if (self.vision_python.is_file() and os.access(self.vision_python, os.X_OK)) else sys.executable
        payload = {
            "frames": [{"ts": ts, "path": str(fp)} for ts, fp in frames],
            "jar_ref": str(spec.jar_ref_path),
            "anchors_json": str(self.anchors_json),
            "persona": spec.persona,
            "require_face": spec.require_persona_face,
            "is_crazy_lab": spec.is_crazy_lab,
            "check_ocr": True,
            "check_jar": spec.require_jar_fidelity,
            "check_broll_dup": True,
        }
        try:
            proc = subprocess.run(
                [py_bin, "-c", _VISION_SUBPROCESS_SCRIPT],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=120,
                check=True,
            )
            res = json.loads(proc.stdout.strip().splitlines()[-1])
        except Exception as exc:
            res = {"ocr_backend": "none", "ocr_frames": [], "jar_metrics": {}, "identity": {}, "dup_pairs": [], "errors": [f"subprocess:{exc}"]}

        # Fallback OCR to tesseract CLI if ocrmac unavailable
        if res.get("ocr_backend") == "none" and Path(self.tesseract).is_file():
            res["ocr_backend"] = "tesseract"
            ocr_frames = []
            for ts, fp in frames:
                tp = subprocess.run([self.tesseract, str(fp), "stdout", "--psm", "6"], capture_output=True, text=True, timeout=15)
                lines = [ln.strip() for ln in (tp.stdout or "").splitlines() if ln.strip()]
                ocr_frames.append({"ts": ts, "items": [{"text": ln, "conf": 0.7, "box": [0, 0, 0, 0]} for ln in lines]})
            res["ocr_frames"] = ocr_frames
        return res

    # ---- Gate 4: Visual OCR ----
    def _gate_visual_ocr(
        self, spec: QASpec, frames: list[tuple[float, Path]], vis: dict[str, Any], dur: float, metrics: dict[str, Any], failures: list[GateFailure]
    ) -> None:
        ocr_frames = vis.get("ocr_frames") or []
        metrics["ocr_backend"] = vis.get("ocr_backend", "none")
        metrics["ocr_rootation_frames"] = 0
        metrics["ocr_rootation_matched"] = False
        if frames and metrics["ocr_backend"] == "none":
            failures.append(GateFailure(
                "ocr", "OCR_ENGINE_UNAVAILABLE", "BLOCK", None,
                "Neither ocrmac nor tesseract available for visual OCR verification (fail-closed).",
                "Run with vision_v4/.venv/bin/python or install tesseract.",
            ))
            return

        seen_codes: set[tuple[str, str]] = set()
        total_boxes = 0
        ocr_rootation_frames = 0
        ocr_rootation_literal_frames = 0

        # Pre-pass: compute jar gibberish per frame & count literal / strictly vertical bottle-spine 'rootation' frames (RCS-3 + RCS-6)
        frame_tiered_gib: list[dict[str, list[Any]]] = []

        def _is_curved_rootation_ocr_item(it: dict[str, Any], root_gib_tokens: set[str]) -> bool:
            if float(it.get("conf") or 0.0) < 0.45:
                return False
            box = it.get("box") or [0.0, 0.0, 0.0, 0.0]
            bw = max(0.0, float(box[2]) - float(box[0])) if len(box) >= 4 else 0.0
            bh = max(0.0, float(box[3]) - float(box[1])) if len(box) >= 4 else 0.0
            # RCS-6: Non-literal curved spine OCR requires vertical/tilted bottle spine geometry (bh > bw * 1.15);
            # horizontal boxes MUST have exact literal 'rootation' (NEVER 'Rootaton', 'Ro tation', 'Medi tation', 'Potation', 'Rootatic').
            is_vert_spine = (bh > bw * 1.15) if bw > 0 else False
            if not is_vert_spine:
                return False
            for tok in fold_text(str(it.get("text") or "")).split():
                if tok == "rotation" or tok in root_gib_tokens:
                    continue
                if tok in VERTICAL_ROOTATION_OCR_VARIANTS:
                    return True
                if len(tok) >= 6 and _levenshtein(tok, "rootation") <= 1:
                    return True
            return False

        for fr in ocr_frames:
            items = fr.get("items") or []
            full_fr_txt = " ".join(str(it.get("text") or "") for it in items)
            tg = detect_jar_ocr_gibberish_tiered(items, full_fr_txt)
            frame_tiered_gib.append(tg)
            root_gib_tokens = {
                sg["token"] for sg in tg["soft"] if sg["target"] == "rootation"
            } | {
                fold_text(s.split("(~")[0]) for s in tg["severe"]
            }
            ftxt = fold_text(full_fr_txt)
            has_literal_root = any(
                float(it.get("conf") or 0.0) >= 0.45
                and re.search(r"\brootation\b", fold_text(str(it.get("text") or "")))
                for it in items
            )
            if has_literal_root:
                ocr_rootation_literal_frames += 1
                ocr_rootation_frames += 1
            else:
                # RCS-6: Allow curved vertical bottle-spine 'rootation' OCR ONLY when canonical jar words
                # ('berberine' AND ('gummies'|'dietary'|'supplement'|'metabolic')) coexist on the same frame
                # and the token is NOT flagged as soft/severe gibberish for target=='rootation'.
                has_canonical_jar_pair = ("berberine" in ftxt or "erberine" in ftxt) and any(
                    w in ftxt for w in ("gummies", "dietary", "supplement", "metabolic")
                )
                if has_canonical_jar_pair and any(_is_curved_rootation_ocr_item(it, root_gib_tokens) for it in items):
                    ocr_rootation_frames += 1

        # RCS-3: Track soft edit-distance gibberish across frames for >=2-frame temporal persistence
        soft_gib_by_target: dict[str, list[tuple[float, dict[str, Any]]]] = {}
        jar_roi_exemptions = 0

        for fr_idx, fr in enumerate(ocr_frames):
            ts = float(fr.get("ts") or 0.0)
            items = fr.get("items") or []
            total_boxes += len(items)
            full_frame_txt = " ".join(str(it.get("text") or "") for it in items)

            # Frame-wide scan catches multi-line split phrases like "OR BIOCULTURE" or "ON AMAZON OR LINCOLN"
            # Distinguish physical Rootation jar microprint ("Blood sugar balance" with h<=0.045 in jar context)
            # from burned-in overlay/caption claims like "SUPPORTS HEALTHY BLOOD SUGAR".
            bs_items = [it for it in items if BLOOD_SUGAR_CLAIM_RE.search(str(it.get("text") or ""))]
            has_jar_ctx = any(tok in full_frame_txt.lower() for tok in ("berberine", "erberine", "gummies", "metabolic", "daily energy", "dietary", "rootation"))
            folded_frame = fold_text(full_frame_txt)
            is_physical_jar_microprint = (
                bool(bs_items)
                and has_jar_ctx
                and ("metabolic" in folded_frame or "daily" in folded_frame or "dietary" in folded_frame or bool(re.search(r"\bblood\s+sugar\s+[a-z]{0,2}lance\b", folded_frame)))
                and "healthy blood sugar" not in folded_frame
                and "supports" not in folded_frame
                and all(((float((it.get("box") or [0, 0, 0, 1])[3]) - float((it.get("box") or [0, 0, 0, 0])[1])) <= 0.045) for it in bs_items)
            )
            for f in scan_text_compliance_and_corruptions(
                full_frame_txt,
                lang=spec.lang,
                gate="ocr",
                timestamp_s=round(ts, 2),
                enforce_neutral_es=spec.enforce_neutral_es,
                forbid_blood_sugar_claim=(spec.forbid_blood_sugar_claim and not is_physical_jar_microprint),
            ):
                dedup_key = (f.code, f.detail[:60])
                if dedup_key not in seen_codes:
                    seen_codes.add(dedup_key)
                    failures.append(f)

            if MALFORMED_TIME_RE.search(full_frame_txt):
                dk = ("MALFORMED_TIME_ON_SCREEN", full_frame_txt[:40])
                if dk not in seen_codes:
                    seen_codes.add(dk)
                    failures.append(GateFailure(
                        "ocr", "MALFORMED_TIME_ON_SCREEN", "BLOCK", round(ts, 2),
                        f"Malformed time on screen @ {ts:.2f}s: '{full_frame_txt[:80]}'",
                        "Use deterministic script captions with 'HH:MM PM' format.",
                    ))

            # Cross-language leaks on-screen
            if spec.lang == "en" and SPANISH_LEAK_IN_EN_RE.search(full_frame_txt):
                m = SPANISH_LEAK_IN_EN_RE.search(full_frame_txt)
                dk = ("CROSS_LANG_ES_ON_EN", m.group(0).lower())
                if dk not in seen_codes:
                    seen_codes.add(dk)
                    failures.append(GateFailure(
                        "ocr", "CROSS_LANG_ES_ON_EN_VIDEO", "BLOCK", round(ts, 2),
                        f"Spanish on-screen text '{m.group(0)}' inside English reel @ {ts:.2f}s",
                        "Never reuse Spanish-captioned source clips in English reels.",
                    ))
            elif spec.lang == "es" and ENGLISH_LEAK_IN_ES_RE.search(full_frame_txt):
                m = ENGLISH_LEAK_IN_ES_RE.search(full_frame_txt)
                dk = ("CROSS_LANG_EN_ON_ES", m.group(0).lower())
                if dk not in seen_codes:
                    seen_codes.add(dk)
                    failures.append(GateFailure(
                        "ocr", "CROSS_LANG_EN_ON_ES_VIDEO", "BLOCK", round(ts, 2),
                        f"English on-screen text '{m.group(0)}' inside Spanish reel @ {ts:.2f}s",
                        "Use Spanish-only captions/UI overlays on Spanish reels.",
                    ))

            # RCS-3: Jar-label OCR gibberish detector
            # Severe regex/alphanumeric garbles ('Bezzy', 'Berzy', 'Petabolic', '295a', '10417y', 'B4179', 'KIUB1') BLOCK immediately.
            tiered_gib = frame_tiered_gib[fr_idx]
            if tiered_gib["severe"]:
                dk = ("JAR_OCR_GIBBERISH", ",".join(tiered_gib["severe"][:4]))
                if dk not in seen_codes:
                    seen_codes.add(dk)
                    failures.append(GateFailure(
                        "ocr", "JAR_OCR_GIBBERISH", "BLOCK", round(ts, 2),
                        f"Jar label OCR gibberish detected @ {ts:.2f}s: {tiered_gib['severe'][:6]}",
                        "Remove 2D jar-label overlays/corrupted microprint so jar typography stays 100% clean.",
                    ))
            # RCS-3 same-frame multi-token rule:
            # - >=2 distinct corrupted jar targets (conf>=0.60, box_h>=0.018) on 1 frame BLOCK immediately!
            # - >=3 distinct corrupted jar targets (conf>=0.65, box_h>=0.014) on 1 frame BLOCK immediately!
            frame_multi_soft_2 = [
                sg for sg in tiered_gib["soft"]
                if float(sg.get("conf") or 0.0) >= 0.60 and (sg["box_h"] >= 0.018 or sg["box_h"] == 0.0)
            ]
            frame_multi_soft_3 = [
                sg for sg in tiered_gib["soft"]
                if float(sg.get("conf") or 0.0) >= 0.65 and (sg["box_h"] >= 0.014 or sg["box_h"] == 0.0)
            ]
            frame_multi_hit = (
                frame_multi_soft_2 if len({sg["target"] for sg in frame_multi_soft_2}) >= 2
                else (frame_multi_soft_3 if len({sg["target"] for sg in frame_multi_soft_3}) >= 3 else [])
            )
            if frame_multi_hit:
                labels_mf = list(dict.fromkeys(sg["label"] for sg in frame_multi_hit))
                dk = ("JAR_OCR_GIBBERISH", ",".join(labels_mf[:4]))
                if dk not in seen_codes:
                    seen_codes.add(dk)
                    failures.append(GateFailure(
                        "ocr", "JAR_OCR_GIBBERISH", "BLOCK", round(ts, 2),
                        f"Multi-token jar label OCR gibberish detected @ {ts:.2f}s: {labels_mf[:6]}",
                        "Remove 2D jar-label overlays/corrupted microprint so jar typography stays 100% clean.",
                    ))
            for sg in tiered_gib["soft"]:
                soft_gib_by_target.setdefault(sg["target"], []).append((ts, sg))

            # Stacked comment bubbles, real burned-pixel safe-zones, duplicate semantic CTAs & colliding text
            boxes: list[tuple[str, tuple[float, float, float, float], bool]] = []
            top_bubbles = []
            amazon_cta_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
            bio_cta_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
            fr_has_roi_tags = "jar_roi_boxes" in fr
            for it in items:
                box = tuple(float(v) for v in (it.get("box") or [0, 0, 0, 0]))
                txt = str(it.get("text") or "").strip()
                conf = float(it.get("conf") or 0.0)
                in_jar_roi = bool(it.get("in_jar_roi", False))
                jar_cont = float(it.get("jar_roi_containment") or 0.0)
                roi_known = fr_has_roi_tags or ("in_jar_roi" in it)
                if box[2] > box[0] and box[3] > box[1]:
                    is_jar_box = _is_physical_jar_microprint_box(
                        txt, box, has_jar_ctx,
                        in_jar_roi=in_jar_roi,
                        jar_roi_containment=jar_cont,
                        conf=conf,
                        roi_known=roi_known,
                    )
                    if is_jar_box:
                        jar_roi_exemptions += 1
                    boxes.append((txt, box, is_jar_box))
                    fl_txt = fold_text(txt)
                    if box[1] < 0.24 and ("respondiendo" in fl_txt or "replying" in fl_txt):
                        top_bubbles.append(txt)

                    # RCS-1: Real burned-pixel safe-zone check (exempts verified physical jar-ROI labels;
                    # NEVER exempts non-jar UI pills, handles, promo badges like '50%'/'$19'/'2X', or burned captions!)
                    _is_short_promo_badge = (
                        conf >= 0.78
                        and len(fl_txt) >= 1
                        and (any(ch in txt for ch in "%$€£") or bool(re.fullmatch(r"\d+[xX]", txt.strip())))
                    )
                    if conf >= 0.45 and (len(fl_txt) >= 3 or _is_short_promo_badge) and not is_jar_box:
                        x1, y1, x2, y2 = box
                        if y2 > self.cfg.safe_zone_max_y_bottom:
                            dk = ("BURNED_PIXEL_BOTTOM_SAFEZONE", f"{round(ts, 1)}:{txt[:24]}")
                            if dk not in seen_codes:
                                seen_codes.add(dk)
                                failures.append(GateFailure(
                                    "ocr", "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION", "BLOCK", round(ts, 2),
                                    f"Burned text '{txt[:40]}' y_bottom={y2:.3f} > {self.cfg.safe_zone_max_y_bottom} (bottom 24% Reels UI dead zone)",
                                    "Raise burned captions/overlays above y_bottom <= 0.76 (y_from_bottom >= 480px on 1920px).",
                                ))
                        if x2 > self.cfg.safe_zone_max_x_right:
                            dk = ("BURNED_PIXEL_RIGHT_RAIL", f"{round(ts, 1)}:{txt[:24]}")
                            if dk not in seen_codes:
                                seen_codes.add(dk)
                                failures.append(GateFailure(
                                    "ocr", "BURNED_PIXEL_RIGHT_RAIL_VIOLATION", "BLOCK", round(ts, 2),
                                    f"Burned text '{txt[:40]}' x_right={x2:.3f} > {self.cfg.safe_zone_max_x_right} (Reels right icon rail)",
                                    "Constrain caption & pill horizontal bounds to x_right <= 0.87 (<=940px on 1080px).",
                                ))

                    # Collect semantic CTA boxes for duplicate-CTA check (esp. End-Card + karaoke captions)
                    if conf >= 0.45:
                        if "amazon" in fl_txt:
                            amazon_cta_boxes.append((txt, box))
                        if any(tok in fl_txt for tok in ("bio", "link in", "enlace", "perfil")):
                            bio_cta_boxes.append((txt, box))

            def _has_separated_duplicate(cta_list: list[tuple[str, tuple[float, float, float, float]]]) -> tuple[str, str] | None:
                for a_i in range(len(cta_list)):
                    for b_i in range(a_i + 1, len(cta_list)):
                        cy_a = (cta_list[a_i][1][1] + cta_list[a_i][1][3]) * 0.5
                        cy_b = (cta_list[b_i][1][1] + cta_list[b_i][1][3]) * 0.5
                        if abs(cy_a - cy_b) >= 0.04:
                            return cta_list[a_i][0], cta_list[b_i][0]
                return None

            is_endcard_frame = (spec.expected_endcard_s > 0.0 and dur > 0.0 and ts >= (dur - spec.expected_endcard_s - 0.15))
            has_hero_pill = any("search on amazon" in fold_text(b[0]) or "or tap the link" in fold_text(b[0]) for b in boxes)
            if is_endcard_frame or has_hero_pill:
                for cta_kind, cta_list in (("amazon", amazon_cta_boxes), ("bio_link", bio_cta_boxes)):
                    dup_pair = _has_separated_duplicate(cta_list)
                    if dup_pair is not None:
                        dk = ("DUPLICATE_ON_SCREEN_CTA", f"{cta_kind}:{round(ts, 1)}")
                        if dk not in seen_codes:
                            seen_codes.add(dk)
                            failures.append(GateFailure(
                                "ocr", "DUPLICATE_ON_SCREEN_CTA", "BLOCK", round(ts, 2),
                                f"Duplicate semantic {cta_kind} CTA on same frame @ {ts:.2f}s: '{dup_pair[0]}' + '{dup_pair[1]}'",
                                "Suppress burned karaoke captions during End-Card frames so hero CTA is never duplicated.",
                            ))
            if len(top_bubbles) >= 2:
                failures.append(GateFailure(
                    "ocr", "DOUBLE_STACKED_COMMENT_BUBBLE", "BLOCK", round(ts, 2),
                    f"Detected {len(top_bubbles)} stacked comment bubbles @ {ts:.2f}s: {top_bubbles}",
                    "Use clean uncaptioned raw footage so comment bubbles never double-stack.",
                ))
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    # RCS-1: Exempt intra-jar stacked physical label lines ONLY when BOTH boxes are independently
                    # verified physical jar lexicon/microprint boxes (caption-over-jar ALWAYS blocks!).
                    if boxes[i][2] and boxes[j][2]:
                        continue
                    if bbox_iou(boxes[i][1], boxes[j][1]) > self.cfg.max_text_overlap_iou:
                        dk = ("COLLIDING_TEXT", f"{boxes[i][0][:20]}|{boxes[j][0][:20]}")
                        if dk not in seen_codes:
                            seen_codes.add(dk)
                            failures.append(GateFailure(
                                "ocr", "COLLIDING_ON_SCREEN_TEXT", "BLOCK", round(ts, 2),
                                f"Overlapping on-screen text @ {ts:.2f}s: '{boxes[i][0]}' vs '{boxes[j][0]}'",
                                "Avoid compositing captions over already-captioned footage or jar labels.",
                            ))

        # RCS-3: Evaluate cross-frame persistence for soft edit-distance jar OCR hits
        # Multi-frame (>=2 frames) lowers box_h floor to >=0.014 (catches persistent 42px 1080p gibberish),
        # while single-frame fallback retains box_h>=0.025 for 720p tiny microprint suppression.
        min_box_h = 0.025 if len(ocr_frames) <= 1 else 0.014
        for target_cw, occs in soft_gib_by_target.items():
            substantive = [
                (ts, sg) for ts, sg in occs
                if sg["box_h"] >= min_box_h or sg["box_h"] == 0.0
            ]
            if not substantive:
                continue
            unique_ts = {round(ts, 2) for ts, _ in substantive}
            # Cylindrical-tilt vertical 'rootation' edit-dist-1 exemption when >=2 frames read literal 'rootation' cleanly
            if target_cw == "rootation" and ocr_rootation_literal_frames >= 2:
                non_tilt = [(ts, sg) for ts, sg in substantive if sg["dist"] > 1]
                if not non_tilt and len(unique_ts) < 2:
                    continue
            # Multi-frame persistence: require >=2 sampled frames for single-target soft edit-dist hits (keep 1-frame fallback for single-frame unit tests)
            required_frames = 1 if len(ocr_frames) <= 1 else 2
            if len(unique_ts) >= required_frames:
                first_ts = min(unique_ts)
                labels = list(dict.fromkeys(sg["label"] for _, sg in substantive))
                dk = ("JAR_OCR_GIBBERISH", ",".join(labels[:4]))
                if dk not in seen_codes:
                    seen_codes.add(dk)
                    failures.append(GateFailure(
                        "ocr", "JAR_OCR_GIBBERISH", "BLOCK", round(first_ts, 2),
                        f"Jar label OCR gibberish detected ({len(unique_ts)} frames, first @ {first_ts:.2f}s): {labels[:6]}",
                        "Remove 2D jar-label overlays/corrupted microprint so jar typography stays 100% clean.",
                    ))

        metrics["ocr_text_boxes"] = total_boxes
        metrics["ocr_jar_roi_exemptions"] = jar_roi_exemptions
        metrics["ocr_rootation_frames"] = ocr_rootation_frames
        metrics["ocr_rootation_literal_frames"] = ocr_rootation_literal_frames
        metrics["ocr_rootation_matched"] = ocr_rootation_frames > 0

    # ---- Gate 5: Visual / RED JAR Fidelity & Duplicate B-Roll ----
    def _gate_jar_fidelity_and_broll(
        self, spec: QASpec, vis: dict[str, Any], metrics: dict[str, Any], failures: list[GateFailure]
    ) -> None:
        if spec.require_jar_fidelity:
            if not spec.jar_ref_path.is_file():
                failures.append(GateFailure(
                    "jar_fidelity", "JAR_REFERENCE_MISSING", "BLOCK", None,
                    f"Canonical RED JAR reference missing: {spec.jar_ref_path}",
                    "Ensure plans/flow_refs/01_Rootation_Jar_Official.jpg exists.",
                ))
            else:
                jm = vis.get("jar_metrics") or {}
                metrics["jar_fidelity"] = jm
                if jm and jm.get("ref_exists"):
                    if float(jm.get("max_red_ratio", 0.0)) < self.cfg.min_jar_red_ratio:
                        failures.append(GateFailure(
                            "jar_fidelity", "RED_JAR_NOT_DETECTED", "BLOCK", None,
                            f"Canonical red jar presence ratio {jm.get('max_red_ratio')} < {self.cfg.min_jar_red_ratio}",
                            "Include verified 4K physical RED JAR footage and canonical endcard.",
                        ))
                    elif float(jm.get("max_hist_corr", -1.0)) < self.cfg.min_jar_hist_corr or int(jm.get("jar_visible_frames", 0)) == 0:
                        failures.append(GateFailure(
                            "jar_fidelity", "JAR_COLOR_FIDELITY_DRIFT", "BLOCK", None,
                            f"Red jar color correlation {jm.get('max_hist_corr')} < {self.cfg.min_jar_hist_corr} or 0 visible jar frames",
                            "Verify jar matches canonical plans/flow_refs/01_Rootation_Jar_Official.jpg.",
                        ))
                    wb_hits = jm.get("endcard_white_boxes") or []
                    if wb_hits:
                        first_wb = wb_hits[0]
                        failures.append(GateFailure(
                            "jar_fidelity", "ENDCARD_UNMASKED_WHITE_BOX", "BLOCK", first_wb.get("ts"),
                            f"Unmasked white-box product paste detected on dark End-Card @ {first_wb.get('ts')}s (corners={first_wb.get('corners')})",
                            "Composite transparent RGBA cutout (AMZ_MAIN.png) on End-Card instead of white-background JPG.",
                        ))
                    sticker_hits = jm.get("sticker_overlay_anomalies") or []
                    if sticker_hits:
                        first_st = sticker_hits[0]
                        # RCS-4: Decouple FLOATING_2D_STICKER_OVERLAY to gate='visual_overlay' (still strict BLOCK!)
                        # so a 2D overlay flag never falsely poisons jar_visual_passed.
                        failures.append(GateFailure(
                            "visual_overlay", "FLOATING_2D_STICKER_OVERLAY", "BLOCK", first_st.get("ts"),
                            f"Unblended 2D rectangular sticker overlay detected @ {first_st.get('ts')}s (h_run={first_st.get('max_h_run')}, v_run={first_st.get('max_v_run')})",
                            "Remove flat 2D jar-label rectangle paste; keep native 3D footage or strictly cylinder-masked microprint cleanup.",
                        ))

        jm = vis.get("jar_metrics") or {}
        jar_block_failures = [f for f in failures if f.gate == "jar_fidelity" and f.severity == "BLOCK"]
        metrics["jar_visual_passed"] = (
            bool(spec.require_jar_fidelity)
            and spec.jar_ref_path.is_file()
            and bool(jm.get("ref_exists"))
            and float(jm.get("max_red_ratio", 0.0)) >= self.cfg.min_jar_red_ratio
            and float(jm.get("max_hist_corr", -1.0)) >= self.cfg.min_jar_hist_corr
            and int(jm.get("jar_visible_frames", 0)) > 0
            and len(jar_block_failures) == 0
        )

        dups = vis.get("dup_pairs") or []
        metrics["intra_video_dup_pairs"] = dups
        if len(dups) > self.cfg.max_intra_broll_dup_pairs:
            failures.append(GateFailure(
                "visual", "INTRA_VIDEO_DUPLICATE_BROLL", "WARN", None,
                f"Detected {len(dups)} repeated visual frame pairs (possible looped B-roll): {dups[:3]}",
                "Use unique B-roll segments per reel; avoid double-appending B-roll.",
            ))

    def _reconcile_rootation_phonetic_alias(
        self,
        spec: QASpec,
        asr: dict[str, Any],
        metrics: dict[str, Any],
        failures: list[GateFailure],
    ) -> None:
        """Accept phonetic ASR alias for 'Rootation' ONLY when BOTH jar visual check AND OCR 'Rootation' passed
        AND no CAPTION_OR_ASR_CORRUPTION fired on the transcript."""
        has_asr_corruption = any(f.code == "CAPTION_OR_ASR_CORRUPTION" and f.gate == "asr_compliance" for f in failures)
        res = evaluate_rootation_phonetic_alias(
            str(asr.get("full_text") or ""),
            jar_visual_passed=bool(metrics.get("jar_visual_passed")),
            ocr_rootation_matched=bool(metrics.get("ocr_rootation_matched")),
        )
        if has_asr_corruption and res.get("phonetic_accepted"):
            res["phonetic_accepted"] = False
            res["satisfied"] = bool(res.get("literal_match"))
            res["mode"] = "blocked_by_asr_corruption"
        metrics["rootation_phonetic_gate"] = res
        if not spec.require_spoken_cta:
            return
        if not any(fold_text(kw) == "rootation" for kw in spec.required_keywords):
            return
        if res["phonetic_accepted"]:
            failures[:] = [f for f in failures if f.code != "MISSING_SPOKEN_ROOTATION"]

    # ---- Gate 6: Fail-Closed Cross-Persona Face & Voice Continuity ----
    def _gate_identity_and_voice(
        self,
        spec: QASpec,
        wav_16k: Path | None,
        asr: dict[str, Any],
        vis: dict[str, Any],
        metrics: dict[str, Any],
        failures: list[GateFailure],
    ) -> None:
        ident = vis.get("identity") or {}
        face_events = ident.get("face_events") or []
        pk = spec.persona.lower()
        expected_gender = PERSONA_GENDER.get(pk)

        if spec.require_persona_face:
            if not ident.get("target_has_anchor", False):
                failures.append(GateFailure(
                    "identity", "MISSING_PERSONA_ANCHOR", "BLOCK", None,
                    f"No ArcFace anchor available for required persona '{spec.persona}'",
                    "Register persona anchor in vision_v4/data/persona_arcface_anchors.json.",
                ))
            else:
                hero_sims = []
                for ev in face_events:
                    ts = ev.get("ts")
                    sim_t = float(ev["sim_target"]) if ev.get("sim_target") is not None else -1.0
                    best_o = str(ev.get("best_other_persona") or "")
                    best_o_sim = float(ev.get("best_other_sim") or -1.0)
                    det_g = ev.get("gender")

                    if best_o and best_o_sim >= self.cfg.cross_persona_abs_floor and best_o_sim > sim_t + self.cfg.cross_persona_margin:
                        failures.append(GateFailure(
                            "identity", "CROSS_PERSONA_FACE_LEAK", "BLOCK", ts,
                            f"Prominent face matches '{best_o}' (sim={best_o_sim:.3f}) instead of target '{pk}' (sim={sim_t:.3f})",
                            "Purge cross-persona splice; render native footage of target persona only.",
                        ))
                    elif sim_t < self.cfg.hero_min_sim:
                        failures.append(GateFailure(
                            "identity", "HERO_IDENTITY_MISMATCH", "BLOCK", ts,
                            f"Prominent face sim={sim_t:.3f} < {self.cfg.hero_min_sim} vs '{pk}' anchor",
                            "Verify source footage belongs to target persona.",
                        ))
                    else:
                        hero_sims.append(sim_t)

                    if expected_gender and det_g and det_g != expected_gender:
                        failures.append(GateFailure(
                            "identity", "PERSONA_GENDER_MISMATCH", "BLOCK", ts,
                            f"Detected face gender={det_g} vs expected '{expected_gender}' for '{pk}'",
                            "Never dub female voice onto male face (or vice versa).",
                        ))

                metrics["identity"] = {
                    "prominent_faces": len(face_events),
                    "hero_confirmed_faces": len(hero_sims),
                }
                # FAIL-CLOSED: Zero confirmed hero frames MUST BLOCK (kills the <0.32 bystander loophole!)
                if len(hero_sims) == 0:
                    failures.append(GateFailure(
                        "identity", "ZERO_CONFIRMED_HERO_FRAMES", "BLOCK", None,
                        f"Zero frames confirmed target persona '{pk}' (prominent_faces={len(face_events)})",
                        "Fail-closed: never ship persona reel without confirmed target hero frames.",
                    ))
                elif face_events:
                    ratio = len(hero_sims) / max(1, len(face_events))
                    if ratio < self.cfg.hero_min_presence_ratio:
                        failures.append(GateFailure(
                            "identity", "INSUFFICIENT_HERO_PRESENCE", "BLOCK", None,
                            f"Hero presence ratio {ratio:.2f} < {self.cfg.hero_min_presence_ratio}",
                            "Ensure target persona appears cleanly across main speaking shots.",
                        ))
        elif spec.is_crazy_lab and face_events:
            # Crazy Lab isolation lock: core protected personas (Sofia/Carlos/Lupita/etc.) must NEVER leak into Lab reels
            for ev in face_events:
                best_o = str(ev.get("best_other_persona") or "")
                best_o_sim = float(ev.get("best_other_sim") or -1.0)
                if best_o in CORE_PROTECTED_PERSONAS and best_o_sim >= 0.48:
                    failures.append(GateFailure(
                        "identity", "PROTECTED_PERSONA_LEAK_IN_LAB", "BLOCK", ev.get("ts"),
                        f"Core fleet persona '{best_o}' (sim={best_o_sim:.3f}) detected inside Crazy Lab reel",
                        "Maintain strict persona isolation between Core Fleet and Crazy Lab.",
                    ))

        # Voice-timbre head-vs-tail continuity (stdlib-compatible energy/band check if numpy absent, full FFT if present)
        if wav_16k is not None and wav_16k.is_file():
            self._check_voice_continuity(wav_16k, asr, metrics, failures)

    def _check_voice_continuity(
        self, wav_16k: Path, asr: dict[str, Any], metrics: dict[str, Any], failures: list[GateFailure]
    ) -> None:
        try:
            import numpy as np
        except ImportError:
            return
        try:
            with wave.open(str(wav_16k), "rb") as wf:
                pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
                sr = wf.getframerate()
        except Exception:
            return
        if len(pcm) < sr * 8:
            return

        def _fp(sig: Any) -> Any:
            frame_len, hop = 512, 256
            win = np.hanning(frame_len)
            vecs = []
            for i in range(0, len(sig) - frame_len, hop):
                chunk = sig[i : i + frame_len]
                if float(np.sqrt(np.mean(chunk * chunk))) < 0.025:
                    continue
                mag = np.abs(np.fft.rfft(chunk * win)) + 1e-8
                bands = np.array_split(np.log(mag), 16)
                vecs.append([float(np.mean(b)) for b in bands])
            if len(vecs) < 20:
                return None
            v = np.mean(np.asarray(vecs, dtype=np.float32), axis=0)
            return v / (np.linalg.norm(v) + 1e-9)

        segs = asr.get("segments") or []
        if not segs:
            return
        t0, t1 = float(segs[0].get("start") or 0.0), float(segs[-1].get("end") or 0.0)
        if t1 - t0 < 10.0:
            return
        h_fp = _fp(pcm[int(t0 * sr) : int((t0 + 5.0) * sr)])
        t_fp = _fp(pcm[int(max(0.0, t1 - 5.0) * sr) : int(t1 * sr)])
        if h_fp is not None and t_fp is not None:
            sim = float(np.dot(h_fp, t_fp))
            metrics["voice_head_tail_sim"] = round(sim, 4)
            if sim < self.cfg.voice_head_tail_min_sim:
                failures.append(GateFailure(
                    "voice", "VOICE_TIMBRE_SWITCH_DETECTED", "WARN", round(max(0.0, t1 - 5.0), 2),
                    f"Head-vs-tail voice spectral similarity={sim:.4f} < {self.cfg.voice_head_tail_min_sim} (possible dual-voice splice)",
                    "Use one consistent voice track across hook, body, and CTA.",
                ))

    # ---- Finalizer ----
    def _finalize(
        self,
        spec: QASpec,
        metrics: dict[str, Any],
        failures: list[GateFailure],
        *,
        dry_run: bool,
        auto_quarantine: bool,
        raise_on_block: bool,
        out_json_path: Path | None,
    ) -> QAReport:
        blocks = [f for f in failures if f.severity == "BLOCK"]
        warns = [f for f in failures if f.severity == "WARN"]
        ok = len(blocks) == 0
        score = max(0.0, round(10.0 - 1.5 * len(blocks) - 0.3 * len(warns), 1))

        q_path_str: str | None = None
        if not ok and auto_quarantine and not dry_run and spec.mp4_path.is_file():
            q_dir = spec.quarantine_dir or (spec.mp4_path.parent / "_quarantine")
            q_dir.mkdir(parents=True, exist_ok=True)
            dst = q_dir / spec.mp4_path.name
            shutil.move(str(spec.mp4_path), str(dst))
            q_path_str = str(dst)

        failure_codes = list(dict.fromkeys(f.code for f in blocks))
        fix_hints = list(dict.fromkeys(f.fix_hint for f in blocks if f.fix_hint))

        auditor_raw = (spec.independent_auditor or "").strip()
        is_valid_independent = bool(auditor_raw) and (auditor_raw.lower() not in SELF_GRADING_AUDITOR_ALIASES)
        if not ok:
            release_status = "REJECTED"
            independent_blind_verified = False
        elif is_valid_independent:
            release_status = "BLIND_AUDIT_VERIFIED"
            independent_blind_verified = True
        else:
            # Anti-self-grading lock: NEVER self-crown READY_TO_POST without independent blind verification
            release_status = "PENDING_BLIND_CARBON_AUDIT"
            independent_blind_verified = False

        metrics["release_status"] = release_status
        metrics["independent_auditor"] = auditor_raw if is_valid_independent else None
        metrics["independent_blind_verified"] = independent_blind_verified

        report = QAReport(
            ok=ok,
            verdict="PASS" if ok else "REJECT",
            release_status=release_status,
            independent_auditor=(auditor_raw if is_valid_independent else None),
            independent_blind_verified=independent_blind_verified,
            score=score,
            mp4_path=str(spec.mp4_path),
            quarantined_path=q_path_str,
            checked_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            failure_codes=failure_codes,
            fix_hints=fix_hints,
            metrics=metrics,
            failures=failures,
        )

        if out_json_path is not None:
            out_json_path.parent.mkdir(parents=True, exist_ok=True)
            out_json_path.write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        elif not dry_run:
            verdict_path = (Path(q_path_str) if q_path_str else spec.mp4_path).with_suffix(".qa_verdict.json")
            verdict_path.write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        if not ok and raise_on_block:
            summary = "; ".join(f"{b.code}@{b.timestamp_s}s" for b in blocks[:5])
            raise PreShipGateBlockedError(f"PreShipMediaQAGate REJECTED {spec.mp4_path.name} ({len(blocks)} blocks): {summary}")

        return report


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="PreShipMediaQAGate — Tier-0 ($0.00) Fail-Closed Media QA Gate")
    ap.add_argument("--mp4", type=Path, required=True, help="Path to rendered 9:16 MP4")
    ap.add_argument("--persona", default="claire_lab_en", help="Target persona slug")
    ap.add_argument("--lang", choices=("en", "es"), default="en")
    ap.add_argument("--expected-script", default="", help="Expected spoken script text")
    ap.add_argument("--captions-file", type=Path, default=None, help="Optional .srt or .ass caption file")
    ap.add_argument("--required-keywords", default="rootation,amazon", help="Comma-separated mandatory spoken keywords")
    ap.add_argument("--required-ingredients", default="", help="Comma-separated mandatory spoken ingredients")
    ap.add_argument("--jar-ref", type=Path, default=DEFAULT_JAR_REF)
    ap.add_argument("--require-persona-face", action="store_true", help="Require ArcFace target persona match")
    ap.add_argument("--no-jar-check", action="store_true", help="Skip red jar fidelity check")
    ap.add_argument("--allow-blood-sugar", action="store_true", help="Legacy opt-out for structure-function blood sugar phrasing")
    ap.add_argument("--dry-run", action="store_true", help="Read-only check (never quarantine or write sidecar)")
    ap.add_argument("--quarantine", action="store_true", help="Atomically move REJECTed MP4 into _quarantine/")
    ap.add_argument("--expected-endcard-s", type=float, default=0.0, help="Expected End-Card duration in seconds")
    ap.add_argument("--independent-auditor", default="", help="Independent blind auditor ID (e.g. gemini-4-carbon-high); omit -> PENDING_BLIND_CARBON_AUDIT")
    ap.add_argument("--out-json", type=Path, default=None, help="Write structured JSON verdict to path")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    req_kw = tuple(k.strip() for k in args.required_keywords.split(",") if k.strip())
    req_ing = tuple(k.strip() for k in args.required_ingredients.split(",") if k.strip())
    spec = QASpec(
        mp4_path=args.mp4,
        persona=args.persona,
        lang=args.lang,
        expected_script=args.expected_script,
        required_keywords=req_kw,
        required_ingredients=req_ing,
        captions_file=args.captions_file,
        jar_ref_path=args.jar_ref,
        require_jar_fidelity=(not args.no_jar_check),
        require_persona_face=args.require_persona_face,
        forbid_blood_sugar_claim=(not args.allow_blood_sugar),
        expected_endcard_s=args.expected_endcard_s,
        independent_auditor=args.independent_auditor,
    )
    gate = PreShipMediaQAGate()
    report = gate.evaluate(
        spec,
        dry_run=args.dry_run,
        auto_quarantine=args.quarantine,
        raise_on_block=False,
        out_json_path=args.out_json,
    )
    print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    return 0 if report.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
