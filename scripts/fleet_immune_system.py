#!/usr/bin/env python3
"""
fleet_immune_system.py — M40B Tier-0 Self-Healing OS Daemon (0 LLM tokens)

Upgrades overnight_guardian.py into a production-grade, circuit-breaker-protected
deterministic self-healing daemon with persistent incident telemetry and MTTR tracking.

Modules:
  1. SSH Reverse Tunnel Healer (:8800/:8805/:8807 -> pc2-node)
  2. Phone 4-Layer Immune Healer (P1, P2, P4):
     - GeckoView (:19827) USB-ADB relaunch or P0 GECKO_DOWN_NO_USB
     - Node-Control (:19840) / Pocket AI (:19830) restart via start.sh
     - Thermal Kill-Switch Safe Auto-Resume (temp_c <= 39.5, not .closer_paused, include_autopilot=False)
     - Stale .closer_paused (>90m) P1 detector (STALE_WARMUP_LOCK)
     - Phone #2 Wi-Fi Hard-Lock Guard (wifi_on == 0; P0 P2_WIFI_BREACH if non-zero)
     - Phone & Mac Disk (<15% free) / Log Bloat (>100MB) guard & safe rotation/truncation
  3. Local Dashboard Services Guard (:8800, :8805, :8807 + Sentinel degradation thresholds)
  4. Zero-Click Attribution (morocco_dev_clicks == 280) & Read-Only BuyBox Canary Guard
  5. Circuit-Breaker & Anti-Thrash State Machine (max 3 heals / 60m -> CIRCUIT_OPEN)
  6. Append-Only Incident/MTTR Ledger (data/immune_incidents.jsonl) + Live Snapshot (plans/immune_status.json)

Hard Locks:
  - Zero affiliate/shortlink clicks (NEVER opens/curls/HEADs linktw.in, linktwin.co, amazon.com).
  - NEVER enables Wi-Fi on P2.
  - --dry-run performs read-only probes with zero mutations to phones, tunnels, logs, or state files.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

def _is_station_repo_root(path: Path) -> bool:
    return (path / "apps" / "node-control").is_dir() and (path / "scripts" / "pc2_station.py").is_file()


def _resolve_default_root() -> Path:
    env_root = (os.environ.get("STATION_ROOT") or "").strip()
    if env_root:
        return Path(env_root).resolve()
    candidate = Path(__file__).resolve().parents[1]
    if _is_station_repo_root(candidate):
        return candidate
    known_workspace = Path("/Users/rocket/Downloads/Station v2")
    if _is_station_repo_root(known_workspace):
        return known_workspace
    cwd = Path.cwd().resolve()
    if _is_station_repo_root(cwd):
        return cwd
    return candidate


ROOT_DIR = _resolve_default_root()

DEFAULT_INCIDENTS_PATH = ROOT_DIR / "data" / "immune_incidents.jsonl"
DEFAULT_BREAKER_PATH = ROOT_DIR / "data" / "immune_circuit_breaker.json"
DEFAULT_STATUS_PATH = ROOT_DIR / "plans" / "immune_status.json"
DEFAULT_ALERTS_PATH = ROOT_DIR / "plans" / "immune_alerts.json"
DEFAULT_SSH_STATE_PATH = ROOT_DIR / "data" / "immune_ssh_state.json"

DEFAULT_SENTINEL_JSON = ROOT_DIR / "fleet-sentinel" / "latest_status.json"
DEFAULT_PERF_JSON = ROOT_DIR / "fleet-performance-viewer" / "data" / "dashboard_payload.json"
DEFAULT_CANARY_JSONL = ROOT_DIR / "apps" / "node-control" / "data" / "asin_canary_history.jsonl"
DEFAULT_AB_STATUS_JSON = ROOT_DIR / "plans" / "ab_hormozi_voss_status.json"
DEFAULT_CRM_SNAPSHOT_JSON = ROOT_DIR / "plans" / "buyer_crm_fleet_snapshot.json"
DEFAULT_SNAPSHOTS_JSONL = ROOT_DIR / "fleet-performance-viewer" / "data" / "snapshots.jsonl"
DEFAULT_CEO_TELEMETRY_JSON = ROOT_DIR / "plans" / "ceo_unified_telemetry.json"

TUNNEL_PORTS = (8800, 8805, 8807)
TUNNEL_PATTERN = "8800:127.0.0.1:8800"
EXPECTED_MA_DEV_CLICKS = 280
THERMAL_RESUME_MAX_C = 39.5
STALE_WARMUP_LOCK_MIN = 90.0
STUCK_PUBLISHING_MAX_MIN = 15.0
SNAPSHOTS_STALE_MAX_MIN = 45.0
CEO_TELEMETRY_STALE_MAX_MIN = 90.0
SSH_RETRY_BACKOFF_SEC = 3.0
DISK_FREE_MIN_PCT = 15.0
LOG_BLOAT_MAX_BYTES = 100 * 1024 * 1024  # 100 MB
POCKET_AI_FALLBACK_MAX_PCT = 25.0
POCKET_AI_LATENCY_MAX_MS = 5000.0
POCKET_AI_WINDOW_MIN_SAMPLES = 5
POCKET_AI_RESTART_24H_MAX = 10
NUDGE_BREAKER_24H_MAX = 100
UNANSWERED_DM_AGE_MAX_MIN = 120.0
UNANSWERED_DMS_P0_THRESHOLD = 20
VOICE_NOTE_UNHANDLED_MIN = 30.0
QUEUE_STARVATION_MIN_MP4S = 10
QUEUE_STARVATION_MIN_RUNWAY_DAYS = 3.0
QUEUE_STARVATION_MIN_NUDGE_CANDS = 20
HEADER_LOCK_STUCK_MAX_SEC = 7200.0
PHONE_BATTERY_LOW_PCT = 35.0
SSH_UNREACHABLE_MAX_MIN = 15.0
MIN_GECKOVIEW_VERSION = (3, 1, 4)

LEGACY_50_SLUGS = frozenset({"pjciir", "cxwbts", "dfmzia", "xotpew", "ftfrke", "quiytx"})
_VOICE_NOTE_MARKER_RE = re.compile(
    r"(?:sent\s+a\s+voice\s+message|nota\s+de\s+voz|audioclip|mensaje\s+de\s+voz|envi[oó]\s+un\s+mensaje\s+de\s+voz|sent\s+an\s+audio)",
    re.IGNORECASE,
)
BREAKER_WINDOW_SEC = 3600.0
BREAKER_MAX_HEALS = 3
BREAKER_COOLDOWN_SEC = 3600.0

FORBIDDEN_URL_TOKENS = ("linktw.in", "linktwin.co", "amazon.com")

PHONE_SPECS: tuple[dict[str, Any], ...] = (
    {
        "label": "P1",
        "host": "jazolino-s20fe",
        "usb_serial": "RFCR708JM5A",
        "asset_id": "1538603465993151",
        "wifi_hard_lock": False,
    },
    {
        "label": "P2",
        "host": "jazolino-phone2",
        "usb_serial": "XOPBNJS4LZNB6LIV",
        "asset_id": "1411160392088530",
        "wifi_hard_lock": True,
    },
    {
        "label": "P4",
        "host": "jazolino-phone4",
        "usb_host": "jazolino-phone4-usb",
        "usb_serial": "1575037617061741",
        "asset_id": "1474568512411528",
        "wifi_hard_lock": True,
    },
)

_REMOTE_PHONE_PROBE_PY = r"""
import json, os, shutil, time, urllib.request
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
home = os.path.expanduser("~")
nc_dir = os.path.join(home, "station-node-control")
data_dir = os.path.join(nc_dir, "data")
res = {"ssh_ok": True}

for name, url in [
    ("nc", "http://127.0.0.1:19840/health"),
    ("ai", "http://127.0.0.1:19830/health"),
    ("gv", "http://127.0.0.1:19827/health"),
]:
    try:
        r = op.open(url, timeout=4)
        body = r.read().decode(errors="replace")
        res[name] = (r.status == 200)
        if name == "nc":
            try:
                j = json.loads(body)
                hw = j.get("hw_gates") or {}
                res["temp_c"] = hw.get("temp_c")
                res["halted"] = bool(hw.get("emergency_halted"))
            except Exception:
                pass
        elif name == "ai":
            try:
                aj = json.loads(body)
                last_err = str(aj.get("last_error") or "").lower()
                consec_fail = int(aj.get("consecutive_failures") or 0)
                c_ready = bool(aj.get("cookies_ready"))
                ai_mode = str(aj.get("mode") or "").lower()
                res["pocket_ai_mode"] = ai_mode
                if (
                    bool(aj.get("cookies_expired_guest_fallback"))
                    or (c_ready and ai_mode == "guest")
                    or (
                        (consec_fail >= 1 or not c_ready)
                        and any(tok in last_err for tok in ("missing snlm0e", "cookies expired", "cookies missing"))
                    )
                ):
                    res["pocket_ai_cookie_expired"] = True
            except Exception:
                pass
    except Exception:
        res[name] = False

try:
    pr = op.open("http://127.0.0.1:19827/ping", timeout=4)
    pj = json.loads(pr.read().decode(errors="replace"))
    res["gv_version"] = pj.get("version")
    res["installer_package"] = pj.get("installer_package")
    res["ota_unattended_eligible"] = pj.get("ota_unattended_eligible")
except Exception:
    pass

try:
    b4 = json.load(open(os.path.join(data_dir, "block4_auto.json")))
    res["b4_paused"] = bool(b4.get("paused"))
except Exception:
    res["b4_paused"] = False

lock_path = os.path.join(data_dir, ".closer_paused")
res["warmup_lock"] = os.path.exists(lock_path)
if res["warmup_lock"]:
    try:
        res["warmup_lock_age_min"] = round((time.time() - os.path.getmtime(lock_path)) / 60.0, 2)
    except Exception:
        res["warmup_lock_age_min"] = 0.0
else:
    res["warmup_lock_age_min"] = 0.0

try:
    b10 = json.load(open(os.path.join(data_dir, "block10_safety_state.json")))
    res["halt_reason"] = str(b10.get("halt_reason") or "")
    if "emergency_halted" in b10 and not res.get("halted"):
        res["halted"] = bool(b10.get("emergency_halted"))
except Exception:
    res["halt_reason"] = ""

try:
    du = shutil.disk_usage(home)
    res["disk_free_pct"] = round((du.free / du.total) * 100.0, 2) if du.total else 100.0
    res["disk_free_gib"] = round(du.free / (1024 ** 3), 2)
except Exception:
    res["disk_free_pct"] = None

large_logs = []
for base in (nc_dir, os.path.join(home, ".station", "logs")):
    if os.path.isdir(base):
        for fn in sorted(os.listdir(base)):
            if ".log" in fn:
                fp = os.path.join(base, fn)
                if os.path.isfile(fp):
                    sz = os.path.getsize(fp)
                    if sz > 100 * 1024 * 1024:
                        large_logs.append({
                            "path": fp,
                            "size_bytes": sz,
                            "size_mb": round(sz / (1024 * 1024), 2),
                            "rotated": not fn.endswith(".log"),
                        })
res["large_logs"] = large_logs

# M40A-P0-02 & M40A-P1-02: Pocket AI restart storms & direct_dm_nudge Header-Lock spam
res["pocket_ai_restarts_24h"] = 0
res["pocket_ai_restarts_total"] = 0
res["nudge_header_lock_24h"] = 0
res["nudge_header_lock_total"] = 0
fr_db = os.path.join(data_dir, "flight_recorder.db")
if os.path.isfile(fr_db):
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{fr_db}?mode=ro", uri=True, timeout=2.0)
        cutoff = time.time() - 86400.0
        row_ai = conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN COALESCE(last_seen_ts, ts) >= ? THEN occurrences ELSE 0 END), 0), "
            "COALESCE(SUM(occurrences), 0) FROM chronicle_events "
            "WHERE (title LIKE '%pocket_ai%' OR summary LIKE '%pocket_ai%') "
            "AND (event_code LIKE '%WATCHDOG%' OR category = 'heal')",
            (cutoff,),
        ).fetchone()
        if row_ai:
            res["pocket_ai_restarts_24h"] = int(row_ai[0] or 0)
            res["pocket_ai_restarts_total"] = int(row_ai[1] or 0)
        row_nudge = conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN COALESCE(last_seen_ts, ts) >= ? THEN occurrences ELSE 0 END), 0), "
            "COALESCE(SUM(occurrences), 0) FROM chronicle_events "
            "WHERE summary LIKE '%HEADER-LOCK ABORT%' OR summary LIKE '%direct_dm_nudge%'",
            (cutoff,),
        ).fetchone()
        if row_nudge:
            res["nudge_header_lock_24h"] = int(row_nudge[0] or 0)
            res["nudge_header_lock_total"] = int(row_nudge[1] or 0)
        conn.close()
    except Exception:
        pass

