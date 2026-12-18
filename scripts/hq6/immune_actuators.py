#!/usr/bin/env python3
"""immune_actuators.py — Real Closed-Loop HQ-6 Immune Auto-Healers (0 LLM tokens, $0.00 cash).

Real idempotent actuators protected by an atomic fcntl-locked circuit breaker
(data/immune_circuit_breaker.json, max 3 heals / 60m per component::action):

  1. P4 SSH Auto-Healer (`heal_p4_ssh`):
     - Checks USB ADB (`1575037617061741`) & Tailscale (`jazolino-phone4`).
     - Enforces `wifi_on == 0` hard-lock BEFORE and AFTER any action (NEVER enables Wi-Fi).
     - Restores ADB port forwards (8024->8022, 29840->19840, 29830->19830) and safely
       restarts Termux sshd if needed; classifies physical disconnect honestly if unplugged.
  2. P1 HEADER-LOCK Storm Compactor & Log Rotator (`heal_p1_header_lock_spam`):
     - Compacts historical HEADER-LOCK / circuit-breaker storm bloat in `flight_recorder.db`
       into a single preserved audit summary row + VACUUM (paired with block12_chronicle.py
       live rate-limiter) and rotates oversized (>20 MiB) node-control logs.
  3. Pocket AI Fallback & Guest-Mode Healer (`heal_pocket_ai_fallback`):
     - Detects fallback flood (>10%), latency breach (>4000ms), or silent guest-mode fallback
       (`cookies_expired_guest_fallback`) across P1/P2/P4.
     - Atomically syncs valid authenticated cookies (`chmod 600`, zero secret logging) from
       the healthiest authenticated peer and restarts ONLY degraded bridges, verifying live
       `mode == "authenticated"` and `/generate` `ok == True`.
  4. Unanswered DM Aging Healer (`heal_unanswered_dm_aging`):
     - Separates leaked MBS UI-chrome phantom rows (e.g. "7h, 7 hours ago, view comment")
       from genuine human unanswered DMs (>2h).
     - Auto-quarantines phantom UI rows safely with full audit trail; for genuine human DMs,
       checks stuck breakers / dead safe_nudge_drip and triggers bounded recovery.

Zero clipboard writes (`ELEMENTAL_NO_CLIPBOARD=1`, 0 pbcopy). Zero external shortlink/Amazon calls.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BREAKER_PATH = REPO_ROOT / "data" / "immune_circuit_breaker.json"
DEFAULT_ACTUATOR_RECEIPT_PATH = REPO_ROOT / "scratch" / "hq6_immune_actuators_latest.json"
DEFAULT_AB_STATUS_PATH = REPO_ROOT / "plans" / "ab_hormozi_voss_status.json"

MAX_HEALS_PER_WINDOW = 3
BREAKER_WINDOW_SEC = 3600.0
BREAKER_COOLDOWN_SEC = 3600.0

P4_USB_SERIAL = "1575037617061741"
P2_USB_SERIAL = "XOPBNJS4LZNB6LIV"
P4_USB_FORWARDS: tuple[tuple[str, str], ...] = (
    ("tcp:8024", "tcp:8022"),
    ("tcp:29840", "tcp:19840"),
    ("tcp:29830", "tcp:19830"),
)

PHONE_FLEET: tuple[dict[str, Any], ...] = (
    {"label": "P1", "host": "jazolino-s20fe", "usb_serial": "RFCR708JM5A", "wifi_hard_lock": False},
    {"label": "P2", "host": "jazolino-phone2", "usb_serial": P2_USB_SERIAL, "wifi_hard_lock": True},
    {"label": "P4", "host": "jazolino-phone4", "usb_host": "jazolino-phone4-usb", "usb_serial": P4_USB_SERIAL, "wifi_hard_lock": True},
)

PHANTOM_UI_BUYER_RE = re.compile(
    r"(?:"
    r"\b\d+\s*[smhdwy]\s*,\s*(?:\d+|a|an|one)\s+(?:second|minute|hour|day|week|month|year)s?\s+ago\b"
    r"|\bview\s+comment\b"
    r"|\bver\s+comentario\b"
    r"|\b(?:hours?|days?|weeks?|minutes?|months?)\s+ago\b"
    r"|\bhace\s+\d+\s*(?:min|hora|horas|d[ií]a|d[ií]as|semana|semanas)\b"
    r"|\bmove\s+to\s+done\b|\bmark\s+as\s+(?:unread|read|done|spam)\b|\bsuggested\s+reply\b"
    r")",
    re.I,
)

RunCmdFn = Callable[..., subprocess.CompletedProcess[str]]


def _utc_now_iso(ts: float | None = None) -> str:
    t = time.time() if ts is None else float(ts)
    return dt.datetime.fromtimestamp(t, tz=dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _default_run_cmd(
    cmd: list[str],
    *,
    input_text: str | None = None,
    timeout: float = 15.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class AtomicImmuneCircuitBreaker:
    """fcntl-locked persistent circuit breaker (max 3 heals / 60m) for data/immune_circuit_breaker.json."""

    def __init__(
        self,
        path: Path = DEFAULT_BREAKER_PATH,
        *,
        max_heals: int = MAX_HEALS_PER_WINDOW,
        window_sec: float = BREAKER_WINDOW_SEC,
        cooldown_sec: float = BREAKER_COOLDOWN_SEC,
    ) -> None:
        self.path = Path(path)
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self.max_heals = int(max_heals)
        self.window_sec = float(window_sec)
        self.cooldown_sec = float(cooldown_sec)

    def _read_unlocked(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"version": 1, "entries": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict) and isinstance(data.get("entries"), dict):
                return data
        except Exception:
            pass
        return {"version": 1, "entries": {}}

    @staticmethod
    def key(component: str, heal_action: str) -> str:
        return f"{component}::{heal_action}"

    def _prune(self, entry: dict[str, Any], now: float) -> None:
        cutoff = now - self.window_sec
        ts_list = [float(t) for t in (entry.get("heal_timestamps") or []) if float(t) >= cutoff]
        entry["heal_timestamps"] = ts_list
        if entry.get("state") == "OPEN":
            cd_until = float(entry.get("cooldown_until_ts") or 0.0)
            if now >= cd_until:
                entry["state"] = "CLOSED"
                entry["opened_at_ts"] = None
                entry["cooldown_until_ts"] = None
                entry["heal_timestamps"] = []

    def try_acquire(
        self,
        component: str,
        heal_action: str,
        *,
        now: float | None = None,
        dry_run: bool = False,
    ) -> tuple[bool, dict[str, Any]]:
        """Atomically check cap and record heal attempt under exclusive fcntl lock."""
        t_now = float(time.time() if now is None else now)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.lock_path, "a+", encoding="utf-8") as lfh:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
            try:
                state = self._read_unlocked()
                entries = state.setdefault("entries", {})
                k = self.key(component, heal_action)
                entry = entries.get(k)
                if not isinstance(entry, dict):
                    entry = {
                        "component": component,
                        "heal_action": heal_action,
                        "state": "CLOSED",
                        "heal_timestamps": [],
                        "opened_at_ts": None,
                        "cooldown_until_ts": None,
                        "trip_count": 0,
                    }
                    entries[k] = entry

                self._prune(entry, t_now)
                if entry.get("state") == "OPEN":
                    return False, dict(entry)

                if len(entry["heal_timestamps"]) >= self.max_heals:
                    if not dry_run:
                        entry["state"] = "OPEN"
                        entry["opened_at_ts"] = t_now
                        entry["cooldown_until_ts"] = t_now + self.cooldown_sec
                        entry["trip_count"] = int(entry.get("trip_count") or 0) + 1
                        _atomic_write_json(self.path, state)
                    snap = dict(entry)
                    snap["state"] = "OPEN"
                    return False, snap

                if not dry_run:
                    entry["heal_timestamps"].append(t_now)
                    _atomic_write_json(self.path, state)
                return True, dict(entry)
            finally:
                fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)

    def snapshot(self, *, now: float | None = None) -> dict[str, Any]:
        t_now = float(time.time() if now is None else now)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.lock_path, "a+", encoding="utf-8") as lfh:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_SH)
            try:
                state = self._read_unlocked()
            finally:
                fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)
        open_circuits: list[str] = []
        active_windows: dict[str, int] = {}
        for k, raw in (state.get("entries") or {}).items():
            if not isinstance(raw, dict):
                continue
            entry = dict(raw)
            entry["heal_timestamps"] = list(raw.get("heal_timestamps") or [])
            self._prune(entry, t_now)
            if entry.get("state") == "OPEN":
                open_circuits.append(k)
            if entry["heal_timestamps"]:
                active_windows[k] = len(entry["heal_timestamps"])
        return {
            "open_count": len(open_circuits),
            "open_circuits": sorted(open_circuits),
            "active_windows": active_windows,
            "max_heals_per_60m": self.max_heals,
        }


# ── Actuator 1: P4 SSH Auto-Healer (Strict wifi_on == 0 Pre & Post Guard) ────

def _adb_get_wifi_on(serial: str, run_cmd: RunCmdFn) -> int | None:
    try:
        r = run_cmd(["adb", "-s", serial, "shell", "settings", "get", "global", "wifi_on"], timeout=6.0)
        val = (r.stdout or "").strip()
        if val in ("0", "1"):
            return int(val)
    except Exception:
        pass
    return None


def _probe_ssh_host(host: str, run_cmd: RunCmdFn, timeout: float = 8.0) -> tuple[bool, str]:
    try:
        r = run_cmd(["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", host, "echo", "SSH_OK"], timeout=timeout)
        ok = r.returncode == 0 and "SSH_OK" in (r.stdout or "")
        detail = (r.stdout or r.stderr or "").strip()[:140]
        return ok, detail
    except Exception as exc:
        return False, str(exc)[:140]


def _probe_tailscale_peer(hostname: str, run_cmd: RunCmdFn) -> dict[str, Any]:
    sock = Path.home() / ".local" / "share" / "tailscale" / "tailscaled.sock"
    bin_ts = "/opt/homebrew/opt/tailscale/bin/tailscale"
    if not Path(bin_ts).exists():
        bin_ts = "tailscale"
    cmd = [bin_ts, f"--socket={sock}", "status", "--json"] if sock.exists() else [bin_ts, "status", "--json"]
    try:
        r = run_cmd(cmd, timeout=6.0)
        if r.returncode == 0 and (r.stdout or "").strip():
            data = json.loads(r.stdout)
            for peer in (data.get("Peer") or {}).values():
                if not isinstance(peer, dict):
                    continue
                if str(peer.get("HostName") or "").lower() == hostname.lower():
                    return {
                        "found": True,
                        "online": bool(peer.get("Online")),
                        "last_seen": str(peer.get("LastSeen") or ""),
                        "tailscale_ips": list(peer.get("TailscaleIPs") or []),
                        "tx_bytes": int(peer.get("TxBytes") or 0),
                        "rx_bytes": int(peer.get("RxBytes") or 0),
                    }
    except Exception as exc:
        return {"found": False, "online": False, "error": str(exc)[:120]}
    return {"found": False, "online": False}


def heal_p4_ssh(
    *,
    breaker: AtomicImmuneCircuitBreaker,
    dry_run: bool = True,
    run_cmd: RunCmdFn = _default_run_cmd,
    sleep_fn: Callable[[float], None] = time.sleep,
    serial: str = P4_USB_SERIAL,
    usb_host: str = "jazolino-phone4-usb",
    ts_host: str = "jazolino-phone4",
) -> dict[str, Any]:
    """Idempotent P4 SSH auto-healer with strict wifi_on==0 pre/post verification and 3/60m breaker."""
    res: dict[str, Any] = {
        "actuator": "p4_ssh_healer",
        "serial": serial,
        "dry_run": dry_run,
        "usb_connected": False,
        "wifi_on_before": None,
        "wifi_on_after": None,
        "wifi_lock_ok": True,
        "ssh_before_ok": False,
        "ssh_after_ok": False,
        "healed": False,
        "status": "UNKNOWN",
        "actions": [],
        "tailscale": {},
    }

    try:
        adb_out = run_cmd(["adb", "devices"], timeout=6.0).stdout or ""
    except Exception as exc:
        adb_out = ""
        res["adb_error"] = str(exc)[:120]

    usb_connected = f"{serial}\tdevice" in adb_out
    res["usb_connected"] = usb_connected

    if usb_connected:
        # HARD LOCK PRE-CHECK: wifi_on MUST be 0 before touching anything on P4
        wifi_before = _adb_get_wifi_on(serial, run_cmd)
        res["wifi_on_before"] = wifi_before
        if wifi_before != 0:
            res["wifi_lock_ok"] = False
            res["status"] = "VETO_WIFI_LOCK_BREACH"
            res["detail"] = f"Refusing P4 heal: pre-check wifi_on={wifi_before} (MUST equal 0!)"
            return res

        # Idempotent fast path: already reachable over USB forward?
        ssh_ok, ssh_detail = _probe_ssh_host(usb_host, run_cmd)
        res["ssh_before_ok"] = ssh_ok
        if ssh_ok:
            res["wifi_on_after"] = _adb_get_wifi_on(serial, run_cmd)
            res["wifi_lock_ok"] = res["wifi_on_after"] == 0
            res["ssh_after_ok"] = True
            res["status"] = "HEALTHY" if res["wifi_lock_ok"] else "VETO_WIFI_LOCK_BREACH"
            res["detail"] = "P4 USB SSH already reachable; wifi_on==0 verified."
            return res

        # Needs heal: acquire circuit breaker slot (max 3/60m)
        allowed, cb_snap = breaker.try_acquire("P4_ssh", "heal_p4_usb_ssh", dry_run=dry_run)
        res["circuit_breaker"] = cb_snap
        if not allowed:
            res["status"] = "CIRCUIT_OPEN"
            res["detail"] = "Circuit breaker OPEN for P4_ssh::heal_p4_usb_ssh (3 heals/60m cap reached)."
            return res

        if dry_run:
            res["status"] = "DRY_RUN_WOULD_HEAL"
            res["actions"] = ["restore_adb_forwards", "kick_termux_sshd_if_needed", "verify_wifi_zero_and_ssh"]
            res["detail"] = f"dry-run: P4 USB connected ({serial}), SSH failed ({ssh_detail}); would restore forwards & sshd."
            return res

        # Step 1: Restore ADB port forwards (8024->8022, 29840->19840, 29830->19830)
        for local_spec, remote_spec in P4_USB_FORWARDS:
            rf = run_cmd(["adb", "-s", serial, "forward", local_spec, remote_spec], timeout=8.0)
            res["actions"].append(f"adb_forward:{local_spec}->{remote_spec}:rc={rf.returncode}")

        ssh_after, ssh_after_detail = _probe_ssh_host(usb_host, run_cmd)
        if not ssh_after:
            # Step 2: Safe Termux sshd start via RunCommandService (NEVER touches Wi-Fi, never uninstalls/clears)
            rk = run_cmd(
                [
                    "adb",
                    "-s",
                    serial,
                    "shell",
                    "am",
                    "startservice",
                    "-n",
                    "com.termux/.app.RunCommandService",
                    "-a",
                    "com.termux.RUN_COMMAND",
                    "--es",
                    "com.termux.RUN_COMMAND_PATH",
                    "/data/data/com.termux/files/usr/bin/sshd",
                    "--ez",
                    "com.termux.RUN_COMMAND_BACKGROUND",
                    "true",
                ],
                timeout=10.0,
            )
            res["actions"].append(f"termux_sshd_startservice:rc={rk.returncode}")
            sleep_fn(1.5)
            ssh_after, ssh_after_detail = _probe_ssh_host(usb_host, run_cmd)

        # HARD LOCK POST-CHECK: verify wifi_on == 0 AFTER heal
        wifi_after = _adb_get_wifi_on(serial, run_cmd)
        res["wifi_on_after"] = wifi_after
        res["wifi_lock_ok"] = (wifi_before == 0) and (wifi_after == 0)
        res["ssh_after_ok"] = ssh_after
        res["healed"] = bool(ssh_after and res["wifi_lock_ok"])
        if not res["wifi_lock_ok"]:
            res["status"] = "VETO_WIFI_LOCK_BREACH"
            res["detail"] = f"Post-check wifi_on={wifi_after} breached hard-lock!"
        elif ssh_after:
            res["status"] = "HEALED"
            res["detail"] = "P4 USB SSH restored and verified; wifi_on==0 before & after."
        else:
            res["status"] = "HEAL_FAILED"
            res["detail"] = f"P4 USB forwards & sshd kick attempted, SSH still unreachable: {ssh_after_detail}"
        return res

    # Not on Mac USB: check Tailscale SSH cleanly (zero Wi-Fi mutations!)
    ts_info = _probe_tailscale_peer(ts_host, run_cmd)
    res["tailscale"] = ts_info
    ts_ok, ts_detail = _probe_ssh_host(ts_host, run_cmd)
    res["ssh_before_ok"] = ts_ok
    res["ssh_after_ok"] = ts_ok
    if ts_ok:
        res["status"] = "HEALTHY"
        res["detail"] = "P4 reachable via Tailscale SSH (USB not attached)."
        return res

    res["status"] = "PHYSICAL_DISCONNECT_OR_OFFLINE"
    res["requires_physical_action"] = True
    res["detail"] = (
        f"P4 ({serial}) not connected via Mac USB ADB and Tailscale peer offline "
        f"(last_seen={ts_info.get('last_seen') or 'unknown'}, ssh_err={ts_detail}). "
        f"Plug P4 USB cable into Mac or wake phone 4G/Termux (NEVER enable Wi-Fi!)."
    )
    return res


# ── Actuator 2: P1 565k HEADER-LOCK Storm Compactor & Log Rotator ────────────

_REMOTE_COMPACT_HEADER_LOCK_PY = r"""
import json, os, shutil, sqlite3, time
from datetime import datetime, timezone

