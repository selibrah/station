#!/usr/bin/env python3
"""Comprehensive unit tests for the HQ-1 Executable Engine (6 Tier-0 Gates + Daily Scorecard Runner)."""
from __future__ import annotations

import copy
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.hq1 import ACTIVE_FB_PAGES, BASELINE_SCORE, GATE_WEIGHTS, MOROCCO_DEV_CLICKS_LOCK, read_json
from scripts.hq1.gate_bezos_input_metrics import evaluate_bezos_input_metrics
from scripts.hq1.gate_cialdini_social_proof import evaluate_cialdini_social_proof
from scripts.hq1.gate_hormozi_roi import evaluate_hormozi_roi
from scripts.hq1.gate_kohavi_experiment import check_srm_chi2, evaluate_kohavi_experiment, two_proportion_z_test, wilson_ci
from scripts.hq1.gate_ohno_andon import evaluate_ohno_andon
from scripts.hq1.gate_schwartz_awareness import evaluate_schwartz_awareness
from scripts.hq1.run_hq1_daily_scorecard import render_compact, render_markdown, run_scorecard


def _clean_linktwin_slugs() -> dict[str, dict]:
    up = read_json(REPO_ROOT / "plans" / "m43d_ready_cta_upgrades.json", {})
    slugs: dict[str, dict] = {}
    for pk, entry in (up.get("fb_pages") or {}).items():
        is_es_target = pk == "marisol"
        path = "/-/es/dp/B0GSP9ZCBF" if is_es_target else "/dp/B0GSP9ZCBF"
        for kind in ("bio_slug", "dm_slug"):
            sl = str(entry[kind]).lower()
            slugs[sl] = {
                "alias": sl,
                "longurl": f"https://www.amazon.com{path}?maas=1&aa_creativeid={entry['aa_creativeid']}",
                "custom_title": f"Rootation Berberine Gummies — {pk}",
                "title": f"Rootation Berberine Gummies — {pk}",
                "bridge_page": 0,
                "bridge_auto_redirect": 1,
                "type": "splash",
            }
    return slugs


# ---------------------------------------------------------------------------
# 1. Hormozi Gate (20%)
# ---------------------------------------------------------------------------

def test_hormozi_flags_carlos_vampire_video_and_ranks_zero_credit_first():
    res = evaluate_hormozi_roi(REPO_ROOT)
    assert res["agent"] == "Hormozi"
    assert res["weight"] == pytest.approx(0.20)
    codes = {i["code"] for i in res["failing_items"]}
    assert "VAMPIRE_VIDEO_LOW_ATC" in codes
    vampires = res["metrics"]["vampire_videos"]
    assert any(v["page_key"] == "carlos" and v["atc_pct"] < 6.0 for v in vampires)
    ranked = res["metrics"]["ranked_hq1_tasks"]
    assert ranked[0]["task_id"] == "option_d_fb_bio_150_plumbing_unlock"
    assert ranked[0]["credits"] == 0
    assert ranked[-1]["verdict"] == "KILL"


def test_hormozi_pass_case_when_north_star_healthy_and_no_vampire():
    wf = {
        "waterfall": {"est_net_comm_150_usd": 42000.0, "lens_orders": 600, "orders_needed_40k_net": 576},
        "per_page": [
            {"page_key": "sofia", "bio_ext_clicks": 900, "dm_ext_clicks": 20, "visits": 10000, "bio_ctr_pct": 6.5, "lens_clicks": 800, "lens_atc": 140},
            {"page_key": "marisol", "bio_ext_clicks": 300, "dm_ext_clicks": 5, "visits": 5000, "bio_ctr_pct": 4.2, "lens_clicks": 250, "lens_atc": 40},
        ],
    }
    res = evaluate_hormozi_roi(
        REPO_ROOT,
        waterfall=wf,
        forensic={},
        strategy={"north_star_baseline": {"target_monthly_net_usd": 40000.0, "channel_revenue_share": {"bio_click_share_pct": 97.4, "dm_click_share_pct": 2.6}}},
        live_bios_receipt={"bios_deployed_count": 9},
    )
    assert res["status"] == "PASS"
    assert res["score"] == 100.0
    assert res["metrics"]["vampire_videos"] == []


