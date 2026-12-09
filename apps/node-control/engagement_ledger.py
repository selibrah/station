#!/usr/bin/env python3
"""
engagement_ledger.py — Durable Idempotency & Write-Ahead Intent Ledger (v2.9.0)

Deep module backed by SQLite (same WAL DB as block3_closer.STATE_DB) providing:
  - Deterministic Unicode-normalized actor/post/inbound idempotency keys
  - Atomic BEGIN IMMEDIATE write-ahead intent locking ('sending' before send)
  - Fail-closed permanent blocks ('sending', 'replied', 'unconfirmed_locked', 'locked_never')
  - One-time historical backfill from brave_sends (verified=1)
  - Boot-time stale 'sending' sweep -> 'unconfirmed_locked'
  - Operator review actions ('lock_never', 'unlock', 'mark_confirmed')
  - Per-account Engagement Overview & Agent Effort Log traces
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pages_registry

DEFAULT_DB_PATH = Path(
    os.environ.get(
        "BRAVE_STATE_DB",
        str(Path.home() / "rootation-sofia" / "brave_transport.db"),
    )
)

PERMANENT_LOCK_STATUSES = ("sending", "replied", "unconfirmed_locked", "locked_never", "reviewed_locked")
CANONICAL_DEDUPE_WINDOW_SEC = 48.0 * 3600.0
DM_GHOST_SUPERSEDE_WINDOW_SEC = 24.0 * 3600.0
_PRUNE_INTERVAL_SEC = 300.0

LEGAL_FSM_TRANSITIONS: dict[str, frozenset[str]] = {
    "waiting": frozenset({"waiting", "sending", "skipped", "failed_before_send", "locked_never", "replied"}),
    "failed_before_send": frozenset({"waiting", "sending", "skipped", "failed_before_send", "locked_never", "replied"}),
    "skipped": frozenset({"skipped", "waiting", "sending", "failed_before_send", "locked_never", "replied"}),
    "sending": frozenset({"replied", "unconfirmed_locked", "failed_before_send", "skipped", "locked_never"}),
    "replied": frozenset({"replied", "locked_never"}),
    "unconfirmed_locked": frozenset({"unconfirmed_locked", "replied", "locked_never", "reviewed_locked"}),
    "reviewed_locked": frozenset({"reviewed_locked", "locked_never"}),
    "locked_never": frozenset({"locked_never"}),
}

_STATUS_PRECEDENCE: dict[str, int] = {
    "replied": 0,
    "unconfirmed_locked": 1,
    "reviewed_locked": 2,
    "locked_never": 2,
    "sending": 3,
    "failed_before_send": 4,
    "waiting": 5,
    "skipped": 6,
}

_SELECTED_ITEM_ID_RE = re.compile(r"(?:[?&]|^)selected_item_id=(\d{5,32})(?:&|$)")
_CANONICAL_POST_ID_RE = re.compile(r"^post:(\d{5,32})$", re.IGNORECASE)

_LEDGER_LOCK = threading.RLock()
_INIT_PATHS: set[str] = set()
_LAST_PRUNE_TS: float = 0.0


def can_transition(
    current_status: str,
    target_status: str,
    *,
    operator: bool = False,
) -> bool:
    """Return True iff FSM transition current_status -> target_status is legal."""
    cur = str(current_status or "").strip().lower()
    tgt = str(target_status or "").strip().lower()
    if not tgt:
        return False
    if operator:
        return tgt in LEGAL_FSM_TRANSITIONS
    if not cur:
        return tgt in LEGAL_FSM_TRANSITIONS
    allowed = LEGAL_FSM_TRANSITIONS.get(cur)
    if allowed is None:
        return False
    return tgt in allowed


def extract_selected_item_id(url: str) -> str:
    """Extract canonical 'post:<digits>' identifier from Meta Business Suite URL."""
    m = _SELECTED_ITEM_ID_RE.search(str(url or "").strip())
    return f"post:{m.group(1)}" if m else ""


def normalize_steps(
    steps: list[dict[str, Any]] | None,
    *,
    default_ts: float | None = None,
) -> list[dict[str, Any]]:
    """Normalize Block 3 & Block 4 attempt steps to a single canonical contract."""
    if not steps:
        return []
    now = float(default_ts if default_ts is not None else time.time())
    out: list[dict[str, Any]] = []
    for raw in steps:
        if not isinstance(raw, dict):
            continue
        step_name = str(raw.get("step") or "step").strip() or "step"
        if "ok" in raw and raw["ok"] is not None:
            ok_val = bool(raw["ok"])
        else:
            st_str = str(raw.get("status") or "ok").strip().lower()
            ok_val = st_str in ("ok", "pass", "passed", "sent", "confirmed", "true", "1", "")
        try:
            ms_val = round(float(raw.get("ms") or 0.0), 1)
        except (TypeError, ValueError):
            ms_val = 0.0
        note_val = str(raw.get("note") if raw.get("note") not in (None, "") else raw.get("detail") or "").strip()
        try:
            ts_val = float(raw.get("ts") or now)
        except (TypeError, ValueError):
            ts_val = now
        out.append(
            {
                "step": step_name,
                "ok": ok_val,
                "ms": ms_val,
                "note": note_val,
                "detail": note_val,
                "ts": round(ts_val, 3),
            }
        )
    return out


# ---------------------------------------------------------------------------
# Pure normalization helpers
# ---------------------------------------------------------------------------

def _strip_noise_and_fold(text: str) -> str:
    s = str(text or "").replace("\u200b", "").replace("\ufeff", "")
    s = "".join(
        ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)
    )
    return re.sub(r"\s+", " ", s).strip()


def normalize_actor(name: str) -> str:
    """Normalize an actor display name for deterministic cross-sweep matching."""
    s = _strip_noise_and_fold(name)
    s = re.sub(r"[\s]*(?:\.{2,}|…)+$", "", s).strip()
    return s.lower()


def normalize_post_key(title: str) -> str:
    """Normalize a post/Reel key: preserve canonical 'post:<selected_item_id>', else 64 folded chars."""
    raw = str(title or "").strip()
    m = _CANONICAL_POST_ID_RE.match(raw)
    if m:
        return f"post:{m.group(1)}"
    s = _strip_noise_and_fold(raw)
    s = re.sub(r"[\s]*(?:\.{2,}|…)+$", "", s).strip()
    return s.lower()[:64]


def hash_inbound(text: str) -> str:
    """Return sha256[:16] of normalized inbound text[:120], or '' if empty."""
    norm = _strip_noise_and_fold(text).lower()[:120]
    if not norm:
        return ""
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def make_idem_key(
    asset_id: str,
    channel: str,
    actor_name: str,
    post_key: str = "",
    inbound_text: str = "",
) -> str:
    """Build deterministic 32-char sha256 idempotency key for an engagement item."""
    aid = str(asset_id or "").strip()
    ch = str(channel or "").strip().lower()
    act = normalize_actor(actor_name)
    ihash = hash_inbound(inbound_text)
    if ch == "direct_dm":
        raw = f"{aid}|direct_dm|{act}|{ihash}"
    else:
        pkey = normalize_post_key(post_key)
        raw = f"{aid}|{ch}|{act}|{pkey}|{ihash}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


# ---------------------------------------------------------------------------
# Internal helpers & DB initialization
# ---------------------------------------------------------------------------

def _resolve_db_path(db_path: Path | None = None) -> Path:
    return Path(db_path) if db_path is not None else Path(DEFAULT_DB_PATH)


def _asset_to_page_map() -> dict[str, str]:
    mapping: dict[str, str] = {}
    try:
        for pg in pages_registry.load_pages():
            aid = str(pg.get("asset_id") or "").strip()
            pk = str(pg.get("page_key") or "").strip().lower()
            if aid and pk:
                mapping[aid] = pk
    except Exception:
        pass
    return mapping


def _resolve_page_key(asset_id: str, explicit_page_key: str = "") -> str:
    pk = (explicit_page_key or "").strip().lower()
    if pk:
        return pk
    aid = str(asset_id or "").strip()
    if aid:
        return _asset_to_page_map().get(aid, "unknown")
    return "unknown"


@contextmanager
def _immediate_tx(conn: sqlite3.Connection) -> Iterator[None]:
    """Run an atomic BEGIN IMMEDIATE transaction regardless of connection isolation_level."""
    prev_iso = conn.isolation_level
    if conn.in_transaction:
        conn.commit()
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield
        conn.execute("COMMIT;")
    except Exception:
        try:
            conn.execute("ROLLBACK;")
        except Exception:
            pass
        raise
    finally:
        conn.isolation_level = prev_iso


def seed_from_brave_sends(conn: sqlite3.Connection) -> int:
    """Backfill historical verified=1 brave_sends rows into engagement_items (idempotent)."""
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='brave_sends'"
    ).fetchone()
    if not has_table:
        return 0

    aid_map = _asset_to_page_map()
    rows = conn.execute(
        "SELECT ts, kind, asset_id, buyer_name, reply_text "
        "FROM brave_sends WHERE verified = 1 ORDER BY id ASC"
    ).fetchall()

    inserted = 0
    now = time.time()
    for row in rows:
        ts = float(row[0] or now)
        ch = str(row[1] or "").strip().lower()
        aid = str(row[2] or "").strip()
        actor = str(row[3] or "").strip()
        reply = str(row[4] or "")
        if not ch or not actor:
            continue
        act_norm = normalize_actor(actor)
        idem = make_idem_key(aid, ch, actor, post_key="", inbound_text="")
        pk = aid_map.get(aid, "unknown")
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO engagement_items(
                idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                post_key, post_title, inbound_text, inbound_hash,
                outbound_text, draft_text, score, tier, status, reason,
                attempt_count, locked_by, first_seen_ts, last_attempt_ts,
                replied_ts, updated_ts
            ) VALUES (?, ?, ?, ?, ?, ?, '', '', '', '', ?, '', 0, '',
                      'replied', 'Migrated from historical brave_sends',
                      1, 'migrated', ?, ?, ?, ?)
            """,
            (idem, pk, aid, ch, actor, act_norm, reply, ts, ts, ts, ts),
        )
        if cur.rowcount and cur.rowcount > 0:
            inserted += cur.rowcount
    return inserted