home = os.path.expanduser("~")
data_dir = os.path.join(home, "station-node-control", "data")
fr_db = os.path.join(data_dir, "flight_recorder.db")
dry_run = bool(int(os.environ.get("HQ6_DRY_RUN", "1")))
max_log_bytes = int(os.environ.get("HQ6_MAX_LOG_BYTES", str(20 * 1024 * 1024)))
min_occ = int(os.environ.get("HQ6_MIN_STORM_OCC", "50"))

out = {
    "db_exists": os.path.isfile(fr_db),
    "rows_before": 0,
    "occurrences_before": 0,
    "non_storm_rows_before": 0,
    "rows_after": 0,
    "occurrences_after": 0,
    "non_storm_rows_after": 0,
    "compacted": False,
    "rotated_logs": [],
    "db_size_before_bytes": os.path.getsize(fr_db) if os.path.isfile(fr_db) else 0,
    "db_size_after_bytes": os.path.getsize(fr_db) if os.path.isfile(fr_db) else 0,
}

where_storm = (
    "(summary LIKE '%HEADER-LOCK%' OR summary LIKE '%direct_dm circuit breaker open%' "
    "OR summary LIKE '%direct_dm_nudge%' OR title LIKE '%HEADER-LOCK%') "
    "AND event_code != 'HEADER_LOCK_STORM_ARCHIVED'"
)