# ---------------------------------------------------------------------------
# 2. Schwartz Gate (18%)
# ---------------------------------------------------------------------------

def test_schwartz_real_m43d_and_day1_after_clean():
    res = evaluate_schwartz_awareness(REPO_ROOT)
    assert res["agent"] == "Schwartz"
    assert res["metrics"]["bios_compliant_count"] == 9
    assert res["metrics"]["maya_detected"] is False
    assert res["metrics"]["linktwin_titles_clean_count"] == res["metrics"]["linktwin_titles_checked"]
    assert res["status"] == "PASS"


def test_schwartz_catches_amazon_generic_title_banned_claims_and_maya():
    up = copy.deepcopy(read_json(REPO_ROOT / "plans" / "m43d_ready_cta_upgrades.json", {}))
    slugs = _clean_linktwin_slugs()

    # Case A: generic Amazon.com title + banned medical claim + banned CTA
    up["fb_pages"]["sofia"]["upgraded_bio_text"] = "Sofía: cura diabetes hoy! Comenta PRECIO en Amazon"
    slugs["npgjdi"]["custom_title"] = ""
    slugs["npgjdi"]["title"] = "Amazon.com"

    res_a = evaluate_schwartz_awareness(REPO_ROOT, upgrades=up, linktwin_slugs=slugs, roster_pages=list(ACTIVE_FB_PAGES))
    codes_a = {i["code"] for i in res_a["failing_items"]}
    assert "BIO_AWARENESS_DEFECT" in codes_a
    assert "GENERIC_OR_BROKEN_LINKTWIN_TITLE" in codes_a
    sofia_issues = res_a["metrics"]["bio_details"]["sofia"]["issues"]
    assert "medical_or_weight_loss_claim" in sofia_issues
    assert "banned_dm_bait_cta" in sofia_issues

    # Case B: MAYA persona contamination triggers hard veto score=0
    up_maya = copy.deepcopy(read_json(REPO_ROOT / "plans" / "m43d_ready_cta_upgrades.json", {}))
    up_maya["fb_pages"]["maya"] = up_maya["fb_pages"]["grace"]
    res_maya = evaluate_schwartz_awareness(REPO_ROOT, upgrades=up_maya, linktwin_slugs=_clean_linktwin_slugs(), roster_pages=list(ACTIVE_FB_PAGES) + ["maya"])
    assert res_maya["veto"] is True
    assert res_maya["score"] == 0.0
    assert any(i["code"] == "MAYA_PERSONA_CONTAMINATION" for i in res_maya["failing_items"])


# ---------------------------------------------------------------------------
# 3. Cialdini Gate (15%)
# ---------------------------------------------------------------------------

def test_cialdini_flags_silence_and_unshipped_pins_and_catches_banned_cta():
    res_live = evaluate_cialdini_social_proof(REPO_ROOT)
    assert res_live["metrics"]["block16_pinned_faq_passed"] == 9
    assert res_live["metrics"]["block4_replies_safe"] == 9
    codes = {i["code"] for i in res_live["failing_items"]}
    assert "ENGAGEMENT_SILENCE_SLA_BREACH" in codes
    assert "LIVE_PINNED_FAQ_NOT_DEPLOYED" in codes

    # Banned CTA inside block4 reply template
    bad_up = copy.deepcopy(read_json(REPO_ROOT / "plans" / "m43d_ready_cta_upgrades.json", {}))
    bad_up["fb_pages"]["ray"]["upgraded_block4_public_replies"]["c2dm_queued_false"][0] = "Comment LINK for bottle!"
    res_bad = evaluate_cialdini_social_proof(
        REPO_ROOT,
        upgrades=bad_up,
        sentinel_status={"unanswered_dms_total": 0, "incidents": [], "phones": [{"engagement_24h": {"marisol": {"last_reply_age_min": 12.0}}}]},
        live_bios_receipt={"pinned_faqs_deployed_count": 9},
    )
    assert any(i["code"] == "UNSAFE_BLOCK4_REPLY_TEMPLATE" for i in res_bad["failing_items"])

    # Clean pass case
    res_pass = evaluate_cialdini_social_proof(
        REPO_ROOT,
        sentinel_status={"unanswered_dms_total": 0, "incidents": [], "phones": [{"engagement_24h": {"marisol": {"last_reply_age_min": 15.0}}}]},
        live_bios_receipt={"pinned_faqs_deployed_count": 9},
    )
    assert res_pass["status"] == "PASS"
    assert res_pass["score"] == 100.0


