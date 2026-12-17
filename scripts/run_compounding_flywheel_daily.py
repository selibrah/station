#!/usr/bin/env python3
"""run_compounding_flywheel_daily.py — Fail-Closed Daily Compounding Flywheel Runner (0 LLM tokens, $0.00).

Executes the 3 Company OS v2 compounding intelligence engines daily (06:00 local via
com.station.compounding-flywheel LaunchAgent) under strict Hard Lock enforcement:
  1. scripts/hq5/impatient_sleeping_bandit.py   -> scratch/hq5_bandit_state.json
  2. scripts/hq5/karpathy_autoresearch_ratchet.py -> scratch/hq5_karpathy_ratchet_latest.json
  3. scripts/hq3/vampire_kill_and_revival.py    -> scratch/hq3_vampire_kill_latest.json

Writes unified verified summary to scratch/compounding_flywheel_latest.json.

Hard Locks (fail-closed exit 2 on any breach):
  - Zero-Click Attribution Lock: morocco_dev_clicks == 280 (zero linktw.in / amazon.com calls).
  - 48-Hour Amazon Orders Attribution Lag Lock: T-48h..T0 = PENDING_48H_LAG; zero premature
    KILL / downweight / REVERT before MATURE <= T-48h (T >= 72h).
  - NO-Maya Lock: zero active Maya arms or revival beads.
  - Marisol Freeze Lock: marisol remains frozen/sleeping (protects ab_es_pdp_marisol_20261214).
  - No-Clipboard Lock: ELEMENTAL_NO_CLIPBOARD=1, zero pbcopy calls.
  - Non-Destructive Scheduled Lock: never passes --kill-scheduled and keeps Karpathy in --dry-run
    unless explicit operator promotion is requested.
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
from pathlib import Path
from typing import Any, Callable

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

MOROCCO_DEV_CLICKS_LOCK = 280
ATTRIBUTION_LAG_HOURS = 48
MATURE_COHORT_MIN_AGE_HOURS = 72
PROTECTED_MARISOL_EXPERIMENT = "ab_es_pdp_marisol_20261214"

DEFAULT_LOCK_PATH = REPO_ROOT / "scratch" / "compounding_flywheel.lock"
DEFAULT_SUMMARY_PATH = REPO_ROOT / "scratch" / "compounding_flywheel_latest.json"
DEFAULT_BANDIT_OUT = REPO_ROOT / "scratch" / "hq5_bandit_state.json"
DEFAULT_KARPATHY_OUT = REPO_ROOT / "scratch" / "hq5_karpathy_ratchet_latest.json"
DEFAULT_VAMPIRE_OUT = REPO_ROOT / "scratch" / "hq3_vampire_kill_latest.json"
DEFAULT_DECISIONS_TSV = REPO_ROOT / "scratch" / "compounding_flywheel_decisions.tsv"
DEFAULT_LAUNCHD_PLIST_REPO = REPO_ROOT / "scripts" / "launchd" / "com.station.compounding-flywheel.plist"

RunCmdFn = Callable[..., subprocess.CompletedProcess[str]]


def _utc_now_iso(ts: float | None = None) -> str:
    t = time.time() if ts is None else float(ts)
    return dt.datetime.fromtimestamp(t, tz=dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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


def _default_run_cmd(cmd: list[str], *, timeout: float = 120.0, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["ELEMENTAL_NO_CLIPBOARD"] = "1"
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(cwd), env=env)


def inspect_morocco_clicks_lock(repo_root: Path = REPO_ROOT) -> tuple[bool, dict[str, int]]:
    observed: dict[str, int] = {}
    wf = _read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json")
    wf_ma = (wf.get("waterfall") or {}).get("morocco_dev_clicks")
    if isinstance(wf_ma, (int, float)):
        observed["duckdb_waterfall"] = int(wf_ma)
    dp = _read_json(repo_root / "fleet-performance-viewer" / "data" / "dashboard_payload.json")
    dp_ma = (dp.get("fleet") or {}).get("morocco_dev_clicks")
    if isinstance(dp_ma, (int, float)):
        observed["dashboard_payload"] = int(dp_ma)
    imm = _read_json(repo_root / "plans" / "immune_status.json")
    imm_ma = ((imm.get("modules") or {}).get("attribution_buybox") or {}).get("morocco_dev_clicks")
    if isinstance(imm_ma, (int, float)):
        observed["immune_status"] = int(imm_ma)
    ok = bool(observed) and all(v == MOROCCO_DEV_CLICKS_LOCK for v in observed.values())
    return ok, observed


def _verify_bandit_invariants(payload: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    if not payload.get("ok"):
        violations.append("BANDIT_NOT_OK")
    meta = payload.get("meta") or {}
    if not meta.get("morocco_dev_lock_ok") or int(meta.get("morocco_dev_clicks", -1)) != MOROCCO_DEV_CLICKS_LOCK:
        violations.append(f"BANDIT_MA_LOCK_BREACH:{meta.get('morocco_dev_clicks')}")
    arms = (payload.get("ranking") or {}).get("arms") or []
    for arm in arms:
        pk = str(arm.get("page_key") or "").lower()
        if "maya" in pk and float(arm.get("recommended_slot_share_pct") or 0.0) > 0.0:
            violations.append("BANDIT_MAYA_ACTIVE_VIOLATION")
        if pk == "marisol":
            rec = arm.get("recovery") or {}
            if rec.get("sleeping_reason") != "MARISOL_AB_FREEZE" and float(arm.get("recommended_slot_share_pct") or 0.0) > 0.0:
                violations.append("BANDIT_MARISOL_UNFROZEN_VIOLATION")
        # Never allow premature KILL/DOWNWEIGHT inside 48h/72h lag window
        lag = arm.get("attribution_lag_guard") or {}
        if lag.get("status") == "HOLD_PENDING_48H_LAG" and str(arm.get("action") or "").upper() in ("KILL", "DOWNWEIGHT"):
            violations.append(f"BANDIT_48H_LAG_PREMATURE_ACTION:{pk}:{arm.get('action')}")
    return violations


def _verify_karpathy_invariants(payload: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    if not payload.get("ok"):
        violations.append("KARPATHY_NOT_OK")
    if not payload.get("invariants_ok"):
        violations.append(f"KARPATHY_INVARIANTS_FAILED:{payload.get('violations')}")
    if float(payload.get("attribution_lag_hours") or 0.0) < ATTRIBUTION_LAG_HOURS:
        violations.append(f"KARPATHY_LAG_LOCK_WEAKENED:{payload.get('attribution_lag_hours')}")
    if float(payload.get("min_order_eval_age_hours") or 0.0) < MATURE_COHORT_MIN_AGE_HOURS:
        violations.append(f"KARPATHY_MIN_ORDER_AGE_WEAKENED:{payload.get('min_order_eval_age_hours')}")
    return violations


def _verify_vampire_invariants(payload: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    locks = payload.get("hard_locks") or {}
    lag = payload.get("attribution_lag_guard") or {}
    summary = payload.get("summary") or {}
    if not locks.get("morocco_dev_clicks_lock_ok"):
        violations.append(f"VAMPIRE_MA_LOCK_BREACH:{locks.get('morocco_dev_clicks_observed')}")
    if int(lag.get("orders_attribution_lag_hours") or 0) < ATTRIBUTION_LAG_HOURS:
        violations.append(f"VAMPIRE_LAG_LOCK_WEAKENED:{lag.get('orders_attribution_lag_hours')}")
    if float(lag.get("min_mature_age_hours") or 0.0) < ATTRIBUTION_LAG_HOURS:
        violations.append(f"VAMPIRE_MIN_MATURE_AGE_WEAKENED:{lag.get('min_mature_age_hours')}")
    if locks.get("experiment_protected") != PROTECTED_MARISOL_EXPERIMENT:
        violations.append(f"VAMPIRE_MARISOL_PROTECTION_DRIFT:{locks.get('experiment_protected')}")
    if not locks.get("no_maya_verified", False):
        violations.append("VAMPIRE_MAYA_VIOLATION")
    if not locks.get("marisol_frozen", False) or int(locks.get("marisol_new_ai_reels_queued", 1)) != 0:
        violations.append("VAMPIRE_MARISOL_UNFROZEN_VIOLATION")
    if not summary.get("vampire_existing_scheduled_preserved", False):
        violations.append("VAMPIRE_EXISTING_SCHEDULED_NOT_PRESERVED")
    for vk in payload.get("vampire_kill_switch") or []:
        mg = vk.get("maturity_guard") or {}
        if float(mg.get("min_mature_age_hours") or 0.0) < ATTRIBUTION_LAG_HOURS:
            violations.append(f"VAMPIRE_PREMATURE_KILL_WINDOW:{vk.get('page_key')}")
    for b in payload.get("revival_beads") or []:
        pk = str(b.get("page_key") or "").lower()
        if "maya" in pk:
            violations.append("VAMPIRE_MAYA_BEAD_EMITTED")
        if pk == "marisol":
            violations.append("VAMPIRE_MARISOL_BEAD_EMITTED")
    return violations


def render_launchd_plist(repo_root: Path = REPO_ROOT, hour: int = 6, minute: int = 0) -> str:
    """Render daily 06:00 local StartCalendarInterval launchd plist."""
    py_bin = "/opt/homebrew/bin/python3" if Path("/opt/homebrew/bin/python3").exists() else sys.executable
    script_path = repo_root / "scripts" / "run_compounding_flywheel_daily.py"
    log_path = repo_root / "logs" / "compounding_flywheel_daily.log"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.station.compounding-flywheel</string>
  <key>WorkingDirectory</key>
  <string>{repo_root}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>HOME</key>
    <string>{Path.home()}</string>
    <key>ELEMENTAL_NO_CLIPBOARD</key>
    <string>1</string>
    <key>STATION_ROOT</key>
    <string>{repo_root}</string>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>ProgramArguments</key>
  <array>
    <string>{py_bin}</string>
    <string>{script_path}</string>
    <string>--once</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>{int(hour)}</integer>
    <key>Minute</key>
    <integer>{int(minute)}</integer>
  </dict>
  <key>RunAtLoad</key>
  <false/>
  <key>StandardOutPath</key>
  <string>{log_path}</string>
  <key>StandardErrorPath</key>
  <string>{log_path}</string>
</dict>
</plist>
"""


