#!/usr/bin/env python3
"""
Station Node Control — Block 1: Phone Runtime & 24/7 Self-Healing Server

Zero-dependency Python 3 server designed to run natively inside Termux on any Android
phone node (zero Mac dependency). Provides:
  - Live telemetry (Battery/Thermal, RAM/Swap, Phone Station APK, MCP Gateway,
    Pocket AI, Rootation Monitor, Tailscale, Termux:Boot scripts)
  - Humanized Easy Peek narrator (plain-language summary + 1-tap Quick Fix)
  - Full Control actions (Wake & Focus Brave, Open Inbox, Ping/Restart services,
    Verify Termux:Boot, Snapshot health preview, Auto-Heal)
  - 24/7 Self-Healing Watchdog thread persisted via config.json
"""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import inspect
import io
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


def _bootstrap_node_env() -> None:
    """Load data/node.env into os.environ BEFORE importing block modules (guards custom-roster nodes like Phone #2)."""
    data_dir = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
    env_file = data_dir / "node.env"
    if not env_file.is_file():
        return
    try:
        for raw_line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = raw_line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("export "):
                s = s[7:].strip()
            if "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k:
                os.environ.setdefault(k, v)
    except Exception:
        pass


_bootstrap_node_env()

import block2_ai
import block3_closer
import block4_comments
import block5_links
import block6_factory
import block7_publisher
import block8_insights
import block9_strategist
import block10_safety
import block11_fleet
import block12_chronicle
import block13_profiles
import block14_client_portal
import block15_account_qa
import block16_official_api
import buyer_memory
import node_platform
import pages_registry
import pc_tunnel_setup
import peer_http
import phone_onboard
import pipeline_guardrails
import qa_alerts
import qa_closed_loop
import qa_rbac
import qa_screenshots

try:
    import engagement_ledger  # type: ignore[import-not-found]
except ImportError:
    engagement_ledger = None  # type: ignore[assignment]

try:
    import lipsync_cloner  # type: ignore[import-not-found]
except ImportError:
    lipsync_cloner = None  # type: ignore[assignment]

APP_VERSION = "3.2.2-invariants"
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path.home() / "station-node-control" / "data")))
CONFIG_FILE = DATA_DIR / "config.json"
EVENTS_FILE = DATA_DIR / "events.jsonl"
AUTH_FILE = DATA_DIR / "auth.json"
PASS_HINT_FILE = DATA_DIR / "passphrase.txt"
ALERTS_FILE = DATA_DIR / "alerts_config.json"

HOST = os.environ.get("NODE_CONTROL_HOST", "0.0.0.0")
PORT = int(os.environ.get("NODE_CONTROL_PORT", "19840"))
SESSION_COOKIE = "snc_session"
SESSION_TTL_SEC = 30 * 86400
_LOGIN_ATTEMPTS: dict[str, list[float]] = {}

NODE_NAME = os.environ.get("NODE_CONTROL_NODE_NAME") or os.environ.get("NODE_CONTROL_NAME") or node_platform.default_node_name()
NODE_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
NODE_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
MCP_GATEWAY_URL = os.environ.get("PHONE_STATION_MCP_URL", "http://127.0.0.1:19829").rstrip("/")
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
MONITOR_URL = os.environ.get("ROOTATION_MONITOR_URL", "http://127.0.0.1:8787").rstrip("/")
TAILSCALE_BIN = Path(os.environ.get("TAILSCALE_BIN", str(Path.home() / "jazolino-pocket/tailscale/tailscale")))
TAILSCALE_SOCK = Path(os.environ.get("TAILSCALE_SOCKET", str(Path.home() / "jazolino-pocket/data/tailscale/tailscaled.sock")))
TERMUX_BOOT_DIR = Path(os.environ.get("TERMUX_BOOT_DIR", str(Path.home() / ".termux/boot")))
CLOSER_PAUSE_FILE = Path(os.environ.get("CLOSER_PAUSE_FILE", str(Path.home() / "rootation/monitor/.closer_paused")))

DEFAULT_GUARDS: dict[str, bool] = {
    "keep_screen_awake": True,
    "auto_refocus_brave": True,
    "lock_landscape": True,
    "auto_restart_services": True,
    "thermal_power_guard": True,
}

BOOT_DESCRIPTIONS = {
    "start-jazolino.sh": "Tailscale mesh + wake lock + SSH :8022",
    "start-phone-station.sh": "MCP Gateway :19829 + Accessibility bridge",
    "start-pocket-cloud.sh": "Pocket AI Bridge :19830 (cookies auth)",
    "start-rootation-sofia.sh": "Rootation Monitor :8787 + supervisor",
    "start-node-control.sh": "Station Node Control Web App :19840",
}

_STATE_LOCK = threading.Lock()
_RUNTIME_CACHE_LOCK = threading.Lock()
_RUNTIME_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
RUNTIME_CACHE_TTL_SEC = 5.0
_TRANSLATE_LOCK = threading.Lock()
TRANSLATE_CACHE_MAX = 400
_BATTERY_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_TAILSCALE_CACHE: dict[str, Any] = {"ts": 0.0, "ip": ""}
_SYSTEMUI_SNAP_CACHE: dict[str, Any] = {"ts": 0.0, "pkg": ""}
_WATCHDOG_STATE: dict[str, Any] = {
    "last_tick_ts": 0.0,
    "brave_bg_since": 0.0,
    "flow_grace_until": 0.0,
    "last_storage_prune_ts": 0.0,
    "recoveries": 0,
    "last_recovery": "",
    "service_fail_streaks": {},
    "thermal_tripped": False,
}


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _query_param(query: str, key: str, default: str = "") -> str:
    if not query:
        return default
    vals = parse_qs(query, keep_blank_values=False).get(key)
    return str(vals[0]).strip() if vals else default


def _call_with_optional_page_key(fn: Any, page_key: str, *args: Any, **kwargs: Any) -> Any:
    pk = (page_key or "").strip()
    if pk:
        try:
            sig = inspect.signature(fn)
            if "page_key" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                kwargs["page_key"] = pk
        except Exception:
            pass
    return fn(*args, **kwargs)


def _safe_engagement_overview(
    page_key: str = "all",
    channel: str = "all",
    queue: str = "all",
    limit: int = 60,
) -> dict[str, Any]:
    fn = getattr(engagement_ledger, "get_engagement_overview", None) if engagement_ledger is not None else None
    if not callable(fn):
        return {"ok": False, "error": "engagement_ledger unavailable", "items": [], "counts": {}}
    try:
        return fn(page_key=page_key, channel=channel, queue=queue, limit=limit)
    except Exception as e:
        return {"ok": False, "error": str(e)[:180], "items": [], "counts": {}}


def is_allowed_post_origin(origin: str | None, host_header: str | None = None) -> bool:
    """Reject cross-origin browser POSTs while allowing absent Origin and same-host/localhost/Tailscale origins."""
    raw_origin = (origin or "").strip()
    if not raw_origin:
        return True
    if raw_origin.lower() == "null":
        return False
    try:
        parsed = urlparse(raw_origin)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    orig_host = parsed.hostname.lower()
    if orig_host in ("localhost", "127.0.0.1", "::1") or orig_host.endswith(".ts.net"):
        return True
    req_host = (host_header or "").strip().lower()
    if req_host:
        if req_host.startswith("["):
            req_hostname = req_host.split("]", 1)[0].lstrip("[")
        else:
            req_hostname = req_host.split(":", 1)[0]
        if orig_host == req_hostname or parsed.netloc.lower() == req_host:
            return True
    return False


def _hash_passphrase(passphrase: str, salt_hex: str) -> str:
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), bytes.fromhex(salt_hex), 120_000)
    return dk.hex()


_HW_GATES_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_HW_GATES_LOCK = threading.Lock()


def collect_hw_gates(*, force: bool = False) -> dict[str, Any]:
    """Fast SRE hardware/OS canary snapshot for /api/v1/health and Block 15 Account QA."""
    now = time.time()
    with _HW_GATES_LOCK:
        cached = _HW_GATES_CACHE.get("data")
        if not force and isinstance(cached, dict) and (now - float(_HW_GATES_CACHE.get("ts") or 0.0)) < 10.0:
            return dict(cached)

    is_android = str(getattr(node_platform, "DEVICE_TYPE", "")).lower() == "android"
    a11y_ok: bool
    a11y_latency_ms: float | None = None
    if is_android:
        ok_a11y, lat_a11y = tcp_open("127.0.0.1", 19827, 0.8)
        a11y_ok = bool(ok_a11y)
        a11y_latency_ms = float(lat_a11y)
    else:
        ok_a11y, lat_a11y = tcp_open("127.0.0.1", 19827, 0.3)
        a11y_ok = bool(ok_a11y)
        a11y_latency_ms = float(lat_a11y)

    batt = read_battery() or {}
    temp_c = batt.get("temperature") if batt.get("temperature") is not None else batt.get("temperature_c")
    batt_pct = batt.get("percentage")
    batt_status = str(batt.get("status") or "").lower()
    plugged = batt_status in ("charging", "full", "ac_power") or str(batt.get("plugged") or "").lower() not in ("", "unplugged", "none", "unknown")

    free_gb: float | None = None
    try:
        du = shutil.disk_usage(str(Path(__file__).resolve().parent))
        free_gb = round(du.free / (1024.0 ** 3), 2)
    except Exception:
        pass

    lock_fn = getattr(block3_closer, "get_brave_lock_telemetry", None)
    lock_info = lock_fn(now=now) if callable(lock_fn) else {"held": False, "age_s": 0.0, "owner": ""}
    safety_st = block10_safety.load_safety_state()
    emergency_halted = bool(safety_st.get("emergency_halted"))

    degraded_reasons: list[str] = []
    if is_android and not a11y_ok:
        degraded_reasons.append(
            "A11Y_DROPPED: Accessibility bridge :19827 unreachable -> Settings -> Accessibility -> Phone Station v2 -> ON"
        )
    if temp_c is not None:
        try:
            if float(temp_c) >= 41.0:
                degraded_reasons.append(
                    f"THERMAL_WARN: Battery temperature {float(temp_c):.1f}C (>=41C) -> pause charging / improve airflow"
                )
        except Exception:
            pass
    if is_android and batt_pct is not None and not plugged:
        try:
            if int(batt_pct) <= 25:
                degraded_reasons.append(
                    f"LOW_BATTERY: {int(batt_pct)}% unplugged -> connect power cable"
                )
        except Exception:
            pass
    if free_gb is not None and free_gb < 2.0 and is_android:
        degraded_reasons.append(
            f"LOW_DISK: Only {free_gb:.1f} GB free -> prune archived Reels in Block 6"
        )
    if float(lock_info.get("age_s") or 0.0) > 45.0:
        degraded_reasons.append(
            f"BRAVE_LOCK_STUCK: UI lock held {lock_info['age_s']}s by {lock_info.get('owner') or 'worker'}"
        )
    if emergency_halted:
        degraded_reasons.append("EMERGENCY_HALTED: Global Kill-Switch is active in Block 10")

    data = {
        "a11y_ok": a11y_ok,
        "a11y_latency_ms": a11y_latency_ms,
        "temp_c": temp_c,
        "battery_pct": batt_pct,
        "plugged": plugged,
        "free_gb": free_gb,
        "brave_lock_held": bool(lock_info.get("held")),
        "brave_lock_age_s": float(lock_info.get("age_s") or 0.0),
        "emergency_halted": emergency_halted,
        "degraded_reasons": degraded_reasons,
        "checked_at": round(now, 3),
    }
    with _HW_GATES_LOCK:
        _HW_GATES_CACHE["ts"] = now
        _HW_GATES_CACHE["data"] = data
    return dict(data)


def invalidate_runtime_cache() -> None:
    with _RUNTIME_CACHE_LOCK:
        _RUNTIME_CACHE["ts"] = 0.0
        _RUNTIME_CACHE["data"] = None


def ensure_auth_config() -> dict[str, str]:
    """Initialize or load PBKDF2 passphrase hash + HMAC session secret (chmod 600)."""
    ensure_data_dir()
    env_pass = os.environ.get("NODE_CONTROL_PASS", "").strip()
    if AUTH_FILE.exists():
        try:
            raw = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
            if (
                isinstance(raw, dict)
                and all(isinstance(raw.get(k), str) and raw.get(k) for k in ("salt", "pass_hash", "hmac_secret"))
            ):
                if not env_pass:
                    return raw
                if hmac.compare_digest(_hash_passphrase(env_pass, raw["salt"]), raw["pass_hash"]):
                    return raw
        except Exception:
            pass

    if env_pass:
        passphrase = env_pass
    elif PASS_HINT_FILE.exists() and PASS_HINT_FILE.read_text(encoding="utf-8").strip():
        passphrase = PASS_HINT_FILE.read_text(encoding="utf-8").strip()
    else:
        # Clean 8-char alphanumeric PIN generated once per phone node
        passphrase = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
        PASS_HINT_FILE.write_text(passphrase + "\n", encoding="utf-8")
        os.chmod(PASS_HINT_FILE, 0o600)

    salt_hex = secrets.token_hex(16)
    cfg = {
        "salt": salt_hex,
        "pass_hash": _hash_passphrase(passphrase, salt_hex),
        "hmac_secret": secrets.token_hex(32),
        "updated_at": str(int(time.time())),
    }
    AUTH_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.chmod(AUTH_FILE, 0o600)
    return cfg


def verify_passphrase(candidate: str) -> bool:
    cfg = ensure_auth_config()
    calc = _hash_passphrase(candidate.strip(), cfg["salt"])
    return hmac.compare_digest(calc, cfg["pass_hash"])


def issue_session_token() -> str:
    cfg = ensure_auth_config()
    exp = int(time.time()) + SESSION_TTL_SEC
    nonce = secrets.token_hex(12)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(bytes.fromhex(cfg["hmac_secret"]), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(token: str) -> bool:
    if not token or token.count(".") != 2:
        return False
    cfg = ensure_auth_config()
    exp_s, nonce, sig = token.split(".", 2)
    if not exp_s.isdigit() or int(exp_s) < int(time.time()):
        return False
    payload = f"{exp_s}.{nonce}"
    expected = hmac.new(bytes.fromhex(cfg["hmac_secret"]), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def check_login_rate_limit(client_key: str) -> bool:
    now = time.time()
    with _STATE_LOCK:
        stale_keys = [k for k, ts_list in _LOGIN_ATTEMPTS.items() if not any(now - t < 60.0 for t in ts_list)]
        for k in stale_keys:
            _LOGIN_ATTEMPTS.pop(k, None)
        if len(_LOGIN_ATTEMPTS) > 4096:
            for k in list(_LOGIN_ATTEMPTS.keys())[: len(_LOGIN_ATTEMPTS) - 2048]:
                _LOGIN_ATTEMPTS.pop(k, None)
        hist = [t for t in _LOGIN_ATTEMPTS.get(client_key, []) if now - t < 60.0]
        if len(hist) >= 6:
            _LOGIN_ATTEMPTS[client_key] = hist
            return False
        hist.append(now)
        _LOGIN_ATTEMPTS[client_key] = hist
        return True


def load_guards() -> dict[str, bool]:
    ensure_data_dir()
    guards = dict(DEFAULT_GUARDS)
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("guards"), dict):
                for k in DEFAULT_GUARDS:
                    if k in raw["guards"]:
                        guards[k] = bool(raw["guards"][k])
        except Exception:
            pass
    return guards


def save_guards(guards: dict[str, bool]) -> dict[str, bool]:
    ensure_data_dir()
    clean = {k: bool(guards.get(k, DEFAULT_GUARDS[k])) for k in DEFAULT_GUARDS}
    payload = {"guards": clean, "updated_at": time.time()}
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_FILE)
    invalidate_runtime_cache()
    return clean


def append_event(level: str, message: str) -> dict[str, Any]:
    ensure_data_dir()
    ev = {
        "ts": time.time(),
        "time": time.strftime("%H:%M:%S"),
        "level": level if level in ("ok", "warn", "fault") else "ok",
        "message": message[:320],
    }
    with _STATE_LOCK:
        with EVENTS_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        # Keep file bounded to last 300 lines
        try:
            lines = EVENTS_FILE.read_text(encoding="utf-8").splitlines()
            if len(lines) > 300:
                EVENTS_FILE.write_text("\n".join(lines[-200:]) + "\n", encoding="utf-8")
        except Exception:
            pass
    try:
        block12_chronicle.record_legacy_event(ev["level"], ev["message"])
    except Exception:
        pass
    invalidate_runtime_cache()
    return ev


def read_events(limit: int = 60) -> list[dict[str, Any]]:
    if not EVENTS_FILE.exists():
        return []
    with _STATE_LOCK:
        try:
            lines = EVENTS_FILE.read_text(encoding="utf-8").splitlines()
        except Exception:
            return []
    out: list[dict[str, Any]] = []
    for line in reversed(lines[-limit:]):
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def clear_events() -> None:
    ensure_data_dir()
    with _STATE_LOCK:
        EVENTS_FILE.write_text("", encoding="utf-8")
    invalidate_runtime_cache()
    append_event("ok", "Runtime event log cleared")


def http_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 4.0) -> tuple[bool, int, float, Any]:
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
            ms = round((time.monotonic() - t0) * 1000, 1)
            try:
                parsed = json.loads(raw) if raw.strip().startswith(("{", "[")) else raw[:200]
            except Exception:
                parsed = raw[:200]
            return True, resp.status, ms, parsed
    except urllib.error.HTTPError as e:
        ms = round((time.monotonic() - t0) * 1000, 1)
        return False, e.code, ms, str(e)[:200]
    except Exception as e:
        ms = round((time.monotonic() - t0) * 1000, 1)
        return False, 0, ms, str(e)[:200]


def _normalize_translate_lang(target_lang: str | None) -> str | None:
    raw = str(target_lang or "en").strip().lower()
    if raw in ("en", "english", "eng"):
        return "en"
    if raw in ("darija", "ar", "ma", "moroccan", "moroccan_darija", "الدارجة"):
        return "darija"
    return None


def _load_translation_cache(cpath: Path) -> dict[str, str]:
    if not cpath.is_file():
        return {}
    try:
        raw = json.loads(cpath.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and v}
    except Exception:
        pass
    return {}


def _save_translation_cache(cpath: Path, cache: dict[str, str]) -> None:
    cpath.parent.mkdir(parents=True, exist_ok=True)
    if len(cache) > TRANSLATE_CACHE_MAX:
        items = list(cache.items())[-TRANSLATE_CACHE_MAX:]
        cache = dict(items)
    tmp_path = cpath.parent / f".{cpath.name}.{threading.get_ident()}.tmp"
    tmp_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, cpath)


def translate_text_local(
    text: str,
    target_lang: str = "en",
    *,
    cache_file: Path | None = None,
) -> dict[str, Any]:
    """Translate Spanish text to English or Moroccan Darija using cached $0 Pocket AI."""
    clean_text = str(text or "").strip()
    if not clean_text:
        return {"ok": False, "error": "Text cannot be empty"}
    clean_text = clean_text[:2000].strip()

    lang = _normalize_translate_lang(target_lang)
    if not lang:
        return {"ok": False, "error": f"Unsupported target_lang: {target_lang}"}

    cpath = cache_file if cache_file is not None else (DATA_DIR / "translation_cache.json")
    cache_key = hashlib.sha256(f"{lang}:{clean_text}".encode("utf-8")).hexdigest()

    with _TRANSLATE_LOCK:
        cache = _load_translation_cache(cpath)
        cached = cache.get(cache_key)
    if cached:
        return {
            "ok": True,
            "translation": cached,
            "target_lang": lang,
            "cached": True,
            "latency_ms": 0,
        }

    if lang == "en":
        prompt = (
            "Translate the following Spanish message into natural, concise English. "
            "Rules: Output ONLY the translated English sentence(s) as plain text. "
            "NO headings, NO explanations, NO bullet points, NO XML/HTML tags, NO quotes:\n\n"
            + clean_text
        )
    else:
        prompt = (
            "Translate the following Spanish message into natural, everyday Moroccan Darija "
            "(الدارجة المغربية in Arabic script). Keep brand names (Rootation, Amazon, Costco, Walmart) "
            "and URLs intact. Rules: Output ONLY the translated Darija sentence(s) as plain text. "
            "NO English commentary, NO transliteration, NO bullet points, NO XML/HTML tags, NO quotes:\n\n"
            + clean_text
        )

    ok, code, ms, data = http_json(
        "POST",
        f"{POCKET_AI_URL}/generate",
        {"prompt": prompt, "max_tokens": 512},
        timeout=35.0,
    )
    if not ok or not isinstance(data, dict) or data.get("ok") is False:
        err_detail = data.get("error") if isinstance(data, dict) else str(data)
        err_low = str(err_detail or "").lower()
        if code == 0 or any(tok in err_low for tok in ("refused", "offline", "timed out", "urlopen", "unreachable")):
            return {
                "ok": False,
                "error": "Pocket AI timed out or is offline on the phone — tap again in a second or check Block 2.",
            }
        return {
            "ok": False,
            "error": f"Pocket AI could not translate right now (HTTP {code}): {str(err_detail or 'error')[:120]}.",
        }

    out_text = str(data.get("text") or "").strip()
    # Strip Gemini Web rich-card XML widgets if ever emitted (e.g. <Elicitations>, <TextBox>, <Section>)
    out_text = re.sub(r"<Elicitations\b[\s\S]*?</Elicitations>", "", out_text, flags=re.IGNORECASE).strip()
    tb_match = re.search(r'<TextBox\b[^>]*\btext="([^"]+)"[^>]*/>', out_text, flags=re.IGNORECASE)
    if tb_match and "<Section" in out_text:
        out_text = tb_match.group(1).strip()
    else:
        out_text = re.sub(r"</?(?:Section|TextBox|Elicitation|Card)\b[^>]*>", "", out_text, flags=re.IGNORECASE).strip()
    if len(out_text) >= 2 and out_text[0] == out_text[-1] and out_text[0] in ('"', "'") and out_text[1:-1].count(out_text[0]) == 0:
        out_text = out_text[1:-1].strip()
    if not out_text:
        return {"ok": False, "error": "Pocket AI returned empty translation"}

    lat_ms = int(round(float(data.get("latency_ms") or ms or 0)))
    with _TRANSLATE_LOCK:
        cache = _load_translation_cache(cpath)
        cache.pop(cache_key, None)
        cache[cache_key] = out_text
        try:
            _save_translation_cache(cpath, cache)
        except Exception:
            pass

    return {
        "ok": True,
        "translation": out_text,
        "target_lang": lang,
        "cached": False,
        "latency_ms": lat_ms,
    }


def tcp_open(host: str, port: int, timeout: float = 0.8) -> tuple[bool, float]:
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, round((time.monotonic() - t0) * 1000, 1)
    except Exception:
        return False, round((time.monotonic() - t0) * 1000, 1)


def format_duration(seconds: float) -> str:
    sec = max(0, int(seconds))
    days, rem = divmod(sec, 86400)
    hrs, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hrs}h {mins:02d}m"
    if hrs > 0:
        return f"{hrs}h {mins:02d}m"
    return f"{mins}m"


def read_memory_info() -> dict[str, int]:
    if node_platform.IS_PC:
        m = node_platform.read_pc_ram()
        return {
            "total_mb": int(m.get("total_mb") or 0),
            "available_mb": int(m.get("avail_mb") or 0),
            "used_mb": int(m.get("used_mb") or 0),
            "swap_total_mb": 0,
            "swap_free_mb": 0,
        }
    info = {"total_mb": 0, "available_mb": 0, "used_mb": 0, "swap_total_mb": 0, "swap_free_mb": 0}
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        vals: dict[str, int] = {}
        try:
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^(\w+):\s+(\d+)\s+kB", line)
                if m:
                    vals[m.group(1)] = int(m.group(2)) // 1024
            info["total_mb"] = vals.get("MemTotal", 0)
            info["available_mb"] = vals.get("MemAvailable", vals.get("MemFree", 0))
            info["used_mb"] = max(0, info["total_mb"] - info["available_mb"])
            info["swap_total_mb"] = vals.get("SwapTotal", 0)
            info["swap_free_mb"] = vals.get("SwapFree", 0)
        except Exception:
            pass
    return info


def read_uptime_and_load() -> tuple[float, float]:
    up_sec = 0.0
    load_1m = 0.0
    try:
        up_p = Path("/proc/uptime")
        if up_p.exists():
            up_sec = float(up_p.read_text(encoding="utf-8").split()[0])
    except Exception:
        pass
    try:
        load_1m = round(os.getloadavg()[0], 2)
    except Exception:
        pass
    return up_sec, load_1m


