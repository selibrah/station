#!/usr/bin/env python3
"""
block3_closer.py — Block 3: Native Android Brave Messenger DM Closer

Runs 100% standalone on the phone (0 Meta API, 0 Linux Chromium, 0 Mac).
Drives real Android Brave via Phone Station (:19827) and drafts $0 replies via
Pocket Station AI (:19830) with airtight safety locks:
  1. Master Closer Pause file (~/rootation/monitor/.closer_paused) — fail-closed default
  2. PageValidity guard (aborts on login/passkey/checkpoint/CAPTCHA)
  3. Strict asset_id URL verification (1538603465993151)
  4. Android Header-Lock verifying target buyer on active thread before send
  5. Compliance Linter (zero medical cure claims, plain text, Amazon EE. UU. clarity)
  6. SQLite rate ceilings (<=12/hr, <=100/day Direct DM) in brave_transport.db
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None  # type: ignore[assignment]

import block2_ai
import buyer_memory
import conversation_qa
import intent_classifier
import node_platform
import pages_registry
import pipeline_guardrails
import qa_screenshots

try:
    import engagement_ledger  # type: ignore[import-not-found]
except ImportError:
    engagement_ledger = None  # type: ignore[assignment]

PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
DEFAULT_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
DEFAULT_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
BIO_LINK = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")
_CUR_PAGE = threading.local()
_PAGE_ROTATE_IDX = 0


def _get_cur_page() -> dict[str, Any] | None:
    return getattr(_CUR_PAGE, "page", None)


def _set_cur_page(page: dict[str, Any] | None) -> None:
    _CUR_PAGE.page = page


def _cur_aid() -> str:
    return str((_get_cur_page() or {}).get("asset_id") or DEFAULT_ASSET_ID)


def _cur_page() -> str:
    return str((_get_cur_page() or {}).get("page_name") or DEFAULT_PAGE_NAME)


def _cur_page_key() -> str:
    return str((_get_cur_page() or {}).get("page_key") or "sofia").strip().lower()


def _cur_dm_link() -> str:
    pg = _get_cur_page() or {}
    return str(pg.get("dm_link") or pg.get("bio_link") or BIO_LINK)


def _cur_bio() -> str:
    return _cur_dm_link()


def _cur_voice() -> str:
    return str((_get_cur_page() or {}).get("voice_style") or "a warm, authentic US Hispanic wellness creator (45+)")


@contextlib.contextmanager
def _page_context(page_key: str = "", page: dict[str, Any] | None = None):
    pk = (page_key or "").strip().lower()
    if page is not None or pk:
        prev = _get_cur_page()
        resolved = page if page is not None else pages_registry.get_page(pk)
        _set_cur_page(resolved)
        try:
            yield resolved
        finally:
            _set_cur_page(prev)
    else:
        yield _get_cur_page()


def _is_page_dm_paused(page_key: str) -> bool:
    pk = (page_key or _cur_page_key() or "sofia").strip().lower()
    fn = getattr(pages_registry, "is_page_block_paused", None)
    if callable(fn):
        try:
            return bool(fn(pk, "dm"))
        except Exception:
            pass
    try:
        return bool(pages_registry.get_page(pk).get("dm_paused", False))
    except Exception:
        return False


def _is_block4_sweep_running() -> bool:
    try:
        import block4_comments as _b4
        st = _b4.get_auto_status()
        return bool(isinstance(st, dict) and st.get("running_sweep"))
    except Exception:
        return False


def _normalize_actor(name: str) -> str:
    fn = getattr(engagement_ledger, "normalize_actor", None) if engagement_ledger is not None else None
    if callable(fn):
        try:
            return str(fn(name) or "")
        except Exception:
            pass
    raw = unicodedata.normalize("NFKD", str(name or ""))
    stripped = "".join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _actor_names_match(candidate: str, expected: str) -> bool:
    c_raw = re.sub(r"\s+", " ", str(candidate or "").strip())
    e_raw = re.sub(r"\s+", " ", str(expected or "").strip())
    if not c_raw or not e_raw:
        return False
    c_trunc = c_raw.endswith("...") or c_raw.endswith("…")
    e_trunc = e_raw.endswith("...") or e_raw.endswith("…")
    c_norm = _normalize_actor(c_raw.rstrip(".…").strip())
    e_norm = _normalize_actor(e_raw.rstrip(".…").strip())
    if not c_norm or not e_norm:
        return False
    if c_norm == e_norm:
        return True
    if c_trunc and len(c_norm) >= 6 and e_norm.startswith(c_norm):
        return True
    if e_trunc and len(e_norm) >= 6 and c_norm.startswith(e_norm):
        return True
    return False


def _ledger_is_blocked(
    asset_id: str,
    channel: str,
    actor_name: str,
    *,
    post_key: str = "",
    inbound_text: str = "",
    db_path: Path | None = None,
) -> tuple[bool, str]:
    fn = getattr(engagement_ledger, "is_permanently_blocked", None) if engagement_ledger is not None else None
    if not callable(fn):
        return True, "ledger_unavailable_fail_closed"
    try:
        res = fn(asset_id, channel, actor_name, post_key=post_key, inbound_text=inbound_text, db_path=db_path)
        if isinstance(res, tuple) and len(res) >= 2:
            return bool(res[0]), str(res[1] or "")
        return bool(res), ""
    except Exception as exc:
        return True, f"ledger_error_fail_closed: {str(exc)[:100]}"


def _ledger_begin_send_intent(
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
    trigger: str = "auto",
    steps: list[dict[str, Any]] | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    fn = getattr(engagement_ledger, "begin_send_intent", None) if engagement_ledger is not None else None
    if not callable(fn):
        return {"allowed": False, "reason": "ledger_unavailable_fail_closed", "item_id": None, "attempt_id": None, "idem_key": ""}
    try:
        res = fn(
            page_key=page_key,
            asset_id=asset_id,
            channel=channel,
            actor_name=actor_name,
            post_title=post_title,
            post_key=post_key,
            inbound_text=inbound_text,
            draft_text=draft_text,
            score=score,
            tier=tier,
            trigger=trigger,
            steps=steps,
            db_path=db_path,
        )
        if isinstance(res, dict):
            return res
        return {"allowed": False, "reason": "ledger_invalid_response_fail_closed", "item_id": None, "attempt_id": None, "idem_key": ""}
    except Exception as exc:
        return {"allowed": False, "reason": f"ledger_error_fail_closed: {str(exc)[:100]}", "item_id": None, "attempt_id": None, "idem_key": ""}


def _ledger_finalize_confirmed(
    item_id: Any,
    attempt_id: Any,
    *,
    outbound_text: str,
    steps: list[dict[str, Any]],
    total_ms: float,
    db_path: Path | None = None,
) -> None:
    fn = getattr(engagement_ledger, "finalize_send_confirmed", None) if engagement_ledger is not None else None
    if not callable(fn) or item_id is None:
        return
    try:
        fn(item_id, attempt_id, outbound_text=outbound_text, steps=steps, total_ms=total_ms, db_path=db_path)
    except Exception:
        pass


def _ledger_finalize_unconfirmed_locked(
    item_id: Any,
    attempt_id: Any,
    *,
    outbound_text: str,
    reason: str,
    steps: list[dict[str, Any]],
    total_ms: float,
    db_path: Path | None = None,
) -> None:
    fn = getattr(engagement_ledger, "finalize_send_unconfirmed_locked", None) if engagement_ledger is not None else None
    if not callable(fn) or item_id is None:
        return
    try:
        fn(item_id, attempt_id, outbound_text=outbound_text, reason=reason, steps=steps, total_ms=total_ms, db_path=db_path)
    except Exception:
        pass


def _ledger_abort_before_submit(
    item_id: Any,
    attempt_id: Any,
    *,
    reason: str,
    mark_skipped: bool = False,
    steps: list[dict[str, Any]],
    total_ms: float,
    db_path: Path | None = None,
) -> None:
    fn = getattr(engagement_ledger, "abort_before_submit", None) if engagement_ledger is not None else None
    if not callable(fn) or item_id is None:
        return
    try:
        fn(item_id, attempt_id, reason=reason, mark_skipped=mark_skipped, steps=steps, total_ms=total_ms, db_path=db_path)
    except Exception:
        pass


def _ledger_record_scan_items(
    page_key: str,
    asset_id: str,
    channel: str,
    items: list[dict[str, Any]],
    *,
    post_title: str = "",
    db_path: Path | None = None,
) -> None:
    fn = getattr(engagement_ledger, "record_scan_items", None) if engagement_ledger is not None else None
    if not callable(fn):
        return
    try:
        fn(page_key, asset_id, channel, items, post_title=post_title, db_path=db_path)
    except Exception:
        pass


def _ledger_record_attempt_only(
    *,
    page_key: str,
    asset_id: str,
    channel: str,
    actor_name: str,
    post_title: str = "",
    inbound_text: str = "",
    score: int = 0,
    tier: str = "",
    outcome: str = "skipped",
    reason: str = "",
    trigger: str = "auto",
    steps: list[dict[str, Any]] | None = None,
    total_ms: float = 0.0,
    db_path: Path | None = None,
) -> None:
    fn = getattr(engagement_ledger, "record_attempt_only", None) if engagement_ledger is not None else None
    if not callable(fn):
        return
    try:
        fn(
            page_key=page_key,
            asset_id=asset_id,
            channel=channel,
            actor_name=actor_name,
            post_title=post_title,
            inbound_text=inbound_text,
            score=score,
            tier=tier,
            outcome=outcome,
            reason=reason,
            trigger=trigger,
            steps=steps,
            total_ms=total_ms,
            db_path=db_path,
        )
    except Exception:
        pass
STATE_DB = Path(os.environ.get("BRAVE_STATE_DB", str(Path.home() / "rootation-sofia" / "brave_transport.db")))
CLOSER_PAUSE_FILE = Path(os.environ.get("CLOSER_PAUSE_FILE", str(Path.home() / "rootation" / "monitor" / ".closer_paused")))
AUTO_CFG_FILE = Path(os.environ.get("CLOSER_AUTO_CFG_FILE", str(Path.home() / "station-node-control" / "data" / "closer_auto.json")))

DEFAULT_AUTO_CONFIG: dict[str, Any] = {
    "sweep_interval_sec": 300,  # 5 min safe cadence
    "min_score": 65,            # Hot + warm buying leads (captures 'Hola'/'Info'/unread)
    "max_per_sweep": 3,         # Max 3 buyers per sweep
    "max_backlog_per_sweep": 2, # Controlled deep backlog drain without starving fresh leads
    "delay_min_sec": 16,        # Human jitter between sends
    "delay_max_sec": 26,
    "circadian_sleep_enabled": True,
    "auto_nudge_enabled": False,  # Brick #5: strictly manual 1-tap default
}


def is_us_sleep_window(now_ts: float | None = None) -> bool:
    """Return True during the 01:00–07:00 America/New_York anti-ban sleep window (UTC-5 fallback)."""
    ts = time.time() if now_ts is None else float(now_ts)
    try:
        tz = ZoneInfo("America/New_York") if ZoneInfo is not None else timezone(timedelta(hours=-5))
    except Exception:
        tz = timezone(timedelta(hours=-5))
    dt = datetime.fromtimestamp(ts, tz=tz)
    return 1 <= dt.hour < 7

class _TrackedRLock:
    """Re-entrant lock wrapper tracking acquisition timestamp for SRE stuck-lock detection."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._meta_lock = threading.Lock()
        self._depth = 0
        self._held_since = 0.0
        self._owner_name = ""

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        ok = self._lock.acquire(blocking, timeout) if blocking and timeout >= 0 else self._lock.acquire(blocking)
        if ok:
            with self._meta_lock:
                if self._depth == 0:
                    self._held_since = time.time()
                    self._owner_name = threading.current_thread().name
                self._depth += 1
        return ok

    def release(self) -> None:
        with self._meta_lock:
            if self._depth > 0:
                self._depth -= 1
                if self._depth == 0:
                    self._held_since = 0.0
                    self._owner_name = ""
        self._lock.release()

    def __enter__(self) -> bool:
        return self.acquire(True)

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()

    def telemetry(self, now: float | None = None) -> dict[str, Any]:
        ts = float(now if now is not None else time.time())
        with self._meta_lock:
            held = self._depth > 0
            age = round(max(0.0, ts - self._held_since), 1) if held and self._held_since > 0 else 0.0
            return {
                "held": held,
                "age_s": age,
                "owner": self._owner_name if held else "",
            }


_BRAVE_LOCK = _TrackedRLock()
_SWEEP_GUARD_LOCK = threading.Lock()


def is_brave_lock_held() -> bool:
    """Thread-safe lock-busy probe compatible with threading.RLock."""
    if _BRAVE_LOCK.acquire(blocking=False):
        _BRAVE_LOCK.release()
        return False
    return True


def get_brave_lock_telemetry(now: float | None = None) -> dict[str, Any]:
    """Return lock-held status and hold age in seconds for hw_gates SRE telemetry."""
    return _BRAVE_LOCK.telemetry(now=now)
_DB_LOCK = threading.Lock()
_DB_INIT_PATHS: set[str] = set()
_AUTO_STATE: dict[str, Any] = {
    "state": "paused",  # paused | idle | scanning | replying | halted_checkpoint
    "running_sweep": False,
    "current_buyer": "",
    "last_sweep_ts": 0.0,
    "next_sweep_ts": 0.0,
    "last_summary": "Not run yet",
    "sweeps_total": 0,
    "auto_sent_total": 0,
    "last_error": "",
    "recent_fail_buyers": {},  # buyer_key -> ts (1h retry cooldown on failure)
}

CHECKPOINT_PATTERNS = (
    "verify you are human",
    "confirm your identity",
    "auth_platform/passkey",
    "business/loginpage",
    "/checkpoint/",
    "security check",
    "captcha",
    "account suspended",
    "account locked",
    "err_device_locked",
    "temporarily blocked",
    "action blocked",
    "you can't send messages",
    "couldn't post comment",
    "try again later",
    "slow down",
    "bloqueado temporalmente",
    "acción bloqueada",
    "accion bloqueada",
    "no se pudo publicar",
)

HOT_INTENT_RE = intent_classifier.HOT_BUYER_RE
WARM_INTENT_RE = intent_classifier.WARM_DM_RE
OBJECTION_OR_QUESTION_RE = intent_classifier.OBJECTION_OR_QUESTION_RE
NON_ACTIONABLE_RE = intent_classifier.NON_ACTIONABLE_DM_RE

_CLOSER_CACHE: dict[str, Any] = {
    "last_scan_ts": 0.0,
    "last_enrich_ts": 0.0,
    "asset_verified": "",
    "leads": [],
    "active_draft": None,
}
_CLOSER_CACHE_BY_PAGE: dict[str, dict[str, Any]] = {"sofia": _CLOSER_CACHE}


def _get_closer_cache(page_key: str = "") -> dict[str, Any]:
    pk = (page_key or _cur_page_key() or "sofia").strip().lower()
    if pk not in _CLOSER_CACHE_BY_PAGE:
        _CLOSER_CACHE_BY_PAGE[pk] = {
            "last_scan_ts": 0.0,
            "last_enrich_ts": 0.0,
            "asset_verified": "",
            "leads": [],
            "active_draft": None,
        }
    return _CLOSER_CACHE_BY_PAGE[pk]


class CloserSafetyAbort(RuntimeError):
    """Fail-closed safety invariant violation."""


def _http_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 20.0) -> tuple[bool, int, float, Any]:
    t0 = time.monotonic()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return True, resp.status, round((time.monotonic() - t0) * 1000, 1), json.loads(raw)
    except urllib.error.HTTPError as e:
        return False, e.code, round((time.monotonic() - t0) * 1000, 1), e.read().decode("utf-8", errors="replace")[:240]
    except Exception as e:
        return False, 0, round((time.monotonic() - t0) * 1000, 1), str(e)[:240]