# ---------------------------------------------------------------------------
# 4. Bezos Gate (17%)
# ---------------------------------------------------------------------------

def test_bezos_flags_unshipped_bios_blocks_premature_control_flip_and_passes_when_shipped():
    # Unshipped state fixture must trigger CRITICAL UNSHIPPED_LIVE_FB_BIOS
    res_unshipped = evaluate_bezos_input_metrics(REPO_ROOT, live_bios_receipt={})
    assert res_unshipped["metrics"]["live_bios_deployed_count"] == 0
    assert res_unshipped["metrics"]["og_titles_clean"] == 18
    assert res_unshipped["checks"]["ab_control_hold_respected"] is True
    assert any(i["code"] == "UNSHIPPED_LIVE_FB_BIOS" for i in res_unshipped["failing_items"])

    # Phase-2 real receipt schema ('bios_deployed' dict + '9/9' fraction string)
    res_v2 = evaluate_bezos_input_metrics(
        REPO_ROOT,
        linktwin_slugs=_clean_linktwin_slugs(),
        live_bios_receipt={
            "bios_deployed_count": "9/9",
            "bios_deployed": {pk: {"status": "DEPLOYED_AND_RELOAD_VERIFIED"} for pk in ACTIVE_FB_PAGES},
        },
        ab_eval={"decision": {"verdict": "HOLD_COLLECTING_DATA"}},
    )
    assert res_v2["metrics"]["live_bios_deployed_count"] == 9
    assert res_v2["status"] == "PASS"
    assert res_v2["score"] == 100.0

    # Prematurely flip elena control URL while A/B is HOLD
    bad_slugs = _clean_linktwin_slugs()
    bad_slugs["npgjdi"]["longurl"] = "https://www.amazon.com/-/es/dp/B0GSP9ZCBF?maas=1"
    res_flip = evaluate_bezos_input_metrics(
        REPO_ROOT,
        linktwin_slugs=bad_slugs,
        live_bios_receipt={"pages": {pk: True for pk in ACTIVE_FB_PAGES}},
        ab_eval={"decision": {"verdict": "HOLD_COLLECTING_DATA"}},
    )
    assert res_flip["veto"] is True
    assert res_flip["status"] == "FAIL"
    assert any(i["code"] == "PREMATURE_AB_CONTROL_FLIP" for i in res_flip["failing_items"])

    # Full pass when 9/9 live deployed & clean
    res_pass = evaluate_bezos_input_metrics(
        REPO_ROOT,
        linktwin_slugs=_clean_linktwin_slugs(),
        live_bios_receipt={"pages": {pk: {"bio_deployed": True} for pk in ACTIVE_FB_PAGES}},
        ab_eval={"decision": {"verdict": "HOLD_COLLECTING_DATA"}},
    )
    assert res_pass["status"] == "PASS"
    assert res_pass["score"] == 100.0


# ---------------------------------------------------------------------------
# 5. Kohavi Gate (15%)
# ---------------------------------------------------------------------------