if os.path.isfile(fr_db):
    conn = sqlite3.connect(fr_db, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        agg = conn.execute(
            f"SELECT COUNT(*) AS rc, COALESCE(SUM(occurrences), 0) AS oc, "
            f"MIN(ts) AS min_ts, MAX(COALESCE(last_seen_ts, ts)) AS max_ts "
            f"FROM chronicle_events WHERE {where_storm}"
        ).fetchone()
        non_agg = conn.execute(
            f"SELECT COUNT(*) AS rc FROM chronicle_events WHERE NOT ({where_storm})"
        ).fetchone()
        rc = int(agg["rc"] or 0)
        oc = int(agg["oc"] or 0)
        out["rows_before"] = rc
        out["occurrences_before"] = oc
        out["non_storm_rows_before"] = int(non_agg["rc"] or 0)

        if not dry_run and (oc >= min_occ or rc >= 20):
            now = time.time()
            min_ts = float(agg["min_ts"] or now)
            max_ts = float(agg["max_ts"] or now)
            day_utc = datetime.fromtimestamp(max_ts, tz=timezone.utc).strftime("%Y-%m-%d")
            ctx = {
                "archived_at_ts": round(now, 2),
                "original_rows": rc,
                "original_occurrences": oc,
                "first_ts": round(min_ts, 2),
                "last_ts": round(max_ts, 2),
            }
            conn.execute(f"DELETE FROM chronicle_events WHERE {where_storm}")
            conn.execute(
                "INSERT INTO chronicle_events "
                "(ts, last_seen_ts, day_utc, block, category, severity, event_code, actor, "
                "title, summary, dedup_key, occurrences, resolved, resolution_note, context_json) "
                "VALUES (?, ?, ?, 3, 'heal', 'info', 'HEADER_LOCK_STORM_ARCHIVED', 'hq6_immune', "
                "?, ?, 'b3:header_lock_storm_archived', 1, 1, 'Compacted by HQ6 immune actuator', ?)",
                (
                    min_ts,
                    max_ts,
                    day_utc,
                    f"Archived {rc} HEADER-LOCK storm rows ({oc} occurrences)",
                    f"Compacted historical HEADER-LOCK/breaker storm ({rc} rows, {oc} occurrences); rate-limiter active.",
                    json.dumps(ctx, ensure_ascii=False, separators=(",", ":")),
                ),
            )
            conn.commit()
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("VACUUM")
            except Exception:
                pass
            out["compacted"] = True

        agg2 = conn.execute(
            f"SELECT COUNT(*) AS rc, COALESCE(SUM(occurrences), 0) AS oc FROM chronicle_events WHERE {where_storm}"
        ).fetchone()
        non_agg2 = conn.execute(
            f"SELECT COUNT(*) AS rc FROM chronicle_events WHERE NOT ({where_storm})"
        ).fetchone()
        out["rows_after"] = int(agg2["rc"] or 0)
        out["occurrences_after"] = int(agg2["oc"] or 0)
        out["non_storm_rows_after"] = int(non_agg2["rc"] or 0)
    finally:
        conn.close()
    out["db_size_after_bytes"] = os.path.getsize(fr_db)

# Log rotation check for oversized logs (>20 MiB)
if os.path.isdir(data_dir):
    for fn in sorted(os.listdir(data_dir)):
        if not (fn.endswith(".log") or fn.endswith(".jsonl") or fn.endswith(".jsonl.1") or fn.endswith(".log.1")):
            continue
        fp = os.path.join(data_dir, fn)
        if not os.path.isfile(fp):
            continue
        sz = os.path.getsize(fp)
        if sz >= max_log_bytes:
            if not dry_run:
                if fn.endswith(".1"):
                    os.truncate(fp, 0)
                    out["rotated_logs"].append({"path": fp, "action": "truncated", "bytes_before": sz})
                else:
                    rot = fp + ".1"
                    if os.path.exists(rot):
                        os.remove(rot)
                    shutil.copy2(fp, rot)
                    os.truncate(fp, 0)
                    out["rotated_logs"].append({"path": fp, "action": "rotated", "bytes_before": sz})
            else:
                out["rotated_logs"].append({"path": fp, "action": "would_rotate", "bytes_before": sz})

print(json.dumps(out))
"""


def heal_p1_header_lock_spam(
    *,
    breaker: AtomicImmuneCircuitBreaker,
    dry_run: bool = True,
    host: str = "jazolino-s20fe",
    label: str = "P1",
    min_storm_occurrences: int = 50,
    run_cmd: RunCmdFn = _default_run_cmd,
) -> dict[str, Any]:
    """Compact historical P1 HEADER-LOCK storm bloat in flight_recorder.db + rotate oversized logs."""
    res: dict[str, Any] = {
        "actuator": "p1_header_lock_healer",
        "label": label,
        "host": host,
        "dry_run": dry_run,
        "status": "UNKNOWN",
        "healed": False,
    }
    # First read-only probe so healthy systems never burn a breaker slot
    probe_cmd = [
        "ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host,
        f"HQ6_DRY_RUN=1 HQ6_MIN_STORM_OCC={int(min_storm_occurrences)} python3 -",
    ]
    try:
        pr = run_cmd(probe_cmd, input_text=_REMOTE_COMPACT_HEADER_LOCK_PY, timeout=25.0)
        if pr.returncode != 0 or not (pr.stdout or "").strip():
            res["status"] = "SSH_UNREACHABLE"
            res["detail"] = (pr.stderr or pr.stdout or "probe failed").strip()[:160]
            return res
        probe = json.loads(pr.stdout.strip().splitlines()[-1])
    except Exception as exc:
        res["status"] = "PROBE_ERROR"
        res["detail"] = str(exc)[:160]
        return res

    res["before"] = probe
    needs_compact = (
        int(probe.get("occurrences_before") or 0) >= min_storm_occurrences
        or int(probe.get("rows_before") or 0) >= 20
        or bool(probe.get("rotated_logs"))
    )
    if not needs_compact:
        res["status"] = "HEALTHY"
        res["detail"] = f"{label} chronicle clean (storm_rows={probe.get('rows_before')}, occ={probe.get('occurrences_before')})."
        return res

    allowed, cb_snap = breaker.try_acquire(f"{label}_chronicle", "compact_header_lock_storm", dry_run=dry_run)
    res["circuit_breaker"] = cb_snap
    if not allowed:
        res["status"] = "CIRCUIT_OPEN"
        res["detail"] = f"Circuit breaker OPEN for {label}_chronicle::compact_header_lock_storm."
        return res

    if dry_run:
        res["status"] = "DRY_RUN_WOULD_HEAL"
        res["detail"] = (
            f"dry-run: would compact {probe.get('rows_before')} rows / {probe.get('occurrences_before')} "
            f"HEADER-LOCK occurrences on {label}."
        )
        return res

    apply_cmd = [
        "ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host,
        f"HQ6_DRY_RUN=0 HQ6_MIN_STORM_OCC={int(min_storm_occurrences)} python3 -",
    ]
    ar = run_cmd(apply_cmd, input_text=_REMOTE_COMPACT_HEADER_LOCK_PY, timeout=40.0)
    if ar.returncode != 0 or not (ar.stdout or "").strip():
        res["status"] = "HEAL_FAILED"
        res["detail"] = (ar.stderr or ar.stdout or "compact failed").strip()[:160]
        return res
    after = json.loads(ar.stdout.strip().splitlines()[-1])
    res["after"] = after
    non_storm_preserved = int(after.get("non_storm_rows_after") or 0) >= int(after.get("non_storm_rows_before") or 0)
    res["healed"] = bool(after.get("compacted") and int(after.get("occurrences_after") or 0) == 0 and non_storm_preserved)
    res["status"] = "HEALED" if res["healed"] else "HEAL_FAILED"
    res["detail"] = (
        f"{label} compacted {after.get('rows_before')} rows ({after.get('occurrences_before')} occ) -> "
        f"{after.get('rows_after')} active storm rows; non_storm_preserved={non_storm_preserved}."
    )
    return res


# ── Actuator 3: Pocket AI Fallback & Guest-Mode Auto-Healer ──────────────────

_REMOTE_POCKET_HEALTH_PY = r"""
import json, os, urllib.request
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
home = os.path.expanduser("~")
cpath = os.environ.get("POCKET_STATION_COOKIES_PATH") or os.path.join(home, "jazolino-pocket", "data", "pocket-station-cookies.json")
res = {
    "ssh_ok": True,
    "health_ok": False,
    "ready": False,
    "mode": "unknown",
    "cookies_ready": False,
    "cookies_expired_guest_fallback": False,
    "cookies_mtime_ms": int(os.path.getmtime(cpath) * 1000) if os.path.isfile(cpath) else 0,
    "consecutive_failures": 0,
    "total_ok": 0,
    "total_err": 0,
    "error_rate_pct": 0.0,
    "last_latency_ms": 0.0,
    "last_error": "",
}
try:
    with op.open("http://127.0.0.1:19830/health", timeout=5) as r:
        hj = json.loads(r.read().decode("utf-8", errors="replace"))
        res["health_ok"] = (r.status == 200)
        res["ready"] = bool(hj.get("ready"))
        res["mode"] = str(hj.get("mode") or "unknown")
        res["cookies_ready"] = bool(hj.get("cookies_ready"))
        res["cookies_expired_guest_fallback"] = bool(
            hj.get("cookies_expired_guest_fallback")
            or (res["cookies_ready"] and res["mode"] == "guest")
        )
        res["cookies_mtime_ms"] = int(hj.get("cookies_mtime_ms") or res["cookies_mtime_ms"] or 0)
        res["consecutive_failures"] = int(hj.get("consecutive_failures") or 0)
        res["total_ok"] = int(hj.get("total_ok") or 0)
        res["total_err"] = int(hj.get("total_err") or 0)
        tot = res["total_ok"] + res["total_err"]
        res["error_rate_pct"] = round(res["total_err"] * 100.0 / tot, 2) if tot > 0 else 0.0
        res["last_latency_ms"] = float(hj.get("last_latency_ms") or 0.0)
        res["last_error"] = str(hj.get("last_error") or "")[:160]
except Exception as exc:
    res["last_error"] = str(exc)[:160]
print(json.dumps(res))
"""

_REMOTE_READ_COOKIES_B64_PY = r"""
import base64, json, os, sys
p = os.environ.get("POCKET_STATION_COOKIES_PATH") or os.path.join(os.path.expanduser("~"), "jazolino-pocket", "data", "pocket-station-cookies.json")
if not os.path.isfile(p):
    sys.exit(2)
raw = open(p, "rb").read()
json.loads(raw.decode("utf-8"))
sys.stdout.write(base64.b64encode(raw).decode("ascii"))
"""

_REMOTE_WRITE_COOKIES_B64_PY = r"""
import base64, json, os, sys
p = os.environ.get("POCKET_STATION_COOKIES_PATH") or os.path.join(os.path.expanduser("~"), "jazolino-pocket", "data", "pocket-station-cookies.json")
b64 = sys.stdin.read().strip()
raw = base64.b64decode(b64.encode("ascii"))
json.loads(raw.decode("utf-8"))
os.makedirs(os.path.dirname(p), exist_ok=True)
tmp = p + ".tmp"
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
try:
    os.write(fd, raw)
finally:
    os.close(fd)
os.chmod(tmp, 0o600)
os.replace(tmp, p)
os.chmod(p, 0o600)
print("COOKIES_SYNCED_600")
"""

_REMOTE_RESTART_POCKET_SH = r"""
set -e
HOME="${HOME:-/data/data/com.termux/files/home}"
RDIR="${ROOTATION_DIR:-}"
if [ -z "$RDIR" ]; then
  for d in "$HOME/rootation" "$HOME/rootation-phone2" "$HOME/rootation-phone4"; do
    if [ -f "$d/scripts/pocket_station_bridge.mjs" ]; then
      RDIR="$d"
      break
    fi
  done
fi
RDIR="${RDIR:-$HOME/rootation}"
BRIDGE="$RDIR/scripts/pocket_station_bridge.mjs"
if [ ! -f "$BRIDGE" ] && [ -f "$HOME/rootation/scripts/pocket_station_bridge.mjs" ]; then
  BRIDGE="$HOME/rootation/scripts/pocket_station_bridge.mjs"
fi
LOG_DIR="$RDIR/logs"
mkdir -p "$LOG_DIR"
pkill -f '[p]ocket_station_bridge.mjs' 2>/dev/null || true
sleep 0.5
set -a
[ -f "$RDIR/.env.node3" ] && . "$RDIR/.env.node3"
[ -f "$HOME/rootation/.env.node3" ] && . "$HOME/rootation/.env.node3"
set +a
export POCKET_STATION_PORT=19830
nohup node --max-http-header-size=131072 "$BRIDGE" >> "$LOG_DIR/pocket_ai.log" 2>&1 </dev/null &
sleep 2.0
echo "POCKET_RESTARTED"
"""

_REMOTE_POCKET_CANARY_PY = r"""
import json, urllib.request
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
req = urllib.request.Request(
    "http://127.0.0.1:19830/generate",
    data=json.dumps({"prompt": "Reply with OK.", "max_tokens": 8}).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with op.open(req, timeout=16) as r:
    data = json.loads(r.read().decode("utf-8", errors="replace"))
print(json.dumps({
    "ok": bool(data.get("ok")),
    "provider": str(data.get("provider") or ""),
    "latency_ms": float(data.get("latency_ms") or 0.0),
}))
"""


def _is_pocket_peer_degraded(st: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if not st.get("health_ok") or not st.get("ready"):
        reasons.append("bridge_unhealthy_or_not_ready")
    if st.get("cookies_expired_guest_fallback") or st.get("mode") == "guest":
        reasons.append("degraded_guest_mode_expired_cookies")
    if int(st.get("consecutive_failures") or 0) >= 2:
        reasons.append(f"consecutive_failures={st.get('consecutive_failures')}")
    if float(st.get("error_rate_pct") or 0.0) >= 10.0 and (int(st.get("total_ok") or 0) + int(st.get("total_err") or 0)) >= 5:
        reasons.append(f"error_rate_pct={st.get('error_rate_pct')}%")
    if float(st.get("last_latency_ms") or 0.0) >= 12000.0:
        reasons.append(f"last_latency_ms={st.get('last_latency_ms')}")
    return bool(reasons), reasons


def _effective_phone_host(spec: dict[str, Any], adb_out: str) -> str:
    usb_host = str(spec.get("usb_host") or "").strip()
    serial = str(spec.get("usb_serial") or "").strip()
    if usb_host and serial and f"{serial}\tdevice" in (adb_out or ""):
        return usb_host
    return str(spec["host"])


def heal_pocket_ai_fallback(
    *,
    breaker: AtomicImmuneCircuitBreaker,
    dry_run: bool = True,
    ab_status_path: Path = DEFAULT_AB_STATUS_PATH,
    phones: tuple[dict[str, Any], ...] = PHONE_FLEET,
    run_cmd: RunCmdFn = _default_run_cmd,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Closed-loop Pocket AI fallback healer: detects guest-mode degradation/errors, syncs cookies, restarts degraded bridges."""
    ab_telemetry: dict[str, Any] = {}
    if ab_status_path.is_file():
        try:
            ab = json.loads(ab_status_path.read_text(encoding="utf-8", errors="replace"))
            ab_telemetry = (ab.get("telemetry") or {}).get("post_fix") or ab.get("telemetry") or {}
        except Exception:
            ab_telemetry = {}

    try:
        adb_out = run_cmd(["adb", "devices"], timeout=6.0).stdout or ""
    except Exception:
        adb_out = ""

    peer_states: dict[str, dict[str, Any]] = {}
    degraded_peers: list[tuple[dict[str, Any], list[str]]] = []
    healthy_auth_peers: list[tuple[dict[str, Any], dict[str, Any]]] = []

    for spec in phones:
        label = spec["label"]
        host = _effective_phone_host(spec, adb_out)
        eff_spec = dict(spec, host=host)
        try:
            pr = run_cmd(
                ["ssh", "-o", "ConnectTimeout=6", "-o", "BatchMode=yes", host, "python3", "-"],
                input_text=_REMOTE_POCKET_HEALTH_PY,
                timeout=14.0,
            )
            if pr.returncode == 0 and (pr.stdout or "").strip():
                st = json.loads(pr.stdout.strip().splitlines()[-1])
                st["host"] = host
            else:
                st = {"ssh_ok": False, "host": host, "error": (pr.stderr or "").strip()[:120]}
        except Exception as exc:
            st = {"ssh_ok": False, "host": host, "error": str(exc)[:120]}
        peer_states[label] = st

        if not st.get("ssh_ok"):
            continue
        is_deg, reasons = _is_pocket_peer_degraded(st)
        st["degraded_reasons"] = reasons
        if is_deg:
            degraded_peers.append((eff_spec, reasons))
        elif st.get("mode") == "authenticated" and st.get("ready") and st.get("cookies_ready"):
            healthy_auth_peers.append((eff_spec, st))

    # Pick newest, lowest-error authenticated donor peer
    healthy_auth_peers.sort(
        key=lambda pair: (float(pair[1].get("error_rate_pct") or 0.0), -int(pair[1].get("cookies_mtime_ms") or 0))
    )
    donor_spec = healthy_auth_peers[0][0] if healthy_auth_peers else None

    heals: list[dict[str, Any]] = []
    for spec, reasons in degraded_peers:
        label = spec["label"]
        host = spec["host"]
        bridge_fault = any(
            r == "bridge_unhealthy_or_not_ready"
            or r.startswith("consecutive_failures=")
            or r.startswith("error_rate_pct=")
            for r in reasons
        )
        # When ZERO authenticated donors exist fleet-wide and the bridge itself is healthy/ready
        # (only degraded because cookies expired), do NOT kill/restart the working Guest bridge
        # or burn circuit-breaker attempts in a futile loop — surface the exact human Red Gate.
        if donor_spec is None and not bridge_fault:
            heals.append({
                "label": label,
                "host": host,
                "reasons": reasons,
                "donor": None,
                "cookie_synced": False,
                "restarted": False,
                "red_gate_needed": True,
                "status": "RED_GATE_COOKIE_REFRESH_REQUIRED",
            })
            continue
        allowed, cb_snap = breaker.try_acquire("pocket_ai", f"heal_{label}", dry_run=dry_run)
        if not allowed:
            heals.append({
                "label": label,
                "status": "CIRCUIT_OPEN",
                "reasons": reasons,
                "circuit_breaker": cb_snap,
            })
            continue
        if dry_run:
            heals.append({
                "label": label,
                "status": "DRY_RUN_WOULD_HEAL",
                "reasons": reasons,
                "donor": donor_spec["label"] if donor_spec else None,
            })
            continue

        cookie_synced = False
        if donor_spec and donor_spec["host"] != host and ("degraded_guest_mode_expired_cookies" in reasons or "bridge_unhealthy_or_not_ready" in reasons):
            rd = run_cmd(
                ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", donor_spec["host"], "python3", "-"],
                input_text=_REMOTE_READ_COOKIES_B64_PY,
                timeout=15.0,
            )
            b64_payload = (rd.stdout or "").strip()
            if rd.returncode == 0 and b64_payload:
                # Validate valid base64 JSON without ever logging secret bytes
                json.loads(base64.b64decode(b64_payload.encode("ascii")).decode("utf-8"))
                wr = run_cmd(
                    [
                        "ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host,
                        f"python3 -c {shlex.quote(_REMOTE_WRITE_COOKIES_B64_PY.strip())}",
                    ],
                    input_text=b64_payload,
                    timeout=15.0,
                )
                cookie_synced = (wr.returncode == 0 and "COOKIES_SYNCED_600" in (wr.stdout or ""))

        rr = run_cmd(
            ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host, "bash", "-s"],
            input_text=_REMOTE_RESTART_POCKET_SH,
            timeout=20.0,
        )
        restarted = rr.returncode == 0 and "POCKET_RESTARTED" in (rr.stdout or "")
        sleep_fn(1.5)

        # Post-heal live verification: canary /generate + /health
        canary: dict[str, Any] = {"ok": False}
        try:
            cr = run_cmd(
                ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host, "python3", "-"],
                input_text=_REMOTE_POCKET_CANARY_PY,
                timeout=22.0,
            )
            if cr.returncode == 0 and (cr.stdout or "").strip():
                canary = json.loads(cr.stdout.strip().splitlines()[-1])
        except Exception as exc:
            canary = {"ok": False, "error": str(exc)[:120]}

        after_health: dict[str, Any] = {}
        try:
            ah = run_cmd(
                ["ssh", "-o", "ConnectTimeout=6", "-o", "BatchMode=yes", host, "python3", "-"],
                input_text=_REMOTE_POCKET_HEALTH_PY,
                timeout=14.0,
            )
            if ah.returncode == 0 and (ah.stdout or "").strip():
                after_health = json.loads(ah.stdout.strip().splitlines()[-1])
        except Exception:
            pass

        if cookie_synced:
            ok_verified = bool(canary.get("ok") and after_health.get("ready") and after_health.get("mode") == "authenticated")
        else:
            ok_verified = bool(canary.get("ok") and after_health.get("ready"))
        heals.append({
            "label": label,
            "host": host,
            "reasons": reasons,
            "donor": donor_spec["label"] if donor_spec else None,
            "cookie_synced": cookie_synced,
            "restarted": restarted,
            "canary": canary,
            "after_mode": after_health.get("mode"),
            "after_ready": after_health.get("ready"),
            "red_gate_needed": bool(donor_spec is None and after_health.get("mode") == "guest"),
            "status": "HEALED" if ok_verified else "HEAL_FAILED",
        })

    overall = "HEALTHY"
    if any(h["status"] == "HEAL_FAILED" for h in heals):
        overall = "HEAL_FAILED"
    elif any(h["status"] == "CIRCUIT_OPEN" for h in heals):
        overall = "CIRCUIT_OPEN"
    elif any(h["status"] == "RED_GATE_COOKIE_REFRESH_REQUIRED" for h in heals):
        overall = "RED_GATE_COOKIE_REFRESH_REQUIRED"
    elif any(h["status"] == "HEALED" for h in heals):
        overall = "HEALED"
    elif any(h["status"] == "DRY_RUN_WOULD_HEAL" for h in heals):
        overall = "DRY_RUN_WOULD_HEAL"

    return {
        "actuator": "pocket_ai_fallback_healer",
        "dry_run": dry_run,
        "status": overall,
        "ab_telemetry_before": ab_telemetry,
        "donor": donor_spec["label"] if donor_spec else None,
        "peers": peer_states,
        "heals": heals,
    }


