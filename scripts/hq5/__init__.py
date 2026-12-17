"""HQ-5 Competitive Intelligence, Unit Economics & Strategy Tier-0 Engine.

Zero LLM tokens. Zero external shortlink/Amazon network fetches. Zero clipboard writes (0 pbcopy).
Zero social logins, zero OTP/CAPTCHA bypass, zero Facebook automation, zero Maya.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]

ACTIVE_FB_PAGES: tuple[str, ...] = (
    "sofia",
    "carlos",
    "lupita",
    "elena",
    "hector",
    "marisol",
    "grace",
    "denise",
    "ray",
)
ES_FB_PAGES: tuple[str, ...] = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")
EN_FB_PAGES: tuple[str, ...] = ("grace", "denise", "ray")
RETIRED_PERSONAS: tuple[str, ...] = ("maya",)

PROTECTED_NON_BURNER_NAMES: tuple[str, ...] = (
    *ACTIVE_FB_PAGES,
    "claire",
    "valeria",
    "daniel",
    "maya",
)
PROTECTED_HANDLE_PREFIXES: tuple[str, ...] = (
    "sofiabienestar",
    "carlosrutina",
    "donalupita",
    "elenaenturno",
    "hectorenruta",
    "marisolaldia",
    "claire_lab",
    "soyclaire",
    "valeria_lab",
    "nora_after_five",
)

MOROCCO_DEV_CLICKS_LOCK = 280
BLOCKED_EXTERNAL_HOSTS: tuple[str, ...] = (
    "linktw.in",
    "linktwin.co",
    "amazon.com",
    "amzn.to",
    "a.co",
)

BIO_COMMISSION_PCT = 150.0
DM_COMMISSION_PCT = 50.0
BIO_PAYOUT_PER_ORDER_USD = 68.93
NORTH_STAR_MONTHLY_USD = 40000.0
NORTH_STAR_BIO_ORDERS = 581
FLOW_LIVE_RUNWAY_BASELINE_CR = 11460
FLOW_DEFAULT_CLIP_CREDITS_MAX = 24
FLOW_ABSOLUTE_CLIP_CREDITS_MAX = 45
AB_MIN_CLICKS_PER_ARM = 25
VAMPIRE_ATC_THRESHOLD_PCT = 6.0

MATHIS_STARTER_ACCOUNTS: tuple[str, ...] = (
    "mattwalterfit",
    "hunt4shredz",
    "health.is.abundance",
    "chef.collin1",
    "emmahealthrecipes",
    "nutrition.is.king",
)
MATHIS_SEARCH_QUERIES: tuple[str, ...] = (
    "healthy recipe review",
    "is it worth the hype",
    "high protein recipe test",
    "volume eating",
    "I tried the viral recipe",
)
CROSS_NICHE_LANES: tuple[str, ...] = (
    "supplements/recipes",
    "skincare",
    "fitness",
    "money_gossip",
)

GATE_WEIGHTS: dict[str, float] = {
    "Porter": 0.20,
    "Munger": 0.20,
    "Duke": 0.15,
    "Silver": 0.15,
    "Campbell": 0.15,
    "Rumelt": 0.15,
}

ACTIVE_SCHEDULE_STATUSES = frozenset({"mbs_scheduled", "scheduled"})
MAYA_RE = re.compile(r"(\bmaya\b|04_persona_maya_en\.jpg)", re.I)
_BLOCKED_DOMAIN_RE = re.compile(
    r"(?:^|[./@:?=&])(?:linktw\.in|linktwin\.co|amazon\.com|amzn\.to|a\.co)(?:$|[/#:?&=])",
    re.I,
)
_PROTECTED_TOKEN_RE = re.compile(
    r"(?:^|[@/._\-\s])(" + "|".join(re.escape(x) for x in PROTECTED_NON_BURNER_NAMES) + r")(?:$|[@/._\-\s])",
    re.I,
)

# Synced with HQ-4 Kelsey FDA/FTC & Gender-Neutral Spanish guard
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


class ZeroClickAttributionViolation(ValueError):
    """Raised fail-closed whenever a blocked attribution or affiliate URL is detected."""


class ProtectedBurnerHandleViolation(ValueError):
    """Raised fail-closed whenever a protected fleet page or persona is supplied as a burner."""


def clamp_score(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, float(value))), 2)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return {} if default is None else default


def read_text(path: Path, default: str = "") -> str:
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        pass
    return default


def is_blocked_external_url(url: str) -> bool:
    """Return True if URL or text targets linktw.in, linktwin.co, amazon.com, or amzn.to."""
    raw = unquote((url or "").strip()).lower()
    if not raw:
        return False
    try:
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
        host = (parsed.netloc or "").split(":")[0].lower()
    except ValueError:
        host = ""
    for blocked in BLOCKED_EXTERNAL_HOSTS:
        if host == blocked or host.endswith(f".{blocked}"):
            return True
    if _BLOCKED_DOMAIN_RE.search(raw):
        return True
    return False


def assert_zero_click_safe_url(url: str) -> str:
    """Fail-closed URL sanitizer rejecting linktw.in, linktwin.co, amazon.com, and amzn.to."""
    cleaned = (url or "").strip()
    if is_blocked_external_url(cleaned):
        raise ZeroClickAttributionViolation(
            f"Zero-Click Attribution Lock violation: rejected forbidden domain in URL {cleaned!r}"
        )
    return cleaned


def is_protected_burner_handle(handle_or_text: str) -> bool:
    """Return True if handle references any of the 9 active pages, Claire, Valeria, Daniel, or Maya."""
    low = (handle_or_text or "").strip().lower().lstrip("@")
    if not low:
        return False
    if low in PROTECTED_NON_BURNER_NAMES:
        return True
    if any(low.startswith(pref) for pref in PROTECTED_HANDLE_PREFIXES):
        return True
    if _PROTECTED_TOKEN_RE.search(low):
        return True
    return False


def assert_safe_burner_handle(handle_or_text: str) -> str:
    """Fail-closed check blocking active fleet pages and Claire/Valeria/Daniel/Maya as burners."""
    cleaned = (handle_or_text or "").strip()
    if is_protected_burner_handle(cleaned):
        raise ProtectedBurnerHandleViolation(
            f"Burner OpSec Lock violation: protected fleet/persona handle forbidden as burner: {cleaned!r}"
        )
    return cleaned


def find_fda_medical_claims(text: str) -> list[str]:
    return [m.group(0) for m in FDA_MEDICAL_WEIGHTLOSS_RE.finditer(text or "")]


def find_gendered_viewer_vocatives(text: str) -> list[str]:
    """Return gendered viewer vocatives while preserving family nouns like 'mi hija'."""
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


def load_block7_schedules(
    repo_root: Path = REPO_ROOT,
    phases: tuple[str, ...] = ("p1", "p2", "p4"),
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for ph in phases:
        rows = read_json(repo_root / "scratch" / "m41a" / ph / "block7_schedule.json", [])
        if isinstance(rows, list):
            out[ph] = [dict(r, _phase=ph) for r in rows if isinstance(r, dict)]
        else:
            out[ph] = []
    return out


def flatten_scheduled_posts(
    schedules_by_phase: dict[str, list[dict[str, Any]]],
    *,
    active_only: bool = True,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for ph, rows in schedules_by_phase.items():
        for row in rows:
            if not isinstance(row, dict):
                continue
            status = str(row.get("status") or "").strip().lower()
            if active_only and status not in ACTIVE_SCHEDULE_STATUSES:
                continue
            rec = dict(row)
            rec.setdefault("_phase", ph)
            items.append(rec)
    return items


def check_morocco_dev_clicks_lock(
    *,
    waterfall: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    immune_status: dict[str, Any] | None = None,
    linktwin_audit: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, int]]:
    observed: dict[str, int] = {}
    if isinstance(waterfall, dict):
        wf = waterfall.get("waterfall") or {}
        if "morocco_dev_clicks" in wf and wf["morocco_dev_clicks"] is not None:
            observed["duckdb_waterfall"] = int(wf["morocco_dev_clicks"])
    if isinstance(runway_receipt, dict):
        sl = runway_receipt.get("safety_locks") or {}
        if "morocco_dev_clicks" in sl and sl["morocco_dev_clicks"] is not None:
            observed["wave6_runway_receipt"] = int(sl["morocco_dev_clicks"])
    if isinstance(immune_status, dict):
        ab = ((immune_status.get("modules") or {}).get("attribution_buybox") or {})
        if "morocco_dev_clicks" in ab and ab["morocco_dev_clicks"] is not None:
            observed["immune_status"] = int(ab["morocco_dev_clicks"])
    if isinstance(linktwin_audit, dict) and linktwin_audit.get("morocco_dev_clicks") is not None:
        observed["linktwin_audit_48h"] = int(linktwin_audit["morocco_dev_clicks"])
    lock_ok = bool(observed) and all(v == MOROCCO_DEV_CLICKS_LOCK for v in observed.values())
    return lock_ok, observed


def scan_maya_hits(
    *,
    scheduled_posts: list[dict[str, Any]] | None = None,
    lab_registry: dict[str, Any] | None = None,
    briefs: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    for row in scheduled_posts or []:
        if not isinstance(row, dict):
            continue
        blob = " ".join(
            str(row.get(k) or "")
            for k in ("page_key", "persona", "persona_id", "caption", "video_path", "mp4_path", "filename", "id")
        )
        if MAYA_RE.search(blob):
            hits.append({"surface": f"schedule:{row.get('_phase', '?')}:{row.get('id', '?')}", "page_key": str(row.get("page_key") or "")})

    slots = (lab_registry or {}).get("slots") or {}
    if isinstance(slots, dict):
        for slot_name, slot in slots.items():
            if not isinstance(slot, dict):
                continue
            blob = " ".join(str(slot.get(k) or "") for k in ("persona", "account", "slug"))
            if MAYA_RE.search(blob):
                hits.append({"surface": f"lab_slot:{slot_name}", "page_key": str(slot.get("persona") or "")})

    for idx, b in enumerate(briefs or []):
        if not isinstance(b, dict):
            continue
        if MAYA_RE.search(json.dumps(b, ensure_ascii=False)):
            hits.append({"surface": f"hook_brief:{idx}", "page_key": str(b.get("brief_id") or "")})
    return hits


def build_gate_result(
    *,
    agent: str,
    gate_id: str,
    weight: float,
    score: float,
    status: str,
    checks: dict[str, Any],
    failing_items: list[dict[str, Any]],
    metrics: dict[str, Any],
    veto: bool = False,
) -> dict[str, Any]:
    clamped = clamp_score(score)
    return {
        "agent": agent,
        "gate_id": gate_id,
        "weight": round(float(weight), 4),
        "score": clamped,
        "weighted_contribution": round(clamped * float(weight), 2),
        "status": status,
        "veto": bool(veto),
        "checks": checks,
        "failing_items": failing_items,
        "metrics": metrics,
    }
