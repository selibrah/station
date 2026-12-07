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
import node_platform
import pages_registry
import pipeline_guardrails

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
        return False, ""
    try:
        res = fn(asset_id, channel, actor_name, post_key=post_key, inbound_text=inbound_text, db_path=db_path)
        if isinstance(res, tuple) and len(res) >= 2:
            return bool(res[0]), str(res[1] or "")
        return bool(res), ""
    except Exception:
        return False, ""


def _ledger_begin_send_intent(
    *,
    page_key: str,
    asset_id: str,
    channel: str,
    actor_name: str,
    post_title: str = "",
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
        return {"allowed": True, "reason": "", "item_id": None, "attempt_id": None, "idem_key": ""}
    try:
        res = fn(
            page_key=page_key,
            asset_id=asset_id,
            channel=channel,
            actor_name=actor_name,
            post_title=post_title,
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
    except Exception:
        pass
    return {"allowed": True, "reason": "", "item_id": None, "attempt_id": None, "idem_key": ""}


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
    "delay_min_sec": 16,        # Human jitter between sends
    "delay_max_sec": 26,
    "circadian_sleep_enabled": True,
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

_BRAVE_LOCK = threading.RLock()
_SWEEP_GUARD_LOCK = threading.Lock()


def is_brave_lock_held() -> bool:
    """Thread-safe lock-busy probe compatible with threading.RLock."""
    if _BRAVE_LOCK.acquire(blocking=False):
        _BRAVE_LOCK.release()
        return False
    return True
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

HOT_INTENT_RE = re.compile(
    r"(\?|precio|cu[aá]nto|cuesta|cuestan|vale|comprar|conpra|consigo|conseguir|necesito|nesesito|quiero|"
    r"d[oó]nde|amazon|link|enlace|gomita|frasco|c[oó]mo\s+las\s+tengo|tarjeta|env[ií]o|"
    r"me\s+interesa|sirve|gotas|m[eé]xico|colombia|"
    r"california|texas|florida|houston|indio|chicago|arizona|az[uú]car|azucar|berberina|verberina)",
    re.I,
)
WARM_INTENT_RE = re.compile(r"(hola|buenas|buenos|info|informaci[oó]n|toman|dosis|sirven|gracias)", re.I)
OBJECTION_OR_QUESTION_RE = re.compile(
    r"(\?|tarjeta|ingl[eé]s|precio|cu[aá]nto|c[oó]mo|d[oó]nde|amazon|env[ií]o|link|enlace|ayuda|pedir|comprar|frasco|gomitas?|botella|cuesta)",
    re.I,
)
NON_ACTIONABLE_RE = re.compile(r"(sent a gif|sent a sticker|sent a voice message|sent an attachment|envi[oó] un gif)", re.I)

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


def get_rate_stats(
    kind: str = "direct_dm",
    db_path: Path | None = None,
    asset_id: str | None = None,
    all_pages: bool = False,
) -> dict[str, Any]:
    conn = init_db(db_path)
    aid = str(asset_id or _cur_aid())
    try:
        now = time.time()
        fleet_hr_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND ts>=?", (kind, now - 3600)).fetchone()[0]
        if all_pages:
            hr_cnt = fleet_hr_cnt
            day_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND ts>=?", (kind, now - 86400)).fetchone()[0]
            dedup_rows = conn.execute(
                "SELECT buyer_name FROM brave_sends WHERE kind=? AND ts>=?",
                (kind, now - 86400),
            ).fetchall()
            rows = conn.execute(
                "SELECT ts, buyer_name, reply_text, verified, asset_id FROM brave_sends WHERE kind=? ORDER BY ts DESC LIMIT 18",
                (kind,),
            ).fetchall()
        else:
            hr_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND asset_id=? AND ts>=?", (kind, aid, now - 3600)).fetchone()[0]
            day_cnt = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind=? AND asset_id=? AND ts>=?", (kind, aid, now - 86400)).fetchone()[0]
            dedup_rows = conn.execute(
                "SELECT buyer_name FROM brave_sends WHERE kind=? AND asset_id=? AND ts>=?",
                (kind, aid, now - 86400),
            ).fetchall()
            rows = conn.execute(
                "SELECT ts, buyer_name, reply_text, verified, asset_id FROM brave_sends WHERE kind=? AND asset_id=? ORDER BY ts DESC LIMIT 12",
                (kind, aid),
            ).fetchall()
        recent_buyers = {r[0].strip().lower() for r in dedup_rows if r[0]}
    finally:
        conn.close()

    sim_limits = pages_registry.get_fleet_sim_limits()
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
                cfg["circadian_sleep_enabled"] = bool(raw.get("circadian_sleep_enabled", cfg["circadian_sleep_enabled"]))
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
    if "circadian_sleep_enabled" in updates:
        cfg["circadian_sleep_enabled"] = bool(updates["circadian_sleep_enabled"])
    AUTO_CFG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = AUTO_CFG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(AUTO_CFG_FILE)
    return cfg


def select_auto_candidates(
    leads: list[dict[str, Any]],
    *,
    min_score: int = 75,
    max_per_sweep: int = 2,
    recent_fail_buyers: dict[str, float] | None = None,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Pure deterministic safety filter choosing which waiting buyers are safe for autonomous replies."""
    t_now = now if now is not None else time.time()
    fails = recent_fail_buyers or {}
    eligible: list[dict[str, Any]] = []
    for ld in leads:
        if not ld.get("needs_reply"):
            continue
        if int(ld.get("score") or 0) < min_score:
            continue
        if ld.get("human_muted"):
            continue
        vip = str(ld.get("vip_alert") or "").lower()
        if "complaint" in vip or "issue" in vip:
            # Never auto-reply to complaints/refunds — leave for human owner!
            continue
        bkey = (ld.get("buyer") or "").strip().lower()
        if not bkey:
            continue
        if (t_now - float(fails.get(bkey, 0.0))) < 3600.0:
            continue
        eligible.append(ld)
        if len(eligible) >= max_per_sweep:
            break
    return eligible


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

    if not force:
        br_open, br_info = pipeline_guardrails.is_channel_open("direct_dm")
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
            recent_fail_buyers=_AUTO_STATE["recent_fail_buyers"],
        )

        if not candidates:
            pending_cnt = int(scan.get("pending_count", 0) or 0)
            _AUTO_STATE["last_summary"] = f"Inbox checked ({pending_cnt} waiting, 0 eligible >= {cfg['min_score']})"
            return {
                "ok": True,
                "sent_count": 0,
                "sent_buyers": [],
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

                snd = send_approved_dm(dr["header_lock_buyer"], dr["draft_text"], page_key=pk)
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

        summary = (
            f"Sent {len(sent_buyers)} DM(s): {', '.join(sent_buyers)}"
            if sent_buyers
            else f"0 sent ({'; '.join(skipped_reasons[:2]) or 'no eligible hot leads'})"
        )
        _AUTO_STATE["last_summary"] = summary
        return {
            "ok": True,
            "sent_count": len(sent_buyers),
            "sent_buyers": sent_buyers,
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

    if recently_sent and not OBJECTION_OR_QUESTION_RE.search(prev):
        return {"score": 15, "tier": "replied", "needs_reply": False, "reason": "Sent in last 24h (SQLite)"}

    hot_hits = HOT_INTENT_RE.findall(prev)
    if hot_hits:
        score = min(98, 82 + len(hot_hits) * 6)
        return {"score": score, "tier": "hot", "needs_reply": True, "reason": f"Buying intent ({hot_hits[0]})"}
    if WARM_INTENT_RE.search(prev):
        return {"score": 72, "tier": "warm", "needs_reply": True, "reason": "Warm greeting / question"}
    if len(prev) >= 8:
        return {"score": 66, "tier": "warm", "needs_reply": True, "reason": "Unread message"}
    return {"score": 45, "tier": "low", "needs_reply": True, "reason": "Short note"}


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
                        ref_name = f"@{sub.get('ref')}"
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
                    **scored,
                })
        i += 1
    threads.sort(key=lambda t: (0 if t["needs_reply"] else 1, -t["score"]))
    return threads


def parse_active_thread(snap: dict[str, Any], page_name: str = DEFAULT_PAGE_NAME) -> dict[str, Any]:
    els = snap.get("elements") or []
    seen_buyer = ""
    header_candidates: list[str] = []
    seen_page = False
    page_messages: list[str] = []
    buyer_messages: list[str] = []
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
    }

    for el in els:
        role = el.get("role", "")
        lbl = (el.get("label") or "").strip()
        rid = el.get("resource_id", "")
        bounds = el.get("bounds") or []
        if role == "input" and rid != "url_bar":
            reply_ref = f"@{el.get('ref')}"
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
            and bounds[0] >= 410
            and bounds[0] < 1050
            and 150 <= bounds[1] < 440
            and lbl not in skip_labels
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
        ):
            header_candidates.append(lbl)
        elif (role == "button" or (role == "text" and bounds and bounds[0] >= 170)) and lbl and len(lbl) >= 3:
            if role == "button" and bounds and len(bounds) >= 1 and (bounds[0] < 440 or bounds[0] >= 1050):
                continue
            if role == "text" and bounds:
                if bounds[0] >= 1050:
                    continue
                if len(bounds) >= 4 and bounds[2] <= 440:
                    continue
            clean_lbl = lbl.replace("\u200b", "").strip()
            if (
                not clean_lbl
                or clean_lbl in skip_labels
                or clean_lbl in ("Today", "Yesterday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
                or clean_lbl.startswith("Open the home page")
                or clean_lbl.startswith("Move to Done")
                or clean_lbl.startswith("Suggested reply")
                or clean_lbl.startswith("Remove from Follow up")
                or clean_lbl.startswith("Mark as ")
                or clean_lbl.startswith("All messages")
                or clean_lbl.startswith("Meta symbol")
                or clean_lbl.startswith("Liked your Page")
                or clean_lbl.startswith("Followed your Page")
                or clean_lbl.startswith("You are responding to a user comment")
                or clean_lbl.startswith("You're replying to")
                or clean_lbl.startswith("Respondiendo a un comentario")
                or clean_lbl.lower() in ("view profile", "ver perfil", "messenger", "facebook", "instagram")
                or (seen_buyer and _actor_names_match(clean_lbl, seen_buyer))
                or (bounds and bounds[1] < 225)
                or (bounds and bounds[0] < 170)
                or re.match(r"^See \d+ tabs?$", clean_lbl)
                or re.match(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\d{1,2}:\d{2}$", clean_lbl)
            ):
                continue
            low = clean_lbl.lower()
            center_x = ((bounds[0] + bounds[2]) / 2.0) if len(bounds) >= 4 else 0.0
            is_right_aligned = len(bounds) >= 4 and (bounds[2] >= 900 or center_x >= 680)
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

    return {
        "seen_buyer": seen_buyer,
        "header_candidates": header_candidates,
        "seen_page": seen_page,
        "page_messages": page_messages,
        "buyer_messages": buyer_messages,
        "reply_ref": reply_ref,
    }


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


def scan_brave_inbox(ensure_open: bool = True, page_key: str = "") -> dict[str, Any]:
    with _page_context(page_key):
        pk = _cur_page_key()
        aid = _cur_aid()
        pname = _cur_page()
        cache = _get_closer_cache(pk)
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
                    threads = parse_inbox_threads(snap2, rates["recent_buyers_24h"], asset_id=verified_aid, page_name=pname)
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
            )
            t["page_key"] = pk
            t["asset_id"] = verified_aid
            t["persona_id"] = prof.get("persona_id", "curious_general")
            t["persona_badge"] = prof.get("persona_badge", "Curious")
            t["persona_label"] = prof.get("persona_label", "General Fan")
            t["city_state"] = prof.get("city_state", "")
            t["is_returning"] = bool(prof.get("is_returning"))
            t["human_muted"] = bool(prof.get("human_muted"))
            t["vip_alert"] = prof.get("vip_alert", "")
            t["notes"] = prof.get("notes", [])
            if t["human_muted"]:
                t["reason"] = "Human takeover mute (30m)"
            enriched_threads.append(t)
        threads = enriched_threads

        _ledger_record_scan_items(pk, verified_aid, "direct_dm", threads)

        cache["last_scan_ts"] = time.time()
        cache["asset_verified"] = verified_aid
        cache["leads"] = threads

        hot_cnt = sum(1 for t in threads if t["needs_reply"] and t["tier"] == "hot")
        pending_cnt = sum(1 for t in threads if t["needs_reply"])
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
        if low in ("search", "buscar"):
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


def _lint_dm_with_bio(text: str) -> tuple[bool, list[str]]:
    ok, issues = block2_ai.lint_sofia_text(text, require_amazon=True, forbid_urls=False)
    bio = _cur_dm_link()
    bio_slug = bio.lower().split("://", 1)[-1].rstrip("/")
    if bio_slug and bio_slug not in (text or "").lower():
        issues = list(issues) + [f"Missing required bio link ({bio})"]
        ok = False
    return ok, issues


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
        memory_block = buyer_memory.format_memory_and_persona_for_prompt(locked_buyer)

        buyer_block = "\n".join(f"- Buyer: {m}" for m in msgs[-5:]) or "- (new inquiry)"
        page_block = "\n".join(f"- {pname} already sent: {m}" for m in (active["page_messages"] or [])[-2:]) or "- (none)"

        prompt = (
            f"You are {pname} ({voice}) answering a Messenger DM.\n"
            f"{memory_block}\n\n"
            f"What {pname} already sent earlier (DO NOT repeat verbatim):\n{page_block}\n"
            f"Latest burst of messages from the buyer (reply to ALL points in ONE unified warm message):\n{buyer_block}\n\n"
            "STRICT RULES:\n"
            "1. Reply in natural, friendly US Spanish (2-3 short sentences max, <= 340 chars). Follow the PERSONA PLAYBOOK and OWNER HANDLING PLAYBOOK above.\n"
            "2. NEVER make medical claims AND NEVER write the words 'medicina', 'medicamento', 'cura', 'curan', 'sana', 'tratamiento médico', 'diabetes', 'insulina', 'metformina', 'ozempic', 'enfermedad', 'presión arterial', 'glucosa', 'prediabetes', or 'colesterol' (not even in negation). Frame positively as 'un suplemento diario sin azúcar de berberina con canela de Ceilán (2 gomitas con la cena) para apoyar tu rutina de bienestar'.\n"
            "3. Clarify it is sold ONLY on Amazon EE. UU. (~$32-$40 for 60 gummies / 1 month, listed in English as 'Rootation Berberine Gummies'; if they mention no credit card, clearly explain Amazon Gift Cards bought with cash at Walmart/Walgreens/CVS/7-Eleven) and we do NOT sell by phone.\n"
            f"4. Include the official raw URL cleanly (NO Markdown, NO brackets, NO bold asterisks): {dm_link}\n"
            "5. Output ONLY the exact plain-text message to send."
        )

        ai_ok, code, ms, ai_data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": prompt, "max_tokens": 180}, timeout=32.0)
        if not ai_ok or not isinstance(ai_data, dict) or not ai_data.get("ok"):
            err_msg = f"Pocket AI failed (HTTP {code}): {ai_data}"
            steps.append({"step": "pocket_ai_draft", "status": "fault", "detail": err_msg[:180], "ts": time.time()})
            _ledger_record_attempt_only(
                page_key=pk,
                asset_id=verified_aid,
                channel="direct_dm",
                actor_name=locked_buyer,
                inbound_text=preview or (msgs[-1] if msgs else ""),
                outcome="failed",
                reason=err_msg,
                steps=steps,
                total_ms=round((time.monotonic() - t0) * 1000, 1),
            )
            return {"ok": False, "error": err_msg}

        draft = block2_ai.sanitize_plain_text(str(ai_data.get("text") or ""))
        lint_ok, lint_issues = _lint_dm_with_bio(draft)
        steps.append({"step": "pocket_ai_draft", "status": "ok" if lint_ok else "warn", "detail": f"len={len(draft)} lint_ok={lint_ok}", "ts": time.time()})

        # Auto-recover from >420-char AI drafts OR missing bio URL / 'Amazon' mention instead of dropping hot buyers!
        needs_fit = any(
            ("too long" in str(i).lower())
            or ("missing required bio link" in str(i).lower())
            or ("url" in str(i).lower())
            or ("amazon" in str(i).lower())
            for i in lint_issues
        )
        if not lint_ok and needs_fit:
            if any("too long" in str(i).lower() for i in lint_issues):
                short_prompt = (
                    f"Shorten this Spanish Messenger reply to STRICTLY <= 320 characters total (2 short sentences). "
                    f"Mention Amazon EE. UU. and keep the exact URL {dm_link} at the end, warm and compliant (NO medical claims/words). "
                    f"Output ONLY the shortened plain-text message:\n\n{draft}"
                )
                r_ok, _, _, r_data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": short_prompt, "max_tokens": 130}, timeout=20.0)
                if r_ok and isinstance(r_data, dict) and r_data.get("ok"):
                    cand_short = block2_ai.sanitize_plain_text(str(r_data.get("text") or ""))
                    if cand_short:
                        draft = cand_short
            if "amazon" not in draft.lower():
                draft = f"{draft.rstrip(' .!')} — disponible solo en Amazon EE. UU.".strip()
            draft = fit_reply_within_limit(draft, dm_link, max_chars=410)
            lint_ok, lint_issues = _lint_dm_with_bio(draft)
            steps.append({"step": "auto_fit_lint", "status": "ok" if lint_ok else "warn", "detail": f"len={len(draft)} lint_ok={lint_ok}", "ts": time.time()})

        rates = get_rate_stats("direct_dm", asset_id=verified_aid)
        _ledger_record_attempt_only(
            page_key=pk,
            asset_id=verified_aid,
            channel="direct_dm",
            actor_name=locked_buyer,
            inbound_text=preview or (msgs[-1] if msgs else ""),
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
            "page_messages": active["page_messages"],
            "reply_ref": active["reply_ref"],
            "draft_text": draft,
            "lint_ok": lint_ok,
            "lint_issues": lint_issues,
            "ai_provider": ai_data.get("provider", "pocket-station"),
            "ai_latency_ms": ai_data.get("latency_ms", ms),
            "rate_allowed": rates["allowed"],
            "rate_reason": rates["reason"],
            "sent": False,
            "created_at": time.time(),
        }
        cache["active_draft"] = draft_packet
        return draft_packet


def send_approved_dm(buyer: str, text: str, page_key: str = "", db_path: Path | None = None) -> dict[str, Any]:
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
        lint_ok, lint_issues = _lint_dm_with_bio(clean_text)
        if not lint_ok:
            return {"ok": False, "sent": False, "error": "Compliance lint failed: " + "; ".join(lint_issues), "lint_issues": lint_issues}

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
                locked_buyer = verify_header_lock(active, target_buyer, expected_preview=cached_preview)
                _add_step("header_lock", "ok", f"Locked {locked_buyer}")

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
                    bio_slug = dm_link.lower().split("://", 1)[-1].rstrip("/") if dm_link else ""
                    for el in elements:
                        lbl = (el.get("label") or "").replace("\u200b", "").strip()
                        low = lbl.lower()
                        if el.get("role") == "input" and el.get("resource_id") != "url_bar":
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
                    sent_ok, v_meta = verify_dm_post_send(post_els, clean_text, dm_link)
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
                pipeline_guardrails.record_channel_success("direct_dm")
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
        }