cb_path = os.path.join(data_dir, "circuit_breakers.json")
header_lock_breaker_stuck_sec = 0.0
if os.path.isfile(cb_path):
    try:
        cb = json.load(open(cb_path))
        res["node_breakers_tripped"] = int(cb.get("tripped_count") or 0)
        channels = cb.get("channels") if isinstance(cb.get("channels"), dict) else cb
        if isinstance(channels, dict):
            for ch_name, ch_val in channels.items():
                if not isinstance(ch_val, dict):
                    continue
                low_ch = str(ch_name).lower()
                if "nudge" in low_ch or "header" in low_ch:
                    is_open = bool(ch_val.get("open") or ch_val.get("tripped") or (float(ch_val.get("open_until") or 0.0) > time.time()))
                    if is_open:
                        since_ts = float(ch_val.get("tripped_at") or ch_val.get("opened_at") or ch_val.get("updated_at") or 0.0)
                        if since_ts > 0.0:
                            header_lock_breaker_stuck_sec = max(header_lock_breaker_stuck_sec, max(0.0, time.time() - since_ts))
    except Exception:
        pass
res["header_lock_breaker_stuck_sec"] = round(header_lock_breaker_stuck_sec, 1)

# M49 Outcome Tripwire Metrics (read-only SQLite + FS + battery)
import re as _re
import sqlite3 as _sqlite3
import subprocess as _subproc
import sys as _sys

_now_m49 = time.time()
rdir = os.environ.get("ROOTATION_DIR") or ""
if not rdir:
    for _cand in (
        os.path.join(home, "rootation-phone4"),
        os.path.join(home, "rootation-phone2"),
        os.path.join(home, "rootation"),
    ):
        if os.path.isdir(_cand):
            rdir = _cand
            break
rdir = rdir or os.path.join(home, "rootation")

# 1 & 2. C2DM_DELIVERY_DROP (6h) & REPEAT_FAILURE_LOOP (24h)
res["c2dm_attempts_6h"] = 0
res["c2dm_replied_6h"] = 0
res["repeat_failure_buyers"] = []
el_db = os.path.join(data_dir, "engagement_ledger.db")
if os.path.isfile(el_db):
    try:
        _ec = _sqlite3.connect(f"file:{el_db}?mode=ro", uri=True, timeout=2.0)
        _r6 = _ec.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN outcome='replied' THEN 1 ELSE 0 END), 0) "
            "FROM engagement_attempts WHERE channel='c2dm' AND created_at >= ?",
            (_now_m49 - 6.0 * 3600.0,),
        ).fetchone()
        if _r6:
            res["c2dm_attempts_6h"] = int(_r6[0] or 0)
            res["c2dm_replied_6h"] = int(_r6[1] or 0)
        _rows24 = _ec.execute(
            "SELECT page_key, channel, actor_name, outcome FROM engagement_attempts "
            "WHERE created_at >= ? ORDER BY created_at DESC",
            (_now_m49 - 86400.0,),
        ).fetchall()
        _streaks = {}
        _done = set()
        for _pk, _ch, _act, _out in _rows24:
            _k = (str(_pk or ""), str(_ch or ""), str(_act or ""))
            if _k in _done or not _act:
                continue
            if _out in ("lint_blocked", "aborted_pre_submit"):
                _cnt, _last = _streaks.get(_k, (0, _out))
                _streaks[_k] = (_cnt + 1, _last)
            else:
                _done.add(_k)
        for (_pk, _ch, _act), (_cnt, _last) in _streaks.items():
            if _cnt >= 3:
                res["repeat_failure_buyers"].append({
                    "page_key": _pk,
                    "channel": _ch,
                    "actor_name": _act,
                    "consecutive_failures": _cnt,
                    "last_outcome": _last,
                })
        _ec.close()
    except Exception:
        pass

# 3 & 4. UNANSWERED_DM_AGING (>2h) & VOICE_NOTE_UNHANDLED (>30m) + eligible_nudge_candidates
res["unanswered_dms_total"] = 0
res["unanswered_over_2h_count"] = 0
res["oldest_unanswered_dm_age_min"] = 0.0
res["unhandled_voice_notes"] = []
res["eligible_nudge_candidates"] = 0
bm_db = os.path.join(data_dir, "buyer_memory.db")
if os.path.isdir(nc_dir) and nc_dir not in _sys.path:
    _sys.path.insert(0, nc_dir)
try:
    _nh = json.loads(op.open("http://127.0.0.1:19840/api/v1/health", timeout=3).read().decode())
    _hdb = str(_nh.get("db_path") or "")
    if _hdb and os.path.isfile(_hdb):
        bm_db = _hdb
except Exception:
    pass
if not os.path.isfile(bm_db) or bm_db.endswith("buyer_memory.db"):
    try:
        import block3_closer as _b3c
        _state_db = str(getattr(_b3c, "STATE_DB", "") or "")
        if _state_db and os.path.isfile(_state_db):
            bm_db = _state_db
    except Exception:
        pass
if os.path.isfile(bm_db):
    try:
        import buyer_memory as _bm
        _aud = _bm.count_unanswered_dm_threads("all", db_path=bm_db, now=_now_m49, exclude_manychat=True)
        res["unanswered_dms_total"] = int(_aud.get("unanswered_dms_total") or 0)
        _over_2h = 0
        _max_age_m = 0.0
        for _b in _aud.get("buyers") or []:
            _ts = float(_b.get("last_inbound_ts") or 0.0)
            if _ts > 0.0:
                _am = max(0.0, (_now_m49 - _ts) / 60.0)
                if _am > _max_age_m:
                    _max_age_m = _am
                if _am > 120.0:
                    _over_2h += 1
        res["unanswered_over_2h_count"] = _over_2h
        res["oldest_unanswered_dm_age_min"] = round(_max_age_m, 1)
        _ncands = _bm.list_nudge_candidates("all", now=_now_m49, db_path=bm_db, include_pre_link_handshake=True)
        res["eligible_nudge_candidates"] = len(_ncands.get("candidates") or [])
    except Exception:
        pass
    try:
        _vn_re = _re.compile(r"(?:sent\s+a\s+voice\s+message|nota\s+de\s+voz|audioclip|mensaje\s+de\s+voz|envi[oó]\s+un\s+mensaje\s+de\s+voz|sent\s+an\s+audio)", _re.I)
        _bc = _sqlite3.connect(f"file:{bm_db}?mode=ro", uri=True, timeout=2.0)
        _vrows = _bc.execute(
            "SELECT m.buyer_key, p.display_name, p.page_key, m.ts, m.body, p.last_outbound_at, p.nudge_dismissed, p.human_muted_until "
            "FROM buyer_messages m JOIN buyer_profiles p ON m.buyer_key = p.buyer_key "
            "WHERE LOWER(m.direction) = 'inbound' AND m.ts <= ? ORDER BY m.ts DESC LIMIT 200",
            (_now_m49 - 1800.0,),
        ).fetchall()
        _seen_vn = set()
        for _bk, _dn, _pk, _mts, _body, _lout, _ndis, _muted in _vrows:
            if _bk in _seen_vn or int(_ndis or 0) == 1 or float(_muted or 0.0) > _now_m49:
                continue
            if not _vn_re.search(str(_body or "")):
                continue
            if float(_mts or 0.0) <= float(_lout or 0.0) + 1.0:
                continue
            _out_after = _bc.execute(
                "SELECT 1 FROM buyer_messages WHERE buyer_key=? AND LOWER(direction)='outbound' AND ts > ? LIMIT 1",
                (_bk, float(_mts or 0.0) + 1.0),
            ).fetchone()
            if _out_after:
                continue
            _seen_vn.add(_bk)
            res["unhandled_voice_notes"].append({
                "buyer_key": _bk,
                "display_name": _dn,
                "page_key": _pk,
                "age_min": round((_now_m49 - float(_mts or 0.0)) / 60.0, 1),
            })
        _bc.close()
    except Exception:
        pass

# 6. QUEUE_STARVATION (ready_to_post MP4s vs block7_schedule runway + safe_nudge_drip liveness)
_rtp_dir = os.path.join(rdir, "ready_to_post")
_mp4_cnt = 0
if os.path.isdir(_rtp_dir):
    for _fn in os.listdir(_rtp_dir):
        if _fn.lower().endswith(".mp4") and not _fn.startswith("._"):
            try:
                if os.path.getsize(os.path.join(_rtp_dir, _fn)) > 100_000:
                    _mp4_cnt += 1
            except Exception:
                pass
res["ready_mp4_count"] = _mp4_cnt

_max_sched_ts = 0.0
_sched_path_m49 = os.path.join(data_dir, "block7_schedule.json")
if os.path.isfile(_sched_path_m49):
    try:
        _sitems = json.load(open(_sched_path_m49))
        if isinstance(_sitems, list):
            for _it in _sitems:
                if isinstance(_it, dict) and str(_it.get("status") or "").lower() in ("scheduled", "mbs_scheduled", "pending", "queued"):
                    _sts = float(_it.get("scheduled_ts") or 0.0)
                    if _sts > _max_sched_ts:
                        _max_sched_ts = _sts
    except Exception:
        pass
if bm_db and os.path.isfile(bm_db):
    try:
        _rc = _sqlite3.connect(f"file:{bm_db}?mode=ro", uri=True, timeout=2.0)
        _rrow = _rc.execute(
            "SELECT MAX(ts) FROM published_reels WHERE mode='mbs_scheduled' AND verified=1 AND ts > ?",
            (_now_m49,),
        ).fetchone()
        _rc.close()
        if _rrow and _rrow[0] and float(_rrow[0]) > _max_sched_ts:
            _max_sched_ts = float(_rrow[0])
    except Exception:
        pass
res["scheduled_runway_days"] = round(max(0.0, (_max_sched_ts - _now_m49) / 86400.0), 2) if _max_sched_ts > _now_m49 else 0.0

_nudge_alive = False
try:
    _pg = _subproc.run(["pgrep", "-f", "[s]afe_nudge_drip.py"], capture_output=True, text=True, timeout=4)
    _nudge_alive = (_pg.returncode == 0 and bool(_pg.stdout.strip()))
except Exception:
    _nudge_alive = False
res["safe_nudge_drip_alive"] = _nudge_alive
res["rootation_dir"] = rdir

# 7. PHONE_POWER_&_SSH (battery_pct + battery_discharging)
_batt_pct = None
_batt_plugged = None
try:
    _nr = op.open("http://127.0.0.1:19840/health", timeout=3)
    _nj = json.loads(_nr.read().decode(errors="replace"))
    _hw = _nj.get("hw_gates") or {}
    if _hw.get("battery_pct") is not None:
        _batt_pct = float(_hw.get("battery_pct"))
    if _hw.get("plugged") is not None:
        _batt_plugged = bool(_hw.get("plugged"))
except Exception:
    pass
if _batt_pct is None:
    try:
        _tb = _subproc.run(["termux-battery-status"], capture_output=True, text=True, timeout=4)
        if _tb.returncode == 0 and _tb.stdout.strip():
            _tbj = json.loads(_tb.stdout)
            if _tbj.get("percentage") is not None:
                _batt_pct = float(_tbj["percentage"])
            _bstat = str(_tbj.get("status") or "").upper()
            _bplug = str(_tbj.get("plugged") or "").upper()
            _batt_plugged = (_bstat in ("CHARGING", "FULL")) or (_bplug not in ("", "UNPLUGGED", "NONE", "UNKNOWN"))
    except Exception:
        pass
res["battery_pct"] = _batt_pct
res["battery_plugged"] = _batt_plugged
res["battery_discharging"] = (False if _batt_plugged is True else (True if _batt_plugged is False else None))

# M42C: Silent-stall detectors (stuck block7 publishing > 15m, stale mbs_publish_tab.lock > TTL)
now_ts = time.time()
stuck_publishing = []
sched_path = os.path.join(data_dir, "block7_schedule.json")
if os.path.isfile(sched_path):
    try:
        sched_items = json.load(open(sched_path))
        if isinstance(sched_items, list):
            for it in sched_items:
                if not isinstance(it, dict) or it.get("status") != "publishing":
                    continue
                ref_ts = None
                for key in ("publishing_started_at", "started_at", "updated_at", "created_at"):
                    val = it.get(key)
                    if isinstance(val, (int, float)) and float(val) > 0:
                        ref_ts = float(val)
                        break
                if ref_ts is None:
                    sts = it.get("scheduled_ts")
                    if isinstance(sts, (int, float)) and 0 < float(sts) <= now_ts:
                        ref_ts = float(sts)
                if ref_ts is None:
                    ref_ts = os.path.getmtime(sched_path)
                age_min = round((now_ts - ref_ts) / 60.0, 2)
                if age_min > 15.0:
                    stuck_publishing.append({
                        "id": str(it.get("id") or ""),
                        "page_key": str(it.get("page_key") or ""),
                        "filename": str(it.get("filename") or ""),
                        "age_min": age_min,
                    })
    except Exception:
        pass
