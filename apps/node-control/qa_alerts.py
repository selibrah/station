#!/usr/bin/env python3
"""
Phase 2 — 3-Tier Live Alert Dispatcher (P0 Instant / P1 2h Batch / 08:00 EST Daily Brief).

Features:
  - Deduplication window per `dedup_key` so flapping faults never cause alert fatigue.
  - Circadian quiet-hours policy (`01:00–07:00 America/New_York`):
      * P0 ALWAYS bypasses quiet hours and dispatches immediately (A11Y_DROPPED, META_WALL,
        THERMAL >= 41C, LOW_BATTERY <= 25% unplugged, EMERGENCY_HALTED, Client `priority` note).
      * P1 queues cleanly during quiet hours and flushes in 2h batched digests during active hours
        (`unconfirmed_locked`, `pending_qa` Reels, open page breakers, `revision`/`direction` notes).
  - Supports Telegram Bot API, ntfy (`https://ntfy.sh/<topic>`), and generic JSON webhook,
    AND always records an immutable delivery/queue log (`data/qa_alerts_log.jsonl`) so operators
    can inspect & test routing inside `/qa` even before configuring external push channels.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
ALERTS_STATE_FILE = DATA_DIR / "qa_alerts_state.json"
ALERTS_LOG_FILE = DATA_DIR / "qa_alerts_log.jsonl"
ALERTS_CONFIG_FILE = DATA_DIR / "alerts.json"

P0_DEDUP_SEC = 1800.0   # Re-alert same unresolved P0 after 30 min (escalation window)
P1_BATCH_SEC = 7200.0   # Batch P1 digest every 2 hours
P1_DEDUP_SEC = 7200.0

_ALERT_LOCK = threading.Lock()


def _now_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if ts is None else ts))


def is_quiet_hours_est(now_ts: float | None = None) -> bool:
    """Return True during 01:00–07:00 America/New_York quiet window."""
    ts = float(now_ts if now_ts is not None else time.time())
    try:
        tz = ZoneInfo("America/New_York") if ZoneInfo is not None else timezone(timedelta(hours=-5))
    except Exception:
        tz = timezone(timedelta(hours=-5))
    dt = datetime.fromtimestamp(ts, tz=tz)
    return 1 <= dt.hour < 7


def _load_state(state_file: Path | None = None) -> dict[str, Any]:
    sf = Path(state_file) if state_file is not None else ALERTS_STATE_FILE
    if sf.is_file():
        try:
            raw = json.loads(sf.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict):
                raw.setdefault("dedup_last_sent", {})
                raw.setdefault("p1_queue", [])
                raw.setdefault("last_p1_flush_ts", 0.0)
                raw.setdefault("last_morning_brief_day", "")
                return raw
        except Exception:
            pass
    return {
        "dedup_last_sent": {},
        "p1_queue": [],
        "last_p1_flush_ts": 0.0,
        "last_morning_brief_day": "",
    }


def _save_state(state: dict[str, Any], state_file: Path | None = None) -> None:
    sf = Path(state_file) if state_file is not None else ALERTS_STATE_FILE
    sf.parent.mkdir(parents=True, exist_ok=True)
    tmp = sf.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, sf)


def _append_log(entry: dict[str, Any], log_file: Path | None = None) -> None:
    lf = Path(log_file) if log_file is not None else ALERTS_LOG_FILE
    lf.parent.mkdir(parents=True, exist_ok=True)
    with lf.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def load_alert_log(
    *,
    limit: int = 40,
    assigned_pages: list[str] | None = None,
    log_file: Path | None = None,
) -> list[dict[str, Any]]:
    lf = Path(log_file) if log_file is not None else ALERTS_LOG_FILE
    if not lf.is_file():
        return []
    scope_all = not assigned_pages or "*" in assigned_pages
    allowed = {str(p).strip().lower() for p in (assigned_pages or []) if str(p).strip()}
    out: list[dict[str, Any]] = []
    with _ALERT_LOCK:
        lines = [ln for ln in lf.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    for ln in reversed(lines):
        try:
            rec = json.loads(ln)
        except Exception:
            continue
        if not scope_all:
            pk = str(rec.get("page_key") or "").strip().lower()
            if pk and pk not in allowed and pk != "_node":
                continue
        out.append(rec)
        if len(out) >= max(1, int(limit)):
            break
    return out


def _load_push_channels(alerts_file: Path | None = None) -> dict[str, Any]:
    af = Path(alerts_file) if alerts_file is not None else ALERTS_CONFIG_FILE
    cfg: dict[str, Any] = {
        "enabled": False,
        "telegram_bot_token": (os.environ.get("STATION_TELEGRAM_BOT_TOKEN") or "").strip(),
        "telegram_chat_id": (os.environ.get("STATION_TELEGRAM_CHAT_ID") or "").strip(),
        "webhook_url": (os.environ.get("STATION_ALERT_WEBHOOK_URL") or "").strip(),
        "ntfy_url": (os.environ.get("STATION_NTFY_URL") or "").strip(),
    }
    if af.is_file():
        try:
            raw = json.loads(af.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict):
                for k in ("enabled", "telegram_bot_token", "telegram_chat_id", "webhook_url", "ntfy_url"):
                    if raw.get(k):
                        cfg[k] = raw[k]
        except Exception:
            pass
    return cfg


def _deliver_external(
    *,
    tier: str,
    title: str,
    body: str,
    page_key: str,
    alerts_file: Path | None = None,
    timeout: float = 8.0,
) -> list[dict[str, Any]]:
    cfg = _load_push_channels(alerts_file)
    deliveries: list[dict[str, Any]] = []
    if not cfg.get("enabled") and not (os.environ.get("STATION_NTFY_URL") or os.environ.get("STATION_TELEGRAM_BOT_TOKEN")):
        return deliveries

    full_text = f"[{tier.upper()}] {title}\n{body}".strip()
    tok = str(cfg.get("telegram_bot_token") or "").strip()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()
    if tok and chat_id:
        try:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{tok}/sendMessage",
                data=json.dumps({"chat_id": chat_id, "text": full_text}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                deliveries.append({"channel": "telegram", "ok": 200 <= r.status < 300, "status": r.status})
        except Exception as exc:
            deliveries.append({"channel": "telegram", "ok": False, "error": str(exc)[:120]})

    ntfy = str(cfg.get("ntfy_url") or "").strip()
    if ntfy.startswith(("http://", "https://")):
        try:
            prio = "urgent" if tier.upper() == "P0" else "default"
            req = urllib.request.Request(
                ntfy,
                data=body.encode("utf-8"),
                headers={"Title": f"[{tier.upper()}] {title}"[:120], "Priority": prio, "Tags": page_key or "station"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                deliveries.append({"channel": "ntfy", "ok": 200 <= r.status < 300, "status": r.status})
        except Exception as exc:
            deliveries.append({"channel": "ntfy", "ok": False, "error": str(exc)[:120]})

    wurl = str(cfg.get("webhook_url") or "").strip()
    if wurl.startswith(("http://", "https://")):
        try:
            payload = {
                "tier": tier.upper(),
                "title": title,
                "text": full_text,
                "page_key": page_key,
                "ts": time.time(),
            }
            req = urllib.request.Request(
                wurl,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                deliveries.append({"channel": "webhook", "ok": 200 <= r.status < 300, "status": r.status})
        except Exception as exc:
            deliveries.append({"channel": "webhook", "ok": False, "error": str(exc)[:120]})

    return deliveries


def emit_alert(
    *,
    tier: str,
    dedup_key: str,
    title: str,
    body: str,
    page_key: str = "_node",
    now_ts: float | None = None,
    force: bool = False,
    state_file: Path | None = None,
    log_file: Path | None = None,
    alerts_file: Path | None = None,
) -> dict[str, Any]:
    """Route a P0/P1/BRIEF alert through dedup, quiet hours, batch queue, and push channels."""
    t_up = str(tier or "P1").strip().upper()
    if t_up not in ("P0", "P1", "BRIEF"):
        t_up = "P1"
    dkey = str(dedup_key or f"{t_up}:{page_key}:{title[:32]}").strip()[:120]
    now = float(now_ts if now_ts is not None else time.time())
    quiet = is_quiet_hours_est(now)

    with _ALERT_LOCK:
        st = _load_state(state_file)
        dedup_map = st.setdefault("dedup_last_sent", {})
        last_sent = float(dedup_map.get(dkey) or 0.0)
        window = P0_DEDUP_SEC if t_up == "P0" else P1_DEDUP_SEC
        if not force and last_sent > 0 and (now - last_sent) < window:
            return {
                "ok": True,
                "dispatched": False,
                "deduplicated": True,
                "tier": t_up,
                "dedup_key": dkey,
            }

        if t_up == "P1" and not force:
            # Queue into 2h P1 digest (respecting quiet hours!)
            q = st.setdefault("p1_queue", [])
            q.append({
                "id": f"al_{int(now)}_{secrets.token_hex(3)}",
                "ts": round(now, 3),
                "ts_iso": _now_iso(now),
                "tier": "P1",
                "dedup_key": dkey,
                "page_key": str(page_key or "_node").lower(),
                "title": str(title or "")[:160],
                "body": str(body or "")[:320],
            })
            dedup_map[dkey] = now
            st["p1_queue"] = q[-100:]
            _save_state(st, state_file)
            rec = {
                "id": q[-1]["id"],
                "ts": round(now, 3),
                "ts_iso": _now_iso(now),
                "tier": "P1",
                "status": "queued_quiet_hours" if quiet else "queued_batch",
                "dedup_key": dkey,
                "page_key": str(page_key or "_node").lower(),
                "title": str(title or "")[:160],
                "body": str(body or "")[:320],
                "deliveries": [],
            }
            _append_log(rec, log_file)
            return {"ok": True, "dispatched": False, "queued": True, "quiet_hours": quiet, "alert": rec}

        # P0 (always immediate, even during quiet hours!) or forced flush / BRIEF
        deliveries = _deliver_external(
            tier=t_up, title=title, body=body, page_key=page_key, alerts_file=alerts_file
        )
        dedup_map[dkey] = now
        # Prune stale dedup entries > 48h
        cutoff = now - 172800.0
        st["dedup_last_sent"] = {k: v for k, v in dedup_map.items() if float(v or 0) >= cutoff}
        _save_state(st, state_file)

        rec = {
            "id": f"al_{int(now)}_{secrets.token_hex(3)}",
            "ts": round(now, 3),
            "ts_iso": _now_iso(now),
            "tier": t_up,
            "status": "dispatched_push" if deliveries else "logged_local",
            "quiet_hours_bypassed": bool(quiet and t_up == "P0"),
            "dedup_key": dkey,
            "page_key": str(page_key or "_node").lower(),
            "title": str(title or "")[:160],
            "body": str(body or "")[:400],
            "deliveries": deliveries,
        }
        _append_log(rec, log_file)
        return {"ok": True, "dispatched": True, "alert": rec}


def flush_p1_batch(
    *,
    now_ts: float | None = None,
    force: bool = False,
    state_file: Path | None = None,
    log_file: Path | None = None,
    alerts_file: Path | None = None,
) -> dict[str, Any]:
    """Flush queued P1 alerts as a single digest every 2h outside quiet hours (or immediately when force=True)."""
    now = float(now_ts if now_ts is not None else time.time())
    if not force and is_quiet_hours_est(now):
        return {"ok": True, "flushed": 0, "reason": "quiet_hours"}

    with _ALERT_LOCK:
        st = _load_state(state_file)
        q = list(st.get("p1_queue") or [])
        last_flush = float(st.get("last_p1_flush_ts") or 0.0)
        if not q:
            return {"ok": True, "flushed": 0, "reason": "empty"}
        if not force and last_flush > 0 and (now - last_flush) < P1_BATCH_SEC:
            return {"ok": True, "flushed": 0, "reason": "batch_cooldown"}

        lines = [f"- [{it.get('page_key')}] {it.get('title')}: {it.get('body')}" for it in q[:15]]
        summary_body = "\n".join(lines)
        title = f"QA P1 Digest ({len(q)} item{'s' if len(q) != 1 else ''})"
        deliveries = _deliver_external(
            tier="P1", title=title, body=summary_body, page_key="fleet", alerts_file=alerts_file
        )
        st["p1_queue"] = []
        st["last_p1_flush_ts"] = now
        _save_state(st, state_file)

        rec = {
            "id": f"al_{int(now)}_{secrets.token_hex(3)}",
            "ts": round(now, 3),
            "ts_iso": _now_iso(now),
            "tier": "P1",
            "status": "batch_flushed",
            "dedup_key": f"p1_batch:{int(now)}",
            "page_key": "fleet",
            "title": title,
            "body": summary_body[:600],
            "count": len(q),
            "deliveries": deliveries,
        }
        _append_log(rec, log_file)
        return {"ok": True, "flushed": len(q), "alert": rec}


def is_us_prime_hours_est(now_ts: float | None = None) -> bool:
    """Return True during 09:00–23:00 America/New_York active US buyer window."""
    ts = float(now_ts if now_ts is not None else time.time())
    try:
        tz = ZoneInfo("America/New_York") if ZoneInfo is not None else timezone(timedelta(hours=-5))
    except Exception:
        tz = timezone(timedelta(hours=-5))
    dt = datetime.fromtimestamp(ts, tz=tz)
    return 9 <= dt.hour < 23


def evaluate_silent_failure_alerts(
    *,
    webhook_telemetry: dict[str, Any] | None = None,
    lens_sync: dict[str, Any] | None = None,
    sandbox_reports: list[dict[str, Any]] | None = None,
    node_label: str = "Node",
    phase2_active: bool = True,
    silence_threshold_sec: float = 7200.0,
    now_ts: float | None = None,
    state_file: Path | None = None,
    log_file: Path | None = None,
    alerts_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Fail-loud silent-failure detector for webhook 401 bursts, US-hour webhook silence,
    Amazon Lens Facebook disconnection, and 3x-0-view account sandbox freezes."""
    emitted: list[dict[str, Any]] = []
    now = float(now_ts if now_ts is not None else time.time())
    wt = webhook_telemetry or {}

    # 1. Webhook 401 burst / streak (catches ManyChat header wipe like the Dec 9 4-hour silent 401 bug!)
    streak_401 = int(wt.get("webhook_401_streak") or 0)
    recent_401 = int(wt.get("webhook_401_recent_15m") or 0)
    if streak_401 >= 2 or recent_401 >= 2:
        emitted.append(
            emit_alert(
                tier="P0",
                dedup_key=f"webhook_401_burst:{node_label}",
                title=f"{node_label} · Phase 2 Webhook 401 Auth Failure",
                body=(
                    f"Detected {recent_401} webhook 401 rejection(s) (streak={streak_401}) on "
                    f"{wt.get('last_401_path') or '/api/v1/webhooks/manychat/*'}: "
                    f"{wt.get('last_401_error') or 'Missing/invalid X-Webhook-Secret'}"
                ),
                page_key="sofia",
                now_ts=now,
                state_file=state_file,
                log_file=log_file,
                alerts_file=alerts_file,
            )
        )

    # 2. US-prime-hour webhook silence (> 2h with zero OK webhooks while Phase 2 is active)
    last_ok_ts = float(wt.get("last_webhook_ok_ts") or 0.0)
    if phase2_active and last_ok_ts > 0.0 and is_us_prime_hours_est(now):
        silent_sec = now - last_ok_ts
        if silent_sec >= float(silence_threshold_sec):
            emitted.append(
                emit_alert(
                    tier="P0",
                    dedup_key=f"webhook_silence:{node_label}",
                    title=f"{node_label} · Phase 2 Webhook Silence ({round(silent_sec / 3600.0, 1)}h)",
                    body=(
                        f"Zero successful ManyChat/Meta webhooks for {int(silent_sec // 60)} min during US prime hours. "
                        "Inspect ManyChat Logs & Tailscale Funnel immediately."
                    ),
                    page_key="sofia",
                    now_ts=now,
                    state_file=state_file,
                    log_file=log_file,
                    alerts_file=alerts_file,
                )
            )

    # 3. Amazon Lens Facebook login disconnect detection
    ls = lens_sync or {}
    lens_err = str(ls.get("error") or ls.get("warning") or ls.get("fb_status") or "").lower()
    lens_disconnected = (
        ls.get("fb_connected") is False
        or ls.get("lens_connected") is False
        or ("lost its connection" in lens_err)
        or ("facebook login" in lens_err and "disconnect" in lens_err)
        or ("stopped updating" in lens_err)
    )
    if lens_disconnected:
        emitted.append(
            emit_alert(
                tier="P0",
                dedup_key=f"lens_fb_disconnected:{node_label}",
                title=f"{node_label} · Amazon Lens Facebook Connection Lost",
                body="Amazon Lens reports Facebook login disconnected — attribution accounts stopped updating. Reconnect FB in Lens.",
                page_key="fleet",
                now_ts=now,
                state_file=state_file,
                log_file=log_file,
                alerts_file=alerts_file,
            )
        )

    # 4. Account sandbox / shadowban stall (e.g., Marisol 0/0/0v on Phone #2)
    for rep in (sandbox_reports or []):
        if isinstance(rep, dict) and rep.get("sandboxed"):
            pk = str(rep.get("page_key") or "unknown").lower()
            emitted.append(
                emit_alert(
                    tier="P0",
                    dedup_key=f"account_sandbox:{pk}",
                    title=f"{node_label} · Account Sandbox Freeze ({pk})",
                    body=str(rep.get("reason") or f"{pk} hit >=3 consecutive <=5v Reels or <12% 3s hold; posting frozen."),
                    page_key=pk,
                    now_ts=now,
                    state_file=state_file,
                    log_file=log_file,
                    alerts_file=alerts_file,
                )
            )

    return emitted