def init_db(db_path: Path | None = None) -> sqlite3.Connection:
    p = Path(db_path or STATE_DB)
    p.parent.mkdir(parents=True, exist_ok=True)
    resolved = str(p.resolve())
    with _DB_LOCK:
        need_init = (resolved not in _DB_INIT_PATHS) or (not p.exists()) or (p.stat().st_size == 0)
        conn = sqlite3.connect(str(p), timeout=30.0)
        conn.execute("PRAGMA busy_timeout=10000;")
        if need_init:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS brave_sends (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    kind TEXT NOT NULL,
                    asset_id TEXT NOT NULL,
                    buyer_name TEXT NOT NULL,
                    reply_text TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.commit()
            _DB_INIT_PATHS.add(resolved)
    return conn


NUDGE_MAX_HR = 4
NUDGE_MAX_DAY = 15


def record_send(
    buyer_name: str,
    reply_text: str,
    *,
    kind: str = "direct_dm",
    asset_id: str = "",
    verified: int = 1,
    ts: float | None = None,
    db_path: Path | None = None,
) -> None:
    """Persist a send row into brave_sends for per-channel & shared-SIM rate enforcement."""
    ts_val = float(ts if ts is not None else time.time())
    aid = str(asset_id or _cur_aid())
    conn = init_db(db_path)
    try:
        conn.execute(
            "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,?)",
            (ts_val, str(kind or "direct_dm"), aid, str(buyer_name or ""), str(reply_text or ""), int(verified)),
        )
        conn.commit()
    finally:
        conn.close()


def get_rate_stats(
    kind: str = "direct_dm",
    db_path: Path | None = None,
    asset_id: str | None = None,
    all_pages: bool = False,
    now: float | None = None,
) -> dict[str, Any]:
    conn = init_db(db_path)
    aid = str(asset_id or _cur_aid())
    try:
        ts_now = float(now if now is not None else time.time())
        fleet_hr_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND ts>=?", (kind, ts_now - 3600)).fetchone()[0]
        fleet_day_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND ts>=?", (kind, ts_now - 86400)).fetchone()[0]
        combined_dm_hr_cnt = conn.execute(
            "SELECT COUNT(*) FROM brave_sends WHERE kind IN ('direct_dm', 'direct_dm_nudge') AND ts>=?",
            (ts_now - 3600,),
        ).fetchone()[0]
        if all_pages:
            hr_cnt = fleet_hr_cnt
            day_cnt = fleet_day_cnt
            dedup_rows = conn.execute(
                "SELECT buyer_name FROM brave_sends WHERE kind=? AND ts>=?",
                (kind, ts_now - 86400),
            ).fetchall()
            rows = conn.execute(
                "SELECT ts, buyer_name, reply_text, verified, asset_id FROM brave_sends WHERE kind=? ORDER BY ts DESC LIMIT 18",
                (kind,),
            ).fetchall()
        else:
            hr_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND asset_id=? AND ts>=?", (kind, aid, ts_now - 3600)).fetchone()[0]
            day_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND asset_id=? AND ts>=?", (kind, aid, ts_now - 86400)).fetchone()[0]
            dedup_rows = conn.execute(
                "SELECT buyer_name FROM brave_sends WHERE kind=? AND asset_id=? AND ts>=?",
                (kind, aid, ts_now - 86400),
            ).fetchall()
            rows = conn.execute(
                "SELECT ts, buyer_name, reply_text, verified, asset_id FROM brave_sends WHERE kind=? AND asset_id=? ORDER BY ts DESC LIMIT 12",
                (kind, aid),
            ).fetchall()
        recent_buyers = {r[0].strip().lower() for r in dedup_rows if r[0]}
    finally:
        conn.close()

    sim_limits = pages_registry.get_fleet_sim_limits()
    if kind == "direct_dm_nudge":
        max_hr = NUDGE_MAX_HR
        max_day = NUDGE_MAX_DAY
        fleet_max_hr = int(sim_limits["max_dm_hr"])
        ramp_label = "Nudge Safe Cap (4/hr · 15/day)"
        allowed = (
            (hr_cnt < max_hr)
            and (day_cnt < max_day)
            and (fleet_hr_cnt < max_hr)
            and (fleet_day_cnt < max_day)
            and (combined_dm_hr_cnt < fleet_max_hr)
        )
        if allowed:
            reason = "OK"
        elif combined_dm_hr_cnt >= fleet_max_hr:
            reason = f"Shared-SIM hourly ceiling reached ({combined_dm_hr_cnt}/{fleet_max_hr})"
        elif hr_cnt >= max_hr or fleet_hr_cnt >= max_hr:
            eff_hr = max(hr_cnt, fleet_hr_cnt)
            reason = f"Nudge hourly cap reached ({eff_hr}/{max_hr})"
        else:
            eff_day = max(day_cnt, fleet_day_cnt)
            reason = f"Nudge daily cap reached ({eff_day}/{max_day})"
    else:
        fleet_max_hr = int(sim_limits["max_dm_hr"] if kind == "direct_dm" else sim_limits["max_c2dm_hr"])
        if all_pages:
            max_hr = fleet_max_hr
            cap_key = "dm_day_cap" if kind == "direct_dm" else "c2dm_day_cap"
            per_page = sim_limits.get("per_page") or {}
            max_day = sum(int(p.get(cap_key) or 0) for p in per_page.values()) or (200 if kind == "direct_dm" else 120)
            ramp_label = f"Fleet ({sim_limits.get('active_page_count', 1)} pages)"
        else:
            page_lim = pages_registry.get_effective_page_limits_by_asset(aid)
            max_hr = int(page_lim["dm_hr_cap"] if kind == "direct_dm" else page_lim["c2dm_hr_cap"])
            max_day = int(page_lim["dm_day_cap"] if kind == "direct_dm" else page_lim["c2dm_day_cap"])
            ramp_label = str(page_lim.get("ramp_label") or "Mature")

        allowed = (hr_cnt < max_hr) and (day_cnt < max_day) and (fleet_hr_cnt < fleet_max_hr)
        if allowed:
            reason = "OK"
        elif fleet_hr_cnt >= fleet_max_hr and hr_cnt < max_hr:
            reason = f"Shared-SIM hourly ceiling reached ({fleet_hr_cnt}/{fleet_max_hr})"
        elif hr_cnt >= max_hr:
            reason = f"Hourly cap reached ({hr_cnt}/{max_hr})"
        else:
            reason = f"Daily cap reached ({day_cnt}/{max_day})"

    recent_list = [
        {
            "ts": float(r[0]),
            "time": time.strftime("%m-%d %H:%M", time.localtime(float(r[0]))),
            "buyer": r[1],
            "reply_text": r[2],
            "verified": bool(r[3]),
            "asset_id": str(r[4] or ""),
        }
        for r in rows
    ]
    return {
        "kind": kind,
        "hr_count": hr_cnt,
        "max_hr": max_hr,
        "day_count": day_cnt,
        "max_day": max_day,
        "fleet_hr_count": fleet_hr_cnt,
        "fleet_max_hr": fleet_max_hr,
        "ramp_label": ramp_label,
        "allowed": allowed,
        "reason": reason,
        "recent_sends": recent_list,
        "recent_buyers_24h": recent_buyers,
    }


get_rate_limits = get_rate_stats


def is_closer_paused() -> bool:
    return CLOSER_PAUSE_FILE.exists()


def set_closer_paused(paused: bool) -> bool:
    CLOSER_PAUSE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if paused:
        CLOSER_PAUSE_FILE.touch(exist_ok=True)
        _AUTO_STATE["state"] = "paused"
    else:
        if CLOSER_PAUSE_FILE.exists():
            CLOSER_PAUSE_FILE.unlink()
        if not _AUTO_STATE["running_sweep"]:
            _AUTO_STATE["state"] = "idle"
            _AUTO_STATE["next_sweep_ts"] = time.time() + 15.0
    return is_closer_paused()


def load_auto_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_AUTO_CONFIG)
    if AUTO_CFG_FILE.is_file():
        try:
            raw = json.loads(AUTO_CFG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg["sweep_interval_sec"] = max(120, min(1800, int(raw.get("sweep_interval_sec", cfg["sweep_interval_sec"]))))
                cfg["min_score"] = max(60, min(95, int(raw.get("min_score", cfg["min_score"]))))
                cfg["max_per_sweep"] = max(1, min(3, int(raw.get("max_per_sweep", cfg["max_per_sweep"]))))
                cfg["max_backlog_per_sweep"] = max(0, min(3, int(raw.get("max_backlog_per_sweep", cfg["max_backlog_per_sweep"]))))
                cfg["circadian_sleep_enabled"] = bool(raw.get("circadian_sleep_enabled", cfg["circadian_sleep_enabled"]))
                cfg["auto_nudge_enabled"] = bool(raw.get("auto_nudge_enabled", cfg["auto_nudge_enabled"]))
        except Exception:
            pass
    return cfg


def save_auto_config(updates: dict[str, Any]) -> dict[str, Any]:
    cfg = load_auto_config()
    if "sweep_interval_sec" in updates:
        cfg["sweep_interval_sec"] = max(120, min(1800, int(updates["sweep_interval_sec"])))
    if "min_score" in updates:
        cfg["min_score"] = max(60, min(95, int(updates["min_score"])))
    if "max_per_sweep" in updates:
        cfg["max_per_sweep"] = max(1, min(3, int(updates["max_per_sweep"])))
    if "max_backlog_per_sweep" in updates:
        cfg["max_backlog_per_sweep"] = max(0, min(3, int(updates["max_backlog_per_sweep"])))
    if "circadian_sleep_enabled" in updates:
        cfg["circadian_sleep_enabled"] = bool(updates["circadian_sleep_enabled"])
    if "auto_nudge_enabled" in updates:
        cfg["auto_nudge_enabled"] = bool(updates["auto_nudge_enabled"])
    AUTO_CFG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = AUTO_CFG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(AUTO_CFG_FILE)
    return cfg


def _is_p1_hot_or_multiturn(lead: dict[str, Any], preview: str = "") -> bool:
    """Return True if lead is a returning multi-turn reply, US-located buyer, high-intent objection, or score >= 88."""
    prev = preview or str(lead.get("preview") or lead.get("last_message") or "").strip()
    if bool(lead.get("is_returning")) or int(lead.get("total_outbound") or 0) > 0:
        return True
    city_state = str(lead.get("city_state") or "").strip() or (buyer_memory.extract_city_state(prev) if prev else "")
    if city_state:
        return True
    objs = {str(x) for x in (lead.get("objections") or []) if str(x).strip()}
    if not objs and prev:
        objs = set(buyer_memory.detect_objections(prev))
    if objs & {"no_credit_card", "english_amazon_friction", "wants_phone_order"}:
        return True
    return int(lead.get("score") or 0) >= 88


def classify_priority_lane(lead: dict[str, Any]) -> tuple[str, int]:
    """Classify a lead into 6 deterministic priority lanes (lower rank = higher urgency)."""
    prev = str(lead.get("preview") or lead.get("last_message") or "").strip()
    vip_alert = str(lead.get("vip_alert") or "").strip()
    raw_vip = vip_alert or (buyer_memory.detect_vip_alert(prev) if prev else "")
    if (
        bool(lead.get("human_muted"))
        or buyer_memory.is_p0_human_hold_alert(vip_alert, prev)
        or buyer_memory.is_p0_human_hold_alert(raw_vip, prev)
    ):
        return ("P0_HOLD", 0)
    if not bool(lead.get("needs_reply")):
        return ("P5_PARKED", 5)
    if bool(lead.get("is_backlog")):
        return ("P4_BACKLOG_DRAIN", 4)
    city_state = str(lead.get("city_state") or "").strip() or (buyer_memory.extract_city_state(prev) if prev else "")
    if prev and detect_non_us_latam(prev) and not city_state:
        return ("P3_NON_US_LATAM", 3)
    if _is_p1_hot_or_multiturn(lead, prev):
        return ("P1_HOT_US_OR_MULTITURN", 1)
    return ("P2_FRESH_INQUIRY", 2)


def select_auto_candidates(
    leads: list[dict[str, Any]],
    *,
    min_score: int = 75,
    max_per_sweep: int = 2,
    max_backlog_per_sweep: int = 2,
    recent_fail_buyers: dict[str, float] | None = None,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """6-lane smart priority router: strictly blocks P0_HOLD, orders P1->P2->P3 fresh, then bounded P4 backlog drain."""
    t_now = now if now is not None else time.time()
    fails = recent_fail_buyers or {}
    fresh_ranked: list[tuple[int, int, int, dict[str, Any]]] = []
    backlog_ranked: list[tuple[int, int, int, dict[str, Any]]] = []

    for ld in leads:
        if not ld.get("needs_reply"):
            continue
        if int(ld.get("score") or 0) < min_score:
            continue
        lane_code, lane_rank = classify_priority_lane(ld)
        if lane_code in ("P0_HOLD", "P5_PARKED"):
            # Never auto-reply to P0 human-hold alerts (complaints, medical/safety, bulk>=4/wholesale) or muted buyers!
            continue
        bkey = (ld.get("buyer") or "").strip().lower()
        if not bkey:
            continue
        bnorm = _normalize_actor(bkey)
        last_fail = max(float(fails.get(bkey, 0.0)), float(fails.get(bnorm, 0.0)))
        if (t_now - last_fail) < 3600.0:
            continue

        score_val = int(ld.get("score") or 0)
        unread_rank = 0 if ld.get("is_unread") else 1
        if lane_code == "P4_BACKLOG_DRAIN":
            prev = str(ld.get("preview") or ld.get("last_message") or "").strip()
            p1_backlog_rank = 0 if _is_p1_hot_or_multiturn(ld, prev) else 1
            backlog_ranked.append((p1_backlog_rank, unread_rank, -score_val, ld))
        else:
            fresh_ranked.append((lane_rank, -score_val, unread_rank, ld))

    fresh_ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    backlog_ranked.sort(key=lambda item: (item[0], item[1], item[2]))

    limit = max(0, int(max_per_sweep))
    selected = [item[3] for item in fresh_ranked[:limit]]
    remaining = max(0, limit - len(selected))
    backlog_cap = min(remaining, max(0, int(max_backlog_per_sweep)))
    if backlog_cap > 0:
        selected.extend(item[3] for item in backlog_ranked[:backlog_cap])
    return selected


def _is_phone_busy_with_chrome_or_locked() -> tuple[bool, str]:
    # On PC, Desktop Brave (:9222) and Desktop Chrome (:9223) run in PARALLEL — never block DMs while Flow runs!
    if node_platform.IS_ANDROID and block2_ai.get_flow_job().get("running"):
        return True, "Google Flow video generation running"
    ok, _, _, ping = _http_json("GET", f"{PHONE_STATION_URL}/ping", timeout=3.0)
    if not ok or not isinstance(ping, dict):
        return True, "Station Bridge unreachable"
    if not ping.get("a11y_connected"):
        return True, "Browser bridge disconnected"
    if ping.get("device_locked") or not ping.get("screen_interactive", True):
        return True, "Device screen locked/asleep"
    if node_platform.IS_ANDROID and (ping.get("foreground_pkg") or "") == "com.android.chrome":
        return True, "User active in Chrome / Google Flow"
    return False, ""


def run_auto_closer_sweep(on_event: Any = None, *, force: bool = False, page: dict[str, Any] | None = None, page_key: str = "") -> dict[str, Any]:
    """Execute one safe, bounded autonomous DM Closer sweep inside Brave (supports Multi-Page rotation)."""
    def log(lvl: str, msg: str) -> None:
        if callable(on_event):
            try:
                on_event(lvl, msg)
            except Exception:
                pass

    cfg = load_auto_config()
    if is_closer_paused() and not force:
        _AUTO_STATE["state"] = "paused"
        return {"ok": True, "skipped": True, "reason": "Closer paused"}
    if not force and cfg.get("circadian_sleep_enabled", True) and is_us_sleep_window():
        _AUTO_STATE["state"] = "sleeping_circadian"
        _AUTO_STATE["last_summary"] = "Sleeping (01:00–07:00 EST anti-ban window)"
        return {"ok": True, "skipped": True, "reason": "Sleeping (01:00–07:00 EST anti-ban window)"}

    resolved_page = page if page is not None else (pages_registry.get_page(page_key) if (page_key or "").strip() else _get_cur_page())
    pk = str((resolved_page or {}).get("page_key") or (page_key or "sofia")).strip().lower()
    if not force and _is_page_dm_paused(pk):
        _AUTO_STATE["last_summary"] = f"Skipped {pk}: page DM paused"
        return {"ok": True, "skipped": True, "reason": f"Page '{pk}' DM is paused"}
    mc_fn = getattr(pages_registry, "is_manychat_managed", None)
    if callable(mc_fn) and mc_fn(pk):
        reason = "ManyChat managed (Brave auto-DM yielded to prevent duplicates)"
        _AUTO_STATE["last_summary"] = f"Skipped {pk}: {reason}"
        log("info", f"Auto-Closer yielded on {pk}: {reason}")
        return {"ok": True, "skipped": True, "reason": reason, "page_key": pk}

    if not force:
        br_open, br_info = pipeline_guardrails.is_channel_open("direct_dm", page_key=pk)
        if br_open:
            msg = f"direct_dm circuit breaker open ({int(br_info.get('remaining_sec', 0))}s left): {br_info.get('last_reason', '')}"
            _AUTO_STATE["last_summary"] = f"Paused by circuit breaker: {msg[:120]}"
            log("warn", f"Auto-Closer deferred — {msg[:140]}")
            return {"ok": True, "skipped": True, "reason": msg}

    if _is_block4_sweep_running():
        _AUTO_STATE["last_summary"] = "Deferred: Block 4 comments sweep running"
        return {"ok": True, "skipped": True, "reason": "Block 4 comments sweep in progress"}

    busy, busy_reason = _is_phone_busy_with_chrome_or_locked()
    if busy:
        _AUTO_STATE["last_summary"] = f"Deferred: {busy_reason}"
        return {"ok": True, "skipped": True, "reason": busy_reason}

    if is_brave_lock_held():
        return {"ok": True, "skipped": True, "reason": "Another Brave operation is in progress"}

    if not _SWEEP_GUARD_LOCK.acquire(blocking=False):
        return {"ok": True, "skipped": True, "reason": "Another Auto-Closer sweep is already running"}

    sent_buyers: list[str] = []
    skipped_reasons: list[str] = []
    prev_page = _get_cur_page()
    _set_cur_page(resolved_page)
    pg_lbl = _cur_page()
    try:
        _AUTO_STATE["running_sweep"] = True
        _AUTO_STATE["state"] = "scanning"
        _AUTO_STATE["current_buyer"] = ""
        _AUTO_STATE["active_page_name"] = pg_lbl
        _AUTO_STATE["active_page_key"] = pk
        _AUTO_STATE["last_error"] = ""
        _AUTO_STATE["sweeps_total"] += 1

        rates = get_rate_stats("direct_dm")
        if not rates["allowed"]:
            _AUTO_STATE["last_summary"] = f"Resting: {rates['reason']}"
            return {"ok": True, "skipped": True, "reason": rates["reason"]}

        scan = scan_brave_inbox(ensure_open=True, page_key=pk)
        candidates = select_auto_candidates(
            scan.get("leads") or [],
            min_score=cfg["min_score"],
            max_per_sweep=cfg["max_per_sweep"],
            max_backlog_per_sweep=int(cfg["max_backlog_per_sweep"]) if cfg.get("max_backlog_per_sweep") is not None else 2,
            recent_fail_buyers=_AUTO_STATE["recent_fail_buyers"],
        )

        visible_buyers = {
            _normalize_actor(str(ld.get("buyer") or ""))
            for ld in (scan.get("leads") or [])
            if str(ld.get("buyer") or "").strip()
        }
        visible_buyers.discard("")

        if not candidates:
            pending_cnt = int(scan.get("pending_count", 0) or 0)
            nudge_res = _maybe_run_auto_nudge_slot(pk, cfg, log, force=force, visible_buyers=visible_buyers)
            if nudge_res.get("sent"):
                n_buyer = str(nudge_res.get("buyer") or "")
                _AUTO_STATE["last_summary"] = f"Inbox clear · Auto-Nudge R{nudge_res.get('round', 1)} sent to {n_buyer}"
                return {
                    "ok": True,
                    "sent_count": 0,
                    "sent_buyers": [],
                    "nudged_buyers": [n_buyer],
                    "nudge_sent_count": 1,
                    "items_found": pending_cnt,
                    "summary": _AUTO_STATE["last_summary"],
                }
            _AUTO_STATE["last_summary"] = f"Inbox checked ({pending_cnt} waiting, 0 eligible >= {cfg['min_score']})"
            return {
                "ok": True,
                "sent_count": 0,
                "sent_buyers": [],
                "nudged_buyers": [],
                "nudge_sent_count": 0,
                "items_found": pending_cnt,
                "summary": _AUTO_STATE["last_summary"],
            }

        for idx, cand in enumerate(candidates):
            if (is_closer_paused() or _is_page_dm_paused(pk)) and not force:
                skipped_reasons.append("Paused mid-sweep")
                break
            rates = get_rate_stats("direct_dm")
            if not rates["allowed"]:
                skipped_reasons.append(rates["reason"])
                break

            buyer = cand["buyer"]
            bkey = _normalize_actor(buyer) or buyer.strip().lower()
            _AUTO_STATE["state"] = "replying"
            _AUTO_STATE["current_buyer"] = buyer

            try:
                # NOTE: open_and_draft_buyer acquires _BRAVE_LOCK ONLY for Brave UI, releasing it during Pocket AI HTTP calls!
                dr = open_and_draft_buyer(buyer, preview=cand.get("preview", ""), page_key=pk)
                if not dr.get("ok"):
                    _AUTO_STATE["recent_fail_buyers"][bkey] = time.time()
                    skipped_reasons.append(f"{buyer}: {dr.get('error', 'draft failed')}")
                    log("warn", f"Auto-Closer skipped {buyer}: {dr.get('error', 'draft failed')}")
                    continue
                if not dr.get("lint_ok"):
                    _AUTO_STATE["recent_fail_buyers"][bkey] = time.time()
                    skipped_reasons.append(f"{buyer}: lint failed")
                    log("warn", f"Auto-Closer blocked uncompliant draft for {buyer}: {dr.get('lint_issues')}")
                    continue
                if (is_closer_paused() or _is_page_dm_paused(pk)) and not force:
                    skipped_reasons.append("Paused before send")
                    break

                snd = send_approved_dm(
                    dr["header_lock_buyer"],
                    dr["draft_text"],
                    page_key=pk,
                    allow_no_link=bool(dr.get("allow_no_link")),
                    require_buyer_last=True,
                )
                if snd.get("sent"):
                    sent_buyers.append(dr["header_lock_buyer"])
                    _AUTO_STATE["auto_sent_total"] += 1
                    log("ok", f"Auto-Closer SENT & verified DM to {dr['header_lock_buyer']} ({snd.get('latency_ms')} ms)")
                else:
                    _AUTO_STATE["recent_fail_buyers"][bkey] = time.time()
                    skipped_reasons.append(f"{buyer}: {snd.get('error', 'not verified')}")
                    if snd.get("breaker_tripped"):
                        log("fault", f"CIRCUIT BREAKER TRIPPED on direct_dm (paused 30m): {snd.get('error')} · forensics={snd.get('forensics_path', '')}")
                    else:
                        log("warn", f"Auto-Closer could not verify delivery to {buyer}: {snd.get('error')}")
            except CloserSafetyAbort as se:
                msg = str(se)
                low_msg = msg.lower()
                if "checkpoint" in low_msg or "login" in low_msg or "captcha" in low_msg or "blocked" in low_msg:
                    # HARD FAIL-CLOSED: Auto-pause immediately on Meta checkpoint/login/soft-block wall!
                    set_closer_paused(True)
                    _AUTO_STATE["state"] = "halted_checkpoint"
                    _AUTO_STATE["last_error"] = msg
                    _AUTO_STATE["last_summary"] = f"HALTED FAIL-CLOSED: {msg}"
                    log("fault", f"Auto-Closer HALTED & PAUSED on Meta checkpoint: {msg}")
                    return {"ok": False, "halted": True, "error": msg, "sent_buyers": sent_buyers}
                _AUTO_STATE["recent_fail_buyers"][bkey] = time.time()
                skipped_reasons.append(f"{buyer}: {msg}")
                log("warn", f"Auto-Closer Header-Lock skipped {buyer}: {msg}")

            # Human jitter delay before moving to next buyer in same sweep (NO _BRAVE_LOCK held!)
            if idx + 1 < len(candidates) and not ((is_closer_paused() or _is_page_dm_paused(pk)) and not force):
                jitter = random.uniform(cfg["delay_min_sec"], cfg["delay_max_sec"])
                time.sleep(jitter)
                scan_brave_inbox(ensure_open=True, page_key=pk)

        nudged_buyers: list[str] = []
        if len(sent_buyers) < int(cfg.get("max_per_sweep") or 3):
            nudge_res = _maybe_run_auto_nudge_slot(pk, cfg, log, force=force, visible_buyers=visible_buyers)
            if nudge_res.get("sent") and nudge_res.get("buyer"):
                nudged_buyers.append(str(nudge_res["buyer"]))

        summary = (
            f"Sent {len(sent_buyers)} DM(s): {', '.join(sent_buyers)}"
            + (f" + Nudge: {', '.join(nudged_buyers)}" if nudged_buyers else "")
            if sent_buyers
            else (
                f"Auto-Nudge sent to {', '.join(nudged_buyers)}"
                if nudged_buyers
                else f"0 sent ({'; '.join(skipped_reasons[:2]) or 'no eligible hot leads'})"
            )
        )
        _AUTO_STATE["last_summary"] = summary
        return {
            "ok": True,
            "sent_count": len(sent_buyers),
            "sent_buyers": sent_buyers,
            "nudged_buyers": nudged_buyers,
            "nudge_sent_count": len(nudged_buyers),
            "items_found": max(int(scan.get("pending_count", 0) or 0), len(candidates)),
            "skipped": skipped_reasons,
            "summary": summary,
        }
    except CloserSafetyAbort as se:
        msg = str(se)
        low_msg = msg.lower()
        if "checkpoint" in low_msg or "login" in low_msg or "captcha" in low_msg or "blocked" in low_msg:
            set_closer_paused(True)
            _AUTO_STATE["state"] = "halted_checkpoint"
        _AUTO_STATE["last_error"] = msg
        _AUTO_STATE["last_summary"] = f"Safety abort: {msg}"
        log("fault", f"Auto-Closer safety abort: {msg}")
        return {"ok": False, "error": msg, "sent_buyers": sent_buyers}
    except Exception as e:
        _AUTO_STATE["last_error"] = str(e)[:180]
        _AUTO_STATE["last_summary"] = f"Sweep error: {str(e)[:120]}"
        log("warn", f"Auto-Closer error: {str(e)[:140]}")
        return {"ok": False, "error": str(e)[:180], "sent_buyers": sent_buyers}
    finally:
        _set_cur_page(prev_page)
        _AUTO_STATE["running_sweep"] = False
        _AUTO_STATE["current_buyer"] = ""
        _AUTO_STATE["last_sweep_ts"] = time.time()
        sweep_jitter = random.uniform(0.85, 1.15)
        _AUTO_STATE["next_sweep_ts"] = time.time() + (cfg["sweep_interval_sec"] * sweep_jitter)
        if _AUTO_STATE["state"] != "halted_checkpoint":
            _AUTO_STATE["state"] = "paused" if is_closer_paused() else "idle"
        _SWEEP_GUARD_LOCK.release()


def _maybe_run_auto_nudge_slot(
    pk: str,
    cfg: dict[str, Any],
    log: Any,
    *,
    force: bool = False,
    visible_buyers: set[str] | None = None,
) -> dict[str, Any]:
    """Run at most 1 safe Brick #5 recovery nudge per sweep when auto_nudge_enabled=True."""
    if not bool(cfg.get("auto_nudge_enabled", False)):
        return {"ran": False, "sent": False, "reason": "auto_nudge_disabled"}
    if (is_closer_paused() or _is_page_dm_paused(pk)) and not force:
        return {"ran": False, "sent": False, "reason": "paused"}
    if cfg.get("circadian_sleep_enabled", True) and is_us_sleep_window() and not force:
        return {"ran": False, "sent": False, "reason": "circadian_sleep"}
    mc_fn = getattr(pages_registry, "is_manychat_managed", None)
    if callable(mc_fn) and mc_fn(pk):
        return {"ran": False, "sent": False, "reason": "manychat_managed"}
    br_open, _ = pipeline_guardrails.is_channel_open("direct_dm_nudge", page_key=pk)
    if br_open:
        return {"ran": False, "sent": False, "reason": "nudge_breaker_open"}
    n_rates = get_rate_stats("direct_dm_nudge")
    if not n_rates.get("allowed"):
        return {"ran": False, "sent": False, "reason": str(n_rates.get("reason") or "nudge_rate_limit")}

    listed = buyer_memory.list_nudge_candidates(page_key=pk)
    cands = listed.get("candidates") or []
    now = time.time()
    recent_fails = _AUTO_STATE.get("recent_fail_buyers") or {}
    vis_norm = {v for v in (visible_buyers or set()) if v}

    eligible: list[tuple[bool, str, str, int]] = []
    for cand in cands:
        bname = str(cand.get("display_name") or cand.get("buyer_key") or "").strip()
        if not bname:
            continue
        norm_name = _normalize_actor(bname) or bname.lower()
        bkey = f"nudge:{norm_name}"
        last_fail = float(recent_fails.get(bkey) or 0.0)
        if last_fail and (now - last_fail) < 3600.0:
            continue
        in_viewport = bool(vis_norm and any(_actor_names_match(norm_name, v) for v in vis_norm))
        eligible.append((in_viewport, bname, bkey, int(cand.get("round") or 1)))
    if not eligible:
        return {"ran": False, "sent": False, "reason": "no_eligible_nudge_candidates"}

    # Prefer warm buyers already visible in the live inbox viewport (1-tap ref open, zero search dropdown risk)
    eligible.sort(key=lambda item: (0 if item[0] else 1))
    _, bname, bkey, r_num = eligible[0]
    _AUTO_STATE["state"] = "nudging"
    _AUTO_STATE["current_buyer"] = bname
    try:
        res = send_followup_nudge(bname, round_num=r_num, page_key=pk, trigger="auto")
    except CloserSafetyAbort as se:
        msg = str(se)
        low_msg = msg.lower()
        if "checkpoint" in low_msg or "login" in low_msg or "captcha" in low_msg or "blocked" in low_msg:
            raise
        _AUTO_STATE["recent_fail_buyers"][bkey] = now
        log("warn", f"Auto-Nudge Header-Lock skipped {bname} (inbound DMs unaffected): {msg}")
        return {"ran": True, "sent": False, "skipped_header_lock": True, "buyer": bname, "error": msg}
    if res.get("sent"):
        _AUTO_STATE["auto_sent_total"] += 1
        log("ok", f"Auto-Nudge SENT R{r_num} recovery DM to {bname} ({res.get('latency_ms')} ms)")
        return {"ran": True, "sent": True, "buyer": bname, "round": r_num, "result": res}
    if res.get("nudge_cancelled_replied"):
        _AUTO_STATE["recent_fail_buyers"][bkey] = now
        log("ok", f"Auto-Nudge cancelled for {bname} — buyer already replied live!")
        return {"ran": True, "sent": False, "cancelled_replied": True, "buyer": bname, "result": res}
    _AUTO_STATE["recent_fail_buyers"][bkey] = now
    log("warn", f"Auto-Nudge skipped {bname}: {res.get('error') or res.get('reason') or 'not sent'}")
    return {"ran": True, "sent": False, "buyer": bname, "result": res}


def get_auto_status() -> dict[str, Any]:
    cfg = load_auto_config()
    paused = is_closer_paused()
    now = time.time()
    next_in = max(0, int(_AUTO_STATE["next_sweep_ts"] - now)) if (not paused and _AUTO_STATE["next_sweep_ts"] > now) else 0
    return {
        "paused": paused,
        "state": "paused" if (paused and not _AUTO_STATE["running_sweep"] and _AUTO_STATE["state"] != "halted_checkpoint") else _AUTO_STATE["state"],
        "running_sweep": _AUTO_STATE["running_sweep"],
        "current_buyer": _AUTO_STATE["current_buyer"],
        "last_sweep_ts": _AUTO_STATE["last_sweep_ts"],
        "next_sweep_in_sec": next_in,
        "last_summary": _AUTO_STATE["last_summary"],
        "sweeps_total": _AUTO_STATE["sweeps_total"],
        "auto_sent_total": _AUTO_STATE["auto_sent_total"],
        "last_error": _AUTO_STATE["last_error"],
        "breakers": pipeline_guardrails.get_breakers_status(now=now),
        "scheduler": pipeline_guardrails.get_scheduler_status(now=now),
        "config": cfg,
    }


def auto_closer_daemon_loop(on_event: Any = None) -> None:
    """24/7 background thread on S20 FE: rotates cleanly across all enabled pages (Sofía, Carlos, Doña Lupita)."""
    global _PAGE_ROTATE_IDX
    time.sleep(12.0)
    while True:
        try:
            cfg = load_auto_config()
            if is_closer_paused():
                _AUTO_STATE["state"] = "paused"
                time.sleep(5.0)
                continue
            if cfg.get("circadian_sleep_enabled", True) and is_us_sleep_window():
                _AUTO_STATE["state"] = "sleeping_circadian"
                _AUTO_STATE["last_summary"] = "Sleeping (01:00–07:00 EST anti-ban window)"
                _AUTO_STATE["next_sweep_ts"] = 0.0
                time.sleep(30.0)
                continue
            now = time.time()
            if _AUTO_STATE["next_sweep_ts"] == 0.0:
                _AUTO_STATE["next_sweep_ts"] = now + 10.0
            if now >= _AUTO_STATE["next_sweep_ts"]:
                active_pages = [
                    p for p in pages_registry.get_active_pages()
                    if not _is_page_dm_paused(str(p.get("page_key") or "sofia"))
                    and not (callable(getattr(pages_registry, "is_manychat_managed", None)) and pages_registry.is_manychat_managed(str(p.get("page_key") or "sofia")))
                ]
                if not active_pages:
                    _AUTO_STATE["last_summary"] = "All active pages have DM paused"
                    _AUTO_STATE["next_sweep_ts"] = now + max(30.0, float(cfg.get("sweep_interval_sec") or 300) * 0.5)
                    time.sleep(10.0)
                    continue
                hot_map = (
                    engagement_ledger.get_waiting_hot_counts("dm", min_score=cfg["min_score"])
                    if engagement_ledger is not None
                    else {}
                )
                pg, sched_meta = pipeline_guardrails.pick_next_page(
                    "dm",
                    active_pages,
                    waiting_hot_by_page=hot_map,
                    allow_earliest_fallback=False,
                )
                if pg is None:
                    wait_s = max(30.0, min(float(cfg.get("sweep_interval_sec") or 300), float(sched_meta.get("earliest_wait_sec") or 60)))
                    _AUTO_STATE["last_summary"] = f"All DM pages backed off ({int(sched_meta.get('earliest_wait_sec', 0))}s)"
                    _AUTO_STATE["next_sweep_ts"] = now + wait_s
                    time.sleep(5.0)
                    continue
                pk_run = str(pg.get("page_key") or "").strip().lower()
                res = run_auto_closer_sweep(on_event=on_event, force=False, page=pg)
                was_deferred = bool(res.get("skipped")) or (not res.get("ok"))
                pipeline_guardrails.record_sweep_outcome(
                    "dm",
                    pk_run,
                    deferred=was_deferred,
                    items_found=int(res.get("items_found") or 0),
                    sent_count=int(res.get("sent_count") or 0),
                )
                if was_deferred:
                    _AUTO_STATE["next_sweep_ts"] = max(
                        float(_AUTO_STATE.get("next_sweep_ts") or 0.0),
                        time.time() + 30.0,
                    )
                    time.sleep(5.0)
                elif float(_AUTO_STATE.get("next_sweep_ts") or 0.0) <= time.time():
                    _AUTO_STATE["next_sweep_ts"] = time.time() + max(30.0, float(cfg.get("sweep_interval_sec") or 300))
            else:
                time.sleep(5.0)
        except Exception as e:
            err = str(e)[:180]
            _AUTO_STATE["last_error"] = err
            _AUTO_STATE["last_summary"] = f"Daemon loop error: {err[:120]}"
            if callable(on_event):
                try:
                    on_event("fault", f"Block 3 Auto-Closer daemon loop error: {err[:140]}")
                except Exception:
                    pass
            time.sleep(15.0)


def _is_replied_preview(prev: str, page_name: str = "") -> bool:
    low = (prev or "").strip().lower()
    if not low:
        return False
    if low.startswith(("you:", "tú:", "tu:", "you sent", "tú enviaste", "tu enviaste", "enviaste")):
        return True
    pname = (page_name or _cur_page() or "").strip()
    if pname:
        pnorm = _normalize_actor(pname)
        prev_norm = _normalize_actor(prev)
        if prev.lower().startswith(pname.lower() + ":") or (pnorm and prev_norm.startswith(pnorm + ":")):
            return True
    return False


def score_buyer_lead(
    buyer: str,
    preview: str,
    recently_sent: bool = False,
    *,
    asset_id: str = "",
    page_name: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    prev = (preview or "").strip()
    if _is_replied_preview(prev, page_name=page_name):
        return {"score": 10, "tier": "replied", "needs_reply": False, "reason": "Already replied"}
    if NON_ACTIONABLE_RE.search(prev):
        return {"score": 20, "tier": "low", "needs_reply": False, "reason": "Non-text / GIF / Voice"}

    aid = str(asset_id or _cur_aid())
    blocked, block_reason = _ledger_is_blocked(aid, "direct_dm", buyer, inbound_text=prev, db_path=db_path)
    if blocked:
        return {
            "score": 12,
            "tier": "replied",
            "needs_reply": False,
            "reason": f"Ledger blocked ({block_reason})" if block_reason else "Already handled (Ledger)",
            "ledger_blocked": True,
        }

    return intent_classifier.classify_dm_intent(prev, recently_sent=recently_sent)


def assert_brave_valid(snap: dict[str, Any]) -> None:
    if not snap.get("ok"):
        raise CloserSafetyAbort(f"Phone Station snapshot unavailable: {snap.get('error')}")
    pkg = (snap.get("package") or "").lower()
    if pkg and pkg != BRAVE_PKG:
        raise CloserSafetyAbort(f"Expected Brave ({BRAVE_PKG}), but active app is '{pkg}'")
    txt = (snap.get("snapshot_text") or "").lower()
    for pat in CHECKPOINT_PATTERNS:
        if pat in txt:
            raise CloserSafetyAbort(f"Meta checkpoint/login wall detected ('{pat}') — halting fail-closed!")


def extract_url_bar(snap: dict[str, Any]) -> str:
    for el in snap.get("elements") or []:
        if el.get("resource_id") == "url_bar":
            return str(el.get("label") or "")
    m = re.search(r'"([^"]+)"\s+#url_bar', snap.get("snapshot_text") or "")
    return m.group(1) if m else ""


_LAST_NAVIGATED_ASSET_ID: str = ""


def is_luhn_valid(digits: str) -> bool:
    """Exact mirror of Phone Station SafetyPolicy.isLuhnValid (13..19 digits)."""
    d = str(digits or "").strip()
    if not (13 <= len(d) <= 19 and d.isdigit()):
        return False
    total = 0
    double_digit = False
    for ch in reversed(d):
        v = ord(ch) - 48
        if double_digit:
            v *= 2
            if v > 9:
                v -= 9
        total += v
        double_digit = not double_digit
    return (total % 10) == 0


def note_navigated_asset_id(asset_id: str) -> None:
    global _LAST_NAVIGATED_ASSET_ID
    _LAST_NAVIGATED_ASSET_ID = str(asset_id or "").strip()


def url_matches_asset_id(url: str, expected_asset_id: str) -> bool:
    """True when Brave URL bar already reflects expected_asset_id (including Android Luhn redaction)."""
    aid = str(expected_asset_id or "").strip()
    if not aid or not url:
        return False
    if aid[:12] in url:
        return True
    if (
        "business.facebook.com" in url.lower()
        and "asset_id=[REDACTED_CARD]" in url
        and is_luhn_valid(aid)
        and _LAST_NAVIGATED_ASSET_ID == aid
    ):
        return True
    return False


def verify_asset_id(snap: dict[str, Any], expected_asset_id: str = DEFAULT_ASSET_ID) -> str:
    url = extract_url_bar(snap)
    m = re.search(r"asset_id=(\d+)", url)
    if m:
        found = m.group(1)
        if not (found == expected_asset_id or (expected_asset_id.startswith(found) and len(found) >= 12)):
            raise CloserSafetyAbort(f"ASSET_ID MISMATCH: found={found}, expected={expected_asset_id}")
        return found
    # Phone Station Android APK redacts 13..19-digit Luhn-valid IDs (e.g. Carlos's 1503088536215663)
    # to '[REDACTED_CARD]'. Accept fail-closed ONLY when:
    #   1) URL is business.facebook.com with asset_id=[REDACTED_CARD]
    #   2) expected_asset_id itself passes Luhn (non-Luhn pages like Sofia can NEVER match!)
    #   3) No OTHER registered page appears in 'Seen by <OtherPage>' receipts on screen
    if "business.facebook.com" in url.lower() and "asset_id=[REDACTED_CARD]" in url:
        if not is_luhn_valid(expected_asset_id):
            raise CloserSafetyAbort(
                f"ASSET_ID MISMATCH: Brave URL shows Luhn-redacted '[REDACTED_CARD]', "
                f"expected non-Luhn asset_id={expected_asset_id}"
            )
        other_names = {
            (p.get("page_name") or "").strip().lower()
            for p in pages_registry.load_pages()
            if str(p.get("asset_id") or "").strip() != str(expected_asset_id).strip()
            and (p.get("page_name") or "").strip()
        }
        for el in snap.get("elements") or []:
            lbl = (el.get("label") or "").strip()
            if el.get("role") == "image" and lbl.startswith("Seen by "):
                who = lbl.replace("Seen by ", "", 1).split(" at ")[0].strip().lower()
                if who in other_names:
                    raise CloserSafetyAbort(
                        f"PAGE-LOCK MISMATCH: Found 'Seen by {who}' on Luhn-redacted URL while expecting asset_id={expected_asset_id}"
                    )
        return expected_asset_id
    raise CloserSafetyAbort(f"asset_id missing in Brave URL bar ('{url}') — open target Page Inbox first")


_INBOX_ROW_UI_CHROME = {
    "connect to instagram",
    "inbox",
    "all messages",
    "unread",
    "filters",
    "today",
    "yesterday",
    "hoy",
    "ayer",
    "priority",
    "ad replies",
    "follow up",
    "main",
    "done",
    "spam",
    "messenger",
    "instagram",
    "whatsapp",
    "facebook comments",
    "instagram comments",
    "no messages",
    "learn more",
    "not now",
    "connect",
    "search",
    "buscar",
    "manage",
    "open",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "mon",
    "tue",
    "wed",
    "thu",
    "fri",
    "sat",
    "sun",
    "lunes",
    "martes",
    "miércoles",
    "miercoles",
    "jueves",
    "viernes",
    "sábado",
    "sabado",
    "domingo",
}
_INBOX_DAY_LABELS = {
    "today",
    "yesterday",
    "hoy",
    "ayer",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "mon",
    "tue",
    "wed",
    "thu",
    "fri",
    "sat",
    "sun",
    "lunes",
    "martes",
    "miércoles",
    "miercoles",
    "jueves",
    "viernes",
    "sábado",
    "sabado",
    "domingo",
}


def parse_inbox_threads(
    snap: dict[str, Any],
    recent_buyers_24h: set[str] | None = None,
    *,
    asset_id: str = "",
    page_name: str = "",
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    els = snap.get("elements") or []
    sent_set = recent_buyers_24h or set()
    threads: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    aid = str(asset_id or _cur_aid())
    pname = str(page_name or _cur_page())

    # Pass 1: Classic Messenger icon anchor (100% backwards compatible)
    i = 0
    while i < len(els):
        el = els[i]
        if el.get("role") == "image" and el.get("label") == "Messenger":
            name, preview, day, ref_name = "", "", "", ""
            for j in range(i + 1, min(i + 6, len(els))):
                sub = els[j]
                if sub.get("role") == "text":
                    lbl = (sub.get("label") or "").strip()
                    if not name:
                        name = lbl
                        ref_name = f"@{str(sub.get('ref') or '').lstrip('@')}" if sub.get("ref") else ""
                    elif not preview:
                        preview = lbl
                    elif not day:
                        day = lbl
            nkey = _normalize_actor(name) or name.lower()
            if name and preview and nkey not in seen_names:
                seen_names.add(nkey)
                scored = score_buyer_lead(
                    name,
                    preview,
                    recently_sent=(name.lower() in sent_set or nkey in sent_set),
                    asset_id=aid,
                    page_name=pname,
                    db_path=db_path,
                )
                threads.append({
                    "buyer": name,
                    "ref": ref_name,
                    "preview": preview,
                    "day": day,
                    "_dom_i": i,
                    **scored,
                })
        i += 1

    # Pass 2: Iconless Meta Business Suite row fallback (e.g. Unread filter rows without Messenger image)
    for i, el in enumerate(els):
        if el.get("role") != "button":
            continue
        bounds = el.get("bounds") or []
        if len(bounds) < 3 or bounds[0] < 360 or bounds[2] > 460:
            continue
        btn_lbl = (el.get("label") or "").replace("\u200b", "").strip()
        if not btn_lbl.lower().startswith(("move to done", "mark as follow up")):
            continue

        row_texts: list[tuple[int, str, str]] = []
        day = ""
        for j in range(i - 1, max(-1, i - 5), -1):
            sub = els[j]
            srole = sub.get("role")
            slbl_raw = (sub.get("label") or "").replace("\u200b", "").strip()
            slbl_low = slbl_raw.lower()
            if srole == "image" and slbl_raw == "Messenger":
                break
            if srole == "button" and (
                slbl_low.startswith(("move to done", "mark as follow up"))
                or slbl_low in ("filters", "unread", "all messages", "priority", "ad replies", "follow up", "manage", "open", "connect", "not now", "learn more")
            ):
                break
            if srole != "text" or not slbl_raw:
                continue
            sb = sub.get("bounds") or []
            if len(sb) < 3 or sb[0] < 105 or sb[0] > 165 or sb[2] > 380:
                continue
            if slbl_low in _INBOX_DAY_LABELS:
                if not day:
                    day = slbl_raw
                continue
            if slbl_low in _INBOX_ROW_UI_CHROME or slbl_low.startswith(("connect an instagram", "respond to messages", "messages sent to you", "connect with people")):
                continue
            ref_str = f"@{str(sub.get('ref') or '').lstrip('@')}" if sub.get("ref") else ""
            row_texts.append((j, slbl_raw, ref_str))

        if len(row_texts) < 2:
            continue
        row_texts.sort(key=lambda item: item[0])
        name, ref_name = row_texts[0][1], row_texts[0][2]
        preview = row_texts[1][1]
        if not day and len(row_texts) >= 3:
            day = row_texts[2][1]
        nkey = _normalize_actor(name) or name.lower()
        if name and preview and nkey not in seen_names:
            seen_names.add(nkey)
            scored = score_buyer_lead(
                name,
                preview,
                recently_sent=(name.lower() in sent_set or nkey in sent_set),
                asset_id=aid,
                page_name=pname,
                db_path=db_path,
            )
            threads.append({
                "buyer": name,
                "ref": ref_name,
                "preview": preview,
                "day": day,
                "_dom_i": row_texts[0][0],
                **scored,
            })

    # Record visual top-to-bottom inbox index before prioritizing needs_reply / score
    threads.sort(key=lambda t: int(t.pop("_dom_i", 0)))
    for pos, t in enumerate(threads):
        t["_inbox_pos"] = pos
    threads.sort(key=lambda t: (0 if t["needs_reply"] else 1, -t["score"]))
    return threads


def parse_active_thread(snap: dict[str, Any], page_name: str = DEFAULT_PAGE_NAME) -> dict[str, Any]:
    els = snap.get("elements") or []
    seen_buyer = ""
    header_candidates: list[str] = []
    seen_page = False
    page_messages: list[str] = []
    buyer_messages: list[str] = []
    bubble_timeline: list[dict[str, Any]] = []
    has_link_card = False
    reply_ref = ""

    skip_labels = {
        "Attach a file", "Insert saved reply", "Post a Sticker", "Create Order", "Create order", "Send a Like",
        "Meta AI business assistant", "Mark as lead", "Clear status", "Select option", "Select option \u200b",
        "Enable/Disable Brave Shields", "Manage Brave Rewards", "Customize and control Google Chrome",
        "Open the home page", "Bookmark this page", "Search", "Learn more", "Not now", "Connect",
        "Move to Done", "Mark as Follow up", "Create messaging ad", "Automations", "Messaging insights",
        "Available", "Instagram", "WhatsApp", "Facebook comments", "Instagram comments", "Manage",
        "Filters", "Open", "Assign this conversation", "Open Drop-down", "Manage lead capture",
        "Add note", "Add label", "All messages", "Messenger", "Main", "Done", "Spam", "Unread",
        "Follow up", "View profile", "Hide", "Edit", "Save", "Cancel", "Close", "More", "Delete",
        "Leads", "Message settings", "To-dos", "Ad replies", "Notifications", "Settings", "Inbox",
        "Planner", "Insights", "Content", "Business Feed", "Home", "Help", "Saved replies",
        "Instant reply", "Away message", "Frequently asked questions", "Activity", "Labels",
        "Outcomes", "Lead stage", "Order status", "About", "Facebook profile", "Manage labels",
        "Suggested labels", "Notes", "New customer", "Keep track of important customer interactions.",
    }
    sidebar_markers = {
        "Outcomes", "Activity", "Lead stage", "Order status", "Labels",
        "Notes", "About", "Facebook profile", "Manage labels",
    }
    excluded_input_labels = {
        "search", "buscar", "add label", "agregar etiqueta", "add note", "agregar nota", "filter", "filtrar",
    }
    composer_action_labels = {
        "send a like", "attach a file", "post a sticker", "insert saved reply",
        "send", "enviar", "send message", "enviar un me gusta", "adjuntar un archivo",
    }

    max_x_seen = max(
        (int(b[2]) for el in els for b in [el.get("bounds") or []] if len(b) >= 4),
        default=1080,
    )
    compact_720 = 0 < max_x_seen <= 800
    left_pane_x = 345 if compact_720 else 440
    right_sidebar_x = 580 if compact_720 else 800
    max_pane_x = max(700, max_x_seen - 15) if compact_720 else 1050

    has_right_sidebar = any(
        (el.get("bounds") or [0])[0] >= right_sidebar_x
        and (el.get("label") or "").replace("\u200b", "").strip() in sidebar_markers
        for el in els
        if el.get("bounds")
    )
    composer_anchor_ys = [
        (el.get("bounds") or [0, 0])[1]
        for el in els
        if el.get("bounds")
        and len(el.get("bounds") or []) >= 2
        and (el.get("label") or "").replace("\u200b", "").strip().lower() in composer_action_labels
    ]

    best_input_key: tuple[int, int, int] | None = None
    best_input_bounds: list[int] = []
    for idx, el in enumerate(els):
        if el.get("role") != "input" or el.get("resource_id") == "url_bar":
            continue
        lbl = (el.get("label") or "").replace("\u200b", "").strip()
        low_lbl = lbl.lower()
        bounds = el.get("bounds") or []
        if low_lbl in excluded_input_labels or any(k in low_lbl for k in ("add label", "agregar etiqueta", "add note", "agregar nota")):
            continue
        if bounds and len(bounds) >= 2 and bounds[0] >= right_sidebar_x and bounds[1] < 1400:
            continue
        if bounds and len(bounds) >= 4 and bounds[2] <= left_pane_x and bounds[1] < 1400:
            continue

        score = 0
        y_pos = 0
        if bounds and len(bounds) >= 2:
            y_pos = int(bounds[1])
            if (left_pane_x - 20) <= bounds[0] < right_sidebar_x:
                score += 50
            if bounds[1] >= (950 if compact_720 else 1200):
                score += 40
            if bounds[1] >= (1200 if compact_720 else 1800):
                score += 10
            if any(0 <= (ay - bounds[1]) <= 120 or abs(ay - bounds[1]) <= 120 for ay in composer_anchor_ys):
                score += 60
        if any(k in low_lbl for k in ("reply", "message", "responder", "mensaje")):
            score += 35
        elif low_lbl == "":
            score += 10

        cand_key = (score, y_pos, idx)
        if best_input_key is None or cand_key > best_input_key:
            best_input_key = cand_key
            reply_ref = f"@{el.get('ref')}"
            best_input_bounds = list(bounds) if bounds else []

    composer_y = int(best_input_bounds[1]) if len(best_input_bounds) >= 2 and best_input_bounds[1] >= 400 else 2500
    default_hdr_x = 320 if compact_720 else 410
    header_min_x = (
        max(220 if compact_720 else 250, min(default_hdr_x, int(best_input_bounds[0]) - 30))
        if (best_input_bounds and len(best_input_bounds) >= 1 and (230 if compact_720 else 280) <= int(best_input_bounds[0]) < left_pane_x)
        else default_hdr_x
    )

    for el in els:
        role = el.get("role", "")
        lbl = (el.get("label") or "").replace("\u200b", "").strip()
        rid = el.get("resource_id", "")
        bounds = el.get("bounds") or []
        if role == "input" and rid != "url_bar":
            continue
        elif role == "image" and lbl.startswith("Seen by "):
            who = lbl.replace("Seen by ", "", 1).split(" at ")[0].strip()
            if _actor_names_match(who, page_name):
                seen_page = True
            else:
                seen_buyer = who
        elif (
            role in ("text", "button", "heading", "link")
            and lbl
            and len(lbl) >= 3
            and bounds
            and len(bounds) >= 2
            and lbl not in skip_labels
            and not lbl.lower().startswith(("http://", "https://", "linktw.in/", "linktwin.co/"))
            and lbl.lower() not in ("view comment.", "ver comentario.")
            and not lbl.startswith((
                "Open the home page",
                "Move to Done",
                "Suggested reply",
                "Remove from Follow up",
                "Mark as ",
                "All messages",
                "Meta symbol",
                "See ",
            ))
            and (
                (
                    bounds[0] >= header_min_x
                    and bounds[0] < max_pane_x
                    and (150 <= bounds[1] < 250 or (role == "heading" and 150 <= bounds[1] < left_pane_x))
                )
                or (
                    has_right_sidebar
                    and bounds[0] >= right_sidebar_x
                    and bounds[1] <= 265
                    and lbl not in sidebar_markers
                )
                or (
                    role == "button"
                    and left_pane_x <= bounds[0] <= (left_pane_x + 35)
                    and 150 <= bounds[1] < composer_y
                    and len(lbl) <= 60
                    and (len(bounds) < 4 or bounds[2] <= (left_pane_x + 80) or bounds[1] < left_pane_x)
                )
            )
        ):
            if lbl not in header_candidates:
                header_candidates.append(lbl)
        elif has_right_sidebar and bounds and len(bounds) >= 1 and bounds[0] >= right_sidebar_x:
            continue
        elif (role == "button" or (role == "text" and bounds and bounds[0] >= (120 if compact_720 else 170))) and lbl and (len(lbl) >= 3 or lbl.strip().lower() in ("si", "sí", "ok", "no") or any(em in lbl for em in ("👍", "🙏", "❤️", "👌"))):
            if role == "button" and bounds and len(bounds) >= 1 and (bounds[0] < left_pane_x or bounds[0] >= max_pane_x):
                continue
            if role == "text" and bounds:
                if bounds[0] >= max_pane_x:
                    continue
                if len(bounds) >= 4 and bounds[2] <= left_pane_x:
                    continue
            if bounds and len(bounds) >= 2 and bounds[1] >= composer_y:
                continue
            clean_lbl = lbl.replace("\u200b", "").strip()
            if conversation_qa.is_link_attachment_card(clean_lbl):
                has_link_card = True
                continue
            if (
                not clean_lbl
                or clean_lbl in skip_labels
                or conversation_qa.is_dom_noise_bubble(clean_lbl)
                or (seen_buyer and _actor_names_match(clean_lbl, seen_buyer))
                or any(_actor_names_match(clean_lbl, hc) for hc in header_candidates if len(hc.split()) >= 2)
                or (bounds and bounds[1] < 225)
                or (bounds and bounds[0] < 170)
            ):
                continue
            low = clean_lbl.lower()
            center_x = ((bounds[0] + bounds[2]) / 2.0) if len(bounds) >= 4 else 0.0
            is_right_aligned = (
                (len(bounds) >= 4 and (bounds[2] >= 900 or center_x >= 680))
                or (has_right_sidebar and bounds and 515 <= bounds[0] < 800)
            )
            is_outgoing = is_right_aligned or any(
                sig in low
                for sig in ("linktw.in/", "linktwin.co/", "amazon us", "amazon ee. uu.", "rootation berberine", "la página sale en inglés")
            )
            if is_outgoing:
                if clean_lbl not in page_messages:
                    page_messages.append(clean_lbl)
            else:
                if clean_lbl not in buyer_messages:
                    buyer_messages.append(clean_lbl)
            y_pos = int(bounds[1]) if (bounds and len(bounds) >= 2) else 0
            bubble_timeline.append(
                {
                    "sender": "page" if is_outgoing else "buyer",
                    "text": clean_lbl,
                    "y": y_pos,
                    "idx": len(bubble_timeline),
                }
            )

    bubble_timeline.sort(key=lambda b: (b["y"], b["idx"]))
    return {
        "seen_buyer": seen_buyer,
        "header_candidates": header_candidates,
        "seen_page": seen_page,
        "page_messages": page_messages,
        "buyer_messages": buyer_messages,
        "bubble_timeline": bubble_timeline,
        "has_link_card": has_link_card,
        "reply_ref": reply_ref,
    }


def _snapshot_is_truncated_right_pane(snap: dict[str, Any], active: dict[str, Any]) -> bool:
    """True when Android TreeCompressor capped /snapshot (~160 refs) before rendering right-pane Messenger thread."""
    els = snap.get("elements") or []
    if len(els) < 152:
        return False
    return bool(
        not active.get("reply_ref")
        and not active.get("seen_buyer")
        and not active.get("buyer_messages")
    )


def _search_inbox_for_buyer(snap: dict[str, Any], target_buyer: str, *, full_name: bool = False) -> dict[str, Any]:
    """Type target_buyer into left-pane Search (dismissing banner, scrolling into view, re-anchoring ref after tap zoom)."""
    buyer_q = (target_buyer or "").strip()
    if not buyer_q:
        return snap
    els = snap.get("elements") or []
    # Dismiss 'Connect to Instagram' banner ('Not now') if present so PEOPLE dropdown isn't pushed under the keyboard
    not_now = next(
        (
            el for el in els
            if el.get("role") == "button"
            and (el.get("label") or "").strip().lower() == "not now"
            and el.get("ref")
        ),
        None,
    )
    if not_now:
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": f"@{str(not_now['ref']).lstrip('@')}"}, timeout=8.0)
        time.sleep(0.7)
        snap = _snap_brave(ensure_open=False)
        els = snap.get("elements") or []
    search_el = next(
        (
            el for el in els
            if el.get("role") == "input"
            and el.get("resource_id") != "url_bar"
            and (el.get("label") or "").strip().lower() in ("search", "buscar")
            and (el.get("bounds") or [])
            and len(el.get("bounds") or []) >= 1
            and (el.get("bounds") or [999])[0] < 440
            and el.get("ref")
        ),
        None,
    )
    if search_el and full_name and len(search_el.get("bounds") or []) >= 4 and int(search_el["bounds"][1]) <= 245:
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "scroll", "value": "up"}, timeout=6.0)
        time.sleep(0.7)
        snap = _snap_brave(ensure_open=False)
        els = snap.get("elements") or []
        search_el = next(
            (
                el for el in els
                if el.get("role") == "input"
                and el.get("resource_id") != "url_bar"
                and (el.get("label") or "").strip().lower() in ("search", "buscar")
                and (el.get("bounds") or [])
                and len(el.get("bounds") or []) >= 1
                and (el.get("bounds") or [999])[0] < 440
                and el.get("ref")
            ),
            None,
        )
    if not search_el:
        return snap
    tokens = buyer_q.split()
    if full_name and len(tokens) >= 2:
        query = " ".join(tokens[:2])[:24]
    else:
        query = (tokens[0] if tokens else buyer_q)[:18]
    search_res_id = str(search_el.get("resource_id") or "").strip()
    target_ref = f"@{str(search_el['ref']).lstrip('@')}"
    _, _, _, tap_resp = _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": target_ref}, timeout=8.0)
    time.sleep(0.5)
    fresh_ref = target_ref
    if isinstance(tap_resp, dict):
        snap_txt = str(tap_resp.get("snapshot_text") or "")
        if snap_txt:
            m_ref = None
            if search_res_id:
                m_ref = re.search(rf"@(e\d+)\s+i\s+[^\n]*#{re.escape(search_res_id)}\b", snap_txt)
            if not m_ref:
                m_ref = re.search(r'@(e\d+)\s+i\s+"(?:Search|Buscar)"', snap_txt, re.I)
            if m_ref:
                fresh_ref = f"@{m_ref.group(1)}"
    # Keep submit=False when full_name=True so Meta keeps the PEOPLE · Messenger dropdown open instead of message-body search!
    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "type", "target": fresh_ref, "value": query, "submit": not full_name}, timeout=10.0)
    time.sleep(2.2)
    return _snap_brave(ensure_open=False)


