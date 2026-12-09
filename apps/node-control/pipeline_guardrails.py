#!/usr/bin/env python3
"""
pipeline_guardrails.py — Structural Guardrails for Engagement Pipeline (v3.2.2)

Deep module owning two zero-dependency, JSON-persisted invariants:
  1. Channel-Scoped Circuit Breakers + Automatic Failure-Snapshot Forensics
     - Tracks consecutive pre-submit / unconfirmed / header-lock failures per channel
       ('direct_dm', 'public_comment', 'c2dm').
     - Trips ONLY the failing channel after `threshold` (default 2) consecutive failures
       for `cooldown_sec` (default 1800s / 30 min), leaving healthy channels running.
     - Automatically dumps a redacted raw `/snapshot` JSON frame to
       `data/forensics/fail_<channel>_<ts>.json` (rolling cap = 20 files) for forensics.
  2. Persisted Weighted Deficit Scheduler
     - Replaces in-memory `_PAGE_ROTATE_IDX` round-robin across Block 3 & Block 4.
     - Tracks `last_real_sweep_ts`, `consecutive_empty`, and `backoff_until_ts` per
       `(block, page_key)`.
     - Golden rule: NEVER advances `last_real_sweep_ts` when a sweep is deferred
       (Brave lock held, Chrome busy, sleep window, or breaker open).
     - Applies exponential backoff on empty pages (12m -> 24m -> 48m -> 60m cap) so
       dormant pages like Doña Lupita don't starve Carlos or Sofía, while immediately
       overriding backoff whenever hot waiting leads exist in the ledger.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"
BREAKERS_PATH = DATA_DIR / "circuit_breakers.json"
SCHEDULER_PATH = DATA_DIR / "sweep_scheduler.json"
FORENSICS_DIR = DATA_DIR / "forensics"

CHANNELS = ("direct_dm", "public_comment", "c2dm", "direct_dm_nudge")
DEFAULT_FAIL_THRESHOLD = 2
DEFAULT_COOLDOWN_SEC = 1800.0
MAX_FORENSICS_FILES = 20

EMPTY_BACKOFF_BASE_SEC = 720.0   # 12 min
EMPTY_BACKOFF_MAX_SEC = 3600.0   # 60 min floor cap
NEVER_SWEPT_DEFICIT_SEC = 86400.0

_GUARD_LOCK = threading.RLock()

_SECRET_PATTERNS = (
    re.compile(r"(__Secure-[13]PSID(?:TS|CC)?|SAPISID|APISID|SIDCC|passphrase|access_token)=[^;\s\"']+", re.IGNORECASE),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{12,}", re.IGNORECASE),
)


# ---------------------------------------------------------------------------
# Atomic JSON helpers
# ---------------------------------------------------------------------------

def _read_json_file(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return json.loads(json.dumps(default))


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _redact_text(text: str) -> str:
    s = str(text or "")
    for pat in _SECRET_PATTERNS:
        s = pat.sub("[REDACTED]", s)
    return s


def _redact_snapshot(obj: Any) -> Any:
    if isinstance(obj, str):
        return _redact_text(obj)
    if isinstance(obj, list):
        return [_redact_snapshot(x) for x in obj[:400]]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(tok in kl for tok in ("cookie", "token", "secret", "password", "passphrase", "authorization")):
                out[k] = "[REDACTED]"
            else:
                out[k] = _redact_snapshot(v)
        return out
    return obj


# ---------------------------------------------------------------------------
# Invariant 2: Channel-Scoped Circuit Breakers + Failure-Snapshot Forensics
# ---------------------------------------------------------------------------

def _default_breaker_entry() -> dict[str, Any]:
    return {
        "consecutive_failures": 0,
        "open_until_ts": 0.0,
        "tripped_count": 0,
        "last_failure_ts": 0.0,
        "last_success_ts": 0.0,
        "last_error_code": "",
        "last_reason": "",
        "last_actor": "",
        "last_page_key": "",
        "last_forensics_file": "",
    }


def save_failure_snapshot(
    channel: str,
    snapshot: Any,
    *,
    error_code: str = "",
    reason: str = "",
    actor_name: str = "",
    page_key: str = "",
    extra: dict[str, Any] | None = None,
    now: float | None = None,
    forensics_dir: Path | None = None,
) -> str:
    """Persist a redacted raw /snapshot JSON frame for forensics (capped at 20 files)."""
    if snapshot is None:
        return ""
    ts = float(now if now is not None else time.time())
    ch = re.sub(r"[^a-z0-9_]+", "_", str(channel or "unknown").strip().lower()) or "unknown"
    fdir = Path(forensics_dir) if forensics_dir is not None else FORENSICS_DIR
    try:
        fdir.mkdir(parents=True, exist_ok=True)
        fname = f"fail_{ch}_{int(ts * 1000)}.json"
        fpath = fdir / fname
        payload = {
            "ts": ts,
            "channel": ch,
            "page_key": str(page_key or ""),
            "actor_name": str(actor_name or ""),
            "error_code": str(error_code or ""),
            "reason": _redact_text(reason),
            "extra": _redact_snapshot(extra or {}),
            "snapshot": _redact_snapshot(snapshot),
        }
        _write_json_atomic(fpath, payload)
        # Enforce rolling cap
        files = sorted(fdir.glob("fail_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in files[MAX_FORENSICS_FILES:]:
            try:
                stale.unlink()
            except Exception:
                pass
        return str(fpath)
    except Exception:
        return ""


def _norm_page_key(page_key: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "", str(page_key or "").strip().lower())[:24]


def _page_channel_key(page_key: str, channel: str) -> str:
    return f"{_norm_page_key(page_key)}:{str(channel or '').strip().lower()}"


def is_channel_open(
    channel: str,
    *,
    page_key: str = "",
    now: float | None = None,
    state_path: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Return (is_open, entry) where is_open=True means channel (or (page_key, channel)) is auto-paused.

    Scoping semantics:
      - When `page_key` is provided: checks `(page_key, channel)` AND global `channel`.
        Sibling pages are completely isolated from each other's failure streaks and trips.
      - When `page_key` is empty: returns open if global `channel` OR any page-scoped `*:channel`
        breaker is currently open (preserving backwards compatibility for legacy callers).
    """
    ch = str(channel or "").strip().lower()
    pk = _norm_page_key(page_key)
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else BREAKERS_PATH
    with _GUARD_LOCK:
        state = _read_json_file(spath, {"channels": {}, "page_channels": {}})
        chans = state.get("channels") or {}
        pchans = state.get("page_channels") or {}
        global_entry = dict(_default_breaker_entry(), **(chans.get(ch) or {}))
        global_open_until = float(global_entry.get("open_until_ts") or 0.0)
        global_is_open = global_open_until > ts

        if pk:
            pkey = f"{pk}:{ch}"
            p_entry = dict(_default_breaker_entry(), **(pchans.get(pkey) or {}))
            p_entry["page_key"] = pk
            p_entry["channel"] = ch
            p_open_until = float(p_entry.get("open_until_ts") or 0.0)
            p_is_open = p_open_until > ts
            if p_is_open:
                p_entry["open"] = True
                p_entry["remaining_sec"] = round(max(0.0, p_open_until - ts), 1)
                return True, p_entry
            if global_is_open:
                global_entry["open"] = True
                global_entry["remaining_sec"] = round(max(0.0, global_open_until - ts), 1)
                global_entry["scope"] = "global"
                return True, global_entry
            p_entry["open"] = False
            p_entry["remaining_sec"] = 0.0
            return False, p_entry

        # Global/unscoped query: global channel OR any open page-scoped entry for this channel
        if global_is_open:
            global_entry["open"] = True
            global_entry["remaining_sec"] = round(max(0.0, global_open_until - ts), 1)
            return True, global_entry

        best_open: dict[str, Any] | None = None
        best_rem = 0.0
        for pkey, raw in pchans.items():
            if not isinstance(raw, dict) or not str(pkey).endswith(f":{ch}"):
                continue
            ou = float(raw.get("open_until_ts") or 0.0)
            if ou > ts:
                rem = round(max(0.0, ou - ts), 1)
                if rem >= best_rem:
                    best_rem = rem
                    cand = dict(_default_breaker_entry(), **raw)
                    cand["open"] = True
                    cand["remaining_sec"] = rem
                    best_open = cand
        if best_open is not None:
            return True, best_open

        global_entry["open"] = False
        global_entry["remaining_sec"] = 0.0
        return False, global_entry