res["stuck_publishing"] = stuck_publishing

stale_mbs_lock = None
mbs_lock_path = os.path.join(data_dir, "mbs_publish_tab.lock")
if os.path.isfile(mbs_lock_path):
    try:
        lk = json.load(open(mbs_lock_path))
        if not isinstance(lk, dict):
            raise ValueError("invalid lock json")
        lk_ts = float(lk.get("ts") or os.path.getmtime(mbs_lock_path))
        ttl_sec = max(1.0, float(lk.get("ttl_sec") or 360.0))
        age_sec = round(now_ts - lk_ts, 1)
        if age_sec > ttl_sec:
            stale_mbs_lock = {
                "path": mbs_lock_path,
                "item_id": str(lk.get("item_id") or ""),
                "pid": lk.get("pid"),
                "ttl_sec": ttl_sec,
                "age_sec": age_sec,
                "corrupt": False,
            }
    except Exception:
        age_sec = round(now_ts - os.path.getmtime(mbs_lock_path), 1)
        if age_sec > 360.0:
            stale_mbs_lock = {
                "path": mbs_lock_path,
                "item_id": "",
                "pid": None,
                "ttl_sec": 360.0,
                "age_sec": age_sec,
                "corrupt": True,
            }
res["stale_mbs_lock"] = stale_mbs_lock

print(json.dumps(res))
"""

_REMOTE_PC2_TUNNEL_PROBE_PY = r"""
import json, socket
ports = [8800, 8805, 8807]
status = {}
for p in ports:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2.0)
    try:
        s.connect(("127.0.0.1", p))
        status[str(p)] = True
    except Exception:
        status[str(p)] = False
    finally:
        s.close()