def init_ledger_db(db_path: Path | None = None) -> sqlite3.Connection:
    """Initialize engagement_items and engagement_attempts tables, indexes, and historical backfill."""
    p = _resolve_db_path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    resolved = str(p.resolve())
    with _LEDGER_LOCK:
        need_init = (
            (resolved not in _INIT_PATHS)
            or (not p.exists())
            or (p.stat().st_size == 0)
        )
        conn = sqlite3.connect(str(p), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000;")
        if need_init:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS engagement_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idem_key TEXT NOT NULL UNIQUE,
                    page_key TEXT NOT NULL,
                    asset_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    actor_name TEXT NOT NULL,
                    actor_norm TEXT NOT NULL,
                    post_key TEXT NOT NULL DEFAULT '',
                    post_title TEXT NOT NULL DEFAULT '',
                    inbound_text TEXT NOT NULL DEFAULT '',
                    inbound_hash TEXT NOT NULL DEFAULT '',
                    outbound_text TEXT NOT NULL DEFAULT '',
                    draft_text TEXT NOT NULL DEFAULT '',
                    score INTEGER NOT NULL DEFAULT 0,
                    tier TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'waiting',
                    reason TEXT NOT NULL DEFAULT '',
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    locked_by TEXT NOT NULL DEFAULT '',
                    first_seen_ts REAL NOT NULL,
                    last_attempt_ts REAL NOT NULL DEFAULT 0,
                    replied_ts REAL NOT NULL DEFAULT 0,
                    updated_ts REAL NOT NULL,
                    qa_capture_id TEXT NOT NULL DEFAULT '',
                    qa_image_url TEXT NOT NULL DEFAULT '',
                    qa_flags_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_engagement_items_actor
                    ON engagement_items(asset_id, channel, actor_norm, post_key);
                CREATE INDEX IF NOT EXISTS idx_engagement_items_inbound
                    ON engagement_items(asset_id, channel, actor_norm, inbound_hash, updated_ts DESC);
                CREATE INDEX IF NOT EXISTS idx_engagement_items_queue
                    ON engagement_items(page_key, channel, status, updated_ts DESC);

                CREATE TABLE IF NOT EXISTS engagement_attempts (
                    attempt_id TEXT PRIMARY KEY,
                    item_id INTEGER NOT NULL,
                    idem_key TEXT NOT NULL,
                    page_key TEXT NOT NULL,
                    asset_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    actor_name TEXT NOT NULL,
                    post_title TEXT NOT NULL DEFAULT '',
                    sweep_id TEXT NOT NULL DEFAULT '',
                    trigger TEXT NOT NULL DEFAULT 'auto',
                    outcome TEXT NOT NULL,
                    error_code TEXT NOT NULL DEFAULT '',
                    total_ms REAL NOT NULL DEFAULT 0,
                    steps_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    qa_capture_id TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_engagement_attempts_page
                    ON engagement_attempts(page_key, channel, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_engagement_attempts_item
                    ON engagement_attempts(item_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS ledger_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS buyer_flags (
                    actor_norm TEXT NOT NULL,
                    page_key TEXT NOT NULL,
                    vip INTEGER NOT NULL DEFAULT 0,
                    blocked INTEGER NOT NULL DEFAULT 0,
                    note TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY(actor_norm, page_key)
                );
                """
            )
            has_brave = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='brave_sends'"
            ).fetchone()
            seeded = conn.execute(
                "SELECT value FROM ledger_meta WHERE key='brave_sends_seeded'"
            ).fetchone()
            if has_brave and not seeded:
                seed_from_brave_sends(conn)
                conn.execute(
                    "INSERT OR REPLACE INTO ledger_meta(key, value) VALUES ('brave_sends_seeded', ?)",
                    (str(time.time()),),
                )
            _ensure_qa_proof_columns(conn)
            conn.commit()
            _INIT_PATHS.add(resolved)
    return conn


def _ensure_qa_proof_columns(conn: sqlite3.Connection) -> None:
    """Idempotently migrate existing SQLite ledgers to store QA screenshot proof IDs & flags."""
    try:
        item_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(engagement_items)").fetchall()}
        if "qa_capture_id" not in item_cols:
            conn.execute("ALTER TABLE engagement_items ADD COLUMN qa_capture_id TEXT NOT NULL DEFAULT ''")
        if "qa_image_url" not in item_cols:
            conn.execute("ALTER TABLE engagement_items ADD COLUMN qa_image_url TEXT NOT NULL DEFAULT ''")
        if "qa_flags_json" not in item_cols:
            conn.execute("ALTER TABLE engagement_items ADD COLUMN qa_flags_json TEXT NOT NULL DEFAULT '{}'")
        att_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(engagement_attempts)").fetchall()}
        if "qa_capture_id" not in att_cols:
            conn.execute("ALTER TABLE engagement_attempts ADD COLUMN qa_capture_id TEXT NOT NULL DEFAULT ''")
    except Exception:
        pass


def attach_qa_proof(
    item_id: int | None,
    attempt_id: str = "",
    *,
    qa_capture_id: str = "",
    qa_image_url: str = "",
    qa_flags: dict[str, Any] | None = None,
    db_path: Path | None = None,
) -> bool:
    """Persist screenshot capture_id, image_url, and structured QA flags onto ledger item & attempt."""
    if not item_id and not attempt_id:
        return False
    cid = str(qa_capture_id or "").strip()[:120]
    iurl = str(qa_image_url or "").strip()[:240]
    flags_str = ""
    if isinstance(qa_flags, dict):
        try:
            flags_str = json.dumps(qa_flags, ensure_ascii=False)
        except Exception:
            flags_str = "{}"
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                if item_id:
                    if flags_str:
                        conn.execute(
                            """
                            UPDATE engagement_items
                            SET qa_capture_id = CASE WHEN ? != '' THEN ? ELSE qa_capture_id END,
                                qa_image_url = CASE WHEN ? != '' THEN ? ELSE qa_image_url END,
                                qa_flags_json = ?,
                                updated_ts = ?
                            WHERE id = ?
                            """,
                            (cid, cid, iurl, iurl, flags_str, time.time(), int(item_id)),
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE engagement_items
                            SET qa_capture_id = CASE WHEN ? != '' THEN ? ELSE qa_capture_id END,
                                qa_image_url = CASE WHEN ? != '' THEN ? ELSE qa_image_url END
                            WHERE id = ?
                            """,
                            (cid, cid, iurl, iurl, int(item_id)),
                        )
                if attempt_id and cid:
                    conn.execute(
                        "UPDATE engagement_attempts SET qa_capture_id = ? WHERE attempt_id = ?",
                        (cid, str(attempt_id)),
                    )
            return True
        except Exception:
            return False
        finally:
            conn.close()


def _prune_attempts_conn(
    conn: sqlite3.Connection,
    *,
    max_age_days: float = 14.0,
    keep_latest: int = 2000,
) -> int:
    cutoff = time.time() - max(0.0, float(max_age_days)) * 86400.0
    cur = conn.execute(
        """
        DELETE FROM engagement_attempts
        WHERE created_at < ?
          AND attempt_id NOT IN (
              SELECT attempt_id FROM engagement_attempts
              ORDER BY created_at DESC
              LIMIT ?
          )
        """,
        (cutoff, max(0, int(keep_latest))),
    )
    return int(cur.rowcount or 0)


def prune_old_attempts(
    *,
    max_age_days: float = 14.0,
    keep_latest: int = 2000,
    db_path: Path | None = None,
) -> int:
    """Prune engagement_attempts older than max_age_days while preserving the latest keep_latest rows."""
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                return _prune_attempts_conn(
                    conn,
                    max_age_days=max_age_days,
                    keep_latest=keep_latest,
                )
        finally:
            conn.close()


def _maybe_prune_attempts(conn: sqlite3.Connection) -> None:
    global _LAST_PRUNE_TS
    now = time.time()
    if (now - _LAST_PRUNE_TS) < _PRUNE_INTERVAL_SEC:
        return
    _LAST_PRUNE_TS = now
    _prune_attempts_conn(conn)


# ---------------------------------------------------------------------------
# Idempotency & Write-Ahead Intent Protocol
# ---------------------------------------------------------------------------

def _is_permanently_skipped_row(row: sqlite3.Row | dict[str, Any]) -> bool:
    st = str(row["status"] or "").strip().lower()
    if st != "skipped":
        return False
    if str(row["locked_by"] or "").strip().lower() == "operator":
        return True
    rsn = str(row["reason"] or "").lower()
    return "no 'send message'" in rsn


def _find_canonical_existing_conn(
    conn: sqlite3.Connection,
    asset_id: str,
    channel: str,
    actor_norm: str,
    *,
    idem_key: str,
    inbound_hash: str,
    now: float,
    post_key: str = "",
    window_sec: float = CANONICAL_DEDUPE_WINDOW_SEC,
) -> sqlite3.Row | None:
    """Find an existing canonical row by exact idem_key OR 48h (asset, channel, actor, inbound_hash)."""
    exact = conn.execute(
        "SELECT * FROM engagement_items WHERE idem_key = ? LIMIT 1",
        (idem_key,),
    ).fetchone()
    if exact is not None:
        return exact
    if channel == "direct_dm_nudge":
        pkey = normalize_post_key(post_key)
        if not pkey:
            return None
        rows_n = conn.execute(
            """
            SELECT * FROM engagement_items
            WHERE asset_id = ?
              AND channel = 'direct_dm_nudge'
              AND actor_norm = ?
              AND post_key = ?
            ORDER BY updated_ts DESC, id ASC
            LIMIT 5
            """,
            (asset_id, actor_norm, pkey),
        ).fetchall()
        if not rows_n:
            return None
        return min(
            rows_n,
            key=lambda r: (
                _STATUS_PRECEDENCE.get(str(r["status"] or "").lower(), 9),
                -int(r["attempt_count"] or 0),
                int(r["id"]),
            ),
        )
    if not inbound_hash:
        return None
    cutoff = now - max(0.0, float(window_sec))
    rows = conn.execute(
        """
        SELECT * FROM engagement_items
        WHERE asset_id = ?
          AND channel = ?
          AND actor_norm = ?
          AND inbound_hash = ?
          AND updated_ts >= ?
        ORDER BY updated_ts DESC, id ASC
        LIMIT 10
        """,
        (asset_id, channel, actor_norm, inbound_hash, cutoff),
    ).fetchall()
    if not rows:
        return None
    return min(
        rows,
        key=lambda r: (
            _STATUS_PRECEDENCE.get(str(r["status"] or "").lower(), 9),
            0 if str(r["post_key"] or "").startswith("post:") else (1 if str(r["post_key"] or "") else 2),
            -int(r["attempt_count"] or 0),
            int(r["id"]),
        ),
    )


def _check_blocked_conn(
    conn: sqlite3.Connection,
    asset_id: str,
    channel: str,
    actor_name: str,
    *,
    post_key: str = "",
    inbound_text: str = "",
) -> tuple[bool, str, int]:
    aid = str(asset_id or "").strip()
    ch = str(channel or "").strip().lower()
    act_norm = normalize_actor(actor_name)
    pkey = "" if ch == "direct_dm" else normalize_post_key(post_key)
    ihash = hash_inbound(inbound_text)
    idem = make_idem_key(aid, ch, actor_name, post_key=pkey, inbound_text=inbound_text)
    now = time.time()

    # Match 1: exact idem_key in a permanently blocking state
    row = conn.execute(
        """
        SELECT id, status, reason, locked_by FROM engagement_items
        WHERE idem_key = ?
          AND (
              status IN ('sending', 'replied', 'unconfirmed_locked', 'locked_never', 'reviewed_locked')
              OR (status = 'skipped' AND locked_by = 'operator')
          )
        LIMIT 1
        """,
        (idem,),
    ).fetchone()
    if row:
        return True, f"Permanent lock ({row['status']}): {row['reason']}", int(row["id"])

    if ch in ("public_comment", "c2dm"):
        # Match 2a: same (asset_id, channel, actor_norm) and same post_key OR migrated post_key='' OR locked_never
        row2 = conn.execute(
            """
            SELECT id, status, reason FROM engagement_items
            WHERE asset_id = ?
              AND channel = ?
              AND actor_norm = ?
              AND status IN ('sending', 'replied', 'unconfirmed_locked', 'locked_never', 'reviewed_locked')
              AND (post_key = ? OR post_key = '' OR status IN ('locked_never', 'reviewed_locked'))
            ORDER BY CASE status
                WHEN 'locked_never' THEN 0
                WHEN 'sending' THEN 1
                WHEN 'unconfirmed_locked' THEN 2
                ELSE 3
            END, updated_ts DESC
            LIMIT 1
            """,
            (aid, ch, act_norm, pkey),
        ).fetchone()
        if row2:
            return True, f"Permanent lock ({row2['status']}): {row2['reason']}", int(row2["id"])

        # Match 2b (v3.2.2 Invariant 1): 48h canonical guard on (asset_id, channel, actor_norm, inbound_hash)
        # Blocks duplicate send even if Meta mutates post titles or returns a stale right-pane.
        if ihash:
            row2b = conn.execute(
                """
                SELECT id, status, reason, locked_by FROM engagement_items
                WHERE asset_id = ?
                  AND channel = ?
                  AND actor_norm = ?
                  AND inbound_hash = ?
                  AND updated_ts >= ?
                  AND (
                      status IN ('sending', 'replied', 'unconfirmed_locked', 'locked_never', 'reviewed_locked')
                      OR (status = 'skipped' AND locked_by = 'operator')
                  )
                ORDER BY CASE status
                    WHEN 'locked_never' THEN 0
                    WHEN 'sending' THEN 1
                    WHEN 'unconfirmed_locked' THEN 2
                    WHEN 'replied' THEN 3
                    ELSE 4
                END, updated_ts DESC
                LIMIT 1
                """,
                (aid, ch, act_norm, ihash, now - CANONICAL_DEDUPE_WINDOW_SEC),
            ).fetchone()
            if row2b:
                return (
                    True,
                    f"Canonical 48h lock ({row2b['status']}): {row2b['reason']}",
                    int(row2b["id"]),
                )
    elif ch == "direct_dm":
        # Match 3: exact idem_key (already checked) OR active/locked thread status
        row3 = conn.execute(
            """
            SELECT id, status, reason FROM engagement_items
            WHERE asset_id = ?
              AND channel = 'direct_dm'
              AND actor_norm = ?
              AND status IN ('sending', 'unconfirmed_locked', 'locked_never', 'reviewed_locked')
            ORDER BY CASE status
                WHEN 'locked_never' THEN 0
                WHEN 'sending' THEN 1
                ELSE 2
            END, updated_ts DESC
            LIMIT 1
            """,
            (aid, act_norm),
        ).fetchone()
        if row3:
            return True, f"Permanent lock ({row3['status']}): {row3['reason']}", int(row3["id"])
    elif ch == "direct_dm_nudge":
        # Match 3b: permanent lock per (asset_id, 'direct_dm_nudge', actor_norm, post_key) e.g. 'nudge:r1'/'nudge:r2'
        row_n = conn.execute(
            """
            SELECT id, status, reason FROM engagement_items
            WHERE asset_id = ?
              AND channel = 'direct_dm_nudge'
              AND actor_norm = ?
              AND status IN ('sending', 'replied', 'unconfirmed_locked', 'locked_never', 'reviewed_locked')
              AND (post_key = ? OR post_key = '' OR status IN ('locked_never', 'reviewed_locked'))
            ORDER BY CASE status
                WHEN 'locked_never' THEN 0
                WHEN 'sending' THEN 1
                WHEN 'unconfirmed_locked' THEN 2
                ELSE 3
            END, updated_ts DESC
            LIMIT 1
            """,
            (aid, act_norm, pkey),
        ).fetchone()
        if row_n:
            return True, f"Permanent lock ({row_n['status']}): {row_n['reason']}", int(row_n["id"])
        # Cross-channel safety: block nudge if direct_dm has an in-flight or unconfirmed_locked/locked_never row
        dm_lock = conn.execute(
            """
            SELECT id, status, reason FROM engagement_items
            WHERE asset_id = ?
              AND channel = 'direct_dm'
              AND actor_norm = ?
              AND status IN ('sending', 'unconfirmed_locked', 'locked_never', 'reviewed_locked')
            ORDER BY CASE status
                WHEN 'locked_never' THEN 0
                WHEN 'sending' THEN 1
                ELSE 2
            END, updated_ts DESC
            LIMIT 1
            """,
            (aid, act_norm),
        ).fetchone()
        if dm_lock:
            return (
                True,
                f"Cross-channel direct_dm lock active ({dm_lock['status']}): {dm_lock['reason']}",
                int(dm_lock["id"]),
            )

    # Special c2dm guard: no 'Send message' button on same post (or same inbound within 48h) prevents infinite loops
    if ch == "c2dm":
        skip_rows = conn.execute(
            """
            SELECT id, reason, post_key, inbound_hash, updated_ts FROM engagement_items
            WHERE asset_id = ?
              AND channel = 'c2dm'
              AND actor_norm = ?
              AND status = 'skipped'
              AND (post_key = ? OR (? != '' AND inbound_hash = ? AND updated_ts >= ?))
            ORDER BY updated_ts DESC
            LIMIT 5
            """,
            (aid, act_norm, pkey, ihash, ihash, now - CANONICAL_DEDUPE_WINDOW_SEC),
        ).fetchall()
        for sr in skip_rows:
            if "no 'send message'" in str(sr["reason"] or "").lower():
                return True, "Previously skipped: no Send message button on post", int(sr["id"])

    return False, "", 0


def is_permanently_blocked(
    asset_id: str,
    channel: str,
    actor_name: str,
    *,
    post_key: str = "",
    inbound_text: str = "",
    db_path: Path | None = None,
) -> tuple[bool, str]:
    """Return (blocked, reason) if actor/post/message is locked against sending."""
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            blocked, reason, _ = _check_blocked_conn(
                conn,
                asset_id,
                channel,
                actor_name,
                post_key=post_key,
                inbound_text=inbound_text,
            )
            return blocked, reason
        finally:
            conn.close()


is_already_replied_or_locked = is_permanently_blocked


def begin_send_intent(
    *,
    page_key: str,
    asset_id: str,
    channel: str,
    actor_name: str,
    post_title: str = "",
    post_key: str = "",
    inbound_text: str = "",
    draft_text: str = "",
    score: int = 0,
    tier: str = "",
    sweep_id: str = "",
    trigger: str = "auto",
    steps: list[dict[str, Any]] | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Atomically acquire a write-ahead 'sending' lock before performing any UI send."""
    ch = str(channel or "").strip().lower()
    aid = str(asset_id or "").strip()
    pk = _resolve_page_key(aid, page_key)
    actor = str(actor_name or "").strip()
    act_norm = normalize_actor(actor)
    ptitle = "" if ch == "direct_dm" else str(post_title or "").strip()
    pkey = "" if ch == "direct_dm" else normalize_post_key(post_key or ptitle)
    inb = str(inbound_text or "").strip()
    ihash = hash_inbound(inb)
    idem = make_idem_key(aid, ch, actor, post_key=pkey, inbound_text=inb)
    now = time.time()
    steps_json = json.dumps(normalize_steps(steps, default_ts=now), ensure_ascii=False)

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                blocked, block_reason, matched_id = _check_blocked_conn(
                    conn,
                    aid,
                    ch,
                    actor,
                    post_key=pkey,
                    inbound_text=inb,
                )
                if blocked:
                    att_id = f"att_{int(now * 1000)}_{uuid.uuid4().hex[:8]}"
                    conn.execute(
                        """
                        INSERT INTO engagement_attempts(
                            attempt_id, item_id, idem_key, page_key, asset_id,
                            channel, actor_name, post_title, sweep_id, trigger,
                            outcome, error_code, total_ms, steps_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'blocked_duplicate', 'DUPLICATE_LOCKED', 0, ?, ?)
                        """,
                        (
                            att_id,
                            matched_id,
                            idem,
                            pk,
                            aid,
                            ch,
                            actor,
                            ptitle,
                            str(sweep_id or ""),
                            str(trigger or "auto"),
                            steps_json,
                            now,
                        ),
                    )
                    return {
                        "allowed": False,
                        "reason": block_reason,
                        "item_id": matched_id,
                        "attempt_id": "",
                    }

                existing = _find_canonical_existing_conn(
                    conn,
                    aid,
                    ch,
                    act_norm,
                    idem_key=idem,
                    inbound_hash=ihash,
                    now=now,
                    post_key=pkey,
                )
                if existing is not None:
                    cur_status = str(existing["status"] or "").lower()
                    if not can_transition(cur_status, "sending") or _is_permanently_skipped_row(existing):
                        att_id = f"att_{int(now * 1000)}_{uuid.uuid4().hex[:8]}"
                        conn.execute(
                            """
                            INSERT INTO engagement_attempts(
                                attempt_id, item_id, idem_key, page_key, asset_id,
                                channel, actor_name, post_title, sweep_id, trigger,
                                outcome, error_code, total_ms, steps_json, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'blocked_duplicate', 'ILLEGAL_FSM_TRANSITION', 0, ?, ?)
                            """,
                            (
                                att_id,
                                int(existing["id"]),
                                str(existing["idem_key"]),
                                pk,
                                aid,
                                ch,
                                actor,
                                ptitle,
                                str(sweep_id or ""),
                                str(trigger or "auto"),
                                steps_json,
                                now,
                            ),
                        )
                        return {
                            "allowed": False,
                            "reason": f"FSM lock ({cur_status}): {existing['reason']}",
                            "item_id": int(existing["id"]),
                            "attempt_id": "",
                        }
                    item_id = int(existing["id"])
                    idem = str(existing["idem_key"])
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET page_key = ?,
                            asset_id = ?,
                            actor_name = ?,
                            actor_norm = ?,
                            post_key = CASE
                                WHEN ? LIKE 'post:%' THEN ?
                                WHEN post_key = '' AND ? != '' THEN ?
                                ELSE post_key
                            END,
                            post_title = CASE WHEN ? != '' THEN ? ELSE post_title END,
                            inbound_text = CASE WHEN ? != '' THEN ? ELSE inbound_text END,
                            inbound_hash = CASE WHEN ? != '' THEN ? ELSE inbound_hash END,
                            draft_text = ?,
                            score = CASE WHEN ? > 0 THEN ? ELSE score END,
                            tier = CASE WHEN ? != '' THEN ? ELSE tier END,
                            status = 'sending',
                            reason = 'Send intent locked',
                            attempt_count = attempt_count + 1,
                            locked_by = '',
                            last_attempt_ts = ?,
                            updated_ts = ?
                        WHERE id = ?
                        """,
                        (
                            pk,
                            aid,
                            actor,
                            act_norm,
                            pkey,
                            pkey,
                            pkey,
                            pkey,
                            ptitle,
                            ptitle,
                            inb,
                            inb,
                            ihash,
                            ihash,
                            str(draft_text or ""),
                            int(score or 0),
                            int(score or 0),
                            str(tier or ""),
                            str(tier or ""),
                            now,
                            now,
                            item_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO engagement_items(
                            idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                            post_key, post_title, inbound_text, inbound_hash,
                            outbound_text, draft_text, score, tier, status, reason,
                            attempt_count, locked_by, first_seen_ts, last_attempt_ts,
                            replied_ts, updated_ts
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, 'sending',
                                  'Send intent locked', 1, '', ?, ?, 0, ?)
                        """,
                        (
                            idem,
                            pk,
                            aid,
                            ch,
                            actor,
                            act_norm,
                            pkey,
                            ptitle,
                            inb,
                            ihash,
                            str(draft_text or ""),
                            int(score or 0),
                            str(tier or ""),
                            now,
                            now,
                            now,
                        ),
                    )
                    item_row = conn.execute(
                        "SELECT id FROM engagement_items WHERE idem_key = ?",
                        (idem,),
                    ).fetchone()
                    item_id = int(item_row["id"])
                attempt_id = f"att_{int(now * 1000)}_{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    INSERT INTO engagement_attempts(
                        attempt_id, item_id, idem_key, page_key, asset_id,
                        channel, actor_name, post_title, sweep_id, trigger,
                        outcome, error_code, total_ms, steps_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sending', '', 0, ?, ?)
                    """,
                    (
                        attempt_id,
                        item_id,
                        idem,
                        pk,
                        aid,
                        ch,
                        actor,
                        ptitle,
                        str(sweep_id or ""),
                        str(trigger or "auto"),
                        steps_json,
                        now,
                    ),
                )
            return {
                "allowed": True,
                "reason": "OK",
                "item_id": item_id,
                "attempt_id": attempt_id,
                "idem_key": idem,
            }
        finally:
            conn.close()


def finalize_send_confirmed(
    item_id: int,
    attempt_id: str,
    *,
    outbound_text: str,
    steps: list[dict[str, Any]] | None = None,
    total_ms: float = 0.0,
    db_path: Path | None = None,
) -> None:
    """Mark an in-flight send as confirmed delivered ('replied') and close DM ghost drafts."""
    now = time.time()
    norm_steps = normalize_steps(steps, default_ts=now) if steps is not None else None
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                row = conn.execute(
                    "SELECT id, asset_id, channel, actor_norm, status FROM engagement_items WHERE id = ?",
                    (int(item_id),),
                ).fetchone()
                if row is not None and not can_transition(str(row["status"] or ""), "replied"):
                    raise ValueError(
                        f"Illegal FSM transition {row['status']!r} -> 'replied' for item {item_id}"
                    )
                conn.execute(
                    """
                    UPDATE engagement_items
                    SET status = 'replied',
                        outbound_text = ?,
                        replied_ts = ?,
                        reason = 'Confirmed delivered',
                        locked_by = '',
                        updated_ts = ?
                    WHERE id = ?
                    """,
                    (str(outbound_text or ""), now, now, int(item_id)),
                )
                # v3.2.2 Invariant 1: Auto-resolve sibling ghost waiting/draft DM rows for same buyer within 24h
                if row is not None and str(row["channel"] or "").lower() == "direct_dm":
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = 'skipped',
                            reason = 'Superseded by confirmed DM reply',
                            updated_ts = ?
                        WHERE id != ?
                          AND asset_id = ?
                          AND channel = 'direct_dm'
                          AND actor_norm = ?
                          AND status IN ('waiting', 'failed_before_send')
                          AND updated_ts >= ?
                        """,
                        (
                            now,
                            int(item_id),
                            str(row["asset_id"] or ""),
                            str(row["actor_norm"] or ""),
                            now - DM_GHOST_SUPERSEDE_WINDOW_SEC,
                        ),
                    )
                if norm_steps is not None:
                    conn.execute(
                        """
                        UPDATE engagement_attempts
                        SET outcome = 'replied',
                            error_code = '',
                            total_ms = ?,
                            steps_json = ?
                        WHERE attempt_id = ?
                        """,
                        (float(total_ms or 0.0), json.dumps(norm_steps, ensure_ascii=False), str(attempt_id)),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE engagement_attempts
                        SET outcome = 'replied',
                            error_code = '',
                            total_ms = ?
                        WHERE attempt_id = ?
                        """,
                        (float(total_ms or 0.0), str(attempt_id)),
                    )
                _maybe_prune_attempts(conn)
        finally:
            conn.close()


def finalize_send_unconfirmed_locked(
    item_id: int,
    attempt_id: str,
    *,
    outbound_text: str = "",
    reason: str = "Post-send verification inconclusive — locked against duplicate retry",
    steps: list[dict[str, Any]] | None = None,
    total_ms: float = 0.0,
    db_path: Path | None = None,
) -> None:
    """Fail closed when send may have landed on Meta UI without verification."""
    now = time.time()
    out_txt = str(outbound_text or "")
    rsn = str(reason or "Post-send verification inconclusive — locked against duplicate retry")
    norm_steps = normalize_steps(steps, default_ts=now) if steps is not None else None
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                row = conn.execute(
                    "SELECT status FROM engagement_items WHERE id = ?",
                    (int(item_id),),
                ).fetchone()
                if row is not None and str(row["status"] or "").lower() in ("replied", "locked_never"):
                    # Never downgrade an already-confirmed or permanently-locked item
                    pass
                else:
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = 'unconfirmed_locked',
                            locked_by = 'system',
                            outbound_text = CASE WHEN ? != '' THEN ? ELSE outbound_text END,
                            reason = ?,
                            updated_ts = ?
                        WHERE id = ?
                        """,
                        (out_txt, out_txt, rsn, now, int(item_id)),
                    )
                if norm_steps is not None:
                    conn.execute(
                        """
                        UPDATE engagement_attempts
                        SET outcome = 'unconfirmed_locked',
                            error_code = 'UNCONFIRMED_SEND',
                            total_ms = ?,
                            steps_json = ?
                        WHERE attempt_id = ?
                        """,
                        (float(total_ms or 0.0), json.dumps(norm_steps, ensure_ascii=False), str(attempt_id)),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE engagement_attempts
                        SET outcome = 'unconfirmed_locked',
                            error_code = 'UNCONFIRMED_SEND',
                            total_ms = ?
                        WHERE attempt_id = ?
                        """,
                        (float(total_ms or 0.0), str(attempt_id)),
                    )
                _maybe_prune_attempts(conn)
        finally:
            conn.close()


def abort_before_submit(
    item_id: int,
    attempt_id: str,
    *,
    reason: str,
    mark_skipped: bool = False,
    steps: list[dict[str, Any]] | None = None,
    total_ms: float = 0.0,
    db_path: Path | None = None,
) -> None:
    """Release an intent lock ONLY when aborted cleanly before clicking Send."""
    now = time.time()
    new_status = "skipped" if mark_skipped else "failed_before_send"
    err_code = "SKIPPED" if mark_skipped else "ABORTED_BEFORE_SUBMIT"
    norm_steps = normalize_steps(steps, default_ts=now) if steps is not None else None
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                row = conn.execute(
                    "SELECT status FROM engagement_items WHERE id = ?",
                    (int(item_id),),
                ).fetchone()
                if row is not None and not can_transition(str(row["status"] or ""), new_status):
                    raise ValueError(
                        f"Illegal FSM transition {row['status']!r} -> {new_status!r} for item {item_id}"
                    )
                conn.execute(
                    """
                    UPDATE engagement_items
                    SET status = ?,
                        reason = ?,
                        locked_by = '',
                        updated_ts = ?
                    WHERE id = ?
                    """,
                    (new_status, str(reason or ""), now, int(item_id)),
                )
                if norm_steps is not None:
                    conn.execute(
                        """
                        UPDATE engagement_attempts
                        SET outcome = ?,
                            error_code = ?,
                            total_ms = ?,
                            steps_json = ?
                        WHERE attempt_id = ?
                        """,
                        (new_status, err_code, float(total_ms or 0.0), json.dumps(norm_steps, ensure_ascii=False), str(attempt_id)),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE engagement_attempts
                        SET outcome = ?,
                            error_code = ?,
                            total_ms = ?
                        WHERE attempt_id = ?
                        """,
                        (new_status, err_code, float(total_ms or 0.0), str(attempt_id)),
                    )
                _maybe_prune_attempts(conn)
        finally:
            conn.close()


def record_attempt_only(
    *,
    page_key: str,
    asset_id: str,
    channel: str,
    actor_name: str,
    post_title: str = "",
    post_key: str = "",
    inbound_text: str = "",
    score: int = 0,
    tier: str = "",
    outcome: str = "skipped",
    reason: str = "",
    sweep_id: str = "",
    trigger: str = "auto",
    steps: list[dict[str, Any]] | None = None,
    total_ms: float = 0.0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist skipped/deferred/evaluated attempts so Agent Effort Log shows full telemetry."""
    ch = str(channel or "").strip().lower()
    aid = str(asset_id or "").strip()
    pk = _resolve_page_key(aid, page_key)
    actor = str(actor_name or "").strip()
    act_norm = normalize_actor(actor)
    ptitle = "" if ch == "direct_dm" else str(post_title or "").strip()
    pkey = "" if ch == "direct_dm" else normalize_post_key(post_key or ptitle)
    inb = str(inbound_text or "").strip()
    ihash = hash_inbound(inb)
    idem = make_idem_key(aid, ch, actor, post_key=pkey, inbound_text=inb)
    out = str(outcome or "skipped").strip().lower()
    rsn = str(reason or "")
    now = time.time()

    if out == "skipped":
        target_status = "skipped"
    elif out in ("failed", "failed_before_send", "error"):
        target_status = "failed_before_send"
    else:
        target_status = "waiting"

    err_code = "" if out in ("replied", "waiting") else out.upper()[:40]
    steps_json = json.dumps(normalize_steps(steps, default_ts=now), ensure_ascii=False)

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                existing = _find_canonical_existing_conn(
                    conn,
                    aid,
                    ch,
                    act_norm,
                    idem_key=idem,
                    inbound_hash=ihash,
                    now=now,
                    post_key=pkey,
                )
                if existing is not None:
                    item_id = int(existing["id"])
                    idem = str(existing["idem_key"])
                    cur_status = str(existing["status"] or "").lower()
                    keep_status = (
                        cur_status in PERMANENT_LOCK_STATUSES
                        or _is_permanently_skipped_row(existing)
                    )
                    next_status = cur_status if keep_status else target_status
                    next_reason = (
                        str(existing["reason"] or "")
                        if keep_status
                        else (rsn if rsn else str(existing["reason"] or ""))
                    )
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET page_key = ?,
                            asset_id = ?,
                            actor_name = ?,
                            actor_norm = ?,
                            post_key = CASE
                                WHEN ? LIKE 'post:%' THEN ?
                                WHEN post_key = '' AND ? != '' THEN ?
                                ELSE post_key
                            END,
                            post_title = CASE WHEN ? != '' THEN ? ELSE post_title END,
                            inbound_text = CASE WHEN ? != '' THEN ? ELSE inbound_text END,
                            inbound_hash = CASE WHEN ? != '' THEN ? ELSE inbound_hash END,
                            score = CASE WHEN ? > 0 THEN ? ELSE score END,
                            tier = CASE WHEN ? != '' THEN ? ELSE tier END,
                            status = ?,
                            reason = ?,
                            attempt_count = attempt_count + 1,
                            last_attempt_ts = ?,
                            updated_ts = ?
                        WHERE id = ?
                        """,
                        (
                            pk,
                            aid,
                            actor,
                            act_norm,
                            pkey,
                            pkey,
                            pkey,
                            pkey,
                            ptitle,
                            ptitle,
                            inb,
                            inb,
                            ihash,
                            ihash,
                            int(score or 0),
                            int(score or 0),
                            str(tier or ""),
                            str(tier or ""),
                            next_status,
                            next_reason,
                            now,
                            now,
                            item_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO engagement_items(
                            idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                            post_key, post_title, inbound_text, inbound_hash,
                            outbound_text, draft_text, score, tier, status, reason,
                            attempt_count, locked_by, first_seen_ts, last_attempt_ts,
                            replied_ts, updated_ts
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?, ?, ?, 1, '', ?, ?, 0, ?)
                        """,
                        (
                            idem,
                            pk,
                            aid,
                            ch,
                            actor,
                            act_norm,
                            pkey,
                            ptitle,
                            inb,
                            ihash,
                            int(score or 0),
                            str(tier or ""),
                            target_status,
                            rsn,
                            now,
                            now,
                            now,
                        ),
                    )
                    item_row = conn.execute(
                        "SELECT id FROM engagement_items WHERE idem_key = ?",
                        (idem,),
                    ).fetchone()
                    item_id = int(item_row["id"])
                attempt_id = f"att_{int(now * 1000)}_{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    INSERT INTO engagement_attempts(
                        attempt_id, item_id, idem_key, page_key, asset_id,
                        channel, actor_name, post_title, sweep_id, trigger,
                        outcome, error_code, total_ms, steps_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        attempt_id,
                        item_id,
                        idem,
                        pk,
                        aid,
                        ch,
                        actor,
                        ptitle,
                        str(sweep_id or ""),
                        str(trigger or "auto"),
                        out,
                        err_code,
                        float(total_ms or 0.0),
                        steps_json,
                        now,
                    ),
                )
                _maybe_prune_attempts(conn)
            return {
                "ok": True,
                "item_id": item_id,
                "attempt_id": attempt_id,
                "idem_key": idem,
                "outcome": out,
            }
        finally:
            conn.close()