def evaluate_watchdog_alerts(
    *,
    hw_gates: dict[str, Any],
    node_label: str = "Node",
    now_ts: float | None = None,
    state_file: Path | None = None,
    log_file: Path | None = None,
    alerts_file: Path | None = None,
) -> list[dict[str, Any]]:
    """Inspect live `hw_gates` and dispatch P0 alerts on real degraded hardware/OS faults."""
    emitted: list[dict[str, Any]] = []
    reasons = list((hw_gates or {}).get("degraded_reasons") or [])
    for r in reasons:
        code = r.split(":", 1)[0].strip().upper() if ":" in r else "HW_FAULT"
        if code in ("A11Y_DROPPED", "THERMAL_WARN", "LOW_BATTERY", "EMERGENCY_HALTED", "BRAVE_LOCK_STUCK"):
            res = emit_alert(
                tier="P0",
                dedup_key=f"hw:{node_label}:{code}",
                title=f"{node_label} · {code}",
                body=r,
                page_key="_node",
                now_ts=now_ts,
                state_file=state_file,
                log_file=log_file,
                alerts_file=alerts_file,
            )
            emitted.append(res)
    flush_p1_batch(now_ts=now_ts, state_file=state_file, log_file=log_file, alerts_file=alerts_file)
    return emitted


def get_alerts_status(
    *,
    assigned_pages: list[str] | None = None,
    state_file: Path | None = None,
    log_file: Path | None = None,
    alerts_file: Path | None = None,
) -> dict[str, Any]:
    with _ALERT_LOCK:
        st = _load_state(state_file)
    cfg = _load_push_channels(alerts_file)
    return {
        "ok": True,
        "quiet_hours_now": is_quiet_hours_est(),
        "push_configured": bool(
            (cfg.get("telegram_bot_token") and cfg.get("telegram_chat_id"))
            or cfg.get("ntfy_url")
            or cfg.get("webhook_url")
        ),
        "channels": {
            "telegram": bool(cfg.get("telegram_bot_token") and cfg.get("telegram_chat_id")),
            "ntfy": bool(cfg.get("ntfy_url")),
            "webhook": bool(cfg.get("webhook_url")),
        },
        "p1_queued_count": len(st.get("p1_queue") or []),
        "p1_queue": list(st.get("p1_queue") or [])[-15:],
        "recent_alerts": load_alert_log(limit=30, assigned_pages=assigned_pages, log_file=log_file),
    }
