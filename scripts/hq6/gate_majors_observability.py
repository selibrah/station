#!/usr/bin/env python3
"""gate_majors_observability.py — Tier-0 Charity Majors Observability & Receipt Integrity Gate (15%)."""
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
    MAX_CEO_TELEMETRY_AGE_MIN,
    MAX_SNAPSHOTS_AGE_MIN,
    REPO_ROOT,
    TARGET_PHONES,
    build_gate_result,
    clamp_score,
    read_json,
)

REQUIRED_FLEET_RECEIPTS: tuple[str, ...] = (
    "scratch/day1_deploy_apply_receipt.json",
    "scratch/day1_p1_receipt.json",
    "scratch/day1_p2_receipt.json",
    "scratch/day1_p4_receipt.json",
    "scratch/m53_low_data_layer2_receipt.json",
    "scratch/m55_qa_hardening_receipt.json",
    "scratch/flow_ultra_submit_ledger.json",
)

UPSTREAM_HQ_SCORECARDS: tuple[str, ...] = (
    "scratch/hq1_daily_scorecard.json",
    "scratch/hq2_daily_scorecard.json",
    "scratch/hq3_daily_scorecard.json",
    "scratch/hq4_daily_scorecard.json",
    "scratch/hq5_daily_scorecard.json",
)