def record_scan_items(
    page_key: str,
    asset_id: str,
    channel: str,
    items: list[dict[str, Any]],
    *,
    post_title: str = "",
    post_key: str = "",
    db_path: Path | None = None,
) -> int:
    """Upsert scanned items as 'waiting'/'skipped' without EVER downgrading locked statuses or duplicating shifted-post rows."""
    if not items:
        return 0
    ch = str(channel or "").strip().lower()
    aid = str(asset_id or "").strip()
    pk = _resolve_page_key(aid, page_key)
    now = time.time()
    processed = 0

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    actor = str(
                        it.get("actor_name")
                        or it.get("buyer_name")
                        or it.get("name")
                        or it.get("author")
                        or ""
                    ).strip()
                    if not actor:
                        continue
                    act_norm = normalize_actor(actor)
                    item_post = "" if ch == "direct_dm" else str(it.get("post_title") or post_title or "").strip()
                    raw_pkey = "" if ch == "direct_dm" else str(it.get("post_key") or post_key or item_post or "").strip()
                    pkey = "" if ch == "direct_dm" else normalize_post_key(raw_pkey)
                    inb = str(
                        it.get("inbound_text")
                        or it.get("text")
                        or it.get("comment")
                        or it.get("message")
                        or it.get("last_message")
                        or it.get("snippet")
                        or ""
                    ).strip()
                    ihash = hash_inbound(inb)
                    idem = make_idem_key(aid, ch, actor, post_key=pkey, inbound_text=inb)
                    needs_reply = bool(it.get("needs_reply", True))
                    target_status = "waiting" if needs_reply else "skipped"
                    rsn = str(it.get("reason") or ("" if needs_reply else "Already answered / no reply needed"))
                    score = int(it.get("score") or 0)
                    tier = str(it.get("tier") or "")
                    draft = str(it.get("draft_text") or "")

                    existing = _find_canonical_existing_conn(
                        conn,
                        aid,
                        ch,
                        act_norm,
                        idem_key=idem,
                        inbound_hash=ihash,
                        now=now,
                    )
                    if existing is not None:
                        cur_status = str(existing["status"] or "").lower()
                        keep_status = (
                            cur_status in PERMANENT_LOCK_STATUSES
                            or _is_permanently_skipped_row(existing)
                        )
                        next_status = cur_status if keep_status else target_status
                        next_reason = (
                            str(existing["reason"] or "")
                            if keep_status
                            else (rsn if rsn else str(existing["reason"] or ""))
                        )
                        conn.execute(
                            """
                            UPDATE engagement_items
                            SET page_key = ?,
                                asset_id = ?,
                                actor_name = ?,
                                actor_norm = ?,
                                post_key = CASE
                                    WHEN ? LIKE 'post:%' THEN ?
                                    WHEN post_key = '' AND ? != '' THEN ?
                                    ELSE post_key
                                END,
                                post_title = CASE
                                    WHEN post_title = '' AND ? != '' THEN ?
                                    ELSE post_title
                                END,
                                inbound_text = CASE WHEN ? != '' THEN ? ELSE inbound_text END,
                                inbound_hash = CASE WHEN ? != '' THEN ? ELSE inbound_hash END,
                                draft_text = CASE WHEN ? != '' THEN ? ELSE draft_text END,
                                score = CASE WHEN ? > 0 THEN ? ELSE score END,
                                tier = CASE WHEN ? != '' THEN ? ELSE tier END,
                                status = ?,
                                reason = ?,
                                updated_ts = ?
                            WHERE id = ?
                            """,
                            (
                                pk,
                                aid,
                                actor,
                                act_norm,
                                pkey,
                                pkey,
                                pkey,
                                pkey,
                                item_post,
                                item_post,
                                inb,
                                inb,
                                ihash,
                                ihash,
                                draft,
                                draft,
                                score,
                                score,
                                tier,
                                tier,
                                next_status,
                                next_reason,
                                now,
                                int(existing["id"]),
                            ),
                        )
                        processed += 1
                        continue

                    conn.execute(
                        """
                        INSERT INTO engagement_items(
                            idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                            post_key, post_title, inbound_text, inbound_hash,
                            outbound_text, draft_text, score, tier, status, reason,
                            attempt_count, locked_by, first_seen_ts, last_attempt_ts,
                            replied_ts, updated_ts
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, 0, '', ?, 0, 0, ?)
                        """,
                        (
                            idem,
                            pk,
                            aid,
                            ch,
                            actor,
                            act_norm,
                            pkey,
                            item_post,
                            inb,
                            ihash,
                            draft,
                            score,
                            tier,
                            target_status,
                            rsn,
                            now,
                            now,
                        ),
                    )
                    processed += 1
            return processed
        finally:
            conn.close()


