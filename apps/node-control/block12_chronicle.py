#!/usr/bin/env python3
"""
block12_chronicle.py — Block 12: Signal-Only Flight Recorder & AI Self-Healing Journal

Records ONLY high-signal, non-recoverable operational history across all 12 blocks in a
WAL-mode SQLite Black Box (~/station-node-control/data/flight_recorder.db, 90-day retention):
  1. Actions executed (DMs, C2DMs, Public Replies, Flow gens, Video builds, Reel publishes,
     config/cap edits, restarts, kill-switches, fleet changes).
  2. Delta-Only State Transitions (service UP<->DOWN, A11y drop/recover, thermal/battery
     thresholds, Amazon Lens revenue/order jumps, Flow credit spend/top-up) — ZERO polling noise.
  3. Automatic Coalescing / Deduplication (repeating fault signatures within cooldown increment
     `occurrences` instead of flooding logs) + Auto-Resolution on recovery.
  4. Strict Secret Redaction (never stores passphrases, cookies, tokens, or API keys).
  5. Dual-Native Output:
     - AI-First Diagnostic Pack (dense Markdown + structured JSON + deterministic Tier-0
       Self-Improvement Candidates optimized for LLM self-healing & iteration).
     - Human-Ready Story View (Today / 7-Day / 30-Day plain-English timeline & daily rollups).
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
CHRONICLE_DB = DATA_DIR / "flight_recorder.db"
BRAVE_DB = Path(os.environ.get("ROOTATION_BRAVE_DB", str(Path.home() / "rootation-sofia" / "brave_transport.db")))
EVENTS_FILE = DATA_DIR / "events.jsonl"
LENS_SYNC_FILE = Path(os.environ.get("ROOTATION_LENS_SYNC", str(Path.home() / "rootation" / "monitor" / "last_sync.json")))
FLOW_LEDGER_FILE = DATA_DIR / "flow_credits.json"
AUTOPILOT_FILE = DATA_DIR / "block9_autopilot.json"

RETENTION_DAYS = 90
_DB_LOCK = threading.Lock()
_BACKFILLED = False
_B12_CACHE_LOCK = threading.Lock()
_B12_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
B12_CACHE_TTL_SEC = 10.0


def invalidate_block12_cache() -> None:
    with _B12_CACHE_LOCK:
        _B12_CACHE.clear()


def _latest_event_id(db_path: Path | None = None) -> int:
    try:
        with _DB_LOCK:
            conn = init_db(db_path)
            try:
                row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM chronicle_events").fetchone()
                return int(row[0] or 0) if row else 0
            finally:
                conn.close()
    except Exception:
        return 0

VALID_CATEGORIES = ("action", "state_change", "error", "heal", "revenue", "config", "audit", "note")
VALID_SEVERITIES = ("info", "ok", "warn", "error", "critical")

# Noise phrases from legacy append_event that should NEVER pollute the Flight Recorder
_NOISE_PATTERNS = (
    re.compile(r"\balready healthy\b", re.I),
    re.compile(r"\bno new (messages|comments|leads)\b", re.I),
    re.compile(r"\b0 (eligible|new|sent|found)\b", re.I),
    re.compile(r"\brefreshed\b", re.I),
    re.compile(r"\bheartbeat\b", re.I),
    re.compile(r"\bverified \d+/\d+ active amazon deep-links\b", re.I),
    re.compile(r"\bprobed fleet:\b", re.I),
)

# Secret redaction patterns (zero credential leakage guarantee)
_SECRET_PATTERNS = (
    (re.compile(r"(?i)(passphrase|password|secret|api[_-]?key|token|cookie|authorization)\s*[:=]\s*['\"]?([^\s,'\"}{;]{4,})"), r"\1=[REDACTED]"),
    (re.compile(r"\b(snc_session|__Secure-1PSID|__Secure-1PSIDTS|c_user|xs)=[^;\s]+"), r"\1=[REDACTED]"),
    (re.compile(r"\b(sk-|lt_|AIza)[A-Za-z0-9_\-]{10,}\b"), "[REDACTED_KEY]"),
)

_SENSITIVE_KEYS = frozenset({
    "passphrase", "password", "token", "secret", "api_key", "apikey",
    "cookie", "cookies", "authorization", "auth", "snc_session", "key",
})


def _sanitize_text(text: str, max_len: int = 360) -> str:
    s = str(text or "").strip()
    for pat, repl in _SECRET_PATTERNS:
        s = pat.sub(repl, s)
    s = re.sub(r"\s+", " ", s)
    return s[:max_len]


def _sanitize_context(ctx: Any) -> dict[str, Any]:
    if not isinstance(ctx, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in list(ctx.items())[:18]:
        ks = str(k)[:48]
        if ks.lower() in _SENSITIVE_KEYS or any(t in ks.lower() for t in ("secret", "token", "cookie", "pass", "key")):
            out[ks] = "[REDACTED]"
        elif isinstance(v, (int, float, bool)) or v is None:
            out[ks] = v
        elif isinstance(v, str):
            out[ks] = _sanitize_text(v, 180)
        elif isinstance(v, list):
            out[ks] = [_sanitize_text(str(x), 80) if isinstance(x, str) else x for x in v[:8]]
        elif isinstance(v, dict):
            out[ks] = {str(sk)[:32]: _sanitize_text(str(sv), 100) for sk, sv in list(v.items())[:8]}
    return out


def _day_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _fmt_short_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%m-%d %H:%M")


def init_db(db_path: Path | None = None) -> sqlite3.Connection:
    p = db_path or CHRONICLE_DB
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chronicle_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                last_seen_ts REAL NOT NULL,
                day_utc TEXT NOT NULL,
                block INTEGER NOT NULL DEFAULT 0,
                category TEXT NOT NULL,
                severity TEXT NOT NULL,
                event_code TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT 'system',
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                dedup_key TEXT NOT NULL DEFAULT '',
                occurrences INTEGER NOT NULL DEFAULT 1,
                resolved INTEGER NOT NULL DEFAULT 0,
                resolution_note TEXT NOT NULL DEFAULT '',
                context_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chron_ts ON chronicle_events(last_seen_ts DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chron_day ON chronicle_events(day_utc, category)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chron_dedup ON chronicle_events(dedup_key, last_seen_ts DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chron_open ON chronicle_events(resolved, severity)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS state_baseline (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def _prune_old(conn: sqlite3.Connection, now: float) -> None:
    cutoff = now - (RETENTION_DAYS * 86400.0)
    conn.execute("DELETE FROM chronicle_events WHERE last_seen_ts < ?", (cutoff,))


def record(
    *,
    block: int,
    category: str,
    severity: str,
    event_code: str,
    title: str,
    summary: str = "",
    actor: str = "system",
    dedup_key: str = "",
    dedup_window_sec: float = 900.0,
    context: dict[str, Any] | None = None,
    ts: float | None = None,
    auto_resolve_dedup: str = "",
    resolution_note: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """
    Record a high-signal Flight Recorder entry with automatic secret scrubbing,
    deduplication/coalescing, and optional auto-resolution of matching open faults.
    """
    cat = category if category in VALID_CATEGORIES else "action"
    sev = severity if severity in VALID_SEVERITIES else "info"
    code = re.sub(r"[^A-Z0-9_]+", "_", (event_code or "EVENT").upper()).strip("_")[:48] or "EVENT"
    blk = max(0, min(12, int(block or 0)))
    now = float(ts if ts is not None else time.time())
    day = _day_utc(now)
    clean_title = _sanitize_text(title, 140)
    clean_summary = _sanitize_text(summary, 360)
    clean_ctx = _sanitize_context(context)
    ctx_str = json.dumps(clean_ctx, ensure_ascii=False, separators=(",", ":"))
    dkey = _sanitize_text(dedup_key, 120)
    act = re.sub(r"[^a-z0-9_.-]+", "", (actor or "system").lower())[:32] or "system"
    # Only warn/error/critical start unresolved; info/ok/heal start resolved
    init_resolved = 0 if sev in ("warn", "error", "critical") else 1

    with _DB_LOCK:
        conn = init_db(db_path)
        try:
            # Optional auto-resolve matching open issues (e.g. SERVICE_RECOVERED closes SERVICE_DOWN)
            if auto_resolve_dedup:
                conn.execute(
                    """
                    UPDATE chronicle_events
                    SET resolved = 1, resolution_note = ?
                    WHERE dedup_key = ? AND resolved = 0
                    """,
                    (_sanitize_text(resolution_note or f"Auto-resolved by {code}", 140), auto_resolve_dedup),
                )

            # Coalesce identical signature inside cooldown window (eliminates repetition noise)
            if dkey and dedup_window_sec > 0:
                cutoff = now - dedup_window_sec
                existing = conn.execute(
                    """
                    SELECT id, occurrences, ts FROM chronicle_events
                    WHERE dedup_key = ? AND last_seen_ts >= ?
                    ORDER BY last_seen_ts DESC LIMIT 1
                    """,
                    (dkey, cutoff),
                ).fetchone()
                if existing:
                    new_occ = int(existing["occurrences"]) + 1
                    conn.execute(
                        """
                        UPDATE chronicle_events
                        SET last_seen_ts = ?, day_utc = ?, occurrences = ?, summary = ?, context_json = ?,
                            severity = CASE WHEN ? IN ('critical','error') THEN ? ELSE severity END
                        WHERE id = ?
                        """,
                        (now, day, new_occ, clean_summary or clean_title, ctx_str, sev, sev, existing["id"]),
                    )
                    conn.commit()
                    invalidate_block12_cache()
                    return {"ok": True, "id": existing["id"], "coalesced": True, "occurrences": new_occ}

            cur = conn.execute(
                """
                INSERT INTO chronicle_events
                (ts, last_seen_ts, day_utc, block, category, severity, event_code, actor,
                 title, summary, dedup_key, occurrences, resolved, resolution_note, context_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, '', ?)
                """,
                (now, now, day, blk, cat, sev, code, act, clean_title, clean_summary, dkey, init_resolved, ctx_str),
            )
            if int(cur.lastrowid or 0) % 50 == 0:
                _prune_old(conn, now)
            conn.commit()
            invalidate_block12_cache()
            return {"ok": True, "id": cur.lastrowid, "coalesced": False, "occurrences": 1}
        finally:
            conn.close()


def classify_legacy_event(level: str, message: str) -> dict[str, Any] | None:
    """
    Filter & classify legacy `append_event(level, msg)` calls into structured high-signal
    Flight Recorder records. Returns None for low-signal noise.
    """
    msg = (message or "").strip()
    if not msg:
        return None
    for pat in _NOISE_PATTERNS:
        if pat.search(msg):
            return None

    low = msg.lower()
    # Infer block number (check c2dm/comment BEFORE dm so 'c2dm ' never misroutes to Block 3)
    block = 1
    m_blk = re.search(r"\bblock\s*(\d{1,2})\b", low)
    if m_blk:
        block = int(m_blk.group(1))
    elif any(k in low for k in ("autopilot", "strategist", "gene", "brief")):
        block = 9
    elif any(k in low for k in ("comment", "c2dm", "0-link")):
        block = 4
    elif any(k in low for k in ("flow", "pocket ai", "credit")):
        block = 2
    elif any(k in low for k in ("dm ", "closer", "buyer memory", "messenger")):
        block = 3
    elif any(k in low for k in ("linktw", "amazon lens", "sub-slug", "150%")):
        block = 5
    elif any(k in low for k in ("video factory", "reel built", "sentinel", "render")):
        block = 6
    elif any(k in low for k in ("publish", "scheduler", "draft")):
        block = 7
    elif any(k in low for k in ("insight", "telemetry")):
        block = 8
    elif any(k in low for k in ("kill-switch", "emergency", "safety", "audit")):
        block = 10
    elif any(k in low for k in ("fleet", "provision")):
        block = 11

    sev = "error" if level == "fault" else ("warn" if level == "warn" else "ok")
    cat = "action"
    code = "SYSTEM_EVENT"
    actor = "system"
    dkey = ""
    dedup_win = 900.0

    if "authenticated control session" in low:
        cat, code, sev, actor = "audit", "AUTH_LOGIN", "info", "owner"
        dkey, dedup_win = "audit:auth_login", 21600.0  # coalesce logins over 6h
    elif "focused android brave" in low:
        cat, code, sev, actor = "heal", "BRAVE_REFOCUS", "ok", "watchdog"
        dkey, dedup_win = "watchdog:brave_refocus", 21600.0  # coalesce refocus bursts over 6h
    elif "emergency stop" in low or "kill-switch" in low:
        cat, code, sev, actor = "config", "KILL_SWITCH", "critical", "owner"
    elif "resumed all" in low:
        cat, code, sev, actor = "config", "RESUME_ALL", "ok", "owner"
    elif "safety audit" in low:
        cat, code = "audit", "SAFETY_AUDIT"
    elif "thermal/power" in low:
        cat, code, sev, actor, dkey = "state_change", "THERMAL_POWER_PAUSE", "critical", "watchdog", "watchdog:thermal_pause"
    elif "auto-heal" in low or "restarted service" in low or "refocused brave" in low:
        cat, code, actor = "heal", "WATCHDOG_HEAL", "watchdog"
    elif "started on :" in low:
        cat, code, sev = "state_change", "SYSTEM_BOOT", "info"
        dkey, dedup_win = "system:boot", 3600.0
    elif "watchdog tick error" in low:
        cat, code, sev, actor, dkey = "error", "WATCHDOG_ERROR", "warn", "watchdog", f"watchdog:err:{msg[:48]}"
    elif "toggled" in low or "updated" in low or "cap" in low or "config" in low or "guards" in low:
        cat, code, actor = "config", "CONFIG_CHANGED", "owner"
    elif "autopilot" in low:
        cat, code, actor = ("error" if sev != "ok" else "action"), "AUTOPILOT_EVENT", "auto_b9"
    elif "c2dm" in low:
        cat, code, actor = ("error" if sev != "ok" else "action"), "C2DM_EVENT", "auto_b4"
    elif "public reply" in low or "comment" in low:
        cat, code, actor = ("error" if sev != "ok" else "action"), "COMMENT_EVENT", "auto_b4"
    elif "dm" in low or "closer" in low:
        cat, code, actor = ("error" if sev != "ok" else "action"), "DM_EVENT", "auto_b3"
    elif "flow" in low:
        cat, code = ("error" if sev != "ok" else "action"), "FLOW_EVENT"
    elif "published" in low or "scheduled" in low or "reel" in low:
        cat, code = "action", "REEL_EVENT"
    elif "sync" in low or "probe" in low:
        if sev == "ok":
            return None
        cat, code = "state_change", "SYNC_EVENT"
    elif sev == "ok" and ("cleared" in low or "logged in" in low or "signed out" in low):
        if "logged in" in low or "signed out" in low:
            cat, code, actor = "audit", "AUTH_SESSION", "owner"
        else:
            return None

    # Automatically coalesce identical repeating warnings/errors over a 6h window
    if not dkey and sev in ("warn", "error", "critical"):
        sig = re.sub(r"[^a-z0-9]+", "_", low[:72]).strip("_")
        dkey = f"b{block}:{code}:{sig}"
        dedup_win = 21600.0

    return {
        "block": block,
        "category": cat,
        "severity": sev,
        "event_code": code,
        "actor": actor,
        "title": msg[:120],
        "summary": msg[:320],
        "dedup_key": dkey,
        "dedup_window_sec": dedup_win,
    }


def record_legacy_event(level: str, message: str, *, db_path: Path | None = None) -> dict[str, Any] | None:
    classified = classify_legacy_event(level, message)
    if not classified:
        return None
    return record(**classified, db_path=db_path)


def _get_baseline(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value_json FROM state_baseline WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["value_json"])
    except Exception:
        return None


def _set_baseline(conn: sqlite3.Connection, key: str, value: Any, now: float) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO state_baseline(key, value_json, updated_at) VALUES (?, ?, ?)",
        (key, json.dumps(value, ensure_ascii=False, separators=(",", ":")), now),
    )


def observe_state_deltas(
    *,
    services: list[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
    battery: dict[str, Any] | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Zero-Noise State-Delta Watcher. Compares current phone state against persisted
    `state_baseline` and emits Flight Recorder events ONLY on meaningful transitions.
    """
    now = time.time()
    emitted: list[dict[str, Any]] = []
    pending_records: list[dict[str, Any]] = []

    with _DB_LOCK:
        conn = init_db(db_path)
        try:
            # 1. Service state transitions (OK <-> FAULT)
            if services:
                prev_svcs = _get_baseline(conn, "services") or {}
                cur_svcs = {s["id"]: s.get("state", "unknown") for s in services if "id" in s}
                if prev_svcs:
                    for s in services:
                        sid = s.get("id")
                        if not sid:
                            continue
                        prev_st = prev_svcs.get(sid)
                        cur_st = s.get("state")
                        if prev_st and prev_st != cur_st:
                            if cur_st == "fault":
                                pending_records.append({
                                    "block": 1,
                                    "category": "error",
                                    "severity": "error",
                                    "event_code": "SERVICE_DOWN",
                                    "actor": "watchdog",
                                    "title": f"Service DOWN: {s.get('name', sid)}",
                                    "summary": f"{sid} transitioned {prev_st} -> fault ({s.get('metric', '')})",
                                    "dedup_key": f"svc_down:{sid}",
                                    "dedup_window_sec": 1800.0,
                                    "context": {"service": sid, "from": prev_st, "to": cur_st, "metric": s.get("metric", "")},
                                })
                            elif prev_st == "fault" and cur_st == "ok":
                                pending_records.append({
                                    "block": 1,
                                    "category": "heal",
                                    "severity": "ok",
                                    "event_code": "SERVICE_RECOVERED",
                                    "actor": "watchdog",
                                    "title": f"Service RECOVERED: {s.get('name', sid)}",
                                    "summary": f"{sid} recovered back to ok ({s.get('metric', '')})",
                                    "auto_resolve_dedup": f"svc_down:{sid}",
                                    "resolution_note": f"{sid} recovered back to ok",
                                    "context": {"service": sid, "metric": s.get("metric", "")},
                                })
                _set_baseline(conn, "services", cur_svcs, now)

            # 2. Accessibility Service state transition
            if meta is not None and "a11y_ok" in meta:
                prev_a11y = _get_baseline(conn, "a11y_ok")
                cur_a11y = bool(meta.get("a11y_ok"))
                if prev_a11y is not None and bool(prev_a11y) != cur_a11y:
                    if not cur_a11y:
                        pending_records.append({
                            "block": 1,
                            "category": "error",
                            "severity": "critical",
                            "event_code": "A11Y_DROPPED",
                            "actor": "watchdog",
                            "title": "Android Accessibility Service OFF",
                            "summary": "Phone Station Accessibility dropped — Brave UI automation paused until re-enabled.",
                            "dedup_key": "a11y:dropped",
                            "dedup_window_sec": 3600.0,
                        })
                    else:
                        pending_records.append({
                            "block": 1,
                            "category": "heal",
                            "severity": "ok",
                            "event_code": "A11Y_RECOVERED",
                            "actor": "watchdog",
                            "title": "Android Accessibility Service RECOVERED",
                            "summary": "Phone Station Accessibility is active again.",
                            "auto_resolve_dedup": "a11y:dropped",
                            "resolution_note": "Accessibility re-enabled",
                        })
                _set_baseline(conn, "a11y_ok", cur_a11y, now)

            # 3. Battery & Thermal threshold bands (zero noise for normal fluctuations)
            if battery:
                temp = battery.get("temperature")
                pct = battery.get("percentage")
                plugged = "PLUGGED" in str(battery.get("plugged") or "").upper()
                prev_hp = _get_baseline(conn, "hw_bands") or {"hot": False, "low_batt": False}
                hot_now = (temp is not None and float(temp) >= 40.0) if not prev_hp.get("hot") else (temp is not None and float(temp) > 37.5)
                low_now = (not plugged and pct is not None and int(pct) <= 25) if not prev_hp.get("low_batt") else (not plugged and pct is not None and int(pct) < 35)

                if hot_now and not prev_hp.get("hot"):
                    pending_records.append({
                        "block": 1,
                        "category": "state_change",
                        "severity": "warn",
                        "event_code": "THERMAL_HIGH",
                        "actor": "watchdog",
                        "title": f"Phone temperature elevated ({temp}°C)",
                        "summary": f"Galaxy S20 FE crossed 40°C thermal threshold (temp={temp}°C, battery={pct}%).",
                        "dedup_key": "hw:thermal_high",
                        "dedup_window_sec": 3600.0,
                        "context": {"temp_c": temp, "battery_pct": pct, "plugged": plugged},
                    })
                elif not hot_now and prev_hp.get("hot"):
                    pending_records.append({
                        "block": 1,
                        "category": "heal",
                        "severity": "ok",
                        "event_code": "THERMAL_NORMAL",
                        "actor": "watchdog",
                        "title": f"Phone temperature back to normal ({temp}°C)",
                        "summary": "Thermal condition cleared below 37.5°C.",
                        "auto_resolve_dedup": "hw:thermal_high",
                        "resolution_note": f"Cooled to {temp}°C",
                        "context": {"temp_c": temp},
                    })

                if low_now and not prev_hp.get("low_batt"):
                    pending_records.append({
                        "block": 1,
                        "category": "state_change",
                        "severity": "warn",
                        "event_code": "BATTERY_LOW",
                        "actor": "watchdog",
                        "title": f"Phone unplugged & low battery ({pct}%)",
                        "summary": f"S20 FE battery dropped to {pct}% while unplugged.",
                        "dedup_key": "hw:battery_low",
                        "dedup_window_sec": 3600.0,
                        "context": {"battery_pct": pct, "plugged": plugged},
                    })
                elif not low_now and prev_hp.get("low_batt"):
                    pending_records.append({
                        "block": 1,
                        "category": "heal",
                        "severity": "ok",
                        "event_code": "POWER_RESTORED",
                        "actor": "watchdog",
                        "title": f"Power restored (battery {pct}%)",
                        "summary": "Phone is charging or battery recovered safely.",
                        "auto_resolve_dedup": "hw:battery_low",
                        "resolution_note": f"Power restored at {pct}%",
                        "context": {"battery_pct": pct, "plugged": plugged},
                    })
                _set_baseline(conn, "hw_bands", {"hot": hot_now, "low_batt": low_now}, now)

            conn.commit()
        finally:
            conn.close()

    for rec in pending_records:
        emitted.append(record(**rec, db_path=db_path))
    return emitted