def evaluate_majors_observability(
    repo_root: Path = REPO_ROOT,
    *,
    immune_status_override: dict[str, Any] | None = None,
    sentinel_override: dict[str, Any] | None = None,
    majors_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = majors_overrides or {}
    imm = immune_status_override if immune_status_override is not None else read_json(repo_root / "plans" / "immune_status.json", None)
    sent = sentinel_override if sentinel_override is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", None)

    imm_valid = isinstance(imm, dict) and bool(imm)
    sent_valid = isinstance(sent, dict) and bool(sent)
    imm_dict = imm if isinstance(imm, dict) else {}

    modules = imm_dict.get("modules") or {}
    fresh = modules.get("telemetry_freshness") or {}
    snapshots_age = float(ov.get("snapshots_age_min", fresh.get("snapshots_age_min", 999.0)))
    snapshots_stale = bool(ov.get("snapshots_stale", fresh.get("snapshots_stale", not imm_valid)))
    ceo_age = float(ov.get("ceo_telemetry_age_min", fresh.get("ceo_telemetry_age_min", 999.0)))
    ceo_stale = bool(ov.get("ceo_telemetry_stale", fresh.get("ceo_telemetry_stale", not imm_valid)))

    missing_receipts: list[str] = []
    for rel in REQUIRED_FLEET_RECEIPTS:
        d = read_json(repo_root / rel, None)
        if not (isinstance(d, dict) and len(d) > 0):
            missing_receipts.append(rel)
    if "missing_receipts" in ov:
        missing_receipts = list(ov["missing_receipts"])

    missing_hq_scorecards: list[str] = []
    for rel in UPSTREAM_HQ_SCORECARDS:
        d = read_json(repo_root / rel, None)
        if not (isinstance(d, dict) and len(d) > 0):
            missing_hq_scorecards.append(rel)
    if "missing_hq_scorecards" in ov:
        missing_hq_scorecards = list(ov["missing_hq_scorecards"])

    imm_summary = imm_dict.get("summary") or {}
    heals_failed = int(ov.get("heals_failed", imm_summary.get("heals_failed", 0) or 0))
    p0_alerts = int(ov.get("p0_alerts", imm_summary.get("p0_alerts", 0) or 0))

    phones_mod = modules.get("phones") or {}
    silent_stalls = [
        ph for ph in TARGET_PHONES
        if isinstance(phones_mod.get(ph), dict) and (phones_mod[ph].get("stale_mbs_lock") is not None or len(phones_mod[ph].get("stuck_publishing") or []) > 0)
    ]

    failing_items: list[dict[str, Any]] = []
    veto = False
    score = 100.0

    if not imm_valid and not sent_valid:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-MAJ-TELEMETRY-BLIND",
                "severity": "CRITICAL",
                "owner": "Majors",
                "detail": "Both plans/immune_status.json and fleet-sentinel/latest_status.json are missing or unreadable.",
            }
        )

    if snapshots_stale or snapshots_age > MAX_SNAPSHOTS_AGE_MIN:
        score -= 15.0
        failing_items.append(
            {
                "code": "MAJ-STALE-SNAPSHOTS",
                "severity": "HIGH",
                "owner": "Majors",
                "detail": f"Snapshots stale={snapshots_stale}, age={snapshots_age:.2f}m (>{MAX_SNAPSHOTS_AGE_MIN}m).",
            }
        )

    if ceo_stale or ceo_age > MAX_CEO_TELEMETRY_AGE_MIN:
        score -= 10.0
        failing_items.append(
            {
                "code": "MAJ-STALE-CEO-TELEMETRY",
                "severity": "MEDIUM",
                "owner": "Majors",
                "detail": f"CEO telemetry stale={ceo_stale}, age={ceo_age:.2f}m (>{MAX_CEO_TELEMETRY_AGE_MIN}m).",
            }
        )

    if missing_receipts:
        score -= min(25.0, 5.0 * len(missing_receipts))
        failing_items.append(
            {
                "code": "MAJ-MISSING-FLEET-RECEIPTS",
                "severity": "HIGH",
                "owner": "Majors",
                "detail": f"Missing/invalid fleet receipts: {missing_receipts}.",
            }
        )

    if missing_hq_scorecards:
        score -= min(20.0, 4.0 * len(missing_hq_scorecards))
        failing_items.append(
            {
                "code": "MAJ-MISSING-UPSTREAM-SCORECARDS",
                "severity": "MEDIUM",
                "owner": "Majors",
                "detail": f"Missing upstream HQ scorecards: {missing_hq_scorecards}.",
            }
        )

    if heals_failed > 0 or silent_stalls:
        score -= 15.0
        failing_items.append(
            {
                "code": "MAJ-HEAL-FAIL-OR-SILENT-STALL",
                "severity": "HIGH",
                "owner": "Majors",
                "detail": f"heals_failed={heals_failed}, silent_stalls={silent_stalls}.",
            }
        )

    if p0_alerts > 0:
        score -= min(10.0, 3.0 * p0_alerts)
        failing_items.append(
            {
                "code": "MAJ-ACTIVE-P0-TELEMETRY-ALERTS",
                "severity": "MEDIUM",
                "owner": "Majors",
                "detail": f"{p0_alerts} active P0 alert(s) surfaced in plans/immune_status.json.",
            }
        )

    clamped = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if clamped >= 80.0 else ("WARN" if clamped >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Majors",
        gate_id="HQ6-04",
        weight=GATE_WEIGHTS["Majors"],
        score=clamped,
        status=status,
        veto=veto,
        checks={
            "telemetry_streams_present": imm_valid or sent_valid,
            "snapshots_fresh": (not snapshots_stale) and snapshots_age <= MAX_SNAPSHOTS_AGE_MIN,
            "ceo_telemetry_fresh": (not ceo_stale) and ceo_age <= MAX_CEO_TELEMETRY_AGE_MIN,
            "fleet_receipts_complete": len(missing_receipts) == 0,
            "upstream_hq_scorecards_complete": len(missing_hq_scorecards) == 0,
            "zero_silent_stalls": len(silent_stalls) == 0 and heals_failed == 0,
        },
        failing_items=failing_items,
        metrics={
            "snapshots_age_min": snapshots_age,
            "ceo_telemetry_age_min": ceo_age,
            "fleet_receipts_present": len(REQUIRED_FLEET_RECEIPTS) - len(missing_receipts),
            "fleet_receipts_total": len(REQUIRED_FLEET_RECEIPTS),
            "upstream_scorecards_present": len(UPSTREAM_HQ_SCORECARDS) - len(missing_hq_scorecards),
            "p0_alerts": p0_alerts,
            "heals_failed": heals_failed,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ6-04 Majors Observability & Receipt Integrity Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_majors_observability(REPO_ROOT)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Majors: {res['score']}/100 ({res['status']}) snap_age={res['metrics']['snapshots_age_min']}m receipts={res['metrics']['fleet_receipts_present']}/{res['metrics']['fleet_receipts_total']}")
    return 2 if res["veto"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