def reconcile_duplicate_rows(db_path: Path | None = None) -> dict[str, int]:
    """Idempotently collapse duplicate (asset, channel, actor, inbound_hash) groups and DM ghost drafts."""
    now = time.time()
    groups_collapsed = 0
    rows_removed = 0
    attempts_repointed = 0
    dm_ghosts_resolved = 0

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                dup_groups = conn.execute(
                    """
                    SELECT asset_id, channel, actor_norm, inbound_hash, COUNT(*) AS cnt
                    FROM engagement_items
                    WHERE inbound_hash != ''
                    GROUP BY asset_id, channel, actor_norm, inbound_hash
                    HAVING cnt > 1
                    """
                ).fetchall()

                for grp in dup_groups:
                    rows = conn.execute(
                        """
                        SELECT * FROM engagement_items
                        WHERE asset_id = ?
                          AND channel = ?
                          AND actor_norm = ?
                          AND inbound_hash = ?
                        ORDER BY id ASC
                        """,
                        (grp["asset_id"], grp["channel"], grp["actor_norm"], grp["inbound_hash"]),
                    ).fetchall()
                    if len(rows) <= 1:
                        continue
                    winner = min(
                        rows,
                        key=lambda r: (
                            _STATUS_PRECEDENCE.get(str(r["status"] or "").lower(), 9),
                            0 if str(r["post_key"] or "").startswith("post:") else (1 if str(r["post_key"] or "") else 2),
                            -int(r["attempt_count"] or 0),
                            int(r["id"]),
                        ),
                    )
                    winner_id = int(winner["id"])
                    best_pkey = str(winner["post_key"] or "")
                    best_ptitle = str(winner["post_title"] or "")
                    best_out = str(winner["outbound_text"] or "")
                    best_draft = str(winner["draft_text"] or "")
                    best_score = int(winner["score"] or 0)
                    best_tier = str(winner["tier"] or "")
                    total_attempts = int(winner["attempt_count"] or 0)
                    earliest_seen = float(winner["first_seen_ts"] or now)
                    latest_att = float(winner["last_attempt_ts"] or 0.0)
                    loser_ids: list[int] = []

                    for r in rows:
                        rid = int(r["id"])
                        if rid == winner_id:
                            continue
                        loser_ids.append(rid)
                        rpkey = str(r["post_key"] or "")
                        if rpkey.startswith("post:") and not best_pkey.startswith("post:"):
                            best_pkey = rpkey
                        elif not best_pkey and rpkey:
                            best_pkey = rpkey
                        if not best_ptitle and str(r["post_title"] or ""):
                            best_ptitle = str(r["post_title"] or "")
                        if not best_out and str(r["outbound_text"] or ""):
                            best_out = str(r["outbound_text"] or "")
                        if not best_draft and str(r["draft_text"] or ""):
                            best_draft = str(r["draft_text"] or "")
                        if int(r["score"] or 0) > best_score:
                            best_score = int(r["score"] or 0)
                        if not best_tier and str(r["tier"] or ""):
                            best_tier = str(r["tier"] or "")
                        total_attempts += int(r["attempt_count"] or 0)
                        if float(r["first_seen_ts"] or now) < earliest_seen:
                            earliest_seen = float(r["first_seen_ts"] or now)
                        if float(r["last_attempt_ts"] or 0.0) > latest_att:
                            latest_att = float(r["last_attempt_ts"] or 0.0)

                    if not loser_ids:
                        continue
                    ph = ",".join("?" for _ in loser_ids)
                    cur_att = conn.execute(
                        f"UPDATE engagement_attempts SET item_id = ?, idem_key = ? WHERE item_id IN ({ph})",
                        [winner_id, str(winner["idem_key"]), *loser_ids],
                    )
                    attempts_repointed += int(cur_att.rowcount or 0)
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET post_key = ?,
                            post_title = ?,
                            outbound_text = ?,
                            draft_text = ?,
                            score = ?,
                            tier = ?,
                            attempt_count = ?,
                            first_seen_ts = ?,
                            last_attempt_ts = ?,
                            updated_ts = MAX(updated_ts, ?)
                        WHERE id = ?
                        """,
                        (
                            best_pkey,
                            best_ptitle,
                            best_out,
                            best_draft,
                            best_score,
                            best_tier,
                            total_attempts,
                            earliest_seen,
                            latest_att,
                            now,
                            winner_id,
                        ),
                    )
                    cur_del = conn.execute(
                        f"DELETE FROM engagement_items WHERE id IN ({ph})",
                        loser_ids,
                    )
                    rows_removed += int(cur_del.rowcount or 0)
                    groups_collapsed += 1

                # Resolve sibling ghost waiting/failed direct_dm rows superseded by a confirmed reply within 24h
                replied_dms = conn.execute(
                    """
                    SELECT id, asset_id, actor_norm, COALESCE(NULLIF(replied_ts, 0), updated_ts) AS rts
                    FROM engagement_items
                    WHERE channel = 'direct_dm' AND status = 'replied'
                    """
                ).fetchall()
                for dm in replied_dms:
                    rts = float(dm["rts"] or now)
                    cur_g = conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = 'skipped',
                            reason = 'Superseded by confirmed DM reply',
                            updated_ts = ?
                        WHERE id != ?
                          AND asset_id = ?
                          AND channel = 'direct_dm'
                          AND actor_norm = ?
                          AND status IN ('waiting', 'failed_before_send')
                          AND ABS(updated_ts - ?) <= ?
                        """,
                        (
                            now,
                            int(dm["id"]),
                            str(dm["asset_id"] or ""),
                            str(dm["actor_norm"] or ""),
                            rts,
                            DM_GHOST_SUPERSEDE_WINDOW_SEC,
                        ),
                    )
                    dm_ghosts_resolved += int(cur_g.rowcount or 0)

            return {
                "groups_collapsed": groups_collapsed,
                "rows_removed": rows_removed,
                "attempts_repointed": attempts_repointed,
                "dm_ghosts_resolved": dm_ghosts_resolved,
            }
        finally:
            conn.close()


