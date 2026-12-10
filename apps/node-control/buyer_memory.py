#!/usr/bin/env python3
"""
buyer_memory.py — Rootation Buyer Memory Profiles, Recurring Personas & Clientele DNA

Adapts battle-tested Jazolino/Omniroute AI patterns (customer-memory, conversation-fsm
human takeover mute, burst grouping, owner VIP alerts) specifically for Rootation:
  1. Per-buyer persistent SQLite memory dossier (city/state, notes, objections, past messages,
     owner handling_guide, human takeover auto-mute).
  2. Recurring Buyer Personas (no_card_cash_buyer, burned_skeptic, wellness_sugar_seeker,
     ready_price_buyer, curious_general) with editable winning conversion playbooks.
  3. Clientele DNA aggregation (top personas, top verbatim objections, top US cities)
     that feeds directly into Block 2 (Google Flow 8s video hook generator).
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import block2_ai

STATE_DB = Path(os.environ.get("BRAVE_STATE_DB", str(Path.home() / "rootation-sofia" / "brave_transport.db")))
HUMAN_MUTE_SEC = 30 * 60  # 30 min auto-mute when human replies manually
HUMAN_MUTE_P0_SEC = 24 * 3600  # 24h auto-hold on P0 complaints, medical edges, or >=4/wholesale bulk
_DB_LOCK = threading.Lock()
_DB_INIT_PATHS: set[str] = set()

DEFAULT_PERSONAS: dict[str, dict[str, str]] = {
    "no_card_cash_buyer": {
        "label": "No Credit Card / Cash Buyer",
        "badge": "Cash / Gift Card",
        "detection_summary": "Wants to buy but has no credit/debit card or prefers paying cash",
        "playbook_prompt": (
            "PERSONA PLAYBOOK (NO CREDIT CARD / CASH BUYER): Reassure warmly! Explain they do NOT need a credit card — "
            "they can buy an Amazon Gift Card with cash ($40-$50) at Walmart, Walgreens, CVS, 7-Eleven, or grocery stores in the US, "
            "redeem the code in the Amazon app, and order Rootation Berberine Gummies easily."
        ),
        "hook_angle": "Show how easy it is to order on Amazon using cash via a Walmart/Walgreens Amazon gift card — no credit card required.",
    },
    "burned_skeptic": {
        "label": "Burned Past-Product Skeptic",
        "badge": "Skeptic",
        "detection_summary": "Tried bitter drops, cheap pills, or another brand and saw no results",
        "playbook_prompt": (
            "PERSONA PLAYBOOK (BURNED SKEPTIC): Validate their frustration genuinely without attacking other brands or making medical claims. "
            "Explain that many people stop bitter drops or huge pills after a week — these are pleasant sugar-free berberine + Ceylon cinnamon gummies "
            "(2 with dinner) designed to make staying consistent effortless for a full 30-day routine."
        ),
        "hook_angle": "Call out people who tried bitter liquid drops or giant horse pills and quit — contrast with 2 easy sugar-free gummies with dinner.",
    },
    "wellness_sugar_seeker": {
        "label": "Sugar & Daily Wellness Seeker (45+)",
        "badge": "Sugar Wellness",
        "detection_summary": "Asks about sugar balance, post-dinner heaviness, or daily wellness routine",
        "playbook_prompt": (
            "PERSONA PLAYBOOK (WELLNESS & SUGAR ROUTINE SEEKER): Reply with warm empathy and STRICT compliance — "
            "NEVER use banned medical words (medicina/cura/diabetes/insulina). Frame clearly as a daily sugar-free berberine + Ceylon cinnamon "
            "wellness supplement (2 gummies with dinner) that many adults 45+ use alongside healthy meals to support their daily routine."
        ),
        "hook_angle": "Speak directly to adults 45+ who watch their sugar intake after dinner and want a simple sugar-free daily gummy habit.",
    },
    "ready_price_buyer": {
        "label": "Ready-to-Buy Price Seeker",
        "badge": "Ready Buyer",
        "detection_summary": "Directly asks price, where to buy, or how to order right now",
        "playbook_prompt": (
            "PERSONA PLAYBOOK (READY-TO-BUY PRICE SEEKER): Be direct, warm, and zero-friction! Give the clear Amazon EE. UU. price (~$32-$40 "
            "for 60 gummies / 1-month supply), note the listing shows in English as 'Rootation Berberine Gummies' (no phone sales), "
            "and place the official raw link clearly so they can order in 1 tap."
        ),
        "hook_angle": "Address the #1 confusion directly: show the exact bottle on Amazon EE. UU. and clarify the listing title appears in English.",
    },
    "curious_general": {
        "label": "Warm Curious / General Fan",
        "badge": "Curious",
        "detection_summary": "Friendly greeting or general product curiosity",
        "playbook_prompt": (
            "PERSONA PLAYBOOK (WARM CURIOUS FAN): Welcome them warmly like a friend, ask what city in EE. UU. they're writing from if unknown, "
            "briefly share what the sugar-free berberine + Ceylon cinnamon gummies are (2 with dinner, sold only on Amazon EE. UU.), "
            "and leave the official link without pressure."
        ),
        "hook_angle": "Friendly behind-the-scenes evening kitchen routine showing how 2 sugar-free gummies fit right after dinner.",
    },
}

US_LOCATION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bindio\b", re.I), "Indio, CA"),
    (re.compile(r"\blos\s+[aá]ngeles\b", re.I), "Los Angeles, CA"),
    (re.compile(r"\bsan\s+diego\b", re.I), "San Diego, CA"),
    (re.compile(r"\bsanta\s+clara\b", re.I), "Santa Clara, CA"),
    (re.compile(r"\bsan\s+jos[eé]\b(?=.*\b(?:ca|cali|california)\b)", re.I), "San Jose, CA"),
    (re.compile(r"\bfresno\b", re.I), "Fresno, CA"),
    (re.compile(r"\bcalifornia+\b|\bcali\b", re.I), "California, US"),
    (re.compile(r"\bhouston\b", re.I), "Houston, TX"),
    (re.compile(r"\bdallas\b", re.I), "Dallas, TX"),
    (re.compile(r"\bsan\s+antonio\b", re.I), "San Antonio, TX"),
    (re.compile(r"\baustin\b", re.I), "Austin, TX"),
    (re.compile(r"\bel\s+paso\b", re.I), "El Paso, TX"),
    (re.compile(r"\btexas\b", re.I), "Texas, US"),
    (re.compile(r"\bmiami\b", re.I), "Miami, FL"),
    (re.compile(r"\borlando\b", re.I), "Orlando, FL"),
    (re.compile(r"\bkissimmee\b", re.I), "Kissimmee, FL"),
    (re.compile(r"\bflorida\b", re.I), "Florida, US"),
    (re.compile(r"\bnorth\s+carolina\b|\bnorte\s+carolina\b|\bnor\s+carolina\b|\bcarolina\s+del\s+norte\b", re.I), "North Carolina, US"),
    (re.compile(r"\bsouth\s+carolina\b|\bcarolina\s+del\s+sur\b", re.I), "South Carolina, US"),
    (re.compile(r"\bnew\s+jersey\b|\bnueva\s+jersey\b", re.I), "New Jersey, US"),
    (re.compile(r"\bnew\s+mexico\b|\bnuevo\s+m[eé]xico\b", re.I), "New Mexico, US"),
    (re.compile(r"\bphoenix\b|\btucson\b|\barizona\b", re.I), "Arizona, US"),
    (re.compile(r"\bchicago\b|\billinois\b", re.I), "Chicago, IL"),
    (re.compile(r"\bnew\s+york\b|\bnueva\s+york\b|\bbronx\b|\bqueens\b", re.I), "New York, NY"),
    (re.compile(r"\blas\s+vegas\b|\bnevada\b", re.I), "Nevada, US"),
    (re.compile(r"\bdenver\b|\bcolorado\b", re.I), "Colorado, US"),
    (re.compile(r"\batlanta\b|\bgeorgia\b", re.I), "Georgia, US"),
    (re.compile(r"\bvirginia\b", re.I), "Virginia, US"),
    (re.compile(r"\bwashington\b", re.I), "Washington, US"),
    (re.compile(r"\boreg[oó]n\b", re.I), "Oregon, US"),
    (re.compile(r"\butah\b", re.I), "Utah, US"),
    (re.compile(r"\bmichigan\b", re.I), "Michigan, US"),
    (re.compile(r"\bohio\b", re.I), "Ohio, US"),
    (re.compile(r"\bpennsylvania\b|\bpensilvania\b", re.I), "Pennsylvania, US"),
    (re.compile(r"\bmassachusetts\b", re.I), "Massachusetts, US"),
    (re.compile(r"\bmaryland\b", re.I), "Maryland, US"),
    (re.compile(r"\btennessee\b", re.I), "Tennessee, US"),
    (re.compile(r"\boklahoma\b", re.I), "Oklahoma, US"),
    (re.compile(r"\bkansas\b", re.I), "Kansas, US"),
    (re.compile(r"\bconnecticut\b", re.I), "Connecticut, US"),
    (re.compile(r"\bminnesota\b", re.I), "Minnesota, US"),
    (re.compile(r"\bwisconsin\b", re.I), "Wisconsin, US"),
    (re.compile(r"\bindiana\b", re.I), "Indiana, US"),
    (re.compile(r"\bmissouri\b", re.I), "Missouri, US"),
    (re.compile(r"\blouisiana\b|\bluisiana\b", re.I), "Louisiana, US"),
    (re.compile(r"\balabama\b", re.I), "Alabama, US"),
    (re.compile(r"\bkentucky\b", re.I), "Kentucky, US"),
    (re.compile(r"\bpuerto\s+rico\b", re.I), "Puerto Rico, US"),
]

OBJECTION_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    ("no_credit_card", "No credit/debit card (wants cash)", re.compile(r"(no\s+tengo\s+tarjeta|sin\s+tarjeta|solo\s+efectivo|cash|no\s+card|pagar\s+en\s+efectivo)", re.I)),
    ("past_product_failed", "Tried drops/pills before with no results", re.compile(r"(en\s+gotas|y\s+nada|no\s+me\s+sirvi|no\s+me\s+hicieron|por\s+\d+\s+meses.*nada|no\s+funciona|ya\s+prob[eé]|ya\s+compr[eé].*(gotas|pastillas|c[aá]psulas))", re.I)),
    ("authenticity_concern", "Wants to confirm the official authentic Rootation bottle", re.compile(r"(es\s+el\s+original|el\s+original|es\s+este|son\s+originales|falso|aut[eé]ntic[oa])", re.I)),
    ("sugar_wellness_question", "Asked about sugar balance / wellness", re.compile(r"(az[uú]car|azucar|glucosa|diabetes|diabetis|diavet|insulina|regular\s+[eé]l\s+az)", re.I)),
    ("price_or_how_to_buy", "Asked price / how to order", re.compile(r"(cu[aá]nto|cuestan|pre\s*cio|price|c[oó]mo\s+(la|las)\s+(consigo|con\s*[cs]egir|tengo|compro)|conpra|compear|[bv]e[nm]den|p[aá]samelo|necesito\s+uno|nesesito\s+uno|d[oó]nde)", re.I)),
    ("wants_phone_order", "Asked for phone number / WhatsApp order", re.compile(r"(tel[eé]fono|\btlf\b|\bcel\b|llamar|whatsapp|wasap|\bwsp\b|n[uú]mero\s+para\s+pedir|por\s+tel[eé]fono)", re.I)),
    ("english_amazon_friction", "Confused by English Amazon listing or Prime shipping", re.compile(r"(est[aá]\s+en\s+ingl[eé]s|en\s+ingl[eé]s|no\s+entiendo\s+amazon|no\s+s[eé]\s+usar\s+amazon|no\s+lo\s+encuentro|add\s+to\s+cart|env[ií]o\s+gratis|cu[aá]nto\s+tarda|\bprime\b)", re.I)),
    ("label_ingredients_proof", "Wants 0g sugar / Ceylon Cinnamon nutrition label proof", re.compile(r"(etiqueta|tabla\s+nutricional|carbohidratos|edulcorante|stevia|ceil[aá]n|ceylon|\b0g\b|sin\s+az[uú]car)", re.I)),
]

VIP_ALERT_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "Order issue / Complaint — handle personally",
        re.compile(
            r"(?:\bno\s+me\s+(?:lleg[oó]|llegaron|han\s+llegado|ha\s+llegado)\b"
            r"|\b(?:no|nunca)\s+\w*lleg\w*"
            r"|\b(?:estafa|fraude|reembolso|devoluci[oó]n|devolver|cancelar\s+(?:el\s+)?pedido|me\s+cobraron|da[ñn]ad[oa]s?|rot[oa]s?|queja|mal\s+servicio|enga[ñn]o|no\s+sirven?)\b)",
            re.I,
        ),
    ),
    (
        "Medical / Safety question — handle personally",
        re.compile(
            r"(?:\b(?:embarazad[ao]s?|embaras\w*|lactancia|amamantando|quimioterapia|di[aá]lisis|"
            r"reacci[oó]n\s+al[eé]rgica|alergia\s+grave|hospitalizad[ao]s?|efectos?\s+secundarios?\s+graves?|"
            r"diavet\w*|diabetis|metformina|insulina|ozempic|presi[oó]n\s+alta|hipertensi[oó]n|"
            r"me\s+duele\s+el\s+est[oó]mago|dolor\s+de\s+est[oó]mago|mareos?\s+fuertes?|bajar\s+de\s+peso|reseta|receta\s+m[eé]dica)\b)",
            re.I,
        ),
    ),
    (
        "VIP Bulk / Multi-bottle buyer — handle personally",
        re.compile(
            r"(?:\b(?:[2-9]|[1-9]\d+)\s*(?:frascos|botes|botellas|cajas|unidades)\b"
            r"|\b(?:dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|doce|docena|varios|varias)\s+(?:de\s+)?(?:frascos|botes|botellas|cajas|unidades)\b"
            r"|\b(?:mayoreo|por\s+mayor|revender|reventa|distribuidor|distribuidora|mi\s+tienda|negocio\s+propio)\b)",
            re.I,
        ),
    ),
]

_WHOLESALE_P0_RE = re.compile(
    r"\b(?:mayoreo|por\s+mayor|revender|reventa|distribuidor|distribuidora|mi\s+tienda|negocio\s+propio|wholesale)\b",
    re.I,
)
_BULK_4PLUS_P0_RE = re.compile(
    r"(?:\b(?:[4-9]|[1-9]\d+)\s*(?:frascos|botes|botellas|cajas|unidades)\b"
    r"|\b(?:cuatro|cinco|seis|siete|ocho|nueve|diez|doce|docena|varios|varias)\s+(?:de\s+)?(?:frascos|botes|botellas|cajas|unidades)\b)",
    re.I,
)


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def normalize_buyer_key(name: str) -> str:
    """Accent-folded canonical buyer lookup key for cross-table matching."""
    raw = unicodedata.normalize("NFKD", str(name or ""))
    stripped = "".join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _first_name(name: str) -> str:
    parts = (name or "").strip().split()
    return parts[0][:24] if parts else ""


def init_memory_db(db_path: Path | None = None) -> sqlite3.Connection:
    p = Path(db_path or STATE_DB)
    p.parent.mkdir(parents=True, exist_ok=True)
    resolved = str(p.resolve())
    with _DB_LOCK:
        need_init = (resolved not in _DB_INIT_PATHS) or (not p.exists()) or (p.stat().st_size == 0)
        conn = sqlite3.connect(str(p), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000;")
        if need_init:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS buyer_profiles (
                    buyer_key TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    first_name TEXT NOT NULL DEFAULT '',
                    persona_id TEXT NOT NULL DEFAULT 'curious_general',
                    relationship_tier TEXT NOT NULL DEFAULT 'new',
                    city_state TEXT NOT NULL DEFAULT '',
                    profile_bio TEXT NOT NULL DEFAULT '',
                    objections_json TEXT NOT NULL DEFAULT '[]',
                    notes_json TEXT NOT NULL DEFAULT '[]',
                    handling_guide TEXT NOT NULL DEFAULT '',
                    custom_tags_json TEXT NOT NULL DEFAULT '[]',
                    human_muted_until REAL NOT NULL DEFAULT 0,
                    vip_alert TEXT NOT NULL DEFAULT '',
                    total_inbound INTEGER NOT NULL DEFAULT 0,
                    total_outbound INTEGER NOT NULL DEFAULT 0,
                    first_seen_at REAL NOT NULL DEFAULT 0,
                    last_seen_at REAL NOT NULL DEFAULT 0,
                    enriched_at REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS buyer_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    buyer_key TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    body TEXT NOT NULL,
                    ts REAL NOT NULL,
                    UNIQUE(buyer_key, direction, body)
                );

                CREATE TABLE IF NOT EXISTS persona_playbooks (
                    persona_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    badge TEXT NOT NULL,
                    detection_summary TEXT NOT NULL,
                    playbook_prompt TEXT NOT NULL,
                    hook_angle TEXT NOT NULL,
                    updated_at REAL NOT NULL DEFAULT 0
                );
                """
            )
            # Phase 1 additive schema migration for Sales Funnel Truth & SLA tracking (zero data loss)
            existing_cols = {
                str(r[1]) for r in conn.execute("PRAGMA table_info(buyer_profiles)").fetchall()
            }
            for col_name, col_def in (
                ("page_key", "TEXT NOT NULL DEFAULT ''"),
                ("funnel_stage", "TEXT NOT NULL DEFAULT 'inquiry'"),
                ("last_inbound_at", "REAL NOT NULL DEFAULT 0"),
                ("last_outbound_at", "REAL NOT NULL DEFAULT 0"),
                ("link_sent_at", "REAL NOT NULL DEFAULT 0"),
                ("first_response_sec", "REAL NOT NULL DEFAULT -1"),
                ("nudge_count", "INTEGER NOT NULL DEFAULT 0"),
                ("last_nudge_at", "REAL NOT NULL DEFAULT 0"),
                ("nudge_dismissed", "INTEGER NOT NULL DEFAULT 0"),
                ("stage_updated_at", "REAL NOT NULL DEFAULT 0"),
                ("stage_manual", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE buyer_profiles ADD COLUMN {col_name} {col_def}")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_buyer_profiles_stage ON buyer_profiles(page_key, funnel_stage, last_seen_at DESC)"
            )
            now = time.time()
            for pid, meta in DEFAULT_PERSONAS.items():
                conn.execute(
                    """
                    INSERT OR IGNORE INTO persona_playbooks
                      (persona_id, label, badge, detection_summary, playbook_prompt, hook_angle, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pid, meta["label"], meta["badge"], meta["detection_summary"], meta["playbook_prompt"], meta["hook_angle"], now),
                )
            conn.commit()
            _DB_INIT_PATHS.add(resolved)
    return conn


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        v = json.loads(raw)
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()]
    except Exception:
        pass
    return []


def extract_city_state(text: str) -> str:
    raw = text or ""
    folded = normalize_buyer_key(raw)
    for pat, label in US_LOCATION_PATTERNS:
        if pat.search(raw) or (folded and pat.search(folded)):
            return label
    m = re.search(r"(?:Lives in|From|Vive en|Bibo en|Vivo en|De)\s+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s]+,?\s*(?:CA|TX|FL|NY|NJ|GA|NC|SC|AZ|NV|IL|VA|WA|OR|CO|UT|OH|PA|MA|MD|TN|OK|KS|CT|MN|WI|IN|MO|LA|AL|KY|PR|[A-Za-z\s]{2,20}))", raw, re.I)
    if m:
        return m.group(1).strip()[:40]
    m_st = re.search(r"\b(?:en|de)\s+[A-Za-zÁÉÍÓÚÑáéíóúñ]+(?:\s+[A-Za-zÁÉÍÓÚÑáéíóúñ]+)?\s*,?\s*(CA|TX|FL|NY|NJ|GA|NC|SC|AZ|NV|IL|VA|WA|OR|CO|UT|OH|PA|MA|MD|TN)\b", raw)
    if m_st:
        return f"{m_st.group(1).upper()}, US"
    return ""


def detect_objections(text: str) -> list[str]:
    found: list[str] = []
    for code, _, pat in OBJECTION_RULES:
        if pat.search(text or ""):
            found.append(code)
    return found


def classify_persona(all_text: str, objections: list[str]) -> str:
    if "no_credit_card" in objections:
        return "no_card_cash_buyer"
    if "past_product_failed" in objections:
        return "burned_skeptic"
    if "sugar_wellness_question" in objections:
        return "wellness_sugar_seeker"
    if "price_or_how_to_buy" in objections or "english_amazon_friction" in objections or "wants_phone_order" in objections:
        return "ready_price_buyer"
    return "curious_general"


def detect_vip_alert(text: str) -> str:
    raw = text or ""
    folded = normalize_buyer_key(raw)
    for label, pat in VIP_ALERT_RULES:
        if pat.search(raw) or (folded and pat.search(folded)):
            return label
    return ""


def is_p0_human_hold_alert(alert_label: str, raw_text: str = "") -> bool:
    """Return True when alert/text requires immediate 24h human hold (Complaint, Medical/Safety, or Bulk>=4/Wholesale)."""
    raw = raw_text or ""
    folded = normalize_buyer_key(raw)
    eff_label = (alert_label or "").strip() or (detect_vip_alert(raw) if raw else "")
    low = eff_label.lower()
    if any(k in low for k in ("complaint", "issue", "refund", "medical", "safety")):
        return True
    if any(k in low for k in ("wholesale", "mayoreo")):
        return True
    if any(k in low for k in ("bulk", "multi-bottle")):
        if _WHOLESALE_P0_RE.search(raw) or (folded and _WHOLESALE_P0_RE.search(folded)):
            return True
        if _BULK_4PLUS_P0_RE.search(raw) or (folded and _BULK_4PLUS_P0_RE.search(folded)):
            return True
    return False


def _row_to_profile(
    row: sqlite3.Row,
    personas_map: dict[str, dict[str, Any]],
    messages: list[dict[str, Any]] | None = None,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    pid = row["persona_id"] if row["persona_id"] in personas_map else "curious_general"
    pmeta = personas_map[pid]
    now = float(now if now is not None else time.time())
    muted_until = float(row["human_muted_until"] or 0.0)
    keys = set(row.keys())
    last_in = float(row["last_inbound_at"] or 0.0) if "last_inbound_at" in keys else 0.0
    last_out = float(row["last_outbound_at"] or 0.0) if "last_outbound_at" in keys else 0.0
    link_at = float(row["link_sent_at"] or 0.0) if "link_sent_at" in keys else 0.0
    stage_manual = bool(row["stage_manual"]) if "stage_manual" in keys else False
    raw_stage = str(row["funnel_stage"] or "inquiry") if "funnel_stage" in keys else "inquiry"
    objs = _parse_json_list(row["objections_json"])
    eff_stage = _derive_funnel_stage(
        total_in=int(row["total_inbound"] or 0),
        total_out=int(row["total_outbound"] or 0),
        objections=objs,
        link_sent_at=link_at,
        last_in_at=last_in,
        last_out_at=last_out,
        manual_stage=raw_stage,
        stage_manual=stage_manual,
        now=now,
    )
    return {
        "buyer_key": row["buyer_key"],
        "page_key": str(row["page_key"] or "") if "page_key" in keys else "",
        "display_name": row["display_name"],
        "first_name": row["first_name"] or _first_name(row["display_name"]),
        "persona_id": pid,
        "persona_label": pmeta["label"],
        "persona_badge": pmeta["badge"],
        "relationship_tier": row["relationship_tier"],
        "funnel_stage": eff_stage,
        "stage_manual": stage_manual,
        "city_state": row["city_state"] or "",
        "profile_bio": row["profile_bio"] or "",
        "objections": objs,
        "notes": _parse_json_list(row["notes_json"]),
        "handling_guide": row["handling_guide"] or "",
        "custom_tags": _parse_json_list(row["custom_tags_json"]),
        "human_muted": muted_until > now,
        "human_muted_until": muted_until,
        "vip_alert": row["vip_alert"] or "",
        "total_inbound": int(row["total_inbound"] or 0),
        "total_outbound": int(row["total_outbound"] or 0),
        "is_returning": (int(row["total_outbound"] or 0) > 0) or (int(row["total_inbound"] or 0) >= 2),
        "first_seen_at": float(row["first_seen_at"] or 0),
        "last_seen_at": float(row["last_seen_at"] or 0),
        "last_inbound_at": last_in,
        "last_outbound_at": last_out,
        "link_sent_at": link_at,
        "first_response_sec": float(row["first_response_sec"]) if ("first_response_sec" in keys and row["first_response_sec"] is not None) else -1.0,
        "nudge_count": int(row["nudge_count"] or 0) if "nudge_count" in keys else 0,
        "last_nudge_at": float(row["last_nudge_at"] or 0.0) if "last_nudge_at" in keys else 0.0,
        "nudge_dismissed": bool(int(row["nudge_dismissed"] or 0)) if "nudge_dismissed" in keys else False,
        "enriched_at": float(row["enriched_at"] or 0),
        "recent_messages": messages or [],
    }


def list_personas(db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = init_memory_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM persona_playbooks ORDER BY persona_id").fetchall()
        counts = dict(conn.execute("SELECT persona_id, COUNT(*) FROM buyer_profiles GROUP BY persona_id").fetchall())
        sends = dict(
            conn.execute(
                "SELECT persona_id, SUM(total_outbound) FROM buyer_profiles GROUP BY persona_id"
            ).fetchall()
        )
        out = []
        for r in rows:
            pid = r["persona_id"]
            out.append({
                "persona_id": pid,
                "label": r["label"],
                "badge": r["badge"],
                "detection_summary": r["detection_summary"],
                "playbook_prompt": r["playbook_prompt"],
                "hook_angle": r["hook_angle"],
                "buyer_count": int(counts.get(pid) or 0),
                "replies_sent": int(sends.get(pid) or 0),
            })
        out.sort(key=lambda x: (-x["buyer_count"], x["persona_id"]))
        return out
    finally:
        conn.close()


def _personas_map(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute("SELECT * FROM persona_playbooks").fetchall()
    return {r["persona_id"]: dict(r) for r in rows}


def update_persona_playbook(persona_id: str, playbook_prompt: str, hook_angle: str | None = None, db_path: Path | None = None) -> dict[str, Any]:
    conn = init_memory_db(db_path)
    try:
        row = conn.execute("SELECT * FROM persona_playbooks WHERE persona_id=?", (persona_id,)).fetchone()
        if not row:
            return {"ok": False, "error": f"Unknown persona_id: {persona_id}"}
        next_prompt = (playbook_prompt or "").strip()[:1200] or row["playbook_prompt"]
        next_angle = (hook_angle or "").strip()[:400] if hook_angle is not None else row["hook_angle"]
        conn.execute(
            "UPDATE persona_playbooks SET playbook_prompt=?, hook_angle=?, updated_at=? WHERE persona_id=?",
            (next_prompt, next_angle, time.time(), persona_id),
        )
        conn.commit()
        return {"ok": True, "persona_id": persona_id}
    finally:
        conn.close()


VALID_FUNNEL_STAGES = ("inquiry", "objection", "link_sent", "stalled_24h", "purchased", "closed")
STALLED_THRESHOLD_SEC = 20.0 * 3600.0
_LINK_DETECT_RE = re.compile(r"(?:linktw\.in/|linktwin\.co/|amzn\.to/|amazon\.com)", re.IGNORECASE)


def _contains_amazon_or_link(text: str) -> bool:
    return bool(_LINK_DETECT_RE.search(str(text or "")))


def _derive_funnel_stage(
    *,
    total_in: int,
    total_out: int,
    objections: list[str],
    link_sent_at: float,
    last_in_at: float,
    last_out_at: float,
    manual_stage: str = "",
    stage_manual: bool = False,
    now: float | None = None,
) -> str:
    """Deterministically compute a buyer's live funnel stage (respecting manual Won/Closed locks)."""
    ts = float(now if now is not None else time.time())
    m_st = str(manual_stage or "").strip().lower()
    if stage_manual and m_st in ("purchased", "closed"):
        return m_st
    if stage_manual and m_st in VALID_FUNNEL_STAGES and m_st != "inquiry":
        # Manual override to stalled_24h/link_sent stays unless new inbound/outbound advances it
        if m_st == "stalled_24h" and last_in_at <= max(last_out_at, link_sent_at):
            return "stalled_24h"
    if link_sent_at > 0.0:
        if last_in_at <= link_sent_at and (ts - link_sent_at) >= STALLED_THRESHOLD_SEC:
            return "stalled_24h"
        return "link_sent"
    if total_out > 0:
        ref_out = last_out_at or 0.0
        if ref_out > 0.0 and last_in_at <= ref_out and (ts - ref_out) >= STALLED_THRESHOLD_SEC:
            return "stalled_24h"
        return "objection" if objections else "inquiry"
    return "objection" if objections else "inquiry"


def _resolve_scoped_buyer_key(conn: sqlite3.Connection, bname: str, page_key: str = "") -> tuple[str, sqlite3.Row | None]:
    """Resolve `(page_key, buyer_key)` without breaking legacy rows or colliding across sibling pages.

    - Checks `f"{pk}::{base_key}"` first when `page_key` is provided.
    - Falls back to legacy bare `base_key` ONLY if it does not exist yet or belongs to the same `page_key` (or empty).
    - If bare `base_key` already belongs to a DIFFERENT page_key, isolates the new page under `f"{pk}::{base_key}"`.
    """
    base_key = _key(bname)
    if not base_key:
        return "", None
    pk = str(page_key or "").strip().lower()
    if pk and pk != "unknown":
        scoped = f"{pk}::{base_key}"
        scoped_row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (scoped,)).fetchone()
        if scoped_row is not None:
            return scoped, scoped_row
        legacy_row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (base_key,)).fetchone()
        if legacy_row is None:
            return base_key, None
        legacy_pk = str(legacy_row["page_key"] or "").strip().lower()
        if not legacy_pk or legacy_pk in ("unknown", pk):
            return base_key, legacy_row
        # Cross-page collision detected! Isolate cleanly under `(page_key, buyer_key)` composite key.
        return scoped, None
    row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (base_key,)).fetchone()
    return base_key, row


