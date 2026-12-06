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
from collections import Counter
from pathlib import Path
from typing import Any

import block2_ai

STATE_DB = Path(os.environ.get("BRAVE_STATE_DB", str(Path.home() / "rootation-sofia" / "brave_transport.db")))
HUMAN_MUTE_SEC = 30 * 60  # 30 min auto-mute when human replies manually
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
    (re.compile(r"\bflorida\b", re.I), "Florida, US"),
    (re.compile(r"\bphoenix\b|\btucson\b|\barizona\b", re.I), "Arizona, US"),
    (re.compile(r"\bchicago\b|\billinois\b", re.I), "Chicago, IL"),
    (re.compile(r"\bnew\s+york\b|\bnueva\s+york\b|\bbronx\b|\bqueens\b", re.I), "New York, NY"),
    (re.compile(r"\blas\s+vegas\b|\bnevada\b", re.I), "Nevada, US"),
    (re.compile(r"\bdenver\b|\bcolorado\b", re.I), "Colorado, US"),
    (re.compile(r"\batlanta\b|\bgeorgia\b", re.I), "Georgia, US"),
]

OBJECTION_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    ("no_credit_card", "No credit/debit card (wants cash)", re.compile(r"(no\s+tengo\s+tarjeta|sin\s+tarjeta|solo\s+efectivo|cash|no\s+card|pagar\s+en\s+efectivo)", re.I)),
    ("past_product_failed", "Tried drops/pills before with no results", re.compile(r"(en\s+gotas|y\s+nada|no\s+me\s+sirvi|no\s+funciona|ya\s+prob[eé]|ya\s+compr[eé].*(gotas|pastillas|c[aá]psulas))", re.I)),
    ("sugar_wellness_question", "Asked about sugar balance / wellness", re.compile(r"(az[uú]car|azucar|glucosa|diabetes|insulina|regular\s+[eé]l\s+az)", re.I)),
    ("price_or_how_to_buy", "Asked price / how to order", re.compile(r"(cu[aá]nto|cuestan|precio|c[oó]mo\s+(la|las)\s+(consigo|tengo|compro)|conpra|necesito\s+uno|nesesito\s+uno|d[oó]nde)", re.I)),
    ("wants_phone_order", "Asked for phone number / WhatsApp order", re.compile(r"(tel[eé]fono|llamar|whatsapp|n[uú]mero\s+para\s+pedir|por\s+tel[eé]fono)", re.I)),
    ("english_amazon_friction", "Confused by English Amazon listing", re.compile(r"(est[aá]\s+en\s+ingl[eé]s|no\s+entiendo\s+amazon|no\s+s[eé]\s+usar\s+amazon|no\s+lo\s+encuentro)", re.I)),
]

VIP_ALERT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("Bulk / Multi-bottle buyer", re.compile(r"\b([2-9]|dos|tres|cuatro|varios|mayoreo)\s+(frascos|botes|botellas|cajas)\b", re.I)),
    ("Order issue / Complaint — handle personally", re.compile(r"\b(estafa|fraude|reembolso|devoluci[oó]n|no\s+me\s+lleg[oó]|da[ñn]ado|roto|queja)\b", re.I)),
]


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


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
    for pat, label in US_LOCATION_PATTERNS:
        if pat.search(text or ""):
            return label
    m = re.search(r"(?:Lives in|From|Vive en|De)\s+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s]+,\s*[A-Za-z\s]{2,20})", text or "")
    if m:
        return m.group(1).strip()[:40]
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
    for label, pat in VIP_ALERT_RULES:
        if pat.search(text or ""):
            return label
    return ""