def read_battery(force: bool = False) -> dict[str, Any]:
    now = time.time()
    if not force and _BATTERY_CACHE["data"] is not None and (now - _BATTERY_CACHE["ts"]) < 15.0:
        return dict(_BATTERY_CACHE["data"])

    data: dict[str, Any] = {
        "available": False,
        "percentage": None,
        "temperature": None,
        "voltage": None,
        "plugged": "UNKNOWN",
        "status": "UNKNOWN",
        "health": "UNKNOWN",
    }
    if node_platform.IS_PC:
        pc_b = node_platform.read_pc_battery()
        data = {
            "available": bool(pc_b.get("available")),
            "percentage": pc_b.get("percentage"),
            "temperature": pc_b.get("temperature"),
            "voltage": None,
            "plugged": str(pc_b.get("plugged") or "PLUGGED_AC"),
            "status": str(pc_b.get("status") or "AC_POWER"),
            "health": str(pc_b.get("health") or "GOOD"),
            "is_desktop_ac": bool(pc_b.get("is_desktop_ac", True)),
        }
    elif shutil.which("termux-battery-status"):
        try:
            proc = subprocess.run(
                ["termux-battery-status"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip().startswith("{"):
                raw = json.loads(proc.stdout)
                data = {
                    "available": True,
                    "percentage": raw.get("percentage"),
                    "temperature": round(float(raw.get("temperature", 0.0)), 1) if raw.get("temperature") is not None else None,
                    "voltage": raw.get("voltage"),
                    "plugged": str(raw.get("plugged") or "UNKNOWN"),
                    "status": str(raw.get("status") or "UNKNOWN"),
                    "health": str(raw.get("health") or "UNKNOWN"),
                }
        except Exception:
            pass

    _BATTERY_CACHE["ts"] = now
    _BATTERY_CACHE["data"] = data
    return dict(data)


def read_tailscale_ip(force: bool = False) -> str:
    now = time.time()
    if not force and _TAILSCALE_CACHE["ip"] and (now - _TAILSCALE_CACHE["ts"]) < 60.0:
        return _TAILSCALE_CACHE["ip"]
    ip = ""
    if node_platform.IS_PC:
        ip = node_platform.detect_tailscale_ip()
    elif TAILSCALE_BIN.exists() and TAILSCALE_SOCK.exists():
        try:
            # Must clear PATH to avoid Android seccomp SIGSYS on faccessat2 in Go binary
            proc = subprocess.run(
                [str(TAILSCALE_BIN), f"--socket={TAILSCALE_SOCK}", "ip", "-4"],
                env={"PATH": "/nonexistent"},
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0:
                ip = proc.stdout.strip().splitlines()[0].strip()
        except Exception:
            pass
    if ip:
        _TAILSCALE_CACHE["ts"] = now
        _TAILSCALE_CACHE["ip"] = ip
    return ip or _TAILSCALE_CACHE["ip"] or "127.0.0.1"


def inspect_boot_scripts() -> list[dict[str, Any]]:
    expected = [
        "start-jazolino.sh",
        "start-phone-station.sh",
        "start-pocket-cloud.sh",
        "start-rootation-sofia.sh",
        "start-node-control.sh",
    ]
    out: list[dict[str, Any]] = []
    seen = set()
    for idx, name in enumerate(expected, start=1):
        seen.add(name)
        p = TERMUX_BOOT_DIR / name
        exists = p.is_file()
        executable = exists and os.access(p, os.X_OK)
        size = p.stat().st_size if exists else 0
        state = "ok" if (exists and executable and size > 10) else ("warn" if exists else "fault")
        label = "Verified" if state == "ok" else ("Not executable" if exists else "Missing")
        out.append({
            "order": idx,
            "name": name,
            "description": BOOT_DESCRIPTIONS.get(name, "Startup script"),
            "exists": exists,
            "executable": executable,
            "size_bytes": size,
            "state": state,
            "label": label,
        })
    if TERMUX_BOOT_DIR.is_dir():
        for p in sorted(TERMUX_BOOT_DIR.iterdir()):
            if p.is_file() and p.name not in seen and not p.name.startswith("."):
                executable = os.access(p, os.X_OK)
                out.append({
                    "order": len(out) + 1,
                    "name": p.name,
                    "description": BOOT_DESCRIPTIONS.get(p.name, "Additional boot script"),
                    "exists": True,
                    "executable": executable,
                    "size_bytes": p.stat().st_size,
                    "state": "ok" if executable else "warn",
                    "label": "Verified" if executable else "Not executable",
                })
    return out


def probe_all_services() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    ps_ok, _, ps_ms, ps_data = http_json("GET", f"{PHONE_STATION_URL}/ping", timeout=3.0)
    ps_info = ps_data if (ps_ok and isinstance(ps_data, dict)) else {}

    mcp_ok, _, mcp_ms, mcp_data = http_json("GET", f"{MCP_GATEWAY_URL}/health", timeout=3.0)
    mcp_info = mcp_data if (mcp_ok and isinstance(mcp_data, dict)) else {}

    ai_ok, _, ai_ms, ai_data = http_json("GET", f"{POCKET_AI_URL}/health", timeout=3.0)
    ai_info = ai_data if (ai_ok and isinstance(ai_data, dict)) else {}

    mon_ok, mon_code, mon_ms, _ = http_json("GET", f"{MONITOR_URL}/", timeout=2.5)
    ts_ip = read_tailscale_ip()
    ts_ok = bool(ts_ip and ts_ip.startswith("100."))
    ssh_ok, _ = tcp_open("127.0.0.1", 8022)

    fg_pkg = str(ps_info.get("foreground_pkg") or "")
    a11y_ok = bool(ps_info.get("a11y_connected"))
    ws_ok = bool(ps_info.get("ws_connected"))
    dev_locked = bool(ps_info.get("device_locked"))
    screen_on = bool(ps_info.get("screen_interactive", True))
    systemui_brave = False
    if ps_ok and fg_pkg == "com.android.systemui" and not dev_locked and screen_on:
        now_s = time.monotonic()
        cache_ts = float(_SYSTEMUI_SNAP_CACHE.get("ts") or 0.0)
        if cache_ts > 0.0 and (now_s - cache_ts) < 15.0:
            snap_pkg = str(_SYSTEMUI_SNAP_CACHE.get("pkg") or "")
        else:
            snap_ok, _, _, snap_data = http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=2.5)
            snap_pkg = str(snap_data.get("package") or "") if (snap_ok and isinstance(snap_data, dict)) else ""
            _SYSTEMUI_SNAP_CACHE["ts"] = now_s
            _SYSTEMUI_SNAP_CACHE["pkg"] = snap_pkg
        if snap_pkg == BRAVE_PKG:
            fg_pkg = BRAVE_PKG
            systemui_brave = True
    brave_focused = (fg_pkg == BRAVE_PKG) and not dev_locked and screen_on

    if not ps_ok or not a11y_ok:
        ps_state, ps_label = "fault", ("Unreachable" if not ps_ok else "A11y Lost")
    elif not ws_ok:
        ps_state, ps_label = "warn", "WS Reconnecting"
    else:
        ps_state, ps_label = "ok", "Running"

    ps_up = format_duration((ps_info.get("uptime_ms") or 0) / 1000.0) if ps_info.get("uptime_ms") else "n/a"
    ps_pss = f"{ps_info.get('pss_mb')} MB" if ps_info.get("pss_mb") is not None else "n/a"

    if not ps_ok or not a11y_ok:
        brave_state, brave_label, brave_metric = "fault", "Unreachable", "Bridge down"
    elif dev_locked or not screen_on:
        brave_state, brave_label, brave_metric = "fault", "Screen Locked", "Unlock required"
    elif brave_focused:
        brave_state, brave_label, brave_metric = "ok", ("Running" if systemui_brave else "Focused"), f"{ps_ms} ms ping"
    else:
        short_pkg = fg_pkg.split(".")[-1] if fg_pkg else "unknown"
        brave_state, brave_label, brave_metric = "warn", "Background", f"Front: {short_pkg}"

    ai_creds = bool(ai_ok and (ai_info.get("cookies_ready") or ai_info.get("api_key_ready")))
    ai_bridge_ready = bool(ai_info.get("ready", True))
    ai_bridge_degraded = bool(ai_info.get("degraded", False))
    ai_consec_fails = int(ai_info.get("consecutive_failures") or 0)
    if not ai_ok:
        ai_state, ai_label = "fault", "Stopped"
    elif not ai_creds:
        ai_state, ai_label = "warn", "No cookies"
    elif not ai_bridge_ready:
        # Process IS alive & reachable; report 'warn' so Watchdog doesn't kill/thrash on upstream 1155 rate limits
        ai_state, ai_label = "warn", f"Cooling ({ai_consec_fails} errs)"
    elif ai_bridge_degraded:
        ai_state, ai_label = "warn", f"Degraded ({ai_consec_fails} errs)"
    else:
        ai_state, ai_label = "ok", "Ready ($0)"
    ai_up = format_duration(ai_info.get("uptime_sec", 0)) if ai_info.get("uptime_sec") else "n/a"

    mcp_phones = len(mcp_info.get("connected_phones") or [])
    mcp_state = "ok" if (mcp_ok and mcp_phones > 0) else ("warn" if mcp_ok else "fault")
    mcp_label = "Running" if mcp_state == "ok" else ("Waiting WS" if mcp_ok else "Stopped")

    services = [
        {
            "id": "phone_station",
            "name": "Phone Station APK",
            "role": "Accessibility DOM + Brave control",
            "endpoint": "127.0.0.1:19827",
            "state": ps_state,
            "label": ps_label,
            "metric": f"{ps_pss} · {ps_up}",
            "latency_ms": ps_ms,
            "restartable": False,
        },
        {
            "id": "mcp_gateway",
            "name": "Phone Station MCP Gateway",
            "role": "Tailscale Funnel HTTPS bridge",
            "endpoint": ":19829 /health",
            "state": mcp_state,
            "label": mcp_label,
            "metric": f"{mcp_phones} phone · {mcp_ms} ms",
            "latency_ms": mcp_ms,
            "restartable": True,
        },
        {
            "id": "pocket_ai",
            "name": "Pocket Station AI Bridge",
            "role": "Local $0 Gemini cookies engine",
            "endpoint": "127.0.0.1:19830",
            "state": ai_state,
            "label": ai_label,
            "metric": f"{ai_info.get('model', 'gemini')} · {ai_up}",
            "latency_ms": ai_ms,
            "restartable": True,
        },
        {
            "id": "monitor",
            "name": "Legacy Monitor (:8787)",
            "role": "Retired — consolidated into :19840",
            "endpoint": "127.0.0.1:8787",
            "state": "warn" if (mon_ok and mon_code == 200) else "ok",
            "label": "Legacy Active" if (mon_ok and mon_code == 200) else "Retired (in :19840)",
            "metric": f"HTTP {mon_code} ({mon_ms} ms)" if (mon_ok and mon_code == 200) else "Consolidated cleanly",
            "latency_ms": mon_ms if (mon_ok and mon_code == 200) else 0.0,
            "restartable": False,
        },
        {
            "id": "tailscale",
            "name": "Tailscale Mesh & SSH",
            "role": "Direct private phone access",
            "endpoint": ts_ip,
            "state": "ok" if (ts_ok and ssh_ok) else ("warn" if ts_ok else "fault"),
            "label": "Connected" if (ts_ok and ssh_ok) else ("SSH off" if ts_ok else "Offline"),
            "metric": f"SSH {'OK' if ssh_ok else 'OFF'} · :8022",
            "latency_ms": 0.0,
            "restartable": False,
        },
        {
            "id": "brave",
            "name": "Android Brave Browser",
            "role": f"Meta Business Suite ({NODE_PAGE_NAME})",
            "endpoint": BRAVE_PKG,
            "state": brave_state,
            "label": brave_label,
            "metric": brave_metric,
            "latency_ms": ps_ms,
            "restartable": True,
        },
    ]

    meta = {
        "ps_ok": ps_ok,
        "ps_ms": ps_ms,
        "ps_info": ps_info,
        "mcp_ok": mcp_ok,
        "ai_ok": ai_ok,
        "mon_ok": mon_ok,
        "ts_ok": ts_ok,
        "ts_ip": ts_ip,
        "ssh_ok": ssh_ok,
        "brave_focused": brave_focused,
        "fg_pkg": fg_pkg,
        "a11y_ok": a11y_ok,
        "ws_ok": ws_ok,
        "dev_locked": dev_locked,
        "screen_on": screen_on,
    }
    return services, meta


def build_humanized_summary(
    battery: dict[str, Any],
    ram: dict[str, int],
    uptime_sec: float,
    services: list[dict[str, Any]],
    boot_scripts: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    pct = battery.get("percentage")
    temp = battery.get("temperature")
    plugged = str(battery.get("plugged") or "UNKNOWN")
    is_plugged = "PLUGGED" in plugged.upper()
    is_hot = (temp is not None and temp >= 40.0)
    is_warm = (temp is not None and temp >= 36.0)
    low_batt = (pct is not None and not is_plugged and pct <= 35)
    temp_str = f" ({temp}°C)" if temp is not None else ""
    pct_str = f"{pct}%" if pct is not None else "unknown%"

    # 1. Power card
    if not battery.get("available"):
        power_card = {
            "chip": "Unavailable",
            "level": "warn",
            "headline": "Battery sensor did not answer right now.",
            "detail": "Install Termux:API or check power permissions if this stays blank.",
        }
    elif is_hot or low_batt:
        power_card = {
            "chip": "Check charger" if low_batt else "Running hot",
            "level": "fault",
            "headline": f"Battery is at {pct_str}{temp_str} and needs attention.",
            "detail": "Plug the USB-C charger back in and keep the phone on a cool flat surface.",
        }
    elif not is_plugged:
        power_card = {
            "chip": "On battery",
            "level": "warn",
            "headline": f"Charger is unplugged — running on {pct_str} battery{temp_str}.",
            "detail": "Reconnect power so the phone never shuts down overnight.",
        }
    else:
        cap_note = "capped safely at 85%" if (pct is not None and 83 <= pct <= 87 and battery.get("status") == "NOT_CHARGING") else f"at {pct_str}"
        power_card = {
            "chip": "Warm" if is_warm else "Safe",
            "level": "warn" if is_warm else "ok",
            "headline": f"Plugged into power, {'warm' if is_warm else 'cool'}{temp_str}, and {cap_note}.",
            "detail": "Built for 24/7 desk operation — Samsung Battery Protect prevents overcharging." if battery.get("status") == "NOT_CHARGING" else "Steady AC power connected and healthy.",
        }

    # 2. Brave & screen card
    if not meta["ps_ok"] or not meta["a11y_ok"]:
        brave_card = {
            "chip": "Bridge down",
            "level": "fault",
            "headline": "Phone Station cannot read the screen right now.",
            "detail": "Open Accessibility settings on the phone or tap Auto-Heal to check the bridge.",
        }
    elif meta["dev_locked"] or not meta["screen_on"]:
        brave_card = {
            "chip": "Screen locked",
            "level": "fault",
            "headline": "The phone screen is locked or asleep.",
            "detail": "Automation stays paused fail-closed while the screen is locked. Tap Wake & Focus Brave or unlock the screen.",
        }
    elif not meta["brave_focused"]:
        fg = meta["fg_pkg"] or "another screen"
        brave_card = {
            "chip": "Needs focus",
            "level": "warn",
            "headline": "Screen is awake, but Brave slipped to the background.",
            "detail": f"Another screen ({fg.split('.')[-1]}) is currently in front. One tap brings Brave back to {NODE_PAGE_NAME}.",
        }
    else:
        brave_card = {
            "chip": "Live & ready",
            "level": "ok",
            "headline": f"Brave is open on screen and Phone Station responds in {meta['ps_ms']} ms.",
            "detail": f"Ready to read {NODE_PAGE_NAME} messages and actions cleanly with zero login popups.",
        }

    # 3. Independence card
    boot_ok = sum(1 for b in boot_scripts if b["state"] == "ok")
    boot_tot = len(boot_scripts)
    bg_down = [s["name"] for s in services if s["id"] in ("mcp_gateway", "pocket_ai", "monitor") and s["state"] == "fault"]
    if bg_down:
        indep_card = {
            "chip": "Service stopped",
            "level": "fault",
            "headline": f"{len(bg_down)} background engine(s) stopped: {', '.join(bg_down)}.",
            "detail": "Tap Auto-Heal to bring stopped services back up on the phone immediately.",
        }
    elif not meta["ts_ok"]:
        indep_card = {
            "chip": "Local only",
            "level": "warn",
            "headline": "Phone services are running, but Tailscale remote link looks offline.",
            "detail": "The phone still works locally, but check Tailscale before closing your Mac.",
        }
    else:
        indep_card = {
            "chip": "100% Independent",
            "level": "ok",
            "headline": "All phone engines are online and running without your Mac.",
            "detail": f"{boot_ok}/{boot_tot} auto-boot scripts verified — recovers automatically after any reboot.",
        }

    # 4. Speed & breathing room card
    avail = ram["available_mb"]
    if avail and avail < 650:
        speed_card = {
            "chip": "Tight memory",
            "level": "warn",
            "headline": f"Memory is getting tight ({avail:,} MB free).",
            "detail": "Closing unused apps on the phone will keep Brave fast and responsive.",
        }
    else:
        speed_card = {
            "chip": "Smooth",
            "level": "ok",
            "headline": f"Plenty of breathing room ({avail:,} MB free RAM).",
            "detail": "Zero heavy Linux browser running — native Brave and Phone Station stay light and snappy.",
        }

    # Overall verdict & Quick Fix CTA
    levels = [power_card["level"], brave_card["level"], indep_card["level"], speed_card["level"]]
    if "fault" in levels:
        overall_level = "fault"
        badge = "Needs attention"
        if not meta["ps_ok"] or not meta["a11y_ok"] or bg_down:
            verdict = "One of the core phone engines needs a quick recovery."
            explain = "Automation stays safely paused until all engines are green. Tap Auto-Heal below to fix it automatically."
            cta, cta_action = "Run Auto-Heal now", "auto_heal"
        elif meta["dev_locked"] or not meta["screen_on"]:
            verdict = "Your phone screen went to sleep or locked."
            explain = "Brave can't run while the screen is locked. Tap below to wake the phone and bring Brave back."
            cta, cta_action = "Wake & focus Brave", "focus_brave"
        else:
            verdict = "Check the phone charger or temperature."
            explain = power_card["headline"] + " " + power_card["detail"]
            cta, cta_action = "Run health check", "refresh"
    elif "warn" in levels:
        overall_level = "warn"
        if not meta["brave_focused"]:
            badge = "One quick tap needed"
            verdict = f"Your {NODE_NAME} is healthy, but Brave slipped to the background."
            explain = f"Power, cooling, internet, and background engines are all fine. Brave just isn't on screen right now."
            cta, cta_action = "Bring Brave back to screen", "focus_brave"
        else:
            badge = "Minor notice"
            verdict = f"Your {NODE_NAME} is running fine with one minor warning."
            explain = "Check the highlighted card below — everything else is operating normally."
            cta, cta_action = "Run Auto-Heal", "auto_heal"
    else:
        overall_level = "ok"
        badge = "Everything looks great"
        verdict = f"Your {NODE_NAME} is running 24/7 on its own — Brave is live and ready."
        explain = f"Battery is safe, all engines are healthy, and {NODE_PAGE_NAME} is ready on screen. Nothing needs your attention."
        cta, cta_action = "", ""

    return {
        "level": overall_level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cta": cta,
        "cta_action": cta_action,
        "cards": {
            "power": power_card,
            "brave": brave_card,
            "independence": indep_card,
            "speed": speed_card,
        },
        "footer": f"Up {format_duration(uptime_sec)} · Zero Mac dependency · Updated {time.strftime('%H:%M:%S')}",
    }


def collect_runtime_snapshot(force: bool = False, force_sensors: bool = False) -> dict[str, Any]:
    bypass = bool(force or force_sensors)
    if not bypass:
        now_m = time.monotonic()
        with _RUNTIME_CACHE_LOCK:
            cached = _RUNTIME_CACHE.get("data")
            if cached is not None and (now_m - float(_RUNTIME_CACHE.get("ts") or 0.0)) < RUNTIME_CACHE_TTL_SEC:
                return dict(cached)

    battery = read_battery(force=bypass)
    ram = read_memory_info()
    uptime_sec, load_1m = read_uptime_and_load()
    services, meta = probe_all_services()
    boot_scripts = inspect_boot_scripts()
    guards = load_guards()
    humanized = build_humanized_summary(battery, ram, uptime_sec, services, boot_scripts, meta)

    ps_info = meta["ps_info"]
    snap = {
        "ok": True,
        "version": APP_VERSION,
        "timestamp": time.time(),
        "node": {
            "id": str(ps_info.get("device_id") or ("pc-node" if node_platform.IS_PC else "SM-G781B-RFCR708JM5A")),
            "name": NODE_NAME,
            "device_type": node_platform.DEVICE_TYPE,
            "os_label": node_platform.os_summary(),
            "is_pc": node_platform.IS_PC,
            "page_name": NODE_PAGE_NAME,
            "asset_id": NODE_ASSET_ID,
            "tailscale_ip": meta["ts_ip"],
            "uptime_sec": uptime_sec,
            "uptime_human": format_duration(uptime_sec),
            "load_1m": load_1m,
            "closer_paused": CLOSER_PAUSE_FILE.exists(),
        },
        "hardware": {
            "battery": battery,
            "ram": ram,
            "storage": node_platform.read_pc_storage(),
        },
        "phone_station": {
            "reachable": meta["ps_ok"],
            "latency_ms": meta["ps_ms"],
            "version": str(ps_info.get("version") or "unknown"),
            "a11y_connected": meta["a11y_ok"],
            "ws_connected": meta["ws_ok"],
            "ws_reconnects": int(ps_info.get("ws_reconnects") or 0),
            "foreground_pkg": meta["fg_pkg"],
            "brave_focused": meta["brave_focused"],
            "device_locked": meta["dev_locked"],
            "screen_interactive": meta["screen_on"],
            "pss_mb": ps_info.get("pss_mb"),
            "uptime_human": format_duration((ps_info.get("uptime_ms") or 0) / 1000.0) if ps_info.get("uptime_ms") else "n/a",
        },
        "services": services,
        "boot_scripts": boot_scripts,
        "guards": guards,
        "watchdog": {
            "last_tick_ts": _WATCHDOG_STATE["last_tick_ts"],
            "recoveries": _WATCHDOG_STATE["recoveries"],
            "last_recovery": _WATCHDOG_STATE["last_recovery"],
        },
        "humanized": humanized,
        "events": read_events(50),
    }
    with _RUNTIME_CACHE_LOCK:
        _RUNTIME_CACHE["ts"] = time.monotonic()
        _RUNTIME_CACHE["data"] = snap
    return dict(snap)


DEFAULT_ALERTS_CONFIG: dict[str, Any] = {
    "enabled": False,
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "webhook_url": "",
    "alert_on_locked": True,
    "alert_on_thermal": True,
    "alert_on_failed_reel": True,
    "alert_on_sale": True,
}


def _redact_token(text: str, token: str) -> str:
    s = str(text or "")
    tok = str(token or "").strip()
    if tok:
        s = s.replace(tok, "***REDACTED***")
    s = re.sub(r"bot[0-9A-Za-z:_-]{12,}", "bot***REDACTED***", s)
    return s


def load_alerts_config(alerts_file: Path | None = None) -> dict[str, Any]:
    p = alerts_file or ALERTS_FILE
    cfg = dict(DEFAULT_ALERTS_CONFIG)
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict):
                cfg.update(raw)
    except Exception:
        pass
    cfg["enabled"] = bool(cfg.get("enabled", False))
    cfg["telegram_bot_token"] = str(cfg.get("telegram_bot_token") or "").strip()
    cfg["telegram_chat_id"] = str(cfg.get("telegram_chat_id") or "").strip()
    cfg["webhook_url"] = str(cfg.get("webhook_url") or "").strip()
    for k in ("alert_on_locked", "alert_on_thermal", "alert_on_failed_reel", "alert_on_sale"):
        cfg[k] = bool(cfg.get(k, True))
    return cfg


def save_alerts_config(updates: dict[str, Any], alerts_file: Path | None = None) -> dict[str, Any]:
    p = alerts_file or ALERTS_FILE
    cfg = load_alerts_config(p)
    if isinstance(updates, dict):
        if "enabled" in updates:
            cfg["enabled"] = bool(updates["enabled"])
        if "telegram_bot_token" in updates and updates["telegram_bot_token"] is not None:
            tok = str(updates["telegram_bot_token"]).strip()
            if not tok.startswith("***"):
                cfg["telegram_bot_token"] = tok[:200]
        if "telegram_chat_id" in updates and updates["telegram_chat_id"] is not None:
            cfg["telegram_chat_id"] = str(updates["telegram_chat_id"]).strip()[:80]
        if "webhook_url" in updates and updates["webhook_url"] is not None:
            wurl = str(updates["webhook_url"]).strip()[:400]
            if not wurl or wurl.startswith(("http://", "https://")):
                cfg["webhook_url"] = wurl
        for k in ("alert_on_locked", "alert_on_thermal", "alert_on_failed_reel", "alert_on_sale"):
            if k in updates:
                cfg[k] = bool(updates[k])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    return cfg


def _public_alerts_config(cfg: dict[str, Any]) -> dict[str, Any]:
    out = dict(cfg)
    tok = str(out.get("telegram_bot_token") or "")
    out["has_telegram_token"] = bool(tok)
    out["telegram_bot_token_masked"] = (f"...{tok[-4:]}" if len(tok) >= 6 else ("***" if tok else ""))
    return out


def send_test_alert(message: str = "", alerts_file: Path | None = None) -> dict[str, Any]:
    """Send a test alert via Telegram Bot API and/or generic JSON webhook without leaking tokens."""
    cfg = load_alerts_config(alerts_file)
    msg = str(message or "").strip() or f"Station Node Control {APP_VERSION} test alert ({NODE_NAME})"
    tok = str(cfg.get("telegram_bot_token") or "").strip()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()
    webhook_url = str(cfg.get("webhook_url") or "").strip()

    if not (tok and chat_id) and not webhook_url:
        return {
            "ok": False,
            "error": "Configure a Telegram Bot Token + Chat ID or Webhook URL first.",
            "deliveries": [],
        }

    deliveries: list[dict[str, Any]] = []
    any_ok = False

    if tok and chat_id:
        tg_url = f"https://api.telegram.org/bot{tok}/sendMessage"
        ok, code, ms, data = http_json(
            "POST",
            tg_url,
            {"chat_id": chat_id, "text": msg},
            timeout=10.0,
        )
        tg_ok = bool(ok and isinstance(data, dict) and data.get("ok") is not False)
        if tg_ok:
            any_ok = True
        deliveries.append({
            "channel": "telegram",
            "ok": tg_ok,
            "status": code,
            "latency_ms": ms,
            "error": "" if tg_ok else _redact_token(str(data), tok)[:180],
        })

    if webhook_url:
        if not webhook_url.startswith(("http://", "https://")):
            deliveries.append({
                "channel": "webhook",
                "ok": False,
                "status": 0,
                "latency_ms": 0,
                "error": "Webhook URL must start with http:// or https://",
            })
        else:
            ok, code, ms, data = http_json(
                "POST",
                webhook_url,
                {
                    "text": msg,
                    "source": "station-node-control",
                    "version": APP_VERSION,
                    "node": NODE_NAME,
                    "ts": time.time(),
                },
                timeout=10.0,
            )
            if ok:
                any_ok = True
            deliveries.append({
                "channel": "webhook",
                "ok": bool(ok),
                "status": code,
                "latency_ms": ms,
                "error": "" if ok else _redact_token(str(data), tok)[:180],
            })

    return {
        "ok": any_ok,
        "deliveries": deliveries,
        "error": "" if any_ok else (deliveries[0]["error"] if deliveries else "Alert delivery failed"),
    }


def _sleep_wake_in_sec(now_ts: float | None = None) -> int:
    ts = time.time() if now_ts is None else float(now_ts)
    try:
        tz = ZoneInfo("America/New_York") if ZoneInfo is not None else timezone(timedelta(hours=-5))
    except Exception:
        tz = timezone(timedelta(hours=-5))
    dt = datetime.fromtimestamp(ts, tz=tz)
    if not (1 <= dt.hour < 7):
        return 0
    wake_dt = dt.replace(hour=7, minute=0, second=0, microsecond=0)
    return max(0, int((wake_dt - dt).total_seconds()))


def _fallback_calendar_7d() -> dict[str, Any]:
    items = block7_publisher.load_schedule()
    now = time.time()
    horizon = now + 7 * 86400.0
    scheduled = sorted(
        [
            it for it in items
            if isinstance(it, dict) and it.get("status") == "scheduled"
        ],
        key=lambda x: float(x.get("scheduled_ts") or 0.0),
    )
    upcoming = [it for it in scheduled if float(it.get("scheduled_ts") or 0.0) <= horizon]
    failed = [it for it in items if isinstance(it, dict) and it.get("status") == "failed"]
    return {
        "ok": True,
        "up_next": scheduled[0] if scheduled else None,
        "scheduled": upcoming,
        "failed": failed,
        "total_scheduled": len(scheduled),
        "total_failed": len(failed),
    }


def build_today_morning_brief() -> dict[str, Any]:
    """Aggregate Today Morning Brief: Money, Attention Queue, Up Next, Pages Pulse, Overnight Summary."""
    now = time.time()
    runtime = collect_runtime_snapshot(False)
    try:
        b8 = block8_insights.collect_block8_status()
    except Exception:
        b8 = {}
    try:
        b10 = block10_safety.collect_block10_status(runtime)
    except Exception:
        b10 = {}

    funnel = b8.get("funnel") if isinstance(b8.get("funnel"), dict) else {}
    history = b8.get("history") if isinstance(b8.get("history"), list) else []
    per_account = b8.get("per_account") if isinstance(b8.get("per_account"), list) else []
    acc_by_pk = {str(a.get("page_key") or "").lower(): a for a in per_account if isinstance(a, dict)}

    sales_usd = round(float(funnel.get("sales_usd") or 0.0), 2)
    orders = int(funnel.get("orders") or 0)
    lt_clicks = int(funnel.get("linktwin_clicks") or 0)
    lens_clicks = int(funnel.get("lens_clicks") or 0)
    clicks = lens_clicks if lens_clicks > 0 else lt_clicks
    atc = int(funnel.get("atc") or 0)
    views = int(funnel.get("views") or 0)
    aov_usd = round(float(funnel.get("aov_usd") or (sales_usd / orders if orders > 0 else 0.0)), 2)
    rpm_usd = round(float(funnel.get("rpm_usd") or (sales_usd / (views / 1000.0) if views > 0 else 0.0)), 2)

    trend_points = [
        {
            "ts": h.get("ts"),
            "time": h.get("time"),
            "views": int(h.get("meta_views") or 0),
            "clicks": int(h.get("lt_clicks") or 0),
            "atc": int(h.get("lens_atc") or 0),
            "orders": int(h.get("lens_orders") or 0),
            "sales_usd": round(float(h.get("lens_sales_usd") or 0.0), 2),
        }
        for h in reversed(history)
        if isinstance(h, dict)
    ]

    unit_econ_fn = getattr(block9_strategist, "compute_unit_economics", None)
    if callable(unit_econ_fn):
        try:
            unit_economics = unit_econ_fn(funnel=funnel)
        except Exception:
            unit_economics = {}
    else:
        epc_usd = round(sales_usd / clicks, 2) if clicks > 0 else 0.0
        unit_economics = {
            "aov_usd": aov_usd,
            "rpm_usd": rpm_usd,
            "epc_usd": epc_usd,
            "click_to_atc_pct": funnel.get("click_to_atc_pct"),
            "atc_to_order_pct": funnel.get("atc_to_order_pct"),
        }

    money = {
        "sales_usd": sales_usd,
        "orders": orders,
        "clicks": clicks,
        "linktwin_clicks": lt_clicks,
        "lens_clicks": lens_clicks,
        "atc": atc,
        "views": views,
        "aov_usd": aov_usd,
        "rpm_usd": rpm_usd,
        "trend_points": trend_points,
        "unit_economics": unit_economics,
    }

    # Engagement overview & per-account inbox counts
    ov = _safe_engagement_overview(page_key="all", channel="all", queue="all", limit=60)
    ov_counts = ov.get("counts") if isinstance(ov.get("counts"), dict) else {}
    ov_per_acc = ov.get("per_account") if isinstance(ov.get("per_account"), list) else []
    eng_by_pk = {str(r.get("page_key") or "").lower(): r for r in ov_per_acc if isinstance(r, dict)}
    locked_total = int(ov_counts.get("locked") or 0)

    # Schedule & Calendar 7d
    cal_fn = getattr(block7_publisher, "get_calendar_7d", None)
    if callable(cal_fn):
        try:
            cal = cal_fn()
        except Exception:
            cal = _fallback_calendar_7d()
    else:
        cal = _fallback_calendar_7d()

    schedule_items = block7_publisher.load_schedule()
    failed_reels = [
        it for it in schedule_items
        if isinstance(it, dict) and str(it.get("status") or "").lower() == "failed"
    ]

    # Attention queue
    attention_queue: list[dict[str, Any]] = []
    if locked_total > 0:
        first_locked_pk = next(
            (str(r.get("page_key") or "") for r in ov_per_acc if int(r.get("locked_review_count") or 0) > 0),
            "all",
        )
        attention_queue.append({
            "id": "inbox_locked_review",
            "severity": "warn",
            "title": f"{locked_total} Needs Review item(s) in Inbox",
            "detail": "Unconfirmed sends locked fail-closed until you mark sent, unlock, or ignore.",
            "target_block": "engagement",
            "target_tab": "locked",
            "target_page": first_locked_pk,
        })

    if failed_reels:
        first_fail_pk = str(failed_reels[0].get("page_key") or "")
        attention_queue.append({
            "id": "block7_failed_reels",
            "severity": "fault",
            "title": f"{len(failed_reels)} Failed Reel upload(s)",
            "detail": str(failed_reels[0].get("error") or failed_reels[0].get("filename") or "Check Block 7 queue"),
            "target_block": "block7",
            "target_tab": "schedule",
            "target_page": first_fail_pk,
        })

    storage_free_gb = b10.get("storage_free_gb")
    if storage_free_gb is None:
        storage_free_gb = ((runtime.get("hardware") or {}).get("storage") or {}).get("free_gb")
    if storage_free_gb is not None and float(storage_free_gb) < 15.0:
        attention_queue.append({
            "id": "low_storage",
            "severity": "warn",
            "title": f"Low storage headroom ({float(storage_free_gb):.1f} GB free)",
            "detail": "Below 15.0 GB auto-prune threshold — prune stale clips in Block 10.",
            "target_block": "block10",
            "target_tab": "storage",
            "target_page": "",
        })

    score_info = b10.get("score") if isinstance(b10.get("score"), dict) else {}
    safety_score = int(score_info.get("score") if score_info.get("score") is not None else 100)
    if safety_score < 100:
        for idx, note in enumerate(score_info.get("notes") or []):
            attention_queue.append({
                "id": f"safety_note_{idx}",
                "severity": str(score_info.get("level") or "warn"),
                "title": f"Safety Score {safety_score}/100",
                "detail": str(note),
                "target_block": "block10",
                "target_tab": "safety",
                "target_page": "",
            })

    # Up next + circadian sleep window
    is_sleeping = False
    try:
        is_sleeping = bool(block3_closer.is_us_sleep_window(now))
    except Exception:
        is_sleeping = False
    wake_in_sec = _sleep_wake_in_sec(now) if is_sleeping else 0
    up_next = {
        "item": cal.get("up_next") if isinstance(cal, dict) else None,
        "scheduled_count": int(cal.get("total_scheduled") or 0) if isinstance(cal, dict) else 0,
        "is_sleeping": is_sleeping,
        "wake_in_sec": wake_in_sec,
        "sleep_window_label": "US Night Sleep (01:00–07:00 EST)" if is_sleeping else "Active US Window",
    }

    # Pages pulse
    all_pages = pages_registry.load_pages()
    active_pages = [pg for pg in all_pages if pg.get("enabled")] or all_pages[:1]
    ready_reels = block6_factory.list_ready_reels()
    ready_by_pk: dict[str, int] = {}
    for r in ready_reels:
        r_pk = str(r.get("page_key") or pages_registry.infer_page_key_from_filename(str(r.get("name") or ""))).lower()
        ready_by_pk[r_pk] = ready_by_pk.get(r_pk, 0) + 1

    try:
        b7_rates = block7_publisher.get_publish_rates()
        b7_by_page = b7_rates.get("by_page") or {}
    except Exception:
        b7_by_page = {}

    pages_pulse: list[dict[str, Any]] = []
    for pg in active_pages:
        pk = str(pg.get("page_key") or "").strip().lower()
        acc = acc_by_pk.get(pk) or {}
        eng = eng_by_pk.get(pk) or {}
        b7p = b7_by_page.get(pk) or {}
        p_views = int(acc.get("views") or 0)
        p_clicks = int(acc.get("lens_clicks") or acc.get("linktwin_clicks") or 0)
        waiting_inbox = int(eng.get("waiting_dm") or 0) + int(eng.get("waiting_comment") or 0)
        locked_inbox = int(eng.get("locked_review_count") or 0)
        eff = pages_registry.get_effective_page_limits(pk, views_total=p_views, now_ts=now)
        pages_pulse.append({
            "page_key": pk,
            "page_name": str(pg.get("page_name") or pk),
            "views": p_views,
            "clicks": p_clicks,
            "waiting_inbox": waiting_inbox,
            "locked_inbox": locked_inbox,
            "ready_reels": int(ready_by_pk.get(pk, 0)),
            "published_24h": int(b7p.get("day_count") or 0),
            "daily_cap": int(eff.get("daily_reel_cap") or pg.get("daily_reel_cap") or 2),
            "mode": str(pg.get("mode") or "exploit"),
            "dm_paused": bool(pg.get("dm_paused", False)),
            "comments_paused": bool(pg.get("comments_paused", False)),
        })

    # Overnight summary (last 12h from block12_chronicle + runtime health)
    cutoff_12h = now - 12 * 3600.0
    try:
        recent_ev = [
            e for e in block12_chronicle.query_events(window="24h", limit=200)
            if float(e.get("ts") or e.get("created_at") or 0.0) >= cutoff_12h
        ]
    except Exception:
        recent_ev = []
    actions_12h = sum(int(e.get("occurrences") or 1) for e in recent_ev if e.get("category") == "action")
    heals_12h = sum(int(e.get("occurrences") or 1) for e in recent_ev if e.get("category") == "heal")
    errors_12h = sum(1 for e in recent_ev if e.get("severity") in ("warn", "error", "critical") and not e.get("resolved"))
    svcs = runtime.get("services") if isinstance(runtime.get("services"), list) else []
    down_svcs = [str(s.get("name") or s.get("id")) for s in svcs if s.get("state") == "fault"]

    overnight_summary = {
        "window_hours": 12,
        "events_12h": len(recent_ev),
        "actions_12h": actions_12h,
        "heals_12h": heals_12h,
        "errors_12h": errors_12h,
        "highlights": [str(e.get("title") or e.get("summary") or "") for e in recent_ev[:5]],
        "runtime": {
            "battery": (runtime.get("hardware") or {}).get("battery") or {},
            "storage": (runtime.get("hardware") or {}).get("storage") or {},
            "services_ok": sum(1 for s in svcs if s.get("state") == "ok"),
            "services_total": len(svcs),
            "services_down": down_svcs,
            "level": ((runtime.get("humanized") or {}).get("level") or "ok"),
        },
    }

    return {
        "ok": True,
        "timestamp": now,
        "money": money,
        "attention_queue": attention_queue,
        "up_next": up_next,
        "pages_pulse": pages_pulse,
        "overnight_summary": overnight_summary,
    }


def build_daily_summary_export(fmt: str = "whatsapp") -> dict[str, Any]:
    """Build crisp WhatsApp text or CSV export of today's fleet KPIs and per-page breakdown."""
    brief = build_today_morning_brief()
    m = brief["money"]
    pulses = brief["pages_pulse"]
    ov = brief["overnight_summary"]
    att = brief["attention_queue"]

    if (fmt or "whatsapp").strip().lower() == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "page_key", "page_name", "mode", "views", "clicks",
            "waiting_inbox", "locked_inbox", "ready_reels",
            "published_24h", "daily_cap", "dm_paused", "comments_paused",
        ])
        for p in pulses:
            writer.writerow([
                p["page_key"], p["page_name"], p["mode"], p["views"], p["clicks"],
                p["waiting_inbox"], p["locked_inbox"], p["ready_reels"],
                p["published_24h"], p["daily_cap"], p["dm_paused"], p["comments_paused"],
            ])
        writer.writerow([
            "FLEET_TOTAL", "All Active Pages", "-", m["views"], m["clicks"],
            sum(p["waiting_inbox"] for p in pulses), sum(p["locked_inbox"] for p in pulses),
            sum(p["ready_reels"] for p in pulses), sum(p["published_24h"] for p in pulses),
            sum(p["daily_cap"] for p in pulses), "-", "-",
        ])
        return {"ok": True, "format": "csv", "csv": buf.getvalue()}

    date_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(brief["timestamp"]))
    lines = [
        f"*Station Daily Brief* ({date_str})",
        f"Sales: ${m['sales_usd']:,.2f} ({m['orders']} orders) | Views: {m['views']:,} | Clicks: {m['clicks']:,} | ATC: {m['atc']}",
        f"AOV: ${m['aov_usd']:.2f} | RPM: ${m['rpm_usd']:.2f}",
        "",
        "*Pages Pulse:*",
    ]
    for p in pulses:
        flags = []
        if p["dm_paused"]:
            flags.append("DM paused")
        if p["comments_paused"]:
            flags.append("Comments paused")
        flag_s = f" [{', '.join(flags)}]" if flags else ""
        lines.append(
            f"- {p['page_name']}: {p['views']:,} views, {p['clicks']} clicks, "
            f"{p['published_24h']}/{p['daily_cap']} reels, {p['waiting_inbox']} waiting / {p['locked_inbox']} review{flag_s}"
        )
    lines.append("")
    lines.append(
        f"Overnight (12h): {ov['actions_12h']} actions, {ov['heals_12h']} heals, {ov['errors_12h']} open warnings | Attention items: {len(att)}"
    )
    return {"ok": True, "format": "whatsapp", "text": "\n".join(lines)}