def sync_economic_and_delivery_deltas(
    *,
    brave_db: Path | None = None,
    lens_sync_file: Path | None = None,
    flow_ledger_file: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, int]:
    """
    Zero-network, local-only delta sweep:
      - Ingests any new verified brave_sends (DM / C2DM / Public Reply) from SQLite
      - Detects real Amazon Lens revenue/order jumps
      - Detects real Google Flow credit balance changes
    """
    now = time.time()
    added = {"deliveries": 0, "revenue": 0, "credits": 0}
    pending: list[dict[str, Any]] = []

    bdb = brave_db or BRAVE_DB
    lsf = lens_sync_file or LENS_SYNC_FILE
    flf = flow_ledger_file or FLOW_LEDGER_FILE

    with _DB_LOCK:
        conn = init_db(db_path)
        try:
            # 1. Sync brave_sends deliveries since last synced ID (last 7 days max)
            if bdb.exists():
                last_send_id = int(_get_baseline(conn, "last_brave_send_id") or 0)
                cutoff_7d = now - (7 * 86400.0)
                try:
                    bconn = sqlite3.connect(str(bdb), timeout=30.0)
                    try:
                        bconn.row_factory = sqlite3.Row
                        bconn.execute("PRAGMA busy_timeout=10000")
                        rows = bconn.execute(
                            """
                            SELECT id, ts, kind, buyer_name, reply_text, verified
                            FROM brave_sends
                            WHERE id > ? AND ts >= ?
                            ORDER BY id ASC LIMIT 200
                            """,
                            (last_send_id, cutoff_7d),
                        ).fetchall()
                    finally:
                        bconn.close()
                    max_id = last_send_id
                    for r in rows:
                        max_id = max(max_id, int(r["id"]))
                        kind = str(r["kind"] or "dm").lower()
                        buyer = str(r["buyer_name"] or "Buyer")
                        verified = bool(r["verified"])
                        blk = 3 if kind == "dm" else 4
                        code = {"dm": "DM_SENT", "c2dm": "C2DM_SENT", "public_comment": "PUBLIC_REPLY_SENT"}.get(kind, "BRAVE_SEND")
                        pending.append({
                            "block": blk,
                            "category": "action" if verified else "error",
                            "severity": "ok" if verified else "warn",
                            "event_code": code,
                            "actor": f"auto_b{blk}",
                            "title": f"{code.replace('_', ' ').title()}: {buyer}",
                            "summary": f"Delivered to {buyer}: {str(r['reply_text'] or '')[:140]}",
                            "dedup_key": f"brave_send:{r['id']}",
                            "dedup_window_sec": 86400.0 * 30,
                            "ts": float(r["ts"] or now),
                            "context": {"send_id": int(r["id"]), "kind": kind, "buyer": buyer, "verified": verified},
                        })
                        added["deliveries"] += 1
                    if max_id > last_send_id:
                        _set_baseline(conn, "last_brave_send_id", max_id, now)
                except Exception as e:
                    logging.warning("block12 sync_external_signals brave_sends failed: %s", e)

            # 2. Amazon Lens revenue / order delta
            if lsf.exists():
                try:
                    ldata = json.loads(lsf.read_text(encoding="utf-8", errors="replace"))
                    earns = ldata.get("lens_earnings") or {}
                    sofia_bio = earns.get("sofiabienestar-es-fb-bio") or {}
                    total_orders = sum(int(v.get("purchases") or 0) for v in earns.values() if isinstance(v, dict))
                    total_sales = round(sum(float(v.get("sales_usd") or 0.0) for v in earns.values() if isinstance(v, dict)), 2)
                    total_atc = sum(int(v.get("added_to_cart") or 0) for v in earns.values() if isinstance(v, dict))
                    cur_rev = {"orders": total_orders, "sales_usd": total_sales, "atc": total_atc, "bio_orders": int(sofia_bio.get("purchases") or 0)}
                    prev_rev = _get_baseline(conn, "lens_revenue")
                    if prev_rev is None and total_orders > 0:
                        pending.append({
                            "block": 5,
                            "category": "revenue",
                            "severity": "ok",
                            "event_code": "REVENUE_BASELINE",
                            "actor": "auto_b8",
                            "title": f"Amazon Lens baseline: ${total_sales:.2f} ({total_orders} orders · {total_atc} ATC)",
                            "summary": f"150% Bio link baseline tracked ({ldata.get('lens_window', 'Last 30 days')}).",
                            "dedup_key": f"rev_base:{_day_utc(now)}",
                            "dedup_window_sec": 86400.0,
                            "context": cur_rev,
                        })
                        added["revenue"] += 1
                    elif prev_rev and (total_orders > int(prev_rev.get("orders") or 0) or total_sales > float(prev_rev.get("sales_usd") or 0.0) + 0.01):
                        d_ord = total_orders - int(prev_rev.get("orders") or 0)
                        d_usd = round(total_sales - float(prev_rev.get("sales_usd") or 0.0), 2)
                        pending.append({
                            "block": 5,
                            "category": "revenue",
                            "severity": "ok",
                            "event_code": "SALES_DELTA",
                            "actor": "auto_b8",
                            "title": f"+{d_ord} Amazon Order(s) (+${d_usd:.2f}) -> ${total_sales:.2f} total",
                            "summary": f"Lens jumped from {prev_rev.get('orders')} -> {total_orders} orders, ATC {prev_rev.get('atc')} -> {total_atc}.",
                            "context": {"delta_orders": d_ord, "delta_usd": d_usd, **cur_rev},
                        })
                        added["revenue"] += 1
                    _set_baseline(conn, "lens_revenue", cur_rev, now)
                except Exception as e:
                    logging.warning("block12 sync_external_signals lens_revenue failed: %s", e)

            # 3. Google Flow credit balance delta
            if flf.exists():
                try:
                    fdata = json.loads(flf.read_text(encoding="utf-8", errors="replace"))
                    bal = fdata.get("live_balance")
                    if bal is not None:
                        bal_i = int(bal)
                        prev_bal = _get_baseline(conn, "flow_credits")
                        if prev_bal is not None and int(prev_bal) != bal_i:
                            diff = bal_i - int(prev_bal)
                            pending.append({
                                "block": 2,
                                "category": "state_change",
                                "severity": "info" if diff < 0 else "ok",
                                "event_code": "FLOW_CREDITS_DELTA",
                                "actor": "system",
                                "title": f"Google Flow credits {'spent' if diff < 0 else 'added'}: {diff:+d} cr (balance {bal_i:,} cr)",
                                "summary": f"Credit balance moved {int(prev_bal):,} -> {bal_i:,} cr.",
                                "context": {"prev": int(prev_bal), "current": bal_i, "delta": diff},
                            })
                            added["credits"] += 1
                        _set_baseline(conn, "flow_credits", bal_i, now)
                except Exception as e:
                    logging.warning("block12 sync_external_signals flow_credits failed: %s", e)

            conn.commit()
        finally:
            conn.close()

    for rec in pending:
        record(**rec, db_path=db_path)
    return added