def _row_to_profile(row: sqlite3.Row, personas_map: dict[str, dict[str, Any]], messages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    pid = row["persona_id"] if row["persona_id"] in personas_map else "curious_general"
    pmeta = personas_map[pid]
    now = time.time()
    muted_until = float(row["human_muted_until"] or 0.0)
    return {
        "buyer_key": row["buyer_key"],
        "display_name": row["display_name"],
        "first_name": row["first_name"] or _first_name(row["display_name"]),
        "persona_id": pid,
        "persona_label": pmeta["label"],
        "persona_badge": pmeta["badge"],
        "relationship_tier": row["relationship_tier"],
        "city_state": row["city_state"] or "",
        "profile_bio": row["profile_bio"] or "",
        "objections": _parse_json_list(row["objections_json"]),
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


def ingest_buyer_touchpoint(
    buyer_name: str,
    inbound_messages: list[str] | None = None,
    outbound_messages: list[str] | None = None,
    *,
    manual_human_detected: bool = False,
    profile_bio: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Upsert buyer memory profile, auto-extract city/objections/persona/VIP alert, and store transcript."""
    bname = (buyer_name or "").strip()
    bkey = _key(bname)
    if not bkey:
        return {}

    now = time.time()
    in_msgs = [m.strip() for m in (inbound_messages or []) if m and m.strip()]
    out_msgs = [m.strip() for m in (outbound_messages or []) if m and m.strip()]

    conn = init_memory_db(db_path)
    try:
        existing = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()

        # Persist unique messages
        new_in_cnt = 0
        for m in in_msgs:
            cur = conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'inbound', ?, ?)",
                (bkey, m[:600], now),
            )
            new_in_cnt += cur.rowcount
        new_out_cnt = 0
        for m in out_msgs:
            cur = conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'outbound', ?, ?)",
                (bkey, m[:600], now),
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

        vip = detect_vip_alert(combined_in) or (existing["vip_alert"] if existing else "")
        tot_in = (int(existing["total_inbound"]) if existing else 0) + new_in_cnt
        tot_out = (int(existing["total_outbound"]) if existing else 0) + new_out_cnt
        if tot_in == 0 and in_msgs:
            tot_in = len(in_msgs)

        tier = "vip" if vip else ("hot_closer" if persona_id in ("no_card_cash_buyer", "burned_skeptic", "ready_price_buyer") else ("returning" if tot_out > 0 else "new"))

        muted_until = float(existing["human_muted_until"]) if existing else 0.0
        if manual_human_detected:
            muted_until = max(muted_until, now + HUMAN_MUTE_SEC)

        next_bio = (profile_bio or "").strip()[:320] or (existing["profile_bio"] if existing else "")
        enriched_at = now if profile_bio else (float(existing["enriched_at"]) if existing else 0.0)

        if not existing:
            conn.execute(
                """
                INSERT INTO buyer_profiles (
                    buyer_key, display_name, first_name, persona_id, relationship_tier, city_state,
                    profile_bio, objections_json, notes_json, handling_guide, custom_tags_json,
                    human_muted_until, vip_alert, total_inbound, total_outbound,
                    first_seen_at, last_seen_at, enriched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', '[]', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bkey, bname, _first_name(bname), persona_id, tier, city,
                    next_bio, json.dumps(merged_objs), json.dumps(notes),
                    muted_until, vip, tot_in, tot_out, now, now, enriched_at,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE buyer_profiles SET
                    display_name=?, persona_id=?, relationship_tier=?, city_state=?,
                    profile_bio=?, objections_json=?, notes_json=?, human_muted_until=?,
                    vip_alert=?, total_inbound=?, total_outbound=?, last_seen_at=?, enriched_at=?
                WHERE buyer_key=?
                """,
                (
                    bname, persona_id, tier, city, next_bio,
                    json.dumps(merged_objs), json.dumps(notes), muted_until,
                    vip, tot_in, tot_out, now, enriched_at, bkey,
                ),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        return _row_to_profile(row, _personas_map(conn))
    finally:
        conn.close()


def get_buyer_profile(buyer_name: str, db_path: Path | None = None) -> dict[str, Any] | None:
    bkey = _key(buyer_name)
    if not bkey:
        return None
    conn = init_memory_db(db_path)
    try:
        row = conn.execute("SELECT * FROM buyer_profiles WHERE buyer_key=?", (bkey,)).fetchone()
        if not row:
            return None
        msg_rows = conn.execute(
            "SELECT direction, body, ts FROM buyer_messages WHERE buyer_key=? ORDER BY ts DESC LIMIT 12",
            (bkey,),
        ).fetchall()
        msgs = [{"direction": r["direction"], "body": r["body"], "ts": float(r["ts"])} for r in reversed(msg_rows)]
        return _row_to_profile(row, _personas_map(conn), msgs)
    finally:
        conn.close()


def list_buyer_profiles(limit: int = 40, persona_filter: str = "", db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = init_memory_db(db_path)
    try:
        pmap = _personas_map(conn)
        if persona_filter:
            rows = conn.execute(
                "SELECT * FROM buyer_profiles WHERE persona_id=? ORDER BY last_seen_at DESC LIMIT ?",
                (persona_filter, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM buyer_profiles ORDER BY last_seen_at DESC LIMIT ?",
                (limit,),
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


def format_memory_and_persona_for_prompt(buyer_name: str, db_path: Path | None = None) -> str:
    """Build Jazolino-style personalized memory + recurring persona playbook block for Sofía's AI prompt."""
    prof = get_buyer_profile(buyer_name, db_path=db_path)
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
