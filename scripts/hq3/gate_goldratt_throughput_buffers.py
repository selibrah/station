#!/usr/bin/env python3
"""gate_goldratt_throughput_buffers.py — Tier-0 Eliyahu Goldratt TOC Throughput & Buffer Gate (16%)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import GATE_WEIGHTS, REPO_ROOT, build_gate_result, clamp_score, read_json, read_text

FLOW_MAX_SUBMITS_PER_DAY = 8
FLOW_MAX_SUBMITS_PER_SESSION = 3
FLOW_MIN_COOLDOWN_SEC = 120
MIN_PAGE_RUNWAY_DAYS = 3.0
YELLOW_PAGE_RUNWAY_DAYS = 4.5
JAN_VAULT_TARGET_CREDITS = 4400
X4_MIN_HARD_MAX_CREDITS = 180


def _inspect_clean_flow_driver(driver_text: str) -> dict[str, Any]:
    """Read Flow driver capability limits without importing or executing browser code."""
    m_def = re.search(r"DEFAULT_MAX_CREDITS\s*=\s*(\d+)", driver_text)
    m_hard = re.search(r"HARD_ABS_MAX_CREDITS\s*=\s*(\d+)", driver_text)
    supports_takes = ("--takes" in driver_text) and ("takes" in driver_text)
    default_max = int(m_def.group(1)) if m_def else 24
    hard_max = int(m_hard.group(1)) if m_hard else 45
    return {
        "default_max_credits": default_max,
        "hard_abs_max_credits": hard_max,
        "supports_x4_takes": supports_takes and hard_max >= X4_MIN_HARD_MAX_CREDITS,
    }


def evaluate_goldratt_throughput_buffers(
    repo_root: Path = REPO_ROOT,
    *,
    flow_balance: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    lab_registry: dict[str, Any] | None = None,
    flow_driver_text: str | None = None,
    toc_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fb = flow_balance if flow_balance is not None else read_json(repo_root / "scratch" / "live_flow_balance_20261216_1545z.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    reg = lab_registry if lab_registry is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    drv_txt = flow_driver_text if flow_driver_text is not None else read_text(repo_root / "scripts" / "clean_flow_single_clip.py", "")
    ov = toc_overrides or {}

    drv = _inspect_clean_flow_driver(drv_txt)
    supports_x4 = bool(ov.get("supports_x4_takes", drv["supports_x4_takes"]))
    hard_max_cr = int(ov.get("hard_abs_max_credits", drv["hard_abs_max_credits"]))

    live_credits = int(ov.get("live_credits_remaining", fb.get("live_credits_remaining", 11604) or 0))
    days_left = float(ov.get("days_until_reset", fb.get("days_until_reset_approx", 13.17) or 13.17))
    daily_burn_needed = round(live_credits / max(days_left, 0.1), 2)

    submits_today = int(ov.get("flow_submits_today", 0))
    submits_session = int(ov.get("flow_submits_session", 0))
    cooldown_sec = int(ov.get("flow_cooldown_sec", FLOW_MIN_COOLDOWN_SEC))

    ranked_pages = ((rr.get("task2_fleet_runway_and_18cr_targets") or {}).get("ranked_9_active_pages") or [])
    page_runways: list[dict[str, Any]] = []
    if "page_runways" in ov:
        page_runways = list(ov["page_runways"])
    else:
        for r in ranked_pages:
            if isinstance(r, dict) and r.get("page_key"):
                page_runways.append(
                    {"page_key": str(r["page_key"]).lower(), "runway_days": float(r.get("runway_days") or 0.0)}
                )

    min_runway = min((p["runway_days"] for p in page_runways), default=0.0)
    yellow_pages = [p["page_key"] for p in page_runways if p["runway_days"] < YELLOW_PAGE_RUNWAY_DAYS]
    red_pages = [p["page_key"] for p in page_runways if p["runway_days"] < MIN_PAGE_RUNWAY_DAYS]

    jan_vault_harvested = int(ov.get("jan_vault_credits_harvested", 0))
    reg_budget_total = int(ov.get("registry_credit_budget_total", reg.get("credit_budget_total", 480) or 0))

    max_daily_cr_at_current_driver = FLOW_MAX_SUBMITS_PER_DAY * hard_max_cr
    feasible_before_reset = (max_daily_cr_at_current_driver * days_left) >= live_credits

    failing_items: list[dict[str, Any]] = []
    veto = False

    drum_ok = (submits_today <= FLOW_MAX_SUBMITS_PER_DAY) and (submits_session <= FLOW_MAX_SUBMITS_PER_SESSION) and (cooldown_sec >= FLOW_MIN_COOLDOWN_SEC)
    if not drum_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GLD-DRUM-BREACH",
                "severity": "CRITICAL",
                "owner": "Goldratt",
                "detail": f"Flow Drum anti-bot limit breached: submits_today={submits_today}/8, session={submits_session}/3, cooldown={cooldown_sec}s/120s.",
            }
        )

    if page_runways and red_pages:
        veto = True
        failing_items.append(
            {
                "code": "VETO-GLD-RUNWAY-EXHAUSTION",
                "severity": "CRITICAL",
                "owner": "Goldratt",
                "detail": f"Page runway below {MIN_PAGE_RUNWAY_DAYS}d floor on: {', '.join(red_pages)} (min={min_runway:.2f}d).",
            }
        )

    drum_pts = 25.0 if drum_ok else 0.0
    x4_pts = 20.0 if supports_x4 else 5.0
    if not supports_x4:
        failing_items.append(
            {
                "code": "FLOW_X4_DRIVER_NOT_UPGRADED",
                "severity": "HIGH",
                "owner": "Goldratt",
                "detail": f"clean_flow_single_clip.py capped at HARD_ABS_MAX_CREDITS={hard_max_cr} (1x); max 8/d = {max_daily_cr_at_current_driver} cr/d vs {daily_burn_needed} cr/d needed to deploy {live_credits} cr before Dec 29.",
            }
        )

    if not page_runways:
        buf_pts = 15.0
    elif red_pages:
        buf_pts = 0.0
    elif yellow_pages:
        buf_pts = 20.0
        failing_items.append(
            {
                "code": "RUNWAY_YELLOW_BUFFER_LT_4_5D",
                "severity": "MEDIUM",
                "owner": "Goldratt",
                "detail": f"Pages below 4.5d yellow buffer ({', '.join(yellow_pages)}; min={min_runway:.2f}d); queue refill before dipping <3.0d.",
            }
        )
    else:
        buf_pts = 25.0

    if jan_vault_harvested >= JAN_VAULT_TARGET_CREDITS:
        vault_pts = 15.0
    else:
        vault_pts = 8.0
        failing_items.append(
            {
                "code": "JAN_2027_VAULT_BUFFER_UNHARVESTED",
                "severity": "MEDIUM",
                "owner": "Goldratt",
                "detail": f"Jan 2027 Vault Buffer harvested={jan_vault_harvested}/{JAN_VAULT_TARGET_CREDITS} cr (~120-130 disk clips pending Dec 16-29 x4 runs).",
            }
        )

    feas_pts = 15.0 if (feasible_before_reset and reg_budget_total == live_credits) else (8.0 if feasible_before_reset else 4.0)
    if reg_budget_total != live_credits:
        failing_items.append(
            {
                "code": "STALE_480CR_LEDGER_DRIFT",
                "severity": "LOW",
                "owner": "Goldratt",
                "detail": f"crazy_growth_lab_registry.json credit_budget_total={reg_budget_total} vs live Ultra balance={live_credits} cr.",
            }
        )

    score = 0.0 if veto else clamp_score(drum_pts + x4_pts + buf_pts + vault_pts + feas_pts)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    checks = {
        "flow_drum_8_per_day_safe": drum_ok,
        "flow_x4_driver_upgraded": supports_x4,
        "all_pages_runway_ge_3d": len(red_pages) == 0,
        "jan2027_vault_4400cr_harvested": jan_vault_harvested >= JAN_VAULT_TARGET_CREDITS,
        "dec29_burn_feasible_before_reset": feasible_before_reset,
    }
    metrics = {
        "live_credits_remaining": live_credits,
        "days_until_reset": days_left,
        "required_daily_burn_cr": daily_burn_needed,
        "flow_driver_hard_max_credits": hard_max_cr,
        "flow_driver_supports_x4": supports_x4,
        "max_daily_cr_current_driver": max_daily_cr_at_current_driver,
        "min_page_runway_days": round(min_runway, 2),
        "yellow_buffer_pages": yellow_pages,
        "red_buffer_pages": red_pages,
        "jan_vault_credits_harvested": jan_vault_harvested,
        "jan_vault_target_credits": JAN_VAULT_TARGET_CREDITS,
        "registry_budget_total": reg_budget_total,
    }
    return build_gate_result(
        agent="Goldratt",
        gate_id="gate_goldratt_throughput_buffers",
        weight=GATE_WEIGHTS["Goldratt"],
        score=score,
        status=status,
        checks=checks,
        failing_items=failing_items,
        metrics=metrics,
        veto=veto,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-3 Goldratt TOC Throughput & Buffers Tier-0 Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_goldratt_throughput_buffers(REPO_ROOT)
    print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"Goldratt={res['score']:.2f} ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