print(json.dumps({"ok": all(status.values()), "ports": status}))
"""


@dataclass
class ImmuneConfig:
    """Configuration & injectable paths for deterministic testing and live runs."""

    root_dir: Path = ROOT_DIR
    incidents_path: Path = DEFAULT_INCIDENTS_PATH
    breaker_path: Path = DEFAULT_BREAKER_PATH
    status_path: Path = DEFAULT_STATUS_PATH
    alerts_path: Path = DEFAULT_ALERTS_PATH
    sentinel_json_path: Path = DEFAULT_SENTINEL_JSON
    perf_json_path: Path = DEFAULT_PERF_JSON
    canary_jsonl_path: Path = DEFAULT_CANARY_JSONL
    ab_status_json_path: Path = DEFAULT_AB_STATUS_JSON
    crm_snapshot_json_path: Path = DEFAULT_CRM_SNAPSHOT_JSON
    snapshots_jsonl_path: Path | None = None
    ceo_telemetry_json_path: Path | None = None
    ssh_state_path: Path | None = None
    pc2_host: str = "pc2-node"
    mac_log_dirs: tuple[Path, ...] = field(
        default_factory=lambda: (
            ROOT_DIR / "logs",
            Path.home() / ".station" / "logs",
        )
    )
    mac_disk_path: Path = Path("/")

    def __post_init__(self) -> None:
        if self.snapshots_jsonl_path is None:
            self.snapshots_jsonl_path = self.root_dir / "fleet-performance-viewer" / "data" / "snapshots.jsonl"
        if self.ceo_telemetry_json_path is None:
            self.ceo_telemetry_json_path = self.root_dir / "plans" / "ceo_unified_telemetry.json"
        if self.ssh_state_path is None:
            self.ssh_state_path = self.root_dir / "data" / "immune_ssh_state.json"


_SLUG_URL_RE = re.compile(r"https?://(?:www\.)?linktw(?:in\.co|\.in)/([a-z0-9_-]+)", re.IGNORECASE)


def _extract_slug_token(val: Any) -> str:
    txt = str(val or "").strip()
    if not txt:
        return ""
    m = _SLUG_URL_RE.search(txt)
    if m:
        return m.group(1).lower()
    if re.fullmatch(r"[a-z]{5,8}", txt.lower()):
        return txt.lower()
    return ""


def scan_commission_slug_leaks(repo_root: Path) -> list[dict[str, str]]:
    """Scan node-control/*.py, attribution_master_registry.json, and active slug configs for 50% slugs or retired lpsneg."""
    import ast as _ast

    leaks: list[dict[str, str]] = []
    nc_dir = repo_root / "apps" / "node-control"

    def _add(source: str, field: str, slug: str, reason: str) -> None:
        leaks.append({"source": source, "field": field, "slug": slug, "reason": reason})

    if nc_dir.is_dir():
        for py_path in sorted(nc_dir.glob("*.py")):
            rel = py_path.relative_to(repo_root).as_posix()
            try:
                src = py_path.read_text(encoding="utf-8", errors="replace")
                tree = _ast.parse(src, filename=str(py_path))
            except Exception:
                continue

            if py_path.name == "block5_links.py":
                # Check ONLY active routing tables (exclude historical CANONICAL_PAGE_DM_* & LEGACY_EXPERIMENT_SLUGS)
                for node in tree.body:
                    if isinstance(node, _ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], _ast.Name):
                        name = node.targets[0].id
                        if name in ("CANONICAL_PAGE_BIO_SLUGS", "CANONICAL_PAGE_BIO_URLS", "LIVE_PHONE_DM_SLUGS", "LIVE_PHONE_DM_URLS"):
                            try:
                                val = _ast.literal_eval(node.value)
                            except Exception:
                                continue
                            if isinstance(val, dict):
                                for pk, v in val.items():
                                    sl = _extract_slug_token(v)
                                    if sl in LEGACY_50_SLUGS:
                                        _add(rel, f"{name}[{pk}]", sl, "legacy_50pct_slug")
                                    elif sl == "lpsneg" and str(pk).lower() != "sofia":
                                        _add(rel, f"{name}[{pk}]", sl, "retired_lpsneg_non_sofia")
                continue

            if py_path.name == "pages_registry.py":
                for node in tree.body:
                    target_name = None
                    val_node = None
                    if isinstance(node, _ast.AnnAssign) and isinstance(node.target, _ast.Name):
                        target_name, val_node = node.target.id, node.value
                    elif isinstance(node, _ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], _ast.Name):
                        target_name, val_node = node.targets[0].id, node.value
                    if target_name == "DEFAULT_PAGES" and val_node is not None:
                        try:
                            pages_val = _ast.literal_eval(val_node)
                        except Exception:
                            pages_val = []
                        if isinstance(pages_val, list):
                            for pg in pages_val:
                                if not isinstance(pg, dict):
                                    continue
                                pk = str(pg.get("page_key") or "").lower()
                                for fld in ("bio_link", "dm_link"):
                                    sl = _extract_slug_token(pg.get(fld))
                                    if sl in LEGACY_50_SLUGS:
                                        _add(rel, f"DEFAULT_PAGES[{pk}].{fld}", sl, "legacy_50pct_slug")
                                    elif sl == "lpsneg" and pk != "sofia":
                                        _add(rel, f"DEFAULT_PAGES[{pk}].{fld}", sl, "retired_lpsneg_non_sofia")
                continue

            if py_path.name == "block11_fleet.py":
                for node in tree.body:
                    target_name = None
                    val_node = None
                    if isinstance(node, _ast.AnnAssign) and isinstance(node.target, _ast.Name):
                        target_name, val_node = node.target.id, node.value
                    elif isinstance(node, _ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], _ast.Name):
                        target_name, val_node = node.targets[0].id, node.value
                    if target_name == "PERSONA_BLUEPRINTS" and val_node is not None:
                        try:
                            bps = _ast.literal_eval(val_node)
                        except Exception:
                            bps = []
                        if isinstance(bps, list):
                            for bp in bps:
                                if not isinstance(bp, dict):
                                    continue
                                pk = str(bp.get("page_key") or "").lower()
                                for fld in ("bio_link", "dm_link"):
                                    sl = _extract_slug_token(bp.get(fld))
                                    if sl in LEGACY_50_SLUGS:
                                        _add(rel, f"PERSONA_BLUEPRINTS[{pk}].{fld}", sl, "legacy_50pct_slug")
                                    elif sl == "lpsneg" and pk != "sofia":
                                        _add(rel, f"PERSONA_BLUEPRINTS[{pk}].{fld}", sl, "retired_lpsneg_non_sofia")
                continue

            # All other node-control/*.py: scan string constants (skipping docstrings/comments) for legacy 50% URLs
            for node in _ast.walk(tree):
                if isinstance(node, _ast.Constant) and isinstance(node.value, str):
                    for m in _SLUG_URL_RE.finditer(node.value):
                        sl = m.group(1).lower()
                        if sl in LEGACY_50_SLUGS:
                            _add(rel, f"line_{getattr(node, 'lineno', 0)}", sl, "legacy_50pct_slug")

    # Attribution master registry (check plans/ and data/)
    for reg_rel in ("plans/attribution_master_registry.json", "data/attribution_master_registry.json"):
        reg_path = repo_root / reg_rel
        if reg_path.is_file():
            reg = _read_json_safe(reg_path)
            accts = reg.get("accounts") if isinstance(reg.get("accounts"), dict) else {}
            for ak, adata in accts.items():
                if not isinstance(adata, dict):
                    continue
                for fld in ("bio_slug", "dm_slug", "bio_url", "dm_url", "bio_link", "dm_link"):
                    sl = _extract_slug_token(adata.get(fld))
                    if sl in LEGACY_50_SLUGS:
                        _add(reg_rel, f"accounts.{ak}.{fld}", sl, "legacy_50pct_slug")
                    elif sl == "lpsneg" and str(ak).lower() != "sofia":
                        _add(reg_rel, f"accounts.{ak}.{fld}", sl, "retired_lpsneg_non_sofia")

    # Active page/fleet JSON configs
    for cfg_rel in ("apps/node-control/data/pages_registry.json", "apps/node-control/data/block11_fleet.json"):
        cfg_path = repo_root / cfg_rel
        if cfg_path.is_file():
            try:
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                raw = None
            items = raw if isinstance(raw, list) else (raw.get("nodes") if isinstance(raw, dict) else [])
            for idx, row in enumerate(items or []):
                if not isinstance(row, dict):
                    continue
                pk = str(row.get("page_key") or "").lower()
                for fld in ("bio_link", "dm_link", "bio_slug", "dm_slug"):
                    sl = _extract_slug_token(row.get(fld))
                    if sl in LEGACY_50_SLUGS:
                        _add(cfg_rel, f"[{idx}]({pk}).{fld}", sl, "legacy_50pct_slug")
                    elif sl == "lpsneg" and pk != "sofia":
                        _add(cfg_rel, f"[{idx}]({pk}).{fld}", sl, "retired_lpsneg_non_sofia")

    # Active YT / TOF / Wave plan JSONs (lpsneg retired from YT!)
    plans_dir = repo_root / "plans"
    if plans_dir.is_dir():
        for pf in sorted(plans_dir.glob("*.json")):
            name = pf.name
            is_yt = name.startswith("yt_")
            if not (is_yt or name.startswith("m32_") or name.startswith("m36_")):
                continue
            txt = pf.read_text(encoding="utf-8", errors="replace")
            for m in _SLUG_URL_RE.finditer(txt):
                sl = m.group(1).lower()
                if sl in LEGACY_50_SLUGS:
                    _add(f"plans/{name}", "plan_url", sl, "legacy_50pct_slug")
                elif is_yt and sl == "lpsneg":
                    _add(f"plans/{name}", "yt_plan_url", sl, "retired_lpsneg_on_yt")

    return leaks


def _parse_semver(raw: Any) -> tuple[int, int, int] | None:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", str(raw or ""))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _utc_iso(ts: float | None = None) -> str:
    val = dt.datetime.fromtimestamp(ts if ts is not None else time.time(), tz=dt.timezone.utc)
    return val.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_ts(raw: Any) -> float | None:
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if val > 0 else None
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()
    except Exception:
        return None


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _http_get_json_or_status(url: str, timeout: float = 5.0) -> tuple[int, dict[str, Any] | None, str]:
    low = url.lower()
    for tok in FORBIDDEN_URL_TOKENS:
        if tok in low:
            raise ValueError(f"Zero-click hard lock violated for URL: {url}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            body = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(body)
                return code, (parsed if isinstance(parsed, dict) else None), ""
            except Exception:
                return code, None, ""
    except urllib.error.HTTPError as exc:
        return int(exc.code), None, str(exc)
    except Exception as exc:
        return 0, None, str(exc)


def _default_run_cmd(
    cmd: list[str],
    *,
    input_text: str | None = None,
    timeout: int = 15,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def _default_popen(cmd: list[str]) -> int:
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return int(proc.pid)


class CircuitBreaker:
    """Sliding-window (60m) circuit breaker capping heals at 3 per component/action."""

    def __init__(
        self,
        path: Path,
        *,
        max_heals: int = BREAKER_MAX_HEALS,
        window_sec: float = BREAKER_WINDOW_SEC,
        cooldown_sec: float = BREAKER_COOLDOWN_SEC,
    ) -> None:
        self.path = path
        self.max_heals = max_heals
        self.window_sec = window_sec
        self.cooldown_sec = cooldown_sec
        self.state = self._load()

    def _load(self) -> dict[str, Any]:
        raw = _read_json_safe(self.path)
        entries = raw.get("entries")
        if not isinstance(entries, dict):
            entries = {}
        return {"version": 1, "entries": entries}

    def save(self) -> None:
        _atomic_write_json(self.path, self.state)

    @staticmethod
    def key(component: str, heal_action: str) -> str:
        return f"{component}::{heal_action}"

    def _prune(self, entry: dict[str, Any], now: float) -> None:
        cutoff = now - self.window_sec
        ts_list = [float(t) for t in (entry.get("heal_timestamps") or []) if float(t) >= cutoff]
        entry["heal_timestamps"] = ts_list
        if entry.get("state") == "CIRCUIT_OPEN":
            cooldown_until = float(entry.get("cooldown_until_ts") or 0.0)
            if now >= cooldown_until:
                entry["state"] = "CLOSED"
                entry["cooldown_until_ts"] = None
                entry["opened_at_ts"] = None
                entry["heal_timestamps"] = []

    def check_and_record(
        self,
        component: str,
        heal_action: str,
        *,
        now: float | None = None,
        dry_run: bool = False,
    ) -> tuple[bool, dict[str, Any]]:
        """Return (allowed, entry_snapshot). Trips CIRCUIT_OPEN on 4th attempt in 60m."""
        t_now = float(now if now is not None else time.time())
        k = self.key(component, heal_action)
        entries = self.state.setdefault("entries", {})
        entry = entries.setdefault(
            k,
            {
                "component": component,
                "heal_action": heal_action,
                "state": "CLOSED",
                "heal_timestamps": [],
                "opened_at_ts": None,
                "cooldown_until_ts": None,
                "trip_count": 0,
            },
        )
        # Work on a shallow copy when dry_run so in-memory state stays untouched if inspected later
        target = dict(entry) if dry_run else entry
        target["heal_timestamps"] = list(entry.get("heal_timestamps") or [])
        self._prune(target, t_now)

        if target.get("state") == "CIRCUIT_OPEN":
            return False, dict(target, newly_tripped=False)

        if len(target["heal_timestamps"]) >= self.max_heals:
            target["state"] = "CIRCUIT_OPEN"
            target["opened_at_ts"] = t_now
            target["cooldown_until_ts"] = t_now + self.cooldown_sec
            target["trip_count"] = int(target.get("trip_count") or 0) + 1
            if not dry_run:
                entries[k] = target
            return False, dict(target, newly_tripped=True)

        target["heal_timestamps"].append(t_now)
        if not dry_run:
            entries[k] = target
        return True, dict(target, newly_tripped=False)

    def reset(self, component_prefix: str | None = None) -> list[str]:
        entries = self.state.get("entries") or {}
        cleared: list[str] = []
        for k in list(entries.keys()):
            if not component_prefix or k.startswith(component_prefix):
                del entries[k]
                cleared.append(k)
        self.save()
        return cleared

    def summary(self, *, now: float | None = None) -> dict[str, Any]:
        t_now = float(now if now is not None else time.time())
        open_circuits: list[str] = []
        active_windows: dict[str, int] = {}
        for k, entry in (self.state.get("entries") or {}).items():
            snap = dict(entry)
            snap["heal_timestamps"] = list(entry.get("heal_timestamps") or [])
            self._prune(snap, t_now)
            if snap.get("state") == "CIRCUIT_OPEN":
                open_circuits.append(k)
            if snap["heal_timestamps"]:
                active_windows[k] = len(snap["heal_timestamps"])
        return {
            "open_count": len(open_circuits),
            "open_circuits": open_circuits,
            "active_windows": active_windows,
            "max_heals_per_60m": self.max_heals,
        }


class FleetImmuneSystem:
    """Deterministic Tier-0 fleet health checker and circuit-broken auto-healer."""

    def __init__(
        self,
        config: ImmuneConfig | None = None,
        *,
        run_cmd: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        popen_fn: Callable[[list[str]], int] | None = None,
        http_get_fn: Callable[[str, float], tuple[int, dict[str, Any] | None, str]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        now_fn: Callable[[], float] | None = None,
    ) -> None:
        self.cfg = config or ImmuneConfig()
        self.run_cmd = run_cmd or _default_run_cmd
        self.popen_fn = popen_fn or _default_popen
        self.http_get = http_get_fn or _http_get_json_or_status
        self.sleep = sleep_fn or time.sleep
        self.now = now_fn or time.time
        self.breaker = CircuitBreaker(self.cfg.breaker_path)

        self.alerts: list[dict[str, Any]] = []
        self.heals: list[dict[str, Any]] = []
        self.incidents: list[dict[str, Any]] = []

    def _add_alert(self, severity: str, component: str, code: str, message: str) -> None:
        self.alerts.append(
            {
                "severity": severity,
                "component": component,
                "code": code,
                "message": message,
                "ts_utc": _utc_iso(self.now()),
            }
        )

    def _record_incident(
        self,
        *,
        component: str,
        anomaly: str,
        severity: str,
        heal_action: str,
        status: str,
        verified: bool,
        mttr_sec: float,
        detail: str,
    ) -> dict[str, Any]:
        ts_val = float(self.now())
        rec = {
            "ts": round(ts_val, 3),
            "ts_utc": _utc_iso(ts_val),
            "component": component,
            "anomaly": anomaly,
            "severity": severity,
            "heal_action": heal_action,
            "status": status,
            "verified": bool(verified),
            "mttr_sec": round(max(0.0, mttr_sec), 3),
            "detail": detail,
        }
        self.incidents.append(rec)
        return rec

    def _execute_guarded_heal(
        self,
        *,
        component: str,
        anomaly: str,
        severity: str,
        heal_action: str,
        dry_run: bool,
        heal_fn: Callable[[], tuple[bool, str]],
        verify_fn: Callable[[], tuple[bool, str]],
    ) -> dict[str, Any]:
        """Run circuit-breaker-gated heal + post-heal verification with MTTR timing."""
        t0 = float(self.now())
        if dry_run:
            rec = self._record_incident(
                component=component,
                anomaly=anomaly,
                severity=severity,
                heal_action=heal_action,
                status="DRY_RUN",
                verified=False,
                mttr_sec=0.0,
                detail=f"dry-run: would execute {heal_action}",
            )
            self.heals.append(rec)
            return rec

        allowed, cb_snap = self.breaker.check_and_record(component, heal_action, now=t0, dry_run=False)
        if not allowed:
            self._add_alert(
                "P0",
                component,
                "CIRCUIT_OPEN",
                f"Circuit breaker OPEN for {component}::{heal_action} (3 heals/60m cap reached; cooldown 60m)",
            )
            rec = self._record_incident(
                component=component,
                anomaly=anomaly,
                severity="P0",
                heal_action=heal_action,
                status="CIRCUIT_OPEN",
                verified=False,
                mttr_sec=float(self.now()) - t0,
                detail=f"circuit open until {cb_snap.get('cooldown_until_ts')}",
            )
            self.heals.append(rec)
            return rec

        ok_exec, exec_msg = heal_fn()
        ok_verify, verify_msg = verify_fn() if ok_exec else (False, f"heal_exec_failed: {exec_msg}")
        elapsed = float(self.now()) - t0
        status = "HEALED" if (ok_exec and ok_verify) else "FAILED"
        if status == "FAILED":
            self._add_alert("P0", component, f"{anomaly}_HEAL_FAILED", f"{heal_action} failed verification: {verify_msg}")
        rec = self._record_incident(
            component=component,
            anomaly=anomaly,
            severity=severity,
            heal_action=heal_action,
            status=status,
            verified=bool(ok_exec and ok_verify),
            mttr_sec=elapsed,
            detail=f"{exec_msg} | verify={verify_msg}".strip(" |"),
        )
        self.heals.append(rec)
        return rec

    # ── Module 1: SSH Reverse Tunnel Healer ──────────────────────────────────

    def _probe_tunnel_state(self) -> dict[str, Any]:
        pids: list[int] = []
        try:
            pg = self.run_cmd(["pgrep", "-f", TUNNEL_PATTERN], timeout=5)
            if pg.returncode == 0 and pg.stdout.strip():
                for line in pg.stdout.strip().splitlines():
                    tok = line.strip().split()[0]
                    if tok.isdigit():
                        pids.append(int(tok))
        except Exception as exc:
            return {"ok": False, "pids": [], "pc2_ports_ok": False, "error": f"pgrep_err:{exc}"}

        pc2_ports: dict[str, bool] = {}
        pc2_ports_ok = False
        pc2_ssh_ok = False
        for attempt in range(2):
            try:
                pr = self.run_cmd(
                    ["ssh", "-o", "ConnectTimeout=6", self.cfg.pc2_host, "python", "-"],
                    input_text=_REMOTE_PC2_TUNNEL_PROBE_PY,
                    timeout=12,
                )
                if pr.returncode == 0 and pr.stdout.strip():
                    pc2_ssh_ok = True
                    parsed = json.loads(pr.stdout.strip().splitlines()[-1])
                    pc2_ports = parsed.get("ports") or {}
                    pc2_ports_ok = bool(parsed.get("ok"))
                    break
            except Exception:
                pc2_ssh_ok = False
            if attempt == 0:
                self.sleep(SSH_RETRY_BACKOFF_SEC)

        healthy = (len(pids) == 1) and pc2_ports_ok
        return {
            "ok": healthy,
            "pids": pids,
            "duplicate_pids": len(pids) > 1,
            "pc2_ssh_ok": pc2_ssh_ok,
            "pc2_ports_ok": pc2_ports_ok,
            "pc2_ports": pc2_ports,
        }

    def check_and_heal_ssh_tunnel(self, *, dry_run: bool) -> dict[str, Any]:
        state = self._probe_tunnel_state()
        if state["ok"]:
            return state

        if not state.get("pc2_ssh_ok") and not state.get("pids"):
            self._add_alert("P0", "ssh_tunnel_pc2", "PC2_SSH_UNREACHABLE", "pc2-node SSH unreachable; tunnel down")
            return state

        anomaly = "TUNNEL_DUPLICATE" if state.get("duplicate_pids") else "TUNNEL_DOWN"

        def _heal() -> tuple[bool, str]:
            for pid in state.get("pids") or []:
                try:
                    self.run_cmd(["kill", str(pid)], timeout=4)
                except Exception:
                    pass
            if state.get("pids"):
                self.sleep(0.5)
            cmd = [
                "ssh",
                "-N",
                "-o",
                "ServerAliveInterval=30",
                "-o",
                "ServerAliveCountMax=3",
                "-o",
                "ExitOnForwardFailure=yes",
                "-R",
                "127.0.0.1:8800:127.0.0.1:8800",
                "-R",
                "127.0.0.1:8805:127.0.0.1:8805",
                "-R",
                "127.0.0.1:8807:127.0.0.1:8807",
                self.cfg.pc2_host,
            ]
            new_pid = self.popen_fn(cmd)
            self.sleep(1.5)
            return new_pid > 0, f"spawned_pid={new_pid}"

        def _verify() -> tuple[bool, str]:
            after = self._probe_tunnel_state()
            return bool(after["ok"]), f"pids={after.get('pids')} ports_ok={after.get('pc2_ports_ok')}"

        self._execute_guarded_heal(
            component="ssh_tunnel_pc2",
            anomaly=anomaly,
            severity="P0",
            heal_action="respawn_tunnel",
            dry_run=dry_run,
            heal_fn=_heal,
            verify_fn=_verify,
        )
        if not dry_run:
            return self._probe_tunnel_state()
        return state

    # ── Module 2: Phone 4-Layer Immune Healer ────────────────────────────────

    def _get_adb_devices_output(self) -> str:
        try:
            proc = self.run_cmd(["adb", "devices"], timeout=6)
            return proc.stdout or ""
        except Exception:
            return ""

    def _effective_ssh_host(self, spec: dict[str, Any], adb_output: str) -> str:
        usb_host = str(spec.get("usb_host") or "").strip()
        serial = str(spec.get("usb_serial") or "").strip()
        if usb_host and serial and f"{serial}\tdevice" in (adb_output or ""):
            return usb_host
        return str(spec["host"])

    def _probe_single_phone(self, spec: dict[str, Any], adb_output: str) -> dict[str, Any]:
        host = self._effective_ssh_host(spec, adb_output)
        label = spec["label"]
        last_error = ""
        st: dict[str, Any] | None = None
        for attempt in range(2):
            try:
                proc = self.run_cmd(
                    ["ssh", "-o", "ConnectTimeout=8", host, "python3", "-"],
                    input_text=_REMOTE_PHONE_PROBE_PY,
                    timeout=18,
                )
                if proc.returncode == 0 and (proc.stdout or "").strip():
                    st = json.loads(proc.stdout.strip().splitlines()[-1])
                    st["label"] = label
                    st["host"] = host
                    st["ssh_ok"] = True
                    if attempt > 0:
                        st["ssh_retried"] = True
                    break
                last_error = (proc.stderr or "").strip()[:160]
            except Exception as exc:
                last_error = str(exc)[:160]
            if attempt == 0:
                self.sleep(SSH_RETRY_BACKOFF_SEC)

        if st is None:
            return {"label": label, "host": host, "ssh_ok": False, "error": last_error}

        if spec.get("wifi_hard_lock"):
            st["wifi_on"] = self._probe_phone_wifi_on(spec, adb_output, ssh_host=host)
        return st

    def _probe_phone_wifi_on(self, spec: dict[str, Any], adb_output: str, *, ssh_host: str | None = None) -> int:
        serial = spec.get("usb_serial")
        if serial and f"{serial}\tdevice" in adb_output:
            try:
                r = self.run_cmd(["adb", "-s", serial, "shell", "settings", "get", "global", "wifi_on"], timeout=6)
                val = (r.stdout or "").strip()
                if val in ("0", "1"):
                    return int(val)
            except Exception:
                pass
        target_host = ssh_host or self._effective_ssh_host(spec, adb_output)
        try:
            rw = self.run_cmd(
                ["ssh", "-o", "ConnectTimeout=6", target_host, "termux-wifi-connectioninfo 2>/dev/null || echo '{}'"],
                timeout=10,
            )
            wj = json.loads((rw.stdout or "{}").strip() or "{}")
            bssid = wj.get("bssid")
            ip = wj.get("ip")
            supplicant = str(wj.get("supplicant_state") or "").upper()
            if (
                (bssid not in (None, "", "00:00:00:00:00:00"))
                or (ip not in (None, "", "0.0.0.0"))
                or supplicant in ("COMPLETED", "ASSOCIATED", "ASSOCIATING", "FOUR_WAY_HANDSHAKE")
            ):
                return 1
        except Exception:
            pass
        return 0

    def _probe_p2_wifi_on(self, spec: dict[str, Any], adb_output: str) -> int:
        return self._probe_phone_wifi_on(spec, adb_output)

    def _truncate_or_rotate_remote_log(self, host: str, log_info: dict[str, Any]) -> tuple[bool, str]:
        path = log_info["path"]
        rotated = bool(log_info.get("rotated"))
        if rotated:
            py = f"import os; os.truncate({path!r}, 0); print('TRUNCATED')"
        else:
            py = (
                f"import os, shutil; p={path!r}; r=p+'.1'; "
                "os.path.exists(r) and os.remove(r); shutil.copy2(p, r); os.truncate(p, 0); print('ROTATED')"
            )
        proc = self.run_cmd(["ssh", "-o", "ConnectTimeout=8", host, "python3", "-"], input_text=py, timeout=15)
        ok = proc.returncode == 0
        return ok, (proc.stdout or proc.stderr or "").strip()[:120]

    def check_and_heal_phones(self, *, dry_run: bool) -> dict[str, Any]:
        adb_output = self._get_adb_devices_output()
        results: dict[str, Any] = {}
        ssh_state = _read_json_safe(self.cfg.ssh_state_path) if self.cfg.ssh_state_path else {}
        ssh_state_changed = False
        now_ts = float(self.now())

        for spec in PHONE_SPECS:
            label = spec["label"]
            host = self._effective_ssh_host(spec, adb_output)
            serial = spec.get("usb_serial")
            st = self._probe_single_phone(spec, adb_output)
            results[label] = st

            if not st.get("ssh_ok"):
                self._add_alert("P0", label, f"{label}_SSH_UNREACHABLE", f"{label} ({host}) unreachable via SSH")
                inj_min = st.get("ssh_unreachable_min")
                if inj_min is not None:
                    unreach_min = float(inj_min)
                else:
                    first_ts = ssh_state.get(label)
                    if not isinstance(first_ts, (int, float)) or float(first_ts) <= 0.0:
                        first_ts = now_ts
                        ssh_state[label] = first_ts
                        ssh_state_changed = True
                    unreach_min = max(0.0, (now_ts - float(first_ts)) / 60.0)
                st["ssh_unreachable_min"] = round(unreach_min, 2)
                if unreach_min > SSH_UNREACHABLE_MAX_MIN:
                    self._add_alert(
                        "P1",
                        label,
                        "PHONE_POWER_&_SSH",
                        f"{label} ({host}) Tailscale SSH unreachable for {unreach_min:.1f}m (> {SSH_UNREACHABLE_MAX_MIN}m)",
                    )
                continue

            if label in ssh_state:
                ssh_state.pop(label, None)
                ssh_state_changed = True

            # Tripwire 7 (Battery <=35% while discharging)
            batt_pct = st.get("battery_pct")
            batt_discharging = st.get("battery_discharging")
            if batt_discharging is None and st.get("battery_plugged") is False:
                batt_discharging = True
            if batt_pct is not None and float(batt_pct) <= PHONE_BATTERY_LOW_PCT and batt_discharging is True:
                self._add_alert(
                    "P1",
                    label,
                    "PHONE_POWER_&_SSH",
                    f"{label} battery {float(batt_pct):.0f}% <= {PHONE_BATTERY_LOW_PCT:.0f}% while discharging",
                )

            # Guard 1: P2/P4 Wi-Fi hard-lock (NEVER enables Wi-Fi)
            if spec.get("wifi_hard_lock") and int(st.get("wifi_on") or 0) != 0:
                self._add_alert(
                    "P0",
                    label,
                    f"{label}_WIFI_BREACH",
                    f"{label} wifi_on={st.get('wifi_on')} (MUST remain 0 / 4G SIM only!)",
                )

            # Guard 2: Stale .closer_paused lock (> 90 min)
            if st.get("warmup_lock") and float(st.get("warmup_lock_age_min") or 0.0) > STALE_WARMUP_LOCK_MIN:
                self._add_alert(
                    "P1",
                    label,
                    "STALE_WARMUP_LOCK",
                    f"{label} .closer_paused age={st.get('warmup_lock_age_min')}m (> {STALE_WARMUP_LOCK_MIN}m)",
                )

            # Guard 3: Phone disk free < 15% and log bloat > 100MB
            disk_free_pct = st.get("disk_free_pct")
            if disk_free_pct is not None and float(disk_free_pct) < DISK_FREE_MIN_PCT:
                self._add_alert("P1", label, f"{label}_LOW_DISK", f"{label} disk free {disk_free_pct}% (<15%)")

            for lf in st.get("large_logs") or []:
                self._add_alert(
                    "P1",
                    label,
                    "LOG_BLOAT",
                    f"{label} log {lf['path']} size={lf['size_mb']}MB (>100MB)",
                )

                def _heal_log(h: str = host, info: dict[str, Any] = lf) -> tuple[bool, str]:
                    return self._truncate_or_rotate_remote_log(h, info)

                def _verify_log(h: str = host, p: str = lf["path"]) -> tuple[bool, str]:
                    chk = self.run_cmd(
                        ["ssh", "-o", "ConnectTimeout=6", h, "python3", "-"],
                        input_text=f"import os; print(os.path.getsize({p!r}) if os.path.exists({p!r}) else 0)",
                        timeout=10,
                    )
                    sz = int((chk.stdout or "0").strip() or "0") if chk.returncode == 0 else LOG_BLOAT_MAX_BYTES + 1
                    return sz < LOG_BLOAT_MAX_BYTES, f"size_bytes={sz}"

                self._execute_guarded_heal(
                    component=f"{label}_logs",
                    anomaly="LOG_BLOAT",
                    severity="P1",
                    heal_action="truncate_rotated_log" if lf.get("rotated") else "rotate_large_log",
                    dry_run=dry_run,
                    heal_fn=_heal_log,
                    verify_fn=_verify_log,
                )

            # Heal Layer 1: GeckoView (:19827) dead -> USB-ADB relaunch or P0 GECKO_DOWN_NO_USB
            if not st.get("gv"):
                usb_attached = bool(serial and f"{serial}\tdevice" in adb_output)
                if usb_attached and serial:
                    def _heal_gv(ser: str = serial) -> tuple[bool, str]:
                        r1 = self.run_cmd(
                            ["adb", "-s", ser, "shell", "am", "start", "-n", "dev.phonestation.v2/.MainActivity"],
                            timeout=12,
                        )
                        r2 = self.run_cmd(
                            ["adb", "-s", ser, "shell", "am", "start", "-n", "dev.phonestation.v2/.PocketBrowserActivity"],
                            timeout=12,
                        )
                        self.sleep(2.0)
                        return (r1.returncode == 0 or r2.returncode == 0), f"adb_rc={r1.returncode},{r2.returncode}"

                    def _verify_gv(sp: dict[str, Any] = spec) -> tuple[bool, str]:
                        after = self._probe_single_phone(sp, adb_output)
                        return bool(after.get("gv")), f"gv={after.get('gv')}"

                    self._execute_guarded_heal(
                        component=f"{label}_geckoview",
                        anomaly="GECKO_DOWN",
                        severity="P0",
                        heal_action="adb_relaunch_gecko",
                        dry_run=dry_run,
                        heal_fn=_heal_gv,
                        verify_fn=_verify_gv,
                    )
                else:
                    self._add_alert(
                        "P0",
                        label,
                        "GECKO_DOWN_NO_USB",
                        f"{label} GeckoView (:19827) down and no USB ADB attached (serial={serial})",
                    )

            # Heal Layer 2: Node-Control (:19840) or Pocket AI (:19830) dead -> start.sh restart
            if not st.get("nc") or not st.get("ai"):
                def _heal_nc(h: str = host) -> tuple[bool, str]:
                    r = self.run_cmd(["ssh", "-o", "ConnectTimeout=8", h, "bash ~/station-node-control/start.sh restart"], timeout=30)
                    self.sleep(2.0)
                    return r.returncode == 0, f"start_sh_rc={r.returncode}"

                def _verify_nc(sp: dict[str, Any] = spec) -> tuple[bool, str]:
                    after = self._probe_single_phone(sp, adb_output)
                    ok = bool(after.get("nc")) and bool(after.get("ai"))
                    return ok, f"nc={after.get('nc')} ai={after.get('ai')}"

                self._execute_guarded_heal(
                    component=f"{label}_node_control",
                    anomaly="NODE_OR_AI_DOWN",
                    severity="P0",
                    heal_action="start_sh_restart",
                    dry_run=dry_run,
                    heal_fn=_heal_nc,
                    verify_fn=_verify_nc,
                )

            # Heal Layer 3: Thermal Kill-Switch Safe Auto-Resume (<= 39.5C, not .closer_paused, include_autopilot=False)
            halt_reason = str(st.get("halt_reason") or "")
            if st.get("halted") and "thermal" in halt_reason.lower():
                tc = st.get("temp_c")
                if st.get("warmup_lock"):
                    self._add_alert(
                        "P1",
                        label,
                        f"{label}_THERMAL_RESUME_BLOCKED_WARMUP_LOCK",
                        f"{label} thermal resume blocked by .closer_paused warmup lock",
                    )
                elif tc is None or float(tc) > THERMAL_RESUME_MAX_C:
                    self._add_alert(
                        "P1",
                        label,
                        f"{label}_THERMAL_HOLD",
                        f"{label} thermal halt active at {tc}C (> {THERMAL_RESUME_MAX_C}C)",
                    )
                else:
                    def _heal_thermal(h: str = host) -> tuple[bool, str]:
                        cmd = (
                            "cd ~/station-node-control && python3 -c "
                            "'import block10_safety; r=block10_safety.resume_all_loops(include_autopilot=False); assert r.get(\"ok\")'"
                        )
                        r = self.run_cmd(["ssh", "-o", "ConnectTimeout=8", h, cmd], timeout=20)
                        return r.returncode == 0, f"resume_rc={r.returncode} temp_c={tc}"

                    def _verify_thermal(sp: dict[str, Any] = spec) -> tuple[bool, str]:
                        after = self._probe_single_phone(sp, adb_output)
                        ok = bool(after.get("ssh_ok")) and not bool(after.get("halted"))
                        return ok, f"halted={after.get('halted')}"

                    self._execute_guarded_heal(
                        component=f"{label}_thermal",
                        anomaly="THERMAL_KILL_SWITCH",
                        severity="P1",
                        heal_action="thermal_resume",
                        dry_run=dry_run,
                        heal_fn=_heal_thermal,
                        verify_fn=_verify_thermal,
                    )

            # Guard 4 (M40A-P0-03): GeckoView version drift (<3.1.4) & OTA unattended eligibility
            gv_ver = _parse_semver(st.get("gv_version"))
            if gv_ver is not None and gv_ver < MIN_GECKOVIEW_VERSION:
                self._add_alert(
                    "P1",
                    label,
                    "GECKOVIEW_VERSION_DRIFT",
                    f"{label} GeckoView version={st.get('gv_version')} (< 3.1.4)",
                )
            if st.get("ota_unattended_eligible") is False:
                self._add_alert(
                    "P1",
                    label,
                    "OTA_UNATTENDED_INELIGIBLE",
                    f"{label} ota_unattended_eligible=false (installer_package={st.get('installer_package')!r})",
                )

            # Guard 5 (M40A-P0-02): Pocket AI restart storm (>= 10 in 24h)
            ai_24h = int(st.get("pocket_ai_restarts_24h") or 0)
            if ai_24h >= POCKET_AI_RESTART_24H_MAX:
                self._add_alert(
                    "P0",
                    label,
                    "POCKET_AI_RESTART_STORM",
                    f"{label} pocket_ai restarted {ai_24h}x in 24h (total={st.get('pocket_ai_restarts_total')})",
                )

            # Guard 6 (M40A-P1-02): Nudge-Breaker HEADER-LOCK / Chronicle spam guard (24h window only; keep total for audit)
            nudge_24h = int(st.get("nudge_header_lock_24h") or 0)
            nudge_total = int(st.get("nudge_header_lock_total") or 0)
            if nudge_24h >= NUDGE_BREAKER_24H_MAX:
                self._add_alert(
                    "P1",
                    label,
                    "NUDGE_BREAKER_SPAM",
                    f"{label} direct_dm_nudge HEADER-LOCK spam: 24h={nudge_24h}, total={nudge_total}",
                )

            # Guard 7 (M42C): Stuck 'publishing' items in block7_schedule.json (>15 min)
            for stuck in st.get("stuck_publishing") or []:
                self._add_alert(
                    "P1",
                    label,
                    "BLOCK7_STUCK_PUBLISHING",
                    f"{label} block7 item {stuck.get('id')} ({stuck.get('page_key')}) stuck in 'publishing' for {stuck.get('age_min')}m (> {STUCK_PUBLISHING_MAX_MIN}m)",
                )

            # Guard 8 (M42C): Stale mbs_publish_tab.lock older than TTL
            stale_lk = st.get("stale_mbs_lock")
            if isinstance(stale_lk, dict) and stale_lk:
                lk_path = str(stale_lk.get("path") or "~/station-node-control/data/mbs_publish_tab.lock")
                self._add_alert(
                    "P1",
                    label,
                    "STALE_MBS_PUBLISH_LOCK",
                    f"{label} stale mbs_publish_tab.lock age={stale_lk.get('age_sec')}s (> ttl={stale_lk.get('ttl_sec')}s, item={stale_lk.get('item_id')})",
                )

                def _heal_stale_mbs_lock(h: str = host, lp: str = lk_path) -> tuple[bool, str]:
                    py = (
                        f"import os; p={lp!r}; "
                        "os.path.exists(p) and os.unlink(p); print('UNLINKED')"
                    )
                    r = self.run_cmd(["ssh", "-o", "ConnectTimeout=6", h, "python3", "-"], input_text=py, timeout=12)
                    return r.returncode == 0, (r.stdout or r.stderr or "").strip()[:120]

                def _verify_stale_mbs_lock(h: str = host, lp: str = lk_path) -> tuple[bool, str]:
                    r = self.run_cmd(
                        ["ssh", "-o", "ConnectTimeout=6", h, "python3", "-"],
                        input_text=f"import os; print('GONE' if not os.path.exists({lp!r}) else 'STILL_EXISTS')",
                        timeout=10,
                    )
                    out_txt = (r.stdout or "").strip()
                    return r.returncode == 0 and out_txt == "GONE", f"lock={out_txt or r.returncode}"

                self._execute_guarded_heal(
                    component=f"{label}_mbs_lock",
                    anomaly="STALE_MBS_PUBLISH_LOCK",
                    severity="P1",
                    heal_action="unlink_expired_mbs_lock",
                    dry_run=dry_run,
                    heal_fn=_heal_stale_mbs_lock,
                    verify_fn=_verify_stale_mbs_lock,
                )

            # ── M49 Outcome Tripwires (Delivery, Loops, Aging, Voice, Starvation) ──
            # Tripwire 1: C2DM_DELIVERY_DROP (P0) — 0 c2dm replied with >=3 attempts in last 6h
            c2dm_att = int(st.get("c2dm_attempts_6h") or 0)
            c2dm_rep = int(st.get("c2dm_replied_6h") or 0)
            if c2dm_att >= 3 and c2dm_rep == 0:
                self._add_alert(
                    "P0",
                    label,
                    "C2DM_DELIVERY_DROP",
                    f"{label} 0 c2dm replied out of {c2dm_att} attempts in last 6h",
                )

            # Tripwire 2: REPEAT_FAILURE_LOOP (P0) — >=3 consecutive lint_blocked / aborted_pre_submit in 24h
            for rfb in st.get("repeat_failure_buyers") or []:
                if int(rfb.get("consecutive_failures") or 0) >= 3:
                    self._add_alert(
                        "P0",
                        label,
                        "REPEAT_FAILURE_LOOP",
                        f"{label} buyer '{rfb.get('actor_name')}' ({rfb.get('page_key')}/{rfb.get('channel')}) "
                        f"hit {rfb.get('consecutive_failures')} consecutive {rfb.get('last_outcome')} in 24h",
                    )

            # Tripwire 3: UNANSWERED_DM_AGING (P0) — genuine unanswered DM >2h or unanswered_dms_total > threshold
            unans_tot = int(st.get("unanswered_dms_total") or 0)
            unans_over2h = int(st.get("unanswered_over_2h_count") or 0)
            oldest_dm_m = float(st.get("oldest_unanswered_dm_age_min") or 0.0)
            if unans_over2h > 0 or oldest_dm_m > UNANSWERED_DM_AGE_MAX_MIN or unans_tot > UNANSWERED_DMS_P0_THRESHOLD:
                self._add_alert(
                    "P0",
                    label,
                    "UNANSWERED_DM_AGING",
                    f"{label} unanswered_dms={unans_tot}, over_2h={unans_over2h}, oldest={oldest_dm_m:.1f}m",
                )

            # Tripwire 4: VOICE_NOTE_UNHANDLED (P1) — EN/ES voice note unhandled >30m
            for vn in st.get("unhandled_voice_notes") or []:
                age_m = float(vn.get("age_min") or 0.0)
                if age_m > VOICE_NOTE_UNHANDLED_MIN or "age_min" not in vn:
                    self._add_alert(
                        "P1",
                        label,
                        "VOICE_NOTE_UNHANDLED",
                        f"{label} unhandled voice note from '{vn.get('display_name')}' ({vn.get('page_key')}) age={age_m:.1f}m",
                    )

            # Tripwire 6: QUEUE_STARVATION (P1) — >=10 MP4s with <3d runway OR dead nudge/stuck HEADER-LOCK with >=20 cands
            ready_mp4s = int(st.get("ready_mp4_count") or 0)
            runway_days = st.get("scheduled_runway_days")
            if ready_mp4s >= QUEUE_STARVATION_MIN_MP4S and runway_days is not None and float(runway_days) < QUEUE_STARVATION_MIN_RUNWAY_DAYS:
                self._add_alert(
                    "P1",
                    label,
                    "QUEUE_STARVATION",
                    f"{label} {ready_mp4s} valid MP4s in ready_to_post/ but scheduled runway={float(runway_days):.2f}d (< {QUEUE_STARVATION_MIN_RUNWAY_DAYS}d)",
                )

            nudge_cands = int(st.get("eligible_nudge_candidates") or 0)
            nudge_alive = st.get("safe_nudge_drip_alive")
            hl_stuck_sec = float(st.get("header_lock_breaker_stuck_sec") or 0.0)
            if nudge_cands >= QUEUE_STARVATION_MIN_NUDGE_CANDS and (
                (nudge_alive is False) or (hl_stuck_sec > HEADER_LOCK_STUCK_MAX_SEC)
            ):
                self._add_alert(
                    "P1",
                    label,
                    "QUEUE_STARVATION",
                    f"{label} nudge starvation: candidates={nudge_cands}, safe_nudge_drip_alive={nudge_alive}, header_lock_stuck_sec={hl_stuck_sec:.0f}s",
                )

        if ssh_state_changed and not dry_run and self.cfg.ssh_state_path:
            _atomic_write_json(self.cfg.ssh_state_path, ssh_state)

        return results

    def check_and_heal_pocket_ai_cookies_and_nudge(
        self, *, dry_run: bool, phones_res: dict[str, Any]
    ) -> dict[str, Any]:
        """Self-heal hook: sync Pocket AI cookies across peers on 502/expired & restart dead safe_nudge_drip."""
        try:
            import pocket_ai_cookie_autoheal as pac  # type: ignore
        except Exception:
            scripts_dir = str(Path(__file__).resolve().parent)
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            import pocket_ai_cookie_autoheal as pac  # type: ignore

        cookie_report: dict[str, Any] = {"skipped": True, "reason": "all_healthy"}
        need_cookie_check = any(
            st.get("ssh_ok") and (st.get("pocket_ai_cookie_expired") or st.get("ai") is False)
            for st in phones_res.values()
        )
        if need_cookie_check:
            cookie_report = pac.check_and_heal_pocket_ai_cookies(
                heal=(not dry_run),
                dry_run=dry_run,
                run_cmd=self.run_cmd,
                sleep_fn=self.sleep,
            )
            if cookie_report.get("all_peers_expired"):
                self._add_alert(
                    "P0",
                    "pocket_ai",
                    "POCKET_AI_ALL_COOKIES_EXPIRED",
                    "All reachable phones have expired Pocket AI cookies (no healthy peer to sync from)",
                )

        nudge_heals: list[dict[str, Any]] = []
        nudge_adb = self._get_adb_devices_output()
        for spec in PHONE_SPECS:
            label = spec["label"]
            host = self._effective_ssh_host(spec, nudge_adb)
            st = phones_res.get(label) or {}
            if not st.get("ssh_ok"):
                continue
            if st.get("safe_nudge_drip_alive") is False and int(st.get("eligible_nudge_candidates") or 0) >= QUEUE_STARVATION_MIN_NUDGE_CANDS:
                rdir = str(st.get("rootation_dir") or "~/rootation")

                def _heal_nudge(h: str = host, rd: str = rdir) -> tuple[bool, str]:
                    cmd_sh = (
                        f"mkdir -p {rd}/logs {rd}/state; "
                        f"SPATH=''; for p in {rd}/scripts/safe_nudge_drip.py ~/rootation/scripts/safe_nudge_drip.py ~/station-node-control/scripts/safe_nudge_drip.py ~/station-node-control/safe_nudge_drip.py; do [ -f \"$p\" ] && SPATH=\"$p\" && break; done; "
                        f"[ -n \"$SPATH\" ] && ROOTATION_DIR={rd} nohup python3 \"$SPATH\" --pages auto --watch >> {rd}/logs/safe_nudge_drip_daemon.log 2>&1 </dev/null &"
                    )
                    r = self.run_cmd(["ssh", "-o", "ConnectTimeout=8", h, cmd_sh], timeout=15)
                    self.sleep(1.0)
                    return r.returncode == 0, f"nudge_launch_rc={r.returncode}"

                def _verify_nudge(sp: dict[str, Any] = spec, h: str = host) -> tuple[bool, str]:
                    after = pac.probe_phone_nudge_drip({"label": sp["label"], "host": h}, run_cmd=self.run_cmd)
                    return bool(after.get("alive")), f"alive={after.get('alive')}"

                rec = self._execute_guarded_heal(
                    component=f"{label}_nudge_drip",
                    anomaly="NUDGE_DRIP_DEAD",
                    severity="P1",
                    heal_action="restart_safe_nudge_drip",
                    dry_run=dry_run,
                    heal_fn=_heal_nudge,
                    verify_fn=_verify_nudge,
                )
                nudge_heals.append(rec)

        return {"pocket_ai_cookies": cookie_report, "nudge_drip_heals": nudge_heals}

    # ── Mac Disk & Log Bloat Guard ───────────────────────────────────────────

    def check_and_heal_mac_disk_logs(self, *, dry_run: bool) -> dict[str, Any]:
        disk_free_pct: float | None = None
        disk_free_gib: float | None = None
        try:
            du = shutil.disk_usage(str(self.cfg.mac_disk_path))
            disk_free_pct = round((du.free / du.total) * 100.0, 2) if du.total else 100.0
            disk_free_gib = round(du.free / (1024 ** 3), 2)
        except Exception:
            pass

        if disk_free_pct is not None and disk_free_pct < DISK_FREE_MIN_PCT:
            sev = "P0" if disk_free_pct < 5.0 else "P1"
            self._add_alert(sev, "mac_host", "MAC_LOW_DISK", f"Mac disk free {disk_free_pct}% ({disk_free_gib} GiB)")

        large_logs: list[dict[str, Any]] = []
        for log_dir in self.cfg.mac_log_dirs:
            if not log_dir.is_dir():
                continue
            for p in sorted(log_dir.iterdir()):
                if not p.is_file() or ".log" not in p.name:
                    continue
                sz = p.stat().st_size
                if sz <= LOG_BLOAT_MAX_BYTES:
                    continue
                rotated = not p.name.endswith(".log")
                info = {
                    "path": str(p),
                    "size_bytes": sz,
                    "size_mb": round(sz / (1024 * 1024), 2),
                    "rotated": rotated,
                }
                large_logs.append(info)
                self._add_alert("P1", "mac_logs", "LOG_BLOAT", f"Mac log {p} size={info['size_mb']}MB (>100MB)")

                def _heal_local_log(lp: Path = p, is_rot: bool = rotated) -> tuple[bool, str]:
                    if is_rot:
                        os.truncate(lp, 0)
                        return True, f"truncated_rotated:{lp.name}"
                    rot_target = Path(str(lp) + ".1")
                    if rot_target.exists():
                        rot_target.unlink()
                    shutil.copy2(lp, rot_target)
                    os.truncate(lp, 0)
                    return True, f"rotated:{lp.name}"

                def _verify_local_log(lp: Path = p) -> tuple[bool, str]:
                    cur = lp.stat().st_size if lp.exists() else 0
                    return cur < LOG_BLOAT_MAX_BYTES, f"size_bytes={cur}"

                self._execute_guarded_heal(
                    component="mac_logs",
                    anomaly="LOG_BLOAT",
                    severity="P1",
                    heal_action="truncate_rotated_log" if rotated else "rotate_large_log",
                    dry_run=dry_run,
                    heal_fn=_heal_local_log,
                    verify_fn=_verify_local_log,
                )

        return {"disk_free_pct": disk_free_pct, "disk_free_gib": disk_free_gib, "large_logs": large_logs}

    # ── Telemetry Freshness Guard (M42C) ─────────────────────────────────────

    def check_telemetry_freshness(self) -> dict[str, Any]:
        t_now = float(self.now())
        snapshots_age_min: float | None = None
        snapshots_stale = False
        sp = self.cfg.snapshots_jsonl_path
        if sp.is_file():
            snap_ts: float | None = None
            try:
                for ln in reversed(sp.read_text(encoding="utf-8", errors="replace").splitlines()):
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        obj = json.loads(ln)
                        if isinstance(obj, dict) and obj.get("ts") is not None:
                            snap_ts = float(obj["ts"])
                            break
                    except Exception:
                        continue
            except Exception:
                pass
            if snap_ts is None:
                try:
                    snap_ts = sp.stat().st_mtime
                except Exception:
                    snap_ts = None
            if snap_ts is not None:
                snapshots_age_min = round(max(0.0, (t_now - snap_ts) / 60.0), 2)
                if snapshots_age_min > SNAPSHOTS_STALE_MAX_MIN:
                    snapshots_stale = True
                    self._add_alert(
                        "P1",
                        "telemetry_freshness",
                        "SNAPSHOTS_STALE",
                        f"snapshots.jsonl stale: age={snapshots_age_min}m (> {SNAPSHOTS_STALE_MAX_MIN}m)",
                    )

        ceo_age_min: float | None = None
        ceo_stale = False
        cp = self.cfg.ceo_telemetry_json_path
        if cp.is_file():
            ceo_ts: float | None = None
            data = _read_json_safe(cp)
            for key in ("generated_at_utc", "generated_at", "ts_utc", "ts"):
                ceo_ts = _parse_iso_ts(data.get(key))
                if ceo_ts is not None:
                    break
            if ceo_ts is None:
                try:
                    ceo_ts = cp.stat().st_mtime
                except Exception:
                    ceo_ts = None
            if ceo_ts is not None:
                ceo_age_min = round(max(0.0, (t_now - ceo_ts) / 60.0), 2)
                if ceo_age_min > CEO_TELEMETRY_STALE_MAX_MIN:
                    ceo_stale = True
                    self._add_alert(
                        "P1",
                        "telemetry_freshness",
                        "CEO_TELEMETRY_STALE",
                        f"ceo_unified_telemetry.json stale: age={ceo_age_min}m (> {CEO_TELEMETRY_STALE_MAX_MIN}m)",
                    )

        return {
            "snapshots_age_min": snapshots_age_min,
            "snapshots_stale": snapshots_stale,
            "ceo_telemetry_age_min": ceo_age_min,
            "ceo_telemetry_stale": ceo_stale,
        }

    # ── Module 3: Local Dashboard Services Guard ─────────────────────────────

    def check_dashboards(self) -> dict[str, Any]:
        s_code, s_json, s_err = self.http_get("http://127.0.0.1:8805/api/sentinel/data", 5.0)
        p_code, p_json, p_err = self.http_get("http://127.0.0.1:8800/api/data", 5.0)
        c_code, _, c_err = self.http_get("http://127.0.0.1:8807/", 5.0)

        services = {
            "sentinel_8805": {"http": s_code, "ok": s_code == 200, "error": s_err},
            "perf_8800": {"http": p_code, "ok": p_code == 200, "error": p_err},
            "cinema_8807": {"http": c_code, "ok": c_code == 200, "error": c_err},
        }
        for name, st in services.items():
            if not st["ok"]:
                self._add_alert("P0", name, f"{name.upper()}_DOWN", f"Dashboard {name} returned HTTP {st['http']} ({st['error']})")

        sentinel_data = s_json if isinstance(s_json, dict) else _read_json_safe(self.cfg.sentinel_json_path)
        perf_data = p_json if isinstance(p_json, dict) else _read_json_safe(self.cfg.perf_json_path)

        degraded_reasons: list[str] = []
        health_score = sentinel_data.get("health_score")
        links_ok = sentinel_data.get("links_ok")
        links_total = sentinel_data.get("links_total")
        unanswered_dms = sentinel_data.get("unanswered_dms_total")

        if health_score is not None and float(health_score) < 85:
            degraded_reasons.append(f"health_score={health_score}<85")
            self._add_alert("P1", "sentinel_8805", "SENTINEL_HEALTH_DEGRADED", f"Sentinel health_score={health_score} (<85)")
        if links_ok is not None and links_total is not None and int(links_ok) < int(links_total):
            degraded_reasons.append(f"links={links_ok}/{links_total}")
            self._add_alert("P1", "sentinel_8805", "LINKS_DEGRADED", f"Sentinel links_ok={links_ok} < links_total={links_total}")
        if unanswered_dms is not None and int(unanswered_dms) > 5:
            degraded_reasons.append(f"unanswered_dms={unanswered_dms}>5")
            self._add_alert("P1", "sentinel_8805", "UNANSWERED_DMS_HIGH", f"Unanswered DMs={unanswered_dms} (>5)")

        return {
            "services": services,
            "sentinel_metrics": {
                "overall_status": sentinel_data.get("overall_status"),
                "health_score": health_score,
                "links_ok": links_ok,
                "links_total": links_total,
                "unanswered_dms_total": unanswered_dms,
            },
            "degraded_reasons": degraded_reasons,
            "_perf_data": perf_data,
        }

    # ── Module 4: Zero-Click Attribution & Read-Only BuyBox Guard ────────────

    def check_attribution_and_buybox(self, perf_data: dict[str, Any] | None = None) -> dict[str, Any]:
        perf = perf_data if isinstance(perf_data, dict) and perf_data else _read_json_safe(self.cfg.perf_json_path)
        fleet_perf = perf.get("fleet") or {}
        ma_dev = fleet_perf.get("morocco_dev_clicks")
        attribution_ok = (ma_dev == EXPECTED_MA_DEV_CLICKS)
        if not attribution_ok:
            self._add_alert(
                "P0",
                "attribution",
                "ATTRIBUTION_DRIFT",
                f"morocco_dev_clicks={ma_dev} (expected {EXPECTED_MA_DEV_CLICKS})",
            )

        canary_latest: dict[str, Any] = {}
        if self.cfg.canary_jsonl_path.exists():
            for line in reversed(self.cfg.canary_jsonl_path.read_text(encoding="utf-8").splitlines()):
                line = line.strip()
                if not line:
                    continue
                try:
                    canary_latest = json.loads(line)
                    break
                except Exception:
                    continue

        buybox_ok = False
        if not canary_latest:
            self._add_alert("P1", "buybox_canary", "BUYBOX_CANARY_MISSING", "No valid records in asin_canary_history.jsonl")
        else:
            status = str(canary_latest.get("status") or "")
            status_upper = status.strip().upper()
            in_stock = canary_latest.get("in_stock")
            seller = str(canary_latest.get("buybox_seller") or canary_latest.get("seller") or "").strip()
            if status_upper == "GEO_UNAVAILABLE_MA":
                # Alert Hygiene Fix: Morocco IP geo-restriction is non-critical INFO (never trips CRITICAL/DEGRADED)
                self._add_alert(
                    "INFO",
                    "buybox_canary",
                    "BUYBOX_CANARY_GEO_UNAVAILABLE_MA",
                    f"Latest canary status={status} (Morocco IP geo-restriction; non-critical)",
                )
            elif status_upper in ("OUT_OF_STOCK", "CRITICAL_OUT_OF_STOCK"):
                self._add_alert("P0", "buybox_canary", "BUYBOX_OUT_OF_STOCK", f"ASIN {canary_latest.get('asin')} status={status} in_stock={in_stock}")
            elif status_upper in ("BUYBOX_HIJACKED", "HIJACKED"):
                self._add_alert("P0", "buybox_canary", "BUYBOX_HIJACKED", f"BuyBox seller='{seller}' status={status} (expected Rootation)")
            elif status != "ok":
                self._add_alert("P1", "buybox_canary", "BUYBOX_CANARY_NON_OK", f"Latest canary status={status}")
            else:
                stock_ok = (in_stock is True)
                seller_ok = (seller.lower() == "rootation")
                if not stock_ok:
                    self._add_alert("P0", "buybox_canary", "BUYBOX_OUT_OF_STOCK", f"ASIN {canary_latest.get('asin')} in_stock={in_stock}")
                if not seller_ok:
                    self._add_alert("P0", "buybox_canary", "BUYBOX_HIJACKED", f"BuyBox seller='{seller}' (expected Rootation)")
                buybox_ok = stock_ok and seller_ok

        return {
            "morocco_dev_clicks": ma_dev,
            "attribution_ok": attribution_ok,
            "buybox_ok": buybox_ok,
            "canary": {
                "ts_utc": canary_latest.get("ts_utc"),
                "asin": canary_latest.get("asin"),
                "status": canary_latest.get("status"),
                "in_stock": canary_latest.get("in_stock"),
                "buybox_seller": canary_latest.get("buybox_seller") or canary_latest.get("seller"),
                "price_usd": canary_latest.get("price_usd"),
            },
        }

    # ── Module 5 (M40A-P0-02): Pocket AI Fallback & Latency Guard ────────────

    def check_pocket_ai_telemetry(self) -> dict[str, Any]:
        ab = _read_json_safe(self.cfg.ab_status_json_path)
        raw_tel = ab.get("telemetry") if isinstance(ab.get("telemetry"), dict) else {}
        window_source = "telemetry"
        tel = raw_tel
        for cand_key, cand in (
            ("post_fix_telemetry", ab.get("post_fix_telemetry")),
            ("post_fix", raw_tel.get("post_fix")),
            ("telemetry_24h", ab.get("telemetry_24h")),
            ("rolling_24h", raw_tel.get("rolling_24h")),
            ("window_24h", raw_tel.get("window_24h")),
            ("recent_24h", raw_tel.get("recent_24h")),
        ):
            if isinstance(cand, dict) and (cand.get("pocket_ai") is not None or cand.get("fallback") is not None):
                c_tot = int(cand.get("pocket_ai") or 0) + int(cand.get("fallback") or 0)
                if cand_key in ("post_fix", "rolling_24h") and c_tot < POCKET_AI_WINDOW_MIN_SAMPLES:
                    continue
                tel = cand
                window_source = cand_key
                break

        ai_ok = int(tel.get("pocket_ai") or 0)
        fb = int(tel.get("fallback") or 0)
        total = ai_ok + fb
        fallback_pct = round((fb * 100.0 / total), 2) if total > 0 else 0.0
        lat_raw = tel.get("median_ai_latency_ms")
        latency_ms = float(lat_raw) if lat_raw is not None else None

        degraded = False
        if (total > 0 and fallback_pct > POCKET_AI_FALLBACK_MAX_PCT) or (
            latency_ms is not None and latency_ms > POCKET_AI_LATENCY_MAX_MS
        ):
            degraded = True
            self._add_alert(
                "P0",
                "pocket_ai",
                "POCKET_AI_FALLBACK_FLOOD",
                f"Pocket AI fallback={fallback_pct}% ({fb}/{total}), median_latency_ms={latency_ms} [{window_source}]",
            )

        return {
            "window_source": window_source,
            "pocket_ai_count": ai_ok,
            "fallback_count": fb,
            "fallback_pct": fallback_pct,
            "median_ai_latency_ms": latency_ms,
            "degraded": degraded,
        }

    # ── Module 6 (M40A-P0-06): pc2-node Camoufox (:19828) Healer ─────────────

    def _probe_pc2_camoufox(self) -> dict[str, Any]:
        pc2_cli = str(self.cfg.root_dir / "scripts" / "pc2_station.py")
        try:
            proc = self.run_cmd([sys.executable, pc2_cli, "--pc2-host", self.cfg.pc2_host, "health"], timeout=15)
            raw = (proc.stdout or "").strip()
            if proc.returncode == 0 and raw:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    idx = raw.find("{")
                    data = json.loads(raw[idx:]) if idx >= 0 else {}
                rg = bool((data.get("red_gate") or {}).get("red_gate"))
                return {
                    "ok": bool(data.get("ok")) and not rg,
                    "running": bool(data.get("ok")),
                    "red_gate": rg,
                    "country": data.get("country"),
                    "ip": data.get("ip"),
                }
        except Exception as exc:
            return {"ok": False, "running": False, "red_gate": False, "error": str(exc)[:120]}

        # Distinguish ssh_ok_cam_stopped vs pc2 SSH unreachable
        ssh_ok = False
        try:
            rs = self.run_cmd(["ssh", "-o", "ConnectTimeout=6", self.cfg.pc2_host, "echo", "OK"], timeout=10)
            ssh_ok = (rs.returncode == 0)
        except Exception:
            ssh_ok = False
        return {"ok": False, "running": False, "red_gate": False, "ssh_ok": ssh_ok}

    def check_and_heal_pc2_camoufox(self, *, dry_run: bool) -> dict[str, Any]:
        st = self._probe_pc2_camoufox()
        if st.get("ok"):
            return st
        if st.get("red_gate"):
            # Fail-closed US cleanroom lock: NEVER bypass or force datacenter!
            self._add_alert(
                "P0",
                "pc2_camoufox",
                "PC2_CAMOUFOX_RED_GATE",
                f"pc2-node Camoufox fail-closed red_gate active (country={st.get('country')})",
            )
            return st
        if not st.get("ssh_ok", True):
            self._add_alert("P0", "pc2_camoufox", "PC2_SSH_UNREACHABLE", "pc2-node unreachable for Camoufox health probe")
            return st

        self._add_alert("P0", "pc2_camoufox", "PC2_CAMOUFOX_DOWN", "pc2-node Camoufox (:19828) stopped (ssh_ok_cam_stopped)")
        pc2_cli = str(self.cfg.root_dir / "scripts" / "pc2_station.py")

        def _heal() -> tuple[bool, str]:
            # Strictly cleanroom US slot, NEVER --allow-datacenter
            r = self.run_cmd(
                [sys.executable, pc2_cli, "--pc2-host", self.cfg.pc2_host, "start", "--slot", "us_slot_1"],
                timeout=45,
            )
            self.sleep(2.0)
            return r.returncode == 0, f"camoufox_start_rc={r.returncode}"

        def _verify() -> tuple[bool, str]:
            after = self._probe_pc2_camoufox()
            return bool(after.get("ok")), f"running={after.get('running')} red_gate={after.get('red_gate')}"

        self._execute_guarded_heal(
            component="pc2_camoufox",
            anomaly="PC2_CAMOUFOX_DOWN",
            severity="P0",
            heal_action="restart_camoufox",
            dry_run=dry_run,
            heal_fn=_heal,
            verify_fn=_verify,
        )
        if not dry_run:
            return self._probe_pc2_camoufox()
        return st

    # ── Orchestrator Sweep ───────────────────────────────────────────────────

    def check_and_run_hq6_immune_actuators(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Run allowlisted, circuit-breaker-guarded HQ-6 immune actuators fail-safely."""
        actuator_script = self.cfg.root_dir / "scripts" / "hq6" / "immune_actuators.py"
        if not actuator_script.is_file():
            return {"ok": True, "skipped": True, "reason": "actuator_script_missing"}
        receipt_path = self.cfg.root_dir / "scratch" / "hq6_immune_actuators_latest.json"
        mode_flag = "--dry-run" if dry_run else "--apply"
        cmd = [
            sys.executable,
            str(actuator_script),
            mode_flag,
            "--json",
            "--breaker-path",
            str(self.cfg.breaker_path),
            "--receipt-path",
            str(receipt_path),
        ]
        prev_no_clip = os.environ.get("ELEMENTAL_NO_CLIPBOARD")
        os.environ["ELEMENTAL_NO_CLIPBOARD"] = "1"
        try:
            proc = self.run_cmd(cmd, timeout=90.0)
        except Exception as exc:
            return {
                "ok": False,
                "dry_run": dry_run,
                "status": "ACTUATOR_ERROR",
                "error": str(exc)[:180],
                "receipt_path": str(receipt_path),
            }
        finally:
            if prev_no_clip is None:
                os.environ.pop("ELEMENTAL_NO_CLIPBOARD", None)
            else:
                os.environ["ELEMENTAL_NO_CLIPBOARD"] = prev_no_clip

        raw = (proc.stdout or "").strip()
        try:
            payload = json.loads(raw) if raw.startswith("{") else {}
        except Exception:
            payload = {}
        acts = payload.get("actuators") if isinstance(payload.get("actuators"), dict) else {}
        statuses = {
            name: (val.get("status") if isinstance(val, dict) else "UNKNOWN")
            for name, val in acts.items()
        }
        return {
            "ok": proc.returncode == 0 and bool(payload),
            "returncode": proc.returncode,
            "dry_run": bool(payload.get("dry_run", dry_run)),
            "generated_at_utc": payload.get("generated_at_utc"),
            "actuators": statuses,
            "circuit_breaker": payload.get("circuit_breaker") or {},
            "receipt_path": "scratch/hq6_immune_actuators_latest.json",
        }

    def run_once(self, *, dry_run: bool = False) -> dict[str, Any]:
        self.alerts = []
        self.heals = []
        self.incidents = []
        t_start = float(self.now())

        tunnel = self.check_and_heal_ssh_tunnel(dry_run=dry_run)
        phones = self.check_and_heal_phones(dry_run=dry_run)
        mac_host = self.check_and_heal_mac_disk_logs(dry_run=dry_run)
        telemetry_freshness = self.check_telemetry_freshness()
        dashboards = self.check_dashboards()
        perf_data = dashboards.pop("_perf_data", {})
        attribution_buybox = self.check_attribution_and_buybox(perf_data=perf_data)
        pocket_ai = self.check_pocket_ai_telemetry()
        pc2_camoufox = self.check_and_heal_pc2_camoufox(dry_run=dry_run)
        cookie_and_nudge = self.check_and_heal_pocket_ai_cookies_and_nudge(dry_run=dry_run, phones_res=phones)
        if not dry_run:
            self.breaker.save()
        hq6_actuators = self.check_and_run_hq6_immune_actuators(dry_run=dry_run)
        if not dry_run:
            self.breaker = CircuitBreaker(self.cfg.breaker_path)
        slug_leaks = scan_commission_slug_leaks(self.cfg.root_dir)
        for lk in slug_leaks:
            self._add_alert(
                "P0",
                "commission_slugs",
                "COMMISSION_SLUG_LEAK",
                f"Slug leak '{lk['slug']}' ({lk['reason']}) in {lk['source']}::{lk['field']}",
            )
        global_unans = dashboards.get("sentinel_metrics", {}).get("unanswered_dms_total")
        if global_unans is not None and int(global_unans) > UNANSWERED_DMS_P0_THRESHOLD:
            if not any(a["code"] == "UNANSWERED_DM_AGING" for a in self.alerts):
                self._add_alert(
                    "P0",
                    "sentinel_8805",
                    "UNANSWERED_DM_AGING",
                    f"Fleet unanswered_dms_total={global_unans} (> {UNANSWERED_DMS_P0_THRESHOLD})",
                )

        p0_count = sum(1 for a in self.alerts if a["severity"] == "P0")
        p1_count = sum(1 for a in self.alerts if a["severity"] == "P1")
        circuit_open_count = sum(1 for h in self.heals if h["status"] == "CIRCUIT_OPEN")
        heals_ok = sum(1 for h in self.heals if h["status"] == "HEALED")
        heals_failed = sum(1 for h in self.heals if h["status"] == "FAILED")

        dry_run_p0 = any(h["status"] == "DRY_RUN" and h["severity"] == "P0" for h in self.heals)
        dry_run_any = any(h["status"] == "DRY_RUN" for h in self.heals)

        if p0_count > 0 or circuit_open_count > 0 or heals_failed > 0 or dry_run_p0:
            overall = "CRITICAL"
        elif p1_count > 0 or dry_run_any:
            overall = "DEGRADED"
        else:
            overall = "HEALTHY"

        cb_summary = self.breaker.summary(now=float(self.now()))
        report = {
            "ts": round(t_start, 3),
            "ts_utc": _utc_iso(t_start),
            "dry_run": dry_run,
            "persisted": not dry_run,
            "overall_status": overall,
            "duration_sec": round(max(0.0, float(self.now()) - t_start), 3),
            "summary": {
                "p0_alerts": p0_count,
                "p1_alerts": p1_count,
                "total_alerts": len(self.alerts),
                "heals_attempted": len(self.heals),
                "heals_succeeded": heals_ok,
                "heals_failed": heals_failed,
                "circuit_open_count": max(circuit_open_count, cb_summary["open_count"]),
            },
            "modules": {
                "ssh_tunnel": tunnel,
                "phones": phones,
                "mac_host": mac_host,
                "telemetry_freshness": telemetry_freshness,
                "dashboards": dashboards,
                "attribution_buybox": attribution_buybox,
                "pocket_ai": pocket_ai,
                "pc2_camoufox": pc2_camoufox,
                "cookie_and_nudge_watchdog": cookie_and_nudge,
                "hq6_immune_actuators": hq6_actuators,
                "commission_slug_leaks": {
                    "ok": len(slug_leaks) == 0,
                    "leak_count": len(slug_leaks),
                    "leaks": slug_leaks,
                },
            },
            "alerts": self.alerts,
            "heals": self.heals,
            "circuit_breaker": cb_summary,
        }

        if not dry_run:
            self.breaker.save()
            for inc in self.incidents:
                _append_jsonl(self.cfg.incidents_path, inc)
            _atomic_write_json(self.cfg.status_path, report)
            _atomic_write_json(
                self.cfg.alerts_path,
                {
                    "ts_utc": report["ts_utc"],
                    "overall_status": overall,
                    "p0_alerts": p0_count,
                    "p1_alerts": p1_count,
                    "alerts": self.alerts,
                },
            )

        return report


def format_compact_summary(report: dict[str, Any]) -> str:
    s = report["summary"]
    ab = report["modules"]["attribution_buybox"]
    m = report["modules"]["dashboards"]["sentinel_metrics"]
    return (
        f"IMMUNE_{report['overall_status']} | {report['ts_utc']} | dry_run={report['dry_run']} | "
        f"Sentinel={m.get('overall_status')}({m.get('health_score')}) | "
        f"MA_clicks={ab.get('morocco_dev_clicks')} | BuyBox_ok={ab.get('buybox_ok')} | "
        f"Alerts=P0:{s['p0_alerts']}/P1:{s['p1_alerts']} | "
        f"Heals={s['heals_succeeded']}/{s['heals_attempted']} | CB_open={s['circuit_open_count']}"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M40B Tier-0 Fleet Immune System v2")
    ap.add_argument("--once", action="store_true", help="Run a single immune sweep and exit (default)")
    ap.add_argument("--dry-run", action="store_true", help="Read-only sweep; zero mutations to phones, tunnels, logs, or state")
    ap.add_argument("--json", action="store_true", help="Print compact JSON report to stdout")
    ap.add_argument("--reset-breaker", metavar="PREFIX", help="Manually reset circuit breaker entries matching PREFIX")
    args = ap.parse_args(argv)

    cfg = ImmuneConfig()
    if args.reset_breaker:
        cb = CircuitBreaker(cfg.breaker_path)
        cleared = cb.reset(None if args.reset_breaker == "ALL" else args.reset_breaker)
        print(json.dumps({"ok": True, "cleared": cleared}))
        return 0

    system = FleetImmuneSystem(cfg)
    report = system.run_once(dry_run=bool(args.dry_run))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    else:
        print(format_compact_summary(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
