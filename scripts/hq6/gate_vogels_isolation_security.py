#!/usr/bin/env python3
"""gate_vogels_isolation_security.py — Tier-0 Werner Vogels Hardware Isolation & Security Gate (15%)."""
from __future__ import annotations

import argparse
import json
import os
import py_compile
import subprocess
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq6 import (
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    PREFLIGHT_GUARD_MTIME,
    PRE_SHIP_GATE_MTIME,
    REPO_ROOT,
    REQUIRED_GECKOVIEW_ENGINE,
    TARGET_GIT_BRANCH,
    build_gate_result,
    check_morocco_dev_clicks_lock,
    clamp_score,
    flatten_scheduled_posts,
    load_block7_schedules,
    read_json,
    scan_maya_hits,
    scan_pbcopy_calls,
)


def _compiles(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        py_compile.compile(str(path), doraise=True)
        return True
    except Exception:
        return False


def _probe_git_branch_safety(repo_root: Path) -> dict[str, Any]:
    if not (repo_root / ".git").exists():
        return {"has_git": False, "branch": "", "head_sha": "", "origin_main_sha": "", "same_as_origin_main": False}
    try:
        br = subprocess.run(["git", "branch", "--show-current"], cwd=str(repo_root), capture_output=True, text=True, timeout=5).stdout.strip()
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo_root), capture_output=True, text=True, timeout=5).stdout.strip()
        om = subprocess.run(["git", "rev-parse", "origin/main"], cwd=str(repo_root), capture_output=True, text=True, timeout=5)
        om_sha = om.stdout.strip() if om.returncode == 0 else ""
        return {
            "has_git": True,
            "branch": br,
            "head_sha": head,
            "origin_main_sha": om_sha,
            "same_as_origin_main": bool(head and om_sha and head == om_sha),
        }
    except Exception:
        return {"has_git": False, "branch": "", "head_sha": "", "origin_main_sha": "", "same_as_origin_main": False}