def get_waiting_hot_counts(
    block: str = "comments",
    *,
    min_score: int = 75,
    db_path: Path | None = None,
) -> dict[str, int]:
    """Return {page_key: waiting_hot_count} for weighted deficit scheduling."""
    b = str(block or "comments").strip().lower()
    channels = ("direct_dm",) if b in ("dm", "direct_dm", "block3") else ("public_comment", "c2dm")
    ph = ",".join("?" for _ in channels)
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            rows = conn.execute(
                f"""
                SELECT page_key, COUNT(*) AS cnt
                FROM engagement_items
                WHERE channel IN ({ph})
                  AND status IN ('waiting', 'failed_before_send')
                  AND (score >= ? OR tier = 'hot')
                GROUP BY page_key
                """,
                [*channels, int(min_score or 0)],
            ).fetchall()
            return {str(r["page_key"] or "").lower(): int(r["cnt"] or 0) for r in rows if r["page_key"]}
        except Exception:
            return {}
        finally:
            conn.close()


def sweep_stale_sending_on_boot(
    max_age_sec: float = 0.0,
    db_path: Path | None = None,
) -> int:
    """Convert any stale 'sending' rows into fail-closed 'unconfirmed_locked'."""
    now = time.time()
    age = float(max_age_sec)
    rsn = "Interrupted mid-send before confirmation — locked fail-closed"
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                if age <= 0.0:
                    stale_rows = conn.execute(
                        "SELECT id FROM engagement_items WHERE status = 'sending'"
                    ).fetchall()
                else:
                    cutoff = now - age
                    stale_rows = conn.execute(
                        """
                        SELECT id FROM engagement_items
                        WHERE status = 'sending'
                          AND COALESCE(NULLIF(last_attempt_ts, 0), updated_ts) <= ?
                        """,
                        (cutoff,),
                    ).fetchall()
                if not stale_rows:
                    return 0
                stale_ids = [int(r["id"]) for r in stale_rows]
                placeholders = ",".join("?" for _ in stale_ids)
                conn.execute(
                    f"""
                    UPDATE engagement_items
                    SET status = 'unconfirmed_locked',
                        locked_by = 'system',
                        reason = ?,
                        updated_ts = ?
                    WHERE id IN ({placeholders})
                    """,
                    [rsn, now, *stale_ids],
                )
                conn.execute(
                    f"""
                    UPDATE engagement_attempts
                    SET outcome = 'unconfirmed_locked',
                        error_code = 'STALE_SENDING_BOOT_SWEEP'
                    WHERE item_id IN ({placeholders})
                      AND outcome = 'sending'
                    """,
                    stale_ids,
                )
                return len(stale_ids)
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Operator review actions & telemetry queries
# ---------------------------------------------------------------------------

def acknowledge_locked_items(
    item_ids: list[int] | None = None,
    *,
    note: str = "Human reviewed — permanently closed against auto-retry",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Acknowledge unconfirmed_locked items -> permanent 'reviewed_locked' (clears Block 10 alert, keeps P(dup)=0%)."""
    clean_note = str(note or "Human reviewed — permanently closed against auto-retry").strip()
    tag = f"[HUMAN_REVIEWED] {clean_note}".strip()
    now = time.time()

    clean_ids: list[int] | None = None
    if item_ids is not None:
        clean_ids = [int(x) for x in item_ids if x is not None]
        if not clean_ids:
            return {
                "ok": True,
                "acknowledged": 0,
                "item_ids": [],
                "status": "reviewed_locked",
                "remaining_unconfirmed_locked": 0,
            }

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                if clean_ids is None:
                    rows = conn.execute(
                        "SELECT * FROM engagement_items WHERE status = 'unconfirmed_locked' ORDER BY id ASC"
                    ).fetchall()
                else:
                    placeholders = ",".join("?" for _ in clean_ids)
                    rows = conn.execute(
                        f"SELECT * FROM engagement_items WHERE status = 'unconfirmed_locked' AND id IN ({placeholders}) ORDER BY id ASC",
                        clean_ids,
                    ).fetchall()

                updated_ids: list[int] = []
                for row in rows:
                    iid = int(row["id"])
                    prev_reason = str(row["reason"] or "").strip()
                    new_reason = tag if "[HUMAN_REVIEWED]" in prev_reason else (f"{prev_reason} | {tag}" if prev_reason else tag)
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = 'reviewed_locked',
                            locked_by = 'operator',
                            reason = ?,
                            updated_ts = ?
                        WHERE id = ? AND status = 'unconfirmed_locked'
                        """,
                        (new_reason, now, iid),
                    )
                    att_id = f"att_{int(now * 1000)}_{uuid.uuid4().hex[:8]}"
                    conn.execute(
                        """
                        INSERT INTO engagement_attempts(
                            attempt_id, item_id, idem_key, page_key, asset_id,
                            channel, actor_name, post_title, sweep_id, trigger,
                            outcome, error_code, total_ms, steps_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', 'operator', 'reviewed_locked', 'OP_ACK_LOCKED', 0, ?, ?)
                        """,
                        (
                            att_id,
                            iid,
                            row["idem_key"],
                            row["page_key"],
                            row["asset_id"],
                            row["channel"],
                            row["actor_name"],
                            row["post_title"],
                            json.dumps(
                                normalize_steps(
                                    [{"step": "operator:acknowledge_locked", "ok": True, "note": new_reason}],
                                    default_ts=now,
                                ),
                                ensure_ascii=False,
                            ),
                            now,
                        ),
                    )
                    updated_ids.append(iid)

                rem_row = conn.execute(
                    "SELECT COUNT(*) FROM engagement_items WHERE status = 'unconfirmed_locked'"
                ).fetchone()
                remaining = int(rem_row[0]) if rem_row else 0

            return {
                "ok": True,
                "acknowledged": len(updated_ids),
                "item_ids": updated_ids,
                "status": "reviewed_locked",
                "remaining_unconfirmed_locked": remaining,
            }
        finally:
            conn.close()


