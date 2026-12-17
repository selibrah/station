#!/usr/bin/env python3
"""run_hq1_daily_scorecard.py — Daily 0-100 HQ-1 Performance Scorecard Runner (0 LLM tokens).

Aggregates the 6 deterministic Tier-0 HQ-1 gates:
  - Hormozi  (20%): North-Star, Bio vs DM share, Vampire-Video detection, EV/credit ranking
  - Schwartz (18%): 9/9 m43d awareness-bridge compliance, 0 Maya, LinkTwin custom titles
  - Cialdini (15%): block16 Pinned FAQ, block4 safety, <=60m engagement silence SLA
  - Bezos    (17%): Live 9/9 Bio deployment, OG titles, A/B control hold, <=2-tap bridge
  - Kohavi   (15%): Power/Wilson/SRM, >=25 clicks/arm flip veto, Twyman's Law, 280 Zero-Click Lock
  - Ohno     (15%): Unshipped Muda, block4 retry cap, Sentinel >=88, P4 USB, wifi_on=0, 0 drift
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

from scripts.hq1 import (
    BASELINE_SCORE,
    BASELINE_TIMESTAMP_UTC,
    MOROCCO_DEV_CLICKS_LOCK,
    REPO_ROOT,
    clamp_score,
)
from scripts.hq1.gate_bezos_input_metrics import evaluate_bezos_input_metrics
from scripts.hq1.gate_cialdini_social_proof import evaluate_cialdini_social_proof
from scripts.hq1.gate_hormozi_roi import evaluate_hormozi_roi
from scripts.hq1.gate_kohavi_experiment import evaluate_kohavi_experiment
from scripts.hq1.gate_ohno_andon import evaluate_ohno_andon
from scripts.hq1.gate_schwartz_awareness import evaluate_schwartz_awareness

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _seed_baseline_record() -> dict[str, Any]:
    return {
        "ts_utc": BASELINE_TIMESTAMP_UTC,
        "run_type": "pre_day1_baseline",
        "hq1_score": BASELINE_SCORE,
        "delta_vs_baseline": 0.0,
        "per_agent_scores": {
            "Hormozi": 24.0,
            "Schwartz": 35.0,
            "Cialdini": 22.0,
            "Bezos": 18.0,
            "Kohavi": 40.0,
            "Ohno": 31.0,
        },
        "morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK,
        "note": "Verified pre-Day-1 baseline prior to DAY1-PLUMBING-INFRA-CODE & DAY1-LIVE-BIOS-DMS.",
    }


def ensure_history_seeded_and_append(
    history_path: Path,
    scorecard: dict[str, Any],
    *,
    append: bool = True,
) -> dict[str, Any]:
    """Ensure baseline 28.0 seed exists in JSONL history and optionally append current run."""
    history_path.parent.mkdir(parents=True, exist_ok=True)
    existing_lines: list[dict[str, Any]] = []
    if history_path.is_file():
        for raw in history_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                existing_lines.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    has_baseline = any(
        r.get("ts_utc") == BASELINE_TIMESTAMP_UTC or r.get("run_type") == "pre_day1_baseline"
        for r in existing_lines
    )
    rows_to_write: list[dict[str, Any]] = []
    if not has_baseline:
        seed = _seed_baseline_record()
        rows_to_write.append(seed)
        existing_lines.insert(0, seed)

    entry = {
        "ts_utc": scorecard["generated_at_utc"],
        "run_type": "live_scorecard",
        "hq1_score": scorecard["hq1_score"],
        "delta_vs_baseline": scorecard["delta_vs_baseline"],
        "per_agent_scores": scorecard["per_agent_scores"],
        "failing_items_count": len(scorecard["failing_items"]),
        "morocco_dev_clicks": scorecard["morocco_dev_clicks"],
    }
    if append:
        rows_to_write.append(entry)
        existing_lines.append(entry)

    if rows_to_write:
        mode = "a" if history_path.is_file() and has_baseline else "w"
        payload_rows = rows_to_write if mode == "a" else existing_lines
        with history_path.open(mode, encoding="utf-8") as fh:
            for row in payload_rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    return {
        "history_path": str(history_path),
        "baseline_seeded": True,
        "appended": append,
        "total_history_rows": len(existing_lines),
    }


def render_markdown(scorecard: dict[str, Any]) -> str:
    lines = [
        f"# HQ-1 Daily Performance Scorecard ({scorecard['generated_at_utc']})",
        "",
        f"- **HQ-1 Score:** `{scorecard['hq1_score']:.2f} / 100` (`delta_vs_baseline`: `{scorecard['delta_vs_baseline']:+.2f}` vs `{BASELINE_SCORE}` @ `{BASELINE_TIMESTAMP_UTC}`)",
        f"- **Zero-Click Lock:** `morocco_dev_clicks = {scorecard['morocco_dev_clicks']}` (`{'OK' if scorecard['zero_click_lock_ok'] else 'BREACH'}`)",
        f"- **Status:** `{scorecard['status']}` | **Failing Items:** `{len(scorecard['failing_items'])}`",
        "",
        "## Per-Agent Gate Breakdown",
        "",
        "| Agent | Weight | Score | Weighted | Status | Key Metric |",
        "|---|---:|---:|---:|---|---|",
    ]
    for g in scorecard["gates"]:
        m = g["metrics"]
        if g["agent"] == "Hormozi":
            note = f"${m['current_est_net_comm_150_usd']:,.2f}/${m['target_monthly_net_usd']:,.0f} ({m['target_attainment_pct']}%), vampires={len(m['vampire_videos'])}"
        elif g["agent"] == "Schwartz":
            note = f"bios={m['bios_compliant_count']}/9, lt_titles={m['linktwin_titles_clean_count']}/{m['linktwin_titles_checked']}, maya={m['maya_detected']}"
        elif g["agent"] == "Cialdini":
            note = f"live_pins={m['live_pinned_faqs_deployed']}/9, silence={m['max_reply_silence_min']}m, open_dms={m['unanswered_dms_total']}"
        elif g["agent"] == "Bezos":
            note = f"live_bios={m['live_bios_deployed_count']}/9, og={m['og_titles_clean']}/{m['og_titles_total']}, taps={m['tap_ok_pages']}/9"
        elif g["agent"] == "Kohavi":
            note = f"treat={m['treatment_clicks']}/25, ctrl={m['control_clicks']}/25, flip={m['allow_url_flip']}"
        else:
            note = f"andon={m['andon_cord_pulled']}, sentinel={m['sentinel_health_score']}, muda={m['muda_unshipped_pages']}/9"
        lines.append(
            f"| {g['agent']} | {int(round(g['weight'] * 100))}% | {g['score']:.2f} | {g['weighted_contribution']:.2f} | {g['status']} | {note} |"
        )

    lines.extend(["", "## Failing Items & Assigned Owners", ""])
    if not scorecard["failing_items"]:
        lines.append("- None (100% green across all 6 HQ-1 gates).")
    else:
        for idx, item in enumerate(scorecard["failing_items"], start=1):
            lines.append(f"{idx}. **[{item['severity']}] [{item['owner']}] `{item['code']}`** — {item['detail']}")
    lines.append("")
    return "\n".join(lines)


def render_compact(scorecard: dict[str, Any]) -> str:
    """Render <=15-line ultra-thin receipt for CEO Command Center context."""
    agents_str = " ".join(f"{k[:3]}={v:.1f}" for k, v in scorecard["per_agent_scores"].items())
    lines = [
        f"HQ-1 SCORECARD: {scorecard['hq1_score']:.2f}/100 ({scorecard['delta_vs_baseline']:+.2f} vs {BASELINE_SCORE}) | {scorecard['status']} | MA={scorecard['morocco_dev_clicks']}",
        f"AGENTS: {agents_str}",
        f"TOP BLOCKERS ({len(scorecard['failing_items'])} total):",
    ]
    for item in scorecard["failing_items"][:5]:
        lines.append(f"  - [{item['severity']}][{item['owner']}] {item['code']}: {item['detail'][:110]}")
    lines.append(f"FILES: scratch/hq1_daily_scorecard.json | scratch/hq1_daily_scorecard.md")
    return "\n".join(lines[:15])


def run_scorecard(
    repo_root: Path = REPO_ROOT,
    *,
    append_history: bool = True,
    write_outputs: bool = True,
    gate_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ov = gate_overrides or {}
    gates = [
        ov["Hormozi"] if "Hormozi" in ov else evaluate_hormozi_roi(repo_root),
        ov["Schwartz"] if "Schwartz" in ov else evaluate_schwartz_awareness(repo_root),
        ov["Cialdini"] if "Cialdini" in ov else evaluate_cialdini_social_proof(repo_root),
        ov["Bezos"] if "Bezos" in ov else evaluate_bezos_input_metrics(repo_root),
        ov["Kohavi"] if "Kohavi" in ov else evaluate_kohavi_experiment(repo_root),
        ov["Ohno"] if "Ohno" in ov else evaluate_ohno_andon(repo_root),
    ]

    weighted_sum = sum(g["score"] * g["weight"] for g in gates)
    hq1_score = clamp_score(weighted_sum)
    delta_vs_baseline = round(hq1_score - BASELINE_SCORE, 2)
    per_agent_scores = {g["agent"]: g["score"] for g in gates}

    all_failing: list[dict[str, Any]] = []
    for g in gates:
        for item in g["failing_items"]:
            all_failing.append(item)
    all_failing.sort(key=lambda it: (SEVERITY_ORDER.get(str(it.get("severity") or "LOW"), 9), str(it.get("owner") or "")))

    kohavi = next(g for g in gates if g["agent"] == "Kohavi")
    zero_click_ok = bool(kohavi["checks"].get("zero_click_lock_280_verified", False))
    ma_vals = list((kohavi["metrics"].get("morocco_dev_clicks_observed") or {}).values())
    morocco_clicks = ma_vals[0] if (ma_vals and all(v == ma_vals[0] for v in ma_vals)) else (ma_vals[0] if ma_vals else MOROCCO_DEV_CLICKS_LOCK)

    overall_status = "CRITICAL_VETO" if not zero_click_ok else ("PASS" if hq1_score >= 80.0 else ("WARN" if hq1_score >= 45.0 else "FAIL"))

    scorecard: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": _utc_now_iso(),
        "hq1_score": hq1_score,
        "baseline_score": BASELINE_SCORE,
        "baseline_ts_utc": BASELINE_TIMESTAMP_UTC,
        "delta_vs_baseline": delta_vs_baseline,
        "status": overall_status,
        "morocco_dev_clicks": morocco_clicks,
        "zero_click_lock_ok": zero_click_ok,
        "per_agent_scores": per_agent_scores,
        "gates": gates,
        "failing_items": all_failing,
        "top_3_blockers": all_failing[:3],
    }

    if write_outputs:
        hist_info = ensure_history_seeded_and_append(
            repo_root / "data" / "hq1_scorecard_history.jsonl",
            scorecard,
            append=append_history,
        )
        scorecard["history"] = hist_info

        json_out = repo_root / "scratch" / "hq1_daily_scorecard.json"
        md_out = repo_root / "scratch" / "hq1_daily_scorecard.md"
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(scorecard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        md_out.write_text(render_markdown(scorecard), encoding="utf-8")

    return scorecard


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-1 Daily 0-100 Performance Scorecard Runner")
    ap.add_argument("--json", action="store_true", help="Print JSON scorecard to stdout")
    ap.add_argument("--markdown", action="store_true", help="Print Markdown scorecard to stdout")
    ap.add_argument("--compact", action="store_true", help="Print <=15-line ultra-thin CEO summary")
    ap.add_argument("--no-append", action="store_true", help="Do not append run to data/hq1_scorecard_history.jsonl")
    args = ap.parse_args()

    scorecard = run_scorecard(append_history=not args.no_append, write_outputs=True)

    if args.json:
        print(json.dumps(scorecard, indent=2, ensure_ascii=False))
    elif args.markdown:
        print(render_markdown(scorecard))
    else:
        print(render_compact(scorecard))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
