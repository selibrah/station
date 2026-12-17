#!/usr/bin/env python3
"""gate_kim_audit_provenance.py — Tier-0 Gene Kim Receipt Provenance, Regression Freeze & Change Safety Gate (10%).

Verifies:
  1. Structured scratch receipts exist and parse cleanly
  2. evals/gold.jsonl & evals/gold_fleet_regressions.jsonl + guard regression tests exist & validate
  3. Git branch == feat/station-v3-core and NOT pushed to origin/main
  4. Zero pbcopy calls in scripts/hq4/*.py (ELEMENTAL_NO_CLIPBOARD=1 parity)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq4 import GATE_WEIGHTS, REPO_ROOT, build_gate_result, clamp_score, read_json, read_text

REQUIRED_SCRATCH_RECEIPTS: tuple[str, ...] = (
    "scratch/hq1_daily_scorecard.json",
    "scratch/hq2_daily_scorecard.json",
    "scratch/hq3_daily_scorecard.json",
    "scratch/m55_qa_hardening_receipt.json",
    "scratch/wave8a_hq2_compliance_ledger_receipt.json",
    "scratch/flow_ultra_submit_ledger.json",
)
TARGET_GIT_BRANCH = "feat/station-v3-core"
_PBCOPY_CALL_RE = re.compile(
    r"(?:subprocess\.\w+|os\.system|os\.popen|Popen|shutil\.which)\([^)]*['\"]pbcopy['\"]",
    re.I,
)


def _validate_jsonl(path: Path) -> tuple[bool, int]:
    if not path.is_file():
        return False, 0
    count = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if not isinstance(obj, dict):
                return False, count
            count += 1
        except Exception:
            return False, count
    return count > 0, count


def _probe_git_branch_safety(repo_root: Path) -> dict[str, Any]:
    if not (repo_root / ".git").exists():
        return {"has_git": False, "branch": "", "head_sha": "", "origin_main_sha": "", "same_as_origin_main": False}
    try:
        br = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        om = subprocess.run(
            ["git", "rev-parse", "origin/main"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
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


def evaluate_kim_audit_provenance(
    repo_root: Path = REPO_ROOT,
    *,
    kim_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = kim_overrides or {}

    # 1. Git branch safety (feat/station-v3-core not pushed to origin/main)
    git_info = ov.get("git_info") if isinstance(ov.get("git_info"), dict) else _probe_git_branch_safety(repo_root)
    branch = str(ov.get("git_branch", git_info.get("branch") or ""))
    pushed_to_main = bool(ov.get("pushed_to_origin_main", git_info.get("same_as_origin_main", False)))
    if not git_info.get("has_git", False) and "git_branch" not in ov:
        # Empty tmp_path test fallback: non-fatal gap, not crash
        git_safe_ok = False
    else:
        git_safe_ok = (branch == TARGET_GIT_BRANCH) and (not pushed_to_main)

    # 2. Regression freeze (evals/gold.jsonl + evals/gold_fleet_regressions.jsonl + tests)
    gold_ok, gold_count = _validate_jsonl(repo_root / "evals" / "gold.jsonl")
    fleet_gold_ok, fleet_gold_count = _validate_jsonl(repo_root / "evals" / "gold_fleet_regressions.jsonl")
    guard_tests_exist = (
        (repo_root / "tests" / "test_pre_ship_media_qa_gate.py").is_file()
        and (repo_root / "tests" / "test_preflight_browser_guard.py").is_file()
    )
    regression_freeze_ok = gold_ok and gold_count >= 10 and fleet_gold_ok and guard_tests_exist

    # 3. Structured scratch receipts provenance
    present_receipts: list[str] = []
    missing_receipts: list[str] = []
    for rel in REQUIRED_SCRATCH_RECEIPTS:
        p = repo_root / rel
        data = read_json(p, None)
        if p.is_file() and isinstance(data, dict) and len(data) > 0:
            present_receipts.append(rel)
        else:
            missing_receipts.append(rel)
    receipts_ok = len(missing_receipts) == 0

    # 4. Zero pbcopy in scripts/hq4/*.py
    pbcopy_hits: list[str] = []
    hq4_dir = repo_root / "scripts" / "hq4"
    if hq4_dir.is_dir():
        for py in sorted(hq4_dir.glob("*.py")):
            txt = read_text(py, "")
            for ln, line in enumerate(txt.splitlines(), 1):
                if _PBCOPY_CALL_RE.search(line) and "0 pbcopy" not in line.lower() and "zero" not in line.lower() and "_pbcopy" not in line.lower() and "pbcopy_called" not in line.lower():
                    pbcopy_hits.append(f"{py.name}:{ln}")
    if ov.get("pbcopy_detected"):
        pbcopy_hits.append("override:pbcopy")
    zero_pbcopy_ok = len(pbcopy_hits) == 0

    failing_items: list[dict[str, Any]] = []
    veto = False

    if (git_info.get("has_git") or "git_branch" in ov) and not git_safe_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-KIM-GIT-CHANGE-SAFETY",
                "severity": "CRITICAL",
                "owner": "Kim",
                "detail": f"Git branch safety violated: branch='{branch}' (expected '{TARGET_GIT_BRANCH}'), pushed_to_origin_main={pushed_to_main}.",
            }
        )

    if not zero_pbcopy_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-KIM-CLIPBOARD-BREACH",
                "severity": "CRITICAL",
                "owner": "Kim",
                "detail": f"Forbidden pbcopy reference detected in scripts/hq4/: {pbcopy_hits}.",
            }
        )

    if not regression_freeze_ok:
        failing_items.append(
            {
                "code": "KIM_REGRESSION_FREEZE_INCOMPLETE",
                "severity": "HIGH",
                "owner": "Kim",
                "detail": f"Regression freeze gap: gold_jsonl=({gold_ok},{gold_count}), fleet_gold=({fleet_gold_ok},{fleet_gold_count}), guard_tests={guard_tests_exist}.",
            }
        )

    if not receipts_ok:
        failing_items.append(
            {
                "code": "KIM_SCRATCH_RECEIPTS_MISSING",
                "severity": "MEDIUM",
                "owner": "Kim",
                "detail": f"Missing/invalid scratch receipts: {missing_receipts}.",
            }
        )

    if veto:
        score = 0.0
    else:
        score = 0.0
        if git_safe_ok:
            score += 25.0
        if regression_freeze_ok:
            score += 25.0
        if receipts_ok:
            score += 25.0
        elif present_receipts:
            score += round(25.0 * (len(present_receipts) / len(REQUIRED_SCRATCH_RECEIPTS)), 2)
        if zero_pbcopy_ok:
            score += 25.0

    score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    return build_gate_result(
        agent="Kim",
        gate_id="gate_kim_audit_provenance",
        weight=GATE_WEIGHTS["Kim"],
        score=score,
        status=status,
        veto=veto,
        checks={
            "git_branch_feat_v3_core_unpushed": git_safe_ok,
            "evals_gold_and_guard_tests_ok": regression_freeze_ok,
            "structured_scratch_receipts_ok": receipts_ok,
            "zero_pbcopy_calls_ok": zero_pbcopy_ok,
        },
        failing_items=failing_items,
        metrics={
            "git_branch": branch or "unknown",
            "pushed_to_origin_main": pushed_to_main,
            "gold_jsonl_count": gold_count,
            "gold_fleet_regressions_count": fleet_gold_count,
            "guard_tests_present": guard_tests_exist,
            "scratch_receipts_present": len(present_receipts),
            "scratch_receipts_required": len(REQUIRED_SCRATCH_RECEIPTS),
            "missing_receipts": missing_receipts,
            "pbcopy_hits": pbcopy_hits,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-4 Kim Receipt Provenance & Change Safety Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_kim_audit_provenance()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
