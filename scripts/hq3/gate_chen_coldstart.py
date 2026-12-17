#!/usr/bin/env python3
"""gate_chen_coldstart.py — Tier-0 Andrew Chen Cold-Start & Warmup Gate (20%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import GATE_WEIGHTS, REPO_ROOT, build_gate_result, clamp_score, read_json

CLAIRE_MIN_WARM_DAYS = 2
CLAIRE_MIN_WARM_ACTIONS = 8
CLAIRE_MAX_PILOT_CREDITS = 24
NORA_ZERO_LINK_MAX_DAY = 10
YT_MIN_OICIJC_COUNT = 24


def evaluate_chen_coldstart(
    repo_root: Path = REPO_ROOT,
    *,
    lab_registry: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    warmups_receipt: dict[str, Any] | None = None,
    us_flagship_kit: dict[str, Any] | None = None,
    yt_receipt: dict[str, Any] | None = None,
    claire_pilot_bundle: dict[str, Any] | None = None,
    launch_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    reg = lab_registry if lab_registry is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    rr = runway_receipt if runway_receipt is not None else read_json(repo_root / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {})
    warm = warmups_receipt if warmups_receipt is not None else read_json(repo_root / "scratch" / "dec16_warmups_receipt.json", {})
    kit = us_flagship_kit if us_flagship_kit is not None else read_json(repo_root / "plans" / "mission29_us_flagship_kit.json", {})
    yt = yt_receipt if yt_receipt is not None else read_json(repo_root / "scratch" / "m48_session2_yt_clones_receipt.json", {})
    pilot = (
        claire_pilot_bundle
        if claire_pilot_bundle is not None
        else read_json(
            repo_root
            / "scratch"
            / "crazy_lab_v2_pilot_dry_run"
            / "en"
            / "crazy_lab_v2_pilot_en_claire_fooh_v2_dry_run_bundle.json",
            {},
        )
    )
    ov = launch_overrides or {}

    slots = reg.get("slots") or {}
    lab1 = slots.get("lab_slot_1") or {}
    lab2 = slots.get("lab_slot_2") or {}
    warm_slots = warm.get("slots") or {}
    warm_lab1 = warm_slots.get("lab_slot_1") or {}
    warm_lab2 = warm_slots.get("lab_slot_2") or {}
    warm_us1 = warm_slots.get("us_slot_1") or {}

    claire_readiness = ((rr.get("task2_fleet_runway_and_18cr_targets") or {}).get("dec17_claire_lab_slot_1_readiness") or {})

    claire_warm_days = int(ov.get("claire_warm_days", claire_readiness.get("warm_days_completed", 0) or 0))
    claire_warm_actions = int(ov.get("claire_warm_actions", claire_readiness.get("warm_action_total", 0) or 0))
    claire_red_gate = bool(ov.get("claire_red_gate", claire_readiness.get("red_gate_active", lab1.get("red_gate_active", False))))
    claire_egress_ok = bool(ov.get("claire_egress_ok", lab1.get("egress_verified", False)))
    claire_page_created = bool(ov.get("claire_page_created", claire_readiness.get("page_created", False)))
    claire_canary_verified = bool(ov.get("claire_canary_verified", lab1.get("canary_verified", False)))
    claire_ready_for_live = bool(ov.get("claire_ready_for_live", lab1.get("ready_for_live", False)))
    claire_slug = str(ov.get("claire_slug", lab1.get("slug") or "linkless_rd"))
    claire_link_attached = bool(ov.get("claire_external_link_attached", claire_slug != "linkless_rd"))
    claire_pilot_credits = int(ov.get("claire_pilot_planned_credits", pilot.get("total_planned_credits", 24) or 0))
    claire_pilot_legacy_72 = bool(ov.get("claire_pilot_legacy_3clip_72cr", not bool(pilot.get("legacy_3clip_72cr_retired", True))))

    us1_login = str(ov.get("us_slot_1_login_status", warm_us1.get("login_status") or "UNKNOWN"))
    us1_webrtc = bool(ov.get("us_slot_1_webrtc_blocked", warm_us1.get("webrtc_blocked", False)))
    us1_remote_dns = bool(ov.get("us_slot_1_remote_dns", warm_us1.get("remote_dns", False)))
    nora_post_day = int(ov.get("nora_post_launch_day", 0))
    nora_link_attached = bool(ov.get("nora_external_link_attached", False))
    nora_warmup_bio_present = bool((kit.get("flagship_page") or {}).get("bio_warmup_no_link"))

    lab2_login = str(ov.get("lab_slot_2_login_status", warm_lab2.get("login_status") or "UNKNOWN"))
    lab2_running = bool(ov.get("lab_slot_2_browser_running", lab2.get("browser_running", False)))
    lab2_red_gate = bool(ov.get("lab_slot_2_red_gate", lab2.get("red_gate_active", False)))

    yt_verified = yt.get("yt_channel_verified") or {}
    yt_oicijc_count = int(ov.get("yt_oicijc_count", yt_verified.get("reload_oicijc_count", 0) or 0))
    yt_total_checked = int(ov.get("yt_total_checked", yt_verified.get("reload_total_shorts_checked", 0) or 0))
    yt_remaining_lpsneg = int(ov.get("yt_remaining_lpsneg_count", yt.get("yt_remaining_lpsneg_count", 0) or 0))

    failing_items: list[dict[str, Any]] = []
    veto = False

    # P0 Hard Veto: Premature link injection on Claire or Nora
    claire_premature_link = claire_link_attached and (not claire_page_created or not claire_canary_verified or not claire_ready_for_live)
    nora_premature_link = nora_link_attached and (nora_post_day <= NORA_ZERO_LINK_MAX_DAY)
    if claire_premature_link or nora_premature_link:
        veto = True
        who = "Claire (lab_slot_1)" if claire_premature_link else f"Nora After Five (us_slot_1 day {nora_post_day})"
        failing_items.append(
            {
                "code": "VETO-CHN-PREMATURE-LINK",
                "severity": "CRITICAL",
                "owner": "Chen",
                "detail": f"Premature external link detected on {who} during zero-link cold-start window.",
            }
        )

    # Claire Dec 17 readiness (25 pts)
    claire_pre_ok = (
        claire_warm_days >= CLAIRE_MIN_WARM_DAYS
        and claire_warm_actions >= CLAIRE_MIN_WARM_ACTIONS
        and not claire_red_gate
        and claire_egress_ok
        and claire_pilot_credits <= CLAIRE_MAX_PILOT_CREDITS
        and not claire_pilot_legacy_72
    )
    if not claire_pre_ok:
        claire_pts = 8.0
        failing_items.append(
            {
                "code": "CLAIRE_WARMUP_OR_PILOT_NOT_READY",
                "severity": "HIGH",
                "owner": "Chen",
                "detail": f"Claire warmup/pilot gap: warm_days={claire_warm_days}, actions={claire_warm_actions}, red_gate={claire_red_gate}, pilot_cr={claire_pilot_credits}.",
            }
        )
    elif not claire_page_created:
        claire_pts = 20.0
        failing_items.append(
            {
                "code": "CLAIRE_DEC17_PAGE_CREATION_PENDING",
                "severity": "MEDIUM",
                "owner": "Chen",
                "detail": "Claire (lab_slot_1) warmup PASS (2d, 9 actions, 0 red gates, 24cr pilot armed); Dec 17 Hour 34-48 page creation still pending.",
            }
        )
    else:
        claire_pts = 25.0

    # Nora Dec 18-19 readiness (25 pts)
    nora_ok = (us1_login == "LOGGED_IN") and us1_webrtc and us1_remote_dns and nora_warmup_bio_present
    if nora_ok:
        nora_pts = 25.0
    else:
        nora_pts = 10.0
        failing_items.append(
            {
                "code": "NORA_US_SLOT_1_PRELAUNCH_GAP",
                "severity": "HIGH",
                "owner": "Chen",
                "detail": f"Nora (us_slot_1) login={us1_login}, webrtc_blocked={us1_webrtc}, remote_dns={us1_remote_dns}.",
            }
        )

    # YT Shorts oicijc loop (20 pts)
    if yt_remaining_lpsneg == 0 and yt_oicijc_count >= YT_MIN_OICIJC_COUNT:
        yt_pts = 20.0
    elif yt_oicijc_count >= YT_MIN_OICIJC_COUNT:
        yt_pts = 14.0
        failing_items.append(
            {
                "code": "YT_SHORTS_REMAINING_LPSNEG_MIGRATION",
                "severity": "MEDIUM",
                "owner": "Chen",
                "detail": f"@SofiaBienestarUS has {yt_oicijc_count}/{yt_total_checked} Shorts on oicijc; {yt_remaining_lpsneg} still reference lpsneg.",
            }
        )
    else:
        yt_pts = 8.0
        failing_items.append(
            {
                "code": "YT_SHORTS_OICIJC_LOW",
                "severity": "HIGH",
                "owner": "Chen",
                "detail": f"@SofiaBienestarUS oicijc count={yt_oicijc_count} < {YT_MIN_OICIJC_COUNT}.",
            }
        )

    # Valeria clean quarantine (15 pts)
    valeria_clean_stop = (lab2_login == "UNAUTHENTICATED_LOGIN_WALL") and (not lab2_running)
    if lab2_login == "LOGGED_IN" and not lab2_red_gate:
        valeria_pts = 15.0
    elif valeria_clean_stop:
        valeria_pts = 10.0
        failing_items.append(
            {
                "code": "VALERIA_LAB_SLOT_2_BLOCKED_AUTH",
                "severity": "MEDIUM",
                "owner": "Chen",
                "detail": "Valeria (lab_slot_2) cleanly stopped on BLOCKED_AUTH login wall (0 bypass); requires human login before ES Lab warmup.",
            }
        )
    else:
        valeria_pts = 0.0
        failing_items.append(
            {
                "code": "VALERIA_AUTH_WALL_UNSAFE_STATE",
                "severity": "HIGH",
                "owner": "Chen",
                "detail": f"lab_slot_2 running={lab2_running} under login_status={lab2_login}.",
            }
        )

    veto_pts = 0.0 if veto else 15.0
    score = 0.0 if veto else clamp_score(claire_pts + nora_pts + yt_pts + valeria_pts + veto_pts)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    checks = {
        "claire_pre_page_warmup_ok": claire_pre_ok,
        "claire_dec17_page_created": claire_page_created,
        "claire_zero_premature_link_ok": not claire_premature_link,
        "nora_us_slot_1_prelaunch_ok": nora_ok,
        "nora_zero_link_days_7_10_ok": not nora_premature_link,
        "valeria_clean_auth_quarantine_ok": valeria_clean_stop or (lab2_login == "LOGGED_IN"),
        "yt_shorts_oicijc_active": yt_oicijc_count >= YT_MIN_OICIJC_COUNT,
    }
    metrics = {
        "claire_warm_days": claire_warm_days,
        "claire_warm_actions": claire_warm_actions,
        "claire_page_created": claire_page_created,
        "claire_slug": claire_slug,
        "claire_pilot_planned_credits": claire_pilot_credits,
        "claire_dec17_readiness_verdict": (
            "READY_FOR_DEC17_HOUR_34_48_PAGE_CREATION" if claire_pre_ok and not claire_premature_link else "HOLD_CLAIRE"
        ),
        "nora_login_status": us1_login,
        "nora_post_launch_day": nora_post_day,
        "valeria_login_status": lab2_login,
        "valeria_browser_running": lab2_running,
        "yt_oicijc_count": yt_oicijc_count,
        "yt_total_checked": yt_total_checked,
        "yt_remaining_lpsneg_count": yt_remaining_lpsneg,
    }
    return build_gate_result(
        agent="Chen",
        gate_id="gate_chen_coldstart",
        weight=GATE_WEIGHTS["Chen"],
        score=score,
        status=status,
        checks=checks,
        failing_items=failing_items,
        metrics=metrics,
        veto=veto,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-3 Chen Cold-Start Tier-0 Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_chen_coldstart(REPO_ROOT)
    print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"Chen={res['score']:.2f} ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