def _resolve_block6_video_path(fname: str, folder: str = "auto") -> Path | None:
    """Safely resolve an MP4 path across ready/archive/generated/downloads/assets folders."""
    fld = (folder or "auto").strip().lower()
    if fld != "auto":
        hit = block6_factory.resolve_safe_media_path(fname, fld)
        if hit is not None:
            return hit
        if fld == "archive":
            arch_dir = getattr(block6_factory, "ARCHIVE_DIR", None)
            clean = Path(fname or "").name
            if isinstance(arch_dir, Path) and clean and clean == fname:
                try:
                    cand = (arch_dir / clean).resolve()
                    cand.relative_to(arch_dir.resolve())
                    if cand.is_file():
                        return cand
                except (OSError, ValueError):
                    pass
        return None

    for candidate_folder in ("ready", "archive", "generated", "downloads", "assets"):
        hit = _resolve_block6_video_path(fname, candidate_folder)
        if hit is not None:
            return hit
    return None


def action_focus_brave() -> dict[str, Any]:
    _WATCHDOG_STATE["flow_grace_until"] = 0.0
    ok, code, ms, data = http_json(
        "POST",
        f"{PHONE_STATION_URL}/act",
        {"action": "open_app", "package": BRAVE_PKG},
        timeout=5.0,
    )
    time.sleep(0.9)
    ps_ok, _, _, ps_data = http_json("GET", f"{PHONE_STATION_URL}/ping", timeout=3.0)
    fg = (ps_data or {}).get("foreground_pkg") if (ps_ok and isinstance(ps_data, dict)) else ""
    focused = (fg == BRAVE_PKG)
    if focused:
        append_event("ok", f"Focused Android Brave ({ms} ms) — foreground verified")
    else:
        append_event("warn", f"Sent focus Brave ({code}), current foreground is '{fg or 'unknown'}'")
    return {"ok": ok and focused, "focused": focused, "foreground_pkg": fg, "latency_ms": ms, "raw": data}


def action_open_inbox() -> dict[str, Any]:
    _WATCHDOG_STATE["flow_grace_until"] = 0.0
    url = f"https://business.facebook.com/latest/inbox/all?asset_id={NODE_ASSET_ID}"
    ok, _, ms, data = http_json(
        "POST",
        f"{PHONE_STATION_URL}/act",
        {"action": "open_app", "package": BRAVE_PKG, "url": url},
        timeout=10.0,
    )
    act_ok = bool(ok and isinstance(data, dict) and data.get("ok"))
    append_event("ok" if act_ok else "warn", f"Opened {NODE_PAGE_NAME} Inbox in Brave ({ms} ms)")
    return {"ok": act_ok, "url": url, "latency_ms": ms}


def action_snapshot_preview() -> dict[str, Any]:
    ok, _, ms, data = http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=6.0)
    if not ok or not isinstance(data, dict):
        append_event("fault", f"Snapshot preview failed ({ms} ms)")
        return {"ok": False, "error": str(data), "latency_ms": ms}
    url_bar = ""
    for el in data.get("elements") or []:
        if el.get("resource_id") == "url_bar":
            url_bar = str(el.get("label") or "")
            break
    asset_match = NODE_ASSET_ID[:12] in url_bar
    summary = {
        "ok": True,
        "package": data.get("package"),
        "latency_ms": data.get("latency_ms", ms),
        "elements_count": len(data.get("elements") or []),
        "url_bar": url_bar,
        "asset_verified": asset_match,
    }
    append_event(
        "ok" if (data.get("package") == BRAVE_PKG) else "warn",
        f"Snapshot preview: pkg={summary['package']} ({summary['elements_count']} elems, {summary['latency_ms']} ms)",
    )
    return summary


def action_restart_service(service_id: str) -> dict[str, Any]:
    home = Path.home()
    if service_id == "brave":
        return action_focus_brave()

    cmds: dict[str, list[str]] = {
        "mcp_gateway": [
            "bash",
            "-lc",
            f"pkill -f '[p]hone-station/server.mjs' 2>/dev/null || true; sleep 0.5; "
            f"nohup node {home}/phone-station/server.mjs >> {home}/phone-station/gateway.log 2>&1 </dev/null &",
        ],
        "pocket_ai": [
            "bash",
            "-lc",
            f"pkill -f '[p]ocket_station_bridge.mjs' 2>/dev/null || true; sleep 0.5; "
            f"set -a; [ -f {home}/rootation/.env.node3 ] && . {home}/rootation/.env.node3; set +a; "
            f"export POCKET_STATION_PORT=19830; "
            f"nohup node --max-http-header-size=131072 {home}/rootation/scripts/pocket_station_bridge.mjs >> {home}/rootation-sofia/logs/pocket_ai.log 2>&1 </dev/null &",
        ],
        "monitor": [
            "bash",
            "-lc",
            f"pkill -f '[r]ootation/monitor/server.py' 2>/dev/null || true; sleep 0.5; "
            f"nohup python3 {home}/rootation/monitor/server.py >> {home}/rootation-sofia/logs/monitor.log 2>&1 </dev/null &",
        ],
    }

    if service_id not in cmds:
        msg = f"'{service_id}' is managed by Android/Tailscale directly (no unsafe kill allowed)"
        append_event("warn", msg)
        return {"ok": False, "error": msg}

    try:
        subprocess.run(cmds[service_id], timeout=6, check=False)
        time.sleep(1.5)
        append_event("ok", f"Restarted service '{service_id}' cleanly")
        return {"ok": True, "service": service_id}
    except Exception as e:
        append_event("fault", f"Restart failed for '{service_id}': {e}")
        return {"ok": False, "error": str(e)}


def action_auto_heal() -> dict[str, Any]:
    actions_taken: list[str] = []
    if shutil.which("termux-wake-lock"):
        subprocess.run(["termux-wake-lock"], timeout=3, check=False)
        actions_taken.append("wake-lock acquired")

    services, meta = probe_all_services()
    for svc in services:
        if svc["restartable"] and svc["id"] != "brave" and svc["state"] == "fault":
            action_restart_service(svc["id"])
            actions_taken.append(f"restarted {svc['id']}")

    if meta["ps_ok"] and meta["a11y_ok"] and not meta["brave_focused"]:
        res = action_focus_brave()
        actions_taken.append("focused Brave" if res.get("focused") else "attempted Brave focus")

    summary = ", ".join(actions_taken) if actions_taken else "all services already healthy"
    append_event("ok", f"Auto-Heal finished: {summary}")
    return {"ok": True, "actions": actions_taken, "summary": summary}


