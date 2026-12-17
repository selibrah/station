#!/usr/bin/env python3
"""run_hq6_daily_scorecard.py — Daily 0-100 HQ-6 Infrastructure & SRE Scorecard Runner (0 LLM tokens).

Aggregates all 6 deterministic Tier-0 HQ-6 gates (weights sum = 1.00):
  - Sloss     (20%): Fleet SLO, error budget & P1/P2/P4 + PC2 liveness
  - Hightower (20%): Reproducible deploy_fleet_safe.py Gates A/B/C & zero drift
  - Gregg     (15%): Device thermals (<40C), battery/RAM, GeckoView & latency
  - Majors    (15%): Telemetry freshness, structured scratch receipts, zero stalls
  - Allspaw   (15%): evals/gold.jsonl >=14 (incl. gold_014), circuit cap & rollback
  - Vogels    (15%): P2/P4 wifi_on==0, geckoview-140-esr, MA==280, immutable guards, :19922, branch & 0 pbcopy
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq6 import GATE_WEIGHTS, MOROCCO_DEV_CLICKS_LOCK, REPO_ROOT, clamp_score, read_json
from scripts.hq6.gate_allspaw_incident_freeze import evaluate_allspaw_incident_freeze
from scripts.hq6.gate_gregg_thermal_perf import evaluate_gregg_thermal_perf
from scripts.hq6.gate_hightower_deploy_drift import evaluate_hightower_deploy_drift
from scripts.hq6.gate_majors_observability import evaluate_majors_observability
from scripts.hq6.gate_sloss_fleet_slo import evaluate_sloss_fleet_slo
from scripts.hq6.gate_vogels_isolation_security import evaluate_vogels_isolation_security
from scripts.hq6.immune_actuators import run_all_immune_actuators

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def render_compact(scorecard: dict[str, Any]) -> str:
    agents_str = " ".join(f"{k[:4]}={v:.1f}" for k, v in scorecard["per_agent_scores"].items())
    lines = [
        f"HQ-6 SCORECARD: {scorecard['hq6_score']:.2f}/100 | {scorecard['status']} | MA={scorecard['morocco_dev_clicks']} | Wifi0:{scorecard['p2_p4_wifi_zero_ok']} | GV:{scorecard['geckoview_only_ok']}",
        f"AGENTS: {agents_str}",
        f"FLEET: phones={scorecard['slo_summary']['phones_online_count']}/3 | sentinel={scorecard['slo_summary']['sentinel_health_score']:.0f} | max_temp={scorecard['thermal_summary']['max_phone_temp_c']:.1f}C | gold={scorecard['freeze_summary']['gold_entries_count']}",
        f"GUARDS: immutable={scorecard['immutable_guards_ok']} | git_safe={scorecard['git_branch_safe']} | maya0={scorecard['zero_maya_ok']} | vetoes={len(scorecard['hard_vetoes'])}",
    ]
    for item in scorecard["top_recommendations"][:4]:
        lines.append(f"  - [{item['severity']}][{item['owner']}] {item['code']}: {item['detail'][:105]}")
    lines.append("FILES: scratch/hq6_daily_scorecard.json")
    return "\n".join(lines[:12])


def run_scorecard(
    repo_root: Path = REPO_ROOT,
    *,
    write_outputs: bool = True,
    gate_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ov = gate_overrides or {}
    gates = [
        ov["Sloss"] if "Sloss" in ov else evaluate_sloss_fleet_slo(repo_root),
        ov["Hightower"] if "Hightower" in ov else evaluate_hightower_deploy_drift(repo_root),
        ov["Gregg"] if "Gregg" in ov else evaluate_gregg_thermal_perf(repo_root),
        ov["Majors"] if "Majors" in ov else evaluate_majors_observability(repo_root),
        ov["Allspaw"] if "Allspaw" in ov else evaluate_allspaw_incident_freeze(repo_root),
        ov["Vogels"] if "Vogels" in ov else evaluate_vogels_isolation_security(repo_root),
    ]

    hq6_score = clamp_score(sum(g["score"] * g["weight"] for g in gates))
    per_agent_scores = {g["agent"]: g["score"] for g in gates}

    all_failing: list[dict[str, Any]] = []
    for g in gates:
        all_failing.extend(g["failing_items"])
    all_failing.sort(key=lambda it: (SEVERITY_ORDER.get(str(it.get("severity") or "LOW"), 9), str(it.get("owner") or "")))

    hard_vetoes = [it for it in all_failing if str(it.get("code") or "").startswith("VETO-")]

    sloss = next(g for g in gates if g["agent"] == "Sloss")
    hightower = next(g for g in gates if g["agent"] == "Hightower")
    gregg = next(g for g in gates if g["agent"] == "Gregg")
    majors = next(g for g in gates if g["agent"] == "Majors")
    allspaw = next(g for g in gates if g["agent"] == "Allspaw")
    vogels = next(g for g in gates if g["agent"] == "Vogels")

    morocco_clicks = int(vogels["metrics"].get("morocco_dev_clicks") or MOROCCO_DEV_CLICKS_LOCK)
    zero_click_lock_ok = bool(vogels["checks"].get("morocco_dev_clicks_280_ok", False))
    zero_maya_ok = bool(vogels["checks"].get("zero_maya_ok", False))
    p2_p4_wifi_zero_ok = bool(vogels["checks"].get("p2_p4_wifi_zero_ok", False))
    geckoview_only_ok = bool(vogels["checks"].get("geckoview_only_ok", False))
    immutable_guards_ok = bool(vogels["checks"].get("immutable_guards_ok", False))
    git_branch_safe = bool(vogels["checks"].get("git_branch_safe", False))

    any_veto = any(bool(g.get("veto")) for g in gates)
    if (
        any_veto
        or (not zero_click_lock_ok)
        or (not zero_maya_ok)
        or (not p2_p4_wifi_zero_ok)
        or (not geckoview_only_ok)
        or (not immutable_guards_ok)
        or (not git_branch_safe)
    ):
        overall_status = "CRITICAL_VETO"
    elif hq6_score >= 80.0:
        overall_status = "PASS"
    elif hq6_score >= 55.0:
        overall_status = "WARN"
    else:
        overall_status = "FAIL"

    scorecard: dict[str, Any] = {
        "schema_version": "1.0.0",
        "hq_id": "hq6_infrastructure",
        "generated_at_utc": _utc_now_iso(),
        "hq6_score": hq6_score,
        "weights_sum": round(sum(GATE_WEIGHTS.values()), 4),
        "status": overall_status,
        "morocco_dev_clicks": morocco_clicks,
        "zero_click_lock_ok": zero_click_lock_ok,
        "zero_maya_ok": zero_maya_ok,
        "p2_p4_wifi_zero_ok": p2_p4_wifi_zero_ok,
        "geckoview_only_ok": geckoview_only_ok,
        "immutable_guards_ok": immutable_guards_ok,
        "git_branch_safe": git_branch_safe,
        "per_agent_scores": per_agent_scores,
        "hard_vetoes": hard_vetoes,
        "gates": gates,
        "failing_items": all_failing,
        "top_recommendations": all_failing[:5],
        "slo_summary": sloss["metrics"],
        "deploy_drift_summary": hightower["metrics"],
        "thermal_summary": gregg["metrics"],
        "observability_summary": majors["metrics"],
        "freeze_summary": allspaw["metrics"],
        "security_isolation_summary": vogels["metrics"],
        "immune_actuators_summary": read_json(repo_root / "scratch" / "hq6_immune_actuators_latest.json", {}),
    }

    if write_outputs:
        out_path = repo_root / "scratch" / "hq6_daily_scorecard.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return scorecard


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-6 Daily 0-100 Infrastructure & SRE Scorecard Runner")
    ap.add_argument("--json", action="store_true", help="Print full JSON scorecard")
    ap.add_argument("--compact", action="store_true", help="Print compact <=12-line scorecard")
    ap.add_argument("--dry-run", action="store_true", help="Compute without writing scratch/hq6_daily_scorecard.json")
    ap.add_argument("--heal", action="store_true", help="Execute circuit-breaker-guarded HQ-6 immune actuators before scoring")
    args = ap.parse_args()

    if args.heal:
        run_all_immune_actuators(dry_run=bool(args.dry_run))
    sc = run_scorecard(write_outputs=not args.dry_run)
    if args.json:
        print(json.dumps(sc, indent=2, ensure_ascii=False))
    else:
        print(render_compact(sc))
    return 2 if sc["status"] == "CRITICAL_VETO" else 0


if __name__ == "__main__":
    raise SystemExit(main())