def ensure_initial_backfill(*, db_path: Path | None = None) -> dict[str, int]:
    """One-time smart backfill on boot so Day 1 immediately has real 7-day signal history."""
    global _BACKFILLED
    if _BACKFILLED and db_path is None:
        return {"events": 0, "deliveries": 0}

    counts = {"events": 0, "deliveries": 0}
    with _DB_LOCK:
        conn = init_db(db_path)
        try:
            already = _get_baseline(conn, "initial_backfill_done")
            if already:
                if db_path is None:
                    _BACKFILLED = True
                return counts
            _set_baseline(conn, "initial_backfill_done", True, time.time())
            conn.commit()
        finally:
            conn.close()

    # Backfill high-signal legacy events.json (noise filtered)
    if EVENTS_FILE.exists():
        try:
            for line in EVENTS_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-120:]:
                try:
                    ev = json.loads(line)
                    classified = classify_legacy_event(str(ev.get("level") or "ok"), str(ev.get("message") or ""))
                    if classified:
                        if not classified.get("dedup_key"):
                            classified["dedup_key"] = f"legacy:{int(ev.get('ts', 0))}:{classified['event_code']}"
                            classified["dedup_window_sec"] = 86400.0
                        record(**classified, ts=float(ev.get("ts") or time.time()), db_path=db_path)
                        counts["events"] += 1
                except Exception:
                    continue
        except Exception:
            pass

    # Backfill last 7 days of brave_sends + Lens revenue baseline
    sync_res = sync_economic_and_delivery_deltas(db_path=db_path)
    counts["deliveries"] = sync_res["deliveries"]
    if db_path is None:
        _BACKFILLED = True
    return counts