def operator_item_action(
    item_id: int,
    action: str,
    *,
    reason: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Perform an operator override ('lock_never', 'unlock', 'mark_confirmed', 'mark_sent', 'ignore_forever', 'skip') on an item."""
    act = (action or "").strip().lower()
    if act not in ("lock_never", "unlock", "mark_confirmed", "mark_sent", "ignore_forever", "skip"):
        return {"ok": False, "error": f"Unsupported action '{action}'"}

    now = time.time()
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                row = conn.execute(
                    "SELECT * FROM engagement_items WHERE id = ?",
                    (int(item_id),),
                ).fetchone()
                if row is None:
                    return {"ok": False, "error": f"Item {item_id} not found"}

                if act == "lock_never":
                    new_status = "locked_never"
                    locked_by = "operator"
                    new_reason = reason.strip() or "Locked permanently by operator"
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = ?, locked_by = ?, reason = ?, updated_ts = ?
                        WHERE id = ?
                        """,
                        (new_status, locked_by, new_reason, now, int(item_id)),
                    )
                elif act in ("ignore_forever", "skip"):
                    new_status = "skipped"
                    locked_by = "operator"
                    new_reason = reason.strip() or "Ignored permanently by operator"
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = ?, locked_by = ?, reason = ?, updated_ts = ?
                        WHERE id = ?
                        """,
                        (new_status, locked_by, new_reason, now, int(item_id)),
                    )
                elif act == "unlock":
                    new_status = "waiting"
                    locked_by = ""
                    new_reason = reason.strip() or "Unlocked by operator for retry"
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = ?, locked_by = ?, reason = ?, updated_ts = ?
                        WHERE id = ?
                        """,
                        (new_status, locked_by, new_reason, now, int(item_id)),
                    )
                else:  # mark_confirmed / mark_sent
                    new_status = "replied"
                    locked_by = "operator"
                    new_reason = reason.strip() or "Confirmed delivered by operator"
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET status = ?, locked_by = ?, reason = ?,
                            replied_ts = CASE WHEN replied_ts > 0 THEN replied_ts ELSE ? END,
                            updated_ts = ?
                        WHERE id = ?
                        """,
                        (new_status, locked_by, new_reason, now, now, int(item_id)),
                    )

                att_id = f"att_{int(now * 1000)}_{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    INSERT INTO engagement_attempts(
                        attempt_id, item_id, idem_key, page_key, asset_id,
                        channel, actor_name, post_title, sweep_id, trigger,
                        outcome, error_code, total_ms, steps_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', 'operator', ?, ?, 0, ?, ?)
                    """,
                    (
                        att_id,
                        int(row["id"]),
                        row["idem_key"],
                        row["page_key"],
                        row["asset_id"],
                        row["channel"],
                        row["actor_name"],
                        row["post_title"],
                        new_status,
                        f"OP_{act.upper()}",
                        json.dumps(
                            normalize_steps(
                                [{"step": f"operator:{act}", "ok": True, "note": new_reason}],
                                default_ts=now,
                            ),
                            ensure_ascii=False,
                        ),
                        now,
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM engagement_items WHERE id = ?",
                    (int(item_id),),
                ).fetchone()
            return {
                "ok": True,
                "action": act,
                "item": dict(updated) if updated else {},
            }
        finally:
            conn.close()


