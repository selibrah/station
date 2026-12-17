#!/usr/bin/env python3
"""run_hq4_daily_scorecard.py — Daily 0-100 HQ-4 Compliance & Meta Trust/Safety Scorecard Runner (0 LLM tokens).

Aggregates the 6 deterministic Tier-0 HQ-4 gates (weights sum = 1.00):
  - Deming  (20%): PreShipMediaQAGate SHIP_READY, >=250ms speech tail, 0 pixel hacks, Red Jar, Carbon >=8.5
  - Kelsey  (20%): Zero FDA/FTC blood-sugar/weight-loss/medical claims, gender-neutral ES, AI label=ON, IG=OFF
  - Stamos  (20%): block4_comments caps (<=15/hr <=120/day, <=6/hr <=60/day), 0 URLs, 0 bait, entropy, tiers
  - Taleb   (15%): Barbell risk-budget, Tier-1 ruin shield, Marisol A/B clean, bounded kill-switched Tier-2 sandboxes
  - Gawande (15%): Pre-flight guards compile, ZERO MAYA, MA==280, P2/P4 wifi_on==0, clean Flow :19922 ledger
  - Kim     (10%): Structured scratch receipts, evals/gold.jsonl freeze, feat/station-v3-core not pushed to main
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq4 import (
    FORBIDDEN_REMINDER_RE,
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    REPO_ROOT,
    clamp_score,
)
from scripts.hq4.gate_deming_media_qa import evaluate_deming_media_qa
from scripts.hq4.gate_gawande_checklist_gates import evaluate_gawande_checklist_gates
from scripts.hq4.gate_kelsey_fda_ftc import evaluate_kelsey_fda_ftc
from scripts.hq4.gate_kim_audit_provenance import evaluate_kim_audit_provenance
from scripts.hq4.gate_stamos_meta_trust_safety import evaluate_stamos_meta_trust_safety
from scripts.hq4.gate_taleb_risk_asymmetry import evaluate_taleb_risk_asymmetry

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def render_markdown(scorecard: dict[str, Any]) -> str:
    lines = [
        f"# HQ-4 Daily QA, Compliance & Meta Trust/Safety Scorecard ({scorecard['generated_at_utc']})",
        "",
        f"- **HQ-4 Score:** `{scorecard['hq4_score']:.2f} / 100` | **Status:** `{scorecard['status']}` | **Failing Items:** `{len(scorecard['failing_items'])}`",
        f"- **Zero-Click Lock:** `morocco_dev_clicks = {scorecard['morocco_dev_clicks']}` (`{'OK' if scorecard['zero_click_lock_ok'] else 'BREACH'}`)",
        f"- **OpSec & Safety Locks:** `zero_maya_ok = {scorecard['zero_maya_ok']}` | `p2_p4_wifi_zero_ok = {scorecard['p2_p4_wifi_zero_ok']}` | `git_branch_safe = {scorecard['git_branch_safe']}`",
        "",
        "## Per-Agent Gate Breakdown (Weights Sum = 1.00)",
        "",
        "| Agent | Weight | Score | Weighted | Status | Key Telemetry |",
        "|---|---:|---:|---:|---|---|",
    ]
    for g in scorecard["gates"]:
        m = g["metrics"]
        if g["agent"] == "Deming":
            note = f"qa_ship={m['qa_ship_ready_count']}/{m['qa_reports_checked']}, carbon_best={m['blind_carbon_best_score']}, tail={m['speech_tail_pad_ms']}ms"
        elif g["agent"] == "Kelsey":
            note = f"fda_cap={m['caption_fda_hits_count']}, fda_tmpl={m['template_fda_hits_count']}, voc={m['gendered_vocative_hits_count']}, ai_def={m['global_require_ai_label_default']}"
        elif g["agent"] == "Stamos":
            note = f"pub=({m['public_hr_cap']},{m['public_day_cap']}), c2dm=({m['c2dm_hr_cap']},{m['c2dm_day_cap']}), overruns={len(m['registry_cap_overruns'])}, H={m['reply_entropy_bits']}"
        elif g["agent"] == "Taleb":
            note = f"tier1_hits={len(m['tier1_untested_lab_hits'])}, armed_t2={m['tier2_armed_sandboxes']}, marisol_ai={m['marisol_new_ai_reels_scheduled']}"
        elif g["agent"] == "Gawande":
            note = f"guards=({m['preflight_browser_guard_state']},{m['pre_ship_media_qa_gate_state']}), maya={m['maya_hits_count']}, flow_halt={m['flow_ledger_halt_until_ts']}"
        else:
            note = f"branch={m['git_branch']}, gold={m['gold_jsonl_count']}, receipts={m['scratch_receipts_present']}/{m['scratch_receipts_required']}"
        lines.append(
            f"| {g['agent']} | {int(round(g['weight'] * 100))}% | {g['score']:.2f} | {g['weighted_contribution']:.2f} | {g['status']} | {note} |"
        )

    lines.extend(["", "## Top 3 Live Compliance & Safety Blockers", ""])
    for idx, item in enumerate(scorecard["top_3_blockers"], start=1):
        lines.append(f"{idx}. **[{item['severity']}] [{item['owner']}] `{item['code']}`** — {item['detail']}")
    lines.append("")
    return "\n".join(lines)


def render_compact(scorecard: dict[str, Any]) -> str:
    """Render <=15-line ultra-thin receipt for CEO Command Center context."""
    agents_str = " ".join(f"{k[:4]}={v:.1f}" for k, v in scorecard["per_agent_scores"].items())
    lines = [
        f"HQ-4 SCORECARD: {scorecard['hq4_score']:.2f}/100 | {scorecard['status']} | MA={scorecard['morocco_dev_clicks']} | Maya=0:{scorecard['zero_maya_ok']} | Wifi0:{scorecard['p2_p4_wifi_zero_ok']}",
        f"AGENTS: {agents_str}",
        f"BRANCH: {scorecard['change_safety']['git_branch']} (unpushed={scorecard['git_branch_safe']}) | CARBON_BEST: {scorecard['media_qa_summary']['blind_carbon_best_score']}",
        f"TOP BLOCKERS ({len(scorecard['failing_items'])} total):",
    ]
    for item in scorecard["failing_items"][:5]:
        lines.append(f"  - [{item['severity']}][{item['owner']}] {item['code']}: {item['detail'][:105]}")
    lines.append("FILES: scratch/hq4_daily_scorecard.json | scratch/hq4_compliance_receipt.json")
    return "\n".join(lines[:15])


def run_scorecard(
    repo_root: Path = REPO_ROOT,
    *,
    write_outputs: bool = True,
    gate_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ov = gate_overrides or {}
    gates = [
        ov["Deming"] if "Deming" in ov else evaluate_deming_media_qa(repo_root),
        ov["Kelsey"] if "Kelsey" in ov else evaluate_kelsey_fda_ftc(repo_root),
        ov["Stamos"] if "Stamos" in ov else evaluate_stamos_meta_trust_safety(repo_root),
        ov["Taleb"] if "Taleb" in ov else evaluate_taleb_risk_asymmetry(repo_root),
        ov["Gawande"] if "Gawande" in ov else evaluate_gawande_checklist_gates(repo_root),
        ov["Kim"] if "Kim" in ov else evaluate_kim_audit_provenance(repo_root),
    ]

    weighted_sum = sum(g["score"] * g["weight"] for g in gates)
    hq4_score = clamp_score(weighted_sum)
    per_agent_scores = {g["agent"]: g["score"] for g in gates}

    all_failing: list[dict[str, Any]] = []
    for g in gates:
        for item in g["failing_items"]:
            detail = str(item.get("detail") or "")
            if FORBIDDEN_REMINDER_RE.search(detail):
                continue
            all_failing.append(item)
    all_failing.sort(key=lambda it: (SEVERITY_ORDER.get(str(it.get("severity") or "LOW"), 9), str(it.get("owner") or "")))

    deming = next(g for g in gates if g["agent"] == "Deming")
    kelsey = next(g for g in gates if g["agent"] == "Kelsey")
    stamos = next(g for g in gates if g["agent"] == "Stamos")
    taleb = next(g for g in gates if g["agent"] == "Taleb")
    gawande = next(g for g in gates if g["agent"] == "Gawande")
    kim = next(g for g in gates if g["agent"] == "Kim")

    zero_click_ok = bool(gawande["checks"].get("zero_click_lock_280_verified", False))
    zero_maya_ok = bool(gawande["checks"].get("zero_maya_hard_lock_ok", False))
    p2_p4_wifi_zero_ok = bool(gawande["checks"].get("p2_p4_wifi_on_zero", False))
    git_branch_safe = bool(kim["checks"].get("git_branch_feat_v3_core_unpushed", False))
    ma_vals = list((gawande["metrics"].get("morocco_dev_clicks_observed") or {}).values())
    morocco_clicks = ma_vals[0] if ma_vals else MOROCCO_DEV_CLICKS_LOCK

    any_veto = any(bool(g.get("veto")) for g in gates)
    if (not zero_click_ok) or (not zero_maya_ok) or (not p2_p4_wifi_zero_ok) or any_veto:
        overall_status = "CRITICAL_VETO"
    elif hq4_score >= 80.0:
        overall_status = "PASS"
    elif hq4_score >= 55.0:
        overall_status = "WARN"
    else:
        overall_status = "FAIL"

    scorecard: dict[str, Any] = {
        "schema_version": "1.0.0",
        "hq_id": "hq4_compliance",
        "generated_at_utc": _utc_now_iso(),
        "hq4_score": hq4_score,
        "weights_sum": round(sum(GATE_WEIGHTS.values()), 4),
        "status": overall_status,
        "morocco_dev_clicks": morocco_clicks,
        "zero_click_lock_ok": zero_click_ok,
        "zero_maya_ok": zero_maya_ok,
        "p2_p4_wifi_zero_ok": p2_p4_wifi_zero_ok,
        "git_branch_safe": git_branch_safe,
        "per_agent_scores": per_agent_scores,
        "gates": gates,
        "failing_items": all_failing,
        "top_3_blockers": all_failing[:3],
        "media_qa_summary": {
            "qa_reports_checked": deming["metrics"]["qa_reports_checked"],
            "qa_ship_ready_count": deming["metrics"]["qa_ship_ready_count"],
            "qa_reject_count": deming["metrics"]["qa_reject_count"],
            "blind_carbon_best_score": deming["metrics"]["blind_carbon_best_score"],
            "speech_tail_pad_ms": deming["metrics"]["speech_tail_pad_ms"],
        },
        "regulatory_and_trust_summary": {
            "caption_fda_hits_count": kelsey["metrics"]["caption_fda_hits_count"],
            "template_fda_hits_count": kelsey["metrics"]["template_fda_hits_count"],
            "gendered_vocative_hits_count": kelsey["metrics"]["gendered_vocative_hits_count"],
            "family_nouns_preserved_count": kelsey["metrics"]["family_nouns_preserved_count"],
            "ig_crosspost_guard_present": kelsey["metrics"]["ig_crosspost_guard_present"],
            "registry_cap_overruns": stamos["metrics"]["registry_cap_overruns"],
            "reply_entropy_bits": stamos["metrics"]["reply_entropy_bits"],
        },
        "barbell_risk_summary": {
            "tier1_cash_cows": taleb["metrics"]["tier1_cash_cows"],
            "tier2_armed_sandboxes": taleb["metrics"]["tier2_armed_sandboxes"],
            "marisol_ab_experiment_id": taleb["metrics"]["marisol_ab_experiment_id"],
        },
        "change_safety": {
            "git_branch": kim["metrics"]["git_branch"],
            "pushed_to_origin_main": kim["metrics"]["pushed_to_origin_main"],
            "gold_jsonl_count": kim["metrics"]["gold_jsonl_count"],
            "zero_pbcopy_ok": kim["checks"]["zero_pbcopy_calls_ok"],
        },
    }

    if write_outputs:
        json_out = repo_root / "scratch" / "hq4_daily_scorecard.json"
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return scorecard


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-4 Daily 0-100 Compliance & Trust/Safety Scorecard Runner")
    ap.add_argument("--json", action="store_true", help="Print JSON scorecard to stdout")
    ap.add_argument("--markdown", action="store_true", help="Print Markdown scorecard to stdout")
    ap.add_argument("--compact", action="store_true", help="Print <=15-line ultra-thin CEO summary")
    ap.add_argument("--dry-run", action="store_true", help="Compute scorecard without writing scratch files")
    args = ap.parse_args()

    scorecard = run_scorecard(write_outputs=not args.dry_run)

    if args.json:
        print(json.dumps(scorecard, indent=2, ensure_ascii=False))
    elif args.markdown:
        print(render_markdown(scorecard))
    else:
        print(render_compact(scorecard))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
