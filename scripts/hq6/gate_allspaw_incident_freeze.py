#!/usr/bin/env python3
"""gate_allspaw_incident_freeze.py — Tier-0 John Allspaw Incident Response, Rollback & Postmortem Freeze Gate (15%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq6 import (
    GATE_WEIGHTS,
    GOLD_014_ID,
    MAX_HEALS_PER_60M,
    MIN_FLEET_GOLD_ENTRIES,
    MIN_GOLD_ENTRIES,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    read_json,
    read_text,
    scan_destructive_adb_calls,
)


def _parse_jsonl(path: Path) -> tuple[bool, list[dict[str, Any]]]:
    if not path.is_file():
        return False, []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if not isinstance(obj, dict):
                return False, entries
            entries.append(obj)
        except Exception:
            return False, entries
    return len(entries) > 0, entries


def evaluate_allspaw_incident_freeze(
    repo_root: Path = REPO_ROOT,
    *,
    circuit_breaker_override: dict[str, Any] | None = None,
    allspaw_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = allspaw_overrides or {}
    cb = circuit_breaker_override if circuit_breaker_override is not None else read_json(repo_root / "data" / "immune_circuit_breaker.json", {})

    gold_ok, gold_entries = _parse_jsonl(repo_root / "evals" / "gold.jsonl")
    gold_count = int(ov.get("gold_count", len(gold_entries)))
    gold_ids = [str(e.get("id") or "") for e in gold_entries]
    has_gold_014 = bool(ov.get("has_gold_014", GOLD_014_ID in gold_ids))
    schema_incomplete = [
        str(e.get("id") or f"idx_{i}")
        for i, e in enumerate(gold_entries)
        if not (e.get("defect") and e.get("invariant"))
    ]

    fleet_gold_ok, fleet_gold_entries = _parse_jsonl(repo_root / "evals" / "gold_fleet_regressions.jsonl")
    fleet_gold_count = int(ov.get("fleet_gold_count", len(fleet_gold_entries)))

    required_tests = (
        repo_root / "tests" / "test_pre_ship_media_qa_gate.py",
        repo_root / "tests" / "test_preflight_browser_guard.py",
        repo_root / "apps" / "node-control" / "tests" / "test_m48_core_patches.py",
    )
    missing_tests = [str(p.relative_to(repo_root)) for p in required_tests if not p.is_file()]
    if "missing_tests" in ov:
        missing_tests = list(ov["missing_tests"])

    max_heals = int(ov.get("max_heals_per_60m", cb.get("max_heals_per_60m", MAX_HEALS_PER_60M)))
    open_circuits = int(ov.get("open_circuit_count", cb.get("open_count", 0) or 0))

    dfs_txt = read_text(repo_root / "scripts" / "deploy_fleet_safe.py", "")
    rollback_ready = bool(ov.get("rollback_ready", bool(dfs_txt) and "--dry-run" in dfs_txt))

    wave11c_intact = bool(ov.get("wave11c_intact", (repo_root / "plans" / "wave11c_hector_type_a_van_lunch").is_dir()))

    hq6_py_files = sorted((repo_root / "scripts" / "hq6").glob("*.py")) if (repo_root / "scripts" / "hq6").is_dir() else []
    destructive_hits = scan_destructive_adb_calls(hq6_py_files)

    failing_items: list[dict[str, Any]] = []
    veto = False
    score = 100.0

    if (not gold_ok and "gold_count" not in ov) or gold_count < MIN_GOLD_ENTRIES or not has_gold_014:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-ALL-REGRESSION-UNFROZEN",
                "severity": "CRITICAL",
                "owner": "Allspaw",
                "detail": f"Postmortem freeze broken: gold_ok={gold_ok}, count={gold_count} (<{MIN_GOLD_ENTRIES}), has_gold_014={has_gold_014}.",
            }
        )

    if (not fleet_gold_ok) or fleet_gold_count < MIN_FLEET_GOLD_ENTRIES:
        score -= 15.0
        failing_items.append(
            {
                "code": "ALL-FLEET-GOLD-INCOMPLETE",
                "severity": "HIGH",
                "owner": "Allspaw",
                "detail": f"gold_fleet_regressions.jsonl ok={fleet_gold_ok}, count={fleet_gold_count} (<{MIN_FLEET_GOLD_ENTRIES}).",
            }
        )

    if missing_tests:
        score -= 15.0
        failing_items.append(
            {
                "code": "ALL-MISSING-GUARD-TESTS",
                "severity": "HIGH",
                "owner": "Allspaw",
                "detail": f"Missing regression test files: {missing_tests}.",
            }
        )

    if max_heals > MAX_HEALS_PER_60M or open_circuits > 0:
        score -= 15.0
        failing_items.append(
            {
                "code": "ALL-CIRCUIT-BLAST-RISK",
                "severity": "HIGH",
                "owner": "Allspaw",
                "detail": f"Circuit breaker blast risk: max_heals_per_60m={max_heals}, open_circuits={open_circuits}.",
            }
        )

    if not rollback_ready:
        score -= 10.0
        failing_items.append(
            {
                "code": "ALL-ROLLBACK-GATE-MISSING",
                "severity": "MEDIUM",
                "owner": "Allspaw",
                "detail": "deploy_fleet_safe.py rollback / --dry-run wrapper missing.",
            }
        )

    if not wave11c_intact:
        score -= 5.0
        failing_items.append(
            {
                "code": "ALL-WAVE11C-MISSING",
                "severity": "MEDIUM",
                "owner": "Allspaw",
                "detail": "Protected plans/wave11c_hector_type_a_van_lunch directory missing.",
            }
        )

    if schema_incomplete:
        score -= 5.0
        failing_items.append(
            {
                "code": "ALL-GOLD-SCHEMA-INCOMPLETE",
                "severity": "LOW",
                "owner": "Allspaw",
                "detail": f"Gold entries missing defect/invariant: {schema_incomplete}.",
            }
        )

    if destructive_hits:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-ALL-DESTRUCTIVE-ADB-CMD",
                "severity": "CRITICAL",
                "owner": "Allspaw",
                "detail": f"Forbidden adb uninstall / pm clear call in HQ-6: {destructive_hits}.",
            }
        )

    clamped = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if clamped >= 80.0 else ("WARN" if clamped >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Allspaw",
        gate_id="HQ6-05",
        weight=GATE_WEIGHTS["Allspaw"],
        score=clamped,
        status=status,
        veto=veto,
        checks={
            "gold_jsonl_frozen_14_plus": gold_count >= MIN_GOLD_ENTRIES and has_gold_014,
            "fleet_gold_frozen": fleet_gold_count >= MIN_FLEET_GOLD_ENTRIES,
            "guard_tests_present": len(missing_tests) == 0,
            "circuit_breaker_bounded": max_heals <= MAX_HEALS_PER_60M and open_circuits == 0,
            "rollback_dry_run_ready": rollback_ready,
            "wave11c_intact": wave11c_intact,
            "zero_destructive_adb": len(destructive_hits) == 0,
        },
        failing_items=failing_items,
        metrics={
            "gold_entries_count": gold_count,
            "has_gold_014": has_gold_014,
            "fleet_gold_entries_count": fleet_gold_count,
            "max_heals_per_60m": max_heals,
            "open_circuit_count": open_circuits,
            "missing_tests": missing_tests,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ6-05 Allspaw Incident Response & Postmortem Freeze Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_allspaw_incident_freeze(REPO_ROOT)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Allspaw: {res['score']}/100 ({res['status']}) gold={res['metrics']['gold_entries_count']} gold_014={res['metrics']['has_gold_014']}")
    return 2 if res["veto"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
