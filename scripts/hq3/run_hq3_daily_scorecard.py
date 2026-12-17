#!/usr/bin/env python3
"""run_hq3_daily_scorecard.py — Daily 0-100 HQ-3 Distribution & Scale Scorecard Runner (0 LLM tokens).

Aggregates the 6 deterministic Tier-0 HQ-3 gates (weights sum = 1.00):
  - Chen     (20%): Cold-Start Warmup (Claire Dec 17, Valeria, Nora Dec 18-19 zero-link, YT oicijc)
  - Ellis    (18%): 95/5 Rocket/Partner Capital Split, Vampire Quarantine, A/B Sample Discipline
  - Balfour  (18%): Four Fits, 100% FB Concentration vs YT Shorts, 18/18 LinkTwin Parity, Bio Fold
  - Goldratt (16%): 11,604cr Flow Drum (<=8/d x4), 9-Page >=3.0d Buffers, Jan 2027 Vault Harvest
  - Schneier (15%): P2/P4 wifi_on==0, IP/Port/Profile Isolation, 0 Maya, MA==280, Anti-Bot CB
  - Walton   (13%): <500MB/d 4G Budget, about:blank GeckoView, 0 MB LTE adb push, 0 Wasted Credits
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

from scripts.hq3 import (
    FORBIDDEN_REMINDER_RE,
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    REPO_ROOT,
    clamp_score,
)
from scripts.hq3.gate_balfour_platform_fit import evaluate_balfour_platform_fit
from scripts.hq3.gate_chen_coldstart import evaluate_chen_coldstart
from scripts.hq3.gate_ellis_channel_velocity import evaluate_ellis_channel_velocity
from scripts.hq3.gate_goldratt_throughput_buffers import evaluate_goldratt_throughput_buffers
from scripts.hq3.gate_schneier_opsec_isolation import evaluate_schneier_opsec_isolation
from scripts.hq3.gate_walton_logistics_4g import evaluate_walton_logistics_4g

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def render_markdown(scorecard: dict[str, Any]) -> str:
    lines = [
        f"# HQ-3 Daily Distribution & Scale Scorecard ({scorecard['generated_at_utc']})",
        "",
        f"- **HQ-3 Score:** `{scorecard['hq3_score']:.2f} / 100` | **Status:** `{scorecard['status']}` | **Failing Items:** `{len(scorecard['failing_items'])}`",
        f"- **Zero-Click Lock:** `morocco_dev_clicks = {scorecard['morocco_dev_clicks']}` (`{'OK' if scorecard['zero_click_lock_ok'] else 'BREACH'}`)",
        f"- **OpSec Locks:** `zero_maya_ok = {scorecard['zero_maya_ok']}` | `p2_p4_wifi_zero_ok = {scorecard['p2_p4_wifi_zero_ok']}`",
        f"- **Dec 17 Claire Readiness:** `{scorecard['dec17_claire_readiness']['verdict']}`",
        "",
        "## Per-Agent Gate Breakdown (Weights Sum = 1.00)",
        "",
        "| Agent | Weight | Score | Weighted | Status | Key Telemetry |",
        "|---|---:|---:|---:|---|---|",
    ]
    for g in scorecard["gates"]:
        m = g["metrics"]
        if g["agent"] == "Chen":
            note = f"claire={m['claire_dec17_readiness_verdict']}, nora={m['nora_login_status']}, yt_oicijc={m['yt_oicijc_count']}/{m['yt_total_checked']}"
        elif g["agent"] == "Ellis":
            note = f"rocket/partner={m['rocket_share_pct']}/{m['partner_50_50_share_pct']}%, vampires={m['vampire_channels']}, ig_cr={m['ig_flow_credits_cap']}"
        elif g["agent"] == "Balfour":
            note = f"parity={m['linktwin_matched']}/{m['linktwin_checked']}, fb={m['facebook_revenue_pct']}%, bio_trunc={m['sofia_bio_truncated_above_fold']}, pinned={m['pinned_faqs_pinned']}/9"
        elif g["agent"] == "Goldratt":
            note = f"cr={m['live_credits_remaining']}, x4={m['flow_driver_supports_x4']}, min_runway={m['min_page_runway_days']}d, vault={m['jan_vault_credits_harvested']}/{m['jan_vault_target_credits']}"
        elif g["agent"] == "Schneier":
            note = f"wifi=({m['p2_wifi_on']},{m['p4_wifi_on']}), maya={m['maya_hits_count']}, cb_open={m['open_circuit_count']}"
        else:
            note = f"4g_day=({m['p2_projected_mb_per_day']},{m['p4_projected_mb_per_day']})MB, about_blank={m['idle_tab_about_blank']}, vault={m['rx6600_local_vault_0cr_clips']}"
        lines.append(
            f"| {g['agent']} | {int(round(g['weight'] * 100))}% | {g['score']:.2f} | {g['weighted_contribution']:.2f} | {g['status']} | {note} |"
        )

    lines.extend(["", "## Top 3 Live Distribution Blockers", ""])
    for idx, item in enumerate(scorecard["top_3_blockers"], start=1):
        lines.append(f"{idx}. **[{item['severity']}] [{item['owner']}] `{item['code']}`** — {item['detail']}")
    lines.append("")
    return "\n".join(lines)


def render_compact(scorecard: dict[str, Any]) -> str:
    """Render <=15-line ultra-thin receipt for CEO Command Center context."""
    agents_str = " ".join(f"{k[:4]}={v:.1f}" for k, v in scorecard["per_agent_scores"].items())
    lines = [
        f"HQ-3 SCORECARD: {scorecard['hq3_score']:.2f}/100 | {scorecard['status']} | MA={scorecard['morocco_dev_clicks']} | Maya=0:{scorecard['zero_maya_ok']} | Wifi0:{scorecard['p2_p4_wifi_zero_ok']}",
        f"AGENTS: {agents_str}",
        f"DEC17 CLAIRE: {scorecard['dec17_claire_readiness']['verdict']} | NORA: {scorecard['dec18_19_nora_readiness']['login_status']} | FLOW: {scorecard['flow_11604cr_pacing']['live_credits_remaining']}cr (x4={scorecard['flow_11604cr_pacing']['x4_driver_ready']})",
        f"TOP BLOCKERS ({len(scorecard['failing_items'])} total):",
    ]
    for item in scorecard["failing_items"][:5]:
        lines.append(f"  - [{item['severity']}][{item['owner']}] {item['code']}: {item['detail'][:105]}")
    lines.append("FILES: scratch/hq3_daily_scorecard.json | scratch/hq3_distribution_receipt.json")
    return "\n".join(lines[:15])


def run_scorecard(
    repo_root: Path = REPO_ROOT,
    *,
    write_outputs: bool = True,
    gate_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ov = gate_overrides or {}
    gates = [
        ov["Chen"] if "Chen" in ov else evaluate_chen_coldstart(repo_root),
        ov["Ellis"] if "Ellis" in ov else evaluate_ellis_channel_velocity(repo_root),
        ov["Balfour"] if "Balfour" in ov else evaluate_balfour_platform_fit(repo_root),
        ov["Goldratt"] if "Goldratt" in ov else evaluate_goldratt_throughput_buffers(repo_root),
        ov["Schneier"] if "Schneier" in ov else evaluate_schneier_opsec_isolation(repo_root),
        ov["Walton"] if "Walton" in ov else evaluate_walton_logistics_4g(repo_root),
    ]

    weighted_sum = sum(g["score"] * g["weight"] for g in gates)
    hq3_score = clamp_score(weighted_sum)
    per_agent_scores = {g["agent"]: g["score"] for g in gates}

    all_failing: list[dict[str, Any]] = []
    for g in gates:
        for item in g["failing_items"]:
            detail = str(item.get("detail") or "")
            if FORBIDDEN_REMINDER_RE.search(detail):
                continue
            all_failing.append(item)
    all_failing.sort(key=lambda it: (SEVERITY_ORDER.get(str(it.get("severity") or "LOW"), 9), str(it.get("owner") or "")))

    chen = next(g for g in gates if g["agent"] == "Chen")
    goldratt = next(g for g in gates if g["agent"] == "Goldratt")
    schneier = next(g for g in gates if g["agent"] == "Schneier")

    zero_click_ok = bool(schneier["checks"].get("zero_click_lock_280_verified", False))
    zero_maya_ok = bool(schneier["checks"].get("zero_maya_hard_veto_passed", False))
    p2_p4_wifi_zero_ok = bool(schneier["checks"].get("p2_p4_wifi_on_zero", False))
    ma_vals = list((schneier["metrics"].get("morocco_dev_clicks_observed") or {}).values())
    morocco_clicks = ma_vals[0] if ma_vals else MOROCCO_DEV_CLICKS_LOCK

    any_veto = any(bool(g.get("veto")) for g in gates)
    if (not zero_click_ok) or (not zero_maya_ok) or (not p2_p4_wifi_zero_ok) or any_veto:
        overall_status = "CRITICAL_VETO"
    elif hq3_score >= 80.0:
        overall_status = "PASS"
    elif hq3_score >= 55.0:
        overall_status = "WARN"
    else:
        overall_status = "FAIL"

    scorecard: dict[str, Any] = {
        "schema_version": "1.0.0",
        "hq_id": "hq3_distribution",
        "generated_at_utc": _utc_now_iso(),
        "hq3_score": hq3_score,
        "weights_sum": round(sum(GATE_WEIGHTS.values()), 4),
        "status": overall_status,
        "morocco_dev_clicks": morocco_clicks,
        "zero_click_lock_ok": zero_click_ok,
        "zero_maya_ok": zero_maya_ok,
        "p2_p4_wifi_zero_ok": p2_p4_wifi_zero_ok,
        "per_agent_scores": per_agent_scores,
        "gates": gates,
        "failing_items": all_failing,
        "top_3_blockers": all_failing[:3],
        "dec17_claire_readiness": {
            "verdict": chen["metrics"]["claire_dec17_readiness_verdict"],
            "pre_page_warmup_ok": chen["checks"]["claire_pre_page_warmup_ok"],
            "page_created": chen["metrics"]["claire_page_created"],
            "warm_days": chen["metrics"]["claire_warm_days"],
            "warm_actions": chen["metrics"]["claire_warm_actions"],
            "slug": chen["metrics"]["claire_slug"],
            "pilot_planned_credits": chen["metrics"]["claire_pilot_planned_credits"],
            "zero_premature_link_ok": chen["checks"]["claire_zero_premature_link_ok"],
        },
        "dec18_19_nora_readiness": {
            "slot": "us_slot_1",
            "login_status": chen["metrics"]["nora_login_status"],
            "prelaunch_ok": chen["checks"]["nora_us_slot_1_prelaunch_ok"],
            "zero_link_days_7_10_ok": chen["checks"]["nora_zero_link_days_7_10_ok"],
        },
        "flow_11604cr_pacing": {
            "live_credits_remaining": goldratt["metrics"]["live_credits_remaining"],
            "days_until_reset": goldratt["metrics"]["days_until_reset"],
            "required_daily_burn_cr": goldratt["metrics"]["required_daily_burn_cr"],
            "x4_driver_ready": goldratt["metrics"]["flow_driver_supports_x4"],
            "max_daily_cr_current_driver": goldratt["metrics"]["max_daily_cr_current_driver"],
            "jan_vault_target_credits": goldratt["metrics"]["jan_vault_target_credits"],
            "jan_vault_credits_harvested": goldratt["metrics"]["jan_vault_credits_harvested"],
        },
    }

    if write_outputs:
        json_out = repo_root / "scratch" / "hq3_daily_scorecard.json"
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return scorecard


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-3 Daily 0-100 Distribution & Scale Scorecard Runner")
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