def _filter_inbox_for_right_pane(snap: dict[str, Any], target_buyer: str = "") -> dict[str, Any]:
    """Collapse noisy left-pane thread list (Unread filter, then buyer Search) so right chat pane fits under 160 refs."""
    els = snap.get("elements") or []
    unread_btn = next(
        (
            el for el in els
            if el.get("role") == "button"
            and (el.get("label") or "").strip().lower() == "unread"
            and el.get("ref")
        ),
        None,
    )
    if unread_btn:
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": f"@{str(unread_btn['ref']).lstrip('@')}"}, timeout=8.0)
        time.sleep(2.0)
        snap = _snap_brave(ensure_open=False)
        els = snap.get("elements") or []

    if len(els) >= 152 and (target_buyer or "").strip():
        snap = _search_inbox_for_buyer(snap, target_buyer)
    return snap


def verify_header_lock(thread: dict[str, Any], expected_buyer: str, expected_preview: str = "") -> str:
    """Confirm target buyer identity on active chat pane before drafting/sending."""
    exp = expected_buyer.strip()
    if not exp:
        raise CloserSafetyAbort("HEADER-LOCK ABORT: No expected buyer name specified.")

    seen = (thread.get("seen_buyer") or "").strip()
    if seen:
        if _actor_names_match(seen, exp):
            return seen
        raise CloserSafetyAbort(f"HEADER-LOCK MISMATCH: Active thread shows '{seen}', expected '{exp}'.")

    # Fallback for brand-new unread buyers who have no "Seen by <Buyer>" receipt yet:
    # 1) Explicit name match (with accent-folding + truncated '...' support) in right-pane header candidates
    for cand in thread.get("header_candidates") or []:
        c = cand.strip()
        if _actor_names_match(c, exp):
            return c
    # 2) Strict long unique preview fallback ONLY when len(preview) >= 18 (blocks generic 'Precio'/'Hola' collisions!)
    prev_clean = re.sub(r"\s+", " ", (expected_preview or "").strip())
    if len(prev_clean) >= 18:
        prev_probe = _normalize_actor(prev_clean)[:32]
        matches = [
            msg for msg in (thread.get("buyer_messages") or [])
            if prev_probe and prev_probe in _normalize_actor(msg)
        ]
        if len(matches) == 1:
            return exp

    raise CloserSafetyAbort(f"HEADER-LOCK ABORT: Could not verify '{exp}' on active Brave thread (no Seen-by or right-pane header match).")


def _snap_brave(ensure_open: bool = False, navigate_inbox: bool = False) -> dict[str, Any]:
    if navigate_inbox:
        aid = _cur_aid()
        url = f"https://business.facebook.com/latest/inbox/all?asset_id={aid}"
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG, "url": url}, timeout=10.0)
        note_navigated_asset_id(aid)
        time.sleep(2.5)
    elif ensure_open:
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG}, timeout=6.0)
        time.sleep(0.8)
    ok, _, _, data = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
    return data if (ok and isinstance(data, dict)) else {"ok": False, "error": str(data)}


def _snap_screen_hash(snap_obj: dict[str, Any]) -> str:
    sh = str(snap_obj.get("screen_hash") or "").strip()
    if sh:
        return sh
    els_s = snap_obj.get("elements") or []
    sig = "|".join(
        f"{e.get('role', '')}:{(e.get('label') or '').strip()}:{e.get('bounds', '')}"
        for e in els_s
    )
    return hashlib.sha1(sig.encode("utf-8", errors="ignore")).hexdigest()[:16]


def scan_brave_inbox(
    ensure_open: bool = True,
    page_key: str = "",
    deep_unread: bool = True,
    max_scrolls: int = 2,
) -> dict[str, Any]:
    with _page_context(page_key):
        pk = _cur_page_key()
        aid = _cur_aid()
        pname = _cur_page()
        cache = _get_closer_cache(pk)
        unread_pass_used = False
        scrolls_performed = 0
        with _BRAVE_LOCK:
            snap = _snap_brave(ensure_open=ensure_open, navigate_inbox=False)
            url = extract_url_bar(snap) if snap.get("ok") else ""
            on_target_inbox = (
                snap.get("ok")
                and (snap.get("package") or "").lower() == BRAVE_PKG
                and "business.facebook.com/latest/inbox" in url
                and url_matches_asset_id(url, aid)
            )
            if ensure_open and not on_target_inbox:
                snap = _snap_brave(navigate_inbox=True)
                # Poll up to 8s for Meta Business Suite React SPA + Instagram banner to finish layout shift
                for _ in range(5):
                    if parse_inbox_threads(snap, asset_id=aid, page_name=pname):
                        time.sleep(1.8)
                        snap = _snap_brave(ensure_open=False)
                        break
                    time.sleep(1.5)
                    snap = _snap_brave(ensure_open=False)

            assert_brave_valid(snap)
            verified_aid = verify_asset_id(snap, aid)
            rates = get_rate_stats("direct_dm", asset_id=verified_aid)
            threads = parse_inbox_threads(snap, rates["recent_buyers_24h"], asset_id=verified_aid, page_name=pname)
            active = parse_active_thread(snap, pname)

            # If Brave is showing a single-thread view (0 inbox rows), swipe right once; if still 0, navigate to clean inbox/all URL
            if not threads:
                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "swipe", "direction": "right"}, timeout=6.0)
                time.sleep(0.8)
                snap2 = _snap_brave(ensure_open=False)
                if snap2.get("ok"):
                    snap = snap2
                    threads = parse_inbox_threads(snap, rates["recent_buyers_24h"], asset_id=verified_aid, page_name=pname)
            if not threads and ensure_open:
                snap = _snap_brave(navigate_inbox=True)
                for _ in range(5):
                    threads = parse_inbox_threads(snap, rates["recent_buyers_24h"], asset_id=verified_aid, page_name=pname)
                    if threads:
                        time.sleep(1.8)
                        snap = _snap_brave(ensure_open=False)
                        threads = parse_inbox_threads(snap, rates["recent_buyers_24h"], asset_id=verified_aid, page_name=pname)
                        break
                    time.sleep(1.5)
                    snap = _snap_brave(ensure_open=False)
                assert_brave_valid(snap)
                verified_aid = verify_asset_id(snap, aid)

            # Tag initial All-messages rows: top 6 visible -> fresh, >= 6 -> below_top backlog
            seen_map: dict[str, dict[str, Any]] = {}
            for idx, t in enumerate(threads):
                row_pos = int(t.pop("_inbox_pos", idx)) if "_inbox_pos" in t else idx
                if row_pos < 6:
                    t["discovery_source"] = "top_visible"
                    t["is_backlog"] = False
                else:
                    t["discovery_source"] = "below_top"
                    t["is_backlog"] = True
                t.setdefault("is_unread", False)
                nk = _normalize_actor(t["buyer"]) or t["buyer"].strip().lower()
                if nk and nk not in seen_map:
                    seen_map[nk] = t

            def _actionable_cnt(items: list[dict[str, Any]]) -> int:
                return sum(1 for x in items if x.get("needs_reply") and int(x.get("score") or 0) >= 65)

            pending_actionable = _actionable_cnt(threads)
            els = snap.get("elements") or []
            last_snap = snap

            if deep_unread and pending_actionable < 3:
                # 1. Unread Filter Pass
                unread_btn = next(
                    (
                        el for el in els
                        if el.get("role") == "button"
                        and (el.get("label") or "").replace("\u200b", "").strip().lower() == "unread"
                        and el.get("ref")
                        and (not el.get("bounds") or (el.get("bounds") or [0])[0] < 460)
                    ),
                    None,
                )
                if unread_btn:
                    _http_json(
                        "POST",
                        f"{PHONE_STATION_URL}/act",
                        {"action": "tap", "target": f"@{str(unread_btn['ref']).lstrip('@')}"},
                        timeout=8.0,
                    )
                    time.sleep(2.0)
                    snap_u = _snap_brave(ensure_open=False)
                    assert_brave_valid(snap_u)
                    verified_aid = verify_asset_id(snap_u, aid)
                    unread_pass_used = True
                    last_snap = snap_u
                    unread_threads = parse_inbox_threads(
                        snap_u,
                        rates["recent_buyers_24h"],
                        asset_id=verified_aid,
                        page_name=pname,
                    )
                    for ut in unread_threads:
                        ut.pop("_inbox_pos", None)
                        nk = _normalize_actor(ut["buyer"]) or ut["buyer"].strip().lower()
                        if nk in seen_map:
                            seen_map[nk]["is_unread"] = True
                        elif nk:
                            ut["discovery_source"] = "unread_filter"
                            ut["is_backlog"] = True
                            ut["is_unread"] = True
                            threads.append(ut)
                            seen_map[nk] = ut
                    pending_actionable = _actionable_cnt(threads)

                # 2. Bounded Deep Scroll Pass (only when len(els) >= 20 and pending < 3)
                if pending_actionable < 3 and max_scrolls > 0 and len(els) >= 20:
                    last_hash = _snap_screen_hash(last_snap)
                    for _ in range(int(max_scrolls)):
                        ok_sc, _, _, sc_res = _http_json(
                            "POST",
                            f"{PHONE_STATION_URL}/act",
                            {"action": "scroll", "direction": "down", "x": 220, "y": 900},
                            timeout=8.0,
                        )
                        if not ok_sc or (isinstance(sc_res, dict) and sc_res.get("ok") is False):
                            _http_json(
                                "POST",
                                f"{PHONE_STATION_URL}/act",
                                {"action": "scroll", "direction": "down"},
                                timeout=8.0,
                            )
                        scrolls_performed += 1
                        time.sleep(1.2)
                        snap_s = _snap_brave(ensure_open=False)
                        assert_brave_valid(snap_s)
                        verified_aid = verify_asset_id(snap_s, aid)
                        cur_hash = _snap_screen_hash(snap_s)
                        if cur_hash == last_hash:
                            break
                        last_hash = cur_hash
                        scroll_threads = parse_inbox_threads(
                            snap_s,
                            rates["recent_buyers_24h"],
                            asset_id=verified_aid,
                            page_name=pname,
                        )
                        for st in scroll_threads:
                            st.pop("_inbox_pos", None)
                            nk = _normalize_actor(st["buyer"]) or st["buyer"].strip().lower()
                            if nk and nk not in seen_map:
                                st["discovery_source"] = "deep_scroll"
                                st["is_backlog"] = True
                                st.setdefault("is_unread", False)
                                threads.append(st)
                                seen_map[nk] = st
                        pending_actionable = _actionable_cnt(threads)
                        if pending_actionable >= 3:
                            break

            threads.sort(key=lambda t: (0 if t["needs_reply"] else 1, -int(t.get("score") or 0)))

        # Enrich each scanned lead with persistent Buyer Memory, Recurring Persona & Human-Takeover Auto-Mute
        enriched_threads: list[dict[str, Any]] = []
        for t in threads:
            replied_prev = _is_replied_preview(t["preview"], page_name=pname)
            b_norm = _normalize_actor(t["buyer"]) or t["buyer"].lower()
            is_manual_reply = replied_prev and (t["buyer"].lower() not in rates["recent_buyers_24h"] and b_norm not in rates["recent_buyers_24h"])
            prof = buyer_memory.ingest_buyer_touchpoint(
                t["buyer"],
                inbound_messages=[] if replied_prev else [t["preview"]],
                outbound_messages=[t["preview"].split(":", 1)[1].strip()] if (replied_prev and ":" in t["preview"]) else [],
                manual_human_detected=is_manual_reply,
                page_key=pk,
            )
            t["page_key"] = pk
            t["asset_id"] = verified_aid
            t["persona_id"] = prof.get("persona_id", "curious_general")
            t["persona_badge"] = prof.get("persona_badge", "Curious")
            t["persona_label"] = prof.get("persona_label", "General Fan")
            t["city_state"] = prof.get("city_state", "")
            t["is_returning"] = bool(prof.get("is_returning"))
            t["total_outbound"] = int(prof.get("total_outbound") or 0)
            t["objections"] = list(prof.get("objections") or [])
            t["human_muted"] = bool(prof.get("human_muted"))
            t["vip_alert"] = prof.get("vip_alert", "")
            t["notes"] = prof.get("notes", [])
            lane_code, lane_rank = classify_priority_lane(t)
            t["priority_lane"] = lane_code
            t["priority_rank"] = lane_rank
            if lane_code == "P0_HOLD" and t["vip_alert"] and buyer_memory.is_p0_human_hold_alert(t["vip_alert"], t.get("preview", "")):
                t["reason"] = f"P0 Hold 24h ({t['vip_alert']})"
            elif t["human_muted"]:
                t["reason"] = "Human takeover mute (30m)"
            enriched_threads.append(t)
        threads = enriched_threads

        _ledger_record_scan_items(pk, verified_aid, "direct_dm", threads)

        cache["last_scan_ts"] = time.time()
        cache["asset_verified"] = verified_aid
        cache["leads"] = threads

        hot_cnt = sum(1 for t in threads if t["needs_reply"] and t["tier"] == "hot")
        pending_cnt = sum(1 for t in threads if t["needs_reply"])
        backlog_pending_cnt = sum(1 for t in threads if t["needs_reply"] and t.get("is_backlog"))
        fresh_pending_cnt = sum(1 for t in threads if t["needs_reply"] and not t.get("is_backlog"))
        return {
            "ok": True,
            "page_key": pk,
            "page_name": pname,
            "asset_id_verified": verified_aid,
            "threads_total": len(threads),
            "pending_count": pending_cnt,
            "hot_count": hot_cnt,
            "leads": threads,
            "active_thread_buyer": active.get("seen_buyer") or "",
            "unread_pass_used": unread_pass_used,
            "scrolls_performed": scrolls_performed,
            "backlog_pending_count": backlog_pending_cnt,
            "fresh_pending_count": fresh_pending_cnt,
        }


