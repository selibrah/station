#!/usr/bin/env python3
"""run_hq2_daily_scorecard.py — Daily 0-100 HQ-2 Creative Performance Scorecard Runner (0 LLM tokens).

Aggregates the 6 deterministic Tier-0 HQ-2 gates (weights sum = 1.00):
  - Ogilvy  (20%): Hook-to-Cart Intent, Vampire-Video detection (<6% ATC), product specifics
  - MrBeast (20%): 9-page 3s-hold (>=35% target / <32% warn), viral velocity, 12-18s duration
  - Berger  (17%): STEPPS triggers (Daily Triggers, Practical Value, Story, '?'), P0 0 bait
  - McKee   (15%): Hard 0-Maya veto, 9-page roster, zero clichés/medical claims/gendered ES
  - Murch   (15%): find_safe_speech_tail_cut(), zero aloop/pixel hacks, -14.0 LUFS, Red Jar ref
  - Catmull (13%): Ultra 11,604cr wallet (->25,000cr Dec 29), 180cr x4 + anti-bot, Method D >=8.0, Crazy Lab sync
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

from scripts.hq2 import (
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    REPO_ROOT,
    RETIRED_PERSONAS,
    clamp_score,
    read_json,
)
from scripts.hq2.gate_berger_viral_triggers import evaluate_berger_viral_triggers
from scripts.hq2.gate_catmull_lab_economics import evaluate_catmull_lab_economics
from scripts.hq2.gate_mckee_story_persona import evaluate_mckee_story_persona
from scripts.hq2.gate_mrbeast_retention_pacing import evaluate_mrbeast_retention_pacing
from scripts.hq2.gate_murch_craft_editing import evaluate_murch_craft_editing
from scripts.hq2.gate_ogilvy_hook_intent import evaluate_ogilvy_hook_intent

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def compute_ranked_18cr_production_targets(
    runway_receipt: dict[str, Any],
    *,
    vampire_pages: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Rank active non-retired pages for next 18cr (6s@720p) UGC production batches."""
    vampires = vampire_pages or set()
    rows = ((runway_receipt.get("task2_fleet_runway_and_18cr_targets") or {}).get("ranked_9_active_pages") or [])
    scored: list[tuple[tuple[int, float, float], dict[str, Any]]] = []

    for row in rows:
        if not isinstance(row, dict):
            continue
        pk = str(row.get("page_key") or "").strip().lower()
        if not pk or pk in RETIRED_PERSONAS:
            continue
        rec = str(row.get("recommendation") or "").upper()
        hold_3s = float(row.get("hold_3s_pct") or 0.0)
        bio_ctr = float(row.get("bio_ctr_pct") or 0.0)
        views_7d = float(row.get("views_7d") or 0.0)
        margin_share = str(row.get("margin_share") or "")
        runway_days = float(row.get("runway_days") or 0.0)

        is_vampire = pk in vampires or "VAMPIRE" in rec
        is_marisol_hold = "STEP2_3_REVIEW" in rec
        is_partner = "50/50" in margin_share
        is_lab_noise = "CRAZY_LAB" in rec

        if "TARGET_1" in rec:
            tier = 100
        elif "TARGET_2" in rec:
            tier = 90
        elif "BACKUP_P2" in rec and not is_vampire and not is_marisol_hold:
            tier = 75
        elif is_vampire or is_marisol_hold:
            tier = 20
        elif is_partner:
            tier = 40
        elif is_lab_noise:
            tier = 10
        else:
            tier = 50

        item = {
            "page_key": pk,
            "page_name": row.get("page_name"),
            "phone": row.get("phone"),
            "margin_share": margin_share,
            "runway_days": runway_days,
            "views_7d": int(views_7d),
            "bio_ctr_pct": bio_ctr,
            "hold_3s_pct": hold_3s,
            "eligible_for_immediate_18cr": (not is_vampire) and (not is_marisol_hold) and (not is_lab_noise) and ("100% Rocket" in margin_share),
            "recommendation": row.get("recommendation"),
        }
        scored.append(((tier, views_7d, hold_3s), item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    ranked: list[dict[str, Any]] = []
    for idx, (_, item) in enumerate(scored, start=1):
        item["rank"] = idx
        ranked.append(item)
    return ranked


def render_markdown(scorecard: dict[str, Any]) -> str:
    lines = [
        f"# HQ-2 Daily Creative Performance Scorecard ({scorecard['generated_at_utc']})",
        "",
        f"- **HQ-2 Score:** `{scorecard['hq2_score']:.2f} / 100` | **Status:** `{scorecard['status']}` | **Failing Items:** `{len(scorecard['failing_items'])}`",
        f"- **Zero-Click Lock:** `morocco_dev_clicks = {scorecard['morocco_dev_clicks']}` (`{'OK' if scorecard['zero_click_lock_ok'] else 'BREACH'}`)",
        f"- **Permanent Persona Lock:** `zero_maya_ok = {scorecard['zero_maya_ok']}`",
        "",
        "## Per-Agent Gate Breakdown (Weights Sum = 1.00)",
        "",
        "| Agent | Weight | Score | Weighted | Status | Key Telemetry |",
        "|---|---:|---:|---:|---|---|",
    ]
    for g in scorecard["gates"]:
        m = g["metrics"]
        if g["agent"] == "Ogilvy":
            note = f"vampires={len(m['vampire_videos'])}, spec={m['product_specificity_pct']}%, drift={m['entertainment_drift_count']}/{m['scheduled_captions_checked']}"
        elif g["agent"] == "MrBeast":
            note = f">=35%={len(m['pages_ge_35pct_target'])}/9, <32%={len(m['pages_below_32pct_warn'])}/9, vel={m['velocity']['latest_day_clicks']}/{m['velocity']['prev_day_clicks']}, dur={m['latest_rendered_duration_s']}s"
        elif g["agent"] == "Berger":
            note = f"trig={m['daily_trigger_pct']}%, prac={m['practical_value_pct']}%, q={m['organic_question_pct']}%, bait={len(m['engagement_bait_violations'])}"
        elif g["agent"] == "McKee":
            note = f"maya={m['maya_detected']}, sched={m['scheduled_pages_covered']}/9, med={m['medical_claim_hits']}, cliche={m['ai_cliche_hits']}, gend={m['gendered_spanish_hits']}"
        elif g["agent"] == "Murch":
            note = f"tail_guard={g['checks']['speech_tail_guard_present']}, lufs={m['tail_fix_lufs']}, zero_aloop={m['receipt_zero_aloop']}, jar={m['official_red_jar_exists']}"
        else:
            note = f"ultra={m['live_ultra_credits_remaining']}cr (ren={m['ultra_renewal_credits']}cr), x{m['max_takes']}/{m['hard_abs_max_credits']}cr, judge={m['blind_carbon_overall_score']}/10, synced={g['checks']['crazy_lab_registry_ledger_synced']}"
        lines.append(
            f"| {g['agent']} | {int(round(g['weight'] * 100))}% | {g['score']:.2f} | {g['weighted_contribution']:.2f} | {g['status']} | {note} |"
        )

    lines.extend(["", "## Top 3 Blockers", ""])
    for idx, item in enumerate(scorecard["top_3_blockers"], start=1):
        lines.append(f"{idx}. **[{item['severity']}] [{item['owner']}] `{item['code']}`** — {item['detail']}")

    lines.extend(["", "## Ranked 18cr (6s@720p) Production Targets", ""])
    for t in scorecard["ranked_18cr_production_targets"][:5]:
        lines.append(
            f"{t['rank']}. **{t['page_key']}** ({t['phone']}, {t['margin_share']}) — "
            f"views_7d={t['views_7d']:,}, hold_3s={t['hold_3s_pct']}%, bio_ctr={t['bio_ctr_pct']}%, "
            f"runway={t['runway_days']}d | `{t['recommendation']}`"
        )

    lines.extend(["", "## All Failing Items", ""])
    if not scorecard["failing_items"]:
        lines.append("- None (100% green across all 6 HQ-2 gates).")
    else:
        for idx, item in enumerate(scorecard["failing_items"], start=1):
            lines.append(f"{idx}. **[{item['severity']}] [{item['owner']}] `{item['code']}`** — {item['detail']}")
    lines.append("")
    return "\n".join(lines)


def render_compact(scorecard: dict[str, Any]) -> str:
    """Render <=15-line ultra-thin receipt for CEO Command Center context."""
    agents_str = " ".join(f"{k[:4]}={v:.1f}" for k, v in scorecard["per_agent_scores"].items())
    targets = ", ".join(f"#{t['rank']} {t['page_key']}" for t in scorecard["ranked_18cr_production_targets"][:2])
    lines = [
        f"HQ-2 SCORECARD: {scorecard['hq2_score']:.2f}/100 | {scorecard['status']} | MA={scorecard['morocco_dev_clicks']} | Maya=0:{scorecard['zero_maya_ok']}",
        f"AGENTS: {agents_str}",
        f"18CR TARGETS: {targets}",
        f"TOP BLOCKERS ({len(scorecard['failing_items'])} total):",
    ]
    for item in scorecard["failing_items"][:5]:
        lines.append(f"  - [{item['severity']}][{item['owner']}] {item['code']}: {item['detail'][:105]}")
    lines.append("FILES: scratch/hq2_daily_scorecard.json | scratch/hq2_daily_scorecard.md")
    return "\n".join(lines[:15])


def run_scorecard(
    repo_root: Path = REPO_ROOT,
    *,
    write_outputs: bool = True,
    gate_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ov = gate_overrides or {}
    gates = [
        ov["Ogilvy"] if "Ogilvy" in ov else evaluate_ogilvy_hook_intent(repo_root),
        ov["MrBeast"] if "MrBeast" in ov else evaluate_mrbeast_retention_pacing(repo_root),
        ov["Berger"] if "Berger" in ov else evaluate_berger_viral_triggers(repo_root),
        ov["McKee"] if "McKee" in ov else evaluate_mckee_story_persona(repo_root),
        ov["Murch"] if "Murch" in ov else evaluate_murch_craft_editing(repo_root),
        ov["Catmull"] if "Catmull" in ov else evaluate_catmull_lab_economics(repo_root),
    ]

    weighted_sum = sum(g["score"] * g["weight"] for g in gates)
    hq2_score = clamp_score(weighted_sum)
    per_agent_scores = {g["agent"]: g["score"] for g in gates}

    all_failing: list[dict[str, Any]] = []
    for g in gates:
        for item in g["failing_items"]:
            all_failing.append(item)
    all_failing.sort(key=lambda it: (SEVERITY_ORDER.get(str(it.get("severity") or "LOW"), 9), str(it.get("owner") or "")))

    ogilvy = next(g for g in gates if g["agent"] == "Ogilvy")
    mrbeast = next(g for g in gates if g["agent"] == "MrBeast")
    mckee = next(g for g in gates if g["agent"] == "McKee")

    zero_click_ok = bool(ogilvy["checks"].get("zero_click_lock_280_verified", False)) and bool(
        mrbeast["checks"].get("zero_click_lock_280_verified", False)
    )
    ma_obs = dict(ogilvy["metrics"].get("morocco_dev_clicks_observed") or {})
    ma_obs.update(mrbeast["metrics"].get("morocco_dev_clicks_observed") or {})
    ma_vals = list(ma_obs.values())
    morocco_clicks = ma_vals[0] if (ma_vals and all(v == ma_vals[0] for v in ma_vals)) else (ma_vals[0] if ma_vals else MOROCCO_DEV_CLICKS_LOCK)

    zero_maya_ok = bool(mckee["checks"].get("zero_maya_hard_veto_passed", False))
    any_veto = any(bool(g.get("veto")) for g in gates)

    vampire_pages = {str(v.get("page_key") or "").lower() for v in (ogilvy["metrics"].get("vampire_videos") or [])}
    runway_receipt = read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    ranked_targets = compute_ranked_18cr_production_targets(runway_receipt, vampire_pages=vampire_pages)

    if (not zero_click_ok) or (not zero_maya_ok) or any_veto:
        overall_status = "CRITICAL_VETO"
    elif hq2_score >= 80.0:
        overall_status = "PASS"
    elif hq2_score >= 55.0:
        overall_status = "WARN"
    else:
        overall_status = "FAIL"

    scorecard: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": _utc_now_iso(),
        "hq2_score": hq2_score,
        "weights_sum": round(sum(GATE_WEIGHTS.values()), 4),
        "status": overall_status,
        "morocco_dev_clicks": morocco_clicks,
        "zero_click_lock_ok": zero_click_ok,
        "zero_maya_ok": zero_maya_ok,
        "per_agent_scores": per_agent_scores,
        "gates": gates,
        "failing_items": all_failing,
        "top_3_blockers": all_failing[:3],
        "ranked_18cr_production_targets": ranked_targets,
    }

    if write_outputs:
        json_out = repo_root / "scratch" / "hq2_daily_scorecard.json"
        md_out = repo_root / "scratch" / "hq2_daily_scorecard.md"
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        md_out.write_text(render_markdown(scorecard), encoding="utf-8")

    return scorecard


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-2 Daily 0-100 Creative Performance Scorecard Runner")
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