def action_restart_stack() -> dict[str, Any]:
    results = {}
    for sid in ("mcp_gateway", "pocket_ai"):
        results[sid] = action_restart_service(sid)
    append_event("ok", "Restarted Termux daemon stack (MCP Gateway, Pocket AI)")
    return {"ok": True, "results": results}


def apply_wake_lock(enabled: bool) -> None:
    node_platform.set_wake_lock(enabled)


_WEBHOOK_TELEMETRY_LOCK = threading.Lock()
_WEBHOOK_TELEMETRY: dict[str, Any] = {
    "webhook_401_count": 0,
    "webhook_401_streak": 0,
    "webhook_401_timestamps": [],
    "last_401_path": "",
    "last_401_error": "",
    "last_401_ts": 0.0,
    "webhook_ok_count": 0,
    "last_webhook_ok_ts": 0.0,
    "last_webhook_ok_path": "",
}


def record_webhook_auth_failure(
    path: str,
    auth_code: int,
    auth_msg: str,
    *,
    now_ts: float | None = None,
    emit_alerts: bool = True,
) -> dict[str, Any]:
    """Track Phase 2 webhook 401/403 auth failures and escalate to P0 qa_alerts on streak >= 2 or missing secret."""
    now = float(now_ts if now_ts is not None else time.time())
    with _WEBHOOK_TELEMETRY_LOCK:
        _WEBHOOK_TELEMETRY["webhook_401_count"] += 1
        _WEBHOOK_TELEMETRY["webhook_401_streak"] += 1
        ts_list = [t for t in _WEBHOOK_TELEMETRY["webhook_401_timestamps"] if (now - t) <= 900.0]
        ts_list.append(now)
        _WEBHOOK_TELEMETRY["webhook_401_timestamps"] = ts_list[-50:]
        _WEBHOOK_TELEMETRY["last_401_path"] = str(path)
        _WEBHOOK_TELEMETRY["last_401_error"] = str(auth_msg)[:200]
        _WEBHOOK_TELEMETRY["last_401_ts"] = now
    snap = get_webhook_telemetry(now_ts=now)

    if emit_alerts and (snap["webhook_401_streak"] >= 2 or "missing x-webhook-secret" in str(auth_msg).lower()):
        try:
            qa_alerts.emit_alert(
                tier="P0",
                dedup_key=f"webhook_401:{path}",
                title=f"Phase 2 Webhook {auth_code} Rejected ({path})",
                body=f"Auth failure #{snap['webhook_401_count']} (streak={snap['webhook_401_streak']}): {auth_msg}",
                page_key="sofia",
                now_ts=now,
            )
        except Exception:
            pass
    return snap


def record_webhook_success(path: str, *, now_ts: float | None = None) -> dict[str, Any]:
    now = float(now_ts if now_ts is not None else time.time())
    with _WEBHOOK_TELEMETRY_LOCK:
        _WEBHOOK_TELEMETRY["webhook_401_streak"] = 0
        _WEBHOOK_TELEMETRY["webhook_ok_count"] += 1
        _WEBHOOK_TELEMETRY["last_webhook_ok_ts"] = now
        _WEBHOOK_TELEMETRY["last_webhook_ok_path"] = str(path)
    return get_webhook_telemetry(now_ts=now)


def get_webhook_telemetry(*, now_ts: float | None = None) -> dict[str, Any]:
    now = float(now_ts if now_ts is not None else time.time())
    with _WEBHOOK_TELEMETRY_LOCK:
        recent = [t for t in _WEBHOOK_TELEMETRY["webhook_401_timestamps"] if (now - t) <= 900.0]
        return {
            "webhook_401_count": int(_WEBHOOK_TELEMETRY["webhook_401_count"]),
            "webhook_401_streak": int(_WEBHOOK_TELEMETRY["webhook_401_streak"]),
            "webhook_401_recent_15m": len(recent),
            "last_401_path": _WEBHOOK_TELEMETRY["last_401_path"],
            "last_401_error": _WEBHOOK_TELEMETRY["last_401_error"],
            "last_401_ts": float(_WEBHOOK_TELEMETRY["last_401_ts"]),
            "webhook_ok_count": int(_WEBHOOK_TELEMETRY["webhook_ok_count"]),
            "last_webhook_ok_ts": float(_WEBHOOK_TELEMETRY["last_webhook_ok_ts"]),
            "last_webhook_ok_path": _WEBHOOK_TELEMETRY["last_webhook_ok_path"],
        }


def reset_webhook_telemetry() -> None:
    with _WEBHOOK_TELEMETRY_LOCK:
        _WEBHOOK_TELEMETRY.update({
            "webhook_401_count": 0,
            "webhook_401_streak": 0,
            "webhook_401_timestamps": [],
            "last_401_path": "",
            "last_401_error": "",
            "last_401_ts": 0.0,
            "webhook_ok_count": 0,
            "last_webhook_ok_ts": 0.0,
            "last_webhook_ok_path": "",
        })