def _parse_attempt_row(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    try:
        raw_steps = json.loads(d.get("steps_json") or "[]")
        d["steps"] = normalize_steps(raw_steps, default_ts=float(d.get("created_at") or time.time()))
    except Exception:
        d["steps"] = []
    return d


def _build_filter_clauses(page_key: str, channel: str) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    pk = (page_key or "all").strip().lower()
    ch = (channel or "all").strip().lower()
    if pk and pk != "all":
        clauses.append("page_key = ?")
        params.append(pk)
    if ch and ch != "all":
        if ch == "comments":
            clauses.append("channel IN ('public_comment', 'c2dm')")
        else:
            clauses.append("channel = ?")
            params.append(ch)
    return clauses, params


def get_engagement_overview(
    *,
    page_key: str = "all",
    channel: str = "all",
    queue: str = "all",
    limit: int = 60,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Return per-account metrics, queue counts, filtered items, and Agent Effort Log."""
    pk_filter = (page_key or "all").strip().lower()
    ch_filter = (channel or "all").strip().lower()
    q_filter = (queue or "all").strip().lower()
    lim = max(1, min(500, int(limit or 60)))
    now = time.time()
    cutoff_24h = now - 86400.0

    pages = pages_registry.load_pages()
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            all_items = conn.execute(
                "SELECT page_key, asset_id, channel, status, replied_ts FROM engagement_items"
            ).fetchall()
            all_attempts_24h = conn.execute(
                "SELECT page_key, asset_id, total_ms, created_at FROM engagement_attempts WHERE created_at >= ?",
                (cutoff_24h,),
            ).fetchall()

            # Build per_account rollups for every configured page
            per_account: list[dict[str, Any]] = []
            for pg in pages:
                pg_key = str(pg.get("page_key") or "").strip().lower()
                pg_aid = str(pg.get("asset_id") or "").strip()

                def _matches_page(r_pk: Any, r_aid: Any) -> bool:
                    if str(r_pk or "").strip().lower() == pg_key:
                        return True
                    return bool(pg_aid and str(r_aid or "").strip() == pg_aid)

                pg_items = [r for r in all_items if _matches_page(r["page_key"], r["asset_id"])]
                waiting_dm = sum(
                    1 for r in pg_items if r["channel"] == "direct_dm" and r["status"] == "waiting"
                )
                waiting_comment = sum(
                    1
                    for r in pg_items
                    if r["channel"] in ("public_comment", "c2dm") and r["status"] == "waiting"
                )
                replied_dm_24h = sum(
                    1
                    for r in pg_items
                    if r["channel"] == "direct_dm"
                    and r["status"] == "replied"
                    and float(r["replied_ts"] or 0) >= cutoff_24h
                )
                replied_comment_24h = sum(
                    1
                    for r in pg_items
                    if r["channel"] == "public_comment"
                    and r["status"] == "replied"
                    and float(r["replied_ts"] or 0) >= cutoff_24h
                )
                replied_c2dm_24h = sum(
                    1
                    for r in pg_items
                    if r["channel"] == "c2dm"
                    and r["status"] == "replied"
                    and float(r["replied_ts"] or 0) >= cutoff_24h
                )
                replied_total = sum(1 for r in pg_items if r["status"] == "replied")
                skipped_count = sum(1 for r in pg_items if r["status"] == "skipped")
                locked_review_count = sum(
                    1
                    for r in pg_items
                    if r["status"] in ("unconfirmed_locked", "locked_never", "sending")
                )
                failed_count = sum(
                    1 for r in pg_items if r["status"] == "failed_before_send"
                )

                total_items = len(pg_items)
                response_rate_pct = (
                    round((replied_total * 100.0) / total_items, 1) if total_items > 0 else 0.0
                )
                c2dm_items = [r for r in pg_items if r["channel"] == "c2dm"]
                c2dm_replied = sum(1 for r in c2dm_items if r["status"] == "replied")
                c2dm_conv_pct = (
                    round((c2dm_replied * 100.0) / len(c2dm_items), 1)
                    if c2dm_items
                    else 0.0
                )

                pg_atts = [
                    r for r in all_attempts_24h if _matches_page(r["page_key"], r["asset_id"])
                ]
                lat_vals = [float(r["total_ms"]) for r in pg_atts if float(r["total_ms"] or 0) > 0]
                avg_latency_ms = (
                    round(sum(lat_vals) / len(lat_vals), 1) if lat_vals else 0.0
                )

                per_account.append(
                    {
                        "page_key": pg_key,
                        "page_name": str(pg.get("page_name") or pg_key),
                        "asset_id": pg_aid,
                        "enabled": bool(pg.get("enabled", False)),
                        "dm_paused": bool(pg.get("dm_paused", False)),
                        "comments_paused": bool(pg.get("comments_paused", False)),
                        "waiting_dm": waiting_dm,
                        "waiting_comment": waiting_comment,
                        "replied_dm_24h": replied_dm_24h,
                        "replied_comment_24h": replied_comment_24h,
                        "replied_c2dm_24h": replied_c2dm_24h,
                        "replied_total": replied_total,
                        "skipped_count": skipped_count,
                        "locked_review_count": locked_review_count,
                        "failed_count": failed_count,
                        "response_rate_pct": response_rate_pct,
                        "c2dm_conv_pct": c2dm_conv_pct,
                        "avg_latency_ms": avg_latency_ms,
                        "attempts_24h": len(pg_atts),
                    }
                )

            # Queue counts under active page_key & channel filter
            base_clauses, base_params = _build_filter_clauses(pk_filter, ch_filter)
            base_where = ("WHERE " + " AND ".join(base_clauses)) if base_clauses else ""

            status_rows = conn.execute(
                f"SELECT status, COUNT(*) AS cnt FROM engagement_items {base_where} GROUP BY status",
                base_params,
            ).fetchall()
            status_map = {str(r["status"]): int(r["cnt"]) for r in status_rows}
            effort_total = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM engagement_attempts {base_where}",
                    base_params,
                ).fetchone()[0]
            )
            counts = {
                "waiting": status_map.get("waiting", 0),
                "replied": status_map.get("replied", 0),
                "skipped": status_map.get("skipped", 0),
                "reviewed_locked": status_map.get("reviewed_locked", 0),
                "locked": (
                    status_map.get("unconfirmed_locked", 0)
                    + status_map.get("locked_never", 0)
                    + status_map.get("sending", 0)
                ),
                "failed": status_map.get("failed_before_send", 0),
                "effort_total": effort_total,
            }

            # Items list filtered by page_key, channel, AND queue
            item_clauses = list(base_clauses)
            item_params = list(base_params)
            if q_filter == "waiting":
                item_clauses.append("status = 'waiting'")
            elif q_filter == "replied":
                item_clauses.append("status = 'replied'")
            elif q_filter == "skipped":
                item_clauses.append("status = 'skipped'")
            elif q_filter == "locked":
                item_clauses.append("status IN ('unconfirmed_locked', 'locked_never', 'sending')")
            elif q_filter == "failed":
                item_clauses.append("status = 'failed_before_send'")
            item_where = ("WHERE " + " AND ".join(item_clauses)) if item_clauses else ""
            item_rows = conn.execute(
                f"SELECT * FROM engagement_items {item_where} ORDER BY updated_ts DESC, id DESC LIMIT ?",
                [*item_params, lim],
            ).fetchall()

            attempt_rows = conn.execute(
                f"SELECT * FROM engagement_attempts {base_where} ORDER BY created_at DESC LIMIT ?",
                [*base_params, lim],
            ).fetchall()

            return {
                "ok": True,
                "page_key": pk_filter,
                "channel": ch_filter,
                "queue": q_filter,
                "counts": counts,
                "per_account": per_account,
                "items": [_enrich_item_skip_info(dict(r)) for r in item_rows],
                "effort_log": [_parse_attempt_row(r) for r in attempt_rows],
            }
        finally:
            conn.close()


def explain_skip_reason(reason: str = "", status: str = "", channel: str = "") -> dict[str, str]:
    """Translate raw ledger skip/lock/abort reasons into clear human-friendly explanations (EN + Darija)."""
    raw = str(reason or "").strip()
    low = raw.lower()
    st = str(status or "").strip().lower()

    if "no 'send message'" in low or "no send message" in low:
        return {
            "code": "meta_privacy_no_send_btn",
            "badge": "🔒 Meta Privacy / No DM Button",
            "explanation": "Facebook did not show a 'Send message' button on this comment (either the user restricts DMs or Meta's 7-day C2DM window expired).",
            "explanation_ar": "فيسبوك ما عطاش زر 'Send message' على هاد الكومونطير (إما المستخدم ساد الميساجات أو فاتت 7 أيام ديال Meta).",
            "raw": raw,
        }
    if "already sent" in low or "already replied" in low or "24h dedup" in low or "duplicate" in low or "replied" in low and st == "skipped":
        return {
            "code": "anti_duplicate_guard",
            "badge": "🛡️ Anti-Duplicate Protection",
            "explanation": "Already answered on this thread/channel — skipped automatically so the bot never double-replies or spams the same buyer.",
            "explanation_ar": "ديجا تجاوب عليه فهاد الثريد/القناة — تـ skipـا أوتوماتيكياً باش البوت ما يعاودش يصيفط نفس الميساج جوج مرات.",
            "raw": raw,
        }
    if "our page" in low or "own reply" in low or "page already" in low or "last message is ours" in low or "self" in low:
        return {
            "code": "own_page_last_reply",
            "badge": "↩️ Waiting on Buyer",
            "explanation": "Our page already sent the last message in this conversation, so there is no new buyer question to reply to yet.",
            "explanation_ar": "الصفحة ديالنا هي اللي صيفطات آخر ميساج فهاد المحادثة — كنتسناو الكليان يرد عاد نجاوبوه.",
            "raw": raw,
        }
    if st == "reviewed_locked" or "[human_reviewed]" in low:
        return {
            "code": "reviewed_locked_closed",
            "badge": "✅ Human Reviewed Lock",
            "explanation": "Human-reviewed and permanently closed against auto-retry so duplicate sends remain blocked at 0%.",
            "explanation_ar": "تمت مراجعته يدوياً وإغلاقه نهائياً ضد إعادة الإرسال لمنع التكرار 100%.",
            "raw": raw,
        }
    if "interrupted" in low or "could not confirm" in low or "ambiguous" in low or st == "unconfirmed_locked":
        return {
            "code": "unconfirmed_fail_closed",
            "badge": "⏸️ Unconfirmed Send (Fail-Closed)",
            "explanation": "Facebook lagged right after tapping Send. Locked safely so the bot never risks sending a duplicate DM — check Meta once and tap Mark Sent or Unlock.",
            "explanation_ar": "فيسبوك تعطل مورا زر Send. البوت قفلو بـ أمان باش ما يدوبلش الميساج — شوف Meta مرة وحدة وكليكي Mark Sent أو Unlock.",
            "raw": raw,
        }
    if "placeholder only" in low or "did not receive text" in low or "paste" in low:
        return {
            "code": "paste_guard_aborted",
            "badge": "⚠️ Safe Abort Before Send",
            "explanation": "Text paste into Brave's reply box could not be verified, so the bot aborted cleanly before tapping Send (zero broken or empty messages sent).",
            "explanation_ar": "ما تأكدش البوت باللي النص تلصق مزيان فـ Brave، داكشي علاش وقف قبل ما يضغط Send باش ما يصيفطش ميساج خاوي.",
            "raw": raw,
        }
    if "sleep" in low or "circadian" in low:
        return {
            "code": "circadian_sleep",
            "badge": "🌙 US Night Sleep Window",
            "explanation": "Deferred during 01:00–07:00 EST anti-ban sleep hours; resumes automatically at 07:00 EST (13:00 Morocco).",
            "explanation_ar": "تأجل حيت داخلين فـ نافذة النوم المضاد للحظر (01:00–07:00 EST) وكيرجع أوتوماتيكياً مع 13:00 بتوقيت المغرب.",
            "raw": raw,
        }
    if "rate" in low or "cap" in low or "limit" in low or "quota" in low:
        return {
            "code": "rate_cap_guard",
            "badge": "⏱️ Anti-Ban Quota Cap",
            "explanation": "Hourly or daily safe sending cap reached for this account/SIM — queued safely for the next window.",
            "explanation_ar": "وصل للحد الآمن ديال الساعة/اليوم باش ما يكونش حظر — غيتصيفط فالنافذة الجاية.",
            "raw": raw,
        }
    if "paused" in low:
        return {
            "code": "page_paused",
            "badge": "⏸️ Account Paused",
            "explanation": "Auto-replies were paused for this account when this thread was scanned.",
            "explanation_ar": "الرد التلقائي كان موقف (Paused) لهاد الصفحة فاش داز الـ scan.",
            "raw": raw,
        }
    if "operator" in low or "ignore" in low or "lock_never" in low or st == "locked_never":
        return {
            "code": "operator_skipped",
            "badge": "✋ Skipped by Operator",
            "explanation": "Manually skipped or marked 'Ignore Forever' from the dashboard.",
            "explanation_ar": "تحيّد يدوياً من الداشبورد (Ignore / Skip).",
            "raw": raw,
        }
    if "low" in low or "casual" in low or "non-buy" in low or "spam" in low or "emoji" in low or "thanks" in low or "gracias" in low:
        return {
            "code": "low_buying_intent",
            "badge": "🎯 Low Buying Intent",
            "explanation": "Casual reaction, 'gracias', or non-buying comment — skipped to preserve hourly anti-ban quota for hot buyers asking about price/Amazon.",
            "explanation_ar": "تعليق عادي أو شكر بلا نية شراء واضحة — تـ skipـا باش نحافظو على الكوطا الآمنة للكليان اللي كيسولو على الثمن و Amazon.",
            "raw": raw,
        }
    if "buying/product intent" in low and st == "skipped":
        return {
            "code": "own_page_or_handled",
            "badge": "🛡️ Already Handled / Own Reply",
            "explanation": "Detected our own page reply or an already-handled buyer comment — skipped to prevent replying to ourselves or double-replying.",
            "explanation_ar": "هاد النص راه الرد ديال صفحتنا أو كومونطير ديجا تعالج — تـ skipـا باش ما نجاوبوش على راسنا.",
            "raw": raw,
        }
    if raw:
        return {
            "code": "other_reason",
            "badge": "ℹ️ Skipped Safely",
            "explanation": raw,
            "explanation_ar": f"السبب المسجّل: {raw}",
            "raw": raw,
        }
    return {
        "code": "no_reply_needed",
        "badge": "ℹ️ No Reply Needed",
        "explanation": "Skipped automatically during inbox triage (already handled or no active buyer question).",
        "explanation_ar": "تـ skipـا أوتوماتيكياً فـ الفرز حيت ما كاينش سؤال جديد من الكليان أو ديجا تجاوب عليه.",
        "raw": "",
    }


def _enrich_item_skip_info(item: dict[str, Any]) -> dict[str, Any]:
    st = str(item.get("status") or "").strip().lower()
    if st in ("skipped", "unconfirmed_locked", "locked_never", "failed_before_send") or (item.get("reason") and st != "replied"):
        item["skip_explanation"] = explain_skip_reason(
            str(item.get("reason") or ""),
            status=st,
            channel=str(item.get("channel") or ""),
        )
    return item


def get_item_traces(item_id: int, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return chronological attempt traces (newest first) for an engagement item."""
    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM engagement_attempts WHERE item_id = ? ORDER BY created_at DESC",
                (int(item_id),),
            ).fetchall()
            return [_parse_attempt_row(r) for r in rows]
        finally:
            conn.close()


def _meta_inbox_url(asset_id: str) -> str:
    aid = str(asset_id or "").strip()
    if aid:
        return f"https://business.facebook.com/latest/inbox/all?asset_id={aid}"
    return "https://business.facebook.com/latest/inbox/all"


def _load_buyer_flag_map(conn: sqlite3.Connection) -> dict[tuple[str, str], dict[str, Any]]:
    rows = conn.execute(
        "SELECT actor_norm, page_key, vip, blocked, note, updated_at FROM buyer_flags"
    ).fetchall()
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        out[(str(r["actor_norm"]), str(r["page_key"]))] = {
            "vip": bool(r["vip"]),
            "blocked": bool(r["blocked"]),
            "note": str(r["note"] or ""),
            "updated_at": float(r["updated_at"] or 0.0),
        }
    return out


def _resolve_flags_for_actor(
    flag_map: dict[tuple[str, str], dict[str, Any]],
    actor_norm: str,
    page_key: str = "",
) -> dict[str, Any]:
    pk = (page_key or "").strip().lower()
    specific = flag_map.get((actor_norm, pk)) if pk else None
    global_f = flag_map.get((actor_norm, "all"))
    if specific and global_f:
        return {
            "vip": bool(specific["vip"] or global_f["vip"]),
            "blocked": bool(specific["blocked"] or global_f["blocked"]),
            "note": specific["note"] or global_f["note"],
        }
    if specific:
        return {"vip": specific["vip"], "blocked": specific["blocked"], "note": specific["note"]}
    if global_f:
        return {"vip": global_f["vip"], "blocked": global_f["blocked"], "note": global_f["note"]}
    # Fallback: check any page flag for actor_norm
    for (a_norm, _), val in flag_map.items():
        if a_norm == actor_norm:
            return {"vip": val["vip"], "blocked": val["blocked"], "note": val["note"]}
    return {"vip": False, "blocked": False, "note": ""}


def search_engagement(
    q: str = "",
    page_key: str = "all",
    channel: str = "all",
    status: str = "all",
    post_title: str = "",
    limit: int = 80,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Case-insensitive substring search over engagement_items with buyer CRM flags and Meta inbox links."""
    q_clean = str(q or "").strip()
    pk_filter = (page_key or "all").strip().lower() or "all"
    ch_filter = (channel or "all").strip().lower() or "all"
    st_filter = (status or "all").strip().lower() or "all"
    pt_clean = str(post_title or "").strip()
    lim = max(1, min(500, int(limit or 80)))

    clauses: list[str] = []
    params: list[Any] = []
    if pk_filter != "all":
        clauses.append("LOWER(page_key) = ?")
        params.append(pk_filter)
    if ch_filter != "all":
        if ch_filter in ("dm", "direct_dm"):
            clauses.append("channel IN ('direct_dm', 'dm')")
        elif ch_filter == "comments":
            clauses.append("channel IN ('public_comment', 'c2dm', 'comment')")
        elif ch_filter == "locked":
            clauses.append("status IN ('unconfirmed_locked', 'locked_never', 'sending', 'failed_before_send')")
        elif ch_filter == "skipped":
            clauses.append("status = 'skipped'")
        else:
            clauses.append("channel = ?")
            params.append(ch_filter)
    if st_filter != "all":
        if st_filter == "locked":
            clauses.append("status IN ('unconfirmed_locked', 'locked_never', 'sending')")
        elif st_filter == "failed":
            clauses.append("status IN ('failed_before_send', 'failed')")
        else:
            clauses.append("status = ?")
            params.append(st_filter)
    if q_clean:
        like_q = f"%{q_clean.lower()}%"
        clauses.append(
            "(LOWER(actor_name) LIKE ? OR LOWER(inbound_text) LIKE ? OR LOWER(outbound_text) LIKE ? OR LOWER(post_title) LIKE ?)"
        )
        params.extend([like_q, like_q, like_q, like_q])
    if pt_clean:
        clauses.append("LOWER(post_title) LIKE ?")
        params.append(f"%{pt_clean.lower()}%")

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    page_assets = {
        str(pg.get("page_key") or "").strip().lower(): str(pg.get("asset_id") or "").strip()
        for pg in pages_registry.load_pages()
    }

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            flag_map = _load_buyer_flag_map(conn)
            rows = conn.execute(
                f"SELECT * FROM engagement_items {where_sql} ORDER BY updated_ts DESC, id DESC LIMIT ?",
                [*params, lim],
            ).fetchall()
            items: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                pk_row = str(d.get("page_key") or "").strip().lower()
                aid = str(d.get("asset_id") or page_assets.get(pk_row) or "").strip()
                fl = _resolve_flags_for_actor(flag_map, str(d.get("actor_norm") or ""), pk_row)
                d["vip"] = fl["vip"]
                d["blocked"] = fl["blocked"]
                d["buyer_note"] = fl["note"]
                d["meta_inbox_url"] = _meta_inbox_url(aid)
                _enrich_item_skip_info(d)
                items.append(d)
            return {
                "ok": True,
                "q": q_clean,
                "page_key": pk_filter,
                "channel": ch_filter,
                "status": st_filter,
                "post_title": pt_clean,
                "total": len(items),
                "items": items,
            }
        finally:
            conn.close()


def get_buyer_timeline(
    actor_name: str,
    page_key: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Return full cross-channel CRM timeline, anti-dup contacted_channels, flags, and commented videos."""
    a_norm = normalize_actor(actor_name)
    if not a_norm:
        return {"ok": False, "error": "actor_name is required"}
    pk_filter = (page_key or "").strip().lower()
    if pk_filter == "all":
        pk_filter = ""

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            flag_map = _load_buyer_flag_map(conn)
            if pk_filter:
                item_rows = conn.execute(
                    "SELECT * FROM engagement_items WHERE actor_norm = ? AND LOWER(page_key) = ? ORDER BY updated_ts DESC, id DESC",
                    (a_norm, pk_filter),
                ).fetchall()
            else:
                item_rows = conn.execute(
                    "SELECT * FROM engagement_items WHERE actor_norm = ? ORDER BY updated_ts DESC, id DESC",
                    (a_norm,),
                ).fetchall()
            items = [dict(r) for r in item_rows]
            item_ids = [int(it["id"]) for it in items]

            attempts: list[dict[str, Any]] = []
            if item_ids:
                placeholders = ",".join("?" for _ in item_ids)
                att_rows = conn.execute(
                    f"SELECT * FROM engagement_attempts WHERE item_id IN ({placeholders}) ORDER BY created_at DESC LIMIT 200",
                    item_ids,
                ).fetchall()
                attempts = [_parse_attempt_row(r) for r in att_rows]

            contacted_channels = {"dm": False, "c2dm": False, "public_comment": False}
            for it in items:
                ch = str(it.get("channel") or "").lower()
                st = str(it.get("status") or "").lower()
                if st == "replied" or float(it.get("replied_ts") or 0) > 0:
                    if ch in ("direct_dm", "dm"):
                        contacted_channels["dm"] = True
                    elif ch == "c2dm":
                        contacted_channels["c2dm"] = True
                    elif ch in ("public_comment", "comment"):
                        contacted_channels["public_comment"] = True
            for att in attempts:
                ch = str(att.get("channel") or "").lower()
                outc = str(att.get("outcome") or "").lower()
                if outc in ("replied", "replied_confirmed", "sent"):
                    if ch in ("direct_dm", "dm"):
                        contacted_channels["dm"] = True
                    elif ch == "c2dm":
                        contacted_channels["c2dm"] = True
                    elif ch in ("public_comment", "comment"):
                        contacted_channels["public_comment"] = True

            videos_commented: list[str] = []
            seen_videos: set[str] = set()
            for it in items:
                pt = str(it.get("post_title") or "").strip()
                if pt and pt not in seen_videos:
                    seen_videos.add(pt)
                    videos_commented.append(pt)

            flags = _resolve_flags_for_actor(flag_map, a_norm, pk_filter or "all")
            aid = ""
            for it in items:
                if str(it.get("asset_id") or "").strip():
                    aid = str(it["asset_id"]).strip()
                    break
            if not aid and pk_filter:
                aid = str(pages_registry.get_page(pk_filter).get("asset_id") or "").strip()

            return {
                "ok": True,
                "actor_name": (items[0]["actor_name"] if items else str(actor_name)),
                "actor_norm": a_norm,
                "page_key": pk_filter or "all",
                "items": items,
                "attempts": attempts,
                "contacted_channels": contacted_channels,
                "flags": flags,
                "videos_commented": videos_commented,
                "meta_inbox_url": _meta_inbox_url(aid),
            }
        finally:
            conn.close()


def set_buyer_flag(
    actor_name: str,
    page_key: str = "all",
    vip: bool | None = None,
    blocked: bool | None = None,
    note: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Set VIP / blocked / note CRM flags for a buyer actor."""
    a_norm = normalize_actor(actor_name)
    if not a_norm:
        return {"ok": False, "error": "actor_name is required"}
    pk = (page_key or "all").strip().lower() or "all"
    now = time.time()

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                existing = conn.execute(
                    "SELECT vip, blocked, note FROM buyer_flags WHERE actor_norm = ? AND page_key = ?",
                    (a_norm, pk),
                ).fetchone()
                cur_vip = bool(existing["vip"]) if existing else False
                cur_blk = bool(existing["blocked"]) if existing else False
                cur_note = str(existing["note"] or "") if existing else ""

                new_vip = cur_vip if vip is None else bool(vip)
                new_blk = cur_blk if blocked is None else bool(blocked)
                new_note = cur_note if note is None else str(note).strip()[:500]

                conn.execute(
                    """
                    INSERT INTO buyer_flags (actor_norm, page_key, vip, blocked, note, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(actor_norm, page_key) DO UPDATE SET
                        vip = excluded.vip,
                        blocked = excluded.blocked,
                        note = excluded.note,
                        updated_at = excluded.updated_at
                    """,
                    (a_norm, pk, int(new_vip), int(new_blk), new_note, now),
                )
            return {
                "ok": True,
                "actor_name": str(actor_name).strip(),
                "actor_norm": a_norm,
                "page_key": pk,
                "vip": new_vip,
                "blocked": new_blk,
                "note": new_note,
                "updated_at": now,
            }
        finally:
            conn.close()


def bulk_operator_action(
    item_ids: list[int],
    action: str,
    note: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Apply mark_sent, unlock, or ignore_forever across a list of engagement item IDs."""
    act = (action or "").strip().lower()
    action_map = {
        "mark_sent": "mark_confirmed",
        "mark_confirmed": "mark_confirmed",
        "unlock": "unlock",
        "ignore_forever": "ignore_forever",
        "skip": "ignore_forever",
        "lock_never": "lock_never",
    }
    mapped = action_map.get(act)
    if not mapped:
        return {"ok": False, "error": f"Unsupported bulk action '{action}'", "updated": 0, "errors": []}

    updated = 0
    errors: list[dict[str, Any]] = []
    for raw_id in (item_ids or []):
        try:
            iid = int(raw_id)
        except Exception:
            errors.append({"item_id": raw_id, "error": "Invalid item_id"})
            continue
        res = operator_item_action(iid, mapped, reason=note, db_path=db_path)
        if res.get("ok"):
            updated += 1
        else:
            errors.append({"item_id": iid, "error": res.get("error") or "Update failed"})
    return {"ok": True, "action": act, "updated": updated, "errors": errors}


def record_manual_reply(
    item_id: int,
    reply_text: str,
    mark_sent: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Save an operator's manually typed reply text onto an engagement item (works even if Pocket AI is offline)."""
    text = str(reply_text or "").strip()[:2000]
    if not text:
        return {"ok": False, "error": "reply_text is required"}
    now = time.time()

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                row = conn.execute(
                    "SELECT * FROM engagement_items WHERE id = ?",
                    (int(item_id),),
                ).fetchone()
                if row is None:
                    return {"ok": False, "error": f"Item {item_id} not found"}

                if mark_sent:
                    new_status = "replied"
                    outcome = "replied"
                    err_code = ""
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET outbound_text = ?,
                            draft_text = ?,
                            status = 'replied',
                            locked_by = 'operator',
                            reason = 'Manual dashboard reply',
                            attempt_count = attempt_count + 1,
                            last_attempt_ts = ?,
                            replied_ts = ?,
                            updated_ts = ?
                        WHERE id = ?
                        """,
                        (text, text, now, now, now, int(item_id)),
                    )
                else:
                    new_status = str(row["status"])
                    outcome = "draft_saved"
                    err_code = ""
                    conn.execute(
                        """
                        UPDATE engagement_items
                        SET outbound_text = ?,
                            draft_text = ?,
                            updated_ts = ?
                        WHERE id = ?
                        """,
                        (text, text, now, int(item_id)),
                    )

                att_id = f"att_{int(now * 1000)}_{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    INSERT INTO engagement_attempts(
                        attempt_id, item_id, idem_key, page_key, asset_id,
                        channel, actor_name, post_title, sweep_id, trigger,
                        outcome, error_code, total_ms, steps_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', 'manual_dashboard', ?, ?, 0, ?, ?)
                    """,
                    (
                        att_id,
                        int(row["id"]),
                        row["idem_key"],
                        row["page_key"],
                        row["asset_id"],
                        row["channel"],
                        row["actor_name"],
                        row["post_title"],
                        outcome,
                        err_code,
                        json.dumps(
                            [{"step": "manual_reply", "status": "ok", "detail": text[:160]}],
                            ensure_ascii=False,
                        ),
                        now,
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM engagement_items WHERE id = ?",
                    (int(item_id),),
                ).fetchone()
            return {
                "ok": True,
                "mark_sent": bool(mark_sent),
                "status": new_status,
                "item": dict(updated) if updated else {},
            }
        finally:
            conn.close()


def rescue_skipped_by_classifier_upgrade(
    db_path: Path | None = None,
    *,
    max_age_days: float = 7.0,
    dry_run: bool = False,
    classifier_version: str = "",
) -> dict[str, Any]:
    """Safely re-evaluate non-permanent `status='skipped'` rows after an intent_classifier upgrade.

    Hard Safety Invariants:
      1. Atomic SQLite `BEGIN IMMEDIATE` transaction.
      2. NEVER touches rows where `_is_permanently_skipped_row(row)` is True (`operator` or `No 'Send message'`).
      3. NEVER rescues an actor+channel if that `(asset_id, channel, actor_norm)` ALREADY has ANY
         permanent lock row (`replied`, `sending`, `unconfirmed_locked`, `locked_never`, `reviewed_locked`)
         so `P(duplicate) = 0%` is strictly preserved.
      4. Respects Meta's 7-day Private Reply window (`max_age_days=7.0` default).
      5. Records `last_rescue_classifier_version` & `last_rescue_ts` in `ledger_meta`.
    """
    import intent_classifier as _ic

    ver = str(classifier_version or _ic.CLASSIFIER_VERSION)
    now = time.time()
    cutoff_ts = now - max(0.0, float(max_age_days)) * 86400.0

    scanned = 0
    rescued = 0
    already_handled_protected = 0
    permanently_skipped_protected = 0
    still_skipped = 0
    rescued_items: list[dict[str, Any]] = []

    with _LEDGER_LOCK:
        conn = init_ledger_db(db_path)
        try:
            with _immediate_tx(conn):
                rows = conn.execute(
                    """
                    SELECT *
                    FROM engagement_items
                    WHERE status = 'skipped'
                      AND channel IN ('public_comment', 'c2dm', 'direct_dm')
                      AND COALESCE(updated_ts, first_seen_ts, 0) >= ?
                    ORDER BY id ASC
                    """,
                    (cutoff_ts,),
                ).fetchall()

                placeholders = ",".join("?" for _ in PERMANENT_LOCK_STATUSES)
                for r in rows:
                    scanned += 1
                    if _is_permanently_skipped_row(r):
                        permanently_skipped_protected += 1
                        continue

                    aid = str(r["asset_id"] or "")
                    ch = str(r["channel"] or "").strip().lower()
                    anorm = str(r["actor_norm"] or "")
                    in_txt = str(r["inbound_text"] or "").strip()

                    # Strict P(dup)=0% shield: never rescue if same actor+channel already handled
                    if anorm:
                        existing_lock = conn.execute(
                            f"""
                            SELECT id, status FROM engagement_items
                            WHERE asset_id = ?
                              AND channel = ?
                              AND actor_norm = ?
                              AND status IN ({placeholders})
                            LIMIT 1
                            """,
                            (aid, ch, anorm, *PERMANENT_LOCK_STATUSES),
                        ).fetchone()
                        if existing_lock is not None:
                            already_handled_protected += 1
                            continue

                    # Re-classify using unified bilingual intent_classifier
                    if ch == "direct_dm":
                        ev = _ic.classify_dm_intent(in_txt, recently_sent=False)
                    else:
                        ev = _ic.classify_comment_intent(in_txt)

                    if str(ev.get("tier") or "").lower() != "hot" or int(ev.get("score") or 0) < 82:
                        still_skipped += 1
                        continue

                    if not can_transition(str(r["status"] or ""), "waiting"):
                        still_skipped += 1
                        continue

                    new_reason = f"Rescued by {ver}: {ev.get('reason') or 'Hot bilingual intent'}"
                    rescued += 1
                    rescued_items.append({
                        "id": int(r["id"]),
                        "page_key": str(r["page_key"] or ""),
                        "channel": ch,
                        "actor_name": str(r["actor_name"] or ""),
                        "inbound_text": in_txt[:120],
                        "old_score": int(r["score"] or 0),
                        "new_score": int(ev.get("score") or 0),
                        "new_tier": str(ev.get("tier") or "hot"),
                        "bucket": str(ev.get("bucket") or ""),
                    })

                    if not dry_run:
                        conn.execute(
                            """
                            UPDATE engagement_items
                            SET status = 'waiting',
                                score = ?,
                                tier = ?,
                                reason = ?,
                                locked_by = '',
                                updated_ts = ?
                            WHERE id = ? AND status = 'skipped'
                            """,
                            (int(ev["score"]), str(ev["tier"]), new_reason, now, int(r["id"])),
                        )

                if not dry_run:
                    conn.execute(
                        "INSERT OR REPLACE INTO ledger_meta(key, value) VALUES ('last_rescue_classifier_version', ?)",
                        (ver,),
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO ledger_meta(key, value) VALUES ('last_rescue_ts', ?)",
                        (str(int(now)),),
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO ledger_meta(key, value) VALUES ('last_rescue_count', ?)",
                        (str(rescued),),
                    )
        finally:
            conn.close()

    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "classifier_version": ver,
        "max_age_days": float(max_age_days),
        "scanned": scanned,
        "rescued": rescued,
        "already_handled_protected": already_handled_protected,
        "permanently_skipped_protected": permanently_skipped_protected,
        "still_skipped": still_skipped,
        "rescued_items": rescued_items,
    }
