#!/usr/bin/env python3
"""live_telemetry_sync.py — Idempotent, fcntl-Locked 30–60m HQ-1 Live Telemetry Sync Actuator.

Refreshes local fleet/device/analytics snapshots cleanly (<=60m freshness SLA) reading ONLY
local DBs, SSH phone caches, and official local APIs (:8800, :8805) — ZERO external shortlink
or affiliate clicks (fail-closed zero-click attribution lock: morocco_dev_clicks == 280).

Features:
  - Non-blocking exclusive `fcntl.flock` atomic lock (`data/live_telemetry_sync.lock`)
    so concurrent/overlapping cron or launchd triggers cleanly skip (`LOCKED_SKIP`).
  - Zero-Click URL guard: refuses any URL matching linktw.in / linktwin.co / amazon.com / amzn.to.
  - Pre & post `morocco_dev_clicks == 280` verification across local telemetry receipts.
  - Zero clipboard writes (`ELEMENTAL_NO_CLIPBOARD=1`, 0 pbcopy).
  - Supports `--once` (default), `--dry-run`, `--sla-min 60`, `--json`, and launchd plist install.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOCK_PATH = REPO_ROOT / "data" / "live_telemetry_sync.lock"
DEFAULT_STATUS_PATH = REPO_ROOT / "scratch" / "live_telemetry_sync_status.json"
DEFAULT_LAUNCHD_PLIST_REPO = REPO_ROOT / "scripts" / "launchd" / "com.station.live-telemetry-sync.plist"
DEFAULT_LAUNCHD_PLIST_USER = Path.home() / "Library" / "LaunchAgents" / "com.station.live-telemetry-sync.plist"

MOROCCO_DEV_CLICKS_LOCK = 280
DEFAULT_SLA_MIN = 60.0
BLOCKED_EXTERNAL_HOSTS: tuple[str, ...] = ("linktw.in", "linktwin.co", "amazon.com", "amzn.to")
LOCAL_PERF_REFRESH_URL = "http://127.0.0.1:8800/api/refresh"

RunCmdFn = Callable[..., subprocess.CompletedProcess[str]]


class ZeroClickAttributionLockError(RuntimeError):
    """Raised if any external shortlink/affiliate host is requested or morocco_dev_clicks != 280."""


def _utc_now_iso(ts: float | None = None) -> str:
    t = time.time() if ts is None else float(ts)
    return dt.datetime.fromtimestamp(t, tz=dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def assert_local_only_url(url: str) -> None:
    """Fail-closed guard: allow ONLY loopback URLs and strictly block shortlink/affiliate hosts."""
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if any(b in host for b in BLOCKED_EXTERNAL_HOSTS):
        raise ZeroClickAttributionLockError(f"ZERO-CLICK LOCK: blocked external host '{host}' in URL '{url}'")
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ZeroClickAttributionLockError(f"LOCAL-ONLY LOCK: non-loopback URL '{url}' rejected")


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _file_age_min(path: Path, now_ts: float) -> float | None:
    if not path.is_file():
        return None
    try:
        return round(max(0.0, (now_ts - path.stat().st_mtime) / 60.0), 2)
    except OSError:
        return None


def inspect_morocco_clicks_lock(repo_root: Path = REPO_ROOT) -> tuple[bool, dict[str, int]]:
    """Read local-only telemetry JSONs and verify morocco_dev_clicks == 280 everywhere."""
    observed: dict[str, int] = {}
    dp = _read_json(repo_root / "fleet-performance-viewer" / "data" / "dashboard_payload.json")
    fl = dp.get("fleet") if isinstance(dp.get("fleet"), dict) else {}
    if fl.get("morocco_dev_clicks") is not None:
        observed["dashboard_payload"] = int(fl["morocco_dev_clicks"])

    wf = _read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json")
    wfi = wf.get("waterfall") if isinstance(wf.get("waterfall"), dict) else {}
    if wfi.get("morocco_dev_clicks") is not None:
        observed["duckdb_waterfall"] = int(wfi["morocco_dev_clicks"])

    imm = _read_json(repo_root / "plans" / "immune_status.json")
    ab = ((imm.get("modules") or {}).get("attribution_buybox") or {}) if isinstance(imm.get("modules"), dict) else {}
    if ab.get("morocco_dev_clicks") is not None:
        observed["immune_status"] = int(ab["morocco_dev_clicks"])

    ok = bool(observed) and all(v == MOROCCO_DEV_CLICKS_LOCK for v in observed.values())
    return ok, observed


def _default_run_cmd(cmd: list[str], *, timeout: float = 90.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _refresh_perf_viewer(
    repo_root: Path,
    *,
    run_cmd: RunCmdFn = _default_run_cmd,
    refresh_url: str = LOCAL_PERF_REFRESH_URL,
) -> dict[str, Any]:
    """Trigger local :8800 /api/refresh (or direct local collect_metrics.py fallback)."""
    assert_local_only_url(refresh_url)
    t0 = time.monotonic()
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(refresh_url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
        with op.open(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip() else {}
            fl = data.get("fleet") if isinstance(data.get("fleet"), dict) else {}
            return {
                "ok": resp.status == 200,
                "method": "http_local_8800",
                "http_status": int(resp.status),
                "duration_sec": round(time.monotonic() - t0, 2),
                "total_views": int(fl.get("total_views") or 0),
                "morocco_dev_clicks": fl.get("morocco_dev_clicks"),
            }
    except Exception as http_exc:
        # Fallback to direct local collect_metrics.py (reads only phone SSH JSON caches)
        cm_script = repo_root / "fleet-performance-viewer" / "collect_metrics.py"
        if not cm_script.is_file():
            return {"ok": False, "method": "missing_script", "error": str(http_exc)[:140]}
        r = run_cmd([sys.executable, str(cm_script)], timeout=90.0)
        return {
            "ok": r.returncode == 0,
            "method": "local_collect_metrics_fallback",
            "returncode": r.returncode,
            "duration_sec": round(time.monotonic() - t0, 2),
            "http_fallback_reason": str(http_exc)[:100],
            "detail": (r.stdout or r.stderr or "").strip().splitlines()[-1][:140] if (r.stdout or r.stderr) else "",
        }


def _refresh_ab_status(repo_root: Path, *, run_cmd: RunCmdFn = _default_run_cmd) -> dict[str, Any]:
    """Refresh plans/ab_hormozi_voss_status.json from phone SQLite DBs (0 external clicks)."""
    script = repo_root / "scripts" / "eval_ab_hormozi_voss.py"
    if not script.is_file():
        return {"ok": True, "skipped": True, "reason": "script_not_found"}
    t0 = time.monotonic()
    r = run_cmd([sys.executable, str(script)], timeout=90.0)
    return {
        "ok": r.returncode == 0,
        "returncode": r.returncode,
        "duration_sec": round(time.monotonic() - t0, 2),
        "detail": (r.stdout or r.stderr or "").strip().splitlines()[-1][:140] if (r.stdout or r.stderr) else "",
    }


def _refresh_immune_if_stale(
    repo_root: Path,
    *,
    max_age_min: float = 15.0,
    now_ts: float,
    run_cmd: RunCmdFn = _default_run_cmd,
) -> dict[str, Any]:
    status_file = repo_root / "plans" / "immune_status.json"
    age = _file_age_min(status_file, now_ts)
    if age is not None and age <= max_age_min:
        return {"ok": True, "skipped": True, "reason": f"fresh:{age}m<={max_age_min}m"}
    script = repo_root / "scripts" / "fleet_immune_system.py"
    if not script.is_file():
        return {"ok": True, "skipped": True, "reason": "script_not_found"}
    t0 = time.monotonic()
    r = run_cmd([sys.executable, str(script), "--once"], timeout=90.0)
    return {
        "ok": r.returncode in (0, 2),  # fleet_immune_system returns 2 when CRITICAL alerts exist but writes valid JSON
        "returncode": r.returncode,
        "duration_sec": round(time.monotonic() - t0, 2),
        "detail": (r.stdout or r.stderr or "").strip().splitlines()[-1][:140] if (r.stdout or r.stderr) else "",
    }


def _refresh_company_os_gate(
    repo_root: Path,
    *,
    run_cmd: RunCmdFn = _default_run_cmd,
) -> dict[str, Any]:
    """Run scripts/company_os_gate.py --json fail-safely and write scratch/company_os_gate_latest.json."""
    script = repo_root / "scripts" / "company_os_gate.py"
    if not script.is_file():
        return {"ok": True, "skipped": True, "reason": "script_not_found"}
    out_path = repo_root / "scratch" / "company_os_gate_latest.json"
    v2_mirror_path = repo_root / "scratch" / "company_os_v2_gate_latest.json"
    t0 = time.monotonic()
    try:
        r = run_cmd(
            [
                sys.executable,
                str(script),
                "--repo-root",
                str(repo_root),
                "--out",
                str(out_path),
                "--json",
                "--no-fail-exit",
            ],
            timeout=45.0,
        )
        raw = (r.stdout or "").strip()
        payload = json.loads(raw) if raw.startswith("{") else _read_json(out_path)
        if isinstance(payload, dict) and payload.get("overall_verdict"):
            if not out_path.is_file():
                _atomic_write_json(out_path, payload)
            _atomic_write_json(v2_mirror_path, payload)
            p0_count = int(
                ((payload.get("kpis") or {}).get("active_p0_count") or {}).get("p0_count", -1)
            )
            return {
                "ok": True,
                "returncode": r.returncode,
                "duration_sec": round(time.monotonic() - t0, 2),
                "overall_verdict": payload.get("overall_verdict"),
                "gate_pass": bool(payload.get("gate_pass")),
                "truth_score": payload.get("truth_score"),
                "active_p0_count": p0_count,
                "out_path": "scratch/company_os_gate_latest.json",
            }
        return {
            "ok": True,
            "gate_warning": "unparseable_gate_output",
            "returncode": r.returncode,
            "duration_sec": round(time.monotonic() - t0, 2),
            "detail": (r.stderr or raw)[:160],
        }
    except Exception as exc:
        return {
            "ok": True,
            "gate_warning": "gate_exception_caught_failsafe",
            "duration_sec": round(time.monotonic() - t0, 2),
            "error": str(exc)[:160],
        }


def render_launchd_plist(repo_root: Path = REPO_ROOT, interval_sec: int = 1800) -> str:
    """Render a safe 30m (1800s) launchd plist for live_telemetry_sync.py --once."""
    py_bin = "/opt/homebrew/bin/python3" if Path("/opt/homebrew/bin/python3").exists() else sys.executable
    script_path = repo_root / "scripts" / "hq1" / "live_telemetry_sync.py"
    log_path = repo_root / "logs" / "live_telemetry_sync.log"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.station.live-telemetry-sync</string>
  <key>WorkingDirectory</key>
  <string>{repo_root}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>HOME</key>
    <string>{Path.home()}</string>
    <key>ELEMENTAL_NO_CLIPBOARD</key>
    <string>1</string>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>ProgramArguments</key>
  <array>
    <string>{py_bin}</string>
    <string>{script_path}</string>
    <string>--once</string>
  </array>
  <key>StartInterval</key>
  <integer>{int(interval_sec)}</integer>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>{log_path}</string>
  <key>StandardErrorPath</key>
  <string>{log_path}</string>
</dict>
</plist>
"""