def record_channel_success(
    channel: str,
    *,
    page_key: str = "",
    now: float | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Reset consecutive failure streak and close breaker after a confirmed success.

    When `page_key` is provided, resets ONLY `(page_key, channel)` so healthy sibling pages
    never wipe another page's active error streak or soft-ban breaker.
    """
    ch = str(channel or "").strip().lower()
    pk = _norm_page_key(page_key)
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else BREAKERS_PATH
    with _GUARD_LOCK:
        state = _read_json_file(spath, {"channels": {}, "page_channels": {}})
        if pk:
            pchans = state.setdefault("page_channels", {})
            pkey = f"{pk}:{ch}"
            entry = dict(_default_breaker_entry(), **(pchans.get(pkey) or {}))
            entry["page_key"] = pk
            entry["channel"] = ch
            entry["consecutive_failures"] = 0
            entry["open_until_ts"] = 0.0
            entry["last_success_ts"] = ts
            entry["last_error_code"] = ""
            entry["last_reason"] = ""
            pchans[pkey] = entry
        else:
            chans = state.setdefault("channels", {})
            entry = dict(_default_breaker_entry(), **(chans.get(ch) or {}))
            entry["consecutive_failures"] = 0
            entry["open_until_ts"] = 0.0
            entry["last_success_ts"] = ts
            entry["last_error_code"] = ""
            entry["last_reason"] = ""
            chans[ch] = entry
        state["updated_ts"] = ts
        _write_json_atomic(spath, state)
        out = dict(entry)
        out["open"] = False
        out["remaining_sec"] = 0.0
        return out


def record_channel_failure(
    channel: str,
    *,
    error_code: str,
    reason: str,
    actor_name: str = "",
    page_key: str = "",
    snapshot: Any = None,
    extra: dict[str, Any] | None = None,
    threshold: int = DEFAULT_FAIL_THRESHOLD,
    cooldown_sec: float = DEFAULT_COOLDOWN_SEC,
    now: float | None = None,
    state_path: Path | None = None,
    forensics_dir: Path | None = None,
) -> dict[str, Any]:
    """Record a pre-submit / unconfirmed / header-lock failure and trip ONLY `(page_key, channel)` (or global channel if unscoped)."""
    ch = str(channel or "").strip().lower()
    pk = _norm_page_key(page_key)
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else BREAKERS_PATH
    thresh = max(1, int(threshold))
    cd = max(60.0, float(cooldown_sec))

    with _GUARD_LOCK:
        state = _read_json_file(spath, {"channels": {}, "page_channels": {}})
        if pk:
            target_map = state.setdefault("page_channels", {})
            slot_key = f"{pk}:{ch}"
        else:
            target_map = state.setdefault("channels", {})
            slot_key = ch

        entry = dict(_default_breaker_entry(), **(target_map.get(slot_key) or {}))
        if pk:
            entry["page_key"] = pk
            entry["channel"] = ch
        was_open = float(entry.get("open_until_ts") or 0.0) > ts
        # If prior cooldown already expired, start a fresh streak from 0 before incrementing
        if not was_open and float(entry.get("open_until_ts") or 0.0) > 0.0:
            entry["consecutive_failures"] = 0
            entry["open_until_ts"] = 0.0

        entry["consecutive_failures"] = int(entry.get("consecutive_failures") or 0) + 1
        entry["last_failure_ts"] = ts
        entry["last_error_code"] = str(error_code or "")
        entry["last_reason"] = _redact_text(reason)[:300]
        entry["last_actor"] = str(actor_name or "")
        entry["last_page_key"] = pk

        just_tripped = False
        if entry["consecutive_failures"] >= thresh:
            entry["open_until_ts"] = ts + cd
            if not was_open:
                entry["tripped_count"] = int(entry.get("tripped_count") or 0) + 1
                just_tripped = True

        # Always capture snapshot on breaker trip OR on header-lock / unconfirmed failure
        forensics_path = ""
        ec_up = str(error_code or "").upper()
        if snapshot is not None and (
            entry["consecutive_failures"] >= thresh
            or ec_up in ("HEADER_LOCK_ABORT", "UNCONFIRMED_SEND", "C2DM_HEADER_LOCK_ABORT", "STALE_RIGHT_PANE")
        ):
            forensics_path = save_failure_snapshot(
                ch,
                snapshot,
                error_code=error_code,
                reason=reason,
                actor_name=actor_name,
                page_key=pk,
                extra=extra,
                now=ts,
                forensics_dir=forensics_dir,
            )
            if forensics_path:
                entry["last_forensics_file"] = forensics_path

        target_map[slot_key] = entry
        state["updated_ts"] = ts
        _write_json_atomic(spath, state)

        is_open = float(entry.get("open_until_ts") or 0.0) > ts
        out = dict(entry)
        out["open"] = is_open
        out["just_tripped"] = just_tripped
        out["remaining_sec"] = round(max(0.0, float(entry.get("open_until_ts") or 0.0) - ts), 1) if is_open else 0.0
        out["forensics_path"] = forensics_path
        return out


def reset_channel_breaker(
    channel: str = "all",
    *,
    page_key: str = "",
    now: float | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Manually reset one channel breaker or 'all' (optionally scoped to a single `page_key`)."""
    ch = str(channel or "all").strip().lower()
    pk = _norm_page_key(page_key)
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else BREAKERS_PATH
    targets = list(CHANNELS) if ch in ("all", "*") else [ch]
    with _GUARD_LOCK:
        state = _read_json_file(spath, {"channels": {}, "page_channels": {}})
        chans = state.setdefault("channels", {})
        pchans = state.setdefault("page_channels", {})
        if pk:
            for t in targets:
                pkey = f"{pk}:{t}"
                if pkey in pchans or ch not in ("all", "*"):
                    entry = dict(_default_breaker_entry(), **(pchans.get(pkey) or {}))
                    entry["page_key"] = pk
                    entry["channel"] = t
                    entry["consecutive_failures"] = 0
                    entry["open_until_ts"] = 0.0
                    entry["last_error_code"] = ""
                    entry["last_reason"] = ""
                    pchans[pkey] = entry
        else:
            for t in targets:
                entry = dict(_default_breaker_entry(), **(chans.get(t) or {}))
                entry["consecutive_failures"] = 0
                entry["open_until_ts"] = 0.0
                entry["last_error_code"] = ""
                entry["last_reason"] = ""
                chans[t] = entry
            for pkey in list(pchans.keys()):
                parts = str(pkey).split(":", 1)
                if len(parts) == 2 and parts[1] in targets:
                    entry = dict(_default_breaker_entry(), **(pchans.get(pkey) or {}))
                    entry["consecutive_failures"] = 0
                    entry["open_until_ts"] = 0.0
                    entry["last_error_code"] = ""
                    entry["last_reason"] = ""
                    pchans[pkey] = entry
        state["updated_ts"] = ts
        _write_json_atomic(spath, state)
    return get_breakers_status(page_key=pk, now=ts, state_path=spath)


def get_breakers_status(
    *,
    page_key: str = "",
    now: float | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Return status dict for all channels plus per-page scoped breakers and summary flags."""
    pk = _norm_page_key(page_key)
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else BREAKERS_PATH
    out_channels: dict[str, Any] = {}
    any_open = False
    open_list: list[str] = []
    for ch in CHANNELS:
        is_open, entry = is_channel_open(ch, page_key=pk, now=ts, state_path=spath)
        out_channels[ch] = entry
        if is_open:
            any_open = True
            open_list.append(ch)

    page_channels_out: dict[str, dict[str, Any]] = {}
    open_page_channels: list[dict[str, Any]] = []
    with _GUARD_LOCK:
        state = _read_json_file(spath, {"channels": {}, "page_channels": {}})
        pchans = state.get("page_channels") or {}
        for pkey, raw in pchans.items():
            if not isinstance(raw, dict) or ":" not in str(pkey):
                continue
            item_pk, item_ch = str(pkey).split(":", 1)
            if pk and item_pk != pk:
                continue
            ent = dict(_default_breaker_entry(), **raw)
            ou = float(ent.get("open_until_ts") or 0.0)
            is_op = ou > ts
            rem = round(max(0.0, ou - ts), 1) if is_op else 0.0
            ent["page_key"] = item_pk
            ent["channel"] = item_ch
            ent["open"] = is_op
            ent["remaining_sec"] = rem
            page_channels_out.setdefault(item_pk, {})[item_ch] = ent
            if is_op:
                any_open = True
                open_page_channels.append({
                    "page_key": item_pk,
                    "channel": item_ch,
                    "remaining_sec": rem,
                    "consecutive_failures": int(ent.get("consecutive_failures") or 0),
                    "last_error_code": str(ent.get("last_error_code") or ""),
                    "last_reason": str(ent.get("last_reason") or ""),
                })

    return {
        "any_open": any_open,
        "open_channels": open_list,
        "channels": out_channels,
        "page_channels": page_channels_out,
        "open_page_channels": open_page_channels,
    }


# ---------------------------------------------------------------------------
# Invariant 3: Persisted Weighted Deficit Scheduler
# ---------------------------------------------------------------------------

def _default_sched_entry() -> dict[str, Any]:
    return {
        "last_real_sweep_ts": 0.0,
        "last_nonempty_ts": 0.0,
        "consecutive_empty": 0,
        "backoff_until_ts": 0.0,
        "last_items_found": 0,
        "total_real_sweeps": 0,
        "total_deferred": 0,
    }


def _sched_key(block: str, page_key: str) -> str:
    return f"{str(block or 'dm').strip().lower()}:{str(page_key or '').strip().lower()}"


def pick_next_page(
    block: str,
    active_pages: list[dict[str, Any]],
    *,
    waiting_hot_by_page: dict[str, int] | None = None,
    page_weights: dict[str, float] | None = None,
    now: float | None = None,
    allow_earliest_fallback: bool = False,
    state_path: Path | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Select the highest-priority active page using persisted weighted deficit + empty backoff.

    Formula:
        priority(p) = (now - last_real_sweep_ts_p) * base_weight_p * (1 + 2 * I[waiting_hot_p > 0])
    """
    if not active_pages:
        return None, {"reason": "no_active_pages", "scores": {}}
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else SCHEDULER_PATH
    hot_map = {str(k).strip().lower(): int(v or 0) for k, v in (waiting_hot_by_page or {}).items()}
    weight_map = {
        str(k).strip().lower(): max(0.25, min(5.0, float(v or 1.0)))
        for k, v in (page_weights or {}).items()
    }

    with _GUARD_LOCK:
        state = _read_json_file(spath, {"entries": {}})
        entries = state.get("entries") or {}

        candidates: list[tuple[float, int, dict[str, Any], dict[str, Any]]] = []
        backed_off: list[tuple[float, dict[str, Any]]] = []
        scores_meta: dict[str, Any] = {}

        for idx, pg in enumerate(active_pages):
            pk = str(pg.get("page_key") or "").strip().lower()
            if not pk:
                continue
            ent = dict(_default_sched_entry(), **(entries.get(_sched_key(block, pk)) or {}))
            last_ts = float(ent.get("last_real_sweep_ts") or 0.0)
            backoff_until = float(ent.get("backoff_until_ts") or 0.0)
            hot_cnt = int(hot_map.get(pk, 0))
            deficit = NEVER_SWEPT_DEFICIT_SEC if last_ts <= 0.0 else max(0.0, ts - last_ts)
            base_w = float(weight_map.get(pk, max(0.25, min(5.0, float(pg.get("sweep_weight") or 1.0)))))
            weight = base_w * (3.0 if hot_cnt > 0 else 1.0)
            prio = deficit * weight
            is_backed_off = (backoff_until > ts) and (hot_cnt <= 0)

            scores_meta[pk] = {
                "priority": round(prio, 1),
                "deficit_sec": round(deficit, 1),
                "base_weight": round(base_w, 2),
                "waiting_hot": hot_cnt,
                "consecutive_empty": int(ent.get("consecutive_empty") or 0),
                "backed_off": is_backed_off,
                "backoff_remaining_sec": round(max(0.0, backoff_until - ts), 1) if is_backed_off else 0.0,
            }
            if is_backed_off:
                backed_off.append((backoff_until, pg))
            else:
                candidates.append((prio, -idx, pg, scores_meta[pk]))

        if candidates:
            # Deterministic: highest priority, tie-break by original order
            candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
            chosen = candidates[0][2]
            return chosen, {
                "reason": "weighted_deficit",
                "chosen": str(chosen.get("page_key") or ""),
                "scores": scores_meta,
            }

        if backed_off and allow_earliest_fallback:
            backed_off.sort(key=lambda t: t[0])
            chosen = backed_off[0][1]
            return chosen, {
                "reason": "earliest_backoff_override",
                "chosen": str(chosen.get("page_key") or ""),
                "scores": scores_meta,
            }

        earliest_wait = round(min(max(0.0, b[0] - ts) for b in backed_off), 1) if backed_off else 0.0
        return None, {
            "reason": "all_pages_backed_off",
            "earliest_wait_sec": earliest_wait,
            "scores": scores_meta,
        }


def record_sweep_outcome(
    block: str,
    page_key: str,
    *,
    deferred: bool,
    items_found: int = 0,
    sent_count: int = 0,
    now: float | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Update scheduler state after a sweep. NEVER advances last_real_sweep_ts if deferred=True."""
    pk = str(page_key or "").strip().lower()
    if not pk:
        return {}
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else SCHEDULER_PATH
    key = _sched_key(block, pk)

    with _GUARD_LOCK:
        state = _read_json_file(spath, {"entries": {}})
        entries = state.setdefault("entries", {})
        ent = dict(_default_sched_entry(), **(entries.get(key) or {}))

        if deferred:
            ent["total_deferred"] = int(ent.get("total_deferred") or 0) + 1
        else:
            ent["last_real_sweep_ts"] = ts
            ent["total_real_sweeps"] = int(ent.get("total_real_sweeps") or 0) + 1
            ent["last_items_found"] = int(items_found or 0)
            if int(items_found or 0) > 0 or int(sent_count or 0) > 0:
                ent["consecutive_empty"] = 0
                ent["backoff_until_ts"] = 0.0
                ent["last_nonempty_ts"] = ts
            else:
                streak = int(ent.get("consecutive_empty") or 0) + 1
                ent["consecutive_empty"] = streak
                backoff_sec = min(EMPTY_BACKOFF_MAX_SEC, EMPTY_BACKOFF_BASE_SEC * (2 ** (streak - 1)))
                ent["backoff_until_ts"] = ts + backoff_sec

        entries[key] = ent
        state["updated_ts"] = ts
        _write_json_atomic(spath, state)
        return dict(ent)


def reset_page_backoff(
    block: str,
    page_key: str,
    *,
    now: float | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Clear empty-page backoff immediately (e.g., on manual sweep or traffic spike)."""
    pk = str(page_key or "").strip().lower()
    if not pk:
        return {}
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else SCHEDULER_PATH
    key = _sched_key(block, pk)
    with _GUARD_LOCK:
        state = _read_json_file(spath, {"entries": {}})
        entries = state.setdefault("entries", {})
        ent = dict(_default_sched_entry(), **(entries.get(key) or {}))
        ent["consecutive_empty"] = 0
        ent["backoff_until_ts"] = 0.0
        entries[key] = ent
        state["updated_ts"] = ts
        _write_json_atomic(spath, state)
        return dict(ent)


def get_scheduler_status(
    *,
    now: float | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Return current persisted scheduler state with human-friendly remaining backoffs."""
    ts = float(now if now is not None else time.time())
    spath = Path(state_path) if state_path is not None else SCHEDULER_PATH
    with _GUARD_LOCK:
        state = _read_json_file(spath, {"entries": {}})
        entries = state.get("entries") or {}
        out: dict[str, Any] = {}
        for k, raw in entries.items():
            ent = dict(_default_sched_entry(), **(raw or {}))
            rem = max(0.0, float(ent.get("backoff_until_ts") or 0.0) - ts)
            ent["backoff_remaining_sec"] = round(rem, 1)
            ent["backed_off"] = rem > 0.0
            out[k] = ent
        return {"entries": out, "updated_ts": float(state.get("updated_ts") or 0.0)}