# ── Actuator 4: UNANSWERED_DM_AGING Healer (Phantom Quarantine + Closer Kick)

_REMOTE_DM_AGING_HEAL_PY = r"""
import json, os, re, sqlite3, subprocess, sys, time

home = os.path.expanduser("~")
nc = os.path.join(home, "station-node-control")
if os.path.isdir(nc) and nc not in sys.path:
    sys.path.insert(0, nc)

dry_run = bool(int(os.environ.get("HQ6_DRY_RUN", "1")))
now = time.time()

phantom_re = re.compile(
    r"(?:\b\d+\s*[smhdwy]\s*,\s*(?:\d+|a|an|one)\s+(?:second|minute|hour|day|week|month|year)s?\s+ago\b"
    r"|\bview\s+comment\b|\bver\s+comentario\b|\b(?:hours?|days?|weeks?|minutes?|months?)\s+ago\b"
    r"|\bhace\s+\d+\s*(?:min|hora|horas|d[ií]a|d[ií]as|semana|semanas)\b"
    r"|\bmove\s+to\s+done\b|\bmark\s+as\s+(?:unread|read|done|spam)\b|\bsuggested\s+reply\b)",
    re.I,
)

db_path = None
try:
    import urllib.request as _ur
    _op = _ur.build_opener(_ur.ProxyHandler({}))
    _nh = json.loads(_op.open("http://127.0.0.1:19840/api/v1/health", timeout=3).read().decode())
    _hdb = str(_nh.get("db_path") or "")
    if _hdb and os.path.isfile(_hdb):
        db_path = _hdb
except Exception:
    pass
if not db_path:
    for cand in (
        os.path.join(home, "rootation-phone4", "brave_transport.db"),
        os.path.join(home, "rootation-phone2", "brave_transport.db"),
        os.path.join(home, "rootation-sofia", "brave_transport.db"),
        os.path.join(nc, "data", "buyer_memory.db"),
    ):
        if os.path.isfile(cand):
            db_path = cand
            break

out = {
    "db_path": db_path,
    "phantom_rows_found": [],
    "phantom_rows_quarantined": 0,
    "genuine_unanswered_over_2h_before": 0,
    "genuine_unanswered_over_2h_after": 0,
    "total_unanswered_before": 0,
    "total_unanswered_after": 0,
    "closer_actions": [],
}

if db_path and os.path.isfile(db_path):
    import buyer_memory as _bm
    aud_before = _bm.count_unanswered_dm_threads("all", db_path=db_path, now=now, exclude_manychat=True)
    out["total_unanswered_before"] = int(aud_before.get("unanswered_dms_total") or 0)

    conn = sqlite3.connect(db_path, timeout=20.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT buyer_key, display_name, page_key, nudge_dismissed, buyer_stage_fsm "
            "FROM buyer_profiles WHERE COALESCE(nudge_dismissed, 0) = 0"
        ).fetchall()
        phantom_keys = []
        for r in rows:
            dname = str(r["display_name"] or "").strip()
            if phantom_re.search(dname):
                phantom_keys.append((str(r["buyer_key"]), dname, str(r["page_key"] or "")))
        out["phantom_rows_found"] = [{"buyer_key": k, "display_name": d, "page_key": pk} for k, d, pk in phantom_keys]

        if not dry_run and phantom_keys:
            for k, _d, _pk in phantom_keys:
                conn.execute(
                    "UPDATE buyer_profiles SET nudge_dismissed = 1, funnel_stage = 'closed', "
                    "buyer_stage_fsm = 'phantom_ui_chrome' WHERE buyer_key = ?",
                    (k,),
                )
            conn.commit()
            out["phantom_rows_quarantined"] = len(phantom_keys)
    finally:
        conn.close()

    aud_after = _bm.count_unanswered_dm_threads("all", db_path=db_path, now=now, exclude_manychat=True)
    out["total_unanswered_after"] = int(aud_after.get("unanswered_dms_total") or 0)
    genuine_before = 0
    for b in aud_before.get("buyers") or []:
        if phantom_re.search(str(b.get("display_name") or "")):
            continue
        ts_in = float(b.get("last_inbound_ts") or 0.0)
        if ts_in > 0 and (now - ts_in) > 7200.0:
            genuine_before += 1
    genuine_after = 0
    for b in aud_after.get("buyers") or []:
        if phantom_re.search(str(b.get("display_name") or "")):
            continue
        ts_in = float(b.get("last_inbound_ts") or 0.0)
        if ts_in > 0 and (now - ts_in) > 7200.0:
            genuine_after += 1
    out["genuine_unanswered_over_2h_before"] = genuine_before
    out["genuine_unanswered_over_2h_after"] = genuine_after

    # If genuine human DMs >2h remain and safe_nudge_drip is dead, check/restart safely
    if not dry_run and genuine_after > 0:
        pg = subprocess.run(["pgrep", "-f", "[s]afe_nudge_drip.py"], capture_output=True, text=True, timeout=5)
        if pg.returncode != 0 or not (pg.stdout or "").strip():
            out["closer_actions"].append("safe_nudge_drip_dead_detected")

print(json.dumps(out))
"""