def ingest_buyer_touchpoint(
    buyer_name: str,
    inbound_messages: list[str] | None = None,
    outbound_messages: list[str] | None = None,
    *,
    manual_human_detected: bool = False,
    profile_bio: str = "",
    page_key: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Upsert buyer memory profile scoped by `(page_key, buyer_key)`, auto-extract city/objections/persona/VIP alert/funnel stage."""
    bname = (buyer_name or "").strip()
    if not _key(bname):
        return {}

    now = time.time()
    pk = str(page_key or "").strip().lower()
    try:
        import conversation_qa as _cqa
        _is_noise = _cqa.is_dom_noise_bubble
    except Exception:
        _is_noise = lambda _s: False  # noqa: E731
    in_msgs = [m.strip() for m in (inbound_messages or []) if m and m.strip() and not _is_noise(m)]
    out_msgs = [m.strip() for m in (outbound_messages or []) if m and m.strip() and not _is_noise(m)]

    conn = init_memory_db(db_path)
    try:
        bkey, existing = _resolve_scoped_buyer_key(conn, bname, pk)
        ex_keys = set(existing.keys()) if existing else set()

        # Persist unique messages with monotonic micro-offset timestamps to preserve burst ordering
        new_in_cnt = 0
        for idx_m, m in enumerate(in_msgs):
            cur = conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'inbound', ?, ?)",
                (bkey, m[:600], now + idx_m * 0.001),
            )
            new_in_cnt += cur.rowcount
        new_out_cnt = 0
        for idx_m, m in enumerate(out_msgs):
            cur = conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'outbound', ?, ?)",
                (bkey, m[:600], now + (len(in_msgs) + idx_m) * 0.001),
            )
            new_out_cnt += cur.rowcount

        all_in_rows = conn.execute(
            "SELECT body FROM buyer_messages WHERE buyer_key=? AND direction='inbound' ORDER BY ts ASC",
            (bkey,),
        ).fetchall()
        combined_in = "\n".join(r["body"] for r in all_in_rows) + ("\n" + profile_bio if profile_bio else "")

        city = extract_city_state(combined_in) or (existing["city_state"] if existing else "")
        old_objs = _parse_json_list(existing["objections_json"]) if existing else []
        new_objs = detect_objections(combined_in)
        merged_objs = list(dict.fromkeys(old_objs + new_objs))[:8]

        # Only auto-classify persona if not manually overridden or still curious_general
        auto_pid = classify_persona(combined_in, merged_objs)
        persona_id = existing["persona_id"] if (existing and existing["persona_id"] != "curious_general" and auto_pid == "curious_general") else auto_pid

        old_notes = _parse_json_list(existing["notes_json"]) if existing else []
        notes = list(old_notes)
        if city and not any(city.lower() in n.lower() for n in notes):
            notes.append(f"Located in {city}")
        for code, desc, _ in OBJECTION_RULES:
            if code in new_objs and code in ("no_credit_card", "past_product_failed", "wants_phone_order", "english_amazon_friction"):
                if not any(desc.lower() in n.lower() for n in notes):
                    notes.append(desc)
        notes = notes[-6:]

        new_vip = detect_vip_alert(combined_in)
        vip = new_vip or (existing["vip_alert"] if existing else "")
        tot_in = (int(existing["total_inbound"]) if existing else 0) + new_in_cnt
        tot_out = (int(existing["total_outbound"]) if existing else 0) + new_out_cnt
        if tot_in == 0 and in_msgs:
            tot_in = len(in_msgs)

        tier = "vip" if vip else ("hot_closer" if persona_id in ("no_card_cash_buyer", "burned_skeptic", "ready_price_buyer") else ("returning" if tot_out > 0 else "new"))

        muted_until = float(existing["human_muted_until"]) if existing else 0.0
        if manual_human_detected:
            muted_until = max(muted_until, now + HUMAN_MUTE_SEC)
        had_new_in = (new_in_cnt > 0) or (bool(in_msgs) and not existing)
        if new_vip and is_p0_human_hold_alert(new_vip, combined_in) and (had_new_in or not (existing and existing["vip_alert"])):
            muted_until = max(muted_until, now + HUMAN_MUTE_P0_SEC)

        next_bio = (profile_bio or "").strip()[:320] or (existing["profile_bio"] if existing else "")
        enriched_at = now if profile_bio else (float(existing["enriched_at"]) if existing else 0.0)

        # Phase 1 Funnel & SLA timestamps
        prev_pk = str(existing["page_key"] or "") if (existing and "page_key" in ex_keys) else ""
        next_pk = pk or prev_pk
        prev_in_at = float(existing["last_inbound_at"] or 0.0) if (existing and "last_inbound_at" in ex_keys) else 0.0
        prev_out_at = float(existing["last_outbound_at"] or 0.0) if (existing and "last_outbound_at" in ex_keys) else 0.0
        prev_link_at = float(existing["link_sent_at"] or 0.0) if (existing and "link_sent_at" in ex_keys) else 0.0
        prev_ttfr = float(existing["first_response_sec"]) if (existing and "first_response_sec" in ex_keys and existing["first_response_sec"] is not None) else -1.0
        prev_stage_manual = bool(existing["stage_manual"]) if (existing and "stage_manual" in ex_keys) else False
        prev_stage = str(existing["funnel_stage"] or "inquiry") if (existing and "funnel_stage" in ex_keys) else "inquiry"
        first_seen = float(existing["first_seen_at"] or now) if existing else now

        next_in_at = now if (new_in_cnt > 0 or (in_msgs and prev_in_at == 0.0)) else prev_in_at
        next_out_at = now if (new_out_cnt > 0 or (out_msgs and prev_out_at == 0.0)) else prev_out_at
        sent_link_now = any(_contains_amazon_or_link(m) for m in out_msgs)
        next_link_at = now if sent_link_now else prev_link_at
        next_ttfr = prev_ttfr
        if next_ttfr < 0.0 and next_out_at > 0.0 and first_seen > 0.0 and next_out_at >= first_seen:
            next_ttfr = round(max(0.0, next_out_at - first_seen), 1)

        next_stage = _derive_funnel_stage(
            total_in=tot_in,
            total_out=tot_out,
            objections=merged_objs,
            link_sent_at=next_link_at,
            last_in_at=next_in_at,
            last_out_at=next_out_at,
            manual_stage=prev_stage,
            stage_manual=prev_stage_manual,
            now=now,
        )

        if not existing:
            conn.execute(
                """
                INSERT INTO buyer_profiles (
                    buyer_key, page_key, display_name, first_name, persona_id, relationship_tier, funnel_stage,
                    city_state, profile_bio, objections_json, notes_json, handling_guide, custom_tags_json,
                    human_muted_until, vip_alert, total_inbound, total_outbound,
                    first_seen_at, last_seen_at, last_inbound_at, last_outbound_at, link_sent_at,
                    first_response_sec, nudge_count, stage_updated_at, stage_manual, enriched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '[]', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, ?)
                """,
                (
                    bkey, next_pk, bname, _first_name(bname), persona_id, tier, next_stage,
                    city, next_bio, json.dumps(merged_objs), json.dumps(notes),
                    muted_until, vip, tot_in, tot_out,
                    now, now, next_in_at, next_out_at, next_link_at,
                    next_ttfr, now, enriched_at,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE buyer_profiles SET
                    page_key=?, display_name=?, persona_id=?, relationship_tier=?, funnel_stage=?, city_state=?,
                    profile_bio=?, objections_json=?, notes_json=?, human_muted_until=?,
                    vip_alert=?, total_inbound=?, total_outbound=?, last_seen_at=?,
                    last_inbound_at=?, last_outbound_at=?, link_sent_at=?, first_response_sec=?,
                    stage_updated_at=?, enriched_at=?
                WHERE buyer_key=?
                """,
                (
                    next_pk, bname, persona_id, tier, next_stage, city, next_bio,
                    json.dumps(merged_objs), json.dumps(notes), muted_until,
                    vip, tot_in, tot_out, now,
                    next_in_at, next_out_at, next_link_at, next_ttfr,
                    now if next_stage != prev_stage else float(existing["stage_updated_at"] or now),
                    enriched_at, bkey,
                ),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        return _row_to_profile(row, _personas_map(conn))
    finally:
        conn.close()


def get_buyer_profile(buyer_name: str, db_path: Path | None = None, *, page_key: str = "") -> dict[str, Any] | None:
    if not _key(buyer_name):
        return None
    conn = init_memory_db(db_path)
    try:
        bkey, row = _resolve_scoped_buyer_key(conn, buyer_name, page_key=page_key)
        if not row:
            return None
        msg_rows = conn.execute(
            "SELECT direction, body, ts FROM buyer_messages WHERE buyer_key=? ORDER BY ts DESC, id DESC LIMIT 12",
            (bkey,),
        ).fetchall()
        msgs = [{"direction": r["direction"], "body": r["body"], "ts": float(r["ts"])} for r in reversed(msg_rows)]
        return _row_to_profile(row, _personas_map(conn), msgs)
    finally:
        conn.close()


def list_buyer_profiles(
    limit: int = 40,
    persona_filter: str = "",
    db_path: Path | None = None,
    *,
    page_key: str = "",
) -> list[dict[str, Any]]:
    conn = init_memory_db(db_path)
    try:
        pmap = _personas_map(conn)
        clauses: list[str] = []
        params: list[Any] = []
        if persona_filter:
            clauses.append("persona_id=?")
            params.append(persona_filter)
        pk = str(page_key or "").strip().lower()
        if pk and pk != "all":
            clauses.append("LOWER(page_key)=?")
            params.append(pk)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        rows = conn.execute(
            f"SELECT * FROM buyer_profiles {where} ORDER BY last_seen_at DESC LIMIT ?",
            params,
        ).fetchall()
        return [_row_to_profile(r, pmap) for r in rows]
    finally:
        conn.close()


def update_buyer_profile_manual(
    buyer_name: str,
    *,
    persona_id: str | None = None,
    city_state: str | None = None,
    handling_guide: str | None = None,
    notes: list[str] | None = None,
    profile_bio: str | None = None,
    human_mute_minutes: int | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    bkey = _key(buyer_name)
    if not bkey:
        return {"ok": False, "error": "buyer_name required"}
    # Ensure row exists first
    if not get_buyer_profile(buyer_name, db_path=db_path):
        ingest_buyer_touchpoint(buyer_name, db_path=db_path)

    conn = init_memory_db(db_path)
    try:
        row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        pmap = _personas_map(conn)
        next_pid = persona_id if (persona_id and persona_id in pmap) else row["persona_id"]
        next_city = city_state.strip()[:40] if city_state is not None else row["city_state"]
        next_guide = handling_guide.strip()[:400] if handling_guide is not None else row["handling_guide"]
        next_notes = [n.strip()[:140] for n in notes if n.strip()][:6] if notes is not None else _parse_json_list(row["notes_json"])
        next_bio = profile_bio.strip()[:320] if profile_bio is not None else row["profile_bio"]
        next_mute = float(row["human_muted_until"] or 0.0)
        if human_mute_minutes is not None:
            next_mute = (time.time() + human_mute_minutes * 60) if human_mute_minutes > 0 else 0.0

        conn.execute(
            """
            UPDATE buyer_profiles SET
                persona_id=?, city_state=?, handling_guide=?, notes_json=?, profile_bio=?, human_muted_until=?
            WHERE buyer_key=?
            """,
            (next_pid, next_city, next_guide, json.dumps(next_notes), next_bio, next_mute, bkey),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        return {"ok": True, "profile": _row_to_profile(updated, pmap)}
    finally:
        conn.close()


def format_memory_and_persona_for_prompt(
    buyer_name: str,
    db_path: Path | None = None,
    *,
    page_key: str = "",
) -> str:
    """Build Jazolino-style personalized memory + recurring persona playbook block for Sofía's AI prompt."""
    prof = get_buyer_profile(buyer_name, db_path=db_path, page_key=page_key)
    if not prof:
        return ""
    conn = init_memory_db(db_path)
    try:
        pmeta = _personas_map(conn).get(prof["persona_id"], DEFAULT_PERSONAS["curious_general"])
    finally:
        conn.close()

    lines = [
        "BUYER_MEMORY_PROFILE (Recognize naturally — NEVER sound robotic or creepy):",
        f"- Buyer: {prof['display_name']} | Status: {'RETURNING' if prof['is_returning'] else 'NEW'} | Persona: {prof['persona_label']}",
    ]
    if prof["city_state"]:
        lines.append(f"- Location: {prof['city_state']} (acknowledge warmly if relevant!)")
    if prof["notes"]:
        lines.append(f"- Remembered Facts: {'; '.join(prof['notes'])}")
    if prof["profile_bio"]:
        lines.append(f"- Profile Context: {prof['profile_bio']}")
    if prof.get("vip_alert"):
        lines.append(f"- VIP ALERT (PRIORITIZE): {prof['vip_alert']}")
    if prof.get("objections"):
        obj_map = {code: label for code, label, _ in OBJECTION_RULES}
        obj_labels = [obj_map.get(c, c) for c in prof["objections"]]
        lines.append(f"- Detected Objections (ADDRESS DIRECTLY): {'; '.join(obj_labels)}")
    if prof["handling_guide"]:
        lines.append(f"- OWNER HANDLING PLAYBOOK (FOLLOW STRICTLY): {prof['handling_guide']}")
    lines.append(f"- {pmeta['playbook_prompt']}")
    recent = (prof.get("recent_messages") or [])[-6:]
    if recent:
        lines.append("- RECENT_CONVERSATION_TRANSCRIPT (last 6 messages, chronological):")
        for msg in recent:
            role_lbl = "Page (You)" if msg.get("direction") == "outbound" else "Buyer"
            lines.append(f"  * {role_lbl}: {str(msg.get('body') or '').strip()[:220]}")
    has_prior_outbound = int(prof.get("total_outbound") or 0) >= 1 or any(m.get("direction") == "outbound" for m in recent)
    if has_prior_outbound:
        lines.append(
            "- ANTI-REPETITION DIRECTIVE — MULTI-TURN RULE: You ALREADY replied earlier (see transcript above). "
            "DO NOT repeat the generic intro or re-explain basic facts already stated unless asked. "
            "Directly answer the buyer's latest question/objection in 1-2 fresh sentences and include the official link only if helpful."
        )
    return "\n".join(lines)


def build_clientele_dna(db_path: Path | None = None) -> dict[str, Any]:
    """Aggregate audience intelligence across all buyer dossiers to fuel DMs AND future Reels!"""
    conn = init_memory_db(db_path)
    try:
        pmap = _personas_map(conn)
        rows = conn.execute("SELECT * FROM buyer_profiles ORDER BY last_seen_at DESC").fetchall()
        total = len(rows)

        persona_counts: Counter[str] = Counter()
        obj_counts: Counter[str] = Counter()
        city_counts: Counter[str] = Counter()
        vip_alerts: list[dict[str, Any]] = []
        muted_count = 0
        now = time.time()

        obj_labels = {code: desc for code, desc, _ in OBJECTION_RULES}

        for r in rows:
            persona_counts[r["persona_id"]] += 1
            for ob in _parse_json_list(r["objections_json"]):
                obj_counts[ob] += 1
            if r["city_state"]:
                city_counts[r["city_state"]] += 1
            if r["vip_alert"]:
                vip_alerts.append({"buyer": r["display_name"], "alert": r["vip_alert"], "persona": pmap.get(r["persona_id"], {}).get("badge", "")})
            if float(r["human_muted_until"] or 0) > now:
                muted_count += 1

        # Pull top real verbatim quotes for top objections
        quote_rows = conn.execute(
            "SELECT buyer_key, body FROM buyer_messages WHERE direction='inbound' ORDER BY ts DESC LIMIT 60"
        ).fetchall()

        top_objections = []
        for code, cnt in obj_counts.most_common(6):
            pat = next((p for c, _, p in OBJECTION_RULES if c == code), None)
            sample_quotes = []
            if pat:
                for qr in quote_rows:
                    if pat.search(qr["body"]) and qr["body"] not in sample_quotes:
                        sample_quotes.append(qr["body"][:90])
                    if len(sample_quotes) >= 2:
                        break
            top_objections.append({
                "code": code,
                "label": obj_labels.get(code, code),
                "count": cnt,
                "pct": round((cnt / max(1, total)) * 100),
                "sample_quotes": sample_quotes,
            })

        persona_breakdown = []
        for pid, cnt in persona_counts.most_common():
            meta = pmap.get(pid, DEFAULT_PERSONAS["curious_general"])
            persona_breakdown.append({
                "persona_id": pid,
                "label": meta["label"],
                "badge": meta["badge"],
                "count": cnt,
                "pct": round((cnt / max(1, total)) * 100),
                "hook_angle": meta["hook_angle"],
            })

        top_cities = [{"city": c, "count": n} for c, n in city_counts.most_common(8)]

        return {
            "total_profiles": total,
            "muted_count": muted_count,
            "vip_alerts": vip_alerts[:6],
            "persona_breakdown": persona_breakdown,
            "top_objections": top_objections,
            "top_cities": top_cities,
        }
    finally:
        conn.close()


def generate_flow_hook_from_dna(persona_id: str = "", objection_code: str = "", db_path: Path | None = None) -> dict[str, Any]:
    """Turn our real clientele's top objection/persona into a lint-checked 8s Google Flow video prompt ($0 AI)!"""
    dna = build_clientele_dna(db_path=db_path)
    conn = init_memory_db(db_path)
    try:
        pmap = _personas_map(conn)
    finally:
        conn.close()

    # Pick strongest target if none specified
    chosen_obj = next((o for o in dna["top_objections"] if o["code"] == objection_code), None)
    if not chosen_obj and dna["top_objections"]:
        chosen_obj = dna["top_objections"][0]

    chosen_persona = pmap.get(persona_id) if persona_id in pmap else None
    if not chosen_persona:
        top_pid = dna["persona_breakdown"][0]["persona_id"] if dna["persona_breakdown"] else "no_card_cash_buyer"
        chosen_persona = pmap.get(top_pid, DEFAULT_PERSONAS["no_card_cash_buyer"])

    quotes = ", ".join(f'"{q}"' for q in (chosen_obj.get("sample_quotes") if chosen_obj else [])[:2]) or '"¿Cómo las consigo?"'
    angle = chosen_persona["hook_angle"]
    topic = chosen_obj["label"] if chosen_obj else chosen_persona["label"]

    prompt = (
        "You are a viral US Hispanic 45+ wellness Reel scriptwriter creating ONE 8-second spoken hook for Google Flow.\n"
        f"TARGET AUDIENCE INSIGHT: {topic}\n"
        f"REAL BUYER QUOTES FROM OUR INBOX: {quotes}\n"
        f"WINNING ANGLE: {angle}\n\n"
        "STRICT RULES:\n"
        "1. Write ONLY ONE natural US Mexican Spanish spoken sentence between 12 and 17 words MAX (strictly <= 18 words!).\n"
        "2. NEVER mention any brand name (no 'Rootation', no 'Berberine Gummies').\n"
        "3. NEVER say 'comenta precio' or 'comenta link'.\n"
        "4. NEVER use medical words ('diabetes', 'medicina', 'cura', 'curan', 'insulina').\n"
        "5. Output ONLY the exact Spanish spoken line, zero quotes, zero markdown."
    )

    ai_res = block2_ai.run_live_ai_prompt(prompt=prompt)
    if not ai_res.get("ok"):
        return {"ok": False, "error": ai_res.get("error", "Local AI failed")}

    spoken = block2_ai.sanitize_plain_text(ai_res["text"])
    visual = (
        "Handheld smartphone 9:16 vertical video in a bright warm home kitchen. "
        "Friendly 48-year-old Hispanic woman speaking directly to camera at eye-level while holding "
        "a small amber gummy bottle chest-high in natural window light, casual home sweater, authentic handheld movement."
    )
    lint = block2_ai.lint_flow_prompt(spoken_line=spoken, visual_prompt=visual, role="hook", max_words=19)
    return {
        "ok": True,
        "topic": topic,
        "quotes_used": chosen_obj.get("sample_quotes", []) if chosen_obj else [],
        "spoken_line": spoken,
        "visual_prompt": visual,
        "role": "hook",
        "lint": lint,
        "ai_latency_ms": ai_res.get("latency_ms", 0),
    }


# ---------------------------------------------------------------------------
# Phase 1: Durable Sales Funnel Truth, Backfill & Conversion Intelligence
# ---------------------------------------------------------------------------

def backfill_funnel_stages(db_path: Path | None = None, *, now: float | None = None) -> dict[str, int]:
    """Idempotently backfill page_key, timestamps, link_sent_at, TTFR, and funnel_stage for existing buyers."""
    ts_now = float(now if now is not None else time.time())
    conn = init_memory_db(db_path)
    updated = 0
    try:
        # Cross-reference page_key from engagement_items / brave_sends if those tables exist in same DB
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        actor_page_map: dict[str, str] = {}
        if "engagement_items" in tables:
            for er in conn.execute(
                "SELECT actor_norm, page_key FROM engagement_items WHERE page_key != '' AND page_key != 'unknown' ORDER BY updated_ts DESC"
            ).fetchall():
                pk_e = str(er["page_key"]).strip().lower()
                for ak in (_key(er["actor_norm"]), normalize_buyer_key(er["actor_norm"])):
                    if ak and ak not in actor_page_map:
                        actor_page_map[ak] = pk_e
        if "brave_sends" in tables:
            asset_pk_map = {
                "1538603465993151": "sofia",
                "1503088536215663": "carlos",
                "1538148346050856": "lupita",
            }
            try:
                import pages_registry as _pr
            except Exception:
                _pr = None  # type: ignore[assignment]
            for sr in conn.execute(
                "SELECT buyer_name, asset_id FROM brave_sends WHERE verified = 1 ORDER BY ts DESC"
            ).fetchall():
                aid_str = str(sr["asset_id"] or "").strip()
                pk_guess = ""
                if _pr is not None and callable(getattr(_pr, "get_page_by_asset_id", None)):
                    pg_match = _pr.get_page_by_asset_id(aid_str)
                    if isinstance(pg_match, dict):
                        pk_guess = str(pg_match.get("page_key") or "").strip().lower()
                if not pk_guess:
                    pk_guess = asset_pk_map.get(aid_str, "")
                if pk_guess:
                    for ak in (_key(sr["buyer_name"]), normalize_buyer_key(sr["buyer_name"])):
                        if ak and ak not in actor_page_map:
                            actor_page_map[ak] = pk_guess

        rows = conn.execute("SELECT * FROM buyer_profiles").fetchall()
        for r in rows:
            bkey = str(r["buyer_key"])
            msgs = conn.execute(
                "SELECT direction, body, ts FROM buyer_messages WHERE buyer_key=? ORDER BY ts ASC",
                (bkey,),
            ).fetchall()
            first_in = 0.0
            last_in = float(r["last_inbound_at"] or 0.0)
            first_out = 0.0
            last_out = float(r["last_outbound_at"] or 0.0)
            link_at = float(r["link_sent_at"] or 0.0)
            for m in msgs:
                mts = float(m["ts"] or 0.0)
                if m["direction"] == "inbound":
                    if mts > 0 and (first_in == 0.0 or mts < first_in):
                        first_in = mts
                    if mts > last_in:
                        last_in = mts
                elif m["direction"] == "outbound":
                    if mts > 0 and (first_out == 0.0 or mts < first_out):
                        first_out = mts
                    if mts > last_out:
                        last_out = mts
                    if _contains_amazon_or_link(str(m["body"] or "")) and mts > link_at:
                        link_at = mts

            # Fallback timestamps from profile columns when historical messages were migrated
            if last_in <= 0.0 and int(r["total_inbound"] or 0) > 0:
                last_in = float(r["first_seen_at"] or r["last_seen_at"] or 0.0)
            if last_out <= 0.0 and int(r["total_outbound"] or 0) > 0:
                last_out = float(r["last_seen_at"] or r["first_seen_at"] or 0.0)
                if link_at <= 0.0:
                    # All Block 3/4 automated replies include the Amazon LinkTw.in URL
                    link_at = last_out

            ttfr = float(r["first_response_sec"]) if r["first_response_sec"] is not None else -1.0
            if ttfr < 0.0 and first_in > 0.0 and first_out >= first_in:
                ttfr = round(first_out - first_in, 1)

            first_seen_val = float(r["first_seen_at"] or 0.0)
            pk = (
                str(r["page_key"] or "").strip().lower()
                or actor_page_map.get(bkey, "")
                or actor_page_map.get(normalize_buyer_key(bkey), "")
                or actor_page_map.get(normalize_buyer_key(str(r["display_name"] or "")), "")
            )
            if not pk and 0.0 < first_seen_val < 1796576000.0:
                pk = "sofia"
            objs = _parse_json_list(r["objections_json"])
            stage_manual = bool(r["stage_manual"])
            stage = _derive_funnel_stage(
                total_in=int(r["total_inbound"] or 0),
                total_out=int(r["total_outbound"] or 0),
                objections=objs,
                link_sent_at=link_at,
                last_in_at=last_in,
                last_out_at=last_out,
                manual_stage=str(r["funnel_stage"] or ""),
                stage_manual=stage_manual,
                now=ts_now,
            )

            changed = (
                pk != str(r["page_key"] or "")
                or stage != str(r["funnel_stage"] or "")
                or abs(last_in - float(r["last_inbound_at"] or 0.0)) > 0.5
                or abs(last_out - float(r["last_outbound_at"] or 0.0)) > 0.5
                or abs(link_at - float(r["link_sent_at"] or 0.0)) > 0.5
                or (ttfr >= 0.0 and abs(ttfr - float(r["first_response_sec"] or -1.0)) > 0.5)
            )
            if changed:
                conn.execute(
                    """
                    UPDATE buyer_profiles
                    SET page_key=?, funnel_stage=?, last_inbound_at=?, last_outbound_at=?,
                        link_sent_at=?, first_response_sec=?, stage_updated_at=?
                    WHERE buyer_key=?
                    """,
                    (pk, stage, last_in, last_out, link_at, ttfr, ts_now, bkey),
                )
                updated += 1
        if updated:
            conn.commit()
        return {"scanned": len(rows), "updated": updated}
    finally:
        conn.close()


def set_buyer_funnel_stage(
    buyer_name_or_key: str,
    stage: str,
    *,
    note: str = "",
    page_key: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Manually mark a buyer's sales stage (purchased / stalled_24h / closed / link_sent / inquiry / objection)."""
    st = str(stage or "").strip().lower()
    alias_map = {
        "won": "purchased",
        "sale": "purchased",
        "order": "purchased",
        "nudge": "stalled_24h",
        "nudge_due": "stalled_24h",
        "follow_up": "stalled_24h",
        "lost": "closed",
        "not_interested": "closed",
    }
    st = alias_map.get(st, st)
    if st not in VALID_FUNNEL_STAGES:
        return {"ok": False, "error": f"Invalid funnel stage '{stage}' (expected one of {', '.join(VALID_FUNNEL_STAGES)})"}

    bkey = _key(buyer_name_or_key)
    if not bkey:
        return {"ok": False, "error": "buyer_name is required"}

    now = time.time()
    conn = init_memory_db(db_path)
    try:
        row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        if not row:
            # Create profile cleanly if marking a buyer straight from inbox scan
            ingest_buyer_touchpoint(buyer_name_or_key, page_key=page_key, db_path=db_path)
            row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        if not row:
            return {"ok": False, "error": f"Buyer '{buyer_name_or_key}' not found"}

        notes = _parse_json_list(row["notes_json"])
        if note.strip():
            notes.append(f"[{st}] {note.strip()[:120]}")
            notes = notes[-8:]
        next_pk = str(page_key or "").strip().lower() or str(row["page_key"] or "")
        link_at = float(row["link_sent_at"] or 0.0)
        if st == "link_sent" and link_at <= 0.0:
            link_at = now
        conn.execute(
            """
            UPDATE buyer_profiles
            SET page_key=?, funnel_stage=?, stage_manual=1, stage_updated_at=?, link_sent_at=?, notes_json=?
            WHERE buyer_key=?
            """,
            (next_pk, st, now, link_at, json.dumps(notes), bkey),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        return {"ok": True, "stage": st, "profile": _row_to_profile(updated, _personas_map(conn))}
    finally:
        conn.close()


def build_sales_funnel_summary(
    page_key: str = "",
    *,
    now: float | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Compute actionable Block 3 sales funnel truth, SLA speed, stalled recovery $ & objection win-rates."""
    ts_now = float(now if now is not None else time.time())
    pk_filter = str(page_key or "").strip().lower()
    if pk_filter == "all":
        pk_filter = ""

    # Ensure legacy rows have accurate derived stages before aggregating
    backfill_funnel_stages(db_path=db_path, now=ts_now)

    conn = init_memory_db(db_path)
    try:
        pmap = _personas_map(conn)
        rows = conn.execute("SELECT * FROM buyer_profiles ORDER BY last_seen_at DESC").fetchall()

        # Fetch latest inbound/outbound snippet per buyer in 1 query
        latest_msg: dict[str, str] = {}
        for mr in conn.execute(
            "SELECT buyer_key, body FROM buyer_messages ORDER BY ts DESC, id DESC"
        ).fetchall():
            bk = str(mr["buyer_key"])
            if bk not in latest_msg:
                latest_msg[bk] = str(mr["body"] or "")[:120]

        counts = {
            "total": 0,
            "waiting_hot": 0,
            "inquiry": 0,
            "objection": 0,
            "link_sent": 0,
            "stalled_24h": 0,
            "purchased": 0,
            "closed": 0,
            "vip_bulk": 0,
            "replied_any": 0,
            "multi_turn": 0,
        }
        buckets: dict[str, list[dict[str, Any]]] = {
            "waiting_hot": [],
            "link_sent": [],
            "stalled_24h": [],
            "won_closed": [],
        }
        per_page: dict[str, dict[str, int]] = {
            "sofia": {"total": 0, "waiting_hot": 0, "link_sent": 0, "stalled_24h": 0, "purchased": 0},
            "carlos": {"total": 0, "waiting_hot": 0, "link_sent": 0, "stalled_24h": 0, "purchased": 0},
            "lupita": {"total": 0, "waiting_hot": 0, "link_sent": 0, "stalled_24h": 0, "purchased": 0},
        }
        ttfr_samples: list[float] = []
        obj_stats: dict[str, dict[str, Any]] = {
            code: {"code": code, "label": desc, "buyers": 0, "link_sent": 0, "multi_turn": 0, "purchased": 0}
            for code, desc, _ in OBJECTION_RULES
        }

        for r in rows:
            prof = _row_to_profile(r, pmap, now=ts_now)
            r_pk = prof["page_key"] or "unknown"
            st = prof["funnel_stage"]
            is_waiting = (prof["total_outbound"] == 0 and prof["total_inbound"] >= 1) or (
                prof["last_inbound_at"] > prof["last_outbound_at"] and st not in ("purchased", "closed")
            )

            # Always populate per_page comparison across fleet
            if r_pk in per_page:
                per_page[r_pk]["total"] += 1
                if is_waiting:
                    per_page[r_pk]["waiting_hot"] += 1
                if st == "link_sent":
                    per_page[r_pk]["link_sent"] += 1
                elif st == "stalled_24h":
                    per_page[r_pk]["stalled_24h"] += 1
                elif st == "purchased":
                    per_page[r_pk]["purchased"] += 1

            # Filter scope if a specific page was requested (include unattributed only in fleet view)
            if pk_filter and r_pk != pk_filter:
                continue

            counts["total"] += 1
            if st in counts:
                counts[st] += 1
            if is_waiting:
                counts["waiting_hot"] += 1
            if prof["total_outbound"] >= 1:
                counts["replied_any"] += 1
            if prof["total_outbound"] >= 1 and prof["total_inbound"] >= 2:
                counts["multi_turn"] += 1
            if prof["vip_alert"]:
                counts["vip_bulk"] += 1
            if prof["first_response_sec"] >= 0.0:
                ttfr_samples.append(prof["first_response_sec"])

            for code in prof["objections"]:
                if code in obj_stats:
                    obj_stats[code]["buyers"] += 1
                    if prof["link_sent_at"] > 0 or st in ("link_sent", "stalled_24h", "purchased"):
                        obj_stats[code]["link_sent"] += 1
                    if prof["total_outbound"] >= 1 and prof["total_inbound"] >= 2:
                        obj_stats[code]["multi_turn"] += 1
                    if st == "purchased":
                        obj_stats[code]["purchased"] += 1

            ref_ts = prof["link_sent_at"] or prof["last_outbound_at"] or prof["last_inbound_at"] or prof["last_seen_at"]
            hours_silent = round(max(0.0, (ts_now - ref_ts) / 3600.0), 1) if ref_ts > 0 else 0.0
            card = {
                "buyer_key": prof["buyer_key"],
                "display_name": prof["display_name"],
                "page_key": prof["page_key"],
                "persona_id": prof["persona_id"],
                "persona_badge": prof["persona_badge"],
                "city_state": prof["city_state"],
                "funnel_stage": st,
                "stage_manual": prof["stage_manual"],
                "objections": prof["objections"],
                "vip_alert": prof["vip_alert"],
                "total_inbound": prof["total_inbound"],
                "total_outbound": prof["total_outbound"],
                "nudge_count": prof["nudge_count"],
                "hours_silent": hours_silent,
                "last_message": latest_msg.get(prof["buyer_key"], ""),
            }
            if is_waiting and len(buckets["waiting_hot"]) < 30:
                buckets["waiting_hot"].append(card)
            elif st == "stalled_24h" and len(buckets["stalled_24h"]) < 30:
                buckets["stalled_24h"].append(card)
            elif st == "link_sent" and len(buckets["link_sent"]) < 30:
                buckets["link_sent"].append(card)
            elif st in ("purchased", "closed") and len(buckets["won_closed"]) < 30:
                buckets["won_closed"].append(card)

        tot = max(1, counts["total"])
        link_total = counts["link_sent"] + counts["stalled_24h"] + counts["purchased"]
        ttfr_sorted = sorted(ttfr_samples)
        med_ttfr = ttfr_sorted[len(ttfr_sorted) // 2] if ttfr_sorted else -1.0
        p90_ttfr = ttfr_sorted[min(len(ttfr_sorted) - 1, int(len(ttfr_sorted) * 0.9))] if ttfr_sorted else -1.0

        objections_ranked = []
        for item in obj_stats.values():
            if item["buyers"] <= 0:
                continue
            item["reply_back_pct"] = round((item["multi_turn"] / max(1, item["buyers"])) * 100.0, 1)
            objections_ranked.append(item)
        objections_ranked.sort(key=lambda x: (-x["buyers"], x["code"]))

        # Conservative recoverable estimate: stalled_24h buyers * 12% nudge conversion * $36 AOV
        est_recoverable_usd = round(counts["stalled_24h"] * 0.12 * 36.0, 2)

        return {
            "scope_page_key": pk_filter or "all",
            "counts": counts,
            "rates": {
                "reply_coverage_pct": round((counts["replied_any"] / tot) * 100.0, 1),
                "link_delivery_pct": round((link_total / tot) * 100.0, 1),
                "multi_turn_pct": round((counts["multi_turn"] / max(1, counts["replied_any"])) * 100.0, 1) if counts["replied_any"] else 0.0,
                "won_rate_pct": round((counts["purchased"] / max(1, link_total)) * 100.0, 1) if link_total else 0.0,
            },
            "sla": {
                "median_ttfr_sec": round(med_ttfr, 1) if med_ttfr >= 0 else None,
                "p90_ttfr_sec": round(p90_ttfr, 1) if p90_ttfr >= 0 else None,
                "measured_count": len(ttfr_sorted),
            },
            "est_recoverable_usd": est_recoverable_usd,
            "objections_breakdown": objections_ranked[:6],
            "per_page": per_page,
            "buckets": buckets,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Brick #5: Safe 24h / 72h Ghosted-Buyer Recovery Nudge Eligibility & State
# ---------------------------------------------------------------------------

NUDGE_R1_MIN_SILENT_SEC = 20.0 * 3600.0
NUDGE_R2_MIN_SILENT_SEC = 72.0 * 3600.0
NUDGE_R2_MIN_POST_R1_SEC = 48.0 * 3600.0
NUDGE_MAX_LIFETIME = 2


def _detect_non_us_latam_safe(text: str) -> str:
    """Delegate to block3_closer.detect_non_us_latam lazily to avoid circular top-level imports."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    try:
        import block3_closer as _b3

        fn = getattr(_b3, "detect_non_us_latam", None)
        if callable(fn):
            return str(fn(raw) or "")
    except Exception:
        pass
    return ""


def _find_buyer_row(conn: sqlite3.Connection, buyer_name_or_key: str, *, page_key: str = "") -> sqlite3.Row | None:
    bkey = _key(buyer_name_or_key)
    if not bkey:
        return None
    pk = str(page_key or "").strip().lower()
    if pk and pk != "unknown":
        scoped_row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (f"{pk}::{bkey}",)).fetchone()
        if scoped_row is not None:
            return scoped_row
    row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
    if row is not None:
        r_pk = str(row["page_key"] or "").strip().lower()
        if not pk or not r_pk or r_pk in ("unknown", pk):
            return row
    norm_target = normalize_buyer_key(buyer_name_or_key)
    if not norm_target:
        return None
    for cand in conn.execute("SELECT * FROM buyer_profiles").fetchall():
        c_pk = str(cand["page_key"] or "").strip().lower()
        if pk and c_pk and c_pk not in ("unknown", pk):
            continue
        raw_ck = str(cand["buyer_key"] or "")
        bare_ck = raw_ck.split("::", 1)[1] if "::" in raw_ck else raw_ck
        if normalize_buyer_key(bare_ck) == norm_target or normalize_buyer_key(str(cand["display_name"] or "")) == norm_target:
            return cand
    return None


_NON_US_OUTBOUND_CLOSURE_RE = re.compile(
    r"(?:no hacemos env[ií]os|solo (?:se venden|hacemos env[ií]os) en (?:amazon )?ee\.?\s*uu\.? y no|fuera de ee\.?\s*uu\.?|familiar o conocido all[aá]|only ship(?:s|ping)? within the u\.?s\.?)",
    re.IGNORECASE,
)


def _is_non_us_buyer_history(
    city_state: str,
    inbound_msgs: list[str],
    outbound_msgs: list[str],
) -> bool:
    """True if profile city, ANY inbound message, or ANY prior US-only closure reply marks this buyer non-US."""
    if city_state and _detect_non_us_latam_safe(city_state):
        return True
    for m in inbound_msgs:
        if m and _detect_non_us_latam_safe(m):
            return True
    for m in outbound_msgs:
        if not m:
            continue
        if _detect_non_us_latam_safe(m) or _NON_US_OUTBOUND_CLOSURE_RE.search(m):
            return True
    return False


def list_nudge_candidates(
    page_key: str = "all",
    *,
    now: float | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """List eligible R1 (>=20h) and R2 (>=72h & >=48h post-R1) nudge candidates enforcing all 8 auto-cancel rules."""
    ts_now = float(now if now is not None else time.time())
    pk_filter = str(page_key or "all").strip().lower()
    if pk_filter == "":
        pk_filter = "all"

    conn = init_memory_db(db_path)
    try:
        pmap = _personas_map(conn)
        rows = conn.execute("SELECT * FROM buyer_profiles ORDER BY last_seen_at DESC").fetchall()

        latest_in: dict[str, str] = {}
        latest_out: dict[str, str] = {}
        all_in: dict[str, list[str]] = {}
        all_out: dict[str, list[str]] = {}
        for mr in conn.execute(
            "SELECT buyer_key, direction, body FROM buyer_messages ORDER BY ts DESC, id DESC"
        ).fetchall():
            bk = str(mr["buyer_key"])
            d = str(mr["direction"] or "").lower()
            body = str(mr["body"] or "")
            if d == "inbound":
                if bk not in latest_in:
                    latest_in[bk] = body
                all_in.setdefault(bk, []).append(body)
            elif d == "outbound":
                if bk not in latest_out:
                    latest_out[bk] = body
                all_out.setdefault(bk, []).append(body)

        candidates: list[dict[str, Any]] = []
        r1_eligible = 0
        r2_eligible = 0
        nudged_total = 0
        replied_after_nudge = 0
        won_after_nudge = 0
        dismissed_cnt = 0

        for r in rows:
            prof = _row_to_profile(r, pmap, now=ts_now)
            r_pk = str(prof["page_key"] or "").strip().lower()
            if pk_filter != "all" and r_pk != pk_filter:
                continue

            raw_stage = str(r["funnel_stage"] or "").strip().lower()
            eff_stage = "purchased" if raw_stage == "purchased" else ("closed" if raw_stage == "closed" else prof["funnel_stage"])
            nudge_cnt = int(prof["nudge_count"] or 0)
            last_nudge = float(prof.get("last_nudge_at") or 0.0)
            last_in = float(prof["last_inbound_at"] or 0.0)
            last_out = float(prof["last_outbound_at"] or 0.0)
            link_at = float(prof["link_sent_at"] or 0.0)
            is_dismissed = bool(prof.get("nudge_dismissed"))

            if nudge_cnt >= 1:
                nudged_total += 1
                if last_in > last_nudge:
                    replied_after_nudge += 1
                if eff_stage == "purchased":
                    won_after_nudge += 1
            if is_dismissed:
                dismissed_cnt += 1

            # --- 8 strict auto-cancel / safety exclusions ---
            # 1. Exclude legacy 0-inbound rows
            if int(prof["total_inbound"] or 0) <= 0:
                continue
            # 2. Empty or unknown page_key
            if not r_pk or r_pk == "unknown":
                continue
            # 3. Terminal purchased / closed stage
            if eff_stage in ("purchased", "closed"):
                continue
            # 4. Human takeover mute active
            if float(prof["human_muted_until"] or 0.0) > ts_now:
                continue
            # 5. Any VIP / bulk / complaint / medical alert
            if str(prof["vip_alert"] or "").strip():
                continue
            # 6. Operator dismissed nudge
            if is_dismissed:
                continue
            # 7. Hard lifetime max 2 nudges
            if nudge_cnt >= NUDGE_MAX_LIFETIME:
                continue
            # 8a. Buyer already replied back OR no link sent
            if last_in > last_out + 10.0:
                continue
            if link_at <= 0.0:
                continue
            # 8b. Strict Non-US / LatAm exclusion across city_state, ALL inbound messages, AND prior US-only closures
            bk = prof["buyer_key"]
            last_in_text = latest_in.get(bk, "")
            if _is_non_us_buyer_history(
                str(prof.get("city_state") or ""),
                all_in.get(bk, []),
                all_out.get(bk, []),
            ):
                continue

            # --- Cadence rules ---
            ref_ts = max(last_out, link_at)
            silent_sec = ts_now - ref_ts
            round_num = 0
            if nudge_cnt == 0:
                if silent_sec >= NUDGE_R1_MIN_SILENT_SEC:
                    round_num = 1
            elif nudge_cnt == 1:
                if silent_sec >= NUDGE_R2_MIN_SILENT_SEC and (ts_now - last_nudge) >= NUDGE_R2_MIN_POST_R1_SEC:
                    round_num = 2

            if round_num not in (1, 2):
                continue

            if round_num == 1:
                r1_eligible += 1
            else:
                r2_eligible += 1

            candidates.append(
                {
                    "buyer_key": prof["buyer_key"],
                    "display_name": prof["display_name"],
                    "first_name": prof["first_name"],
                    "page_key": r_pk,
                    "persona_id": prof["persona_id"],
                    "persona_badge": prof["persona_badge"],
                    "city_state": prof["city_state"],
                    "funnel_stage": eff_stage,
                    "objections": prof["objections"],
                    "total_inbound": prof["total_inbound"],
                    "total_outbound": prof["total_outbound"],
                    "nudge_count": nudge_cnt,
                    "round": round_num,
                    "last_outbound_at": last_out,
                    "link_sent_at": link_at,
                    "last_nudge_at": last_nudge,
                    "hours_silent": round(max(0.0, silent_sec / 3600.0), 1),
                    "hours_since_r1": round(max(0.0, (ts_now - last_nudge) / 3600.0), 1) if last_nudge > 0 else None,
                    "last_inbound_text": last_in_text,
                    "last_outbound_text": latest_out.get(prof["buyer_key"], ""),
                }
            )

        candidates.sort(key=lambda c: (int(c["round"]), -float(c["hours_silent"]), str(c["buyer_key"])))
        return {
            "ok": True,
            "scope_page_key": pk_filter,
            "candidates": candidates,
            "stats": {
                "eligible": len(candidates),
                "r1_eligible": r1_eligible,
                "r2_eligible": r2_eligible,
                "nudged_total": nudged_total,
                "replied_after_nudge": replied_after_nudge,
                "won_after_nudge": won_after_nudge,
                "dismissed": dismissed_cnt,
            },
        }
    finally:
        conn.close()


def record_nudge_sent(
    buyer_name: str,
    *,
    round_num: int,
    reply_text: str,
    page_key: str = "",
    now: float | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist a confirmed R1/R2 nudge send on buyer_profiles and buyer_messages."""
    ts_now = float(now if now is not None else time.time())
    r_num = int(round_num or 1)
    clean_body = str(reply_text or "").strip()[:600]
    conn = init_memory_db(db_path)
    try:
        row = _find_buyer_row(conn, buyer_name, page_key=page_key)
        if row is None:
            return {"ok": False, "error": f"Buyer '{buyer_name}' not found"}
        bkey = str(row["buyer_key"])
        next_nudge = int(row["nudge_count"] or 0) + 1
        next_out = int(row["total_outbound"] or 0) + 1
        cur_pk = str(row["page_key"] or "").strip().lower()
        req_pk = str(page_key or "").strip().lower()
        next_pk = cur_pk if (cur_pk and cur_pk != "unknown") else (req_pk or cur_pk)
        next_last_seen = max(float(row["last_seen_at"] or 0.0), ts_now)

        if clean_body:
            conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'outbound', ?, ?)",
                (bkey, clean_body, ts_now),
            )
        conn.execute(
            """
            UPDATE buyer_profiles
            SET page_key = ?,
                nudge_count = ?,
                last_nudge_at = ?,
                last_outbound_at = ?,
                last_seen_at = ?,
                total_outbound = ?,
                stage_updated_at = ?
            WHERE buyer_key = ?
            """,
            (next_pk, next_nudge, ts_now, ts_now, next_last_seen, next_out, ts_now, bkey),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        return {
            "ok": True,
            "buyer_key": bkey,
            "round": r_num,
            "nudge_count": next_nudge,
            "last_nudge_at": ts_now,
            "profile": _row_to_profile(updated, _personas_map(conn), now=ts_now),
        }
    finally:
        conn.close()


def dismiss_nudge(
    buyer_name: str,
    *,
    note: str = "",
    page_key: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Permanently exclude a buyer from future nudge candidates (nudge_dismissed=1)."""
    conn = init_memory_db(db_path)
    try:
        row = _find_buyer_row(conn, buyer_name, page_key=page_key)
        if row is None:
            return {"ok": False, "error": f"Buyer '{buyer_name}' not found"}
        bkey = str(row["buyer_key"])
        notes = _parse_json_list(row["notes_json"])
        if str(note or "").strip():
            notes.append(f"[nudge_dismissed] {str(note).strip()[:120]}")
            notes = notes[-8:]
        conn.execute(
            "UPDATE buyer_profiles SET nudge_dismissed = 1, notes_json = ? WHERE buyer_key = ?",
            (json.dumps(notes), bkey),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        return {
            "ok": True,
            "buyer_key": bkey,
            "nudge_dismissed": True,
            "profile": _row_to_profile(updated, _personas_map(conn)),
        }
    finally:
        conn.close()
