#!/usr/bin/env python3
"""gate_hightower_deploy_drift.py — Tier-0 Kelsey Hightower Reproducible Deploy & Drift Gate (20%)."""
from __future__ import annotations

import argparse
import json
import py_compile
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq6 import (
    GATE_WEIGHTS,
    REPO_ROOT,
    TARGET_PHONES,
    build_gate_result,
    clamp_score,
    read_json,
    read_text,
)


def _run_deploy_gates_ab_c(repo_root: Path) -> dict[str, Any]:
    scripts_dir = str(repo_root / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import deploy_fleet_safe as dfs  # type: ignore
    import run_fleet_eval_gate as eval_gate  # type: ignore

    gate_a = dfs.check_py_compile_node_control(repo_root)
    gate_b = dfs.check_commission_slug_leaks(repo_root)
    evals_file = repo_root / "evals" / "gold_fleet_regressions.jsonl"
    if evals_file.is_file():
        eval_rep = eval_gate.run_gate(
            repo_root=repo_root,
            evals_path=evals_file,
            strict=False,
            skip_pytest=True,
            skip_network=True,
        )
    else:
        eval_rep = {"ok": False, "error": "missing_evals_file"}
    m48_test_exists = (repo_root / "apps" / "node-control" / "tests" / "test_m48_core_patches.py").is_file()
    return {
        "py_compile_ok": bool(gate_a.get("ok")),
        "py_compile_checked": int(gate_a.get("checked") or 0),
        "py_compile_errors": gate_a.get("errors") or [],
        "slug_leak_free": bool(gate_b.get("ok")),
        "slug_leak_count": int(gate_b.get("total_leaks") or 0),
        "eval_gate_ok": bool(eval_rep.get("ok")) and m48_test_exists,
        "m48_test_exists": m48_test_exists,
    }


def evaluate_hightower_deploy_drift(
    repo_root: Path = REPO_ROOT,
    *,
    m53_receipt_override: dict[str, Any] | None = None,
    immune_status_override: dict[str, Any] | None = None,
    hightower_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = hightower_overrides or {}
    m53 = m53_receipt_override if m53_receipt_override is not None else read_json(repo_root / "scratch" / "m53_low_data_layer2_receipt.json", {})
    imm = immune_status_override if immune_status_override is not None else read_json(repo_root / "plans" / "immune_status.json", {})

    if "deploy_gates" in ov and isinstance(ov["deploy_gates"], dict):
        dg = dict(ov["deploy_gates"])
    elif (repo_root / "scripts" / "deploy_fleet_safe.py").is_file() and (repo_root / "apps" / "node-control").is_dir():
        dg = _run_deploy_gates_ab_c(repo_root)
    else:
        dg = {
            "py_compile_ok": False,
            "py_compile_checked": 0,
            "py_compile_errors": ["missing deploy_fleet_safe.py or apps/node-control"],
            "slug_leak_free": False,
            "slug_leak_count": 0,
            "eval_gate_ok": False,
            "m48_test_exists": False,
        }

    py_compile_ok = bool(ov.get("py_compile_ok", dg.get("py_compile_ok", False)))
    slug_leak_free = bool(ov.get("slug_leak_free", dg.get("slug_leak_free", False)))
    eval_gate_ok = bool(ov.get("eval_gate_ok", dg.get("eval_gate_ok", False)))

    # Check node_control_drift across P1/P2/P4
    m53_dep = m53.get("deploy_and_install") or {}
    drift_map: dict[str, int] = {}
    for ph in TARGET_PHONES:
        if ph in (ov.get("node_control_drift") or {}):
            drift_map[ph] = int(ov["node_control_drift"][ph])
        else:
            drift_map[ph] = int((m53_dep.get(ph) or {}).get("node_control_drift", 0))
    zero_drift_ok = all(v == 0 for v in drift_map.values())

    # Check OTA unattended eligibility & GeckoView APK parity
    imm_phones = (imm.get("modules") or {}).get("phones") or {}
    ota_ineligible: list[str] = []
    gv_versions: dict[str, str] = {}
    for ph in TARGET_PHONES:
        p = imm_phones.get(ph) or {}
        if isinstance(p, dict) and p:
            if not bool(p.get("ota_unattended_eligible", True)):
                ota_ineligible.append(ph)
            if p.get("gv_version"):
                gv_versions[ph] = str(p["gv_version"])
    if "ota_ineligible_phones" in ov:
        ota_ineligible = list(ov["ota_ineligible_phones"])

    # Check AppleDouble files in apps/node-control
    nc_dir = repo_root / "apps" / "node-control"
    appledouble_count = int(
        ov.get(
            "appledouble_count",
            sum(1 for _ in nc_dir.glob("._*")) if nc_dir.is_dir() else 0,
        )
    )

    # Check HQ-6 scripts py_compile cleanly
    hq6_dir = repo_root / "scripts" / "hq6"
    hq6_compile_errors: list[str] = []
    if hq6_dir.is_dir():
        for pf in sorted(hq6_dir.glob("*.py")):
            try:
                py_compile.compile(str(pf), doraise=True)
            except Exception as exc:
                hq6_compile_errors.append(f"{pf.name}: {exc}")

    # Dry-run default safety check
    dfs_txt = read_text(repo_root / "scripts" / "deploy_fleet_safe.py", "")
    dry_run_safe = bool(ov.get("dry_run_default_safe", ("--apply" in dfs_txt and "dry_run" in dfs_txt) if dfs_txt else True))

    failing_items: list[dict[str, Any]] = []
    veto = False
    score = 100.0

    if not py_compile_ok or not slug_leak_free or not eval_gate_ok or not zero_drift_ok:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-HGT-DEPLOY-GATE-FAIL",
                "severity": "CRITICAL",
                "owner": "Hightower",
                "detail": (
                    f"Pre-deploy or drift check failed: py_compile_ok={py_compile_ok}, "
                    f"slug_leak_free={slug_leak_free}, eval_gate_ok={eval_gate_ok}, drift={drift_map}."
                ),
            }
        )

    if ota_ineligible:
        score -= 5.0 * len(ota_ineligible)
        failing_items.append(
            {
                "code": "HGT-OTA-UNATTENDED-INELIGIBLE",
                "severity": "MEDIUM",
                "owner": "Hightower",
                "detail": f"Phones ineligible for unattended OTA (empty installer_package): {ota_ineligible}.",
            }
        )

    if len(set(gv_versions.values())) > 1:
        score -= 3.0
        failing_items.append(
            {
                "code": "HGT-GV-APK-VERSION-SKEW",
                "severity": "LOW",
                "owner": "Hightower",
                "detail": f"GeckoView APK minor skew across fleet: {gv_versions}.",
            }
        )

    if appledouble_count > 0:
        score -= 5.0
        failing_items.append(
            {
                "code": "HGT-APPLEDOUBLE-POLLUTION",
                "severity": "LOW",
                "owner": "Hightower",
                "detail": f"{appledouble_count} AppleDouble (._*) file(s) found in apps/node-control.",
            }
        )

    if hq6_compile_errors:
        score -= 20.0
        failing_items.append(
            {
                "code": "HGT-HQ6-COMPILE-ERROR",
                "severity": "HIGH",
                "owner": "Hightower",
                "detail": f"HQ-6 compile errors: {hq6_compile_errors}.",
            }
        )

    if not dry_run_safe:
        score -= 15.0
        failing_items.append(
            {
                "code": "HGT-DEPLOY-DEFAULT-UNSAFE",
                "severity": "HIGH",
                "owner": "Hightower",
                "detail": "deploy_fleet_safe.py missing dry-run default protection.",
            }
        )

    clamped = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if clamped >= 80.0 else ("WARN" if clamped >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Hightower",
        gate_id="HQ6-02",
        weight=GATE_WEIGHTS["Hightower"],
        score=clamped,
        status=status,
        veto=veto,
        checks={
            "py_compile_ok": py_compile_ok,
            "slug_leak_free": slug_leak_free,
            "eval_gate_ok": eval_gate_ok,
            "zero_node_control_drift": zero_drift_ok,
            "ota_all_eligible": len(ota_ineligible) == 0,
            "hq6_compile_ok": len(hq6_compile_errors) == 0,
            "zero_appledouble": appledouble_count == 0,
        },
        failing_items=failing_items,
        metrics={
            "py_compile_checked": int(dg.get("py_compile_checked") or 0),
            "slug_leak_count": int(dg.get("slug_leak_count") or 0),
            "node_control_drift": drift_map,
            "ota_ineligible_phones": ota_ineligible,
            "gv_versions": gv_versions,
            "appledouble_count": appledouble_count,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ6-02 Hightower Reproducible Deploy & Drift Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_hightower_deploy_drift(REPO_ROOT)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Hightower: {res['score']}/100 ({res['status']}) checked={res['metrics']['py_compile_checked']} ota_gap={res['metrics']['ota_ineligible_phones']}")
    return 2 if res["veto"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