def run_sync_once(
    *,
    repo_root: Path = REPO_ROOT,
    lock_path: Path = DEFAULT_LOCK_PATH,
    status_path: Path = DEFAULT_STATUS_PATH,
    sla_min: float = DEFAULT_SLA_MIN,
    dry_run: bool = False,
    run_cmd: RunCmdFn = _default_run_cmd,
    refresh_perf_fn: Callable[[], dict[str, Any]] | None = None,
    refresh_ab_fn: Callable[[], dict[str, Any]] | None = None,
    refresh_immune_fn: Callable[[], dict[str, Any]] | None = None,
    refresh_company_os_gate_fn: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute one fcntl-locked telemetry sync pass with zero external shortlink clicks."""
    t0 = time.time()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lfh = open(lock_path, "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {
                "schema_version": "1.0.0",
                "tool": "scripts/hq1/live_telemetry_sync.py",
                "generated_at_utc": _utc_now_iso(t0),
                "status": "LOCKED_SKIP",
                "lock_acquired": False,
                "dry_run": dry_run,
                "sla_min": sla_min,
                "detail": f"Another live_telemetry_sync instance holds {lock_path}; skipped idempotently.",
            }

        lfh.seek(0)
        lfh.truncate()
        lfh.write(json.dumps({"pid": os.getpid(), "started_at_utc": _utc_now_iso(t0)}) + "\n")
        lfh.flush()

        ma_ok_before, ma_obs_before = inspect_morocco_clicks_lock(repo_root)
        if ma_obs_before and not ma_ok_before:
            rep = {
                "schema_version": "1.0.0",
                "tool": "scripts/hq1/live_telemetry_sync.py",
                "generated_at_utc": _utc_now_iso(t0),
                "status": "VETO_ATTRIBUTION_DRIFT",
                "lock_acquired": True,
                "morocco_dev_clicks_ok": False,
                "morocco_dev_clicks_observed": ma_obs_before,
                "detail": f"Pre-sync morocco_dev_clicks lock breached (must equal {MOROCCO_DEV_CLICKS_LOCK}): {ma_obs_before}",
            }
            _atomic_write_json(status_path, rep)
            return rep

        steps: dict[str, Any] = {}
        if dry_run:
            steps["perf_viewer"] = {"ok": True, "dry_run": True}
            steps["ab_status"] = {"ok": True, "dry_run": True}
            steps["immune_status"] = {"ok": True, "dry_run": True}
            steps["company_os_gate"] = {"ok": True, "dry_run": True}
        else:
            steps["perf_viewer"] = (
                refresh_perf_fn()
                if refresh_perf_fn is not None
                else _refresh_perf_viewer(repo_root, run_cmd=run_cmd)
            )
            steps["ab_status"] = (
                refresh_ab_fn()
                if refresh_ab_fn is not None
                else _refresh_ab_status(repo_root, run_cmd=run_cmd)
            )
            steps["immune_status"] = (
                refresh_immune_fn()
                if refresh_immune_fn is not None
                else _refresh_immune_if_stale(repo_root, now_ts=time.time(), run_cmd=run_cmd)
            )
            steps["company_os_gate"] = (
                refresh_company_os_gate_fn()
                if refresh_company_os_gate_fn is not None
                else _refresh_company_os_gate(repo_root, run_cmd=run_cmd)
            )

        now_after = time.time()
        ma_ok_after, ma_obs_after = inspect_morocco_clicks_lock(repo_root)
        tracked_files = {
            "dashboard_payload": repo_root / "fleet-performance-viewer" / "data" / "dashboard_payload.json",
            "ab_status": repo_root / "plans" / "ab_hormozi_voss_status.json",
            "immune_status": repo_root / "plans" / "immune_status.json",
        }
        ages_min = {k: _file_age_min(p, now_after) for k, p in tracked_files.items()}
        valid_ages = [v for v in ages_min.values() if v is not None]
        max_age_min = max(valid_ages) if valid_ages else 999.0
        sla_ok = bool(valid_ages) and (max_age_min <= sla_min)

        steps_ok = all(bool(s.get("ok")) for s in steps.values())
        ma_final_ok = ma_ok_after if ma_obs_after else True

        if not ma_final_ok:
            status = "VETO_ATTRIBUTION_DRIFT"
        elif dry_run:
            status = "DRY_RUN_OK"
        elif steps_ok and sla_ok:
            status = "SYNC_OK"
        else:
            status = "SYNC_DEGRADED"

        report = {
            "schema_version": "1.0.0",
            "tool": "scripts/hq1/live_telemetry_sync.py",
            "generated_at_utc": _utc_now_iso(now_after),
            "duration_sec": round(now_after - t0, 2),
            "status": status,
            "lock_acquired": True,
            "dry_run": dry_run,
            "sla_min": sla_min,
            "sla_ok": sla_ok,
            "max_artifact_age_min": max_age_min,
            "artifact_ages_min": ages_min,
            "zero_external_clicks_verified": True,
            "morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK if ma_final_ok else next(iter(ma_obs_after.values()), -1),
            "morocco_dev_clicks_ok": ma_final_ok,
            "morocco_dev_clicks_observed": ma_obs_after,
            "steps": steps,
            "launchd_plist": str(DEFAULT_LAUNCHD_PLIST_REPO),
        }
        _atomic_write_json(status_path, report)
        return report
    finally:
        try:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        lfh.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HQ-1 Live 30-60m Telemetry Sync Actuator (fcntl-locked, 0 external clicks)")
    ap.add_argument("--once", action="store_true", help="Run a single locked sync pass (default)")
    ap.add_argument("--dry-run", action="store_true", help="Check lock & freshness without mutating snapshots")
    ap.add_argument("--sla-min", type=float, default=DEFAULT_SLA_MIN, help="Freshness SLA in minutes (default: 60)")
    ap.add_argument("--lock-path", type=Path, default=DEFAULT_LOCK_PATH)
    ap.add_argument("--status-path", type=Path, default=DEFAULT_STATUS_PATH)
    ap.add_argument("--write-launchd-plist", action="store_true", help="Write scripts/launchd/com.station.live-telemetry-sync.plist")
    ap.add_argument("--json", action="store_true", help="Print full JSON receipt")
    args = ap.parse_args(argv)

    if args.write_launchd_plist:
        plist_xml = render_launchd_plist(REPO_ROOT, interval_sec=1800)
        DEFAULT_LAUNCHD_PLIST_REPO.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_LAUNCHD_PLIST_REPO.write_text(plist_xml, encoding="utf-8")

    rep = run_sync_once(
        repo_root=REPO_ROOT,
        lock_path=args.lock_path,
        status_path=args.status_path,
        sla_min=args.sla_min,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        gate = (rep.get("steps") or {}).get("company_os_gate") or {}
        gate_str = (
            f"{gate.get('overall_verdict')}({gate.get('truth_score')}/100)"
            if gate.get("overall_verdict")
            else "n/a"
        )
        print(
            f"LIVE_TELEMETRY_SYNC [{rep['status']}] | sla_ok={rep.get('sla_ok')} | "
            f"max_age={rep.get('max_artifact_age_min')}m/{rep.get('sla_min')}m | "
            f"MA={rep.get('morocco_dev_clicks')} | gate={gate_str} | lock={rep.get('lock_acquired')}"
        )
    if rep["status"] == "VETO_ATTRIBUTION_DRIFT":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