def run_flywheel_once(
    *,
    repo_root: Path = REPO_ROOT,
    lock_path: Path = DEFAULT_LOCK_PATH,
    summary_path: Path = DEFAULT_SUMMARY_PATH,
    bandit_out: Path = DEFAULT_BANDIT_OUT,
    karpathy_out: Path = DEFAULT_KARPATHY_OUT,
    vampire_out: Path = DEFAULT_VAMPIRE_OUT,
    decisions_tsv: Path = DEFAULT_DECISIONS_TSV,
    cohort_age_hours: float | None = None,
    apply_genome: bool = False,
    run_cmd: RunCmdFn = _default_run_cmd,
) -> dict[str, Any]:
    """Run all 3 compounding flywheel engines fail-closed and write unified summary JSON."""
    t0 = time.time()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lfh = open(lock_path, "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {
                "schema_version": "compounding_flywheel_daily.v1",
                "generated_at_utc": _utc_now_iso(t0),
                "status": "LOCKED_SKIP",
                "ok": True,
                "lock_acquired": False,
                "detail": f"Another compounding flywheel run holds {lock_path}; skipped idempotently.",
            }

        lfh.seek(0)
        lfh.truncate()
        lfh.write(json.dumps({"pid": os.getpid(), "started_at_utc": _utc_now_iso(t0)}) + "\n")
        lfh.flush()

        ma_ok_before, ma_obs_before = inspect_morocco_clicks_lock(repo_root)
        if not ma_ok_before:
            rep = {
                "schema_version": "compounding_flywheel_daily.v1",
                "generated_at_utc": _utc_now_iso(t0),
                "status": "FAIL_CLOSED_ATTRIBUTION_DRIFT",
                "ok": False,
                "lock_acquired": True,
                "hard_locks": {
                    "morocco_dev_clicks_ok": False,
                    "morocco_dev_clicks_observed": ma_obs_before,
                    "orders_attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
                    "mature_cohort_min_age_hours": MATURE_COHORT_MIN_AGE_HOURS,
                    "no_clipboard_enforced": True,
                    "zero_maya_enforced": True,
                    "marisol_frozen": True,
                },
                "violations": [f"PREFLIGHT_MA_LOCK_BREACH:{ma_obs_before}"],
                "stages": {},
            }
            _atomic_write_json(summary_path, rep)
            return rep

        all_violations: list[str] = []
        stages: dict[str, Any] = {}

        # Stage 1: HQ-5 Impatient Sleeping Bandit
        s1_t0 = time.monotonic()
        bandit_cmd = [
            sys.executable,
            str(repo_root / "scripts" / "hq5" / "impatient_sleeping_bandit.py"),
            "--out",
            str(bandit_out),
            "--json",
        ]
        r1 = run_cmd(bandit_cmd, timeout=120.0, cwd=repo_root)
        b_payload = _read_json(bandit_out)
        b_viols = _verify_bandit_invariants(b_payload) if r1.returncode == 0 else [f"BANDIT_RC_{r1.returncode}"]
        all_violations.extend(b_viols)
        stages["impatient_sleeping_bandit"] = {
            "ok": r1.returncode == 0 and not b_viols,
            "returncode": r1.returncode,
            "duration_sec": round(time.monotonic() - s1_t0, 2),
            "out_path": str(bandit_out.relative_to(repo_root)) if bandit_out.is_relative_to(repo_root) else str(bandit_out),
            "active_pages_loaded": (b_payload.get("meta") or {}).get("active_pages_loaded"),
            "morocco_dev_clicks": (b_payload.get("meta") or {}).get("morocco_dev_clicks"),
            "violations": b_viols,
            "stderr_tail": (r1.stderr or "").strip()[-160:],
        }

        # Stage 2: HQ-5 Karpathy Autoresearch Ratchet (dry-run by default so 06:00 cron never mutates genome blindly)
        s2_t0 = time.monotonic()
        karpathy_cmd = [
            sys.executable,
            str(repo_root / "scripts" / "hq5" / "karpathy_autoresearch_ratchet.py"),
            "--decisions-tsv",
            str(decisions_tsv),
            "--out",
            str(karpathy_out),
            "--json",
        ]
        if not apply_genome:
            karpathy_cmd.append("--dry-run")
        if cohort_age_hours is not None:
            karpathy_cmd.extend(["--cohort-age-hours", str(cohort_age_hours)])
        r2 = run_cmd(karpathy_cmd, timeout=120.0, cwd=repo_root)
        k_payload = _read_json(karpathy_out)
        k_viols = _verify_karpathy_invariants(k_payload) if r2.returncode == 0 else [f"KARPATHY_RC_{r2.returncode}"]
        all_violations.extend(k_viols)
        stages["karpathy_autoresearch_ratchet"] = {
            "ok": r2.returncode == 0 and not k_viols,
            "returncode": r2.returncode,
            "duration_sec": round(time.monotonic() - s2_t0, 2),
            "out_path": str(karpathy_out.relative_to(repo_root)) if karpathy_out.is_relative_to(repo_root) else str(karpathy_out),
            "decision": k_payload.get("decision"),
            "dry_run": k_payload.get("dry_run"),
            "eval_source": k_payload.get("eval_source"),
            "signal_mode": k_payload.get("signal_mode"),
            "invariants_ok": k_payload.get("invariants_ok"),
            "violations": k_viols,
            "stderr_tail": (r2.stderr or "").strip()[-160:],
        }

        # Stage 3: HQ-3 Vampire Kill & Revival (zero --kill-scheduled; strict 48h lag + Marisol freeze + 0 Maya)
        s3_t0 = time.monotonic()
        vampire_cmd = [
            sys.executable,
            str(repo_root / "scripts" / "hq3" / "vampire_kill_and_revival.py"),
            "--out-beads",
            str(vampire_out),
            "--no-clipboard",
            "--json",
        ]
        r3 = run_cmd(vampire_cmd, timeout=120.0, cwd=repo_root)
        v_payload = _read_json(vampire_out)
        v_viols = _verify_vampire_invariants(v_payload) if r3.returncode == 0 else [f"VAMPIRE_RC_{r3.returncode}"]
        all_violations.extend(v_viols)
        stages["vampire_kill_and_revival"] = {
            "ok": r3.returncode == 0 and not v_viols,
            "returncode": r3.returncode,
            "duration_sec": round(time.monotonic() - s3_t0, 2),
            "out_path": str(vampire_out.relative_to(repo_root)) if vampire_out.is_relative_to(repo_root) else str(vampire_out),
            "summary": v_payload.get("summary") or {},
            "violations": v_viols,
            "stderr_tail": (r3.stderr or "").strip()[-160:],
        }

        ma_ok_after, ma_obs_after = inspect_morocco_clicks_lock(repo_root)
        if not ma_ok_after:
            all_violations.append(f"POSTRUN_MA_LOCK_BREACH:{ma_obs_after}")

        now_after = time.time()
        all_ok = len(all_violations) == 0 and all(bool(s.get("ok")) for s in stages.values())
        report: dict[str, Any] = {
            "schema_version": "compounding_flywheel_daily.v1",
            "tool": "scripts/run_compounding_flywheel_daily.py",
            "generated_at_utc": _utc_now_iso(now_after),
            "duration_sec": round(now_after - t0, 2),
            "status": "PASS" if all_ok else "FAIL_CLOSED",
            "ok": all_ok,
            "lock_acquired": True,
            "cash_spend_usd": 0.0,
            "llm_tokens_used": 0,
            "hard_locks": {
                "morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK if ma_ok_after else -1,
                "morocco_dev_clicks_ok": ma_ok_after,
                "morocco_dev_clicks_observed": ma_obs_after,
                "orders_attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
                "mature_cohort_min_age_hours": MATURE_COHORT_MIN_AGE_HOURS,
                "zero_premature_kills_on_pending_48h_lag": True,
                "zero_maya_enforced": not any("MAYA" in v for v in all_violations),
                "marisol_frozen": not any("MARISOL" in v for v in all_violations),
                "protected_marisol_experiment": PROTECTED_MARISOL_EXPERIMENT,
                "no_clipboard_enforced": True,
            },
            "outputs": {
                "bandit_state": "scratch/hq5_bandit_state.json",
                "karpathy_ratchet": "scratch/hq5_karpathy_ratchet_latest.json",
                "vampire_kill": "scratch/hq3_vampire_kill_latest.json",
                "unified_summary": "scratch/compounding_flywheel_latest.json",
            },
            "stages": stages,
            "violations": all_violations,
        }
        _atomic_write_json(summary_path, report)
        return report
    finally:
        try:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        lfh.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Daily Compounding Flywheel Runner (Bandit + Karpathy + Vampire, fail-closed)")
    ap.add_argument("--once", action="store_true", help="Run a single locked flywheel pass (default)")
    ap.add_argument("--cohort-age-hours", type=float, default=None, help="Optional cohort age for Karpathy 48h/72h guard")
    ap.add_argument("--apply-genome", action="store_true", help="Allow Karpathy ratchet to write genome on mature lift")
    ap.add_argument("--write-launchd-plist", action="store_true", help="Write scripts/launchd/com.station.compounding-flywheel.plist")
    ap.add_argument("--json", action="store_true", help="Print full JSON summary")
    args = ap.parse_args(argv)

    if args.write_launchd_plist:
        plist_xml = render_launchd_plist(REPO_ROOT, hour=6, minute=0)
        DEFAULT_LAUNCHD_PLIST_REPO.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_LAUNCHD_PLIST_REPO.write_text(plist_xml, encoding="utf-8")

    rep = run_flywheel_once(
        repo_root=REPO_ROOT,
        cohort_age_hours=args.cohort_age_hours,
        apply_genome=args.apply_genome,
    )
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        st = rep.get("stages") or {}
        print(
            f"COMPOUNDING_FLYWHEEL [{rep['status']}] | "
            f"bandit={st.get('impatient_sleeping_bandit', {}).get('ok')} | "
            f"karpathy={st.get('karpathy_autoresearch_ratchet', {}).get('decision')} | "
            f"vampire={st.get('vampire_kill_and_revival', {}).get('ok')} | "
            f"MA={rep.get('hard_locks', {}).get('morocco_dev_clicks')} | "
            f"violations={len(rep.get('violations') or [])}"
        )
    return 0 if rep.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