def _probe_lens_connection_status() -> bool | None:
    try:
        ls_path = DATA_DIR / "last_sync.json"
        if not ls_path.is_file():
            return None
        raw = json.loads(ls_path.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(raw, dict):
            return None
        if raw.get("fb_connected") is False or raw.get("lens_connected") is False:
            return False
        err = str(raw.get("error") or raw.get("warning") or "").lower()
        if "lost its connection" in err or "stopped updating" in err:
            return False
        return True
    except Exception:
        return None


def watchdog_loop() -> None:
    """24/7 on-phone self-healing loop (runs every 30s with zero Mac dependency)."""
    time.sleep(5.0)
    tick_count = 0
    while True:
        try:
            tick_count += 1
            guards = load_guards()
            _WATCHDOG_STATE["last_tick_ts"] = time.time()
            services, meta = probe_all_services()

            # Zero-noise Flight Recorder state-delta observer (records only real transitions)
            try:
                batt_obs = read_battery(force=False)
                block12_chronicle.observe_state_deltas(services=services, meta=meta, battery=batt_obs)
                if tick_count % 10 == 1:
                    block12_chronicle.sync_economic_and_delivery_deltas()
                if tick_count % 2 == 1:
                    qa_alerts.evaluate_watchdog_alerts(
                        hw_gates=collect_hw_gates(force=False),
                        node_label=NODE_NAME,
                    )
                    qa_alerts.evaluate_silent_failure_alerts(
                        webhook_telemetry=get_webhook_telemetry(),
                        lens_sync={"lens_connected": _probe_lens_connection_status()},
                        node_label=NODE_NAME,
                    )
            except Exception:
                pass

            # 1. Auto-refocus Brave ONLY when phone drifted to idle/launcher/systemui (never hijack active Chrome/Flow or media picker!)
            fg_pkg = meta["fg_pkg"] or ""
            in_flow_grace = (
                (time.time() < _WATCHDOG_STATE.get("flow_grace_until", 0.0))
                or block3_closer.is_brave_lock_held()
                or block2_ai.get_flow_job().get("running")
                or block7_publisher._PUB_JOB.get("running")
                or (fg_pkg in ("com.android.chrome", "com.google.android.photopicker", "com.google.android.documentsui", "android"))
            )
            if guards.get("auto_refocus_brave") and not in_flow_grace and meta["ps_ok"] and meta["a11y_ok"] and not meta["dev_locked"] and meta["screen_on"]:
                if not meta["brave_focused"]:
                    if _WATCHDOG_STATE["brave_bg_since"] == 0.0:
                        _WATCHDOG_STATE["brave_bg_since"] = time.time()
                    elif (time.time() - _WATCHDOG_STATE["brave_bg_since"]) >= 60.0:
                        if block3_closer._BRAVE_LOCK.acquire(blocking=False):
                            try:
                                res = action_focus_brave()
                            finally:
                                block3_closer._BRAVE_LOCK.release()
                            if res.get("focused"):
                                _WATCHDOG_STATE["recoveries"] += 1
                                _WATCHDOG_STATE["last_recovery"] = f"Refocused Brave at {time.strftime('%H:%M:%S')}"
                            _WATCHDOG_STATE["brave_bg_since"] = 0.0
                else:
                    _WATCHDOG_STATE["brave_bg_since"] = 0.0
            else:
                _WATCHDOG_STATE["brave_bg_since"] = 0.0

            # 2. Auto-restart crashed Termux services after 2 consecutive failures
            if guards.get("auto_restart_services"):
                streaks = _WATCHDOG_STATE["service_fail_streaks"]
                for svc in services:
                    sid = svc["id"]
                    if not svc["restartable"] or sid in ("brave", "monitor"):
                        continue
                    if svc["state"] == "fault":
                        streaks[sid] = streaks.get(sid, 0) + 1
                        if streaks[sid] >= 2:
                            action_restart_service(sid)
                            _WATCHDOG_STATE["recoveries"] += 1
                            _WATCHDOG_STATE["last_recovery"] = f"Restarted {sid} at {time.strftime('%H:%M:%S')}"
                            streaks[sid] = 0
                    else:
                        streaks[sid] = 0

            # 3. Thermal / power safety guard
            if guards.get("thermal_power_guard"):
                batt = read_battery(force=False)
                temp = batt.get("temperature")
                pct = batt.get("percentage")
                unplugged = "PLUGGED" not in str(batt.get("plugged") or "").upper()
                if temp is not None and float(temp) >= 41.0:
                    if not _WATCHDOG_STATE.get("thermal_tripped"):
                        _WATCHDOG_STATE["thermal_tripped"] = True
                        try:
                            block10_safety.emergency_stop_all(
                                reason=f"Thermal guard tripped ({temp}°C >= 41°C)",
                                on_event=append_event,
                            )
                        except Exception:
                            pass
                elif temp is not None and float(temp) <= 38.5 and _WATCHDOG_STATE.get("thermal_tripped"):
                    _WATCHDOG_STATE["thermal_tripped"] = False

                if (temp is not None and temp >= 41.0) or (unplugged and pct is not None and pct <= 25):
                    try:
                        CLOSER_PAUSE_FILE.parent.mkdir(parents=True, exist_ok=True)
                        CLOSER_PAUSE_FILE.touch(exist_ok=True)
                    except Exception:
                        pass
                    if unplugged and pct is not None and pct <= 25:
                        append_event("fault", f"Thermal/power safety pause active (battery={pct}%, temp={temp}°C)")

            # 4. Automated storage auto-prune every 6 hours
            if (time.time() - float(_WATCHDOG_STATE.get("last_storage_prune_ts") or 0.0)) >= 6 * 3600:
                _WATCHDOG_STATE["last_storage_prune_ts"] = time.time()
                try:
                    pr = block6_factory.prune_storage_hygiene(force=False)
                    if int(pr.get("deleted_count") or 0) > 0:
                        append_event(
                            "ok",
                            f"Auto-prune freed {pr.get('freed_mb', 0)} MB ({pr['deleted_count']} stale files; {pr.get('free_gb_after', '?')} GB free)",
                        )
                except Exception:
                    pass

            # 5. Automated Periodic Safety + Context-Aware Visual QA Audit (every 30 minutes, 90s boot warmup)
            auto_qa_interval = float(os.environ.get("AUTO_VISUAL_QA_INTERVAL_SEC", "1800") or 1800)
            last_qa_ts = float(_WATCHDOG_STATE.get("last_auto_qa_audit_ts") or 0.0)
            if last_qa_ts == 0.0:
                # Warmup 90s after boot so first automatic audit fires cleanly without slowing startup
                _WATCHDOG_STATE["last_auto_qa_audit_ts"] = time.time() - max(0.0, auto_qa_interval - 90.0)
            elif (time.time() - last_qa_ts) >= auto_qa_interval:
                _WATCHDOG_STATE["last_auto_qa_audit_ts"] = time.time()
                try:
                    # Never disrupt an active DM/Comment/Reel send — skip live screenshot if Brave is busy, still audit stored evidence!
                    brave_is_busy = block3_closer.is_brave_lock_held()
                    audit_res = block10_safety.run_full_safety_audit(
                        include_visual_qa=True,
                        capture_live_qa=(not brave_is_busy),
                        on_event=append_event,
                        auto_halt_on_meta_wall=True,
                    )
                    vqa = audit_res.get("visual_qa") or {}
                    verdict = str(vqa.get("verdict") or ("PASS" if audit_res.get("ok") else "WARN"))
                    vqa_score = int(vqa.get("score") or 0)
                    vqa_n = int(vqa.get("audited_captures") or 0)
                    top_find = (vqa.get("findings") or [{}])[0].get("detail", "") if vqa.get("findings") else ""
                    if audit_res.get("auto_halted_meta_wall"):
                        append_event(
                            "fault",
                            f"EMERGENCY AUTO-HALT (Meta Wall): Visual QA paused ALL 5 loops — {top_find}",
                        )
                    elif verdict == "CRITICAL":
                        append_event(
                            "fault",
                            f"CRITICAL Auto Visual QA ({vqa_score}/100 · {audit_res.get('passed')}/{audit_res.get('total')} checks): {top_find}",
                        )
                    elif verdict == "WARN" or not audit_res.get("ok"):
                        append_event(
                            "warn",
                            f"Auto Safety+Visual QA WARN ({vqa_score}/100 · {audit_res.get('passed')}/{audit_res.get('total')} checks): {top_find or 'check Block 10'}",
                        )
                    else:
                        append_event(
                            "ok",
                            f"Auto Safety+Visual QA PASS ({vqa_score}/100 · {vqa_n} captures · {audit_res.get('passed')}/{audit_res.get('total')} checks)",
                        )
                except Exception as qa_exc:
                    append_event("warn", f"Auto Visual QA tick error: {str(qa_exc)[:120]}")
        except Exception as e:
            append_event("warn", f"Watchdog tick error: {str(e)[:120]}")
        time.sleep(30.0)


class NodeControlHandler(BaseHTTPRequestHandler):
    server_version = f"StationNodeControl/{APP_VERSION}"

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _norm_path(self) -> tuple[str, str]:
        parsed = urlparse(self.path)
        p = parsed.path or "/"
        if p == "/node-control":
            p = "/"
        elif p.startswith("/node-control/"):
            p = p[len("/node-control"):]
        return p, parsed.query or ""

    def _is_loopback_direct(self) -> bool:
        if os.environ.get("NODE_CONTROL_TRUST_LOOPBACK", "0") != "1":
            return False
        # Proxied Funnel requests carry X-Forwarded-For or Tailscale headers -> NOT direct loopback
        if self.headers.get("X-Forwarded-For") or self.headers.get("Tailscale-User-Login"):
            return False
        ip = self.client_address[0] if self.client_address else ""
        return ip in ("127.0.0.1", "::1")

    def _get_auth_principal(self) -> dict[str, Any] | None:
        if os.environ.get("NODE_CONTROL_NO_AUTH") == "1" or self._is_loopback_direct():
            return {"id": "owner", "name": "Studio Owner", "role": "owner", "assigned_pages": ["*"], "token_ver": 1}
        cfg = ensure_auth_config()
        cookie_hdr = self.headers.get("Cookie") or ""
        if cookie_hdr:
            c = SimpleCookie()
            try:
                c.load(cookie_hdr)
                if SESSION_COOKIE in c:
                    pr = qa_rbac.verify_principal_token(
                        c[SESSION_COOKIE].value, hmac_secret_hex=cfg["hmac_secret"]
                    )
                    if pr is not None:
                        return pr
            except Exception:
                pass
        auth_hdr = self.headers.get("Authorization") or ""
        if auth_hdr.startswith("Bearer "):
            return qa_rbac.authenticate_operator_passphrase(
                auth_hdr[7:], owner_verify_fn=verify_passphrase
            )
        return None

    def _is_authenticated(self) -> bool:
        return self._get_auth_principal() is not None

    def _client_ip(self) -> str:
        peer = self.client_address[0] if self.client_address else "unknown"
        if peer in ("127.0.0.1", "::1"):
            xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if xff:
                return xff
        return peer

    def _client_key(self) -> str:
        return self._client_ip()

    def _send_json(self, status: int, payload: Any, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path) -> None:
        if not path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return
        mime, _ = mimetypes.guess_type(str(path))
        ctype = mime or "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript", "application/json")):
            ctype += "; charset=utf-8"
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self, max_bytes: int = 65536) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0 or length > max_bytes:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _require_auth(
        self,
        *,
        allowed_roles: tuple[str, ...] = ("owner",),
        page_key: str = "",
    ) -> dict[str, Any] | None:
        pr = self._get_auth_principal()
        if pr is None:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "auth_required": True, "error": "Sign in required"})
            return None
        role = str(pr.get("role") or "")
        if role not in allowed_roles:
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"ok": False, "forbidden": True, "error": f"Role '{role}' is not permitted for this endpoint (requires {', '.join(allowed_roles)})"},
            )
            return None
        if page_key and not qa_rbac.principal_can_access_page(pr, page_key):
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"ok": False, "forbidden": True, "error": f"Page '{page_key}' is outside your assigned QA scope"},
            )
            return None
        return pr

    def _require_client_workspace(self, query: str, body: dict[str, Any] | None = None) -> dict[str, Any] | None:
        b = body if isinstance(body, dict) else {}
        slug = _query_param(query, "slug", "") or str(b.get("slug") or "rootation")
        token = (
            (self.headers.get("X-Client-Token") or "").strip()
            or _query_param(query, "token", "")
            or str(b.get("token") or "")
        )
        ws = block14_client_portal.verify_client_token(slug, token)
        if ws is None:
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"ok": False, "client_auth_required": True, "error": "Invalid or missing client access token"},
            )
            return None
        return ws

    def do_GET(self) -> None:
        path, query = self._norm_path()

        if path in ("/", "/index.html"):
            self._send_file(STATIC_DIR / "index.html")
            return
        if path in ("/client", "/client/") or re.fullmatch(r"/client/[a-z0-9_-]{2,40}/?", path):
            self._send_file(STATIC_DIR / "client" / "index.html")
            return
        if path in ("/qa", "/qa/") or re.fullmatch(r"/qa/[a-z0-9_-]{2,40}/?", path):
            self._send_file(STATIC_DIR / "qa" / "index.html")
            return
        if path in ("/reels", "/reels/") or re.fullmatch(r"/reels/[a-z0-9_-]{2,40}/?", path):
            self._send_file(STATIC_DIR / "reels" / "index.html")
            return
        if path == "/favicon.ico":
            svg = (
                b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
                b'<rect width="32" height="32" rx="8" fill="#0B1120"/>'
                b'<circle cx="16" cy="16" r="9" fill="none" stroke="#22D3EE" stroke-width="3"/>'
                b'<circle cx="16" cy="16" r="3.5" fill="#22D3EE"/>'
                b'</svg>'
            )
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(svg)))
            self.end_headers()
            self.wfile.write(svg)
            return
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            static_root = STATIC_DIR.resolve()
            target = (STATIC_DIR / rel).resolve()
            try:
                allowed = target.is_relative_to(static_root)
            except AttributeError:
                allowed = (target == static_root) or (static_root in target.parents)
            if allowed:
                self._send_file(target)
                return
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden"})
            return
        if path == "/api/v1/webhooks/meta":
            ok_ch, code_ch, body_ch = block16_official_api.verify_meta_webhook_challenge(query)
            raw_ch = str(body_ch).encode("utf-8")
            self.send_response(code_ch)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw_ch)))
            self.end_headers()
            self.wfile.write(raw_ch)
            return
        if path in ("/onboard", "/onboard/"):
            tok = _query_param(query, "t", "")
            if not phone_onboard.verify_onboard_token(tok):
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Invalid or missing onboard token"})
                return
            host_hdr = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "jazolino-pocket.taile2f93c.ts.net").strip()
            proto = (self.headers.get("X-Forwarded-Proto") or ("https" if ".ts.net" in host_hdr else "http")).strip()
            pfx = "/node-control" if ".ts.net" in host_hdr else ""
            html_bytes = phone_onboard.render_onboard_html(f"{proto}://{host_hdr}{pfx}", tok).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html_bytes)
            return
        if path == "/onboard/bootstrap.sh":
            tok = _query_param(query, "t", "")
            if not phone_onboard.verify_onboard_token(tok):
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Invalid or missing onboard token"})
                return
            sh_bytes = phone_onboard.render_bootstrap_sh().encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/x-shellscript; charset=utf-8")
            self.send_header("Content-Length", str(len(sh_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(sh_bytes)
            return
        if path == "/onboard/phone-station-v13.apk":
            tok = _query_param(query, "t", "")
            if not phone_onboard.verify_onboard_token(tok):
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Invalid or missing onboard token"})
                return
            apk_p = phone_onboard.resolve_onboard_apk()
            if apk_p is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "v13 APK not staged on this node"})
                return
            apk_bytes = apk_p.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Disposition", 'attachment; filename="phone-station-v13.apk"')
            self.send_header("Content-Length", str(len(apk_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(apk_bytes)
            return
        if path in ("/api/v1/health", "/health"):
            hw = collect_hw_gates()
            wt = get_webhook_telemetry()
            lens_ok = _probe_lens_connection_status()
            degraded = bool(hw.get("degraded_reasons")) or (wt.get("webhook_401_streak", 0) >= 2) or (lens_ok is False)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "status": "degraded" if degraded else "ok",
                    "service": "station-node-control",
                    "version": APP_VERSION,
                    "device_type": node_platform.DEVICE_TYPE,
                    "os_label": node_platform.os_summary(),
                    "blocks": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
                    "db_path": str(block3_closer.STATE_DB),
                    "lens_connected": lens_ok,
                    "webhook_401_count": wt["webhook_401_count"],
                    "webhook_401_streak": wt["webhook_401_streak"],
                    "last_webhook_ok_ts": wt["last_webhook_ok_ts"],
                    "webhook_telemetry": wt,
                    "hw_gates": hw,
                },
            )
            return
        if path == "/api/v1/client/bootstrap":
            ws = self._require_client_workspace(query)
            if ws is None:
                return
            self._send_json(HTTPStatus.OK, block14_client_portal.collect_client_bootstrap(ws))
            return
        if path == "/api/v1/client/inspiration":
            ws = self._require_client_workspace(query)
            if ws is None:
                return
            self._send_json(
                HTTPStatus.OK,
                block14_client_portal.load_inspiration_feed(
                    ws,
                    category=_query_param(query, "category", "all"),
                    lang=_query_param(query, "lang", "all"),
                    query=_query_param(query, "q", ""),
                    saved_only=_query_param(query, "saved_only", "").lower() in ("1", "true", "yes"),
                ),
            )
            return
        if path == "/api/v1/client/notes":
            ws = self._require_client_workspace(query)
            if ws is None:
                return
            self._send_json(HTTPStatus.OK, {"ok": True, "notes": block14_client_portal.load_notes(ws["slug"])})
            return
        if path == "/api/v1/client/peer-snapshot":
            ws = self._require_client_workspace(query)
            if ws is None:
                return
            self._send_json(HTTPStatus.OK, block14_client_portal.collect_local_client_snapshot())
            return
        if path == "/api/v1/block14/status":
            if not self._require_auth():
                return
            host = (self.headers.get("Host") or "").strip()
            proto = (self.headers.get("X-Forwarded-Proto") or "http").strip()
            prefix = "/node-control" if self.path.startswith("/node-control") else ""
            base_url = f"{proto}://{host}{prefix}" if host else ""
            self._send_json(HTTPStatus.OK, block14_client_portal.collect_operator_portal_summary(base_url=base_url))
            return
        if path == "/api/v1/auth/status":
            pr = self._get_auth_principal()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "authenticated": pr is not None,
                    "principal": (
                        {
                            "id": pr["id"],
                            "name": pr["name"],
                            "role": pr["role"],
                            "assigned_pages": pr["assigned_pages"],
                        }
                        if pr is not None
                        else None
                    ),
                },
            )
            return
        if path == "/api/v1/runtime":
            if not self._require_auth():
                return
            force = "force=1" in query or "force=true" in query
            self._send_json(HTTPStatus.OK, collect_runtime_snapshot(force=force))
            return
        if path == "/api/v1/block2/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block2_ai.collect_block2_status())
            return
        if path == "/api/v1/block2/flow-projects":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block2_ai.collect_flow_projects_overview())
            return
        if path == "/api/v1/block3/status":
            if not self._require_auth():
                return
            pk = _query_param(query, "page_key", "")
            self._send_json(HTTPStatus.OK, _call_with_optional_page_key(block3_closer.collect_block3_status, pk))
            return
        if path == "/api/v1/block3/profiles":
            if not self._require_auth():
                return
            persona_f = _query_param(query, "persona", "")
            self._send_json(HTTPStatus.OK, {"ok": True, "profiles": buyer_memory.list_buyer_profiles(limit=50, persona_filter=persona_f)})
            return
        if path == "/api/v1/block3/funnel":
            if not self._require_auth():
                return
            pk = _query_param(query, "page_key", "all")
            self._send_json(HTTPStatus.OK, {"ok": True, "funnel": buyer_memory.build_sales_funnel_summary(page_key=pk)})
            return
        if path == "/api/v1/block3/nudges":
            if not self._require_auth():
                return
            pk = (_query_param(query, "page_key", "all") or "all").strip().lower()
            nudges = buyer_memory.list_nudge_candidates(page_key=pk)
            nudge_aid = pages_registry.get_page(pk).get("asset_id") if pk not in ("", "all") else None
            rates = block3_closer.get_rate_stats(
                "direct_dm_nudge",
                asset_id=nudge_aid,
                all_pages=(pk in ("", "all")),
            )
            cfg = block3_closer.load_auto_config()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "page_key": pk,
                    "auto_nudge_enabled": bool(cfg.get("auto_nudge_enabled", False)),
                    "rates": {k: v for k, v in rates.items() if k != "recent_buyers_24h"},
                    "candidates": nudges.get("candidates", []),
                    "stats": nudges.get("stats", {}),
                },
            )
            return
        if path == "/api/v1/block3/cockpit":
            if not self._require_auth():
                return
            pk = (_query_param(query, "page_key", "all") or "all").strip().lower()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "cockpit": block3_closer.build_cockpit_attribution(pk),
                    "breakers": pipeline_guardrails.get_breakers_status(),
                    "nudges": buyer_memory.list_nudge_candidates(page_key=pk),
                },
            )
            return
        if path == "/api/v1/block4/status":
            if not self._require_auth():
                return
            pk = _query_param(query, "page_key", "")
            self._send_json(HTTPStatus.OK, _call_with_optional_page_key(block4_comments.collect_block4_status, pk))
            return
        if path == "/api/v1/block5/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block5_links.collect_block5_status())
            return
        if path == "/api/v1/block6/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block6_factory.collect_block6_status())
            return
        if path == "/api/v1/block6/cloner-status":
            if not self._require_auth():
                return
            fn = getattr(lipsync_cloner, "get_cloner_job", None) if lipsync_cloner is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "running": False, "state": "unavailable", "error": "lipsync_cloner unavailable"})
                return
            self._send_json(HTTPStatus.OK, fn())
            return
        if path == "/api/v1/block7/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block7_publisher.collect_block7_status())
            return
        if path == "/api/v1/block8/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block8_insights.collect_block8_status())
            return
        if path == "/api/v1/block8/attribution":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block8_insights.build_hook_revenue_attribution())
            return
        if path == "/api/v1/qa/audit":
            if not self._require_auth():
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "last_audit": qa_screenshots.load_last_visual_qa_audit(),
                    "evidence": qa_screenshots.list_qa_evidence(limit=10),
                },
            )
            return
        if path == "/api/v1/qa/evidence":
            if not self._require_auth():
                return
            lim = int(_query_param(query, "limit", "20") or 20)
            ch = _query_param(query, "channel", "")
            pk = _query_param(query, "page_key", "")
            out_f = _query_param(query, "outcome", "")
            act = _query_param(query, "actor", "")
            self._send_json(
                HTTPStatus.OK,
                qa_screenshots.list_qa_evidence(limit=lim, channel=ch, page_key=pk, outcome=out_f, actor_query=act),
            )
            return
        if path == "/api/v1/qa/dashboard":
            pr = self._require_auth(allowed_roles=("owner", "qa_manager"))
            if not pr:
                return
            inc_peers = _query_param(query, "peers", "1").lower() not in ("0", "false", "no")
            ws_slug = _query_param(query, "slug", "rootation") or "rootation"
            dash = block15_account_qa.collect_fleet_qa_dashboard(
                hw_gates=collect_hw_gates(),
                include_peers=inc_peers,
                workspace_slug=ws_slug,
            )
            scoped = qa_rbac.filter_dashboard_for_principal(dash, pr)
            scoped["audit_chain"] = qa_rbac.verify_audit_chain()
            scoped["alerts"] = qa_alerts.get_alerts_status(assigned_pages=pr.get("assigned_pages"))
            scoped["closed_loop"] = qa_closed_loop.collect_closed_loop_status(assigned_pages=pr.get("assigned_pages"))
            self._send_json(HTTPStatus.OK, scoped)
            return
        if path == "/api/v1/rbac/operators":
            pr = self._require_auth(allowed_roles=("owner",))
            if not pr:
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "operators": qa_rbac.list_operators(),
                    "audit_chain": qa_rbac.verify_audit_chain(),
                    "recent_audit": qa_rbac.load_audit_entries(limit=40, principal=pr),
                },
            )
            return
        if path == "/api/v1/qa/audit-chain":
            pr = self._require_auth(allowed_roles=("owner", "qa_manager"))
            if not pr:
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "chain": qa_rbac.verify_audit_chain(),
                    "entries": qa_rbac.load_audit_entries(limit=50, principal=pr),
                },
            )
            return
        if path == "/api/v1/qa/alerts/status":
            pr = self._require_auth(allowed_roles=("owner", "qa_manager"))
            if not pr:
                return
            self._send_json(HTTPStatus.OK, qa_alerts.get_alerts_status(assigned_pages=pr.get("assigned_pages")))
            return
        if path == "/api/v1/qa/closed-loop/status":
            pr = self._require_auth(allowed_roles=("owner", "qa_manager"))
            if not pr:
                return
            self._send_json(HTTPStatus.OK, qa_closed_loop.collect_closed_loop_status(assigned_pages=pr.get("assigned_pages")))
            return
        if path == "/api/v1/qa/peer-snapshot":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not (peer_ok or self._is_authenticated()):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "QA peer or operator auth required"})
                return
            self._send_json(
                HTTPStatus.OK,
                block15_account_qa.collect_local_qa_snapshot(hw_gates=collect_hw_gates()),
            )
            return
        if path == "/api/v1/qa/peer-media":
            if not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            ep = _query_param(query, "endpoint", "")
            mp = _query_param(query, "path", "")
            fetched = block15_account_qa.fetch_peer_media_bytes(ep, mp)
            if not fetched:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            raw_bytes, ctype = fetched
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw_bytes)))
            self.send_header("Cache-Control", "private, max-age=1800")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw_bytes)
            return
        if path.startswith("/api/v1/qa/packet/"):
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not (peer_ok or self._is_authenticated()):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Sign in required"})
                return
            fname = path.split("/api/v1/qa/packet/", 1)[1]
            asset_path = block6_factory.resolve_qa_packet_asset(fname)
            if not asset_path:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            raw = asset_path.read_bytes()
            ctype = "audio/mpeg" if asset_path.suffix.lower() == ".mp3" else "image/jpeg"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path.startswith("/api/v1/qa/evidence/"):
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not (peer_ok or self._is_authenticated()):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Sign in required"})
                return
            fname = path.split("/api/v1/qa/evidence/", 1)[1]
            img_path = qa_screenshots.resolve_qa_image_path(fname)
            if not img_path:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            raw = img_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/v1/block9/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block9_strategist.collect_block9_status())
            return
        if path == "/api/v1/block10/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block10_safety.collect_block10_status(collect_runtime_snapshot(False)))
            return
        if path == "/api/v1/pages":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, {"ok": True, "pages": pages_registry.load_pages()})
            return
        if path == "/api/v1/engagement/overview":
            if not self._require_auth():
                return
            pk = _query_param(query, "page_key", "all") or "all"
            ch = _query_param(query, "channel", "all") or "all"
            qu = _query_param(query, "queue", "all") or "all"
            lim_raw = _query_param(query, "limit", "60")
            try:
                lim = max(1, min(200, int(lim_raw)))
            except Exception:
                lim = 60
            self._send_json(HTTPStatus.OK, _safe_engagement_overview(page_key=pk, channel=ch, queue=qu, limit=lim))
            return
        if path == "/api/v1/engagement/item-traces":
            if not self._require_auth():
                return
            raw_id = _query_param(query, "item_id", "")
            if not raw_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "item_id is required"})
                return
            parsed_id: Any = int(raw_id) if raw_id.isdigit() else raw_id
            fn = getattr(engagement_ledger, "get_item_traces", None) if engagement_ledger is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "item_id": parsed_id, "traces": [], "error": "engagement_ledger unavailable"})
                return
            traces = fn(parsed_id)
            self._send_json(HTTPStatus.OK, {"ok": True, "item_id": parsed_id, "traces": traces})
            return
        if path == "/api/v1/profiles/overview":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block13_profiles.collect_profiles_overview())
            return
        if path == "/api/v1/profiles/peer-overview":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not peer_ok and not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            self._send_json(HTTPStatus.OK, block13_profiles.collect_local_profiles_overview())
            return
        if path == "/api/v1/profiles/peer-asset":
            if not self._require_auth():
                return
            ep = _query_param(query, "endpoint", "").rstrip("/")
            key = _query_param(query, "key", "").strip().lower()
            kind = _query_param(query, "kind", "").strip().lower()
            if (
                not ep
                or not key
                or kind not in ("jar", "persona", "avatar", "cover")
                or "/" in key
                or "\\" in key
                or ".." in key
                or not block15_account_qa.is_registered_peer_endpoint(ep)
            ):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            from urllib.parse import quote as _quote
            req = urllib.request.Request(
                f"{ep}/api/v1/profiles/asset?key={_quote(key, safe='')}&kind={_quote(kind, safe='')}",
                headers={"X-QA-Peer-Key": block15_account_qa.ensure_qa_peer_key()},
            )
            try:
                with peer_http.urlopen(req, timeout=10.0) as resp:
                    raw_img = resp.read(4 * 1024 * 1024)
                    ctype = resp.headers.get("Content-Type") or "image/jpeg"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw_img)))
                self.send_header("Cache-Control", "private, max-age=3600")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(raw_img)
            except urllib.error.HTTPError as he:
                self.send_error(he.code)
            except Exception:
                self.send_error(HTTPStatus.BAD_GATEWAY)
            return
        if path == "/api/v1/reels/fleet":
            if not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            self._send_json(HTTPStatus.OK, block13_profiles.collect_fleet_reels_bundle())
            return
        if path == "/api/v1/phase2/status":
            if not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            self._send_json(HTTPStatus.OK, block16_official_api.collect_phase2_status())
            return
        if path == "/api/v1/phase2/preflight":
            if not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            pk = _query_param(query, "page", "sofia").strip().lower()
            mode = _query_param(query, "mode", "manychat_webhook").strip().lower()
            self._send_json(HTTPStatus.OK, block16_official_api.preflight_page_cutover(pk, mode=mode))
            return
        if path == "/api/v1/phase2/pinned_faq":
            if not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            pk = _query_param(query, "page", "sofia").strip().lower()
            self._send_json(HTTPStatus.OK, block16_official_api.generate_pinned_faq(pk))
            return
        if path == "/api/v1/reels/peer-bundle":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not peer_ok and not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            self._send_json(HTTPStatus.OK, block13_profiles.collect_local_reels_bundle())
            return
        if path == "/api/v1/reels/peer-thumb":
            if not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            ep = _query_param(query, "endpoint", "").rstrip("/")
            fname = _query_param(query, "file", "").strip()
            if not ep or not fname or "/" in fname or "\\" in fname or ".." in fname or not block15_account_qa.is_registered_peer_endpoint(ep):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            from urllib.parse import quote as _quote
            req = urllib.request.Request(
                f"{ep}/api/v1/block6/thumb?file={_quote(fname, safe='')}",
                headers={"X-QA-Peer-Key": block15_account_qa.ensure_qa_peer_key()},
            )
            try:
                with peer_http.urlopen(req, timeout=10.0) as resp:
                    raw_img = resp.read(4 * 1024 * 1024)
                    ctype = resp.headers.get("Content-Type") or "image/jpeg"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw_img)))
                self.send_header("Cache-Control", "private, max-age=1800")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(raw_img)
            except Exception:
                self.send_error(HTTPStatus.NOT_FOUND)
            return
        if path == "/api/v1/reels/peer-video":
            if not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            ep = _query_param(query, "endpoint", "").rstrip("/")
            fname = _query_param(query, "file", "").strip()
            folder = (_query_param(query, "folder", "auto") or "auto").strip()
            if (
                not ep
                or not fname
                or "/" in fname
                or "\\" in fname
                or ".." in fname
                or folder not in ("auto", "ready", "generated", "flow", "assets")
                or not block15_account_qa.is_registered_peer_endpoint(ep)
            ):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            from urllib.parse import quote as _quote
            hdrs = {"X-QA-Peer-Key": block15_account_qa.ensure_qa_peer_key()}
            rng = self.headers.get("Range")
            if rng:
                hdrs["Range"] = rng
            req = urllib.request.Request(
                f"{ep}/api/v1/block6/video?file={_quote(fname, safe='')}&folder={_quote(folder, safe='')}",
                headers=hdrs,
            )
            try:
                with peer_http.urlopen(req, timeout=25.0) as resp:
                    self.send_response(resp.status)
                    self.send_header("Content-Type", resp.headers.get("Content-Type") or "video/mp4")
                    self.send_header("Accept-Ranges", "bytes")
                    if resp.headers.get("Content-Length"):
                        self.send_header("Content-Length", resp.headers["Content-Length"])
                    if resp.headers.get("Content-Range"):
                        self.send_header("Content-Range", resp.headers["Content-Range"])
                    self.send_header("Cache-Control", "private, max-age=600")
                    self.end_headers()
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except urllib.error.HTTPError as he:
                self.send_error(he.code)
            except Exception:
                self.send_error(HTTPStatus.BAD_GATEWAY)
            return
        if path == "/api/v1/profiles/videos":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not peer_ok and not self._require_auth():
                return
            pk = _query_param(query, "page_key", "sofia") or "sofia"
            if peer_ok:
                self._send_json(HTTPStatus.OK, block13_profiles.collect_profile_videos(pk))
            else:
                ep = _query_param(query, "endpoint", "")
                self._send_json(HTTPStatus.OK, block13_profiles.collect_federated_profile_videos(pk, peer_endpoint=ep))
            return
        if path.startswith("/api/v1/profiles/") and path.endswith("/videos"):
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not peer_ok and not self._require_auth():
                return
            pk_seg = path[len("/api/v1/profiles/"):-len("/videos")].strip("/")
            if not pk_seg or "/" in pk_seg:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid page_key"})
                return
            if peer_ok:
                self._send_json(HTTPStatus.OK, block13_profiles.collect_profile_videos(pk_seg))
            else:
                ep = _query_param(query, "endpoint", "")
                self._send_json(HTTPStatus.OK, block13_profiles.collect_federated_profile_videos(pk_seg, peer_endpoint=ep))
            return
        if path == "/api/v1/today/brief":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, build_today_morning_brief())
            return
        if path == "/api/v1/engagement/search":
            if not self._require_auth():
                return
            fn = getattr(engagement_ledger, "search_engagement", None) if engagement_ledger is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "error": "engagement_ledger unavailable", "items": []})
                return
            lim_raw = _query_param(query, "limit", "80")
            try:
                lim = max(1, min(500, int(lim_raw)))
            except Exception:
                lim = 80
            res = fn(
                q=_query_param(query, "q", ""),
                page_key=_query_param(query, "page_key", "all") or "all",
                channel=_query_param(query, "channel", "all") or "all",
                status=_query_param(query, "status", "all") or "all",
                post_title=_query_param(query, "post_title", ""),
                limit=lim,
            )
            self._send_json(HTTPStatus.OK, res)
            return
        if path == "/api/v1/engagement/buyer":
            if not self._require_auth():
                return
            actor = _query_param(query, "actor_name", "") or _query_param(query, "actor", "")
            if not actor:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "actor_name is required"})
                return
            fn = getattr(engagement_ledger, "get_buyer_timeline", None) if engagement_ledger is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "error": "engagement_ledger unavailable"})
                return
            pk = _query_param(query, "page_key", "")
            self._send_json(HTTPStatus.OK, fn(actor, page_key=pk))
            return
        if path == "/api/v1/block7/calendar":
            if not self._require_auth():
                return
            cal_fn = getattr(block7_publisher, "get_calendar_7d", None)
            res = cal_fn() if callable(cal_fn) else _fallback_calendar_7d()
            self._send_json(HTTPStatus.OK, res)
            return
        if path == "/api/v1/alerts/config":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, {"ok": True, "config": _public_alerts_config(load_alerts_config())})
            return
        if path == "/api/v1/export/daily-summary":
            if not self._require_auth():
                return
            fmt = (_query_param(query, "format", "whatsapp") or "whatsapp").lower()
            exp = build_daily_summary_export(fmt=fmt)
            if fmt == "csv":
                raw = str(exp.get("csv") or "").encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="station-daily-summary.csv"')
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return
            self._send_json(HTTPStatus.OK, exp)
            return
        if path == "/api/v1/profiles/asset":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not peer_ok and not self._require_auth():
                return
            from urllib.parse import parse_qs as _parse_qs
            qp = _parse_qs(query)
            key = (qp.get("key") or [""])[0]
            kind = (qp.get("kind") or [""])[0]
            asset_path = block13_profiles.resolve_profile_asset(key, kind)
            if not asset_path or not asset_path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Profile asset not found"})
                return
            ctype = "image/png" if asset_path.suffix.lower() == ".png" else "image/jpeg"
            raw = asset_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/v1/setup/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, pc_tunnel_setup.collect_setup_status())
            return
        if path == "/api/v1/block11/status":
            if not self._require_auth():
                return
            self._send_json(HTTPStatus.OK, block11_fleet.collect_block11_status())
            return
        if path == "/api/v1/block12/status":
            if not self._require_auth():
                return
            from urllib.parse import parse_qs as _parse_qs
            qp = _parse_qs(query)
            win = (qp.get("window") or ["7d"])[0]
            cat = (qp.get("category") or ["all"])[0]
            blk_raw = (qp.get("block") or ["0"])[0]
            blk = int(blk_raw) if blk_raw.isdigit() else 0
            sev = (qp.get("severity") or ["all"])[0]
            srch = (qp.get("q") or [""])[0]
            self._send_json(
                HTTPStatus.OK,
                block12_chronicle.collect_block12_status(
                    window=win,
                    category=cat,
                    block=blk or None,
                    severity=sev,
                    search=srch,
                ),
            )
            return
        if path == "/api/v1/block12/ai-pack":
            if not self._require_auth():
                return
            from urllib.parse import parse_qs as _parse_qs
            qp = _parse_qs(query)
            win = (qp.get("window") or ["7d"])[0]
            fmt = (qp.get("format") or ["json"])[0].lower()
            pack = block12_chronicle.build_ai_context_pack(window=win)
            if fmt in ("md", "markdown", "text"):
                raw = pack["markdown"].encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return
            self._send_json(HTTPStatus.OK, pack)
            return
        if path == "/api/v1/block6/thumb":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not peer_ok and not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            from urllib.parse import parse_qs as _parse_qs
            qp = _parse_qs(query)
            fname = (qp.get("file") or qp.get("name") or [""])[0]
            mp4 = block6_factory.resolve_safe_media_path(fname, "ready")
            jpg = block6_factory.ensure_thumbnail(mp4) if mp4 else None
            if not jpg or not jpg.exists():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            raw = jpg.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/v1/block6/video":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not peer_ok and not self._require_auth(allowed_roles=("owner", "qa_manager")):
                return
            from urllib.parse import parse_qs as _parse_qs
            qp = _parse_qs(query)
            fname = (qp.get("file") or [""])[0]
            folder = (qp.get("folder") or ["auto"])[0]
            mp4 = _resolve_block6_video_path(fname, folder)
            if not mp4 or not mp4.exists():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            size = mp4.stat().st_size
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            status = HTTPStatus.OK
            if rng and rng.startswith("bytes="):
                spec = rng.replace("bytes=", "").split(",")[0].strip()
                p_start, _, p_end = spec.partition("-")
                if p_start.isdigit():
                    start = min(int(p_start), size - 1)
                if p_end.isdigit():
                    end = min(int(p_end), size - 1)
                if start <= end:
                    status = HTTPStatus.PARTIAL_CONTENT
            length = (end - start) + 1
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with mp4.open("rb") as f:
                f.seek(start)
                rem = length
                while rem > 0:
                    chunk = f.read(min(65536, rem))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    rem -= len(chunk)
            return

        if path == "/api/v1/guardrails/status":
            if not self._require_auth():
                return
            fdir = pipeline_guardrails.FORENSICS_DIR
            forensics_files = (
                [p.name for p in sorted(fdir.glob("fail_*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:10]]
                if fdir.exists()
                else []
            )
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "breakers": pipeline_guardrails.get_breakers_status(),
                    "scheduler": pipeline_guardrails.get_scheduler_status(),
                    "forensics_files": forensics_files,
                },
            )
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown path: {path}"})

    def do_POST(self) -> None:
        if not is_allowed_post_origin(self.headers.get("Origin"), self.headers.get("Host")):
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Cross-origin POST rejected"})
            return
        path, query = self._norm_path()
        if path in (
            "/api/v1/webhooks/manychat/comment",
            "/api/v1/webhooks/manychat/dm_reply",
            "/api/v1/webhooks/meta",
        ):
            raw_len = int(self.headers.get("Content-Length") or "0")
            if raw_len > 1024 * 1024:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "Webhook payload > 1 MB"})
                return
            raw_bytes = self.rfile.read(max(0, raw_len)) if raw_len > 0 else b"{}"
            hdrs = {k: v for k, v in self.headers.items()}
            auth_ok, auth_code, auth_msg = block16_official_api.verify_webhook_auth(hdrs, raw_bytes)
            if not auth_ok:
                append_event("warn", f"Phase 2 webhook rejected ({auth_code}) on {path}: {auth_msg}")
                record_webhook_auth_failure(path, int(auth_code), str(auth_msg))
                self._send_json(auth_code, {"ok": False, "error": auth_msg})
                return
            record_webhook_success(path)
            try:
                payload = json.loads(raw_bytes.decode("utf-8")) if raw_bytes else {}
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON webhook payload"})
                return
            invalidate_runtime_cache()
            if path == "/api/v1/webhooks/manychat/comment":
                res = block16_official_api.handle_official_comment_webhook(payload)
                append_event("info", f"Phase2 ManyChat comment [{res.get('page_key')}]: {res.get('action')}")
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/v1/webhooks/manychat/dm_reply":
                res = block16_official_api.handle_official_dm_reply_webhook(payload)
                append_event("info", f"Phase2 ManyChat DM#2 [{res.get('page_key')}]: {res.get('action')}")
                self._send_json(HTTPStatus.OK, res)
                return
            events = block16_official_api.parse_meta_graph_webhook_comments(payload)
            results = [block16_official_api.handle_official_comment_webhook(ev) for ev in events]
            append_event("info", f"Phase2 Meta Graph webhook processed {len(results)} comment(s)")
            self._send_json(HTTPStatus.OK, {"ok": True, "processed": len(results), "results": results})
            return
        if path == "/api/v1/block6/upload":
            if not self._require_auth():
                return
            invalidate_runtime_cache()
            max_upload_json = 210 * 1024 * 1024
            raw_len = int(self.headers.get("Content-Length") or "0")
            if raw_len > max_upload_json:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "Upload exceeds 150 MB limit"})
                return
            body = self._read_json_body(max_bytes=max_upload_json)
            fn_save = getattr(block6_factory, "save_uploaded_video", None)
            filename = str(body.get("filename") or "").strip()
            content_b64 = str(body.get("content_b64") or "").strip()
            if content_b64.startswith("data:") and "," in content_b64:
                content_b64 = content_b64.split(",", 1)[1].strip()
            target = str(body.get("target") or "ready").strip().lower()
            try:
                raw_bytes = base64.b64decode(content_b64, validate=True) if content_b64 else b""
            except Exception:
                raw_bytes = b""
            if not filename or not raw_bytes:
                res = {"ok": False, "error": "Valid filename and base64 content_b64 are required"}
            elif callable(fn_save):
                res = fn_save(filename=filename, raw_bytes=raw_bytes, target=target)
            else:
                # Safe fallback
                clean_name = Path(filename).name
                if not clean_name or clean_name != filename or len(raw_bytes) > 150 * 1024 * 1024:
                    res = {"ok": False, "error": "Invalid filename or oversized video payload (>150 MB)"}
                else:
                    dest_dir = block6_factory.DOWNLOADS_DIR if target == "downloads" else block6_factory.READY_DIR
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    dest = (dest_dir / clean_name).resolve()
                    dest.relative_to(dest_dir.resolve())
                    dest.write_bytes(raw_bytes)
                    res = {"ok": True, "filename": clean_name, "target": target, "size_bytes": len(raw_bytes)}
            if res.get("ok"):
                append_event("ok", f"Uploaded video '{res.get('filename', filename)}' -> {target}")
            self._send_json(HTTPStatus.OK, res)
            return
        body = self._read_json_body()

        if path == "/api/v1/auth/login":
            if not check_login_rate_limit(self._client_key()):
                self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"ok": False, "error": "Too many attempts — wait 1 minute"})
                return
            passphrase = str(body.get("passphrase") or "")
            pr = qa_rbac.authenticate_operator_passphrase(passphrase, owner_verify_fn=verify_passphrase)
            if pr is None:
                append_event("warn", f"Rejected invalid login attempt from {self._client_key()}")
                self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Wrong access code"})
                return
            cfg = ensure_auth_config()
            tok = qa_rbac.issue_principal_token(pr, hmac_secret_hex=cfg["hmac_secret"], ttl_sec=SESSION_TTL_SEC)
            is_https = (self.headers.get("X-Forwarded-Proto") == "https")
            cookie = f"{SESSION_COOKIE}={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL_SEC}"
            if is_https:
                cookie += "; Secure"
            append_event("ok", f"Authenticated {pr['role']} session ({pr['name']}) from {self._client_key()}")
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "authenticated": True,
                    "principal": {
                        "id": pr["id"],
                        "name": pr["name"],
                        "role": pr["role"],
                        "assigned_pages": pr["assigned_pages"],
                    },
                },
                extra_headers=[("Set-Cookie", cookie)],
            )
            return

        if path == "/api/v1/auth/logout":
            cookie = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
            self._send_json(HTTPStatus.OK, {"ok": True, "authenticated": False}, extra_headers=[("Set-Cookie", cookie)])
            return

        # Isolated Client Portal write routes (strictly scoped to workspace token — ZERO operator access)
        if path == "/api/v1/client/notes":
            ws = self._require_client_workspace(query, body)
            if ws is None:
                return
            res = block14_client_portal.create_note(
                slug=ws["slug"],
                body=str(body.get("body") or ""),
                author_name=str(body.get("author_name") or "Client Team"),
                category=str(body.get("category") or "revision"),
                target_type=str(body.get("target_type") or "general"),
                target_id=str(body.get("target_id") or ""),
                target_label=str(body.get("target_label") or ""),
                target_url=str(body.get("target_url") or ""),
            )
            if res.get("ok"):
                nt = res["note"]
                append_event("info", f"Client note [{ws['slug']}] ({nt['category']}): {nt['body'][:80]}")
                try:
                    nt_cat = str(nt.get("category") or "revision").lower()
                    nt_pk = block15_account_qa._infer_note_page_key(nt) or "general"
                    qa_alerts.emit_alert(
                        tier="P0" if nt_cat == "priority" else "P1",
                        dedup_key=f"client_note:{nt['id']}",
                        title=f"Client Portal ({nt_cat.upper()}): {nt.get('target_label') or ws['slug']}",
                        body=f"{nt.get('author_name', 'Client')}: {nt['body'][:220]}",
                        page_key=nt_pk,
                    )
                except Exception:
                    pass
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/client/notes/reply":
            ws = self._require_client_workspace(query, body)
            if ws is None:
                return
            res = block14_client_portal.add_note_reply(
                slug=ws["slug"],
                note_id=str(body.get("note_id") or ""),
                body=str(body.get("body") or ""),
                author_name=str(body.get("author_name") or "Client Team"),
                role="client",
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/client/notes/status":
            ws = self._require_client_workspace(query, body)
            if ws is None:
                return
            res = block14_client_portal.update_note_status(
                slug=ws["slug"],
                note_id=str(body.get("note_id") or ""),
                status=str(body.get("status") or ""),
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/client/inspiration/bookmark":
            ws = self._require_client_workspace(query, body)
            if ws is None:
                return
            res = block14_client_portal.toggle_bookmark(
                slug=ws["slug"],
                video_id=str(body.get("video_id") or ""),
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return

        if path == "/api/v1/profiles/peer-update":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not (peer_ok or self._is_authenticated()):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Peer or operator auth required"})
                return
            pk = str(body.get("page_key") or "").strip().lower()
            pg_updates = {k: v for k, v in (body.items() if isinstance(body, dict) else []) if k != "peer_endpoint"}
            upd_fn = getattr(pages_registry, "update_page_fields", pages_registry.update_page)
            res = upd_fn(pk, pg_updates)
            if res.get("ok"):
                pg = res["page"]
                append_event("ok", f"Peer profile update: {pg['page_name']} (enabled={pg['enabled']}, mode={pg['mode']})")
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, {"result": res, "page": res.get("page")})
            return

        if path == "/api/v1/qa/peer-action":
            peer_ok = block15_account_qa.verify_qa_peer_key(self.headers.get("X-QA-Peer-Key") or "")
            if not (peer_ok or self._is_authenticated()):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "QA peer or operator auth required"})
                return
            act = str(body.get("action") or "").strip().lower()
            res = block15_account_qa.execute_local_qa_action(act, body)
            if res.get("ok"):
                append_event("ok", f"QA peer action '{act}' executed for page='{body.get('page_key', '')}'")
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return

        if path == "/api/v1/qa/action":
            act = str(body.get("action") or "").strip().lower()
            target_pk = str(body.get("page_key") or "").strip().lower()
            pr = self._require_auth(allowed_roles=("owner", "qa_manager"), page_key=target_pk if target_pk and target_pk != "general" else "")
            if not pr:
                return
            if pr["role"] != "owner" and not target_pk:
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "forbidden": True, "error": "Scoped QA action requires an assigned page_key"})
                return
            act_body = dict(body)
            act_body["actor"] = pr["name"]
            res = block15_account_qa.dispatch_qa_action(act, act_body)
            if res.get("ok"):
                qa_rbac.append_audit_event(
                    principal=pr,
                    action=f"qa:{act}",
                    page_key=target_pk,
                    target_id=str(body.get("item_id") or body.get("note_id") or body.get("target_id") or target_pk),
                    details={"reason_code": body.get("reason_code", ""), "channel": body.get("channel", ""), "frozen": body.get("frozen")},
                )
                append_event("ok", f"QA Cockpit action '{act}' by {pr['name']} ({pr['role']}) on page='{target_pk}'")
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return

        if path == "/api/v1/phase2/cutover":
            if not self._require_auth(allowed_roles=("owner",)):
                return
            invalidate_runtime_cache()
            pk = str(body.get("page_key") or "sofia").strip().lower()
            mode = str(body.get("mode") or "manychat_webhook").strip().lower()
            ym = str(body.get("yield_mode") or "full").strip().lower()
            res = block16_official_api.cutover_page_to_level4(pk, mode=mode, yield_mode=ym)
            if res.get("ok"):
                append_event("ok", f"Phase 2 CUTOVER: '{pk}' promoted to Level 4 ({mode}, yield={ym})")
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return

        if path == "/api/v1/phase2/rollback":
            if not self._require_auth(allowed_roles=("owner",)):
                return
            invalidate_runtime_cache()
            pk = str(body.get("page_key") or "sofia").strip().lower()
            res = block16_official_api.rollback_page_to_level3(pk)
            if res.get("ok"):
                append_event("warn", f"Phase 2 ROLLBACK: '{pk}' reverted to Level 3 (Brave UI tuned)")
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return

        if path == "/api/v1/qa/closed-loop/replay-eval":
            pr = self._require_auth(allowed_roles=("owner", "qa_manager"))
            if not pr:
                return
            self._send_json(HTTPStatus.OK, qa_closed_loop.run_gold_replay_eval())
            return

        if path == "/api/v1/translate":
            pr = self._require_auth(allowed_roles=("owner", "qa_manager"))
            if not pr:
                return
            res = translate_text_local(
                str(body.get("text") or ""),
                str(body.get("target_lang") or "en"),
            )
            self._send_json(HTTPStatus.OK, res)
            return

        # All remaining POST endpoints strictly require OWNER role (blocks qa_manager from secrets/fleet/provisioning)
        pr_owner = self._require_auth(allowed_roles=("owner",))
        if not pr_owner:
            return
        if path != "/api/v1/translate":
            invalidate_runtime_cache()

        if path == "/api/v1/actions/focus-brave":
            res = action_focus_brave()
            self._send_json(HTTPStatus.OK, {"result": res, "runtime": collect_runtime_snapshot(force_sensors=True)})
            return
        if path == "/api/v1/actions/open-inbox":
            res = action_open_inbox()
            self._send_json(HTTPStatus.OK, {"result": res, "runtime": collect_runtime_snapshot(force_sensors=True)})
            return
        if path == "/api/v1/actions/snapshot-preview":
            res = action_snapshot_preview()
            invalidate_runtime_cache()
            self._send_json(HTTPStatus.OK, {"result": res, "runtime": collect_runtime_snapshot(force=False)})
            return
        if path == "/api/v1/actions/verify-boot":
            scripts = inspect_boot_scripts()
            ok_cnt = sum(1 for s in scripts if s["state"] == "ok")
            append_event("ok" if ok_cnt == len(scripts) else "warn", f"Verified Termux:Boot: {ok_cnt}/{len(scripts)} scripts ready")
            self._send_json(HTTPStatus.OK, {"ok": ok_cnt == len(scripts), "boot_scripts": scripts, "runtime": collect_runtime_snapshot(False)})
            return
        if path == "/api/v1/actions/ping-service":
            sid = str(body.get("service_id") or "")
            services, _ = probe_all_services()
            match = next((s for s in services if s["id"] == sid), None)
            if not match:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Unknown service_id"})
                return
            append_event(match["state"], f"Ping {match['name']} -> {match['label']} ({match['metric']})")
            self._send_json(HTTPStatus.OK, {"ok": match["state"] == "ok", "service": match, "runtime": collect_runtime_snapshot(False)})
            return
        if path == "/api/v1/actions/restart-service":
            sid = str(body.get("service_id") or "")
            res = action_restart_service(sid)
            self._send_json(HTTPStatus.OK, {"result": res, "runtime": collect_runtime_snapshot(force_sensors=True)})
            return
        if path == "/api/v1/actions/auto-heal":
            res = action_auto_heal()
            self._send_json(HTTPStatus.OK, {"result": res, "runtime": collect_runtime_snapshot(force_sensors=True)})
            return
        if path == "/api/v1/actions/restart-stack":
            res = action_restart_stack()
            self._send_json(HTTPStatus.OK, {"result": res, "runtime": collect_runtime_snapshot(force_sensors=True)})
            return
        if path == "/api/v1/guardrails/reset-breaker":
            ch = str(body.get("channel") or "all").strip().lower()
            pk = str(body.get("page_key") or "").strip().lower()
            st = pipeline_guardrails.reset_channel_breaker(ch, page_key=pk)
            append_event("ok", f"Circuit breaker reset for page='{pk or 'all'}' channel='{ch}'")
            self._send_json(HTTPStatus.OK, {"ok": True, "breakers": st})
            return
        if path == "/api/v1/block2/test-prompt":
            res = block2_ai.run_live_ai_prompt(
                prompt=str(body.get("prompt") or ""),
                preset=str(body.get("preset") or ""),
            )
            if res.get("ok"):
                lvl = "ok" if res.get("lint_ok") else "warn"
                append_event(lvl, f"Block 2 AI test ({res.get('preset_label')}): {res.get('latency_ms')} ms, lint={'PASS' if res.get('lint_ok') else 'WARN'}")
            else:
                append_event("fault", f"Block 2 AI test failed: {str(res.get('error'))[:120]}")
            self._send_json(HTTPStatus.OK, {"result": res, "block2": block2_ai.collect_block2_status()})
            return
        if path == "/api/v1/block2/lint-flow":
            res = block2_ai.lint_flow_prompt(
                spoken_line=str(body.get("spoken_line") or ""),
                visual_prompt=str(body.get("visual_prompt") or ""),
                role=str(body.get("role") or "hook"),
            )
            append_event("ok" if res["ok"] else "warn", f"Block 2 Flow pre-flight lint: {'PASS' if res['ok'] else str(len(res['errors'])) + ' issues'} ({res['word_count']} words)")
            self._send_json(HTTPStatus.OK, {"result": res})
            return
        if path == "/api/v1/block2/open-flow":
            browser = str(body.get("browser") or "chrome")
            pk = str(body.get("page_key") or "").strip().lower()
            res = block2_ai.open_flow_on_phone(browser=browser, page_key=pk)
            if res.get("ok"):
                _WATCHDOG_STATE["flow_grace_until"] = time.time() + 600.0
                append_event("ok", f"Block 2 opened Google Flow ({pk or 'default'}) in {res.get('browser')} ({res.get('latency_ms')} ms)")
            else:
                append_event("warn", f"Block 2 failed to open Google Flow ({pk or 'default'}) in {res.get('browser')}: {res.get('error')}")
            self._send_json(HTTPStatus.OK, {"result": res, "block2": block2_ai.collect_block2_status()})
            return
        if path == "/api/v1/block2/provision-flow-project":
            pk = str(body.get("page_key") or "").strip().lower()
            force_new = bool(body.get("force_new", False))
            upload_assets = bool(body.get("upload_assets", True))
            browser = str(body.get("browser") or "chrome")
            _WATCHDOG_STATE["flow_grace_until"] = time.time() + 600.0
            res = block2_ai.provision_flow_project_for_page(
                pk,
                force_new=force_new,
                upload_assets=upload_assets,
                browser=browser,
                on_event=append_event,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "flow_projects": block2_ai.collect_flow_projects_overview()})
            return
        if path == "/api/v1/block2/generate-flow":
            _WATCHDOG_STATE["flow_grace_until"] = time.time() + 600.0
            res = block2_ai.start_flow_generate_job(
                spoken_line=str(body.get("spoken_line") or ""),
                visual_prompt=str(body.get("visual_prompt") or ""),
                role=str(body.get("role") or "hook"),
                page_key=str(body.get("page_key") or ""),
                on_event=append_event,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block2": block2_ai.collect_block2_status()})
            return
        if path == "/api/v1/block3/scan-inbox":
            pk = str(body.get("page_key") or "").strip()
            try:
                res = _call_with_optional_page_key(
                    block3_closer.scan_brave_inbox, pk, ensure_open=bool(body.get("ensure_open", True))
                )
                append_event("ok", f"Block 3 scanned Brave Inbox: {res['hot_count']} hot / {res['pending_count']} waiting")
                self._send_json(HTTPStatus.OK, {"result": res, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            except block3_closer.CloserSafetyAbort as e:
                append_event("fault", f"Block 3 safety abort: {e}")
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "error": str(e)}, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block3/open-and-draft":
            pk = str(body.get("page_key") or "").strip()
            try:
                res = _call_with_optional_page_key(
                    block3_closer.open_and_draft_buyer,
                    pk,
                    buyer=str(body.get("buyer") or ""),
                    preview=str(body.get("preview") or ""),
                )
                if res.get("ok"):
                    append_event("ok", f"Block 3 drafted $0 reply for {res['header_lock_buyer']} (lint={'PASS' if res['lint_ok'] else 'WARN'}, sent=False)")
                else:
                    append_event("warn", f"Block 3 draft failed: {res.get('error')}")
                self._send_json(HTTPStatus.OK, {"result": res, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            except block3_closer.CloserSafetyAbort as e:
                append_event("fault", f"Block 3 Header-Lock/Safety abort: {e}")
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "error": str(e)}, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block3/send-approved":
            pk = str(body.get("page_key") or "").strip()
            try:
                res = _call_with_optional_page_key(
                    block3_closer.send_approved_dm,
                    pk,
                    buyer=str(body.get("buyer") or ""),
                    text=str(body.get("text") or ""),
                )
                if res.get("sent"):
                    append_event("ok", f"Block 3 SENT approved DM to {res['buyer']} ({res['latency_ms']} ms)")
                else:
                    append_event("warn", f"Block 3 send blocked/failed: {res.get('error')}")
                self._send_json(HTTPStatus.OK, {"result": res, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            except block3_closer.CloserSafetyAbort as e:
                append_event("fault", f"Block 3 send aborted by Header-Lock: {e}")
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "sent": False, "error": str(e)}, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block3/enrich-profile":
            pk = str(body.get("page_key") or "").strip()
            try:
                res = _call_with_optional_page_key(block3_closer.enrich_active_buyer_profile, pk, str(body.get("buyer") or ""))
                if res.get("ok"):
                    append_event("ok", f"Enriched profile for {res['buyer']}: {res['extracted_bio'][:90]}")
                self._send_json(HTTPStatus.OK, {"result": res, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            except block3_closer.CloserSafetyAbort as e:
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "error": str(e)}, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block3/dna-to-hook":
            res = buyer_memory.generate_flow_hook_from_dna(
                persona_id=str(body.get("persona_id") or ""),
                objection_code=str(body.get("objection_code") or ""),
            )
            if res.get("ok"):
                append_event("ok", f"Generated 8s Flow hook from Clientele DNA ({res['topic']}): {res['spoken_line'][:80]}")
            self._send_json(HTTPStatus.OK, {"result": res})
            return
        if path == "/api/v1/block3/stage":
            pk = str(body.get("page_key") or "").strip()
            bname = str(body.get("buyer_name") or body.get("buyer_key") or "").strip()
            stage = str(body.get("stage") or "").strip()
            note = str(body.get("note") or "").strip()
            res = buyer_memory.set_buyer_funnel_stage(bname, stage, note=note, page_key=pk)
            if res.get("ok"):
                append_event("ok", f"Block 3 funnel stage: {bname} -> {res.get('stage')}")
            status_code = HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST
            self._send_json(
                status_code,
                {
                    "ok": bool(res.get("ok")),
                    "result": res,
                    "funnel": buyer_memory.build_sales_funnel_summary(page_key=pk or "all"),
                    "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk),
                },
            )
            return
        if path == "/api/v1/block3/nudges/draft":
            pk = str(body.get("page_key") or "").strip()
            bname = str(body.get("buyer_name") or body.get("buyer") or "").strip()
            try:
                round_num = int(body.get("round") or body.get("round_num") or 1)
            except (TypeError, ValueError):
                round_num = 1
            res = block3_closer.draft_followup_nudge(bname, round_num=round_num, page_key=pk)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": bool(res.get("ok")),
                    "result": res,
                },
            )
            return
        if path == "/api/v1/block3/nudges/send":
            pk = str(body.get("page_key") or "").strip()
            bname = str(body.get("buyer_name") or body.get("buyer") or "").strip()
            reply_text = str(body.get("reply_text") or body.get("text") or "").strip()
            try:
                round_num = int(body.get("round") or body.get("round_num") or 1)
            except (TypeError, ValueError):
                round_num = 1
            try:
                res = block3_closer.send_followup_nudge(
                    bname,
                    round_num=round_num,
                    reply_text=reply_text,
                    page_key=pk,
                    trigger="manual",
                )
                if res.get("sent"):
                    append_event("ok", f"Block 3 SENT R{round_num} nudge to {res['buyer']} ({res['latency_ms']} ms)")
                elif res.get("nudge_cancelled_replied"):
                    append_event("ok", f"Block 3 cancelled R{round_num} nudge for {res['buyer']} — buyer already replied live!")
                else:
                    append_event("warn", f"Block 3 nudge blocked/failed: {res.get('error')}")
            except block3_closer.CloserSafetyAbort as e:
                append_event("fault", f"Block 3 nudge aborted by Header-Lock: {e}")
                res = {"ok": False, "sent": False, "error": str(e)}
            nudges = buyer_memory.list_nudge_candidates(page_key=pk or "all")
            rates = block3_closer.get_rate_stats("direct_dm_nudge", all_pages=(pk in ("", "all")))
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": bool(res.get("ok")),
                    "result": res,
                    "nudges": nudges,
                    "rates": {k: v for k, v in rates.items() if k != "recent_buyers_24h"},
                },
            )
            return
        if path == "/api/v1/block3/nudges/dismiss":
            pk = str(body.get("page_key") or "").strip()
            bname = str(body.get("buyer_name") or body.get("buyer") or "").strip()
            note = str(body.get("note") or "").strip()
            res = buyer_memory.dismiss_nudge(bname, note=note)
            if res.get("ok"):
                append_event("ok", f"Block 3 dismissed nudge for {bname}")
            status_code = HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST
            self._send_json(
                status_code,
                {
                    "ok": bool(res.get("ok")),
                    "result": res,
                    "nudges": buyer_memory.list_nudge_candidates(page_key=pk or "all"),
                },
            )
            return
        if path == "/api/v1/qa/capture":
            note = str(body.get("note") or "").strip()
            rec = qa_screenshots.capture_live_context_snapshot(note=note)
            self._send_json(HTTPStatus.OK, {"ok": bool(rec.get("ok")), "capture": rec})
            return
        if path == "/api/v1/qa/audit":
            capture_live = bool(body.get("capture_live", True))
            rep = qa_screenshots.run_visual_qa_audit(capture_live=capture_live)
            self._send_json(HTTPStatus.OK, {"ok": bool(rep.get("ok")), "audit": rep})
            return
        if path == "/api/v1/rbac/operators":
            res = qa_rbac.upsert_operator(
                operator_id=str(body.get("id") or ""),
                name=str(body.get("name") or ""),
                role=str(body.get("role") or "qa_manager"),
                assigned_pages=body.get("assigned_pages"),
                passphrase=str(body.get("passphrase") or ""),
                active=bool(body.get("active", True)),
            )
            if res.get("ok"):
                qa_rbac.append_audit_event(
                    principal=pr_owner,
                    action="rbac:upsert_operator",
                    page_key="*",
                    target_id=str((res.get("operator") or {}).get("id") or ""),
                    details={"role": (res.get("operator") or {}).get("role"), "assigned_pages": (res.get("operator") or {}).get("assigned_pages")},
                )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/rbac/operators/revoke":
            oid = str(body.get("id") or "").strip()
            delete = bool(body.get("delete", False))
            res = qa_rbac.revoke_operator(oid, delete=delete)
            if res.get("ok"):
                qa_rbac.append_audit_event(
                    principal=pr_owner,
                    action="rbac:revoke_operator",
                    page_key="*",
                    target_id=oid,
                    details={"delete": delete},
                )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/qa/alerts/test":
            mode = str(body.get("mode") or "p0").strip().lower()
            if mode == "flush_p1":
                res = qa_alerts.flush_p1_batch(force=True)
            else:
                res = qa_alerts.emit_alert(
                    tier="P0" if mode == "p0" else "P1",
                    dedup_key=f"manual_test:{int(time.time())}",
                    title=str(body.get("title") or "Manual QA Alert Verification"),
                    body=str(body.get("body") or f"Triggered by {pr_owner['name']} from /qa Control Plane"),
                    page_key=str(body.get("page_key") or "_node"),
                    force=True,
                )
            qa_rbac.append_audit_event(principal=pr_owner, action=f"alerts:test_{mode}", page_key="_node")
            self._send_json(HTTPStatus.OK, {"ok": True, "result": res, "alerts": qa_alerts.get_alerts_status()})
            return
        if path == "/api/v1/qa/closed-loop/promote":
            min_occ = int(body.get("min_occurrences") or 2)
            prom = qa_closed_loop.promote_verified_feedback_to_rules_and_evals(min_occurrences=min_occ)
            replay = qa_closed_loop.run_gold_replay_eval()
            qa_rbac.append_audit_event(
                principal=pr_owner,
                action="closed_loop:promote",
                page_key="*",
                details={"promoted_rules": len(prom.get("promoted_rules") or []), "promoted_evals": len(prom.get("promoted_evals") or [])},
            )
            self._send_json(HTTPStatus.OK, {"ok": True, "promotion": prom, "replay": replay, "closed_loop": qa_closed_loop.collect_closed_loop_status()})
            return
        if path == "/api/v1/qa/closed-loop/drift-check":
            dash = block15_account_qa.collect_fleet_qa_dashboard(hw_gates=collect_hw_gates(), include_peers=True)
            acct_metrics = []
            for a in dash.get("accounts") or []:
                m = a.get("metrics") or {}
                acct_metrics.append({
                    "page_key": a.get("page_key"),
                    "views": int(m.get("views_30d") or 0),
                    "hold_3s_pct": m.get("hold_3s_pct"),
                    "baseline_hold_3s_pct": 33.0,
                    "clicks": int(m.get("replied_total") or 0),
                    "us_geo_pct": m.get("us_geo_pct"),
                    "convs": int(m.get("replied_total") or 0),
                    "response_rate_pct": 85.0,
                    "consecutive_errors": sum(int(b.get("consecutive_failures") or 0) for b in (a.get("open_breakers") or [])),
                })
            drift = qa_closed_loop.evaluate_per_page_drift(acct_metrics, auto_escalate=bool(body.get("auto_escalate", True)))
            qa_rbac.append_audit_event(principal=pr_owner, action="closed_loop:drift_check", page_key="*", details={"drifting_count": drift.get("drifting_count", 0)})
            self._send_json(HTTPStatus.OK, {"ok": True, "drift": drift, "closed_loop": qa_closed_loop.collect_closed_loop_status()})
            return
        if path == "/api/v1/block3/auto-sweep":
            pk = str(body.get("page_key") or "").strip()
            if block3_closer.get_auto_status()["running_sweep"]:
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "error": "Sweep already running"}, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
                return
            sweep_kwargs: dict[str, Any] = {"on_event": append_event, "force": True}
            if pk:
                try:
                    sig_p = inspect.signature(block3_closer.run_auto_closer_sweep).parameters
                    if "page_key" in sig_p:
                        sweep_kwargs["page_key"] = pk
                    elif "page" in sig_p:
                        sweep_kwargs["page"] = pages_registry.get_page(pk)
                except Exception:
                    pass
            t = threading.Thread(
                target=block3_closer.run_auto_closer_sweep,
                kwargs=sweep_kwargs,
                daemon=True,
                name="manual-auto-sweep",
            )
            t.start()
            append_event("ok", f"Triggered 1-shot safe Auto-Closer sweep{f' ({pk})' if pk else ''}")
            time.sleep(0.15)
            self._send_json(HTTPStatus.OK, {"result": {"ok": True, "started": True}, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block4/scan-posts":
            pk = str(body.get("page_key") or "").strip()
            try:
                res = _call_with_optional_page_key(
                    block4_comments.scan_facebook_comments, pk, post_ref=str(body.get("post_ref") or "")
                )
                append_event("ok", f"Block 4 scanned Facebook Comments: {res['posts_count']} posts, {res['hot_count']} hot commenters")
                self._send_json(HTTPStatus.OK, {"result": res, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            except block3_closer.CloserSafetyAbort as e:
                append_event("fault", f"Block 4 safety abort: {e}")
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "error": str(e)}, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            return
        if path == "/api/v1/block4/draft-comment":
            pk = str(body.get("page_key") or "").strip()
            res = _call_with_optional_page_key(
                block4_comments.draft_comment_and_c2dm,
                pk,
                author=str(body.get("author") or ""),
                comment_text=str(body.get("comment_text") or ""),
            )
            if res.get("ok"):
                append_event("ok", f"Block 4 drafted 0-link reply + C2DM for {res['author']} ({res['ai_latency_ms']} ms)")
            self._send_json(HTTPStatus.OK, {"result": res, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            return
        if path == "/api/v1/block4/send-public-reply":
            pk = str(body.get("page_key") or "").strip()
            try:
                res = _call_with_optional_page_key(
                    block4_comments.send_public_comment_reply,
                    pk,
                    author=str(body.get("author") or ""),
                    reply_text=str(body.get("reply_text") or ""),
                )
                if res.get("sent"):
                    append_event("ok", f"Block 4 POSTED 0-link public comment reply to {res['author']}")
                self._send_json(HTTPStatus.OK, {"result": res, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            except block3_closer.CloserSafetyAbort as e:
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "sent": False, "error": str(e)}, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            return
        if path == "/api/v1/block4/send-c2dm":
            pk = str(body.get("page_key") or "").strip()
            try:
                res = _call_with_optional_page_key(
                    block4_comments.send_c2dm_private_reply,
                    pk,
                    author=str(body.get("author") or ""),
                    dm_text=str(body.get("dm_text") or ""),
                )
                if res.get("sent"):
                    append_event("ok", f"Block 4 SENT C2DM private reply to {res['author']} ({res['latency_ms']} ms)")
                self._send_json(HTTPStatus.OK, {"result": res, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            except block3_closer.CloserSafetyAbort as e:
                self._send_json(HTTPStatus.OK, {"result": {"ok": False, "sent": False, "error": str(e)}, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            return
        if path == "/api/v1/block4/toggle-pause":
            new_state = block4_comments.set_comments_paused(bool(body.get("paused", True)))
            append_event("warn" if new_state else "ok", f"Block 4 24/7 Auto-Comments {'PAUSED (manual)' if new_state else 'STARTED (anti-ban 12m cadence)'}")
            self._send_json(HTTPStatus.OK, {"paused": new_state, "block4": block4_comments.collect_block4_status()})
            return
        if path == "/api/v1/block4/auto-config":
            saved = block4_comments.save_auto_config(body if isinstance(body, dict) else {})
            append_event("ok", f"Updated Block 4 Auto-Comments config: every {saved['sweep_interval_sec']//60}m, max {saved['max_per_sweep']}/sweep, c2dm={saved['send_c2dm']}")
            self._send_json(HTTPStatus.OK, {"config": saved, "block4": block4_comments.collect_block4_status()})
            return
        if path == "/api/v1/block4/auto-sweep-now":
            pk = str(body.get("page_key") or "").strip()
            b4_kwargs: dict[str, Any] = {"on_event": append_event, "force": True}
            if pk:
                try:
                    sig_p = inspect.signature(block4_comments.run_auto_comments_sweep).parameters
                    if "page_key" in sig_p:
                        b4_kwargs["page_key"] = pk
                    elif "page" in sig_p:
                        b4_kwargs["page"] = pages_registry.get_page(pk)
                except Exception:
                    pass
            t = threading.Thread(
                target=block4_comments.run_auto_comments_sweep,
                kwargs=b4_kwargs,
                daemon=True,
                name="manual-b4-auto-sweep",
            )
            t.start()
            append_event("ok", f"Triggered 1-shot safe Auto-Comments & C2DM sweep{f' ({pk})' if pk else ''}")
            time.sleep(0.15)
            self._send_json(HTTPStatus.OK, {"result": {"ok": True, "started": True}, "block4": _call_with_optional_page_key(block4_comments.collect_block4_status, pk)})
            return
        if path == "/api/v1/engagement/item-action":
            item_id = body.get("item_id")
            action = str(body.get("action") or "").strip()
            reason = str(body.get("reason") or "").strip()
            if item_id is None or item_id == "" or not action:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "item_id and action are required"})
                return
            fn = getattr(engagement_ledger, "operator_item_action", None) if engagement_ledger is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "error": "engagement_ledger unavailable", "overview": _safe_engagement_overview()})
                return
            res = fn(item_id, action, reason=reason)
            append_event(
                "ok" if (isinstance(res, dict) and res.get("ok", True)) else "warn",
                f"Engagement operator action '{action}' on item {item_id}" + (f" ({reason})" if reason else ""),
            )
            ov = _safe_engagement_overview(
                page_key=str(body.get("page_key") or "all") or "all",
                channel=str(body.get("channel") or "all") or "all",
                queue=str(body.get("queue") or "all") or "all",
                limit=60,
            )
            self._send_json(HTTPStatus.OK, {"ok": True, "result": res, "overview": ov})
            return
        if path == "/api/v1/engagement/page-pause":
            pk = str(body.get("page_key") or "").strip().lower()
            blk = str(body.get("block") or "").strip().lower()
            paused = bool(body.get("paused", True))
            reason = str(body.get("reason") or "")
            if not pk or blk not in ("dm", "comments", "both", "publish", "autopilot", "all"):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "page_key and block ('dm'|'comments'|'both'|'publish'|'autopilot'|'all') are required"},
                )
                return
            fn = getattr(pages_registry, "set_page_block_pause", None)
            if callable(fn):
                res = fn(pk, blk, paused, reason=reason)
            else:
                pages = pages_registry.load_pages()
                updated = None
                field = "dm_paused" if blk == "dm" else "comments_paused"
                for pg in pages:
                    if str(pg.get("page_key") or "").strip().lower() == pk:
                        pg[field] = paused
                        updated = pg
                if updated is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown page_key: {pk}"})
                    return
                pages_registry.save_pages(pages)
                res = {"ok": True, "page_key": pk, "block": blk, "paused": paused}
            append_event("warn" if paused else "ok", f"Page '{pk}' {blk.upper()} -> {'PAUSED' if paused else 'ACTIVE'}")
            ov = _safe_engagement_overview()
            self._send_json(HTTPStatus.OK, {"ok": True, "result": res, "overview": ov, "pages": pages_registry.load_pages()})
            return
        if path == "/api/v1/block5/sync-linktwin":
            res = block5_links.sync_linktwin_live()
            if res.get("ok"):
                acc = res.get("account") or {}
                geo = res.get("geo") or {}
                append_event("ok", f"Block 5 synced LinkTw.in API: {acc.get('period_total', 0)} clicks, {geo.get('us_pct_external')}% US ({res.get('latency_ms')} ms)")
            else:
                append_event("warn", f"Block 5 LinkTw.in sync failed: {res.get('error')}")
            self._send_json(HTTPStatus.OK, {"result": res, "block5": block5_links.collect_block5_status()})
            return
        if path == "/api/v1/block5/verify-links":
            res = block5_links.verify_sofia_active_links()
            append_event("ok" if res.get("healthy") == res.get("total") else "fault", f"Block 5 verified {res.get('healthy')}/{res.get('total')} active Amazon deep-links")
            self._send_json(HTTPStatus.OK, {"result": res, "block5": block5_links.collect_block5_status()})
            return
        if path == "/api/v1/block5/mint-subslug":
            res = block5_links.mint_bio150_subslug(
                label=str(body.get("label") or ""),
                source_link_key=str(body.get("source_link_key") or block5_links.PRIMARY_BIO_KEY),
            )
            if res.get("ok"):
                m = res["minted"]
                append_event("ok", f"Block 5 minted 150% Bio sub-slug '{m['label']}' -> {m['shorturl']}")
            else:
                append_event("warn", f"Block 5 mint failed: {res.get('error')}")
            self._send_json(HTTPStatus.OK, {"result": res, "block5": block5_links.collect_block5_status()})
            return
        if path == "/api/v1/block6/chunk-captions":
            beats = block6_factory.build_caption_beats_from_script(
                str(body.get("script_text") or ""),
                total_duration=float(body.get("duration_sec") or 8.0),
            )
            ok, errs, warns = block6_factory.lint_caption_beats(beats)
            self._send_json(HTTPStatus.OK, {"ok": True, "beats": beats, "lint_ok": ok, "errors": errs, "warnings": warns})
            return
        if path == "/api/v1/block6/inspect-reel":
            res = block6_factory.inspect_ready_reel(str(body.get("file") or ""))
            self._send_json(HTTPStatus.OK, {"result": res, "block6": block6_factory.collect_block6_status()})
            return
        if path == "/api/v1/block6/archive-reel":
            res = block6_factory.archive_ready_reel(
                str(body.get("file") or body.get("filename") or ""),
                reason=str(body.get("reason") or ""),
            )
            if res.get("ok"):
                append_event("ok", f"Block 6 archived Reel '{res.get('file')}' -> archive_reels/")
            self._send_json(HTTPStatus.OK, {"result": res, "block6": block6_factory.collect_block6_status()})
            return
        if path == "/api/v1/block6/build-reel":
            build_kwargs: dict[str, Any] = {
                "hook_path": str(body.get("hook_path") or ""),
                "broll_path": str(body.get("broll_path") or ""),
                "broll_sec": float(body.get("broll_sec") or 3.5),
                "captions": body.get("captions") if isinstance(body.get("captions"), list) else None,
                "script_text": str(body.get("script_text") or ""),
                "output_name": str(body.get("output_name") or ""),
                "normalize_audio": bool(body.get("normalize_audio", True)),
                "on_event": append_event,
            }
            optional_build_kwargs: dict[str, Any] = {
                "page_key": str(body.get("page_key") or ""),
                "broadcast_mode": bool(body.get("broadcast_mode", True)),
                "comment_author": str(body.get("comment_author") or ""),
                "comment_question": str(body.get("comment_question") or ""),
                "callout_badge": str(body.get("callout_badge") or ""),
                "enable_karaoke": bool(body.get("enable_karaoke", True)),
                "enable_face_safe": bool(body.get("enable_face_safe", True)),
                "enable_dynamic_zoom": bool(body.get("enable_dynamic_zoom", True)),
                "enable_antidup": bool(body.get("enable_antidup", True)),
            }
            try:
                sig_params = inspect.signature(block6_factory.start_build_reel_job).parameters
                accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values())
                for k, v in optional_build_kwargs.items():
                    if accepts_var_kw or k in sig_params:
                        build_kwargs[k] = v
            except Exception:
                pass
            res = block6_factory.start_build_reel_job(**build_kwargs)
            if res.get("started"):
                append_event("ok", f"Block 6 started 9:16 Reel build: {res['output_name']}")
            self._send_json(HTTPStatus.OK, {"result": res, "block6": block6_factory.collect_block6_status()})
            return
        if path == "/api/v1/block6/clone-winner":
            fn = getattr(lipsync_cloner, "start_clone_winner_job", None) if lipsync_cloner is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {
                    "result": {"ok": False, "error": "lipsync_cloner unavailable"},
                    "block6": block6_factory.collect_block6_status(),
                })
                return
            res = fn(
                source_file=str(body.get("source_file") or ""),
                page_key=str(body.get("page_key") or "sofia"),
                count=int(body.get("count") or 3),
                target_lang=str(body.get("target_lang") or "es-US"),
                mode=str(body.get("mode") or "auto"),
                auto_schedule=bool(body.get("auto_schedule", False)),
                on_event=append_event,
            )
            if isinstance(res, dict) and (res.get("started") or res.get("ok")):
                append_event("ok", f"Block 6 started 1-to-{int(body.get('count') or 3)} Winner Cloner ({body.get('page_key') or 'sofia'})")
            elif isinstance(res, dict):
                append_event("warn", f"Block 6 clone-winner blocked: {res.get('error') or 'unknown error'}")
            self._send_json(HTTPStatus.OK, {"result": res, "block6": block6_factory.collect_block6_status()})
            return
        if path == "/api/v1/block6/preview-clones":
            fn = getattr(lipsync_cloner, "generate_clone_scripts", None) if lipsync_cloner is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "clones": [], "error": "lipsync_cloner unavailable"})
                return
            clones = fn(
                page_key=str(body.get("page_key") or "sofia"),
                count=int(body.get("count") or 5),
                target_lang=str(body.get("target_lang") or "es-US"),
                source_angle=str(body.get("source_angle") or ""),
                use_ai=bool(body.get("use_ai", True)),
            )
            self._send_json(HTTPStatus.OK, {"ok": True, "clones": clones})
            return
        if path == "/api/v1/block7/draft-caption":
            res = block7_publisher.draft_reel_caption_ai(
                filename=str(body.get("filename") or ""),
                angle=str(body.get("angle") or ""),
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/block7/preflight":
            res = block7_publisher.preflight_reel_for_publish(
                filename=str(body.get("filename") or ""),
                caption=str(body.get("caption") or ""),
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/block7/publish":
            res = block7_publisher.start_publish_job(
                filename=str(body.get("filename") or ""),
                caption=str(body.get("caption") or ""),
                mode=str(body.get("mode") or "draft_only"),
                page_key=str(body.get("page_key") or ""),
                on_event=append_event,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/block7/schedule":
            res = block7_publisher.enqueue_scheduled_reel(
                filename=str(body.get("filename") or ""),
                caption=str(body.get("caption") or ""),
                scheduled_ts=float(body.get("scheduled_ts") or (time.time() + 3600)),
                page_key=str(body.get("page_key") or ""),
            )
            if res.get("ok"):
                append_event("ok", f"Block 7 scheduled '{res['item']['filename']}' ({res['item'].get('page_name', '')}) for {res['item']['scheduled_human']}")
            self._send_json(HTTPStatus.OK, {"result": res, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/block7/unschedule":
            res = block7_publisher.remove_scheduled_reel(str(body.get("id") or ""))
            self._send_json(HTTPStatus.OK, {"result": res, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/block7/toggle-scheduler":
            saved = block7_publisher.save_config({"scheduler_paused": bool(body.get("paused", True))})
            append_event("warn" if saved["scheduler_paused"] else "ok", f"Block 7 US Prime-Time Scheduler {'PAUSED' if saved['scheduler_paused'] else 'ACTIVE'}")
            self._send_json(HTTPStatus.OK, {"config": saved, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/block8/sync-all":
            res = block8_insights.sync_all_telemetry(
                include_meta=bool(body.get("include_meta", True)),
                include_linktwin=bool(body.get("include_linktwin", True)),
                on_event=append_event,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block8": block8_insights.collect_block8_status()})
            return
        if path == "/api/v1/block8/push-lens":
            res = block8_insights.push_lens_earnings_update(
                lens_window=str(body.get("lens_window") or "Last 30 days"),
                lens_earnings=body.get("lens_earnings") if isinstance(body.get("lens_earnings"), dict) else {},
                lens_accounts=body.get("lens_accounts") if isinstance(body.get("lens_accounts"), dict) else None,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block8": block8_insights.collect_block8_status()})
            return
        if path == "/api/v1/block8/toggle-auto":
            saved = block8_insights.save_config({"auto_sync_enabled": bool(body.get("enabled", True))})
            append_event("ok", f"Block 8 3h Telemetry Auto-Sync {'ENABLED' if saved['auto_sync_enabled'] else 'PAUSED'}")
            self._send_json(HTTPStatus.OK, {"config": saved, "block8": block8_insights.collect_block8_status()})
            return
        if path == "/api/v1/block9/generate-brief":
            res = block9_strategist.generate_ai_growth_brief()
            if res.get("ok"):
                append_event("ok", f"Block 9 generated $0 A/B brief: {res.get('title')} ({res.get('latency_ms')} ms)")
            self._send_json(HTTPStatus.OK, {"result": res, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/create-experiment":
            res = block9_strategist.create_phone_experiment(
                title=str(body.get("title") or ""),
                target_bottleneck=str(body.get("target_bottleneck") or ""),
                isolated_variable=str(body.get("isolated_variable") or ""),
                arm_a_hook=str(body.get("arm_a_hook") or ""),
                arm_b_hook=str(body.get("arm_b_hook") or ""),
                visual_prompt=str(body.get("visual_prompt") or ""),
                prediction=str(body.get("prediction") or ""),
            )
            if res.get("ok"):
                append_event("ok", f"Block 9 logged A/B experiment {res['experiment']['exp_id']}: {res['experiment']['title']}")
            self._send_json(HTTPStatus.OK, {"result": res, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/update-gene":
            res = block9_strategist.update_gene_status(
                gene_id=str(body.get("gene_id") or ""),
                status=str(body.get("status") or ""),
            )
            if res.get("ok"):
                append_event("ok", f"Block 9 updated gene '{res['gene_id']}' -> {res['status']}")
            self._send_json(HTTPStatus.OK, {"result": res, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/autopilot-config":
            raw_ap = body if isinstance(body, dict) else {}
            ap_updates: dict[str, Any] = {}
            for k in (
                "enabled",
                "max_reels_per_day",
                "max_credits_per_day",
                "takes_per_reel",
                "night_factory_enabled",
                "smart_ready_first",
                "auto_publish_mode",
                "check_interval_sec",
                "broll_sec",
            ):
                if k in raw_ap:
                    ap_updates[k] = raw_ap[k]
            saved = block9_strategist.save_autopilot_config(ap_updates)
            reels_lbl = "auto" if saved["max_reels_per_day"] == 0 else str(saved["max_reels_per_day"])
            cr_lbl = "uncapped (500 cr floor)" if saved["max_credits_per_day"] == 0 else f"{saved['max_credits_per_day']} cr/day"
            append_event(
                "ok" if saved["enabled"] else "warn",
                f"Block 9 ROI Autopilot {'ON' if saved['enabled'] else 'PAUSED'} (reels={reels_lbl}/day, credits={cr_lbl}, best-of-{saved.get('takes_per_reel', 3)}, night={saved.get('night_factory_enabled', True)}, ready_first={saved.get('smart_ready_first', True)})",
            )
            self._send_json(HTTPStatus.OK, {"config": saved, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/mine-objections":
            res = block9_strategist.mine_live_objections(limit=int(body.get("limit") or 8))
            if res.get("ok"):
                append_event("ok", f"Block 9 mined {res.get('total_scanned', 0)} buyer messages into live objection clusters")
            self._send_json(HTTPStatus.OK, {"result": res, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/clone-winners":
            res = block9_strategist.build_winner_clones(
                page_key=str(body.get("page_key") or "sofia"),
                count=int(body.get("count") or 3),
            )
            if res.get("ok"):
                append_event("ok", f"Block 9 generated {res.get('count', 0)} winner clone brief(s) for {res.get('page_name', res.get('page_key'))}")
            self._send_json(HTTPStatus.OK, {"result": res, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/autopilot-run":
            dry_run = bool(body.get("dry_run", False))
            t = threading.Thread(
                target=block9_strategist.run_autopilot_cycle,
                kwargs={"on_event": append_event, "force": True, "dry_run": dry_run},
                daemon=True,
                name="manual-b9-autopilot",
            )
            t.start()
            time.sleep(0.15)
            self._send_json(HTTPStatus.OK, {"result": {"ok": True, "started": True, "dry_run": dry_run}, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/crazy-lab-brief":
            res = block9_strategist.generate_crazy_lab_brief(
                wild_format=str(body.get("wild_format") or "auto"),
                custom_idea=str(body.get("custom_idea") or ""),
                page_key=str(body.get("page_key") or "lupita"),
            )
            if res.get("ok"):
                append_event("ok", f"Block 9 Crazy Lab drafted '{res['title']}' for {res['page_name']} ({res['archetype_label']})")
            self._send_json(HTTPStatus.OK, {"result": res, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/block9/graduate-lab":
            res = block9_strategist.graduate_lab_winner(
                title=str(body.get("title") or ""),
                hook=str(body.get("hook") or ""),
                angle=str(body.get("angle") or ""),
                visual_prompt=str(body.get("visual_prompt") or ""),
            )
            if res.get("ok"):
                append_event("ok", f"Block 9 GRADUATED Lab winner '{body.get('title')}' -> Sofía & Carlos ({res['gene_id']})")
            self._send_json(HTTPStatus.OK, {"result": res, "block9": block9_strategist.collect_block9_status()})
            return
        if path == "/api/v1/pages/update" or path == "/api/v1/profiles/update":
            pk = str(body.get("page_key") or "")
            raw_pg = body if isinstance(body, dict) else {}
            peer_ep = str(raw_pg.get("peer_endpoint") or "").strip().rstrip("/")
            if peer_ep:
                if not block15_account_qa.is_registered_peer_endpoint(peer_ep):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"result": {"ok": False, "error": "Unregistered peer_endpoint"}})
                    return
                fwd_body = {k: v for k, v in raw_pg.items() if k != "peer_endpoint"}
                req = urllib.request.Request(
                    f"{peer_ep}/api/v1/profiles/peer-update",
                    data=json.dumps(fwd_body).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "X-QA-Peer-Key": block15_account_qa.ensure_qa_peer_key(),
                    },
                    method="POST",
                )
                try:
                    with peer_http.urlopen(req, timeout=10.0) as resp:
                        peer_res = json.loads(resp.read().decode("utf-8", errors="replace"))
                    self._send_json(HTTPStatus.OK, peer_res)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"result": {"ok": False, "error": f"Peer update failed: {exc}"}})
                return
            pg_updates: dict[str, Any] = dict(raw_pg)
            for k in (
                "daily_reel_cap",
                "daily_credit_cap",
                "takes_per_reel",
                "dm_hr_cap",
                "dm_day_cap",
                "c2dm_hr_cap",
                "c2dm_day_cap",
                "public_hr_cap",
                "public_day_cap",
                "auto_ramp_enabled",
                "manychat_managed",
            ):
                if k in raw_pg:
                    pg_updates[k] = raw_pg[k]
            upd_fn = getattr(pages_registry, "update_page_fields", pages_registry.update_page)
            res = upd_fn(pk, pg_updates)
            if res.get("ok"):
                pg = res["page"]
                append_event(
                    "ok",
                    f"Multi-Page config updated: {pg['page_name']} (enabled={pg['enabled']}, mode={pg['mode']}, manychat_managed={pg.get('manychat_managed', False)}, asset_id={pg['asset_id'] or 'pending'})",
                )
            self._send_json(
                HTTPStatus.OK,
                {
                    "result": res,
                    "page": res.get("page"),
                    "pages": res.get("pages"),
                    "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk),
                    "block9": block9_strategist.collect_block9_status(),
                },
            )
            return
        if path == "/api/v1/profiles/create":
            create_fn = getattr(pages_registry, "create_page", None)
            if not callable(create_fn):
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "create_page unavailable"})
                return
            res = create_fn(body if isinstance(body, dict) else {})
            if res.get("ok"):
                pg = res["page"]
                append_event("ok", f"Created new profile: {pg['page_name']} ({pg['page_key']})")
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/engagement/buyer-flag":
            fn = getattr(engagement_ledger, "set_buyer_flag", None) if engagement_ledger is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "error": "engagement_ledger unavailable"})
                return
            res = fn(
                actor_name=str(body.get("actor_name") or body.get("actor") or ""),
                page_key=str(body.get("page_key") or "all") or "all",
                vip=body.get("vip") if "vip" in body else None,
                blocked=body.get("blocked") if "blocked" in body else None,
                note=str(body["note"]) if "note" in body and body["note"] is not None else None,
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/engagement/bulk-action":
            fn = getattr(engagement_ledger, "bulk_operator_action", None) if engagement_ledger is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "error": "engagement_ledger unavailable"})
                return
            raw_ids = body.get("item_ids")
            if not isinstance(raw_ids, list) or not raw_ids:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "item_ids list is required"})
                return
            act = str(body.get("action") or "").strip()
            note = str(body.get("note") or body.get("reason") or "").strip()
            res = fn(raw_ids, act, note=note)
            if res.get("ok"):
                append_event("ok", f"Bulk engagement action '{act}' applied to {res.get('updated', 0)} item(s)")
            ov = _safe_engagement_overview(
                page_key=str(body.get("page_key") or "all") or "all",
                channel=str(body.get("channel") or "all") or "all",
                queue=str(body.get("queue") or "all") or "all",
                limit=60,
            )
            self._send_json(HTTPStatus.OK, {"ok": bool(res.get("ok")), "result": res, "overview": ov})
            return
        if path == "/api/v1/engagement/manual-reply":
            fn = getattr(engagement_ledger, "record_manual_reply", None) if engagement_ledger is not None else None
            if not callable(fn):
                self._send_json(HTTPStatus.OK, {"ok": False, "error": "engagement_ledger unavailable"})
                return
            item_id = body.get("item_id")
            reply_text = str(body.get("reply_text") or "").strip()
            if item_id is None or item_id == "" or not reply_text:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "item_id and reply_text are required"})
                return
            mark_sent = bool(body.get("mark_sent", True))
            res = fn(int(item_id), reply_text, mark_sent=mark_sent)
            if res.get("ok"):
                append_event("ok", f"Manual dashboard reply saved for item {item_id} (mark_sent={mark_sent})")
            ov = _safe_engagement_overview(
                page_key=str(body.get("page_key") or "all") or "all",
                channel=str(body.get("channel") or "all") or "all",
                queue=str(body.get("queue") or "all") or "all",
                limit=60,
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, {"ok": bool(res.get("ok")), "result": res, "overview": ov})
            return
        if path == "/api/v1/block7/retry":
            item_id = str(body.get("id") or body.get("item_id") or "").strip()
            retry_fn = getattr(block7_publisher, "retry_scheduled_reel", None) or getattr(block7_publisher, "retry_failed_reel", None)
            if callable(retry_fn):
                res = retry_fn(item_id)
            else:
                if not item_id:
                    res = {"ok": False, "error": "id is required"}
                else:
                    items = block7_publisher.load_schedule()
                    found = None
                    for it in items:
                        if str(it.get("id") or "") == item_id:
                            it["status"] = "scheduled"
                            it["error"] = ""
                            if float(it.get("scheduled_ts") or 0) <= time.time():
                                it["scheduled_ts"] = time.time() + 120.0
                                it["scheduled_human"] = time.strftime("%m-%d %H:%M", time.localtime(it["scheduled_ts"]))
                            found = dict(it)
                            break
                    if found is None:
                        res = {"ok": False, "error": f"Schedule item '{item_id}' not found"}
                    else:
                        block7_publisher.save_schedule(items)
                        res = {"ok": True, "item": found}
            if res.get("ok"):
                append_event("ok", f"Block 7 re-queued Reel '{item_id}' for retry")
            self._send_json(HTTPStatus.OK, {"ok": bool(res.get("ok")), "result": res, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/block7/update-item":
            item_id = str(body.get("id") or body.get("item_id") or "").strip()
            upd_fn = getattr(block7_publisher, "update_scheduled_reel", None) or getattr(block7_publisher, "update_schedule_item", None)
            if callable(upd_fn):
                cap_arg = str(body["caption"]) if ("caption" in body and body["caption"] is not None) else None
                ts_raw = body.get("scheduled_for") if "scheduled_for" in body else body.get("scheduled_ts")
                ts_arg = float(ts_raw) if ts_raw is not None else None
                pk_arg = str(body["page_key"]) if ("page_key" in body and body["page_key"]) else None
                res = upd_fn(item_id, caption=cap_arg, scheduled_for=ts_arg, page_key=pk_arg)
            else:
                if not item_id:
                    res = {"ok": False, "error": "id is required"}
                else:
                    items = block7_publisher.load_schedule()
                    found = None
                    for it in items:
                        if str(it.get("id") or "") == item_id:
                            if "caption" in body and body["caption"] is not None:
                                it["caption"] = str(body["caption"]).strip()
                            if "scheduled_ts" in body and body["scheduled_ts"] is not None:
                                it["scheduled_ts"] = float(body["scheduled_ts"])
                                it["scheduled_human"] = time.strftime("%m-%d %H:%M", time.localtime(it["scheduled_ts"]))
                            if "page_key" in body and body["page_key"]:
                                it["page_key"] = str(body["page_key"]).strip().lower()
                            found = dict(it)
                            break
                    if found is None:
                        res = {"ok": False, "error": f"Schedule item '{item_id}' not found"}
                    else:
                        block7_publisher.save_schedule(items)
                        res = {"ok": True, "item": found}
            if res.get("ok"):
                append_event("ok", f"Block 7 updated schedule item '{item_id}'")
            self._send_json(HTTPStatus.OK, {"ok": bool(res.get("ok")), "result": res, "block7": block7_publisher.collect_block7_status()})
            return
        if path == "/api/v1/alerts/config":
            saved = save_alerts_config(body if isinstance(body, dict) else {})
            append_event("ok", f"Updated alerts configuration (enabled={saved['enabled']})")
            self._send_json(HTTPStatus.OK, {"ok": True, "config": _public_alerts_config(saved)})
            return
        if path == "/api/v1/alerts/test":
            res = send_test_alert(str(body.get("message") or ""))
            append_event("ok" if res.get("ok") else "warn", f"Sent test alert (ok={res.get('ok')})")
            self._send_json(HTTPStatus.OK, res)
            return
        if path == "/api/v1/block10/emergency-stop":
            res = block10_safety.emergency_stop_all(
                reason=str(body.get("reason") or "Manual Emergency Kill-Switch"),
                on_event=append_event,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block10": block10_safety.collect_block10_status(collect_runtime_snapshot(False))})
            return
        if path == "/api/v1/block10/resume-all":
            res = block10_safety.resume_all_loops(
                include_autopilot=bool(body.get("include_autopilot", True)),
                on_event=append_event,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block10": block10_safety.collect_block10_status(collect_runtime_snapshot(False))})
            return
        if path == "/api/v1/block10/toggle-loop":
            res = block10_safety.toggle_single_loop(
                loop_id=str(body.get("loop_id") or ""),
                enabled=bool(body.get("enabled", False)),
                on_event=append_event,
            )
            self._send_json(HTTPStatus.OK, {"result": res, "block10": block10_safety.collect_block10_status(collect_runtime_snapshot(False))})
            return
        if path == "/api/v1/block10/run-audit":
            res = block10_safety.run_full_safety_audit()
            append_event("ok" if res["ok"] else "warn", f"Block 10 Safety Audit: {res['passed']}/{res['total']} checks passed ({res['latency_ms']} ms)")
            self._send_json(HTTPStatus.OK, {"result": res, "block10": block10_safety.collect_block10_status(collect_runtime_snapshot(False))})
            return
        if path == "/api/v1/block10/prune-storage":
            res = block6_factory.prune_storage_hygiene(force=bool(body.get("force", True)))
            if int(res.get("deleted_count") or 0) > 0:
                append_event("ok", f"Block 10 Storage Prune freed {res.get('freed_mb', 0)} MB ({res['deleted_count']} files)")
            else:
                append_event("ok", f"Block 10 Storage Prune: {res.get('reason') or '0 stale files removed'}")
            self._send_json(HTTPStatus.OK, {"result": res, "block10": block10_safety.collect_block10_status(collect_runtime_snapshot(False))})
            return
        if path == "/api/v1/block10/acknowledge-locked":
            ack_fn = getattr(engagement_ledger, "acknowledge_locked_items", None) if engagement_ledger is not None else None
            if not callable(ack_fn):
                res = {"ok": False, "error": "engagement_ledger unavailable"}
            else:
                raw_ids = body.get("item_ids")
                item_ids = [int(x) for x in raw_ids] if isinstance(raw_ids, list) else None
                note = str(body.get("note") or "Human reviewed — permanently closed against auto-retry").strip()
                res = ack_fn(item_ids=item_ids, note=note)
            if res.get("ok"):
                append_event(
                    "ok",
                    f"Block 10 acknowledged {res.get('acknowledged', 0)} unconfirmed lock(s) -> reviewed_locked",
                )
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": bool(res.get("ok")),
                    "result": res,
                    "block10": block10_safety.collect_block10_status(collect_runtime_snapshot(False)),
                },
            )
            return
        if path == "/api/v1/block11/probe-fleet":
            res = block11_fleet.probe_all_fleet_nodes()
            append_event("ok", f"Block 11 probed fleet: {res['online']} online, {res['offline']} offline, {res['slots']} ready slots")
            self._send_json(HTTPStatus.OK, {"result": res, "block11": block11_fleet.collect_block11_status()})
            return
        if path == "/api/v1/block11/register-node":
            res = block11_fleet.register_fleet_node(
                name=str(body.get("name") or ""),
                page_name=str(body.get("page_name") or ""),
                page_key=str(body.get("page_key") or ""),
                asset_id=str(body.get("asset_id") or ""),
                bio_link=str(body.get("bio_link") or ""),
                endpoint=str(body.get("endpoint") or ""),
                tailscale_ip=str(body.get("tailscale_ip") or ""),
                public_url=str(body.get("public_url") or ""),
                ssh_host=str(body.get("ssh_host") or ""),
                device_type=str(body.get("device_type") or "android"),
            )
            if res.get("ok"):
                append_event("ok", f"Block 11 registered fleet node: {res['node']['name']} [{res['node']['device_type']}] ({res['node']['page_name']})")
            self._send_json(HTTPStatus.OK, {"result": res, "block11": block11_fleet.collect_block11_status()})
            return
        if path == "/api/v1/block11/remove-node":
            res = block11_fleet.remove_fleet_node(str(body.get("node_id") or ""))
            self._send_json(HTTPStatus.OK, {"result": res, "block11": block11_fleet.collect_block11_status()})
            return
        if path == "/api/v1/block11/provision-cmd":
            res = block11_fleet.build_provision_blueprint(
                page_key=str(body.get("page_key") or "carlos"),
                page_name=str(body.get("page_name") or "Carlos Rutina Real"),
                asset_id=str(body.get("asset_id") or ""),
                bio_link=str(body.get("bio_link") or ""),
                adb_serial=str(body.get("adb_serial") or "<PHONE_ADB_IP:5555>"),
                ssh_host=str(body.get("ssh_host") or ""),
                device_type=str(body.get("device_type") or "android"),
            )
            self._send_json(HTTPStatus.OK, {"result": res})
            return
        if path == "/api/v1/block12/sync":
            services, meta = probe_all_services()
            d_state = block12_chronicle.observe_state_deltas(services=services, meta=meta, battery=read_battery(force=False))
            d_econ = block12_chronicle.sync_economic_and_delivery_deltas()
            win = str(body.get("window") or "7d")
            self._send_json(
                HTTPStatus.OK,
                {
                    "result": {"ok": True, "state_deltas": len(d_state), **d_econ},
                    "block12": block12_chronicle.collect_block12_status(window=win),
                },
            )
            return
        if path == "/api/v1/block14/workspace":
            res = block14_client_portal.upsert_workspace(
                slug=str(body.get("slug") or ""),
                brand_name=str(body.get("brand_name") or ""),
                subtitle=str(body.get("subtitle") or ""),
                niche=str(body.get("niche") or ""),
                token=str(body.get("token") or ""),
                peer_nodes=body.get("peer_nodes") if isinstance(body.get("peer_nodes"), list) else None,
                include_local=bool(body.get("include_local", True)),
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/block14/notes/reply":
            res = block14_client_portal.add_note_reply(
                slug=str(body.get("slug") or "rootation"),
                note_id=str(body.get("note_id") or ""),
                body=str(body.get("body") or ""),
                author_name=str(body.get("author_name") or "Studio Team"),
                role="studio",
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/block14/notes/status":
            res = block14_client_portal.update_note_status(
                slug=str(body.get("slug") or "rootation"),
                note_id=str(body.get("note_id") or ""),
                status=str(body.get("status") or ""),
            )
            self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
            return
        if path == "/api/v1/block12/note":
            title = str(body.get("title") or "").strip()
            summary = str(body.get("summary") or "").strip()
            blk = int(body.get("block") or 0)
            sev = str(body.get("severity") or "info")
            if not title:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Note title is required"})
                return
            rec = block12_chronicle.record(
                block=blk,
                category="note",
                severity=sev,
                event_code="OWNER_NOTE",
                actor="owner",
                title=title,
                summary=summary or title,
                context={"pinned_by": "owner"},
            )
            self._send_json(
                HTTPStatus.OK,
                {"result": rec, "block12": block12_chronicle.collect_block12_status(window=str(body.get("window") or "7d"))},
            )
            return
        if path == "/api/v1/block12/resolve":
            eid = int(body.get("id") or 0)
            note = str(body.get("note") or "Marked resolved by owner")
            res = block12_chronicle.resolve_event(eid, note)
            self._send_json(
                HTTPStatus.OK,
                {"result": res, "block12": block12_chronicle.collect_block12_status(window=str(body.get("window") or "7d"))},
            )
            return
        if path == "/api/v1/setup/tunnel-config":
            cfg = pc_tunnel_setup.save_tunnel_config(body if isinstance(body, dict) else {})
            proxy_url = pc_tunnel_setup.build_proxy_url(cfg)
            append_event(
                "ok" if cfg.get("enabled") else "warn",
                f"Setup Wizard updated 4G Tunnel: enabled={cfg.get('enabled')}, mode={cfg.get('mode')}, transport={cfg.get('phone_transport')}, proxy={proxy_url or 'direct'}",
            )
            self._send_json(HTTPStatus.OK, {"result": cfg, "setup": pc_tunnel_setup.collect_setup_status()})
            return
        if path == "/api/v1/setup/test-tunnel":
            res = pc_tunnel_setup.test_tunnel_ip()
            append_event(res.get("level", "warn"), f"4G Tunnel leak check: {res.get('message')}")
            self._send_json(HTTPStatus.OK, {"result": res, "setup": pc_tunnel_setup.collect_setup_status()})
            return
        if path == "/api/v1/setup/open-browser":
            target = str(body.get("target") or "facebook")
            res = pc_tunnel_setup.open_setup_browser(target)
            append_event("ok" if res.get("ok") else "warn", f"Setup Wizard open-browser ({target}): {res.get('message')}")
            self._send_json(HTTPStatus.OK, {"result": res, "setup": pc_tunnel_setup.collect_setup_status()})
            return
        if path == "/api/v1/setup/verify-facebook":
            page_key = str(body.get("page_key") or "")
            res = pc_tunnel_setup.verify_facebook_setup(page_key)
            append_event("ok" if res.get("ok") else "warn", f"Setup Wizard Facebook verify: {res.get('message')}")
            self._send_json(HTTPStatus.OK, {"result": res, "setup": pc_tunnel_setup.collect_setup_status()})
            return
        if path == "/api/v1/setup/verify-flow":
            res = pc_tunnel_setup.verify_flow_setup()
            append_event("ok" if res.get("ok") else "warn", f"Setup Wizard Flow verify: {res.get('message')}")
            self._send_json(HTTPStatus.OK, {"result": res, "setup": pc_tunnel_setup.collect_setup_status()})
            return
        if path == "/api/v1/setup/activate":
            res = block10_safety.resume_all_loops(include_autopilot=True, on_event=append_event)
            append_event("ok", "Quick Setup Wizard completed — Node activated 24/7")
            self._send_json(HTTPStatus.OK, {"result": res, "setup": pc_tunnel_setup.collect_setup_status()})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown action: {path}"})

    def do_PUT(self) -> None:
        path, query = self._norm_path()
        if not self._require_auth():
            return
        invalidate_runtime_cache()
        if path == "/api/v1/guards":
            body = self._read_json_body()
            current = load_guards()
            changed: list[str] = []
            for k in DEFAULT_GUARDS:
                if k in body and bool(body[k]) != current[k]:
                    current[k] = bool(body[k])
                    changed.append(f"{k}={'ON' if current[k] else 'OFF'}")
            saved = save_guards(current)
            if "keep_screen_awake" in body:
                apply_wake_lock(saved["keep_screen_awake"])
            if changed:
                append_event("ok", "Updated 24/7 guard rules: " + ", ".join(changed))
            self._send_json(HTTPStatus.OK, {"ok": True, "guards": saved, "runtime": collect_runtime_snapshot(False)})
            return
        if path == "/api/v1/block3/pause":
            body = self._read_json_body()
            pk = str(body.get("page_key") or "").strip()
            paused = block3_closer.set_closer_paused(bool(body.get("paused", True)))
            append_event("warn" if paused else "ok", f"Block 3 Closer master switch -> {'PAUSED (safe)' if paused else 'ACTIVE'}")
            self._send_json(HTTPStatus.OK, {"ok": True, "paused": paused, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block3/auto-config":
            body = self._read_json_body()
            pk = str(body.get("page_key") or "").strip()
            cfg = block3_closer.save_auto_config(body)
            append_event("ok", f"Updated Auto-Closer config: every {cfg['sweep_interval_sec']//60}m, score>={cfg['min_score']}, max {cfg['max_per_sweep']}/sweep")
            self._send_json(HTTPStatus.OK, {"ok": True, "config": cfg, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block3/profile":
            body = self._read_json_body()
            pk = str(body.get("page_key") or "").strip()
            res = buyer_memory.update_buyer_profile_manual(
                str(body.get("buyer_name") or ""),
                persona_id=body.get("persona_id"),
                city_state=body.get("city_state"),
                handling_guide=body.get("handling_guide"),
                notes=body.get("notes") if isinstance(body.get("notes"), list) else None,
                profile_bio=body.get("profile_bio"),
                human_mute_minutes=int(body["human_mute_minutes"]) if "human_mute_minutes" in body else None,
            )
            if res.get("ok"):
                append_event("ok", f"Updated Buyer Memory Dossier for {body.get('buyer_name')}")
            self._send_json(HTTPStatus.OK, {"result": res, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        if path == "/api/v1/block3/persona":
            body = self._read_json_body()
            pk = str(body.get("page_key") or "").strip()
            res = buyer_memory.update_persona_playbook(
                str(body.get("persona_id") or ""),
                str(body.get("playbook_prompt") or ""),
                hook_angle=body.get("hook_angle"),
            )
            if res.get("ok"):
                append_event("ok", f"Updated Persona Playbook: {body.get('persona_id')}")
            self._send_json(HTTPStatus.OK, {"result": res, "block3": _call_with_optional_page_key(block3_closer.collect_block3_status, pk)})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown PUT path: {path}"})

    def do_DELETE(self) -> None:
        path, query = self._norm_path()
        if not self._require_auth():
            return
        invalidate_runtime_cache()
        if path == "/api/v1/events":
            clear_events()
            self._send_json(HTTPStatus.OK, {"ok": True, "events": read_events(50)})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown DELETE path: {path}"})


def main() -> None:
    ensure_data_dir()
    ensure_auth_config()
    guards = load_guards()
    save_guards(guards)
    if guards.get("keep_screen_awake"):
        apply_wake_lock(True)
    try:
        block12_chronicle.ensure_initial_backfill()
    except Exception as e:
        append_event("fault", f"Boot chronicle backfill failed: {str(e)[:160]}")
    try:
        _sweep_boot = getattr(engagement_ledger, "sweep_stale_sending_on_boot", None) if engagement_ledger is not None else None
        if callable(_sweep_boot):
            swept = _sweep_boot(max_age_sec=0.0)
            if swept:
                append_event("warn", f"Boot sweep locked {swept} stale mid-send item(s) as unconfirmed_locked")
        _reconcile_boot = getattr(engagement_ledger, "reconcile_duplicate_rows", None) if engagement_ledger is not None else None
        if callable(_reconcile_boot):
            rec = _reconcile_boot()
            if rec.get("rows_removed") or rec.get("dm_ghosts_resolved"):
                append_event(
                    "ok",
                    f"Boot ledger dedupe collapsed {rec.get('groups_collapsed', 0)} group(s) "
                    f"(-{rec.get('rows_removed', 0)} dup rows, {rec.get('dm_ghosts_resolved', 0)} DM ghosts closed)",
                )
    except Exception as e:
        append_event("fault", f"Boot engagement sweep failed: {str(e)[:160]}")
    try:
        recovered = block7_publisher.recover_stale_publishing(max_age_sec=0.0)
        if recovered:
            append_event("warn", f"Boot recovery reset {recovered} stale publishing Reel(s) to scheduled")
    except Exception as e:
        append_event("fault", f"Boot publisher recovery failed: {str(e)[:160]}")
    try:
        bf = buyer_memory.backfill_funnel_stages()
        if bf.get("updated"):
            append_event("ok", f"Boot Block 3 funnel backfill synced {bf['updated']}/{bf['scanned']} buyer stages")
    except Exception as e:
        append_event("fault", f"Boot funnel backfill failed: {str(e)[:160]}")
    append_event("ok", f"Station Node Control {APP_VERSION} started on :{PORT} (24/7 standalone mode)")

    if os.environ.get("NODE_CONTROL_DISABLE_WATCHDOG") != "1":
        t = threading.Thread(target=watchdog_loop, daemon=True, name="block1-watchdog")
        t.start()
        t_auto = threading.Thread(
            target=block3_closer.auto_closer_daemon_loop,
            kwargs={"on_event": append_event},
            daemon=True,
            name="block3-auto-closer",
        )
        t_auto.start()
        t_b4 = threading.Thread(
            target=block4_comments.auto_comments_daemon_loop,
            kwargs={"on_event": append_event},
            daemon=True,
            name="block4-auto-comments",
        )
        t_b4.start()
        t_b7 = threading.Thread(
            target=block7_publisher.auto_publisher_daemon_loop,
            kwargs={"on_event": append_event},
            daemon=True,
            name="block7-auto-publisher",
        )
        t_b7.start()
        t_b8 = threading.Thread(
            target=block8_insights.auto_telemetry_daemon_loop,
            kwargs={"on_event": append_event},
            daemon=True,
            name="block8-auto-telemetry",
        )
        t_b8.start()
        t_b9 = threading.Thread(
            target=block9_strategist.autopilot_daemon_loop,
            kwargs={"on_event": append_event},
            daemon=True,
            name="block9-full-autopilot",
        )
        t_b9.start()

    server = ThreadingHTTPServer((HOST, PORT), NodeControlHandler)
    print(f"[node-control] listening on http://{HOST}:{PORT} (node={NODE_NAME}, page={NODE_PAGE_NAME})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