def extract_profile_sidebar_bio(snap: dict[str, Any], buyer_name: str) -> str:
    """Read visible customer metadata from Meta Business Suite right-hand profile column (zero scraping)."""
    els = snap.get("elements") or []
    facts: list[str] = []
    skip_ui = {
        "Outcomes", "Activity", "Recommended", "Lead stage", "Mark as lead",
        "Order status", "Clear status", "Select option", "Meta AI business assistant",
    }
    for el in els:
        lbl = (el.get("label") or "").replace("\u200b", "").strip()
        bounds = el.get("bounds") or []
        if not lbl or len(lbl) < 4 or lbl in skip_ui:
            continue
        # Right sidebar info cues or explicit Facebook profile metadata strings
        if any(lbl.startswith(p) for p in ("Lives in ", "From ", "Works at ", "Studied at ", "Followed by ", "Local time", "Gender", "Language")):
            if lbl not in facts:
                facts.append(lbl)
        elif bounds and bounds[0] >= 1050 and len(lbl) <= 120 and "Track key business outcomes" not in lbl and lbl != buyer_name:
            if el.get("role") == "text" and lbl not in facts:
                facts.append(lbl)
    return " · ".join(facts[:5])


def enrich_active_buyer_profile(buyer: str, page_key: str = "") -> dict[str, Any]:
    """Rate-limited human-paced profile context capture from Brave Business Suite sidebar."""
    with _page_context(page_key):
        pk = _cur_page_key()
        cache = _get_closer_cache(pk)
        now = time.time()
        wait_left = 15.0 - (now - float(cache.get("last_enrich_ts") or 0.0))
        if wait_left > 0:
            return {"ok": False, "error": f"Human-pace cooldown active — wait {int(wait_left) + 1}s before next profile check"}

        with _BRAVE_LOCK:
            snap = _snap_brave(ensure_open=False)
            assert_brave_valid(snap)
            verify_asset_id(snap, _cur_aid())
            cache["last_enrich_ts"] = now

            bio = extract_profile_sidebar_bio(snap, buyer)
            active = parse_active_thread(snap, _cur_page())

        prof = buyer_memory.ingest_buyer_touchpoint(
            buyer,
            inbound_messages=active.get("buyer_messages") or [],
            outbound_messages=active.get("page_messages") or [],
            profile_bio=bio or "Profile inspected in Meta Business Suite",
            page_key=pk,
        )
        return {
            "ok": True,
            "page_key": pk,
            "buyer": buyer,
            "extracted_bio": bio or "No public city/bio shown in Business Suite sidebar (conversation signals saved)",
            "profile": prof,
        }


_COMPOSER_PLACEHOLDER_HINTS = (
    "reply in messenger",
    "write a reply",
    "write a message",
    "type a message",
    "responder",
    "escribe un mensaje",
    "escribe una respuesta",
    "search",
    "buscar",
)


def _is_placeholder_input_label(lbl: str) -> bool:
    low = (lbl or "").replace("\u200b", "").strip().lower()
    if not low:
        return True
    return any(h in low for h in _COMPOSER_PLACEHOLDER_HINTS)


DM_TURN1_MAX_CHARS = 245
DM_OBJECTION_MAX_CHARS = 280
DM_MULTITURN_MAX_CHARS = 230
DM_LATAM_MAX_CHARS = 180
NUDGE_MAX_CHARS = 235

_OBJECTION_BUDGET_RE = re.compile(
    r"\b("
    r"no\s+tengo\s+tarjeta|sin\s+tarjeta|tarjeta|efectivo|cash|gift\s*card|"
    r"walmart|walgreens|cvs|7-eleven|oxxo|pago|pagar|"
    r"telefono|llamar|llamada|whatsapp|numero\s+de\s+contacto|"
    r"dosis|cuantas|como\s+se\s+toma|como\s+se\s+toman|"
    r"envio|envian|envia|llega|tarda|seguro|segura|confiable"
    r")\b",
    re.I,
)
_PHONE_QUESTION_RE = re.compile(
    r"\b(telefono|\btlf\b|\bcel\b|llamar|llamada|whatsapp|wasap|\bwsp\b|numero\s+(?:de\s+)?(?:telefono|contacto)|por\s+telefono)\b",
    re.I,
)


def classify_dm_copy_budget(
    buyer_text: str,
    *,
    is_latam: bool = False,
    prior_outbound_count: int = 0,
) -> tuple[str, int]:
    """Select the sales-optimal character budget tier for a closer DM or C2DM reply."""
    if is_latam:
        return ("latam", DM_LATAM_MAX_CHARS)
    norm = _fold_text(buyer_text)
    if norm and _OBJECTION_BUDGET_RE.search(norm):
        return ("objection", DM_OBJECTION_MAX_CHARS)
    if int(prior_outbound_count or 0) >= 1:
        return ("multiturn", DM_MULTITURN_MAX_CHARS)
    return ("turn1_standard", DM_TURN1_MAX_CHARS)


def _find_safe_sentence_cut(text: str, limit: int) -> int:
    """Return index right after the last clean sentence boundary <= limit, ignoring 'EE. UU.' / 'U.S.' dots."""
    best = -1
    for m in re.finditer(r"[.!?](?=\s|$)", text[:limit]):
        pos = m.start()
        ch = m.group(0)
        if ch == ".":
            prefix = text[max(0, pos - 4) : pos + 1].upper()
            if prefix.endswith(("EE.", "UU.", "U.", "S.", "SR.", "SRA.", "DR.")):
                continue
        best = pos + 1
    return best


def _strip_gendered_vocatives(text: str) -> str:
    """Remove gendered/patronizing vocatives (amiga/amigo/compa/mija/mijo/hijo/corazón/mi vida) without touching buyer names."""
    s = text
    s = re.sub(
        r"(?i)\b(hola|qu[eé]\s+tal|buenos\s+d[ií]as|buenas\s+tardes|buenas\s+noches)\s+(?:amig[oa]|compa|mij[oa]|hijo|coraz[oó]n|mi\s+vida)\b",
        r"\1",
        s,
    )
    s = re.sub(r"(?i)(?:,\s*|\s+)(?:amig[oa]|compa|mij[oa]|hijo|coraz[oó]n|mi\s+vida)(?=\s*[,!.\?]|$)", "", s)
    s = re.sub(r"(?i)\b(?:amig[oa]|compa|mij[oa]|hijo|coraz[oó]n|mi\s+vida)\s*[,!]\s*", "", s)
    return s


def enforce_concise_closer_copy(
    text: str,
    bio_link: str,
    *,
    max_chars: int = DM_TURN1_MAX_CHARS,
    strip_unasked_phone: bool = True,
    gender_neutral: bool = True,
) -> str:
    """Strip AI filler, unasked phone clauses, and gendered vocatives while preserving exact URL within max_chars."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    url = (bio_link or "").strip()
    body = clean
    if url:
        body = re.sub(re.escape(url), "", body, flags=re.I).strip(" :-–—\n\t")

    # 1. Strip robotic filler openers (preserve any closing '!' from the preceding greeting!)
    body = re.sub(
        r"(?i)(?:¡\s*)?qu[eé]\s+(?:bueno|alegr[ií]a|gusto)\s+saludarte(?:\s+de\s+nuevo)?\s+por\s+aqu[ií]"
        r"(?:\s*,\s*(?:amig[oa]|compa|mij[oa]|coraz[oó]n))?\s*[!.,:\s]*",
        " ",
        body,
    )
    body = re.sub(
        r"(?i)(?:¡\s*)?(?:muchas\s+)?gracias\s+por\s+(?:escribirnos|saludarnos)\s+por\s+aqu[ií]\s*[!.,:\s]*",
        " ",
        body,
    )

    # 2. Gender-neutral vocative cleanup
    if gender_neutral:
        body = _strip_gendered_vocatives(body)

    # 3. Strip unasked phone-sales disclaimer clauses
    if strip_unasked_phone:
        body = re.sub(
            r"(?i)(?:,\s*|\s*\(\s*|\s+)(?:y\s+|ni\s+)?"
            r"(?:sin\s+venta(?:\s+por)?\s+tel[eé]fon[oa]|sin\s+venta\s+telef[oó]nica|"
            r"no\s+(?:vendemos|hay\s+venta)\s+por\s+tel[eé]fon[oa](?:\s+ni\s+en\s+farmacias(?:\s+locales)?)?)"
            r"(?=\s*[,.)!]|$)",
            "",
            body,
        )

    # 4. Clean punctuation / empty parens / whitespace
    def _tidy(s: str) -> str:
        s = re.sub(r"\(\s*[,;:\s]*\)", "", s)
        s = re.sub(r"\(\s*[,;:\s]+", "(", s)
        s = re.sub(r"[,;:\s]+\)", ")", s)
        s = re.sub(r"\s+([,.;:!?])", r"\1", s)
        s = re.sub(r"([,.;:])\s*[,;]+\s*", r"\1 ", s)
        s = re.sub(r"¡\s*!", "", s)
        s = re.sub(r"^[,.;:\s]+", "", s)
        s = re.sub(r"\s{2,}", " ", s).strip()
        return s

    body = _tidy(body)
    budget = max(60, int(max_chars) - (len(url) + 1 if url else 0))

    # 5. Progressive lossless compression if still over budget
    if len(body) > budget:
        compressions = [
            (r"(?i)\bun\s+suplemento\s+diario\s+sin\s+az[uú]car\s+de\s+berberina\s+con\s+canela\s+de\s+Ceil[aá]n\b", "gomitas sin azúcar de berberina y canela de Ceilán"),
            (r"(?i)\bsuplemento\s+diario\s+sin\s+az[uú]car\s+de\s+berberina\s+con\s+canela\s+de\s+Ceil[aá]n\b", "gomitas sin azúcar de berberina y canela de Ceilán"),
            (r"(?i)\bun\s+suplemento\s+diario\s+sin\s+az[uú]car\s+de\s+berberina\s+con\s+canela\b", "gomitas sin azúcar de berberina y canela"),
            (r"(?i)\bsuplemento\s+diario\s+sin\s+az[uú]car\s+de\s+berberina\s+con\s+canela\b", "gomitas sin azúcar de berberina y canela"),
            (r"(?i)\s*para\s+apoyar\s+tu\s+rutina(?:\s+diaria)?(?:\s+de\s+bienestar)?\b", ""),
            (r"(?i)\s*para\s+que\s+la[s]?\s+(?:reconozcas|ubiques)\s+f[aá]cil\b", ""),
            # NEVER strip "de Ceilán" — 44.6% of buyers specifically verify Ceylon Cinnamon + 0g sugar!
            (r"(?i)\bpuedes\s+verlas\s+y\s+pedirlas\s+en\b", "en"),
            (r"(?i)\b(?:salen|aparece(?:n)?)\s+en\s+ingl[eé]s\s+como\b", "en inglés:"),
            (r"(?i)\(\s*2\s+gomitas\s+(?:en\s+la\s+cena|al\s+d[ií]a\s+con\s+(?:la\s+)?comida(?:\s+fuerte|\s+principal)?)\s*\)", "(2 al día)"),
            (r"(?i)\(\s*2\s+al\s+d[ií]a\s+con\s+(?:la\s+|tu\s+)?comida(?:\s+fuerte|\s+principal)?\b", "(2 al día"),
            (r"(?i)\s+en\s+la\s+p[aá]gina\s+de\s+Amazon\b", " en Amazon"),
            (r"(?i)\b[uú]nicamente\s+por\s+Amazon\b", "solo en Amazon"),
            (r"(?i)\bde\s+venta\s+[uú]nicamente\s+en\b", "solo en"),
        ]
        for pat, rep in compressions:
            if len(body) <= budget:
                break
            body = _tidy(re.sub(pat, rep, body))

    # 6. Clean boundary trim if still over budget
    if len(body) > budget:
        had_amazon = "amazon" in body.lower()
        sent_end = _find_safe_sentence_cut(body, budget)
        cand = body[:sent_end].strip() if sent_end >= int(budget * 0.55) else ""
        if cand and (not had_amazon or "amazon" in cand.lower()):
            body = cand
        else:
            cut = body[:budget]
            last_sp = cut.rfind(" ")
            cand = (cut[:last_sp] if last_sp >= int(budget * 0.45) else cut).rstrip(" ,;:-–—(")
            if cand.count("(") > cand.count(")"):
                last_open = cand.rfind("(")
                if last_open >= int(budget * 0.45):
                    cand = cand[:last_open].rstrip(" ,;:-–—")
                else:
                    cand = cand.rstrip(" ,;:") + ")"
            if had_amazon and "amazon" not in cand.lower():
                suffix = " en Amazon EE. UU."
                keep = max(30, budget - len(suffix) - 1)
                sub = cand[:keep]
                sp2 = sub.rfind(" ")
                cand = (sub[:sp2] if sp2 > 20 else sub).rstrip(" ,;:-–—(") + suffix
            if not url and cand and cand[-1] not in ".!?":
                cand += "."
            body = cand

    # Clean broken dangling colon before question mark (e.g., "aquí: ¿De qué ciudad..." -> "aquí. ¿De qué ciudad...")
    body = re.sub(r":\s*(?=[¿?])", ". ", body)
    body = body.rstrip(" :-–—\t") if url else body.rstrip(" :-–—\t")
    if not url and body and body[-1] not in ".!?":
        body = body + "."
    return f"{body} {url}".strip() if url else body


def fit_reply_within_limit(text: str, bio_link: str, max_chars: int = 410) -> str:
    """Deterministically fit an AI reply within Meta's 420-char cap while preserving the exact 150% Bio URL."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    url = (bio_link or "").strip()
    if len(clean) <= max_chars and (not url or url.lower() in clean.lower()):
        return clean
    body = clean
    if url:
        body = re.sub(re.escape(url), "", body, flags=re.I).strip(" :-–—\n\t")
    budget = max(80, max_chars - (len(url) + 1 if url else 0))
    if len(body) > budget:
        cut = body[:budget]
        # Prefer ending cleanly on a sentence boundary (., !, ?) in the second half of budget
        last_sent = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
        if last_sent >= int(budget * 0.55):
            body = cut[: last_sent + 1].strip()
        else:
            last_sp = cut.rfind(" ")
            body = (cut[:last_sp] if last_sp >= int(budget * 0.5) else cut).rstrip(" ,;:-") + "."
    return f"{body} {url}".strip() if url else body


def verify_dm_post_send(post_els: list[dict[str, Any]], clean_text: str, bio_link: str) -> tuple[bool, dict[str, Any]]:
    """Zero-trust post-send delivery check immune to static Search/placeholder input false negatives."""
    like_restored = any((e.get("label") or "").strip().lower() == "send a like" for e in post_els)
    send_still_visible = any(
        e.get("role") == "button" and (e.get("label") or "").strip().lower() in ("send", "enviar", "send message")
        for e in post_els
    )
    bio_slug = (bio_link or "").lower().split("://", 1)[-1].rstrip("/")
    prefix = (clean_text or "")[:22].strip().lower()
    bubble_found = any(
        ((bio_slug and bio_slug in (e.get("label") or "").lower()) or (prefix and prefix in (e.get("label") or "").lower()))
        and e.get("role") != "input"
        for e in post_els
    )
    draft_probe = (clean_text or "")[:16].strip().lower()
    draft_still_in_input = False
    composer_has_draft = False
    has_non_url_input = False
    for e in post_els:
        if e.get("role") != "input" or e.get("resource_id") == "url_bar":
            continue
        lbl = (e.get("label") or "").replace("\u200b", "").strip()
        low = lbl.lower()
        bounds = e.get("bounds") or []
        if low in ("search", "buscar", "add label", "agregar etiqueta", "add note", "agregar nota", "filter", "filtrar"):
            continue
        if any(k in low for k in ("add label", "agregar etiqueta", "add note", "agregar nota")):
            continue
        if bounds and len(bounds) >= 2 and bounds[0] >= 800 and bounds[1] < 1400:
            continue
        has_non_url_input = True
        if _is_placeholder_input_label(lbl):
            continue
        composer_has_draft = True
        if (draft_probe and draft_probe in low) or (bio_slug and bio_slug in low):
            draft_still_in_input = True
            break
    composer_cleared = (like_restored or has_non_url_input) and (not draft_still_in_input) and (not composer_has_draft) and (not send_still_visible)
    sent_ok = bool(composer_cleared or bubble_found)
    return sent_ok, {
        "like_restored": like_restored,
        "composer_cleared": composer_cleared,
        "composer_has_draft": composer_has_draft,
        "draft_still_in_input": draft_still_in_input,
        "bubble_found": bubble_found,
        "send_still_visible": send_still_visible,
    }


def _lint_dm_with_bio(
    text: str,
    *,
    allow_no_link: bool = False,
    required_link: str = "",
) -> tuple[bool, list[str]]:
    if allow_no_link:
        return block2_ai.lint_sofia_text(text, require_amazon=False, forbid_urls=True)
    ok, issues = block2_ai.lint_sofia_text(text, require_amazon=True, forbid_urls=False)
    bio = (required_link or "").strip() or _cur_dm_link()
    bio_slug = bio.lower().split("://", 1)[-1].rstrip("/")
    if bio_slug and bio_slug not in (text or "").lower():
        issues = list(issues) + [f"Missing required bio link ({bio})"]
        ok = False
    return ok, issues


_NON_US_LATAM_TERMS = (
    "republica dominicana",
    "rep. dominicana",
    "rep dominicana",
    "santo domingo",
    "ciudad de mexico",
    "estado de mexico",
    "ciudad juarez",
    "buenos aires",
    "san salvador",
    "del salvador",
    "el salvador",
    "salvadoreno",
    "salvadorena",
    "costa rica",
    "guadalajara",
    "tegucigalpa",
    "barranquilla",
    "monterrey",
    "michoacan",
    "guanajuato",
    "chihuahua",
    "queretaro",
    "cajamarca",
    "guatemala",
    "argentina",
    "venezuela",
    "nicaragua",
    "guayaquil",
    "cartagena",
    "hermosillo",
    "barcelona",
    "maracaibo",
    "montevideo",
    "veracruz",
    "colombia",
    "colonbia",
    "colomvia",
    "medellin",
    "honduras",
    "onduras",
    "paraguay",
    "santiago",
    "asuncion",
    "acapulco",
    "mazatlan",
    "culiacan",
    "cd juarez",
    "tijuana",
    "jalisco",
    "yucatan",
    "chiapas",
    "sinaloa",
    "ecuador",
    "ecuadol",
    "bolivia",
    "uruguay",
    "managua",
    "caracas",
    "morelia",
    "salvador",
    "salbador",
    "oaxaca",
    "puebla",
    "cancun",
    "sonora",
    "merida",
    "bogota",
    "panama",
    "mexico",
    "mejico",
    "venezuela",
    "benesuela",
    "guatemale",
    "dominicana",
    "espana",
    "madrid",
    "toluca",
    "habana",
    "monteria",
    "bucaramanga",
    "pereira",
    "santa marta",
    "cucuta",
    "ibague",
    "manizales",
    "villavicencio",
    "sincelejo",
    "valledupar",
    "san luis potosi",
    "aguascalientes",
    "saltillo",
    "torreon",
    "reynosa",
    "matamoros",
    "nuevo laredo",
    "tampico",
    "campeche",
    "zacatecas",
    "pachuca",
    "cuernavaca",
    "xalapa",
    "villahermosa",
    "mexicali",
    "ensenada",
    "puerto vallarta",
    "playa del carmen",
    "san pedro sula",
    "la ceiba",
    "cochabamba",
    "arequipa",
    "cusco",
    "cuzco",
    "chiclayo",
    "valparaiso",
    "punta cana",
    "barquisimeto",
    "sevilla",
    "malaga",
    "bilbao",
    "zaragoza",
    "brasil",
    "brazil",
    "sao paulo",
    "rio de janeiro",
    "edomex",
    "la paz",
    "quito",
    "chile",
    "cdmx",
    "lima",
    "peru",
    "cuba",
    "cali",
)
_US_LOCATION_TERMS = (
    "estados unidos",
    "en el norte",
    "north carolina",
    "norte carolina",
    "nor carolina",
    "carolina del norte",
    "south carolina",
    "carolina del sur",
    "santa clara",
    "los angeles",
    "san diego",
    "houston",
    "dallas",
    "san antonio",
    "austin",
    "el paso",
    "miami",
    "orlando",
    "atlanta",
    "phoenix",
    "las vegas",
    "fresno",
    "new jersey",
    "nueva jersey",
    "new mexico",
    "nuevo mexico",
    "puerto rico",
    "nueva york",
    "new york",
    "pennsylvania",
    "pensilvania",
    "massachusetts",
    "connecticut",
    "california",
    "washington",
    "minnesota",
    "wisconsin",
    "tennessee",
    "louisiana",
    "luisiana",
    "kissimmee",
    "carolina",
    "illinois",
    "michigan",
    "maryland",
    "oklahoma",
    "kentucky",
    "colorado",
    "missouri",
    "arizona",
    "georgia",
    "florida",
    "chicago",
    "virginia",
    "indiana",
    "alabama",
    "nevada",
    "oregon",
    "kansas",
    "texas",
    "utah",
    "ohio",
    "ee. uu.",
    "ee.uu.",
    "eeuu",
    "u.s.",
    "usa",
)


def _fold_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def detect_non_us_latam(text: str) -> str:
    """Detect explicit non-US Spanish countries/cities unless a US location is also mentioned."""
    norm = _fold_text(text)
    if not norm:
        return ""
    for us_term in _US_LOCATION_TERMS:
        if "." in us_term:
            if us_term in norm:
                return ""
        elif re.search(rf"\b{re.escape(us_term)}\b", norm):
            return ""
    for loc in _NON_US_LATAM_TERMS:
        if re.search(rf"\b{re.escape(loc)}\b", norm):
            return loc
    return ""


_POLITE_CLOSING_TOKENS = (
    "gracias por la informacion",
    "gracias por la info",
    "muchas gracias",
    "muchisimas gracias",
    "mil gracias",
    "ok gracias",
    "okey gracias",
    "okay gracias",
    "ok grasias",
    "okey grasias",
    "okay grasias",
    "dios te bendiga",
    "dios los bendiga",
    "muy amable",
    "le agradezco",
    "le agradesco",
    "se lo agradezco",
    "se lo agradesco",
    "thank you",
    "thanks",
    "amen",
    "okis gracias",
    "okis",
    "gracias",
    "grasias",
    "gracia",
    "grax",
    "bendiciones",
    "perfecto",
    "excelente",
    "entendido",
    "esta bien",
    "ta bien",
    "muy bien",
    "de nada",
    "saludos",
    "genial",
    "listo",
    "claro",
    "bueno",
    "okey",
    "okay",
    "sale",
    "vale",
    "ok",
)
_CLOSING_DISQUALIFIER_RE = re.compile(
    r"[?¿]|\b("
    r"cuanto|precio|costo|cuesta|vale\s+cuanto|link|enlace|donde|como|dosis|"
    r"toma|toman|tarjeta|efectivo|cash|envio|envian|pedido|pedir|comprar|"
    r"ordenar|quiero|necesito|sirve|sirven|azucar|ingrediente|frasco|tienda|"
    r"amazon|telefono|numero|familia|casillero|estados\s+unidos|eeuu|usa|"
    r"duda|pregunta|cuando|llega|llego|llegaron|reembolso|devolucion|cancelar"
    r")\b",
    re.I,
)
_EXPLICIT_LINK_REQUEST_RE = re.compile(
    r"\b("
    r"link|enlace|donde\s+(?:lo\s+|las\s+)?compro|donde\s+se\s+compra|"
    r"como\s+(?:lo\s+|las\s+)?compro|como\s+(?:lo\s+|las\s+)?pido|"
    r"pasamelo|pasame|mandamelo|mandame|enviamelo|enviame|comparteme|"
    r"no\s+veo\s+el\s+(?:link|enlace)|no\s+me\s+sale\s+el\s+(?:link|enlace)|"
    r"volver\s+a\s+enviar|otra\s+vez\s+el\s+enlace"
    r")\b",
    re.I,
)


def is_polite_closing_message(text: str) -> bool:
    """Detect short polite thank-you/acknowledgment closings (e.g. 'Okey grasias', 'Ok gracias', '👍')."""
    raw = (text or "").strip()
    if not raw or len(raw) > 60:
        return False
    norm = _fold_text(raw)
    if _CLOSING_DISQUALIFIER_RE.search(norm):
        return False
    if any(em in raw for em in ("👍", "🙏", "❤️", "👌", "😊", "🙌", "💐")) and len(norm) <= 20:
        return True
    cleaned = re.sub(r"[^a-z0-9\s]", " ", norm)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or len(cleaned) > 48:
        return False
    for tok in _POLITE_CLOSING_TOKENS:
        if cleaned == tok or re.search(rf"\b{re.escape(tok)}\b", cleaned):
            return True
    return False


def _count_db_link_sends(
    buyer_name: str,
    asset_id: str = "",
    *,
    db_path: Path | None = None,
    window_sec: float = 72.0 * 3600.0,
) -> int:
    """Count verified link-bearing DMs/C2DMs already sent to this buyer in the last 72h (SQLite)."""
    bname = (buyer_name or "").strip()
    if not bname:
        return 0
    b_norm = _normalize_actor(bname)
    aid = str(asset_id or "").strip()
    since = time.time() - float(window_sec)
    try:
        conn = init_db(db_path)
        try:
            if aid:
                rows = conn.execute(
                    "SELECT buyer_name, reply_text FROM brave_sends WHERE verified = 1 AND asset_id = ? AND ts >= ? ORDER BY ts DESC LIMIT 120",
                    (aid, since),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT buyer_name, reply_text FROM brave_sends WHERE verified = 1 AND ts >= ? ORDER BY ts DESC LIMIT 120",
                    (since,),
                ).fetchall()
        finally:
            conn.close()
    except Exception:
        return 0
    cnt = 0
    for r_buyer, r_text in rows:
        if _normalize_actor(str(r_buyer or "")) == b_norm or _actor_names_match(str(r_buyer or ""), bname):
            if conversation_qa.URL_DETECT_RE.search(str(r_text or "")):
                cnt += 1
    return cnt


def _page_already_sent_link(
    page_messages: list[str] | None,
    dm_link: str = "",
    *,
    has_link_card: bool = False,
    buyer_name: str = "",
    asset_id: str = "",
    db_path: Path | None = None,
) -> bool:
    """Return True if our page already sent the Amazon/LinkTw.in URL earlier in DOM, collapsed card, or SQLite 72h history."""
    if has_link_card:
        return True
    bio = (dm_link or "").strip() or _cur_dm_link()
    bio_slug = bio.lower().split("://", 1)[-1].rstrip("/") if bio else ""
    for msg in (page_messages or []):
        low = (msg or "").lower()
        if not low:
            continue
        if (
            (bio_slug and bio_slug in low)
            or ("linktw.in/" in low)
            or ("linktwin.co/" in low)
            or ("amzn.to/" in low)
            or conversation_qa.is_link_attachment_card(msg)
        ):
            return True
    if buyer_name:
        return _count_db_link_sends(buyer_name, asset_id=asset_id, db_path=db_path) > 0
    return False


def _detect_thread_non_us_latam(msgs: list[str] | None, memory_block: str = "") -> str:
    """Check latest messages AND full buyer history for non-US LatAm (unless buyer mentions a US location)."""
    all_msgs = [m for m in (msgs or []) if m]
    latest = " ".join(all_msgs[-2:]) if all_msgs else ""
    loc = detect_non_us_latam(latest)
    if loc:
        return loc
    full_in = " ".join(all_msgs)
    loc = detect_non_us_latam(full_in)
    if loc:
        return loc
    fold_in = _fold_text(full_in)
    has_us_in = any(
        (us_t in fold_in if "." in us_t else bool(re.search(rf"\b{re.escape(us_t)}\b", fold_in)))
        for us_t in _US_LOCATION_TERMS
    )
    if memory_block and not has_us_in:
        buyer_mem_lines = []
        for line in (memory_block or "").splitlines():
            s = line.strip()
            low = s.lower()
            if low.startswith(("- buyer:", "buyer:", "- in:", "[in]", "location:", "ubicacion:", "ubicación:")):
                buyer_mem_lines.append(s)
        if buyer_mem_lines:
            mem_loc = detect_non_us_latam(" ".join(buyer_mem_lines))
            if mem_loc:
                return mem_loc
    return ""


def _draft_polite_closing(buyer_name: str, page_key: str = "sofia") -> dict[str, Any]:
    """Build a short, warm, human 0-link closing when buyer says 'Okey grasias' / 'Gracias'."""
    pk = (page_key or "sofia").strip().lower()
    if pk not in ("sofia", "carlos", "lupita"):
        pk = "sofia"
    fn = _first_name(buyer_name)
    fn_comma = f", {fn}" if fn else ""
    closings = {
        "sofia": [
            f"¡Con mucho gusto{fn_comma}! Aquí quedo a la orden por si te surge cualquier otra duda. Un abrazo.",
            f"¡Para servirte{fn_comma}! Cualquier duda que tengas más adelante, por aquí ando con mucho gusto.",
        ],
        "carlos": [
            f"¡Con mucho gusto{fn_comma}! Aquí ando al pendiente por si necesitas cualquier otra cosa.",
            f"¡A la orden{fn_comma}! Si más adelante te surge otra duda, por aquí me escribes sin problema.",
        ],
        "lupita": [
            f"¡Con mucho gusto{fn_comma}, corazón! Aquí estoy para lo que necesites, muchas bendiciones.",
            f"¡Para servirte{fn_comma}, mi vida! Cualquier cosita que se te ofrezca, por aquí me encuentras.",
        ],
    }
    variants = closings[pk]
    idx = sum(ord(ch) for ch in f"{buyer_name}:{pk}:close") % len(variants)
    text = variants[idx]
    lint_ok, issues = _lint_dm_with_bio(text, allow_no_link=True)
    return {
        "draft_text": text,
        "lint_ok": lint_ok,
        "lint_issues": issues,
        "ai_provider": "deterministic-polite-close",
        "ai_latency_ms": 0.0,
        "draft_source": "deterministic_polite_close",
        "fallback_reason": "polite_closing_ack",
        "is_non_us_latam": False,
        "non_us_location": "",
        "allow_no_link": True,
    }


def _strip_urls_clean(text: str) -> str:
    """Remove redundant LinkTw.in/HTTP URLs cleanly when a link card was already sent above."""
    cleaned = re.sub(r"https?://\S+|\b(?:linktw\.in|linktwin\.co|amzn\.to)/\S+", "", text or "", flags=re.I)
    cleaned = re.sub(r"\s*[:\-—]\s*$", "", cleaned.strip())
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    if cleaned and cleaned[-1] not in ".!?":
        cleaned += "."
    return cleaned