def resolve_event(event_id: int, note: str = "Marked resolved by owner", *, db_path: Path | None = None) -> dict[str, Any]:
    with _DB_LOCK:
        conn = init_db(db_path)
        try:
            cur = conn.execute(
                "UPDATE chronicle_events SET resolved = 1, resolution_note = ? WHERE id = ?",
                (_sanitize_text(note, 140), int(event_id)),
            )
            conn.commit()
            invalidate_block12_cache()
            return {"ok": cur.rowcount > 0, "id": int(event_id)}
        finally:
            conn.close()


def _window_to_seconds(window: str) -> tuple[str, float]:
    w = (window or "7d").lower().strip()
    if w in ("24h", "1d", "today"):
        return "24h", 86400.0
    if w in ("30d", "month"):
        return "30d", 30 * 86400.0
    return "7d", 7 * 86400.0


def query_events(
    *,
    window: str = "7d",
    category: str = "all",
    block: int | None = None,
    severity: str = "all",
    search: str = "",
    limit: int = 120,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    _, sec = _window_to_seconds(window)
    cutoff = time.time() - sec
    clauses = ["last_seen_ts >= ?"]
    params: list[Any] = [cutoff]

    if category and category != "all":
        clauses.append("category = ?")
        params.append(category)
    if block is not None and block > 0:
        clauses.append("block = ?")
        params.append(int(block))
    if severity == "warn+":
        clauses.append("severity IN ('warn', 'error', 'critical')")
    elif severity in VALID_SEVERITIES:
        clauses.append("severity = ?")
        params.append(severity)
    if search and search.strip():
        q = f"%{search.strip()}%"
        clauses.append("(title LIKE ? OR summary LIKE ? OR event_code LIKE ? OR actor LIKE ?)")
        params.extend([q, q, q, q])

    lim = max(1, min(300, int(limit or 120)))
    sql = f"SELECT * FROM chronicle_events WHERE {' AND '.join(clauses)} ORDER BY last_seen_ts DESC LIMIT ?"
    params.append(lim)

    with _DB_LOCK:
        conn = init_db(db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            ctx = json.loads(r["context_json"] or "{}")
        except Exception:
            ctx = {}
        out.append({
            "id": int(r["id"]),
            "ts": float(r["ts"]),
            "last_seen_ts": float(r["last_seen_ts"]),
            "time_human": _fmt_short_ts(float(r["last_seen_ts"])),
            "day_utc": r["day_utc"],
            "block": int(r["block"]),
            "category": r["category"],
            "severity": r["severity"],
            "event_code": r["event_code"],
            "actor": r["actor"],
            "title": r["title"],
            "summary": r["summary"],
            "dedup_key": r["dedup_key"],
            "occurrences": int(r["occurrences"]),
            "resolved": bool(r["resolved"]),
            "resolution_note": r["resolution_note"],
            "context": ctx,
        })
    return out


def build_daily_rollup(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_day: dict[str, dict[str, Any]] = {}
    for e in events:
        d = e["day_utc"]
        row = by_day.setdefault(d, {
            "day": d,
            "total": 0,
            "raw_occurrences": 0,
            "actions": 0,
            "revenue": 0,
            "errors": 0,
            "heals": 0,
            "configs": 0,
            "notes": 0,
            "highlights": [],
        })
        occ = int(e.get("occurrences") or 1)
        row["total"] += 1
        row["raw_occurrences"] += occ
        cat = e["category"]
        if cat == "action":
            row["actions"] += occ
        elif cat == "revenue":
            row["revenue"] += 1
        elif cat == "error" or e["severity"] in ("error", "critical"):
            row["errors"] += occ
        elif cat == "heal":
            row["heals"] += occ
        elif cat == "config":
            row["configs"] += 1
        elif cat == "note":
            row["notes"] += 1
        if len(row["highlights"]) < 3 and (cat in ("revenue", "error", "heal", "config", "note") or e["event_code"] in ("REEL_BUILT", "REEL_PUBLISHED", "KILL_SWITCH")):
            row["highlights"].append(e["title"][:64])

    return sorted(by_day.values(), key=lambda x: x["day"], reverse=True)


def detect_improvement_candidates(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic Tier-0 pattern analyzer -> actionable self-healing & upgrade recommendations."""
    candidates: list[dict[str, Any]] = []
    open_faults = [e for e in events if not e["resolved"] and e["severity"] in ("warn", "error", "critical")]
    by_code: dict[str, int] = {}
    for e in events:
        if e["severity"] in ("warn", "error", "critical") or e["category"] == "error":
            by_code[e["event_code"]] = by_code.get(e["event_code"], 0) + int(e.get("occurrences") or 1)

    if open_faults:
        top = open_faults[0]
        candidates.append({
            "priority": "P1",
            "area": f"Block {top['block']}",
            "signal": f"{len(open_faults)} unresolved warning/error event(s), latest: {top['event_code']}",
            "action": f"Inspect '{top['title']}' — resolve root cause or harden fallback parser.",
        })

    if by_code.get("SERVICE_DOWN", 0) >= 2:
        candidates.append({
            "priority": "P1",
            "area": "Block 1 Runtime",
            "signal": f"SERVICE_DOWN fired {by_code['SERVICE_DOWN']}x in window",
            "action": "Add faster pre-emptive keepalive or memory ceiling on the crashing Termux daemon.",
        })

    if by_code.get("THERMAL_HIGH", 0) >= 1 or by_code.get("BATTERY_LOW", 0) >= 1:
        candidates.append({
            "priority": "P2",
            "area": "Hardware / Power",
            "signal": f"Thermal ({by_code.get('THERMAL_HIGH', 0)}x) / Low battery ({by_code.get('BATTERY_LOW', 0)}x)",
            "action": "Check phone ventilation/charger cable and keep screen brightness minimal during 24/7 loops.",
        })

    for code, cnt in sorted(by_code.items(), key=lambda x: x[1], reverse=True):
        if cnt >= 3 and code not in ("SERVICE_DOWN", "THERMAL_HIGH", "BATTERY_LOW"):
            candidates.append({
                "priority": "P2",
                "area": "Self-Healing",
                "signal": f"Recurring signature {code} occurred {cnt}x",
                "action": f"Add targeted automated recovery or selector canary for {code}.",
            })

    if not candidates:
        candidates.append({
            "priority": "OK",
            "area": "Fleet Ready",
            "signal": "0 unresolved faults & 0 recurring error signatures in window",
            "action": "System is stable — safe to raise Autopilot cadence or clone onto Phone #2 (Carlos).",
        })
    return candidates[:6]


def build_ai_context_pack(
    *,
    window: str = "7d",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """
    Generate the ultra-dense, token-efficient AI Diagnostic Pack (Markdown + Structured JSON)
    specifically formatted for Antigravity / LLM self-healing and system-improvement sessions.
    """
    win_label, _ = _window_to_seconds(window)
    events = query_events(window=win_label, limit=250, db_path=db_path)
    daily = build_daily_rollup(events)
    candidates = detect_improvement_candidates(events)

    raw_total = sum(int(e.get("occurrences") or 1) for e in events)
    actions_cnt = sum(int(e.get("occurrences") or 1) for e in events if e["category"] == "action")
    heals_cnt = sum(int(e.get("occurrences") or 1) for e in events if e["category"] == "heal")
    rev_cnt = sum(1 for e in events if e["category"] == "revenue")
    cfg_cnt = sum(1 for e in events if e["category"] == "config")
    open_issues = [e for e in events if not e["resolved"] and e["severity"] in ("warn", "error", "critical")]
    resolved_issues = [e for e in events if e["resolved"] and (e["category"] == "error" or e["severity"] in ("warn", "error", "critical"))]

    by_action_code: dict[str, int] = {}
    for e in events:
        if e["category"] == "action":
            by_action_code[e["event_code"]] = by_action_code.get(e["event_code"], 0) + int(e.get("occurrences") or 1)

    # Compact Markdown optimized for <2,500 tokens LLM ingestion
    lines: list[str] = [
        f"# STATION FLIGHT RECORDER — AI DIAGNOSTIC PACK ({win_label} · generated {_fmt_ts(time.time())})",
        "",
        "## 1. EXECUTIVE SIGNAL SUMMARY",
        f"- Signal Entries: {len(events)} unique ({raw_total} total after coalescing noise)",
        f"- Actions: {actions_cnt} ({', '.join(f'{k}:{v}' for k, v in sorted(by_action_code.items())) or 'none'})",
        f"- Revenue Events: {rev_cnt} | Config/Cap Mutations: {cfg_cnt} | Auto-Heals: {heals_cnt}",
        f"- Fault Posture: {len(open_issues)} OPEN unresolved | {len(resolved_issues)} resolved/healed",
        "",
        "## 2. UNRESOLVED ISSUES (PRIORITY FIX QUEUE)",
    ]
    if open_issues:
        for e in open_issues[:15]:
            occ = f" x{e['occurrences']}" if e["occurrences"] > 1 else ""
            ctx_s = f" ctx={json.dumps(e['context'], separators=(',', ':'))}" if e["context"] else ""
            detail = "" if e["summary"].startswith(e["title"][:80]) else f" | {e['summary'][:140]}"
            lines.append(f"- [#{e['id']}][B{e['block']}][{e['severity'].upper()}][{e['event_code']}]{occ} {e['time_human']} — {e['summary'][:180] if not detail else e['title'] + detail}{ctx_s}")
    else:
        lines.append("- NONE (0 open errors or warnings in window)")

    lines += ["", "## 3. SELF-IMPROVEMENT CANDIDATES"]
    for c in candidates:
        lines.append(f"- [{c['priority']}][{c['area']}] {c['signal']} -> {c['action']}")

    lines += ["", "## 4. DAILY ROLLUP"]
    if daily:
        lines.append("| Day (UTC) | Actions | Revenue | Errors | Heals | Configs | Highlights |")
        lines.append("|---|---:|---:|---:|---:|---:|---|")
        for d in daily[:14]:
            hl = "; ".join(d["highlights"]) if d["highlights"] else "Clean run"
            lines.append(f"| {d['day']} | {d['actions']} | {d['revenue']} | {d['errors']} | {d['heals']} | {d['configs']} | {hl} |")
    else:
        lines.append("- No daily activity recorded yet in window.")

    lines += ["", "## 5. HIGH-SIGNAL TIMELINE (LATEST 45)"]
    for e in events[:45]:
        occ = f" x{e['occurrences']}" if e["occurrences"] > 1 else ""
        st = "OPEN" if (not e["resolved"] and e["severity"] in ("warn", "error", "critical")) else "OK"
        lines.append(f"- {e['time_human']} [B{e['block']}][{e['category']}][{e['event_code']}][{st}]{occ} ({e['actor']}) {e['title']}")

    md_text = "\n".join(lines)
    return {
        "ok": True,
        "window": win_label,
        "generated_at": time.time(),
        "approx_tokens": max(1, len(md_text) // 4),
        "kpis": {
            "unique_events": len(events),
            "raw_occurrences": raw_total,
            "actions": actions_cnt,
            "revenue_events": rev_cnt,
            "config_changes": cfg_cnt,
            "auto_heals": heals_cnt,
            "open_issues": len(open_issues),
            "resolved_issues": len(resolved_issues),
            "by_action_code": by_action_code,
        },
        "candidates": candidates,
        "daily_rollup": daily,
        "open_issues": open_issues[:20],
        "markdown": md_text,
    }


def build_block12_humanized(pack_24h: dict[str, Any], pack_7d: dict[str, Any]) -> dict[str, Any]:
    k24 = pack_24h["kpis"]
    k7 = pack_7d["kpis"]
    open_cnt = int(k7["open_issues"])

    c_today = {
        "chip": f"{k24['actions']} actions",
        "level": "ok",
        "headline": f"Last 24h: {k24['actions']} key actions, {k24['revenue_events']} revenue updates, {k24['config_changes']} config edits.",
        "detail": f"{k24['unique_events']} high-signal entries saved (routine polling noise automatically stripped).",
    }
    c_week = {
        "chip": f"{k7['unique_events']} signals",
        "level": "ok",
        "headline": f"Last 7 days: {k7['actions']} actions logged across all blocks · {k7['auto_heals']} self-heal recoveries.",
        "detail": f"Coalesced {k7['raw_occurrences']} raw signals into {k7['unique_events']} clean history entries (90-day SQLite retention).",
    }
    c_issues = {
        "chip": f"{open_cnt} open" if open_cnt else "0 open",
        "level": "warn" if open_cnt else "ok",
        "headline": f"{open_cnt} unresolved warning/error item(s) waiting for review." if open_cnt else "Zero unresolved errors or drift signatures in the last 7 days.",
        "detail": pack_7d["candidates"][0]["action"] if pack_7d["candidates"] else "All subsystems operating smoothly.",
    }
    c_ai = {
        "chip": f"~{pack_7d['approx_tokens']} tok",
        "level": "ok",
        "headline": "AI Self-Healing & Improvement Context Pack is compiled & ready.",
        "detail": "1-tap Copy AI Pack (or let Antigravity fetch /api/v1/block12/ai-pack directly) with secrets auto-redacted.",
    }

    if open_cnt > 0:
        level, badge = "warn", f"{open_cnt} Open Signal(s)"
        verdict = f"Flight Recorder active — {k24['actions']} actions today, {open_cnt} open warning/error item(s) flagged for self-healing."
        explain = "Review the open items below or copy the AI Diagnostic Pack so Antigravity can patch root causes immediately."
    else:
        level, badge = "ok", "Clean Black-Box · 0 Noise"
        verdict = f"Flight Recorder clean — {k24['actions']} key actions today & {k7['actions']} over 7 days with 0 unresolved faults."
        explain = "Every important action, state change, revenue jump, and self-heal is stored in SQLite (AI-optimized + Human story)."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"today": c_today, "week": c_week, "issues": c_issues, "ai_pack": c_ai},
        "footer": f"24h Actions {k24['actions']} · 7d Signals {k7['unique_events']} · Auto-Heals {k7['auto_heals']} · Open Issues {open_cnt} · Retention {RETENTION_DAYS}d",
    }


def collect_block12_status(
    *,
    window: str = "7d",
    category: str = "all",
    block: int | None = None,
    severity: str = "all",
    search: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    if db_path is None:
        ensure_initial_backfill()
    win_label, _ = _window_to_seconds(window)
    latest_id = _latest_event_id(db_path)
    cache_key = (latest_id, win_label, str(category or "all"), block, str(severity or "all"), str(search or ""), str(db_path or ""))
    now_m = time.monotonic()
    with _B12_CACHE_LOCK:
        entry = _B12_CACHE.get(cache_key)
        if entry is not None and (now_m - entry[0]) < B12_CACHE_TTL_SEC:
            return dict(entry[1])

    pack_24h = build_ai_context_pack(window="24h", db_path=db_path)
    pack_7d = build_ai_context_pack(window="7d", db_path=db_path)
    active_pack = pack_24h if win_label == "24h" else (pack_7d if win_label == "7d" else build_ai_context_pack(window=win_label, db_path=db_path))
    events = query_events(window=win_label, category=category, block=block, severity=severity, search=search, limit=120, db_path=db_path)

    res = {
        "ok": True,
        "block": 12,
        "timestamp": time.time(),
        "window": win_label,
        "events": events,
        "daily_rollup": active_pack["daily_rollup"],
        "candidates": active_pack["candidates"],
        "kpis_24h": pack_24h["kpis"],
        "kpis_7d": pack_7d["kpis"],
        "ai_pack": {
            "window": active_pack["window"],
            "approx_tokens": active_pack["approx_tokens"],
            "markdown": active_pack["markdown"],
        },
        "humanized": build_block12_humanized(pack_24h, pack_7d),
    }
    with _B12_CACHE_LOCK:
        if len(_B12_CACHE) > 64:
            _B12_CACHE.clear()
        _B12_CACHE[cache_key] = (time.monotonic(), res)
    return dict(res)