def test_kohavi_blocks_underpowered_flip_and_zero_click_drift_and_passes_powered_lift():
    rate, lo, hi = wilson_ci(10, 40)
    assert rate == 25.0
    assert 0.0 < lo < rate < hi < 100.0
    z, p = two_proportion_z_test(24, 60, 10, 60)
    assert z is not None and p is not None and p < 0.01
    assert check_srm_chi2(1, 0)["status"] == "INSUFFICIENT_N"

    # Live state: Marisol=1, Elena=0, Hector=0 -> flip blocked, morocco_dev_clicks=280 OK
    res_live = evaluate_kohavi_experiment(REPO_ROOT)
    assert res_live["checks"]["zero_click_lock_280_verified"] is True
    assert res_live["checks"]["allow_url_flip"] is False
    assert any(i["code"] == "AB_UNDERPOWERED_HOLD" for i in res_live["failing_items"])

    # Zero-click breach -> immediate CRITICAL veto score 0
    res_breach = evaluate_kohavi_experiment(
        REPO_ROOT,
        ab_eval={"morocco_dev_clicks_global": 281, "arms": {"marisol": {"clicks_since_start": 30, "lens_atc": 12}, "elena": {"clicks_since_start": 20, "lens_atc": 4}, "hector": {"clicks_since_start": 10, "lens_atc": 2}}},
        day1_lt_after={"morocco_dev_clicks": 281},
    )
    assert res_breach["score"] == 0.0
    assert res_breach["status"] == "FAIL"
    assert any(i["code"] == "ZERO_CLICK_LOCK_BREACH" for i in res_breach["failing_items"])

    # Powered statistically significant lift with 280 lock intact -> allow_url_flip=True
    res_pass = evaluate_kohavi_experiment(
        REPO_ROOT,
        ab_eval={
            "morocco_dev_clicks_global": MOROCCO_DEV_CLICKS_LOCK,
            "arms": {
                "marisol": {"clicks_since_start": 40, "lens_atc": 18, "lens_orders": 4},
                "elena": {"clicks_since_start": 40, "lens_atc": 5, "lens_orders": 1},
                "hector": {"clicks_since_start": 40, "lens_atc": 5, "lens_orders": 1},
            },
        },
        day1_lt_after={"morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK},
    )
    assert res_pass["status"] == "PASS"
    assert res_pass["checks"]["allow_url_flip"] is True
    assert res_pass["score"] == 100.0


# ---------------------------------------------------------------------------
# 6. Ohno Gate (15%)
# ---------------------------------------------------------------------------

def test_ohno_fires_andon_on_retry_loop_muda_and_wifi_breach_and_passes_clean(tmp_path: Path):
    # Pre-Phase-2 unshipped state fixture must fire Andon on Muda + Patty loop
    res_unshipped = evaluate_ohno_andon(REPO_ROOT, live_bios_receipt={})
    assert res_unshipped["checks"]["p4_usb_control_plane_ok"] is True
    assert res_unshipped["checks"]["p2_p4_wifi_on_0"] is True
    assert res_unshipped["checks"]["zero_parity_drift"] is True
    assert res_unshipped["metrics"]["andon_cord_pulled"] is True  # 9/9 unshipped Muda + Patty loop
    codes = {i["code"] for i in res_unshipped["failing_items"]}
    assert "ANDON_UNSHIPPED_M43D_MUDA" in codes
    assert "ANDON_RETRY_CAP_LOOP" in codes

    # Phase-2 real receipt schema ('9/9' fraction + p2_marisol_patty_status dead_letter)
    res_v2_pass = evaluate_ohno_andon(
        REPO_ROOT,
        sentinel_status={"health_score": 98, "overall_status": "HEALTHY", "phones": [{"id": "phone4", "ssh_host": "jazolino-phone4-usb"}]},
        live_bios_receipt={
            "bios_deployed_count": "9/9",
            "bios_deployed": {pk: {"status": "DEPLOYED_AND_RELOAD_VERIFIED"} for pk in ACTIVE_FB_PAGES},
            "p2_marisol_patty_status": {"new_status": "dead_letter"},
        },
        ledger_rows=[],
    )
    assert res_v2_pass["metrics"]["andon_cord_pulled"] is False
    assert res_v2_pass["score"] == 100.0

    # Wi-Fi breach + attempt_count >= 3 Andon
    db_file = tmp_path / "sentinel.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE sweeps (id INTEGER PRIMARY KEY, health_score INT, overall_status TEXT, ts TEXT)")
    conn.execute("INSERT INTO sweeps VALUES (1, 92, 'GREEN', '2026-12-16T14:00:00Z')")
    conn.commit()
    conn.close()

    res_andon = evaluate_ohno_andon(
        REPO_ROOT,
        sentinel_status={"health_score": 92, "overall_status": "GREEN", "phones": [{"id": "phone4", "ssh_host": "jazolino-phone4"}]},
        sentinel_db_path=db_file,
        day1_infra_receipt={"p2_wifi_on": 1, "p4_wifi_on": 0, "deploy_gate_status": {"apply_p1_p2_p4": "drift=0", "check_fleet_parity": "drift=0 apple_junk=0"}},
        live_bios_receipt={"bios_deployed_count": 9, "patty_montero_resolved": False},
        ledger_rows=[{"page_key": "marisol", "author": "Patty Montero", "status": "pending", "attempt_count": 18}],
    )
    assert res_andon["metrics"]["andon_cord_pulled"] is True
    andon_codes = {i["code"] for i in res_andon["failing_items"]}
    assert "ANDON_WIFI_HARD_LOCK_BREACH" in andon_codes
    assert "ANDON_P4_NOT_ON_USB_ADB" in andon_codes
    assert "ANDON_RETRY_CAP_LOOP" in andon_codes

    # Full green pass
    res_pass = evaluate_ohno_andon(
        REPO_ROOT,
        sentinel_status={"health_score": 92, "overall_status": "GREEN", "phones": [{"id": "phone4", "ssh_host": "jazolino-phone4-usb"}]},
        sentinel_db_path=db_file,
        day1_infra_receipt={"p2_wifi_on": 0, "p4_wifi_on": 0, "deploy_gate_status": {"apply_p1_p2_p4": "drift=0", "check_fleet_parity": "drift=0 apple_junk=0"}},
        live_bios_receipt={"bios_deployed_count": 9, "patty_montero_resolved": True},
        ledger_rows=[],
    )
    assert res_pass["status"] == "PASS"
    assert res_pass["metrics"]["andon_cord_pulled"] is False
    assert res_pass["score"] == 100.0