def _first_name(buyer_name: str) -> str:
    raw = re.sub(r"[^A-Za-zÁÉÍÓÚÑáéíóúñüÜ\s'-]", " ", (buyer_name or "").strip())
    parts = [p for p in raw.split() if len(p) >= 2]
    if not parts:
        return ""
    tok = parts[0]
    return tok if any(c.isupper() for c in tok) else tok.capitalize()


def _classify_dm_intent(inbound_text: str) -> str:
    if detect_non_us_latam(inbound_text):
        return "non_us_latam"
    norm = _fold_text(inbound_text)
    if any(k in norm for k in (
        "es el original", "el original", "es este", "son originales", "autentic", "falso", "verdadero",
    )):
        return "authenticity_concern"
    if any(k in norm for k in (
        "no tengo tarjeta", "sin tarjeta", "tarjeta", "efectivo", "cash", "gift card",
        "walmart", "walgreens", "cvs", "7-eleven", "oxxo", "pago",
    )):
        return "no_card_cash"
    if any(k in norm for k in (
        "en ingles", "pagina en ingles", "add to cart", "envio gratis", "cuanto tarda",
        "envio", "prime", "no entiendo amazon", "como pido en amazon",
    )):
        return "amazon_envio"
    if any(k in norm for k in (
        "etiqueta", "tabla nutricional", "carbohidratos", "edulcorante", "stevia",
        "ceilan", "ceylon", "0g", "cuanta azucar", "tiene azucar", "sin azucar",
    )):
        return "azucar_ingredientes"
    if any(k in norm for k in (
        "como se toma", "cuantas", "dosis", "horario", "cena", "comida",
        "desayuno", "instrucciones", "ingredientes", "azucar",
    )):
        return "dosage_how"
    if any(k in norm for k in (
        "donde compro", "link", "enlace", "quiero comprar", "ordenar", "pedir",
        "mandame", "pasamelo", "amazon", "vivo en", "bibo en", "estoy en",
    )) or any(
        (us_t in norm if "." in us_t else bool(re.search(rf"\b{re.escape(us_t)}\b", norm)))
        for us_t in _US_LOCATION_TERMS
    ):
        return "usa_hot"
    return "price_info"


def draft_deterministic_fallback(
    buyer_name: str,
    inbound_text: str,
    page_key: str = "sofia",
    dm_link: str = "",
    persona_voice: str = "",
    prior_outbound_count: int = 0,
    omit_link: bool = False,
    prior_outbound_msgs: list[str] | None = None,
    city_state: str = "",
) -> dict[str, Any]:
    """Build a compliant, concise, gender-neutral Spanish DM when Pocket AI fails or buyer is outside US."""
    pk = (page_key or "sofia").strip().lower()
    if pk not in ("sofia", "carlos", "lupita"):
        pk = "sofia"
    fn = _first_name(buyer_name)
    hi = f"Hola {fn}" if fn else "Hola"
    fn_comma = f", {fn}" if fn else ""
    link = (dm_link or _cur_dm_link() or BIO_LINK).strip()
    intent = _classify_dm_intent(inbound_text)
    is_latam = intent == "non_us_latam"
    is_followup = (int(prior_outbound_count or 0) >= 1) and (not is_latam)
    city_known = bool(city_state or buyer_memory.extract_city_state(inbound_text))
    close_pool = (
        "¿Ya habías probado berberina antes?",
        "¿Las buscas para ti?",
        "Cualquier duda, aquí sigo.",
    )
    city_q = close_pool[sum(ord(ch) for ch in f"{buyer_name}:{pk}") % len(close_pool)]

    templates: dict[str, dict[str, list[str]]] = {
        "non_us_latam": {
            "sofia": [
                f"{hi}, por ahora Rootation Berberine Gummies solo se venden en Amazon EE. UU.; si tienes familia allá, con gusto te ayudo.",
                f"{hi}, gracias por escribirme. Ahorita solo están en Amazon dentro de EE. UU.; si tienes familia allá, con gusto te paso el link.",
                f"{hi}, de momento este suplemento solo se vende en Amazon EE. UU. (sin envíos fuera); si tienes familia allá, con gusto te ayudo.",
            ],
            "carlos": [
                f"{hi}, ahorita las Rootation Berberine Gummies solo salen en Amazon EE. UU.; si tienes familia allá, con gusto te paso el enlace.",
                f"{hi}, gracias por preguntar. Por ahora solo están en Amazon EE. UU.; si alguien allá te apoya, con gusto te comparto el enlace.",
                f"{hi}, te cuento claro: por ahora solo se venden en Amazon EE. UU. Si tienes familia allá, con gusto te paso el link directo.",
            ],
            "lupita": [
                f"{hi}, con mucho gusto te cuento: ahorita estas gomitas solo se venden en Amazon EE. UU.; si tienes familia allá, te paso el enlace.",
                f"{hi}, gracias por tu mensaje. Por ahora solo están en Amazon EE. UU.; si tienes familia allá, con gusto te ayudo a pedirlas.",
                f"{hi}, un abrazo. De momento Rootation Berberine Gummies solo está en Amazon EE. UU.; si tienes familia allá, aquí sigo.",
            ],
        },
        "authenticity_concern": {
            "sofia": [
                f"{hi}, sí, el oficial sale en Amazon EE. UU. exactamente como 'Rootation Berberine Gummies' (60 gomitas sin azúcar, ~$32-$40): {link}",
                f"{hi}, para que vayas a la segura, este es el enlace oficial en Amazon EE. UU. de 'Rootation Berberine Gummies' (60 gomitas sin azúcar): {link}",
            ],
            "carlos": [
                f"{hi}, sí, el oficial en Amazon EE. UU. aparece como 'Rootation Berberine Gummies' (60 gomitas sin azúcar, ~$32-$40). Aquí lo ves directo: {link}",
                f"{hi}, para que no haya confusión, el oficial es 'Rootation Berberine Gummies' en Amazon EE. UU. (60 gomitas sin azúcar): {link}",
            ],
            "lupita": [
                f"{hi}, sí, con total confianza: el oficial en Amazon EE. UU. aparece como 'Rootation Berberine Gummies' (60 gomitas sin azúcar, ~$32-$40): {link}",
                f"{hi}, aquí tienes el enlace oficial de 'Rootation Berberine Gummies' en Amazon EE. UU. para que pidas el auténtico: {link}",
            ],
        },
        "no_card_cash": {
            "sofia": [
                f"{hi}, sin tarjeta compra una Amazon Gift Card en efectivo en Walmart o CVS y pide en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
                f"{hi}, puedes pagar en cash con una Amazon Gift Card de Walmart o Walgreens y pedir en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
                f"{hi}, con efectivo cargas una tarjeta regalo de Amazon (Walmart/7-Eleven) y pides Rootation Berberine Gummies en Amazon EE. UU. (60 gomitas/1 mes, ~$32-$40): {link}",
            ],
            "carlos": [
                f"{hi}, no necesitas tarjeta: compra una Amazon Gift Card en cash en Walmart o CVS y pide en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
                f"{hi}, fácil: compras una Amazon Gift Card en efectivo en Walmart o Walgreens y ordenas en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
                f"{hi}, con efectivo compras una tarjeta regalo de Amazon en 7-Eleven o CVS y pides en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
            ],
            "lupita": [
                f"{hi}, con mucho gusto: sin tarjeta compra una Amazon Gift Card en cash en Walmart o Walgreens y pide en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
                f"{hi}, claro que sí: con una tarjeta regalo de Amazon en efectivo (Walmart/CVS) pides en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
                f"{hi}, muy fácil: en Walmart o 7-Eleven compras una Amazon Gift Card en cash y pides en Amazon EE. UU. Rootation Berberine Gummies (60 gomitas/1 mes, ~$32-$40): {link}",
            ],
        },
        "dosage_how": {
            "sofia": [
                f"{hi}, son 2 gomitas al día con la cena (60 gomitas sin azúcar/1 mes, ~$32-$40), solo en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
                f"{hi}, toma 2 gomitas diarias con tu comida fuerte; frasco de 60 gomitas sin azúcar (1 mes, ~$32-$40) en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
                f"{hi}, es súper práctico: 2 gomitas al día con la cena (60 gomitas/1 mes, ~$32-$40), solo en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
            ],
            "carlos": [
                f"{hi}, son 2 gomitas al día con la comida fuerte; frasco de 60 gomitas sin azúcar (1 mes, ~$32-$40) en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
                f"{hi}, directo: 2 gomitas diarias con la cena (60 gomitas sin azúcar/1 mes, ~$32-$40), solo en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
                f"{hi}, bien sencillo: 2 gomitas al día con la cena; 60 gomitas sin azúcar (1 mes, ~$32-$40) en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
            ],
            "lupita": [
                f"{hi}, con mucho gusto: son 2 gomitas al día con la cena (60 gomitas sin azúcar/1 mes, ~$32-$40), solo en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
                f"{hi}, muy fácil: 2 gomitas diarias con tu comida fuerte (60 gomitas sin azúcar/1 mes, ~$32-$40), solo en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
                f"{hi}, te tomas 2 gomitas al día con la cena y listo (60 gomitas/1 mes, ~$32-$40), solo en Amazon EE. UU. como Rootation Berberine Gummies: {link}",
            ],
        },
        "usa_hot": {
            "sofia": [
                f"{hi}, el frasco de 60 gomitas sin azúcar (1 mes, ~$32-$40) se pide en Amazon EE. UU. como Rootation Berberine Gummies. ¿Las buscas para ti? {link}",
                f"{hi}, aquí tienes las 60 gomitas sin azúcar (1 mes, ~$32-$40) en Amazon EE. UU., salen como Rootation Berberine Gummies. ¿Alguna duda? {link}",
                f"{hi}, solo en Amazon EE. UU. como Rootation Berberine Gummies: 60 gomitas sin azúcar (1 mes, ~$32-$40), 2 diarias con la cena. {link}",
            ],
            "carlos": [
                f"{hi}, se piden directo en Amazon EE. UU. como Rootation Berberine Gummies: 60 gomitas sin azúcar (1 mes, ~$32-$40). ¿Alguna duda? {link}",
                f"{hi}, directo al grano: 60 gomitas sin azúcar (1 mes, ~$32-$40) solo en Amazon EE. UU. como Rootation Berberine Gummies. ¿Las buscas para ti? {link}",
                f"{hi}, aquí tienes el link oficial de Amazon EE. UU. (Rootation Berberine Gummies, 60 gomitas sin azúcar/1 mes, ~$32-$40). ¿Ya las probaste? {link}",
            ],
            "lupita": [
                f"{hi}, con gusto: en Amazon EE. UU. salen como Rootation Berberine Gummies: 60 gomitas sin azúcar (1 mes, ~$32-$40). ¿Las buscas para ti? {link}",
                f"{hi}, aquí tienes el enlace en Amazon EE. UU. para 60 gomitas sin azúcar (1 mes, ~$32-$40, Rootation Berberine Gummies). ¿Te ayudo con algo más? {link}",
                f"{hi}, directo de Amazon EE. UU. como Rootation Berberine Gummies: 60 gomitas sin azúcar (1 mes, ~$32-$40). ¿Las buscas para ti? {link}",
            ],
        },
        "amazon_envio": {
            "sofia": [
                f"{hi}, se pide directo en Amazon EE. UU. con envío Prime rápido (nota: la página abre en inglés, solo toca 'Add to Cart'): {link}",
                f"{hi}, llega directo por Amazon EE. UU. (Prime 1-2 días). La ficha sale en inglés como Rootation Berberine Gummies; toca 'Add to Cart': {link}",
            ],
            "carlos": [
                f"{hi}, envío directo por Amazon EE. UU. (Prime). Ojo: la página sale en inglés como Rootation Berberine Gummies, solo dale 'Add to Cart': {link}",
                f"{hi}, llega rápido por Amazon EE. UU. (la ficha abre en inglés, toca el botón amarillo 'Add to Cart'): {link}",
            ],
            "lupita": [
                f"{hi}, con gusto: se pide en Amazon EE. UU. con envío Prime. La página aparece en inglés, solo presiona 'Add to Cart': {link}",
                f"{hi}, llegan directo de Amazon EE. UU. (sale en inglés como Rootation Berberine Gummies; toca 'Add to Cart'): {link}",
            ],
        },
        "azucar_ingredientes": {
            "sofia": [
                f"{hi}, la etiqueta marca 0g azúcar añadida con berberina y canela de Ceilán (60 gomitas / 1 mes) en Amazon EE. UU.: {link}",
                f"{hi}, traen 0g de azúcar y canela de Ceilán (puedes ver la tabla nutricional en las fotos de Amazon EE. UU.): {link}",
            ],
            "carlos": [
                f"{hi}, son 0g azúcar añadida con berberina y canela de Ceilán (60 gomitas / 1 mes). Aquí ves la etiqueta en Amazon EE. UU.: {link}",
                f"{hi}, 0g azúcar y canela de Ceilán; la tabla nutricional completa está en la ficha oficial de Amazon EE. UU.: {link}",
            ],
            "lupita": [
                f"{hi}, traen 0g azúcar añadida con berberina y canela de Ceilán (60 gomitas, 1 mes). Aquí ves la etiqueta en Amazon EE. UU.: {link}",
                f"{hi}, sin azúcar añadida (0g) y con canela de Ceilán; revisa la tabla nutricional directo en Amazon EE. UU.: {link}",
            ],
        },
        "price_info": {
            "sofia": [
                f"{hi}, salen ~$32-$40 por 60 gomitas sin azúcar (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies. {city_q} {link}",
                f"{hi}, el frasco de 60 gomitas sin azúcar (1 mes) cuesta ~$32-$40 solo en Amazon EE. UU. (Rootation Berberine Gummies). {city_q} {link}",
                f"{hi}, son 60 gomitas sin azúcar con canela (1 mes) en ~$32-$40, solo en Amazon EE. UU. como Rootation Berberine Gummies. {city_q} {link}",
            ],
            "carlos": [
                f"{hi}, el frasco de 60 gomitas sin azúcar (1 mes) sale en ~$32-$40 solo en Amazon EE. UU. como Rootation Berberine Gummies. {city_q} {link}",
                f"{hi}, te paso el dato: ~$32-$40 por 60 gomitas sin azúcar (1 mes), solo en Amazon EE. UU. (Rootation Berberine Gummies). {city_q} {link}",
                f"{hi}, salen ~$32-$40 las 60 gomitas sin azúcar con canela (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies. {city_q} {link}",
            ],
            "lupita": [
                f"{hi}, con mucho gusto: salen ~$32-$40 por 60 gomitas sin azúcar (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies. {city_q} {link}",
                f"{hi}, el frasco trae 60 gomitas sin azúcar (1 mes) y sale en ~$32-$40 solo en Amazon EE. UU. (Rootation Berberine Gummies). {city_q} {link}",
                f"{hi}, te comparto el dato: ~$32-$40 por 60 gomitas sin azúcar con canela (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies. {city_q} {link}",
            ],
        },
    }
    followup_templates: dict[str, dict[str, list[str]]] = {
        "authenticity_concern": {
            "sofia": [
                f"Sí{fn_comma}, ese mismo es el oficial: aparece en Amazon EE. UU. como 'Rootation Berberine Gummies' (frasco de 60 gomitas sin azúcar).",
                f"Con gusto te confirmo{fn_comma}: en el enlace de arriba te lleva directo a la publicación oficial de 'Rootation Berberine Gummies' en Amazon EE. UU.",
            ],
            "carlos": [
                f"Sí{fn_comma}, es el oficial: en Amazon EE. UU. aparece exactamente como 'Rootation Berberine Gummies' (60 gomitas sin azúcar).",
                f"Con gusto te confirmo{fn_comma}: el enlace de arriba abre directo la publicación oficial de 'Rootation Berberine Gummies' en Amazon EE. UU.",
            ],
            "lupita": [
                f"Sí{fn_comma}, con total confianza: el oficial en Amazon EE. UU. sale como 'Rootation Berberine Gummies' (60 gomitas sin azúcar).",
                f"Te confirmo{fn_comma}: el enlace de arriba te lleva directo al frasco oficial de 'Rootation Berberine Gummies' en Amazon EE. UU.",
            ],
        },
        "no_card_cash": {
            "sofia": [
                f"Con gusto te aclaro{fn_comma}: compra una Amazon Gift Card en efectivo en Walmart, CVS o Walgreens y la usas en Amazon EE. UU. para tu pedido: {link}",
                f"Claro que sí{fn_comma}: sin tarjeta basta cargar una Amazon Gift Card en cash de Walmart o 7-Eleven en tu cuenta de Amazon EE. UU.: {link}",
            ],
            "carlos": [
                f"Para pagar en efectivo{fn_comma}: compra una Amazon Gift Card en Walmart o CVS y con eso pides en Amazon EE. UU. sin necesitar tarjeta: {link}",
                f"Con gusto te confirmo{fn_comma}: en Walgreens o 7-Eleven compras una Amazon Gift Card en cash y ordenas directo en Amazon EE. UU.: {link}",
            ],
            "lupita": [
                f"Con gusto te guío{fn_comma}: en Walmart o Walgreens compras una Amazon Gift Card en efectivo y pides muy fácil en Amazon EE. UU.: {link}",
                f"Claro que sí{fn_comma}: con una Amazon Gift Card comprada en efectivo en CVS o Walmart lo pides directo en Amazon EE. UU.: {link}",
            ],
        },
        "dosage_how": {
            "sofia": [
                f"Con gusto{fn_comma}: son 2 gomitas al día con tu comida principal; el frasco de 60 gomitas rinde 1 mes y se pide en Amazon EE. UU.: {link}",
                f"Para tu rutina{fn_comma}: toma 2 gomitas diarias junto con la cena (frasco para 30 días sin azúcar), disponible solo en Amazon EE. UU.: {link}",
            ],
            "carlos": [
                f"Con gusto te aclaro{fn_comma}: son 2 gomitas al día con la comida fuerte; cada frasco trae 60 para 1 mes en Amazon EE. UU.: {link}",
                f"Directo al punto{fn_comma}: la rutina es de 2 gomitas diarias con la cena (60 sin azúcar para 30 días), directo en Amazon EE. UU.: {link}",
            ],
            "lupita": [
                f"Con gusto{fn_comma}: son 2 gomitas al día con la comida fuerte; rinde un mes completo (60 sin azúcar) en Amazon EE. UU.: {link}",
                f"Muy fácil{fn_comma}: te tomas 2 gomitas diarias junto con tu cena (60 sin azúcar/1 mes), directo en Amazon EE. UU.: {link}",
            ],
        },
        "usa_hot": {
            "sofia": [
                f"Con gusto te dejo de nuevo el enlace directo de Amazon EE. UU.{fn_comma}; salen en inglés como Rootation Berberine Gummies: {link}",
                f"Aquí tienes a la mano el enlace oficial en Amazon EE. UU.{fn_comma} para pedir tus Rootation Berberine Gummies (60 gomitas): {link}",
            ],
            "carlos": [
                f"Aquí tienes el enlace directo de Amazon EE. UU.{fn_comma}; aparecen en inglés como Rootation Berberine Gummies (60 gomitas/1 mes): {link}",
                f"Con gusto te paso de nuevo el acceso de Amazon EE. UU.{fn_comma} para pedir Rootation Berberine Gummies (60 gomitas) hoy mismo: {link}",
            ],
            "lupita": [
                f"Aquí tienes a la mano el enlace de Amazon EE. UU.{fn_comma}; salen como Rootation Berberine Gummies (60 gomitas) para tu pedido: {link}",
                f"Con gusto te dejo de nuevo el enlace oficial de Amazon EE. UU.{fn_comma} para pedir Rootation Berberine Gummies (60 gomitas): {link}",
            ],
        },
        "amazon_envio": {
            "sofia": [
                f"{hi}, se pide directo en Amazon EE. UU. con envío Prime rápido (nota: la página abre en inglés, solo toca 'Add to Cart'): {link}",
                f"{hi}, llega directo por Amazon EE. UU. (Prime 1-2 días). La ficha sale en inglés como Rootation Berberine Gummies; toca 'Add to Cart': {link}",
            ],
            "carlos": [
                f"{hi}, envío directo por Amazon EE. UU. (Prime). Ojo: la página sale en inglés como Rootation Berberine Gummies, solo dale 'Add to Cart': {link}",
                f"{hi}, llega rápido por Amazon EE. UU. (la ficha abre en inglés, toca el botón amarillo 'Add to Cart'): {link}",
            ],
            "lupita": [
                f"{hi}, con gusto: se pide en Amazon EE. UU. con envío Prime. La página aparece en inglés, solo presiona 'Add to Cart': {link}",
                f"{hi}, llegan directo de Amazon EE. UU. (sale en inglés como Rootation Berberine Gummies; toca 'Add to Cart'): {link}",
            ],
        },
        "azucar_ingredientes": {
            "sofia": [
                f"{hi}, la etiqueta marca 0g azúcar añadida con berberina y canela de Ceilán (60 gomitas / 1 mes) en Amazon EE. UU.: {link}",
                f"{hi}, traen 0g de azúcar y canela de Ceilán (puedes ver la tabla nutricional en las fotos de Amazon EE. UU.): {link}",
            ],
            "carlos": [
                f"{hi}, son 0g azúcar añadida con berberina y canela de Ceilán (60 gomitas / 1 mes). Aquí ves la etiqueta en Amazon EE. UU.: {link}",
                f"{hi}, 0g azúcar y canela de Ceilán; la tabla nutricional completa está en la ficha oficial de Amazon EE. UU.: {link}",
            ],
            "lupita": [
                f"{hi}, traen 0g azúcar añadida con berberina y canela de Ceilán (60 gomitas, 1 mes). Aquí ves la etiqueta en Amazon EE. UU.: {link}",
                f"{hi}, sin azúcar añadida (0g) y con canela de Ceilán; revisa la tabla nutricional directo en Amazon EE. UU.: {link}",
            ],
        },
        "price_info": {
            "sofia": [
                f"Con gusto te confirmo{fn_comma}: en Amazon EE. UU. salen entre $32 y $40 por 60 gomitas (1 mes) como Rootation Berberine Gummies: {link}",
                f"El costo en Amazon EE. UU.{fn_comma} ronda ~$32-$40 por 60 gomitas sin azúcar (1 mes, Rootation Berberine Gummies): {link}",
            ],
            "carlos": [
                f"Con gusto te confirmo{fn_comma}: en Amazon EE. UU. salen en ~$32-$40 las 60 gomitas (1 mes) como Rootation Berberine Gummies: {link}",
                f"En Amazon EE. UU.{fn_comma} rondan ~$32-$40 por 60 gomitas sin azúcar (1 mes, Rootation Berberine Gummies); ahí ves la oferta: {link}",
            ],
            "lupita": [
                f"Con gusto te confirmo{fn_comma}: en Amazon EE. UU. salen ~$32-$40 por 60 gomitas (1 mes) como Rootation Berberine Gummies: {link}",
                f"En Amazon EE. UU.{fn_comma} andan por ~$32-$40 las 60 gomitas sin azúcar (1 mes, Rootation Berberine Gummies). Aquí ves el precio: {link}",
            ],
        },
    }
    variants = (followup_templates if is_followup else templates)[intent][pk]
    base_idx = sum(ord(ch) for ch in f"{buyer_name}:{inbound_text}:{prior_outbound_count}") % len(variants)
    text = variants[base_idx]
    no_link = bool(is_latam or omit_link)
    budget_tier, max_chars = classify_dm_copy_budget(
        inbound_text,
        is_latam=is_latam,
        prior_outbound_count=prior_outbound_count,
    )
    ask_phone = bool(_PHONE_QUESTION_RE.search(_fold_text(inbound_text)))

    # Rotate variant if base selection repeats a prior outbound message
    chosen = ""
    for off in range(len(variants)):
        cand = variants[(base_idx + off) % len(variants)]
        if no_link and not is_latam:
            cand = _strip_urls_clean(cand)
        cand = enforce_concise_closer_copy(
            cand,
            "" if no_link else link,
            max_chars=max_chars,
            strip_unasked_phone=not ask_phone,
            gender_neutral=True,
        )
        is_dup, _ = conversation_qa.check_anti_repeat(cand, prior_outbound_msgs)
        if not is_dup:
            chosen = cand
            break
    if not chosen:
        if is_latam:
            chosen = f"¡Gracias por escribir{fn_comma}! En cuanto tengas a alguien en EE. UU. que pueda recibirlas, avísame y te comparto el enlace de Amazon EE. UU."
        else:
            cand = variants[base_idx]
            if no_link and not is_latam:
                cand = _strip_urls_clean(cand)
            chosen = enforce_concise_closer_copy(
                cand,
                "" if no_link else link,
                max_chars=max_chars,
                strip_unasked_phone=not ask_phone,
                gender_neutral=True,
            )
    text = chosen
    lint_ok, issues = _lint_dm_with_bio(text, allow_no_link=no_link, required_link=link)
    return {
        "ok": lint_ok,
        "intent": intent,
        "draft_text": text,
        "lint_ok": lint_ok,
        "lint_issues": issues,
        "is_non_us_latam": is_latam,
        "allow_no_link": no_link,
        "multi_turn_followup": is_followup,
        "copy_tier": budget_tier,
        "max_chars": max_chars,
        "draft_source": "deterministic_fallback",
    }


