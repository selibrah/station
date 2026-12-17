#!/usr/bin/env python3
"""Comprehensive unit tests for the HQ-3 Distribution & Scale Executable Engine."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.hq3 import (
    ACTIVE_FB_PAGES,
    FORBIDDEN_REMINDER_RE,
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    assert_zero_external_fetch,
    read_json,
)
from scripts.hq3.gate_balfour_platform_fit import evaluate_balfour_platform_fit
from scripts.hq3.gate_chen_coldstart import evaluate_chen_coldstart
from scripts.hq3.gate_ellis_channel_velocity import evaluate_ellis_channel_velocity
from scripts.hq3.gate_goldratt_throughput_buffers import evaluate_goldratt_throughput_buffers
from scripts.hq3.gate_schneier_opsec_isolation import evaluate_schneier_opsec_isolation
from scripts.hq3.gate_walton_logistics_4g import evaluate_walton_logistics_4g
from scripts.hq3.run_hq3_daily_scorecard import render_compact, render_markdown, run_scorecard


def test_hq3_registry_schema_weights_and_zero_cosplay():
    reg = read_json(REPO_ROOT / "hq" / "hq3_distribution" / "hq3_registry.json")
    assert reg["hq_id"] == "hq3_distribution"
    assert reg["zero_cosplay_law_enforced"] is True
    assert len(ACTIVE_FB_PAGES) == 9
    assert "maya" not in ACTIVE_FB_PAGES

    agents = reg["agents"]
    assert len(agents) == 6
    assert sum(a["weight_pct"] for a in agents) == 100
    assert sum(GATE_WEIGHTS.values()) == pytest.approx(1.0)

    total_rules = 0
    unique_sources: set[str] = set()
    for a in agents:
        md_path = REPO_ROOT / a["charter_markdown_path"]
        js_path = REPO_ROOT / a["charter_json_path"]
        gate_path = REPO_ROOT / a["tier0_gate_script"]
        assert md_path.is_file()
        assert js_path.is_file()
        assert gate_path.is_file()
        charter = read_json(js_path)
        assert charter["zero_cosplay_verified"] is True
        assert len(charter["rules"]) >= 8
        total_rules += len(charter["rules"])
        for ps in charter["primary_sources"]:
            if not str(ps["citation"]).startswith("Station v2"):
                unique_sources.add(ps["citation"])
        for rule in charter["rules"]:
            assert rule["if_predicate"]
            assert rule["then_action"]
            assert len(rule["source_ids"]) >= 1

    assert total_rules >= 50
    assert len(unique_sources) >= 20


def test_schneier_wifi_nonzero_p0_veto():
    res_p2 = evaluate_schneier_opsec_isolation(REPO_ROOT, opsec_overrides={"p2_wifi_on": 1})
    assert res_p2["veto"] is True
    assert res_p2["status"] == "CRITICAL_VETO"
    assert res_p2["score"] == 0.0
    assert any(i["code"] == "VETO-SCH-WIFI-LEAK" for i in res_p2["failing_items"])

    res_p4 = evaluate_schneier_opsec_isolation(REPO_ROOT, opsec_overrides={"p4_wifi_on": 1})
    assert res_p4["veto"] is True
    assert res_p4["status"] == "CRITICAL_VETO"


def test_schneier_maya_and_morocco_280_p0_vetos():
    maya_sched = {
        "p1": [{"id": "bad_maya", "page_key": "maya", "status": "mbs_scheduled", "caption": "Maya promo"}],
        "p2": [],
        "p4": [],
    }
    res_maya = evaluate_schneier_opsec_isolation(REPO_ROOT, schedules_by_phase=maya_sched)
    assert res_maya["veto"] is True
    assert any(i["code"] == "VETO-SCH-MAYA-RETIRED" for i in res_maya["failing_items"])

    res_ma = evaluate_schneier_opsec_isolation(REPO_ROOT, opsec_overrides={"morocco_dev_clicks": 281})
    assert res_ma["veto"] is True
    assert any(i["code"] == "VETO-SCH-ZERO-CLICK-280" for i in res_ma["failing_items"])


def test_chen_claire_and_nora_premature_link_p0_veto():
    res_claire = evaluate_chen_coldstart(
        REPO_ROOT,
        launch_overrides={"claire_external_link_attached": True, "claire_page_created": False},
    )
    assert res_claire["veto"] is True
    assert res_claire["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-CHN-PREMATURE-LINK" for i in res_claire["failing_items"])

    res_nora = evaluate_chen_coldstart(
        REPO_ROOT,
        launch_overrides={"nora_post_launch_day": 8, "nora_external_link_attached": True},
    )
    assert res_nora["veto"] is True
    assert res_nora["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-CHN-PREMATURE-LINK" for i in res_nora["failing_items"])


def test_ellis_partner_overallocation_and_vampire_scale_vetos():
    res_partner = evaluate_ellis_channel_velocity(
        REPO_ROOT,
        allocation_override={"partner_share_pct": 18.0, "partner_ccir_gate_passed": False},
    )
    assert res_partner["veto"] is True
    assert any(i["code"] == "VETO-ELS-PARTNER-OVERALLOCATION" for i in res_partner["failing_items"])

    res_vamp = evaluate_ellis_channel_velocity(
        REPO_ROOT,
        allocation_override={"scaled_vampire_channels": ["carlos"]},
    )
    assert res_vamp["veto"] is True
    assert any(i["code"] == "VETO-ELS-VAMPIRE-SCALE" for i in res_vamp["failing_items"])


def test_balfour_linktwin_drift_veto_and_live_concentration_audit():
    res_live = evaluate_balfour_platform_fit(REPO_ROOT)
    assert res_live["veto"] is False
    assert res_live["checks"]["linktwin_18_of_18_parity_ok"] is True
    assert res_live["checks"]["sofia_mobile_bio_untruncated_le_55"] is True
    codes = {i["code"] for i in res_live["failing_items"]}
    assert "SINGLE_PLATFORM_FB_CONCENTRATION_100PCT" in codes
    assert "SOFIA_MOBILE_BIO_TRUNCATION_58_CHAR" not in codes

    res_trunc = evaluate_balfour_platform_fit(
        REPO_ROOT,
        fit_overrides={"sofia_bio_truncated": True},
    )
    assert "SOFIA_MOBILE_BIO_TRUNCATION_58_CHAR" in {i["code"] for i in res_trunc["failing_items"]}

    res_drift = evaluate_balfour_platform_fit(
        REPO_ROOT,
        fit_overrides={"linktwin_matched": 12, "linktwin_drift": ["wxrkup", "wrkpfe"]},
    )
    assert res_drift["veto"] is True
    assert any(i["code"] == "VETO-BAL-ATTRIBUTION-DRIFT" for i in res_drift["failing_items"])


def test_goldratt_flow_drum_and_runway_exhaustion_vetos():
    res_live = evaluate_goldratt_throughput_buffers(REPO_ROOT)
    assert res_live["veto"] is False
    assert res_live["metrics"]["live_credits_remaining"] == 11604
    assert res_live["metrics"]["min_page_runway_days"] >= 3.0
    assert res_live["metrics"]["flow_driver_supports_x4"] is True
    assert res_live["metrics"]["flow_driver_hard_max_credits"] == 180

    res_legacy_1x = evaluate_goldratt_throughput_buffers(
        REPO_ROOT,
        flow_driver_text="DEFAULT_MAX_CREDITS = 24\nHARD_ABS_MAX_CREDITS = 45\n",
    )
    assert any(i["code"] == "FLOW_X4_DRIVER_NOT_UPGRADED" for i in res_legacy_1x["failing_items"])

    res_drum = evaluate_goldratt_throughput_buffers(REPO_ROOT, toc_overrides={"flow_submits_today": 10})
    assert res_drum["veto"] is True
    assert any(i["code"] == "VETO-GLD-DRUM-BREACH" for i in res_drum["failing_items"])

    res_runway = evaluate_goldratt_throughput_buffers(
        REPO_ROOT,
        toc_overrides={"page_runways": [{"page_key": "hector", "runway_days": 1.8}]},
    )
    assert res_runway["veto"] is True
    assert any(i["code"] == "VETO-GLD-RUNWAY-EXHAUSTION" for i in res_runway["failing_items"])


def test_walton_4g_budget_and_about_blank_veto():
    res_live = evaluate_walton_logistics_4g(REPO_ROOT)
    assert res_live["veto"] is False
    assert res_live["checks"]["mobile_4g_under_500mb_day"] is True
    assert res_live["checks"]["geckoview_about_blank_low_data_ok"] is True

    res_burn = evaluate_walton_logistics_4g(REPO_ROOT, logistics_overrides={"p2_mb_per_h": 25.0})
    assert res_burn["veto"] is True
    assert any(i["code"] == "VETO-WLT-4G-BURN" for i in res_burn["failing_items"])

    res_tab = evaluate_walton_logistics_4g(REPO_ROOT, logistics_overrides={"idle_tab_about_blank": False})
    assert res_tab["veto"] is True
    assert any(i["code"] == "VETO-WLT-GECKOVIEW-PARK" for i in res_tab["failing_items"])


def test_zero_click_url_guard_and_missing_files_graceful(tmp_path: Path):
    with pytest.raises(ValueError):
        assert_zero_external_fetch("https://linktw.in/lpsneg")
    with pytest.raises(ValueError):
        assert_zero_external_fetch("https://www.amazon.com/dp/B0GSP9ZCBF")

    # Graceful execution even on empty directory without crashing
    sc = run_scorecard(tmp_path, write_outputs=False)
    assert sc["weights_sum"] == pytest.approx(1.0)
    assert len(sc["gates"]) == 6


def test_live_scorecard_runner_and_dropped_reminder_lock():
    sc = run_scorecard(REPO_ROOT, write_outputs=False)
    assert sc["hq_id"] == "hq3_distribution"
    assert sc["weights_sum"] == pytest.approx(1.0)
    assert sc["morocco_dev_clicks"] == MOROCCO_DEV_CLICKS_LOCK
    assert sc["zero_click_lock_ok"] is True
    assert sc["zero_maya_ok"] is True
    assert sc["p2_p4_wifi_zero_ok"] is True
    assert sc["dec17_claire_readiness"]["verdict"] == "READY_FOR_DEC17_HOUR_34_48_PAGE_CREATION"

    serialized = json.dumps(sc, ensure_ascii=False)
    assert not FORBIDDEN_REMINDER_RE.search(serialized)

    compact = render_compact(sc)
    assert len(compact.splitlines()) <= 15
    md = render_markdown(sc)
    assert "HQ-3 Daily Distribution & Scale Scorecard" in md