# ---------------------------------------------------------------------------
# 7. Scorecard Runner & History Seeding
# ---------------------------------------------------------------------------

def test_scorecard_weights_sum_to_one_and_runner_formats(tmp_path: Path):
    assert sum(GATE_WEIGHTS.values()) == pytest.approx(1.0)

    # Mirror minimal files or override gates inside tmp_path
    overrides = {
        "Hormozi": evaluate_hormozi_roi(REPO_ROOT),
        "Schwartz": evaluate_schwartz_awareness(REPO_ROOT),
        "Cialdini": evaluate_cialdini_social_proof(REPO_ROOT),
        "Bezos": evaluate_bezos_input_metrics(REPO_ROOT),
        "Kohavi": evaluate_kohavi_experiment(REPO_ROOT),
        "Ohno": evaluate_ohno_andon(REPO_ROOT),
    }
    sc = run_scorecard(tmp_path, append_history=True, write_outputs=True, gate_overrides=overrides)
    assert 0.0 <= sc["hq1_score"] <= 100.0
    assert sc["delta_vs_baseline"] == round(sc["hq1_score"] - BASELINE_SCORE, 2)
    assert sc["morocco_dev_clicks"] == MOROCCO_DEV_CLICKS_LOCK

    hist_lines = [json.loads(line) for line in (tmp_path / "data" / "hq1_scorecard_history.jsonl").read_text().splitlines() if line.strip()]
    assert len(hist_lines) == 2
    assert hist_lines[0]["hq1_score"] == BASELINE_SCORE
    assert hist_lines[0]["run_type"] == "pre_day1_baseline"
    assert hist_lines[1]["run_type"] == "live_scorecard"

    # --no-append preserves existing line count
    run_scorecard(tmp_path, append_history=False, write_outputs=True, gate_overrides=overrides)
    hist_lines_after = [line for line in (tmp_path / "data" / "hq1_scorecard_history.jsonl").read_text().splitlines() if line.strip()]
    assert len(hist_lines_after) == 2

    compact = render_compact(sc)
    assert len(compact.splitlines()) <= 15
    md = render_markdown(sc)
    assert "HQ-1 Daily Performance Scorecard" in md

    # CLI smoke test (--no-append --compact)
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "hq1" / "run_hq1_daily_scorecard.py"), "--no-append", "--compact"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert len(proc.stdout.strip().splitlines()) <= 15
    assert "HQ-1 SCORECARD:" in proc.stdout