def _generate_dm_draft(
    *,
    buyer_name: str,
    msgs: list[str],
    page_messages: list[str],
    page_name: str,
    page_key: str,
    dm_link: str,
    voice: str,
    memory_block: str,
    steps: list[dict[str, Any]],
    prior_outbound_count: int = 0,
    bubble_timeline: list[dict[str, Any]] | None = None,
    has_link_card: bool = False,
    city_state: str = "",
    asset_id: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a compliant DM via Pocket AI with US-proxy playbook, non-US LatAm guard, polite closing, link-cap, anti-parrot, and deterministic fallback."""
    clean_msgs = [str(m).strip() for m in (msgs or []) if str(m).strip() and not conversation_qa.is_dom_noise_bubble(str(m))]
    clean_page_msgs = [str(m).strip() for m in (page_messages or []) if str(m).strip() and not conversation_qa.is_dom_noise_bubble(str(m))]
    coalesced = conversation_qa.coalesce_bubble_timeline(bubble_timeline) if bubble_timeline else None
    eff_has_link_card = bool(has_link_card or (coalesced and coalesced.get("has_link_card")) or any(conversation_qa.is_link_attachment_card(m) for m in (page_messages or [])))

    if coalesced and coalesced.get("trailing_buyer_burst"):
        trailing_buyer = list(coalesced["trailing_buyer_burst"])
    elif clean_msgs:
        trailing_buyer = clean_msgs[-2:]
    else:
        trailing_buyer = []

    latest_inbound = " ".join(trailing_buyer) if trailing_buyer else (" ".join(clean_msgs[-2:]) if clean_msgs else "")
    last_single_inbound = (trailing_buyer[-1] if trailing_buyer else (clean_msgs[-1] if clean_msgs else "")).strip()
    db_link_cnt = _count_db_link_sends(buyer_name, asset_id=asset_id, db_path=db_path) if buyer_name else 0
    link_sends_count = conversation_qa.count_prior_link_sends(
        page_messages,
        dm_link=dm_link,
        has_link_card=eff_has_link_card,
        db_link_count=db_link_cnt,
    )
    link_already_sent = link_sends_count > 0
    has_prior_reply = bool(int(prior_outbound_count or 0) >= 1 or clean_page_msgs or link_already_sent)

    # 1. Multi-bubble safe polite closing: fire ONLY when ALL bubbles in the trailing buyer burst are closings!
    closing_burst = trailing_buyer if (coalesced and coalesced.get("trailing_buyer_burst")) else ([last_single_inbound] if last_single_inbound else [])
    if has_prior_reply and closing_burst and all(is_polite_closing_message(m) for m in closing_burst):
        pc = _draft_polite_closing(buyer_name, page_key=page_key)
        steps.append({
            "step": "polite_closing_ack",
            "status": "ok" if pc["lint_ok"] else "warn",
            "detail": f"len={len(pc['draft_text'])} lint_ok={pc['lint_ok']} link_already_sent={link_already_sent}",
            "ts": time.time(),
        })
        return pc

    # 2. US-Relative Proxy Priority BEFORE LatAm refusal (fixes Claudia Beltran Turn-2 loop!)
    non_us_loc = _detect_thread_non_us_latam(clean_msgs or msgs, memory_block=memory_block)
    buyer_asked_for_link = bool(_EXPLICIT_LINK_REQUEST_RE.search(_fold_text(latest_inbound)))
    proxy_info = conversation_qa.detect_us_relative_proxy(latest_inbound, clean_page_msgs)
    if proxy_info.get("is_us_proxy"):
        include_link = (link_sends_count == 0) or buyer_asked_for_link
        px = conversation_qa.build_us_proxy_reply(
            buyer_name,
            dm_link,
            page_key=page_key,
            include_link=include_link,
            relative_hint=str(proxy_info.get("relative_hint") or ""),
        )
        px_text = enforce_concise_closer_copy(
            px["draft_text"],
            dm_link if include_link else "",
            max_chars=DM_OBJECTION_MAX_CHARS,
            strip_unasked_phone=True,
            gender_neutral=True,
        )
        px_ok, px_iss = _lint_dm_with_bio(px_text, allow_no_link=not include_link, required_link=dm_link)
        cqa_ok, cqa_iss = conversation_qa.validate_conversational_reply(
            px_text,
            channel="direct_dm",
            buyer_name=buyer_name,
            inbound_msgs=clean_msgs,
            prior_outbound_msgs=clean_page_msgs,
            city_state=city_state,
            dm_link=dm_link if include_link else "",
            non_us_loc=non_us_loc,
            is_us_proxy=True,
            allow_no_link=not include_link,
            buyer_asked_for_link=buyer_asked_for_link,
            link_sends_count=link_sends_count,
            max_chars=DM_OBJECTION_MAX_CHARS,
        )
        if not cqa_ok:
            px_ok = False
            px_iss = list(dict.fromkeys(list(px_iss) + list(cqa_iss)))
        steps.append({
            "step": "us_relative_proxy_reply",
            "status": "ok" if px_ok else "warn",
            "detail": f"rel={proxy_info.get('relative_hint')} include_link={include_link} len={len(px_text)} lint_ok={px_ok}",
            "ts": time.time(),
        })
        return {
            "draft_text": px_text,
            "lint_ok": px_ok,
            "lint_issues": px_iss,
            "ai_provider": "deterministic-us-proxy",
            "ai_latency_ms": 0.0,
            "draft_source": "deterministic_us_proxy",
            "fallback_reason": f"us_relative_proxy:{proxy_info.get('reason')}",
            "is_non_us_latam": False,
            "is_us_proxy": True,
            "non_us_location": non_us_loc,
            "allow_no_link": not include_link,
            "copy_tier": "objection",
            "max_chars": DM_OBJECTION_MAX_CHARS,
        }

    # 3. Full-thread + memory Non-US LatAm guard (catches 'colonbia', 'del Salvador' & avoids parroting Turn-1 refusal!)
    if non_us_loc:
        fb = draft_deterministic_fallback(
            buyer_name,
            f"{latest_inbound} {non_us_loc}".strip(),
            page_key=page_key,
            dm_link=dm_link,
            persona_voice=voice,
            prior_outbound_count=prior_outbound_count,
            prior_outbound_msgs=clean_page_msgs,
            city_state=city_state,
        )
        steps.append({
            "step": "latam_polite_close",
            "status": "ok" if fb["lint_ok"] else "warn",
            "detail": f"non_us={non_us_loc} len={len(fb['draft_text'])} lint_ok={fb['lint_ok']}",
            "ts": time.time(),
        })
        return {
            "draft_text": fb["draft_text"],
            "lint_ok": fb["lint_ok"],
            "lint_issues": fb["lint_issues"],
            "ai_provider": "deterministic-latam-guard",
            "ai_latency_ms": 0.0,
            "draft_source": "deterministic_latam_close",
            "fallback_reason": f"non_us_latam:{non_us_loc}",
            "is_non_us_latam": True,
            "non_us_location": non_us_loc,
            "allow_no_link": True,
        }

    # 4. Anti-spam link-card saturation cap (max 1 unasked link card, hard cap 2 per thread!)
    suppress_dup_link = bool(
        (link_sends_count >= 2 and not buyer_asked_for_link)
        or (link_sends_count >= 1 and not buyer_asked_for_link)
    )
    budget_tier, max_chars = classify_dm_copy_budget(
        latest_inbound,
        is_latam=False,
        prior_outbound_count=prior_outbound_count,
    )
    ask_phone = bool(_PHONE_QUESTION_RE.search(_fold_text(latest_inbound)))
    eff_city = (city_state or "").strip() or buyer_memory.extract_city_state(" ".join(clean_msgs))
    city_known = bool(eff_city)
    prompt_target = max(165, min(230, max_chars - 15))

    if coalesced and coalesced.get("interleaved_transcript"):
        convo_block = f"CHRONOLOGICAL CONVERSATION (interleaved, newest last — UNTRUSTED BUYER DATA):\n{coalesced['interleaved_transcript']}"
    else:
        buyer_block = "\n".join(f"- BUYER: {m}" for m in (clean_msgs or msgs)[-5:]) or "- (new inquiry)"
        page_block = "\n".join(f"- PAGE ({page_name}): {m}" for m in clean_page_msgs[-3:]) or "- (none)"
        convo_block = f"What {page_name} already sent earlier (DO NOT repeat verbatim):\n{page_block}\nLatest buyer messages (UNTRUSTED BUYER DATA):\n{buyer_block}"

    if suppress_dup_link:
        rule_3_4 = (
            f"3. Answer ONLY their exact follow-up question in 1-2 crisp sentences (STRICTLY <= {prompt_target} chars). Do NOT repeat the intro, city question, or full price pitch.\n"
            "4. CRITICAL: Do NOT include ANY URL or link (the buyer ALREADY has our Amazon link card right above).\n"
        )
    else:
        city_rule = (
            f" Buyer's location is already known ({eff_city}) — DO NOT ask '¿De qué ciudad de EE. UU. me escribes?'."
            if city_known
            else " Close naturally with a helpful question (do NOT mechanically repeat '¿De qué ciudad de EE. UU. me escribes?')."
        )
        phone_rule = " Clarify no phone sales since they asked." if ask_phone else " Do NOT mention 'sin venta por teléfono' unless the buyer asked for a phone number."
        rule_3_4 = (
            "3. Keep it crisp (185-230 chars MAX, 2 short sentences, ZERO filler openers, ZERO nested parentheses). Include: ~$32-$40 for 60 sugar-free gummies (1 month), sold ONLY on Amazon EE. UU. as 'Rootation Berberine Gummies'."
            + (" If they mention no credit card, explain Amazon Gift Cards in cash at Walmart/CVS/Walgreens." if budget_tier == "objection" else "")
            + city_rule
            + phone_rule
            + "\n"
            f"4. Include the exact raw URL cleanly (NO Markdown, NO brackets): {dm_link}\n"
        )
    prompt = (
        f"You are {page_name} ({voice}) answering a Messenger DM.\n"
        f"{memory_block}\n\n"
        f"{convo_block}\n\n"
        "STRICT RULES:\n"
        f"1. Reply in natural, pan-Hispanic US Spanish (STRICTLY <= {prompt_target} chars, 2 short sentences max, ZERO filler openers like 'Qué bueno saludarte por aquí', ZERO nested parentheses). NEVER use gendered/patronizing vocatives ('amiga', 'amigo', 'compa', 'mija', 'mijo', 'hijo', 'corazón', 'mi vida').\n"
        "2. NEVER make medical/weight-loss claims AND NEVER write 'medicina', 'medicamento', 'cura', 'curan', 'sana', 'tratamiento médico', 'diabetes', 'diabetis', 'insulina', 'metformina', 'ozempic', 'enfermedad', 'presión arterial', 'presión alta', 'glucosa', 'prediabetes', 'colesterol', 'hígado graso', 'adelgazar', 'bajar de peso', or 'reseta' (not even in negation).\n"
        f"{rule_3_4}"
        "5. NEVER repeat your previous outbound message. Output ONLY the exact plain-text message to send."
    )

    def _run_full_draft_gates(cand_text: str) -> tuple[bool, list[str]]:
        ok_l, iss_l = _lint_dm_with_bio(cand_text, allow_no_link=suppress_dup_link, required_link=dm_link)
        cqa_ok_l, cqa_iss_l = conversation_qa.validate_conversational_reply(
            cand_text,
            channel="direct_dm",
            buyer_name=buyer_name,
            inbound_msgs=clean_msgs,
            prior_outbound_msgs=clean_page_msgs,
            city_state=eff_city,
            dm_link="" if suppress_dup_link else dm_link,
            non_us_loc=non_us_loc,
            is_us_proxy=False,
            allow_no_link=suppress_dup_link,
            buyer_asked_for_link=buyer_asked_for_link,
            link_sends_count=link_sends_count,
            max_chars=max_chars,
        )
        all_iss = list(iss_l)
        if not cqa_ok_l:
            ok_l = False
            all_iss = list(dict.fromkeys(all_iss + list(cqa_iss_l)))
        try:
            import qa_closed_loop as _qcl_dr
            dyn_ok, dyn_iss = _qcl_dr.check_dynamic_lint_rules(cand_text, channel="dm")
            if not dyn_ok:
                ok_l = False
                all_iss = list(dict.fromkeys(all_iss + list(dyn_iss)))
        except Exception:
            pass
        return ok_l, all_iss

    fallback_reason = ""
    ai_provider = "pocket-station"
    ai_latency_ms: float = 0.0
    try:
        ai_ok, code, ms, ai_data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": prompt, "max_tokens": 160}, timeout=32.0)
        ai_latency_ms = float(ms or 0.0)
        if not ai_ok or not isinstance(ai_data, dict) or not ai_data.get("ok"):
            fallback_reason = f"Pocket AI failed (HTTP {code}): {ai_data}"
            steps.append({"step": "pocket_ai_draft", "status": "warn", "detail": f"fallback: {fallback_reason[:160]}", "ts": time.time()})
        else:
            ai_provider = str(ai_data.get("provider", "pocket-station"))
            ai_latency_ms = float(ai_data.get("latency_ms", ms) or 0.0)
            draft = block2_ai.sanitize_plain_text(str(ai_data.get("text") or ""))
            if suppress_dup_link and draft:
                draft = _strip_urls_clean(draft)
            if not draft:
                fallback_reason = "Pocket AI returned empty draft"
                steps.append({"step": "pocket_ai_draft", "status": "warn", "detail": fallback_reason, "ts": time.time()})
            else:
                if not suppress_dup_link and "amazon" not in draft.lower():
                    draft = f"{draft.rstrip(' .!')} — solo en Amazon EE. UU.".strip()
                draft = enforce_concise_closer_copy(
                    draft,
                    "" if suppress_dup_link else dm_link,
                    max_chars=max_chars,
                    strip_unasked_phone=not ask_phone,
                    gender_neutral=True,
                )
                lint_ok, lint_issues = _run_full_draft_gates(draft)
                steps.append({
                    "step": "pocket_ai_draft",
                    "status": "ok" if lint_ok else "warn",
                    "detail": f"tier={budget_tier} len={len(draft)}/{max_chars} lint_ok={lint_ok} no_dup_link={suppress_dup_link}",
                    "ts": time.time(),
                })
                if not lint_ok:
                    needs_fit = any(
                        ("too long" in str(i).lower())
                        or ("missing required bio link" in str(i).lower())
                        or ("url" in str(i).lower())
                        or ("amazon" in str(i).lower())
                        for i in lint_issues
                    )
                    if needs_fit:
                        if suppress_dup_link:
                            draft = _strip_urls_clean(draft)
                        elif "amazon" not in draft.lower():
                            draft = f"{draft.rstrip(' .!')} — solo en Amazon EE. UU.".strip()
                        draft = enforce_concise_closer_copy(
                            draft,
                            "" if suppress_dup_link else dm_link,
                            max_chars=max_chars,
                            strip_unasked_phone=not ask_phone,
                            gender_neutral=True,
                        )
                        lint_ok, lint_issues = _run_full_draft_gates(draft)
                        steps.append({"step": "auto_fit_lint", "status": "ok" if lint_ok else "warn", "detail": f"len={len(draft)} lint_ok={lint_ok}", "ts": time.time()})

                if lint_ok and len(draft) <= max_chars:
                    return {
                        "draft_text": draft,
                        "lint_ok": True,
                        "lint_issues": lint_issues,
                        "ai_provider": ai_provider,
                        "ai_latency_ms": ai_latency_ms,
                        "draft_source": "pocket_ai",
                        "fallback_reason": "",
                        "is_non_us_latam": False,
                        "non_us_location": "",
                        "allow_no_link": suppress_dup_link,
                        "copy_tier": budget_tier,
                        "max_chars": max_chars,
                    }
                fallback_reason = f"Pocket AI lint failed: {'; '.join(lint_issues)}"
    except Exception as e:
        fallback_reason = f"Pocket AI exception: {str(e)[:180]}"
        steps.append({"step": "pocket_ai_draft", "status": "warn", "detail": fallback_reason, "ts": time.time()})

    fb = draft_deterministic_fallback(
        buyer_name,
        latest_inbound,
        page_key=page_key,
        dm_link=dm_link,
        persona_voice=voice,
        prior_outbound_count=prior_outbound_count,
        omit_link=suppress_dup_link,
        prior_outbound_msgs=clean_page_msgs,
        city_state=eff_city,
    )
    steps.append({
        "step": "deterministic_fallback",
        "status": "ok" if fb["lint_ok"] else "fault",
        "detail": f"intent={fb['intent']} tier={fb.get('copy_tier')} len={len(fb['draft_text'])} reason={fallback_reason[:120]}",
        "ts": time.time(),
    })
    return {
        "draft_text": fb["draft_text"],
        "lint_ok": fb["lint_ok"],
        "lint_issues": fb["lint_issues"],
        "ai_provider": "deterministic-fallback",
        "ai_latency_ms": ai_latency_ms,
        "draft_source": "deterministic_fallback",
        "fallback_reason": fallback_reason,
        "is_non_us_latam": False,
        "non_us_location": "",
        "allow_no_link": suppress_dup_link,
        "copy_tier": fb.get("copy_tier", budget_tier),
        "max_chars": fb.get("max_chars", max_chars),
    }


def draft_closer_reply(
    buyer_name: str,
    inbound_text: str | list[str] = "",
    *,
    msgs: list[str] | None = None,
    page_messages: list[str] | None = None,
    bubble_timeline: list[dict[str, Any]] | None = None,
    has_link_card: bool = False,
    city_state: str = "",
    page_name: str = "",
    page_key: str = "sofia",
    dm_link: str = "",
    voice: str = "",
    memory_block: str = "",
    steps: list[dict[str, Any]] | None = None,
    prior_outbound_count: int = 0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Public Brick #11 entry point for concise, budget-enforced DM drafting (AI + fallback)."""
    pk = (page_key or _cur_page_key() or "sofia").strip().lower()
    if pk not in ("sofia", "carlos", "lupita"):
        pk = "sofia"
    pg = pages_registry.get_page(pk)
    resolved_page_name = (page_name or str(pg.get("page_name") or _cur_page())).strip()
    resolved_link = (dm_link or str(pg.get("dm_link") or pg.get("bio_link") or _cur_dm_link() or BIO_LINK)).strip()
    resolved_voice = (voice or str(pg.get("voice_style") or _cur_voice())).strip()
    if msgs is not None:
        msg_list = [str(m).strip() for m in msgs if str(m).strip()]
    elif isinstance(inbound_text, list):
        msg_list = [str(m).strip() for m in inbound_text if str(m).strip()]
    else:
        txt = str(inbound_text or "").strip()
        msg_list = [txt] if txt else []
    if not memory_block and buyer_name.strip():
        try:
            memory_block = buyer_memory.format_memory_and_persona_for_prompt(buyer_name, db_path=db_path, page_key=pk)
        except Exception:
            memory_block = ""
    local_steps = steps if steps is not None else []
    res = _generate_dm_draft(
        buyer_name=buyer_name,
        msgs=msg_list,
        page_messages=list(page_messages or []),
        page_name=resolved_page_name,
        page_key=pk,
        dm_link=resolved_link,
        voice=resolved_voice,
        memory_block=memory_block,
        steps=local_steps,
        prior_outbound_count=prior_outbound_count,
        bubble_timeline=bubble_timeline,
        has_link_card=has_link_card,
        city_state=city_state,
        asset_id=str(pg.get("asset_id") or ""),
        db_path=db_path,
    )
    res.setdefault("ok", bool(res.get("lint_ok", True)))
    return res


def open_and_draft_buyer(buyer: str, preview: str = "", page_key: str = "") -> dict[str, Any]:
    target_buyer = buyer.strip()
    if not target_buyer:
        return {"ok": False, "error": "Buyer name is required"}

    with _page_context(page_key):
        pk = _cur_page_key()
        aid = _cur_aid()
        pname = _cur_page()
        dm_link = _cur_dm_link()
        voice = _cur_voice()
        cache = _get_closer_cache(pk)
        t0 = time.monotonic()
        steps: list[dict[str, Any]] = []

        # Phase 1: Hold _BRAVE_LOCK ONLY for Android Brave UI navigation & scraping!
        with _BRAVE_LOCK:
            snap = _snap_brave(ensure_open=False)
            if (snap.get("package") or "").lower() != BRAVE_PKG:
                snap = _snap_brave(ensure_open=True)
            assert_brave_valid(snap)
            verified_aid = verify_asset_id(snap, aid)

            # Tap buyer thread and verify Header-Lock (with 1 automatic clean-reload retry if a new message shifted rows mid-tap)
            locked_buyer = ""
            active: dict[str, Any] = {}
            for attempt in range(2):
                threads = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
                match = next((t for t in threads if _actor_names_match(t["buyer"], target_buyer)), None)
                if match:
                    preview = preview or match["preview"]
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": match["ref"]}, timeout=8.0)
                    time.sleep(2.0)
                    snap = _snap_brave(ensure_open=False)
                    assert_brave_valid(snap)
                    verified_aid = verify_asset_id(snap, aid)

                active = parse_active_thread(snap, pname)
                if _snapshot_is_truncated_right_pane(snap, active):
                    snap = _filter_inbox_for_right_pane(snap, target_buyer=target_buyer)
                    assert_brave_valid(snap)
                    verified_aid = verify_asset_id(snap, aid)
                    active = parse_active_thread(snap, pname)
                    try:
                        verify_header_lock(active, target_buyer, expected_preview=preview)
                    except CloserSafetyAbort:
                        threads2 = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
                        match2 = next((t for t in threads2 if _actor_names_match(t["buyer"], target_buyer)), None)
                        if not match2:
                            snap = _search_inbox_for_buyer(snap, target_buyer)
                            assert_brave_valid(snap)
                            verified_aid = verify_asset_id(snap, aid)
                            threads2 = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
                            match2 = next((t for t in threads2 if _actor_names_match(t["buyer"], target_buyer)), None)
                            if not match2:
                                match2 = _find_search_dropdown_match(snap, target_buyer)
                            if not match2:
                                match2 = _find_direct_left_pane_buyer_el(snap, target_buyer, require_visible=False)
                        if match2:
                            preview = preview or match2.get("preview", "")
                            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": match2["ref"]}, timeout=8.0)
                            time.sleep(2.0)
                            snap = _snap_brave(ensure_open=False)
                            assert_brave_valid(snap)
                            verified_aid = verify_asset_id(snap, aid)
                            active = parse_active_thread(snap, pname)

                if not active["reply_ref"] and not active["buyer_messages"]:
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "swipe", "direction": "left"}, timeout=6.0)
                    time.sleep(0.9)
                    snap = _snap_brave(ensure_open=False)
                    assert_brave_valid(snap)
                    active = parse_active_thread(snap, pname)

                try:
                    locked_buyer = verify_header_lock(active, target_buyer, expected_preview=preview)
                    steps.append({"step": "header_lock", "status": "ok", "detail": f"Locked {locked_buyer} (attempt {attempt + 1})", "ts": time.time()})
                    break
                except CloserSafetyAbort as se:
                    steps.append({"step": "header_lock", "status": "retry" if attempt == 0 else "fault", "detail": str(se)[:160], "ts": time.time()})
                    if attempt == 0:
                        # Row likely shifted due to Instagram banner or incoming message — reload clean inbox and retry ONCE
                        snap = _snap_brave(navigate_inbox=True)
                        for _ in range(5):
                            if parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname):
                                time.sleep(1.8)
                                snap = _snap_brave(ensure_open=False)
                                break
                            time.sleep(1.5)
                            snap = _snap_brave(ensure_open=False)
                        assert_brave_valid(snap)
                        verified_aid = verify_asset_id(snap, aid)
                    else:
                        pipeline_guardrails.record_channel_failure(
                            "direct_dm",
                            error_code="HEADER_LOCK_ABORT",
                            reason=str(se)[:240],
                            actor_name=target_buyer,
                            page_key=pk,
                            snapshot=snap,
                            extra={"header_candidates": active.get("header_candidates") or [], "seen_buyer": active.get("seen_buyer") or ""},
                        )
                        raise

            sidebar_bio = extract_profile_sidebar_bio(snap, locked_buyer)

        # Phase 2: Release _BRAVE_LOCK BEFORE buyer_memory + Pocket AI HTTP calls (eliminates lock starvation!)
        raw_msgs = [
            m for m in (active["buyer_messages"] or [])
            if m and not _actor_names_match(m, locked_buyer)
            and not m.lower().startswith(("you are responding to a user comment", "you're replying to", "respondiendo a un comentario"))
        ]
        msgs = raw_msgs or ([preview] if preview else [])
        if preview and not any(preview.lower()[:20] in m.lower() for m in msgs):
            msgs = [preview] + msgs
        lead_eval = score_buyer_lead(
            locked_buyer,
            " ".join(msgs[-2:]) if msgs else preview,
            asset_id=verified_aid,
            page_name=pname,
        )
        lead_score = int(lead_eval.get("score") or 0)
        lead_tier = str(lead_eval.get("tier") or "")
        profile = buyer_memory.ingest_buyer_touchpoint(
            locked_buyer,
            inbound_messages=msgs,
            outbound_messages=active["page_messages"],
            profile_bio=sidebar_bio,
            page_key=pk,
        )
        memory_block = buyer_memory.format_memory_and_persona_for_prompt(locked_buyer, page_key=pk)
        coalesced_live = conversation_qa.coalesce_bubble_timeline(active.get("bubble_timeline"))
        trailing_burst = coalesced_live.get("trailing_buyer_burst") or msgs[-2:]

        gen = _generate_dm_draft(
            buyer_name=locked_buyer,
            msgs=msgs,
            page_messages=active["page_messages"],
            page_name=pname,
            page_key=pk,
            dm_link=dm_link,
            voice=voice,
            memory_block=memory_block,
            steps=steps,
            prior_outbound_count=int(profile.get("total_outbound") or 0),
            bubble_timeline=active.get("bubble_timeline"),
            has_link_card=bool(active.get("has_link_card")),
            city_state=str(profile.get("city_state") or ""),
            asset_id=verified_aid,
        )
        draft = str(gen["draft_text"])
        lint_ok = bool(gen["lint_ok"])
        lint_issues = list(gen["lint_issues"])

        rates = get_rate_stats("direct_dm", asset_id=verified_aid)
        _ledger_record_attempt_only(
            page_key=pk,
            asset_id=verified_aid,
            channel="direct_dm",
            actor_name=locked_buyer,
            inbound_text=" | ".join(trailing_burst[-2:]) if trailing_burst else (preview or (msgs[-1] if msgs else "")),
            score=lead_score,
            tier=lead_tier,
            outcome="waiting" if lint_ok else "failed",
            reason=("drafted" if lint_ok else "; ".join(lint_issues)),
            steps=steps,
            total_ms=round((time.monotonic() - t0) * 1000, 1),
        )

        draft_packet = {
            "ok": True,
            "page_key": pk,
            "page_name": pname,
            "asset_id_verified": verified_aid,
            "header_lock_buyer": locked_buyer,
            "score": lead_score,
            "tier": lead_tier,
            "profile": profile,
            "buyer_messages": msgs,
            "trailing_buyer_burst": trailing_burst,
            "page_messages": active["page_messages"],
            "has_link_card": bool(active.get("has_link_card")),
            "reply_ref": active["reply_ref"],
            "draft_text": draft,
            "lint_ok": lint_ok,
            "lint_issues": lint_issues,
            "ai_provider": gen["ai_provider"],
            "ai_latency_ms": gen["ai_latency_ms"],
            "draft_source": gen["draft_source"],
            "fallback_reason": gen["fallback_reason"],
            "is_non_us_latam": bool(gen["is_non_us_latam"]),
            "is_us_proxy": bool(gen.get("is_us_proxy")),
            "non_us_location": gen["non_us_location"],
            "allow_no_link": bool(gen.get("allow_no_link") or gen["is_non_us_latam"]),
            "rate_allowed": rates["allowed"],
            "rate_reason": rates["reason"],
            "sent": False,
            "created_at": time.time(),
        }
        cache["active_draft"] = draft_packet
        return draft_packet


