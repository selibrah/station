"""Shared Bilingual (ES + EN + Spanglish) Intent Classifier & Sweep Canary — Single Source of Truth.

Eliminates split-brain regex drift between:
  - Block 4 (`block4_comments.py`): Public Reels Comments & Comment-to-DM (C2DM)
  - Block 3 (`block3_closer.py`): Direct Messenger DMs & Auto-Nudge
  - Future Official Meta Graph API / ManyChat webhooks

Every classifier upgrade increments `CLASSIFIER_VERSION` so `engagement_ledger.py`
can safely auto-rescue non-permanent `status='skipped'` rows within Meta's 7-day
window while preserving fail-closed `P(dup) = 0%` locks on handled items.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

CLASSIFIER_VERSION = "v2_bilingual_2026_12_09"

# ---------------------------------------------------------------------------
# Single-Source Bilingual Patterns (ES + EN + Spanglish + Real Buyer Typos)
# ---------------------------------------------------------------------------

SPAM_RE = re.compile(
    r"(https?://|www\.|bit\.ly|wa\.me|whatsapp|telegram|t\.me/|"
    r"\bcrypto\b|\bforex\b|\bbitcoin\b|dm\s+me\s+for\s+promo|earn\s+\$\d+)",
    re.I,
)

SKEPTIC_RE = re.compile(
    r"\b(estafa|estafadores?|scam(?:mer)?|falso|fake|mentira[s]?|basura|"
    r"no\s+sirve[n]?|fraude|enga[nñ]o|pura\s+mentira|don['’]?t\s+work)\b",
    re.I,
)

LAUGH_NOISE_RE = re.compile(
    r"^(?:[\s!?.]*(?:ja|ha|je|he|ji|hi|lo+l|lmao|xd|jaja|haha){2,})+[\s!?.😂🤣]*$",
    re.I,
)

# Unified bilingual buying/product intent used by BOTH Block 4 (comments) and Block 3 (direct DMs).
# Carefully anchored so false-positive Spanish words like 'así' or 'siempre' NEVER match.
HOT_BUYER_RE = re.compile(
    r"(\?|"
    # Spanish / Spanglish / real buyer typos
    r"\bprecio[s]?\b|\bpresio[s]?\b|"
    r"cu[aá]nto(?:\s+(?:vale[n]?|cuesta[n]?|sale[n]?))?|"
    r"\bcuesta[n]?\b|\bvale[n]?\b|\bcomprar\b|\bconpra[r]?\b|\bcompro\b|"
    r"\bconsigo\b|\bcon\s*[cs]eg[ui]ir\b|[bv]e[nm]den|"
    r"d[oó]nde(?:\s+(?:lo|la|las)\s+consigo)?|"
    r"me\s+interesa|para\s+qu[eé]\s+sirve|\bsirve[n]?\b|sin\s+tarjeta|"
    r"\bgotas\b|\bdiabet[ei]s\b|env[ií]a[n]?|env[ií]o[s]?|"
    r"\bnecesito\b|\bnesesito\b|\bquiero\b|\bpedir(?:las?|los?)?\b|\bordenar(?:las?|los?)?\b|"
    r"\bamazon\b|\bamason\b|\bberberin[ae]\b|\bverberin[ae]\b|"
    r"\bgomita[s]?\b|\bfrasco[s]?\b|\bdosis\b|\bbotella[s]?\b|"
    r"una\s+y\s+t[uú]\s+dices|c[oó]mo\s+se\s+toma[n]?|c[oó]mo\s+las\s+tengo|"
    r"az[uú]car|\bazucar\b|\bs[ií]\b|\binfo\b|\binformaci[oó]n\b|\blink\b|\benlace\b|\btarjeta\b|"
    # US & LatAm geo signals (LatAm is scored hot so buyer gets warm 0-link clarification)
    r"\bcalifornia\b|\btexas\b|\bflorida\b|\bhouston\b|\bindio\b|\bchicago\b|\barizona\b|"
    r"\bm[eé]xico\b|\bcolombia\b|\bcolonbia\b|"
    # English buyer intent (covers Brave EN auto-translation 'Precio'->'Price' & direct EN buyers)
    r"\bprice[s]?\b|\bhow\s+much\b|\bcost[s]?\b|\border(?:ing|ed|s)?\b|\bbuy(?:ing)?\b|\bpurchase\b|"
    r"\bwhere\b|\bgumm(?:y|ies)\b|\bbottle[s]?\b|\bship(?:ping|s)?\b|\bdosage\b|"
    r"\binterested\b|\byes\b|\bsugar\b|\bget\s+(?:it|them|some|one)\b|"
    r"\bwant\s+(?:it|them|some|one|to)\b|\bneed\s+(?:it|them|some|one|to)\b)",
    re.I,
)

# Friendly reactions / emojis / short praise (Public Reply eligible, NEVER burns C2DM quota)
COMMENT_LOW_RE = re.compile(
    r"^(?:[\s,!?.]*(?:gracias|muchas\s+gracias|am[eé]n|bendiciones|bonito|hermosa|saludos|"
    r"excelente|genial|s[uú]per|me\s+encanta|thanks|thank\s+you|love\s+it|awesome|nice|ok|"
    r"👍|❤️|❤|🙏|👏|🔥|😍|🙌|💯))+[\s!?.]*$",
    re.I,
)

# Bilingual warm greetings / conversational DM triggers (Block 3)
WARM_DM_RE = re.compile(
    r"\b(hola|buenas|buenos|hi|hello|hey|info|informaci[oó]n|information|details|"
    r"toman|dosis|sirven|gracias|thanks|thank\s+you)\b",
    re.I,
)

# Bilingual objection or question detector (allows follow-up reply even within 24h window in Block 3)
OBJECTION_OR_QUESTION_RE = re.compile(
    r"(\?|\btarjeta\b|\bcard\b|\bingl[eé]s\b|\benglish\b|"
    r"\bprecio[s]?\b|\bprice[s]?\b|\bhow\s+much\b|\bcost[s]?\b|cu[aá]nto|c[oó]mo|d[oó]nde|\bwhere\b|"
    r"\bamazon\b|\bamason\b|env[ií]o|\bship(?:ping|s)?\b|\blink\b|\benlace\b|"
    r"\bayuda\b|\bhelp\b|\bpedir\b|\border\b|\bcomprar\b|\bbuy\b|"
    r"\bfrasco\b|\bgomita[s]?\b|\bgumm(?:y|ies)\b|\bbotella\b|\bbottle\b|\bcuesta[n]?\b)",
    re.I,
)

NON_ACTIONABLE_DM_RE = re.compile(
    r"(sent a gif|sent a sticker|sent a voice message|sent an attachment|"
    r"sent a photo|sent an image|sent a reel|shared a reel|shared a post|"
    r"envi[oó] un gif|envi[oó] una foto|envi[oó] un video|envi[oó] un sticker|envi[oó] un mensaje de voz)",
    re.I,
)

LATAM_GEO_RE = re.compile(
    r"\b(m[eé]xico|mexico|colombia|colonbia|per[uú]|peru|chile|argentina|ecuador|"
    r"venezuela|bolivia|guatemala|honduras|el\s+salvador|costa\s+rica|panam[aá]|"
    r"paraguay|uruguay|nicaragua|rep[uú]blica\s+dominicana|espa[nñ]a|spain|"
    r"bogot[aá]|cdmx|guadalajara|monterrey|medell[ií]n|lima|quito)\b",
    re.I,
)

EN_TRANSLATED_SHORT_RE = re.compile(
    r"^(?:price|cost|how much|order|order them|buy|where|info|link|yes|interested)[!?.]*$",
    re.I,
)

# ---------------------------------------------------------------------------
# Routing Buckets (Decoupled Public Reply vs C2DM)
# ---------------------------------------------------------------------------

BUCKET_HOT_US = "HOT_US"
BUCKET_HOT_LATAM = "HOT_LATAM"
BUCKET_WARM_PUBLIC = "WARM_PUBLIC"
BUCKET_SKIP = "SKIP"
BUCKET_HANDLED = "HANDLED"
BUCKET_PAGE = "PAGE"


def fold_text(text: str) -> str:
    raw = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in raw if not unicodedata.combining(ch)).lower().strip()


def detect_latam_geo(text: str) -> bool:
    return bool(LATAM_GEO_RE.search(str(text or "")))


def is_en_translated_short_comment(text: str) -> bool:
    return bool(EN_TRANSLATED_SHORT_RE.match(str(text or "").strip()))


def classify_comment_intent(
    text: str,
    *,
    already_c2dm: bool = False,
    already_replied: bool = False,
    is_latam: bool | None = None,
) -> dict[str, Any]:
    """Classify a Reel/Post comment into decoupled 4-bucket routing (Public Reply vs C2DM).

    Key invariants:
      - Spam (0) & Skeptic (10) are checked BEFORE hot keywords (so 'no sirve es estafa' -> 10, not hot).
      - Bilingual EN+ES buyer intent -> HOT_US / HOT_LATAM (82..98), Public + C2DM eligible.
      - Friendly reactions / emojis -> WARM_PUBLIC (45), Public Reply only (`c2dm_eligible=False`).
      - Generic >=6-char chatter -> WARM_PUBLIC (58), Public Reply only (`c2dm_eligible=False` — NEVER burns C2DM!).
      - Laugh noise ('jajajaja') & short <6-char friend tags ('Betsy') -> SKIP (40..42).
    """
    t = (text or "").strip()
    latam = detect_latam_geo(t) if is_latam is None else bool(is_latam)

    if already_c2dm and already_replied:
        return {
            "score": 10,
            "tier": "handled",
            "bucket": BUCKET_HANDLED,
            "c2dm_eligible": False,
            "needs_reply": False,
            "reason": "Public + C2DM already sent",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if not t:
        return {
            "score": 0,
            "tier": "low",
            "bucket": BUCKET_SKIP,
            "c2dm_eligible": False,
            "needs_reply": False,
            "reason": "Empty comment text",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if SPAM_RE.search(t):
        return {
            "score": 0,
            "tier": "low",
            "bucket": BUCKET_SKIP,
            "c2dm_eligible": False,
            "needs_reply": False,
            "reason": "Spam / external promo URL ignored",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if SKEPTIC_RE.search(t):
        return {
            "score": 10,
            "tier": "low",
            "bucket": BUCKET_SKIP,
            "c2dm_eligible": False,
            "needs_reply": False,
            "reason": "Skeptic / troll comment skipped",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if COMMENT_LOW_RE.match(t):
        return {
            "score": 45,
            "tier": "warm",
            "bucket": BUCKET_WARM_PUBLIC,
            "c2dm_eligible": False,
            "needs_reply": not already_replied,
            "reason": "Friendly reaction (public reply only, skip C2DM)",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if LAUGH_NOISE_RE.match(t):
        return {
            "score": 42,
            "tier": "low",
            "bucket": BUCKET_SKIP,
            "c2dm_eligible": False,
            "needs_reply": False,
            "reason": "Laughter / non-buying noise skipped",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    raw_hits = HOT_BUYER_RE.findall(t)
    matched = [
        (h[0] if isinstance(h, tuple) else str(h)).strip()
        for h in raw_hits
        if (h[0] if isinstance(h, tuple) else str(h)).strip()
    ]
    if matched:
        score = min(98, 82 + len(matched) * 6)
        bucket = BUCKET_HOT_LATAM if latam else BUCKET_HOT_US
        first_hit = matched[0]
        return {
            "score": score,
            "tier": "hot",
            "bucket": bucket,
            "c2dm_eligible": not already_c2dm,
            "needs_reply": not already_replied,
            "reason": f"Buying/product intent ({first_hit or 'question'})",
            "matched_terms": matched,
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if len(t) >= 6:
        # Decoupled: generic >=6-char chatter is Public-Reply warm ONLY — NEVER wastes C2DM quota!
        return {
            "score": 58,
            "tier": "warm",
            "bucket": BUCKET_WARM_PUBLIC,
            "c2dm_eligible": False,
            "needs_reply": not already_replied,
            "reason": "General comment chatter (public reply only, skip C2DM)",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    return {
        "score": 40,
        "tier": "low",
        "bucket": BUCKET_SKIP,
        "c2dm_eligible": False,
        "needs_reply": False,
        "reason": "Short / friend tag or low signal",
        "matched_terms": [],
        "is_latam": latam,
        "classifier_version": CLASSIFIER_VERSION,
    }


def classify_dm_intent(
    preview: str,
    *,
    recently_sent: bool = False,
) -> dict[str, Any]:
    """Classify a Direct Messenger DM preview using the exact same bilingual buyer lexicon."""
    prev = (preview or "").strip()
    latam = detect_latam_geo(prev)

    if NON_ACTIONABLE_DM_RE.search(prev):
        return {
            "score": 20,
            "tier": "low",
            "bucket": BUCKET_SKIP,
            "needs_reply": False,
            "reason": "Non-text / GIF / Voice",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if recently_sent and not OBJECTION_OR_QUESTION_RE.search(prev):
        return {
            "score": 15,
            "tier": "replied",
            "bucket": BUCKET_HANDLED,
            "needs_reply": False,
            "reason": "Sent in last 24h (SQLite)",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if SPAM_RE.search(prev):
        return {
            "score": 5,
            "tier": "low",
            "bucket": BUCKET_SKIP,
            "needs_reply": False,
            "reason": "Spam / promo link in DM",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    raw_hits = HOT_BUYER_RE.findall(prev)
    matched = [
        (h[0] if isinstance(h, tuple) else str(h)).strip()
        for h in raw_hits
        if (h[0] if isinstance(h, tuple) else str(h)).strip()
    ]
    if matched:
        score = min(98, 82 + len(matched) * 6)
        bucket = BUCKET_HOT_LATAM if latam else BUCKET_HOT_US
        return {
            "score": score,
            "tier": "hot",
            "bucket": bucket,
            "needs_reply": True,
            "reason": f"Buying intent ({matched[0]})",
            "matched_terms": matched,
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if WARM_DM_RE.search(prev):
        return {
            "score": 72,
            "tier": "warm",
            "bucket": BUCKET_WARM_PUBLIC,
            "needs_reply": True,
            "reason": "Warm greeting / question",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    if len(prev) >= 8:
        return {
            "score": 66,
            "tier": "warm",
            "bucket": BUCKET_WARM_PUBLIC,
            "needs_reply": True,
            "reason": "Unread message",
            "matched_terms": [],
            "is_latam": latam,
            "classifier_version": CLASSIFIER_VERSION,
        }

    return {
        "score": 45,
        "tier": "low",
        "bucket": BUCKET_SKIP,
        "needs_reply": True,
        "reason": "Short note",
        "matched_terms": [],
        "is_latam": latam,
        "classifier_version": CLASSIFIER_VERSION,
    }


def evaluate_sweep_canary(
    comments: list[dict[str, Any]],
    *,
    consecutive_empty_dom: int = 0,
    min_sample: int = 8,
    skip_rate_threshold: float = 0.70,
) -> dict[str, Any]:
    """Fail-loud runtime anomaly detector for silent-drop drift, EN translation, and DOM selector loss."""
    non_page = [c for c in (comments or []) if str(c.get("tier") or "").lower() not in ("page", "handled")]
    total = len(non_page)
    hot = sum(1 for c in non_page if str(c.get("tier") or "").lower() == "hot")
    skipped_low = sum(
        1
        for c in non_page
        if str(c.get("bucket") or "").upper() == BUCKET_SKIP or int(c.get("score") or 0) <= 42
    )
    en_short = sum(1 for c in non_page if is_en_translated_short_comment(str(c.get("text") or "")))
    skip_rate = round(skipped_low / total, 3) if total > 0 else 0.0

    alerts: list[dict[str, Any]] = []
    if consecutive_empty_dom >= 3:
        alerts.append({
            "code": "SELECTOR_ZERO_DRIFT",
            "severity": "critical",
            "message": f"Meta DOM parser returned 0 comments across {consecutive_empty_dom} consecutive sweeps — possible UI selector drift!",
        })
    if total >= min_sample and hot == 0 and skip_rate >= skip_rate_threshold:
        alerts.append({
            "code": "SILENT_SKIP_SPIKE",
            "severity": "warn",
            "message": f"Silent-drop canary triggered: {skipped_low}/{total} ({int(skip_rate * 100)}%) skipped with 0 hot buyers — verify Meta language/DOM!",
        })
    if en_short > 0:
        alerts.append({
            "code": "EN_TRANSLATION_DETECTED",
            "severity": "info",
            "message": f"Detected {en_short} English short buyer comment(s) (possible Brave EN auto-translation) — handled by {CLASSIFIER_VERSION}.",
        })

    has_critical = any(a["severity"] == "critical" for a in alerts)
    has_warn = any(a["severity"] == "warn" for a in alerts)
    return {
        "ok": not (has_critical or has_warn),
        "severity": "critical" if has_critical else ("warn" if has_warn else "ok"),
        "classifier_version": CLASSIFIER_VERSION,
        "total_non_page": total,
        "hot_count": hot,
        "skipped_low_count": skipped_low,
        "skip_rate": skip_rate,
        "en_translated_short_count": en_short,
        "consecutive_empty_dom": int(consecutive_empty_dom),
        "alerts": alerts,
    }