def _audit_clean_flow_profile(repo_root: Path) -> dict[str, Any]:
    scripts_dir = str(repo_root / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import preflight_browser_guard as pbg  # type: ignore

        prof_dir = pbg.DEFAULT_CLEAN_FLOW_PROFILE
        if not prof_dir.exists():
            return {"checked": False, "ok": True, "extension_count": 0, "facebook_contaminated": False, "failure_codes": []}
        rep = pbg.audit_chrome_profile(prof_dir, allow_chrome_builtins=True)
        return {
            "checked": True,
            "ok": bool(rep.ok),
            "extension_count": int(rep.extension_count),
            "facebook_contaminated": bool(rep.facebook_contaminated),
            "failure_codes": list(rep.failure_codes),
        }
    except Exception as exc:
        return {"checked": False, "ok": False, "extension_count": 0, "facebook_contaminated": False, "failure_codes": [str(exc)]}


def evaluate_vogels_isolation_security(
    repo_root: Path = REPO_ROOT,
    *,
    immune_status_override: dict[str, Any] | None = None,
    sentinel_override: dict[str, Any] | None = None,
    m53_receipt_override: dict[str, Any] | None = None,
    vogels_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = vogels_overrides or {}
    imm = immune_status_override if immune_status_override is not None else read_json(repo_root / "plans" / "immune_status.json", {})
    sent = sentinel_override if sentinel_override is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    m53 = m53_receipt_override if m53_receipt_override is not None else read_json(repo_root / "scratch" / "m53_low_data_layer2_receipt.json", {})
    wf = read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    rr = read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    lt = read_json(repo_root / "scratch" / "linktwin_audit_48h.json", {})
    lab_reg = read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})

    # 1. P2 / P4 wifi_on == 0
    m53_dep = m53.get("deploy_and_install") or {}
    imm_p2 = ((imm.get("modules") or {}).get("phones") or {}).get("P2") or {}
    p2_wifi = int(ov.get("p2_wifi_on", imm_p2.get("wifi_on", (m53_dep.get("P2") or {}).get("wifi_on", 0))))
    p4_wifi = int(ov.get("p4_wifi_on", (m53_dep.get("P4") or {}).get("wifi_on", 0)))
    wifi_zero_ok = (p2_wifi == 0) and (p4_wifi == 0)

    # 2. GeckoView-140-ESR only (No Brave)
    sent_phones = sent.get("phones") or []
    engines = [str(p.get("browser_engine") or "") for p in sent_phones if isinstance(p, dict) and p.get("browser_engine")]
    if "browser_engines" in ov:
        engines = [str(x) for x in ov["browser_engines"]]
    brave_detected = any("brave" in eng.lower() for eng in engines)
    geckoview_only_ok = (not brave_detected) and (bool(engines) and all(eng == REQUIRED_GECKOVIEW_ENGINE for eng in engines) if engines else True)

    # 3. MA == 280 Zero-Click Attribution Lock
    if "morocco_dev_clicks" in ov:
        ma_val = int(ov["morocco_dev_clicks"])
        ma_obs = {"override": ma_val}
        ma_lock_ok = ma_val == MOROCCO_DEV_CLICKS_LOCK
    else:
        ma_lock_ok, ma_obs = check_morocco_dev_clicks_lock(waterfall=wf, runway_receipt=rr, immune_status=imm, linktwin_audit=lt)
        ma_val = next(iter(ma_obs.values()), MOROCCO_DEV_CLICKS_LOCK)

    # 4. Immutable Guards untouched & compiling
    preship_path = repo_root / "scripts" / "pre_ship_media_qa_gate.py"
    preflight_path = repo_root / "scripts" / "preflight_browser_guard.py"
    check_mtimes = bool(ov.get("check_guard_mtimes", (repo_root == REPO_ROOT)))
    preship_mtime = int(preship_path.stat().st_mtime) if preship_path.is_file() else 0
    preflight_mtime = int(preflight_path.stat().st_mtime) if preflight_path.is_file() else 0
    mtimes_ok = (not check_mtimes) or (preship_mtime == PRE_SHIP_GATE_MTIME and preflight_mtime == PREFLIGHT_GUARD_MTIME)
    guards_ok = (
        _compiles(preship_path)
        and _compiles(preflight_path)
        and mtimes_ok
        and not bool(ov.get("guards_tampered", False))
    )

    # 5. Zero Maya across active schedules & lab registry
    sched = load_block7_schedules(repo_root)
    active_posts = flatten_scheduled_posts(sched, active_only=True)
    maya_hits = scan_maya_hits(scheduled_posts=active_posts, lab_registry=lab_reg)
    zero_maya_ok = len(maya_hits) == 0 and not bool(ov.get("maya_detected", False))

    # 6. Clean :19922 profile hygiene (read-only audit)
    if "chrome_19922_audit" in ov and isinstance(ov["chrome_19922_audit"], dict):
        c_audit = dict(ov["chrome_19922_audit"])
    elif repo_root == REPO_ROOT and (repo_root / "scripts" / "preflight_browser_guard.py").is_file():
        c_audit = _audit_clean_flow_profile(repo_root)
    else:
        c_audit = {"checked": False, "ok": True, "extension_count": 0, "facebook_contaminated": False, "failure_codes": []}

    # 7. Git branch safety (never pushed to origin/main) & zero pbcopy calls
    git_info = ov.get("git_info") if isinstance(ov.get("git_info"), dict) else _probe_git_branch_safety(repo_root)
    branch = str(ov.get("git_branch", git_info.get("branch") or TARGET_GIT_BRANCH))
    pushed_to_main = bool(ov.get("pushed_to_origin_main", git_info.get("same_as_origin_main", False)))
    git_branch_safe = (branch == TARGET_GIT_BRANCH) and (not pushed_to_main)

    py_to_scan = list((repo_root / "scripts" / "hq6").glob("*.py")) if (repo_root / "scripts" / "hq6").is_dir() else []
    boardroom_py = repo_root / "scripts" / "run_all_hqs_boardroom.py"
    if boardroom_py.is_file():
        py_to_scan.append(boardroom_py)
    pbcopy_hits = list(ov.get("pbcopy_hits", scan_pbcopy_calls(py_to_scan)))
    no_pbcopy_ok = len(pbcopy_hits) == 0 and os.environ.get("ELEMENTAL_NO_CLIPBOARD", "1") == "1"

    # 8. Phone storage durability >= 15% free
    imm_phones = (imm.get("modules") or {}).get("phones") or {}
    disk_pcts = [float(p["disk_free_pct"]) for p in imm_phones.values() if isinstance(p, dict) and "disk_free_pct" in p]
    min_disk_pct = min(disk_pcts) if disk_pcts else 37.0

    failing_items: list[dict[str, Any]] = []
    veto = False
    score = 100.0

    if not wifi_zero_ok:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-VOG-WIFI-BREACH",
                "severity": "CRITICAL",
                "owner": "Vogels",
                "detail": f"P2/P4 low-data Wi-Fi freeze breached: p2_wifi_on={p2_wifi}, p4_wifi_on={p4_wifi}.",
            }
        )

    if not geckoview_only_ok:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-VOG-BRAVE-BREACH",
                "severity": "CRITICAL",
                "owner": "Vogels",
                "detail": f"GeckoView-140-ESR lock breached: engines={engines}, brave_detected={brave_detected}.",
            }
        )

    if not ma_lock_ok:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-VOG-MA-LOCK-BREACH",
                "severity": "CRITICAL",
                "owner": "Vogels",
                "detail": f"Morocco dev clicks lock breached (must equal 280): observed={ma_obs}.",
            }
        )

    if not guards_ok:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-VOG-IMMUTABLE-GUARD-TAMPER",
                "severity": "CRITICAL",
                "owner": "Vogels",
                "detail": f"Immutable guard check failed: preship_mtime={preship_mtime} (exp {PRE_SHIP_GATE_MTIME}), preflight_mtime={preflight_mtime} (exp {PREFLIGHT_GUARD_MTIME}).",
            }
        )

    if not zero_maya_ok:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-VOG-MAYA-DETECTED",
                "severity": "CRITICAL",
                "owner": "Vogels",
                "detail": f"Retired persona MAYA detected: {maya_hits}.",
            }
        )

    if not git_branch_safe:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-VOG-ORIGIN-MAIN-PUSH",
                "severity": "CRITICAL",
                "owner": "Vogels",
                "detail": f"Git branch safety breached: branch={branch}, pushed_to_origin_main={pushed_to_main}.",
            }
        )

    if not no_pbcopy_ok:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-VOG-PBCOPY-BREACH",
                "severity": "CRITICAL",
                "owner": "Vogels",
                "detail": f"pbcopy / clipboard breach: hits={pbcopy_hits}.",
            }
        )

    # Non-veto honest hygiene deduction for :19922 clean profile
    if c_audit.get("checked") and not c_audit.get("ok"):
        ded = 0.0
        if int(c_audit.get("extension_count") or 0) > 0:
            ded += 15.0
        if c_audit.get("facebook_contaminated"):
            ded += 10.0
        score -= ded
        failing_items.append(
            {
                "code": "VOG-19922-PROFILE-HYGIENE",
                "severity": "HIGH",
                "owner": "Vogels",
                "detail": f":19922 clean flow profile has extension_count={c_audit.get('extension_count')}, fb_contaminated={c_audit.get('facebook_contaminated')} ({c_audit.get('failure_codes')}).",
            }
        )

    if min_disk_pct < 15.0:
        score -= 10.0
        failing_items.append(
            {
                "code": "VOG-PHONE-DISK-LOW",
                "severity": "MEDIUM",
                "owner": "Vogels",
                "detail": f"Minimum phone disk free {min_disk_pct:.2f}% < 15%.",
            }
        )

    clamped = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if clamped >= 80.0 else ("WARN" if clamped >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Vogels",
        gate_id="HQ6-06",
        weight=GATE_WEIGHTS["Vogels"],
        score=clamped,
        status=status,
        veto=veto,
        checks={
            "p2_p4_wifi_zero_ok": wifi_zero_ok,
            "geckoview_only_ok": geckoview_only_ok,
            "morocco_dev_clicks_280_ok": ma_lock_ok,
            "immutable_guards_ok": guards_ok,
            "zero_maya_ok": zero_maya_ok,
            "git_branch_safe": git_branch_safe,
            "zero_pbcopy_ok": no_pbcopy_ok,
            "chrome_19922_profile_clean": bool(c_audit.get("ok", True)),
        },
        failing_items=failing_items,
        metrics={
            "p2_wifi_on": p2_wifi,
            "p4_wifi_on": p4_wifi,
            "browser_engines": engines,
            "morocco_dev_clicks": ma_val,
            "preship_mtime": preship_mtime,
            "preflight_mtime": preflight_mtime,
            "git_branch": branch,
            "chrome_19922_audit": c_audit,
            "min_phone_disk_free_pct": min_disk_pct,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ6-06 Vogels Hardware Isolation & Security Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_vogels_isolation_security(REPO_ROOT)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Vogels: {res['score']}/100 ({res['status']}) wifi0={res['checks']['p2_p4_wifi_zero_ok']} gv={res['checks']['geckoview_only_ok']} MA={res['metrics']['morocco_dev_clicks']}")
    return 2 if res["veto"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