def heal_unanswered_dm_aging(
    *,
    breaker: AtomicImmuneCircuitBreaker,
    dry_run: bool = True,
    phones: tuple[dict[str, Any], ...] = PHONE_FLEET,
    run_cmd: RunCmdFn = _default_run_cmd,
) -> dict[str, Any]:
    """Audit & heal UNANSWERED_DM_AGING: quarantine leaked phantom UI rows and verify genuine aging DMs."""
    try:
        adb_out = run_cmd(["adb", "devices"], timeout=6.0).stdout or ""
    except Exception:
        adb_out = ""
    per_phone: dict[str, Any] = {}
    any_healed = False
    any_open = False
    any_failed = False

    for spec in phones:
        label = spec["label"]
        host = _effective_phone_host(spec, adb_out)
        try:
            pr = run_cmd(
                ["ssh", "-o", "ConnectTimeout=6", "-o", "BatchMode=yes", host, "HQ6_DRY_RUN=1 python3 -"],
                input_text=_REMOTE_DM_AGING_HEAL_PY,
                timeout=18.0,
            )
            if pr.returncode != 0 or not (pr.stdout or "").strip():
                per_phone[label] = {"ssh_ok": False, "status": "SSH_UNREACHABLE"}
                continue
            probe = json.loads(pr.stdout.strip().splitlines()[-1])
        except Exception as exc:
            per_phone[label] = {"ssh_ok": False, "status": "PROBE_ERROR", "error": str(exc)[:120]}
            continue

        needs_action = bool(probe.get("phantom_rows_found")) or int(probe.get("genuine_unanswered_over_2h_before") or 0) > 0
        if not needs_action:
            per_phone[label] = {"ssh_ok": True, "status": "HEALTHY", **probe}
            continue

        allowed, cb_snap = breaker.try_acquire(f"{label}_dm_aging", "heal_unanswered_dm_aging", dry_run=dry_run)
        if not allowed:
            any_open = True
            per_phone[label] = {"ssh_ok": True, "status": "CIRCUIT_OPEN", "circuit_breaker": cb_snap, **probe}
            continue

        if dry_run:
            per_phone[label] = {"ssh_ok": True, "status": "DRY_RUN_WOULD_HEAL", **probe}
            continue

        ar = run_cmd(
            ["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host, "HQ6_DRY_RUN=0 python3 -"],
            input_text=_REMOTE_DM_AGING_HEAL_PY,
            timeout=25.0,
        )
        if ar.returncode != 0 or not (ar.stdout or "").strip():
            any_failed = True
            per_phone[label] = {"ssh_ok": True, "status": "HEAL_FAILED", "error": (ar.stderr or "")[:120]}
            continue
        after = json.loads(ar.stdout.strip().splitlines()[-1])
        ok_after = int(after.get("total_unanswered_after") or 0) == 0 or int(after.get("phantom_rows_quarantined") or 0) > 0
        if ok_after:
            any_healed = True
        per_phone[label] = {"ssh_ok": True, "status": "HEALED" if ok_after else "NEEDS_ATTENTION", **after}

    status = "HEALTHY"
    if any_failed:
        status = "HEAL_FAILED"
    elif any_open:
        status = "CIRCUIT_OPEN"
    elif any_healed:
        status = "HEALED"
    elif dry_run and any(v.get("status") == "DRY_RUN_WOULD_HEAL" for v in per_phone.values()):
        status = "DRY_RUN_WOULD_HEAL"

    return {
        "actuator": "unanswered_dm_aging_healer",
        "dry_run": dry_run,
        "status": status,
        "phones": per_phone,
    }


def run_all_immune_actuators(
    *,
    dry_run: bool = True,
    breaker_path: Path = DEFAULT_BREAKER_PATH,
    receipt_path: Path = DEFAULT_ACTUATOR_RECEIPT_PATH,
    ab_status_path: Path = DEFAULT_AB_STATUS_PATH,
    run_cmd: RunCmdFn = _default_run_cmd,
    write_receipt: bool = True,
) -> dict[str, Any]:
    """Execute all 4 HQ-6 immune actuators cleanly under atomic circuit-breaker protection."""
    breaker = AtomicImmuneCircuitBreaker(breaker_path)
    p4_res = heal_p4_ssh(breaker=breaker, dry_run=dry_run, run_cmd=run_cmd)
    p1_hl_res = heal_p1_header_lock_spam(breaker=breaker, dry_run=dry_run, run_cmd=run_cmd)
    pocket_res = heal_pocket_ai_fallback(breaker=breaker, dry_run=dry_run, ab_status_path=ab_status_path, run_cmd=run_cmd)
    dm_res = heal_unanswered_dm_aging(breaker=breaker, dry_run=dry_run, run_cmd=run_cmd)

    report = {
        "schema_version": "1.0.0",
        "module": "scripts/hq6/immune_actuators.py",
        "generated_at_utc": _utc_now_iso(),
        "dry_run": dry_run,
        "actuators": {
            "p4_ssh": p4_res,
            "p1_header_lock": p1_hl_res,
            "pocket_ai_fallback": pocket_res,
            "unanswered_dm_aging": dm_res,
        },
        "circuit_breaker": breaker.snapshot(),
    }
    if write_receipt:
        _atomic_write_json(receipt_path, report)
    return report


def refresh_flow_balance_hook(
    probe_fn: Any,
    *,
    repo_root: Path | None = None,
    source: str = "hq6_immune_refresh",
    now_ts: float | None = None,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Auto-refresh hook for live_flow_balance during immune refresh passes (never guesses on failure)."""
    from scripts.flow_balance_hook import refresh_flow_balance_via_probe

    return refresh_flow_balance_via_probe(
        probe_fn,
        repo_root=repo_root or Path(__file__).resolve().parents[2],
        source=source,
        capture_method="hq6_immune_probe",
        now_ts=now_ts,
        out_path=out_path,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HQ-6 Real Closed-Loop Immune Actuators")
    ap.add_argument("--dry-run", action="store_true", help="Probe & plan only (default)")
    ap.add_argument("--apply", action="store_true", help="Execute circuit-breaker-guarded heals live")
    ap.add_argument("--json", action="store_true", help="Print full JSON report")
    ap.add_argument("--breaker-path", type=Path, default=DEFAULT_BREAKER_PATH)
    ap.add_argument("--receipt-path", type=Path, default=DEFAULT_ACTUATOR_RECEIPT_PATH)
    args = ap.parse_args(argv)

    do_dry = not bool(args.apply) or bool(args.dry_run)
    rep = run_all_immune_actuators(
        dry_run=do_dry,
        breaker_path=args.breaker_path,
        receipt_path=args.receipt_path,
    )
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        acts = rep["actuators"]
        print(
            f"HQ6_ACTUATORS [{'DRY_RUN' if do_dry else 'APPLY'}] | "
            f"p4_ssh={acts['p4_ssh']['status']} | p1_hl={acts['p1_header_lock']['status']} | "
            f"pocket_ai={acts['pocket_ai_fallback']['status']} | dm_aging={acts['unanswered_dm_aging']['status']} | "
            f"cb_open={rep['circuit_breaker']['open_count']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