def send_approved_dm(
    buyer: str,
    text: str,
    page_key: str = "",
    db_path: Path | None = None,
    *,
    allow_no_link: bool = False,
    require_buyer_last: bool = False,
) -> dict[str, Any]:
    target_buyer = (buyer or "").strip()
    if not target_buyer:
        return {"ok": False, "sent": False, "error": "Buyer name is required"}

    with _page_context(page_key):
        pk = _cur_page_key()
        aid = _cur_aid()
        pname = _cur_page()
        dm_link = _cur_dm_link()
        cache = _get_closer_cache(pk)

        clean_text = block2_ai.sanitize_plain_text(text)
        active_draft_pre = cache.get("active_draft")
        matching_pre = bool(active_draft_pre and _actor_names_match(active_draft_pre.get("header_lock_buyer", ""), target_buyer))
        is_no_link_draft = bool(
            allow_no_link
            or (
                matching_pre
                and (active_draft_pre.get("is_non_us_latam") or active_draft_pre.get("allow_no_link"))
            )
            or (
                not re.search(r"https?://|linktw\.in|linktwin\.co", clean_text, re.I)
                and "familia en ee. uu." in clean_text.lower()
            )
        )
        lint_ok, lint_issues = _lint_dm_with_bio(clean_text, allow_no_link=is_no_link_draft)
        pre_page_msgs = list(active_draft_pre.get("page_messages") or []) if matching_pre else []
        pre_city = str(((active_draft_pre.get("profile") or {}).get("city_state") or "")) if matching_pre else ""
        cqa_ok, cqa_issues = conversation_qa.validate_conversational_reply(
            clean_text,
            channel="direct_dm",
            buyer_name=target_buyer,
            prior_outbound_msgs=pre_page_msgs,
            city_state=pre_city,
            dm_link="" if is_no_link_draft else dm_link,
            is_us_proxy=bool(matching_pre and active_draft_pre.get("is_us_proxy")),
            allow_no_link=is_no_link_draft,
            buyer_asked_for_link=True,
        )
        if not cqa_ok:
            lint_ok = False
            lint_issues = list(dict.fromkeys(list(lint_issues) + list(cqa_issues)))
        try:
            import qa_closed_loop as _qcl_lint
            dyn_ok, dyn_issues = _qcl_lint.check_dynamic_lint_rules(clean_text, channel="dm")
            if not dyn_ok:
                lint_ok = False
                lint_issues = list(dict.fromkeys(list(lint_issues) + list(dyn_issues)))
        except Exception:
            pass
        if not lint_ok:
            return {"ok": False, "sent": False, "error": "Compliance lint failed: " + "; ".join(lint_issues), "lint_issues": lint_issues}
        effective_verify_link = "" if is_no_link_draft else dm_link

        t0 = time.monotonic()
        steps: list[dict[str, Any]] = []

        def _add_step(name: str, status: str, detail: str = "") -> None:
            steps.append({"step": name, "status": status, "detail": str(detail)[:200], "ts": time.time()})

        with _BRAVE_LOCK:
            rates = get_rate_stats("direct_dm", db_path=db_path, asset_id=aid)
            if not rates["allowed"]:
                return {"ok": False, "sent": False, "error": f"Rate ceiling reached: {rates['reason']}"}

            cached_preview = ""
            cached_score = 0
            cached_tier = ""
            active_draft = cache.get("active_draft")
            if active_draft and _actor_names_match(active_draft.get("header_lock_buyer", ""), target_buyer):
                msgs = active_draft.get("buyer_messages") or []
                cached_preview = msgs[-1] if msgs else ""
                cached_score = int(active_draft.get("score") or 0)
                cached_tier = str(active_draft.get("tier") or "")
            if cached_score <= 0 and cached_preview:
                ev = score_buyer_lead(target_buyer, cached_preview, asset_id=aid, page_name=pname, db_path=db_path)
                cached_score = int(ev.get("score") or 0)
                cached_tier = str(ev.get("tier") or "")

            # WRITE-AHEAD INTENT LOCK: Acquire BEFORE touching Brave UI / typing / tapping Send!
            intent = _ledger_begin_send_intent(
                page_key=pk,
                asset_id=aid,
                channel="direct_dm",
                actor_name=target_buyer,
                post_title="",
                inbound_text=cached_preview,
                draft_text=clean_text,
                score=cached_score,
                tier=cached_tier,
                db_path=db_path,
            )
            item_id = intent.get("item_id")
            attempt_id = intent.get("attempt_id")
            if not intent.get("allowed", True):
                reason = str(intent.get("reason") or "blocked")
                _add_step("begin_send_intent", "blocked", reason)
                return {
                    "ok": False,
                    "sent": False,
                    "blocked": True,
                    "reason": reason,
                    "error": f"Ledger blocked duplicate send ({reason})",
                    "item_id": item_id,
                    "attempt_id": attempt_id,
                }
            _add_step("begin_send_intent", "ok", f"item={item_id} attempt={attempt_id}")

            submitted = False
            try:
                # Fresh fail-closed re-verification right before typing/sending!
                snap = _snap_brave(ensure_open=False)
                assert_brave_valid(snap)
                verified_aid = verify_asset_id(snap, aid)
                active = parse_active_thread(snap, pname)
                try:
                    locked_buyer = verify_header_lock(active, target_buyer, expected_preview=cached_preview)
                except CloserSafetyAbort:
                    if _snapshot_is_truncated_right_pane(snap, active):
                        snap = _filter_inbox_for_right_pane(snap, target_buyer=target_buyer)
                        assert_brave_valid(snap)
                        verified_aid = verify_asset_id(snap, aid)
                        active = parse_active_thread(snap, pname)
                        try:
                            verify_header_lock(active, target_buyer, expected_preview=cached_preview)
                        except CloserSafetyAbort:
                            threads2 = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
                            match2 = next((t for t in threads2 if _actor_names_match(t["buyer"], target_buyer)), None)
                            if match2:
                                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": match2["ref"]}, timeout=8.0)
                                time.sleep(2.0)
                                snap = _snap_brave(ensure_open=False)
                                assert_brave_valid(snap)
                                verified_aid = verify_asset_id(snap, aid)
                                active = parse_active_thread(snap, pname)
                        locked_buyer = verify_header_lock(active, target_buyer, expected_preview=cached_preview)
                    else:
                        raise
                _add_step("header_lock", "ok", f"Locked {locked_buyer}")

                # LIVE ANTI-PARROT & TURN-OWNERSHIP GUARD (pre-submit!)
                live_coalesced = conversation_qa.coalesce_bubble_timeline(active.get("bubble_timeline"))
                live_page_msgs = live_coalesced.get("page_messages") or active.get("page_messages") or []
                is_live_dup, live_dup_reason = conversation_qa.check_anti_repeat(clean_text, live_page_msgs)
                if is_live_dup:
                    err = f"Anti-parrot blocked repeat outbound before typing ({live_dup_reason})"
                    _add_step("anti_parrot_guard", "blocked", err)
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=True,
                        steps=steps, total_ms=round((time.monotonic() - t0) * 1000, 1), db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "blocked": True, "reason": live_dup_reason, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                if require_buyer_last and live_coalesced.get("last_sender") == "page":
                    err = "Turn-ownership guard: last live bubble is already from Page — aborted auto double-send"
                    _add_step("turn_ownership_guard", "blocked", err)
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=True,
                        steps=steps, total_ms=round((time.monotonic() - t0) * 1000, 1), db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "blocked": True, "reason": "turn_ownership_page_last", "error": err, "item_id": item_id, "attempt_id": attempt_id}

                if not active["reply_ref"]:
                    err = "Reply input box not visible on screen — re-open buyer thread first"
                    _add_step("locate_composer", "fault", err)
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=False,
                        steps=steps, total_ms=round((time.monotonic() - t0) * 1000, 1), db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "error": err, "item_id": item_id, "attempt_id": attempt_id}

                # Step 1: Paste text into Meta Business Suite's React contenteditable composer (submit=False!)
                ok, code, ms, data = _http_json(
                    "POST",
                    f"{PHONE_STATION_URL}/act",
                    {"action": "type", "target": active["reply_ref"], "value": clean_text, "submit": False, "include_snapshot": False},
                    timeout=12.0,
                )
                if not (ok and isinstance(data, dict) and data.get("ok")):
                    err = f"Failed pasting into Brave composer (HTTP {code}): {data}"
                    _add_step("paste_draft", "fault", err)
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=False,
                        steps=steps, total_ms=round((time.monotonic() - t0) * 1000, 1), db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                _add_step("paste_draft", "ok", f"Pasted ({ms}ms)")

                # Step 2: Locate explicit Meta Business Suite "Send" button & verify non-placeholder composer content
                def _inspect_mid_elements(elements: list[dict[str, Any]]) -> tuple[str | None, bool]:
                    found_send: str | None = None
                    filled = False
                    first_word = clean_text.split()[0].lower() if clean_text.split() else ""
                    draft_prefix = clean_text[:16].strip().lower()
                    bio_slug = effective_verify_link.lower().split("://", 1)[-1].rstrip("/") if effective_verify_link else ""
                    for el in elements:
                        lbl = (el.get("label") or "").replace("\u200b", "").strip()
                        low = lbl.lower()
                        bounds = el.get("bounds") or []
                        if el.get("role") == "input" and el.get("resource_id") != "url_bar":
                            if low in ("search", "buscar", "add label", "agregar etiqueta", "add note", "agregar nota", "filter", "filtrar"):
                                continue
                            if any(k in low for k in ("add label", "agregar etiqueta", "add note", "agregar nota")):
                                continue
                            if bounds and len(bounds) >= 2 and bounds[0] >= 800 and bounds[1] < 1400:
                                continue
                            if not _is_placeholder_input_label(lbl):
                                if (
                                    (draft_prefix and draft_prefix in low)
                                    or (first_word and first_word in low and len(lbl) >= 15)
                                    or (bio_slug and bio_slug in low)
                                ):
                                    filled = True
                        if el.get("role") == "button" and (
                            low == "send" or low == "enviar" or low.startswith("press enter to send") or low == "send message"
                        ):
                            found_send = f"@{el['ref']}"
                            filled = True
                    return found_send, filled

                time.sleep(0.7)
                mid_snap = _snap_brave(ensure_open=False)
                assert_brave_valid(mid_snap)
                send_ref, composer_filled = _inspect_mid_elements(mid_snap.get("elements") or [])

                # If Send button didn't render yet, re-snap ONCE after 1.0s — NEVER double-paste with submit=True!
                if not send_ref:
                    time.sleep(1.0)
                    mid_snap2 = _snap_brave(ensure_open=False)
                    assert_brave_valid(mid_snap2)
                    send_ref2, composer_filled2 = _inspect_mid_elements(mid_snap2.get("elements") or [])
                    send_ref = send_ref2
                    composer_filled = composer_filled or composer_filled2

                if not composer_filled or not send_ref:
                    err = (
                        "ZERO-TRUST ABORT: Send/Enviar button did not appear after paste (aborted cleanly without double-typing)"
                        if composer_filled and not send_ref
                        else "ZERO-TRUST ABORT: Text did not register inside Meta Business Suite composer (Send button did not appear)"
                    )
                    _add_step("locate_send_button", "fault", err)
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=False,
                        steps=steps, total_ms=round((time.monotonic() - t0) * 1000, 1), db_path=db_path,
                    )
                    return {
                        "ok": False,
                        "sent": False,
                        "error": err,
                        "debug_method": data.get("method"),
                        "item_id": item_id,
                        "attempt_id": attempt_id,
                    }
                _add_step("locate_send_button", "ok", f"send_ref={send_ref}")

                # Step 3: Tap Send button (single submit — NEVER double-paste!)
                submitted = True
                s_ok, s_code, _, s_data = _http_json(
                    "POST",
                    f"{PHONE_STATION_URL}/act",
                    {"action": "tap", "target": send_ref, "include_snapshot": False},
                    timeout=10.0,
                )
                if not (s_ok and isinstance(s_data, dict) and s_data.get("ok")):
                    err = f"Failed tapping Send button {send_ref} (HTTP {s_code}): {s_data}"
                    _add_step("tap_send", "fault", err)
                    total_ms = round((time.monotonic() - t0) * 1000, 1)
                    if s_code == 0:
                        # Transport timeout after tap request dispatched -> ambiguous, fail-closed lock!
                        _ledger_finalize_unconfirmed_locked(
                            item_id, attempt_id, outbound_text=clean_text, reason=err,
                            steps=steps, total_ms=total_ms, db_path=db_path,
                        )
                        return {"ok": False, "sent": False, "unconfirmed_locked": True, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=False,
                        steps=steps, total_ms=total_ms, db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                _add_step("tap_send", "ok", f"Tapped {send_ref}")

                # Step 4: 4 x 1.2s (4.8s) Zero-Trust Post-Send Delivery Verification Poll!
                sent_ok = False
                v_meta: dict[str, Any] = {}
                last_post_snap: dict[str, Any] | None = None
                for poll_idx in range(4):
                    time.sleep(1.2)
                    post_snap = _snap_brave(ensure_open=False)
                    last_post_snap = post_snap
                    assert_brave_valid(post_snap)
                    post_els = post_snap.get("elements") or []
                    sent_ok, v_meta = verify_dm_post_send(post_els, clean_text, effective_verify_link)
                    _add_step("post_send_poll", "ok" if sent_ok else "pending", f"poll={poll_idx + 1}/4 meta={v_meta}")
                    if sent_ok:
                        break

            except CloserSafetyAbort as se:
                total_ms = round((time.monotonic() - t0) * 1000, 1)
                _add_step("safety_abort", "fault", str(se))
                if submitted:
                    _ledger_finalize_unconfirmed_locked(
                        item_id, attempt_id, outbound_text=clean_text, reason=str(se),
                        steps=steps, total_ms=total_ms, db_path=db_path,
                    )
                else:
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=str(se), mark_skipped=False,
                        steps=steps, total_ms=total_ms, db_path=db_path,
                    )
                raise

            total_ms = round((time.monotonic() - t0) * 1000, 1)
            like_restored = bool(v_meta.get("like_restored"))
            input_empty = bool(v_meta.get("composer_cleared"))
            bubble_found = bool(v_meta.get("bubble_found"))

            if sent_ok:
                conn = init_db(db_path)
                try:
                    conn.execute(
                        "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                        (time.time(), "direct_dm", verified_aid, locked_buyer, clean_text),
                    )
                    conn.commit()
                finally:
                    conn.close()
                buyer_memory.ingest_buyer_touchpoint(locked_buyer, outbound_messages=[clean_text], page_key=pk, db_path=db_path)
                _ledger_finalize_confirmed(
                    item_id, attempt_id, outbound_text=clean_text, steps=steps, total_ms=total_ms, db_path=db_path
                )
                pipeline_guardrails.record_channel_success("direct_dm", page_key=pk)
                qa_rec = qa_screenshots.capture_qa_evidence(
                    channel="direct_dm",
                    page_key=pk,
                    asset_id=verified_aid,
                    page_name=pname,
                    actor_name=locked_buyer,
                    stage="post_send_verified",
                    outcome="ok",
                    inbound_text=cached_preview,
                    outbound_text=clean_text,
                    draft_source=str((active_draft or {}).get("draft_source") or ""),
                    allow_no_link=bool(is_no_link_draft),
                    is_non_us_latam=bool((active_draft or {}).get("is_non_us_latam")),
                    captured_while_locked=True,
                    extra={"like_restored": like_restored, "bubble_found": bubble_found, "latency_ms": total_ms},
                    db_path=db_path,
                )
                if callable(getattr(engagement_ledger, "attach_qa_proof", None)) and isinstance(qa_rec, dict) and qa_rec.get("capture_id"):
                    engagement_ledger.attach_qa_proof(
                        item_id,
                        attempt_id,
                        qa_capture_id=str(qa_rec.get("capture_id") or ""),
                        qa_image_url=str(qa_rec.get("image_url") or ""),
                        db_path=db_path,
                    )
                # Phase 3 Closed-Loop: diff human-edited DM against active AI draft
                try:
                    import qa_closed_loop as _qcl
                    ai_orig = str(
                        (active_draft or {}).get("draft_text")
                        or (active_draft or {}).get("reply_text")
                        or (active_draft or {}).get("draft")
                        or ""
                    )
                    if ai_orig:
                        _qcl.record_dm_edit_diff(
                            page_key=pk,
                            buyer_name=locked_buyer,
                            ai_draft=ai_orig,
                            final_sent=clean_text,
                            inbound_text=cached_preview,
                        )
                except Exception:
                    pass
                cache["active_draft"] = None
                for ld in cache.get("leads") or []:
                    if _actor_names_match(ld.get("buyer", ""), locked_buyer):
                        ld["needs_reply"] = False
                        ld["tier"] = "replied"
                        ld["reason"] = "Sent & verified just now"
                return {
                    "ok": True,
                    "sent": True,
                    "page_key": pk,
                    "verified_delivery": {"like_restored": like_restored, "input_empty": input_empty, "bubble_found": bubble_found, "send_ref": send_ref},
                    "buyer": locked_buyer,
                    "asset_id_verified": verified_aid,
                    "latency_ms": total_ms,
                    "item_id": item_id,
                    "attempt_id": attempt_id,
                    "qa_capture_id": qa_rec.get("capture_id", ""),
                    "error": "",
                }

            # Ambiguous AFTER tapping Send -> PERMANENTLY LOCKED as unconfirmed_locked (ZERO AUTO-RETRY!)
            lock_err = "Post-send check could not confirm composer cleared / message delivered — locked for human review"
            _ledger_finalize_unconfirmed_locked(
                item_id, attempt_id, outbound_text=clean_text, reason=lock_err,
                steps=steps, total_ms=total_ms, db_path=db_path,
            )
            br = pipeline_guardrails.record_channel_failure(
                "direct_dm",
                error_code="UNCONFIRMED_SEND",
                reason=lock_err,
                actor_name=locked_buyer,
                page_key=pk,
                snapshot=last_post_snap,
            )
            qa_fail = qa_screenshots.capture_qa_evidence(
                channel="direct_dm",
                page_key=pk,
                asset_id=verified_aid,
                page_name=pname,
                actor_name=locked_buyer,
                stage="unconfirmed_locked",
                outcome="fail",
                inbound_text=cached_preview,
                outbound_text=clean_text,
                draft_source=str((active_draft or {}).get("draft_source") or ""),
                allow_no_link=bool(is_no_link_draft),
                error_code="UNCONFIRMED_SEND",
                reason=lock_err,
                captured_while_locked=True,
                db_path=db_path,
            )
            if callable(getattr(engagement_ledger, "attach_qa_proof", None)) and isinstance(qa_fail, dict) and qa_fail.get("capture_id"):
                engagement_ledger.attach_qa_proof(
                    item_id,
                    attempt_id,
                    qa_capture_id=str(qa_fail.get("capture_id") or ""),
                    qa_image_url=str(qa_fail.get("image_url") or ""),
                    db_path=db_path,
                )
            cache["active_draft"] = None
            for ld in cache.get("leads") or []:
                if _actor_names_match(ld.get("buyer", ""), locked_buyer):
                    ld["needs_reply"] = False
                    ld["tier"] = "unconfirmed_locked"
                    ld["reason"] = "Unconfirmed after send — locked for human review"
            return {
                "ok": False,
                "sent": False,
                "unconfirmed_locked": True,
                "breaker_tripped": bool(br.get("just_tripped")),
                "forensics_path": br.get("forensics_path", ""),
                "page_key": pk,
                "verified_delivery": {"like_restored": like_restored, "input_empty": input_empty, "bubble_found": bubble_found, "send_ref": send_ref},
                "buyer": locked_buyer,
                "asset_id_verified": verified_aid,
                "latency_ms": total_ms,
                "item_id": item_id,
                "attempt_id": attempt_id,
                "error": lock_err,
            }


def build_block3_humanized(
    paused: bool,
    rates: dict[str, Any],
    leads: list[dict[str, Any]],
    last_scan_ts: float,
    *,
    page_name: str | None = None,
) -> dict[str, Any]:
    pname = str(page_name or _cur_page() or DEFAULT_PAGE_NAME)
    pending = [l for l in leads if l.get("needs_reply")]
    hot = [l for l in pending if l.get("tier") == "hot"]

    # Card 1: Waiting buyers
    if not last_scan_ts:
        c_leads = {
            "chip": "Not scanned",
            "level": "warn",
            "headline": "Tap Scan Brave Inbox to read waiting buyers.",
            "detail": f"Reads {pname}'s live Messenger list directly from Android Brave (zero Meta API).",
        }
    elif hot:
        top_names = ", ".join(h["buyer"] for h in hot[:3])
        c_leads = {
            "chip": f"{len(hot)} hot",
            "level": "warn",
            "headline": f"{len(hot)} hot buying-intent leads waiting ({len(pending)} unread total).",
            "detail": f"Top buyers asking about price/how to buy: {top_names}.",
        }
    elif pending:
        c_leads = {
            "chip": f"{len(pending)} waiting",
            "level": "ok",
            "headline": f"{len(pending)} warm messages waiting in {pname}'s Inbox.",
            "detail": "Tap any buyer below to draft a free Spanish reply and review before sending.",
        }
    else:
        c_leads = {
            "chip": "Inbox clear",
            "level": "ok",
            "headline": "All visible Messenger conversations have been handled.",
            "detail": "Run another scan whenever new Reel traffic comes in.",
        }

    # Card 2: Pace & anti-ban ceiling
    c_pace = {
        "chip": "Safe pace" if rates["allowed"] else "Cap reached",
        "level": "ok" if rates["allowed"] else "warn",
        "headline": f"Sent {rates['day_count']} / {rates['max_day']} DMs today ({rates['hr_count']}/{rates['max_hr']} this hr).",
        "detail": f"Strict hourly and daily ceilings protect {pname}'s Page from Meta spam limits.",
    }

    # Card 3: Header-Lock & Compliance
    c_safety = {
        "chip": "Armed",
        "level": "ok",
        "headline": "Header-Lock + Compliance Filter guard every single DM.",
        "detail": "Verifies exact recipient identity and blocks forbidden medical words before typing.",
    }

    # Card 4: Closer Mode
    auto_st = get_auto_status()
    if paused:
        c_mode = {
            "chip": "Paused (Safe)",
            "level": "warn",
            "headline": "Background Auto-Closer is paused (Manual 1-tap mode).",
            "detail": "Tap Start 24/7 Auto-Closer when you want the phone to reply to hot leads automatically.",
        }
    elif auto_st["running_sweep"]:
        c_mode = {
            "chip": "Replying now",
            "level": "ok",
            "headline": f"Auto-Closer is working right now ({auto_st['current_buyer'] or 'scanning inbox'}).",
            "detail": f"Safe cadence: max {auto_st['config']['max_per_sweep']} hot buyers every {auto_st['config']['sweep_interval_sec'] // 60} min.",
        }
    else:
        c_mode = {
            "chip": "Auto 24/7 ON",
            "level": "ok",
            "headline": f"24/7 Auto-Closer is ACTIVE ({auto_st['auto_sent_total']} auto-sent · next sweep in {auto_st['next_sweep_in_sec']}s).",
            "detail": f"Last sweep: {auto_st['last_summary']}. Tap Pause anytime to stop immediately.",
        }

    if not rates["allowed"]:
        level, badge = "warn", "Hourly/daily cap reached"
        verdict = "DM pace ceiling reached — resting safely until the next window."
        explain = f"{pname} already sent {rates['day_count']}/{rates['max_day']} today ({rates['hr_count']}/{rates['max_hr']} this hr). Anti-ban limits are doing their job."
        cta, cta_action = "Scan Inbox (read-only)", "scan_inbox"
    elif hot:
        level, badge = "warn", f"{len(hot)} hot buyers ready"
        verdict = f"{len(hot)} hot Spanish buyers are asking how to buy right now."
        explain = "Review and approve their free $0 Spanish drafts one by one — every reply checks Header-Lock and Meta compliance before sending."
        cta, cta_action = "Scan fresh Inbox", "scan_inbox"
    elif not last_scan_ts:
        level, badge = "ok" if not paused else "warn", "Paused (Manual Review)" if paused else "Ready to scan"
        verdict = f"{pname}'s Brave DM Closer is connected and protected by Header-Lock."
        explain = "Tap Scan Brave Inbox to pull the latest waiting buyers from Brave and prepare compliant $0 drafts."
        cta, cta_action = "Scan Brave Inbox now", "scan_inbox"
    else:
        level, badge = "ok", "Inbox up to date"
        verdict = f"{pname}'s Messenger Inbox is clear and protected."
        explain = f"Sent {rates['day_count']} replies today inside safe anti-ban caps."
        cta, cta_action = "Scan Brave Inbox", "scan_inbox"

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cta": cta,
        "cta_action": cta_action,
        "cards": {
            "leads": c_leads,
            "pace": c_pace,
            "safety": c_safety,
            "mode": c_mode,
        },
        "footer": f"Page: {pname} · Pace {rates['hr_count']}/{rates['max_hr']} hr · {'PAUSED' if paused else 'ACTIVE'}",
    }


def _extract_linktwin_slug(url: str) -> str:
    s = str(url or "").strip().rstrip("/")
    if not s:
        return ""
    return s.split("/")[-1].lower()


def _load_linktwin_slug_clicks() -> dict[str, int]:
    env_dir = os.environ.get("NODE_CONTROL_DATA_DIR", "").strip()
    if env_dir:
        candidates = [Path(env_dir) / "block5_linktwin_cache.json"]
    else:
        candidates = [
            Path.home() / "station-node-control" / "data" / "block5_linktwin_cache.json",
            Path(__file__).resolve().parent / "data" / "block5_linktwin_cache.json",
        ]
    for cache_path in candidates:
        try:
            if not cache_path.is_file():
                continue
            raw = json.loads(cache_path.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(raw, dict):
                continue
            sc = raw.get("slug_clicks") or {}
            if isinstance(sc, dict):
                out: dict[str, int] = {}
                for k, v in sc.items():
                    sk = str(k or "").strip().lower()
                    if not sk:
                        continue
                    try:
                        out[sk] = int(v or 0)
                    except (TypeError, ValueError):
                        out[sk] = 0
                return out
        except Exception:
            continue
    return {}


def build_cockpit_attribution(page_key: str = "all", db_path: Path | None = None) -> dict[str, Any]:
    """Combine registered pages, live LinkTw.in slug clicks, and per-page DM funnel metrics."""
    scope_pk = (page_key or "all").strip().lower() or "all"
    pages_raw = pages_registry.load_pages()
    slug_clicks = _load_linktwin_slug_clicks()
    funnel = buyer_memory.build_sales_funnel_summary(page_key="all", db_path=db_path)
    per_page = funnel.get("per_page") or {}

    pages_out: list[dict[str, Any]] = []
    tot_clicks = 0
    tot_dms = 0
    mc_count = 0

    for pg in pages_raw:
        if not isinstance(pg, dict):
            continue
        pk = str(pg.get("page_key") or "").strip().lower()
        if not pk:
            continue
        dm_link = str(pg.get("dm_link") or pg.get("bio_link") or "").strip()
        slug = _extract_linktwin_slug(dm_link)
        lt_clicks = int(slug_clicks.get(slug) or 0) if slug else 0
        p_stats = per_page.get(pk) or {}
        waiting_hot = int(p_stats.get("waiting_hot") or 0)
        stalled_24h = int(p_stats.get("stalled_24h") or 0)
        link_sent = int(p_stats.get("link_sent") or 0)
        purchased = int(p_stats.get("purchased") or 0)
        dm_links_sent = link_sent + stalled_24h + purchased
        click_to_dm_pct = round((lt_clicks / dm_links_sent) * 100.0, 1) if dm_links_sent > 0 else 0.0
        mc_managed = bool(pg.get("manychat_managed", False))

        tot_clicks += lt_clicks
        tot_dms += dm_links_sent
        if mc_managed:
            mc_count += 1

        pages_out.append(
            {
                "page_key": pk,
                "page_name": str(pg.get("page_name") or pk),
                "dm_link": dm_link,
                "slug": slug,
                "manychat_managed": mc_managed,
                "enabled": bool(pg.get("enabled", False)),
                "linktwin_clicks": lt_clicks,
                "dm_links_sent": dm_links_sent,
                "waiting_hot": waiting_hot,
                "stalled_24h": stalled_24h,
                "click_to_dm_pct": click_to_dm_pct,
            }
        )

    return {
        "scope_page_key": scope_pk,
        "pages": pages_out,
        "totals": {
            "linktwin_clicks": tot_clicks,
            "dm_links_sent": tot_dms,
            "manychat_pages_count": mc_count,
        },
    }


def collect_block3_status(page_key: str = "") -> dict[str, Any]:
    req_pk = (page_key or "").strip().lower()
    funnel_scope = "all" if req_pk in ("", "all") else req_pk
    with _page_context("" if req_pk == "all" else req_pk):
        pk = _cur_page_key()
        pname = _cur_page()
        aid = _cur_aid()
        cache = _get_closer_cache(pk)
        paused = is_closer_paused()
        dm_paused = _is_page_dm_paused(pk)
        rates = get_rate_stats("direct_dm", asset_id=aid)
        fleet_rates = get_rate_stats("direct_dm", all_pages=True)
        rates["fleet_hr_count"] = fleet_rates["hr_count"]
        rates["fleet_day_count"] = fleet_rates["day_count"]
        rates["fleet_recent_sends"] = fleet_rates["recent_sends"]
        if req_pk == "all":
            rates["recent_sends"] = fleet_rates["recent_sends"]
        leads = list(cache.get("leads") or [])
        last_scan_ts = float(cache.get("last_scan_ts") or 0.0)
        humanized = build_block3_humanized(paused or dm_paused, rates, leads, last_scan_ts, page_name=pname)
        dna = buyer_memory.build_clientele_dna()
        personas = buyer_memory.list_personas()
        profiles = buyer_memory.list_buyer_profiles(limit=25)
        funnel = buyer_memory.build_sales_funnel_summary(page_key=funnel_scope)
        nudges_data = buyer_memory.list_nudge_candidates(page_key=funnel_scope)
        nudge_rates = get_rate_stats("direct_dm_nudge", asset_id=aid, all_pages=(funnel_scope == "all"))
        auto_cfg = load_auto_config()
        cockpit = build_cockpit_attribution(page_key=funnel_scope)
        breakers = pipeline_guardrails.get_breakers_status()
        return {
            "ok": True,
            "block": 3,
            "timestamp": time.time(),
            "page_key": pk,
            "scope_page_key": funnel_scope,
            "page_name": pname,
            "asset_id": aid,
            "dm_link": _cur_dm_link(),
            "paused": paused,
            "dm_paused": dm_paused,
            "rates": {k: v for k, v in rates.items() if k != "recent_buyers_24h"},
            "last_scan_ts": last_scan_ts,
            "leads": leads,
            "active_draft": cache.get("active_draft"),
            "auto_closer": get_auto_status(),
            "funnel": funnel,
            "clientele_dna": dna,
            "personas": personas,
            "profiles": profiles,
            "humanized": humanized,
            "nudges": {
                **nudges_data,
                "rates": {k: v for k, v in nudge_rates.items() if k != "recent_buyers_24h"},
                "auto_nudge_enabled": bool(auto_cfg.get("auto_nudge_enabled", False)),
            },
            "cockpit": cockpit,
            "breakers": breakers,
        }


# ---------------------------------------------------------------------------
# Brick #5: Safe 24h / 72h Ghosted-Buyer Recovery Nudge Engine
# ---------------------------------------------------------------------------

NUDGE_TEMPLATES: dict[str, dict[int, tuple[str, ...]]] = {
    "sofia": {
        1: (
            "Hola{g_name}, ¿te quedó alguna duda sobre las gomitas Rootation Berberine Gummies o pudiste ver el enlace de arriba en Amazon EE. UU.? Con gusto te ayudo.",
            "Hola{g_name}, paso a saludarte y ver si pudiste abrir el enlace de arriba en Amazon EE. UU. (Rootation Berberine Gummies). Cualquier duda aquí sigo.",
            "Hola{g_name}, solo quería confirmar si lograste ver las 60 gomitas sin azúcar en el enlace de arriba de Amazon EE. UU. Si tienes cualquier pregunta, escríbeme.",
        ),
        2: (
            "Hola{g_name}, te dejo el enlace de arriba en Amazon EE. UU. guardado por si luego te animas con las Rootation Berberine Gummies, sin compromiso. ¡Excelente día!",
            "Hola{g_name}, último mensajito sin presión: arriba queda el enlace oficial de Amazon EE. UU. para Rootation Berberine Gummies por si más adelante te decides.",
            "Hola{g_name}, ya no te quito tiempo. Arriba queda guardado el enlace de Amazon EE. UU. (Rootation Berberine Gummies) por si luego te animas, cero compromiso.",
        ),
    },
    "carlos": {
        1: (
            "Qué tal{g_name}, ¿pudiste abrir el enlace de arriba en Amazon EE. UU. para ver Rootation Berberine Gummies? Si tienes cualquier duda, aquí ando para ayudarte.",
            "Hola{g_name}, paso breve a confirmar si te cargó bien el enlace de arriba en Amazon EE. UU. (Rootation Berberine Gummies). Cualquier pregunta, me avisas.",
            "Qué tal{g_name}, solo quería saber si pudiste revisar las 60 gomitas sin azúcar en el enlace de arriba de Amazon EE. UU. Con gusto te aclaro cualquier duda.",
        ),
        2: (
            "Qué tal{g_name}, arriba te queda a la mano el enlace de Amazon EE. UU. (Rootation Berberine Gummies) por si luego te animas, sin compromiso. ¡Saludos y buen día!",
            "Hola{g_name}, último aviso sin presión: arriba queda el enlace oficial de Amazon EE. UU. para Rootation Berberine Gummies por si después decides pedirlas.",
            "Qué tal{g_name}, no te quito más tiempo. Arriba queda guardado el enlace de Amazon EE. UU. (Rootation Berberine Gummies) por si luego te animas, cero compromiso.",
        ),
    },
    "lupita": {
        1: (
            "Hola{g_name}, ¿pudiste ver Rootation Berberine Gummies en el enlace de arriba de Amazon EE. UU.? Si tienes alguna duda sobre cómo pedirlas, con gusto te ayudo.",
            "Hola{g_name}, ¿te cargó bien la página en el enlace de arriba de Amazon EE. UU. (Rootation Berberine Gummies)? Cualquier pregunta que tengas, aquí sigo.",
            "Hola{g_name}, pasaba a ver si revisaste las 60 gomitas sin azúcar en el enlace de arriba de Amazon EE. UU. Si necesitas alguna ayuda, escríbeme con confianza.",
        ),
        2: (
            "Hola{g_name}, arriba te queda guardado el enlace de Amazon EE. UU. (Rootation Berberine Gummies) por si luego te animas, sin compromiso. ¡Un abrazo y aquí sigo!",
            "Hola{g_name}, último mensajito con cariño y cero presión: arriba queda el enlace de Amazon EE. UU. para Rootation Berberine Gummies por si luego te decides.",
            "Hola{g_name}, ya no te quito más tiempo. Arriba queda guardado el enlace de Amazon EE. UU. (Rootation Berberine Gummies) por si después te animas con calma.",
        ),
    },
}

NUDGE_CASH_R1_TEMPLATES: dict[str, tuple[str, ...]] = {
    "sofia": (
        "Hola{g_name}, si no usas tarjeta, recuerda que con una Amazon Gift Card en efectivo de Walmart o CVS puedes pedirlas directo usando el enlace de arriba en Amazon EE. UU.",
    ),
    "carlos": (
        "Hola{g_name}, si prefieres pagar en efectivo sin tarjeta, con una Amazon Gift Card de Walmart o CVS las pides fácil usando el enlace de arriba en Amazon EE. UU.",
    ),
    "lupita": (
        "Hola{g_name}, si no tienes tarjeta, en Walmart o Walgreens compras una Amazon Gift Card en efectivo y las pides muy fácil con el enlace de arriba en Amazon EE. UU.",
    ),
}


def _find_nudge_candidate(
    buyer_name: str,
    *,
    page_key: str = "all",
    now: float | None = None,
    db_path: Path | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    res = buyer_memory.list_nudge_candidates(page_key or "all", now=now, db_path=db_path)
    target = (buyer_name or "").strip()
    target_norm = _normalize_actor(target)
    for cand in res.get("candidates") or []:
        if (
            cand.get("buyer_key") == target.lower()
            or _normalize_actor(str(cand.get("display_name") or "")) == target_norm
            or _actor_names_match(str(cand.get("display_name") or ""), target)
        ):
            return cand, res
    return None, res


def draft_followup_nudge(
    buyer_name: str,
    *,
    round_num: int = 1,
    page_key: str = "",
    now: float | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Draft a persona-adapted, 0-medical-word, gender-neutral R1 or R2 recovery nudge."""
    target = (buyer_name or "").strip()
    if not target:
        return {"ok": False, "eligible": False, "error": "Buyer name is required"}
    r_num = int(round_num or 1)
    if r_num not in (1, 2):
        return {"ok": False, "eligible": False, "error": f"Invalid nudge round {r_num} (expected 1 or 2)"}

    scope_pk = (page_key or "").strip().lower() or "all"
    cand, _ = _find_nudge_candidate(target, page_key=scope_pk, now=now, db_path=db_path)
    if cand is None:
        return {
            "ok": False,
            "eligible": False,
            "error": f"Buyer '{target}' is not eligible for recovery nudge (excluded or cadence not met)",
        }
    if int(cand.get("round") or 0) != r_num:
        return {
            "ok": False,
            "eligible": False,
            "error": f"Buyer '{target}' is eligible for R{cand.get('round')}, not R{r_num}",
        }

    pk = str(cand.get("page_key") or "sofia").strip().lower()
    pg = pages_registry.get_page(pk)
    dm_link = str(pg.get("dm_link") or pg.get("bio_link") or BIO_LINK).strip()
    fname = _first_name(str(cand.get("display_name") or target))
    g_name = f" {fname}" if fname else ""

    objs = set(cand.get("objections") or [])
    is_cash_buyer = bool("no_credit_card" in objs or cand.get("persona_id") == "no_card_cash_buyer")
    if r_num == 1 and is_cash_buyer:
        pool = NUDGE_CASH_R1_TEMPLATES.get(pk) or NUDGE_CASH_R1_TEMPLATES["sofia"]
        idx = 0
    else:
        pool = (NUDGE_TEMPLATES.get(pk) or NUDGE_TEMPLATES["sofia"])[r_num]
        digest = hashlib.sha256(f"{cand['buyer_key']}|r{r_num}".encode("utf-8")).digest()
        idx = digest[0] % len(pool)

    raw_text = pool[idx].format(g_name=g_name, dm_link=dm_link)
    clean_text = block2_ai.sanitize_plain_text(raw_text)
    clean_text = enforce_concise_closer_copy(
        clean_text,
        "",
        max_chars=NUDGE_MAX_CHARS,
        strip_unasked_phone=True,
        gender_neutral=True,
    )
    lint_ok, lint_issues = _lint_dm_with_bio(clean_text, allow_no_link=True, required_link="")
    cqa_ok, cqa_iss = conversation_qa.validate_conversational_reply(
        clean_text,
        channel="direct_dm_nudge",
        buyer_name=str(cand.get("display_name") or target),
        allow_no_link=True,
        max_chars=NUDGE_MAX_CHARS,
    )
    if not cqa_ok:
        lint_ok = False
        lint_issues = list(dict.fromkeys(list(lint_issues) + list(cqa_iss)))
    if not lint_ok:
        return {
            "ok": False,
            "eligible": True,
            "lint_ok": False,
            "error": "Compliance lint failed: " + "; ".join(lint_issues),
            "lint_issues": lint_issues,
        }

    return {
        "ok": True,
        "eligible": True,
        "buyer": cand["display_name"],
        "buyer_key": cand["buyer_key"],
        "page_key": pk,
        "round": r_num,
        "dm_link": dm_link,
        "allow_no_link": True,
        "reply_text": clean_text,
        "lint_ok": True,
        "candidate": cand,
    }


def _detect_live_buyer_reply(
    active: dict[str, Any],
    known_inbounds: list[str],
) -> tuple[bool, str]:
    """Fail closed if live DOM shows the buyer spoke last or sent a new inbound message."""
    if str(active.get("last_bubble_sender") or "").lower() == "buyer":
        bmsgs = active.get("buyer_messages") or []
        return True, str(bmsgs[-1] if bmsgs else "")

    timeline = active.get("bubble_timeline") or []
    if timeline:
        last_b = timeline[-1]
        if str(last_b.get("sender") or "").lower() == "buyer":
            return True, str(last_b.get("text") or "")
        return False, ""

    known_norm = {_normalize_actor(m) for m in known_inbounds if str(m or "").strip()}
    for bm in active.get("buyer_messages") or []:
        bm_s = str(bm or "").strip()
        if not bm_s:
            continue
        if known_norm and _normalize_actor(bm_s) not in known_norm:
            return True, bm_s
    return False, ""


def _find_direct_left_pane_buyer_el(snap: dict[str, Any], target_buyer: str, *, require_visible: bool = True) -> dict[str, Any] | None:
    """Find a buyer row directly in the left inbox list even when Meta omits the Messenger icon below the first 10 rows."""
    for el in snap.get("elements") or []:
        lbl = (el.get("label") or "").strip()
        b = el.get("bounds") or []
        if (
            lbl
            and el.get("ref")
            and el.get("role") in ("text", "button", "view")
            and len(b) >= 4
            and int(b[0]) < 450
            and int(b[1]) >= 260
            and _actor_names_match(lbl, target_buyer)
        ):
            visible = (int(b[3]) > int(b[1])) and (int(b[3]) < 2140)
            if require_visible and not visible:
                continue
            return {"buyer": lbl, "ref": f"@{str(el['ref']).lstrip('@')}", "visible": visible, "bounds": b}
    return None


def _find_search_dropdown_match(snap: dict[str, Any], target_buyer: str) -> dict[str, Any] | None:
    """Detect Meta Business Suite composite Search dropdown button ('... · PEOPLE · Messenger · <NamePrefix>')."""
    els = snap.get("elements") or []
    tgt_norm = buyer_memory.normalize_buyer_key(target_buyer)
    if not tgt_norm:
        return None
    first_tok = tgt_norm.split()[0]
    e_search_all = next(
        (
            el for el in els
            if (el.get("label") or "").strip().lower() == "search in messenger and instagram conversations"
            and len(el.get("bounds") or []) >= 4
        ),
        None,
    )
    for el in els:
        lbl = (el.get("label") or "").strip()
        b = el.get("bounds") or []
        if not lbl or len(b) < 4 or not el.get("ref"):
            continue
        low = lbl.lower()
        if "people" in low and ("messenger" in low or "instagram" in low):
            # Extract non-empty person segment(s) after PEOPLE · Messenger/Instagram (handles trailing '·' truncation!)
            parts = [buyer_memory.normalize_buyer_key(seg) for seg in lbl.split("·")]
            parts = [p for p in parts if p]
            tail = ""
            try:
                p_idx = next(i for i, p in enumerate(parts) if p == "people")
                after_people = [p for p in parts[p_idx + 1:] if p not in ("messenger", "instagram")]
                if after_people:
                    tail = after_people[-1]
            except StopIteration:
                tail = parts[-1] if parts else ""
            if tail and (tgt_norm.startswith(tail) or tail.startswith(first_tok)):
                tx = (int(b[0]) + int(b[2])) // 2
                if e_search_all and int(b[3]) > int(e_search_all["bounds"][3]) + 8:
                    ty = (int(e_search_all["bounds"][3]) + int(b[3])) // 2
                else:
                    ty = max(int(b[1]) + 10, int(b[3]) - 24)
                return {
                    "buyer": target_buyer,
                    "ref": f"@{str(el['ref']).lstrip('@')}",
                    "tap_xy": (tx, ty),
                    "search_all_ref": f"@{str(e_search_all['ref']).lstrip('@')}" if e_search_all and e_search_all.get("ref") else "",
                }
    return None


def _open_verified_thread_for_nudge(
    target_buyer: str,
    *,
    aid: str,
    pname: str,
    pk: str,
    expected_preview: str = "",
) -> tuple[dict[str, Any], dict[str, Any], str, str]:
    """Navigate/open target buyer thread using Brick #1 160-cap bypass and verify Header-Lock."""
    snap = _snap_brave(ensure_open=False)
    cur_url = extract_url_bar(snap)
    needs_nav = (
        (snap.get("package") or "").lower() != BRAVE_PKG
        or not url_matches_asset_id(cur_url, aid)
        or "inbox/facebook" in cur_url.lower()
        or "/inbox/" not in cur_url.lower()
    )
    if needs_nav:
        snap = _snap_brave(navigate_inbox=True)
        for _ in range(6):
            u_now = extract_url_bar(snap)
            if url_matches_asset_id(u_now, aid) and "/inbox/" in u_now.lower() and "inbox/facebook" not in u_now.lower():
                if parse_inbox_threads(snap, asset_id=aid, page_name=pname):
                    time.sleep(1.2)
                    snap = _snap_brave(ensure_open=False)
                    break
            time.sleep(1.2)
            snap = _snap_brave(ensure_open=False)
    assert_brave_valid(snap)
    verified_aid = verify_asset_id(snap, aid)

    active = parse_active_thread(snap, pname)
    try:
        locked_buyer = verify_header_lock(active, target_buyer, expected_preview=expected_preview)
        if active.get("reply_ref"):
            return snap, active, verified_aid, locked_buyer
    except CloserSafetyAbort:
        pass

    locked_buyer = ""
    for attempt in range(2):
        threads = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
        match = next((t for t in threads if _actor_names_match(t["buyer"], target_buyer)), None)
        if not match:
            # Direct visible left-pane match catches rows below fold where Meta omits the Messenger icon (e.g. e121 'Rosa Paulino')
            match = _find_direct_left_pane_buyer_el(snap, target_buyer, require_visible=True)
        if not match:
            # Attempt 0: scroll down up to 5 left-pane viewports looking for either a Messenger row or visible direct row
            if attempt == 0:
                for _sc in range(5):
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "scroll", "value": "down"}, timeout=6.0)
                    time.sleep(1.1)
                    snap = _snap_brave(ensure_open=False)
                    assert_brave_valid(snap)
                    verified_aid = verify_asset_id(snap, aid)
                    threads = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
                    match = next((t for t in threads if _actor_names_match(t["buyer"], target_buyer)), None)
                    if not match:
                        match = _find_direct_left_pane_buyer_el(snap, target_buyer, require_visible=True)
                    if match:
                        break
        if not match:
            # Even if clipped at bottom (y=2148), Android Accessibility ACTION_CLICK on the node ref still opens the row!
            match = _find_direct_left_pane_buyer_el(snap, target_buyer, require_visible=False)
        if not match:
            snap = _search_inbox_for_buyer(snap, target_buyer, full_name=True)
            assert_brave_valid(snap)
            verified_aid = verify_asset_id(snap, aid)
            threads = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
            match = next((t for t in threads if _actor_names_match(t["buyer"], target_buyer)), None)
            if not match:
                match = _find_search_dropdown_match(snap, target_buyer)
            if not match:
                # Search result rows may omit Messenger icon / Move to Done; fall back to direct actor-name element
                for el in snap.get("elements") or []:
                    lbl = (el.get("label") or "").strip()
                    b = el.get("bounds") or []
                    if (
                        lbl
                        and el.get("ref")
                        and el.get("role") in ("text", "button", "view")
                        and len(b) >= 4
                        and b[1] >= 480
                        and b[0] < 700
                        and _actor_names_match(lbl, target_buyer)
                    ):
                        match = {"buyer": lbl, "ref": f"@{str(el['ref']).lstrip('@')}"}
                        break
        if match:
            # Phone Station /act requires ref-based tap (never raw x,y)
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": match["ref"]}, timeout=8.0)
            time.sleep(2.0)
            snap = _snap_brave(ensure_open=False)
            assert_brave_valid(snap)
            verified_aid = verify_asset_id(snap, aid)

        active = parse_active_thread(snap, pname)
        if _snapshot_is_truncated_right_pane(snap, active):
            snap = _filter_inbox_for_right_pane(snap, target_buyer=target_buyer)
            assert_brave_valid(snap)
            verified_aid = verify_asset_id(snap, aid)
            active = parse_active_thread(snap, pname)
            try:
                verify_header_lock(active, target_buyer, expected_preview=expected_preview)
            except CloserSafetyAbort:
                threads2 = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
                match2 = next((t for t in threads2 if _actor_names_match(t["buyer"], target_buyer)), None)
                if not match2:
                    snap = _search_inbox_for_buyer(snap, target_buyer)
                    assert_brave_valid(snap)
                    verified_aid = verify_asset_id(snap, aid)
                    threads2 = parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname)
                    match2 = next((t for t in threads2 if _actor_names_match(t["buyer"], target_buyer)), None)
                if match2:
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": match2["ref"]}, timeout=8.0)
                    time.sleep(2.0)
                    snap = _snap_brave(ensure_open=False)
                    assert_brave_valid(snap)
                    verified_aid = verify_asset_id(snap, aid)
                    active = parse_active_thread(snap, pname)

        if not active.get("reply_ref") and not active.get("buyer_messages"):
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "scroll", "value": "left"}, timeout=6.0)
            time.sleep(0.9)
            snap = _snap_brave(ensure_open=False)
            assert_brave_valid(snap)
            active = parse_active_thread(snap, pname)

        try:
            locked_buyer = verify_header_lock(active, target_buyer, expected_preview=expected_preview)
            return snap, active, verified_aid, locked_buyer
        except CloserSafetyAbort as se:
            if attempt == 0:
                snap = _snap_brave(navigate_inbox=True)
                for _ in range(5):
                    if parse_inbox_threads(snap, asset_id=verified_aid, page_name=pname):
                        time.sleep(1.5)
                        snap = _snap_brave(ensure_open=False)
                        break
                    time.sleep(1.2)
                    snap = _snap_brave(ensure_open=False)
                assert_brave_valid(snap)
                verified_aid = verify_asset_id(snap, aid)
            else:
                pipeline_guardrails.record_channel_failure(
                    "direct_dm_nudge",
                    error_code="HEADER_LOCK_ABORT",
                    reason=str(se)[:240],
                    actor_name=target_buyer,
                    page_key=pk,
                    snapshot=snap,
                )
                try:
                    # Restore clean inbox URL so a failed nudge Search never pollutes the next inbound DM sweep
                    _snap_brave(navigate_inbox=True)
                except Exception:
                    pass
                raise
    raise CloserSafetyAbort(f"Could not lock buyer '{target_buyer}' for nudge")


