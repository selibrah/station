#!/usr/bin/env python3
"""flow_balance_hook.py — Atomic Tier-0 Auto-Refresh Hook for live_flow_balance (G-10).

Writes verified Google Flow credit balance snapshots atomically (flock + fsync + os.replace)
to `state/flow_balance_latest.json` whenever Flow balance is captured by `mac_flow_studio.py`
or `immune_actuators.py`. NEVER fabricates or backfills stale balances — if a probe fails,
`state/flow_balance_latest.json` is left untouched so `compile_world_state.py` fails closed to
`EXPIRED_REFUSED` (`value=null`) once age > 12h (preserving gold_028).
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXPIRES_DATE_UTC = "2026-12-29T00:00:00Z"
FLOW_BALANCE_TTL_HOURS = 12.0

_CREDIT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})\s*(?:ai\s+)?(?:credits?|cr)\b", re.I),
    re.compile(r"(?:credits?|balance)\s*[:=]\s*(\d{1,3}(?:,\d{3})+|\d{1,6})\b", re.I),
)


def _iso_utc(ts: float) -> str:
    return dt.datetime.fromtimestamp(float(ts), tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def extract_flow_credits_from_text(text: str) -> int | None:
    """Parse a positive/zero integer Google Flow credit count from DOM or CLI text."""
    raw = str(text or "")
    if not raw.strip():
        return None
    for pat in _CREDIT_PATTERNS:
        m = pat.search(raw)
        if m:
            cleaned = m.group(1).replace(",", "").strip()
            try:
                val = int(cleaned)
                if 0 <= val <= 10_000_000:
                    return val
            except ValueError:
                continue
    return None


def record_live_flow_balance(
    credits_remaining: int,
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    source: str = "flow_balance_hook",
    capture_method: str = "cdp_dom_read",
    now_ts: float | None = None,
    expires_date_utc: str = DEFAULT_EXPIRES_DATE_UTC,
    out_path: Path | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Atomically write a verified Flow balance snapshot to state/flow_balance_latest.json."""
    if isinstance(credits_remaining, bool) or not isinstance(credits_remaining, (int, float)):
        raise ValueError(f"credits_remaining must be numeric int >= 0 (got {credits_remaining!r})")
    credits_int = int(credits_remaining)
    if credits_int < 0:
        raise ValueError(f"credits_remaining must be >= 0 (got {credits_int})")

    ts = float(now_ts) if now_ts is not None else time.time()
    iso = _iso_utc(ts)
    target = Path(out_path) if out_path is not None else (Path(repo_root) / "state" / "flow_balance_latest.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.parent / ".flow_balance_latest.lock"

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "live_credits_remaining": credits_int,
        "credits_remaining": credits_int,
        "as_of_utc": iso,
        "captured_at_utc": iso,
        "source": str(source or "flow_balance_hook").strip(),
        "capture_method": str(capture_method or "cdp_dom_read").strip(),
        "expires_date_utc": str(expires_date_utc or DEFAULT_EXPIRES_DATE_UTC),
        "ttl_hours": FLOW_BALANCE_TTL_HOURS,
    }
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k not in payload:
                payload[k] = v

    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    with open(lock_path, "a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            fd, tmp_name = tempfile.mkstemp(prefix=".flow_balance_", suffix=".tmp", dir=str(target.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, target)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    return {
        "ok": True,
        "updated": True,
        "path": str(target),
        "payload": payload,
    }


def refresh_flow_balance_via_probe(
    probe_fn: Callable[[], int | str | dict[str, Any] | None],
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    source: str = "immune_refresh_hook",
    capture_method: str = "probe_fn",
    now_ts: float | None = None,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Invoke a read-only probe and atomically persist balance iff verified; NEVER guesses on failure."""
    try:
        raw = probe_fn()
    except Exception as exc:
        return {
            "ok": False,
            "updated": False,
            "reason": f"probe_exception: {str(exc)[:160]}",
        }

    credits_val: int | None = None
    if isinstance(raw, dict):
        for k in ("live_credits_remaining", "credits_remaining", "remaining_credits", "credits", "balance"):
            v = raw.get(k)
            if not isinstance(v, bool) and isinstance(v, (int, float)) and int(v) >= 0:
                credits_val = int(v)
                break
        if credits_val is None and isinstance(raw.get("text"), str):
            credits_val = extract_flow_credits_from_text(raw["text"])
    elif not isinstance(raw, bool) and isinstance(raw, (int, float)) and int(raw) >= 0:
        credits_val = int(raw)
    elif isinstance(raw, str):
        credits_val = extract_flow_credits_from_text(raw)

    if credits_val is None:
        return {
            "ok": False,
            "updated": False,
            "reason": "probe_returned_no_valid_credit_balance",
        }

    return record_live_flow_balance(
        credits_val,
        repo_root=repo_root,
        source=source,
        capture_method=capture_method,
        now_ts=now_ts,
        out_path=out_path,
    )