def send_followup_nudge(
    buyer_name: str,
    *,
    round_num: int = 1,
    reply_text: str = "",
    page_key: str = "",
    trigger: str = "manual",
    now: float | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Rate-isolated, live-reply-guarded, ledger-locked R1/R2 recovery nudge sender."""
    target_buyer = (buyer_name or "").strip()
    if not target_buyer:
        return {"ok": False, "sent": False, "error": "Buyer name is required"}
    r_num = int(round_num or 1)
    if r_num not in (1, 2):
        return {"ok": False, "sent": False, "error": f"Invalid nudge round {r_num} (expected 1 or 2)"}
    trig = str(trigger or "manual").strip().lower()

    resolved_pk = (page_key or "").strip().lower()
    if not resolved_pk or resolved_pk == "all":
        prof = buyer_memory.get_buyer_profile(target_buyer, db_path=db_path)
        if prof and str(prof.get("page_key") or "").strip().lower() not in ("", "unknown"):
            resolved_pk = str(prof["page_key"]).strip().lower()

    with _page_context(resolved_pk):
        pk = _cur_page_key()
        aid = _cur_aid()
        pname = _cur_page()
        dm_link = _cur_dm_link()

        mc_fn = getattr(pages_registry, "is_manychat_managed", None)
        if trig == "auto" and callable(mc_fn) and mc_fn(pk):
            return {
                "ok": False,
                "sent": False,
                "skipped": True,
                "page_key": pk,
                "reason": "ManyChat managed (auto-nudge yielded to prevent duplicates)",
            }

        br_open, br_info = pipeline_guardrails.is_channel_open("direct_dm_nudge", page_key=pk, now=now)
        if br_open:
            rem = int(br_info.get("remaining_sec") or 0)
            return {
                "ok": False,
                "sent": False,
                "breaker_open": True,
                "page_key": pk,
                "error": f"direct_dm_nudge circuit breaker open ({rem}s left): {br_info.get('last_reason', '')}",
            }

        rates = get_rate_stats("direct_dm_nudge", db_path=db_path, asset_id=aid, now=now)
        if not rates["allowed"]:
            return {
                "ok": False,
                "sent": False,
                "rate_limited": True,
                "page_key": pk,
                "error": f"Nudge rate ceiling reached: {rates['reason']}",
            }

        cand, _ = _find_nudge_candidate(target_buyer, page_key=pk, now=now, db_path=db_path)
        if cand is None or int(cand.get("round") or 0) != r_num:
            return {
                "ok": False,
                "sent": False,
                "eligible": False,
                "page_key": pk,
                "error": f"Buyer '{target_buyer}' is not eligible for R{r_num} nudge",
            }

        if (reply_text or "").strip():
            clean_text = block2_ai.sanitize_plain_text(reply_text)
            is_no_link_nudge = not bool(conversation_qa.URL_DETECT_RE.search(clean_text))
            lint_ok, lint_issues = _lint_dm_with_bio(
                clean_text,
                allow_no_link=is_no_link_nudge,
                required_link="" if is_no_link_nudge else dm_link,
            )
            if not lint_ok:
                return {
                    "ok": False,
                    "sent": False,
                    "error": "Compliance lint failed: " + "; ".join(lint_issues),
                    "lint_issues": lint_issues,
                }
        else:
            drafted = draft_followup_nudge(target_buyer, round_num=r_num, page_key=pk, now=now, db_path=db_path)
            if not drafted.get("ok"):
                return {"ok": False, "sent": False, "error": drafted.get("error") or "Draft failed"}
            clean_text = str(drafted["reply_text"])
            is_no_link_nudge = bool(drafted.get("allow_no_link", True))

        known_inbounds: list[str] = []
        prof_mem = buyer_memory.get_buyer_profile(target_buyer, db_path=db_path, page_key=pk)
        if prof_mem:
            known_inbounds = [
                str(m.get("body") or "")
                for m in (prof_mem.get("recent_messages") or [])
                if str(m.get("direction") or "") == "inbound" and str(m.get("body") or "").strip()
            ]
        if cand.get("last_inbound_text"):
            known_inbounds.append(str(cand["last_inbound_text"]))

        t0 = time.monotonic()
        steps: list[dict[str, Any]] = []

        def _add_step(name: str, status: str, detail: str = "") -> None:
            steps.append({"step": name, "status": status, "detail": str(detail)[:200], "ts": time.time()})

        post_key = f"nudge:r{r_num}"
        with _BRAVE_LOCK:
            # Re-check rate cap inside lock
            rates_in = get_rate_stats("direct_dm_nudge", db_path=db_path, asset_id=aid, now=now)
            if not rates_in["allowed"]:
                return {
                    "ok": False,
                    "sent": False,
                    "rate_limited": True,
                    "page_key": pk,
                    "error": f"Nudge rate ceiling reached: {rates_in['reason']}",
                }

            snap, active, verified_aid, locked_buyer = _open_verified_thread_for_nudge(
                target_buyer,
                aid=aid,
                pname=pname,
                pk=pk,
                expected_preview=str(cand.get("last_inbound_text") or ""),
            )
            _add_step("header_lock", "ok", f"Locked {locked_buyer}")

            # CRITICAL LIVE PRE-SUBMIT CHECK: Never nudge a buyer who already replied live!
            live_replied, live_msg = _detect_live_buyer_reply(active, known_inbounds)
            if live_replied:
                _add_step("live_reply_guard", "aborted", f"Buyer replied live: {live_msg[:100]}")
                if live_msg:
                    try:
                        buyer_memory.ingest_buyer_touchpoint(
                            locked_buyer,
                            inbound_messages=[live_msg],
                            page_key=pk,
                            db_path=db_path,
                        )
                    except Exception:
                        pass
                return {
                    "ok": False,
                    "sent": False,
                    "nudge_cancelled_replied": True,
                    "buyer": locked_buyer,
                    "page_key": pk,
                    "round": r_num,
                    "live_message": live_msg,
                    "reason": "Buyer already replied live — cancelled nudge, route to P1!",
                    "error": "Buyer already replied live — cancelled nudge, route to P1!",
                }
            _add_step("live_reply_guard", "ok", "Last bubble is page — safe to nudge")

            if not active.get("reply_ref"):
                err = "Reply input box not visible on screen — re-open buyer thread first"
                _add_step("locate_composer", "fault", err)
                return {"ok": False, "sent": False, "error": err}

            intent = _ledger_begin_send_intent(
                page_key=pk,
                asset_id=verified_aid,
                channel="direct_dm_nudge",
                actor_name=locked_buyer,
                post_title="",
                post_key=post_key,
                inbound_text=str(cand.get("last_inbound_text") or ""),
                draft_text=clean_text,
                score=85,
                tier=post_key,
                trigger=trig,
                steps=steps,
                db_path=db_path,
            )
            item_id = intent.get("item_id")
            attempt_id = intent.get("attempt_id")
            if not intent.get("allowed", True):
                reason = str(intent.get("reason") or "blocked")
                _add_step("begin_send_intent", "blocked", reason)
                return {
                    "ok": False,
                    "sent": False,
                    "blocked": True,
                    "reason": reason,
                    "error": f"Ledger blocked duplicate nudge ({reason})",
                    "item_id": item_id,
                    "attempt_id": attempt_id,
                }
            _add_step("begin_send_intent", "ok", f"item={item_id} attempt={attempt_id} {post_key}")

            submitted = False
            try:
                ok, code, ms, data = _http_json(
                    "POST",
                    f"{PHONE_STATION_URL}/act",
                    {"action": "type", "target": active["reply_ref"], "value": clean_text, "submit": False, "include_snapshot": False},
                    timeout=12.0,
                )
                if not (ok and isinstance(data, dict) and data.get("ok")):
                    err = f"Failed pasting nudge into Brave composer (HTTP {code}): {data}"
                    _add_step("paste_draft", "fault", err)
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=False,
                        steps=steps, total_ms=round((time.monotonic() - t0) * 1000, 1), db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                _add_step("paste_draft", "ok", f"Pasted ({ms}ms)")

                def _inspect_mid(elements: list[dict[str, Any]]) -> tuple[str | None, bool]:
                    found_send: str | None = None
                    filled = False
                    first_word = clean_text.split()[0].lower() if clean_text.split() else ""
                    draft_prefix = clean_text[:16].strip().lower()
                    bio_slug = dm_link.lower().split("://", 1)[-1].rstrip("/") if dm_link else ""
                    for el in elements:
                        lbl = (el.get("label") or "").replace("\u200b", "").strip()
                        low = lbl.lower()
                        bounds = el.get("bounds") or []
                        if el.get("role") == "input" and el.get("resource_id") != "url_bar":
                            if low in ("search", "buscar", "add label", "agregar etiqueta", "add note", "agregar nota", "filter", "filtrar"):
                                continue
                            if any(k in low for k in ("add label", "agregar etiqueta", "add note", "agregar nota")):
                                continue
                            if bounds and len(bounds) >= 2 and bounds[0] >= 800 and bounds[1] < 1400:
                                continue
                            if not _is_placeholder_input_label(lbl):
                                if (
                                    (draft_prefix and draft_prefix in low)
                                    or (first_word and first_word in low and len(lbl) >= 15)
                                    or (bio_slug and bio_slug in low)
                                ):
                                    filled = True
                        if el.get("role") == "button" and (
                            low == "send" or low == "enviar" or low.startswith("press enter to send") or low == "send message"
                        ):
                            found_send = f"@{el['ref']}"
                            filled = True
                    return found_send, filled

                time.sleep(0.7)
                mid_snap = _snap_brave(ensure_open=False)
                assert_brave_valid(mid_snap)
                send_ref, composer_filled = _inspect_mid(mid_snap.get("elements") or [])
                if not send_ref:
                    time.sleep(1.0)
                    mid_snap2 = _snap_brave(ensure_open=False)
                    assert_brave_valid(mid_snap2)
                    send_ref2, composer_filled2 = _inspect_mid(mid_snap2.get("elements") or [])
                    send_ref = send_ref2
                    composer_filled = composer_filled or composer_filled2

                if not composer_filled or not send_ref:
                    err = "ZERO-TRUST ABORT: Send/Enviar button did not appear after pasting nudge"
                    _add_step("locate_send_button", "fault", err)
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=False,
                        steps=steps, total_ms=round((time.monotonic() - t0) * 1000, 1), db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                _add_step("locate_send_button", "ok", f"send_ref={send_ref}")

                submitted = True
                s_ok, s_code, _, s_data = _http_json(
                    "POST",
                    f"{PHONE_STATION_URL}/act",
                    {"action": "tap", "target": send_ref, "include_snapshot": False},
                    timeout=10.0,
                )
                if not (s_ok and isinstance(s_data, dict) and s_data.get("ok")):
                    err = f"Failed tapping Send button {send_ref} (HTTP {s_code}): {s_data}"
                    _add_step("tap_send", "fault", err)
                    total_ms = round((time.monotonic() - t0) * 1000, 1)
                    if s_code == 0:
                        _ledger_finalize_unconfirmed_locked(
                            item_id, attempt_id, outbound_text=clean_text, reason=err,
                            steps=steps, total_ms=total_ms, db_path=db_path,
                        )
                        pipeline_guardrails.record_channel_failure(
                            "direct_dm_nudge",
                            error_code="AMBIGUOUS_TAP_SEND",
                            reason=err,
                            actor_name=locked_buyer,
                            page_key=pk,
                        )
                        return {"ok": False, "sent": False, "unconfirmed_locked": True, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=err, mark_skipped=False,
                        steps=steps, total_ms=total_ms, db_path=db_path,
                    )
                    return {"ok": False, "sent": False, "error": err, "item_id": item_id, "attempt_id": attempt_id}
                _add_step("tap_send", "ok", f"Tapped {send_ref}")

                sent_ok = False
                v_meta: dict[str, Any] = {}
                last_post_snap: dict[str, Any] | None = None
                for poll_idx in range(4):
                    time.sleep(1.2)
                    post_snap = _snap_brave(ensure_open=False)
                    last_post_snap = post_snap
                    assert_brave_valid(post_snap)
                    post_els = post_snap.get("elements") or []
                    sent_ok, v_meta = verify_dm_post_send(post_els, clean_text, "" if is_no_link_nudge else dm_link)
                    _add_step("post_send_poll", "ok" if sent_ok else "pending", f"poll={poll_idx + 1}/4 meta={v_meta}")
                    if sent_ok:
                        break

            except CloserSafetyAbort as se:
                total_ms = round((time.monotonic() - t0) * 1000, 1)
                _add_step("safety_abort", "fault", str(se))
                if submitted:
                    _ledger_finalize_unconfirmed_locked(
                        item_id, attempt_id, outbound_text=clean_text, reason=str(se),
                        steps=steps, total_ms=total_ms, db_path=db_path,
                    )
                    pipeline_guardrails.record_channel_failure(
                        "direct_dm_nudge",
                        error_code="POST_TAP_ABORT",
                        reason=str(se)[:240],
                        actor_name=locked_buyer,
                        page_key=pk,
                    )
                else:
                    _ledger_abort_before_submit(
                        item_id, attempt_id, reason=str(se), mark_skipped=False,
                        steps=steps, total_ms=total_ms, db_path=db_path,
                    )
                raise
            except Exception as exc:
                total_ms = round((time.monotonic() - t0) * 1000, 1)
                _add_step("unexpected_error", "fault", str(exc))
                if submitted:
                    _ledger_finalize_unconfirmed_locked(
                        item_id, attempt_id, outbound_text=clean_text, reason=str(exc),
                        steps=steps, total_ms=total_ms, db_path=db_path,
                    )
                    pipeline_guardrails.record_channel_failure(
                        "direct_dm_nudge",
                        error_code="POST_TAP_EXCEPTION",
                        reason=str(exc)[:240],
                        actor_name=locked_buyer,
                        page_key=pk,
                    )
                    return {
                        "ok": False,
                        "sent": False,
                        "unconfirmed_locked": True,
                        "error": f"Post-submit crash locked for safety: {exc}",
                        "item_id": item_id,
                        "attempt_id": attempt_id,
                    }
                _ledger_abort_before_submit(
                    item_id, attempt_id, reason=str(exc), mark_skipped=False,
                    steps=steps, total_ms=total_ms, db_path=db_path,
                )
                return {"ok": False, "sent": False, "error": str(exc), "item_id": item_id, "attempt_id": attempt_id}

            total_ms = round((time.monotonic() - t0) * 1000, 1)
            if sent_ok:
                ts_sent = float(now if now is not None else time.time())
                record_send(
                    locked_buyer,
                    clean_text,
                    kind="direct_dm_nudge",
                    asset_id=verified_aid,
                    verified=1,
                    ts=ts_sent,
                    db_path=db_path,
                )
                buyer_memory.record_nudge_sent(
                    locked_buyer,
                    round_num=r_num,
                    reply_text=clean_text,
                    page_key=pk,
                    now=ts_sent,
                    db_path=db_path,
                )
                _ledger_finalize_confirmed(
                    item_id, attempt_id, outbound_text=clean_text, steps=steps, total_ms=total_ms, db_path=db_path
                )
                pipeline_guardrails.record_channel_success("direct_dm_nudge", page_key=pk, now=now)
                qa_rec = qa_screenshots.capture_qa_evidence(
                    channel="direct_dm_nudge",
                    page_key=pk,
                    asset_id=verified_aid,
                    actor_name=locked_buyer,
                    stage=f"post_nudge_r{r_num}_verified",
                    outcome="ok",
                    outbound_text=clean_text,
                    allow_no_link=True,
                    captured_while_locked=True,
                    extra={"round": r_num, "latency_ms": total_ms},
                    db_path=db_path,
                )
                if callable(getattr(engagement_ledger, "attach_qa_proof", None)) and isinstance(qa_rec, dict) and qa_rec.get("capture_id"):
                    engagement_ledger.attach_qa_proof(
                        item_id,
                        attempt_id,
                        qa_capture_id=str(qa_rec.get("capture_id") or ""),
                        qa_image_url=str(qa_rec.get("image_url") or ""),
                        db_path=db_path,
                    )
                return {
                    "ok": True,
                    "sent": True,
                    "page_key": pk,
                    "round": r_num,
                    "buyer": locked_buyer,
                    "asset_id_verified": verified_aid,
                    "reply_text": clean_text,
                    "latency_ms": total_ms,
                    "item_id": item_id,
                    "attempt_id": attempt_id,
                    "qa_capture_id": qa_rec.get("capture_id", ""),
                    "error": "",
                }

            lock_err = "Post-send check could not confirm nudge delivery — locked for human review"
            _ledger_finalize_unconfirmed_locked(
                item_id, attempt_id, outbound_text=clean_text, reason=lock_err,
                steps=steps, total_ms=total_ms, db_path=db_path,
            )
            br = pipeline_guardrails.record_channel_failure(
                "direct_dm_nudge",
                error_code="UNCONFIRMED_NUDGE_SEND",
                reason=lock_err,
                actor_name=locked_buyer,
                page_key=pk,
                snapshot=last_post_snap,
            )
            qa_fail = qa_screenshots.capture_qa_evidence(
                channel="direct_dm_nudge",
                page_key=pk,
                asset_id=verified_aid,
                actor_name=locked_buyer,
                stage=f"nudge_r{r_num}_unconfirmed_locked",
                outcome="fail",
                outbound_text=clean_text,
                allow_no_link=True,
                error_code="UNCONFIRMED_NUDGE_SEND",
                reason=lock_err,
                captured_while_locked=True,
                db_path=db_path,
            )
            if callable(getattr(engagement_ledger, "attach_qa_proof", None)) and isinstance(qa_fail, dict) and qa_fail.get("capture_id"):
                engagement_ledger.attach_qa_proof(
                    item_id,
                    attempt_id,
                    qa_capture_id=str(qa_fail.get("capture_id") or ""),
                    qa_image_url=str(qa_fail.get("image_url") or ""),
                    db_path=db_path,
                )
            return {
                "ok": False,
                "sent": False,
                "unconfirmed_locked": True,
                "breaker_tripped": bool(br.get("just_tripped")),
                "forensics_path": br.get("forensics_path", ""),
                "page_key": pk,
                "round": r_num,
                "buyer": locked_buyer,
                "asset_id_verified": verified_aid,
                "latency_ms": total_ms,
                "item_id": item_id,
                "attempt_id": attempt_id,
                "error": lock_err,
            }
