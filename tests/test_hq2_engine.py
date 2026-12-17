#!/usr/bin/env python3
"""Comprehensive unit tests for the HQ-2 Executable Engine (6 Tier-0 Gates + Daily Scorecard Runner)."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.hq2 import (
    ACTIVE_FB_PAGES,
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    assert_zero_external_fetch,
    read_json,
)
from scripts.hq2.gate_berger_viral_triggers import evaluate_berger_viral_triggers
from scripts.hq2.gate_catmull_lab_economics import evaluate_catmull_lab_economics
from scripts.hq2.gate_mckee_story_persona import evaluate_mckee_story_persona
from scripts.hq2.gate_mrbeast_retention_pacing import evaluate_mrbeast_retention_pacing
from scripts.hq2.gate_murch_craft_editing import evaluate_murch_craft_editing
from scripts.hq2.gate_ogilvy_hook_intent import evaluate_ogilvy_hook_intent
from scripts.hq2.run_hq2_daily_scorecard import render_compact, render_markdown, run_scorecard


# ---------------------------------------------------------------------------
# 1. Ogilvy Gate (20%)
# ---------------------------------------------------------------------------

def test_ogilvy_catches_carlos_vampire_3_14_and_drift_and_passes_clean():
    res = evaluate_ogilvy_hook_intent(REPO_ROOT)
    assert res["agent"] == "Ogilvy"
    assert res["weight"] == pytest.approx(0.20)
    assert res["checks"]["zero_click_lock_280_verified"] is True
    vampires = res["metrics"]["vampire_videos"]
    assert any(v["page_key"] == "carlos" and v["atc_pct"] == pytest.approx(3.14, abs=0.05) for v in vampires)
    assert res["metrics"]["entertainment_drift_count"] == 0
    codes = {i["code"] for i in res["failing_items"]}
    assert "VAMPIRE_VIDEO_LOW_ATC" in codes
    assert "ENTERTAINMENT_DRIFT_SCHEDULED_CAPTIONS" not in codes

    # Synthetic entertainment drift detection fixture
    drift_sched = {
        "p1": [
            {
                "id": "drift1",
                "page_key": "carlos",
                "status": "mbs_scheduled",
                "caption": "Sábado clásico en Texas saliendo del almacén con café.",
            }
        ],
        "p2": [],
        "p4": [],
    }
    res_drift = evaluate_ogilvy_hook_intent(
        REPO_ROOT,
        waterfall={"waterfall": {"us_pr_clicks": 500, "lens_atc": 90, "morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK}},
        forensic={},
        runway_receipt={"safety_locks": {"morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK}, "task2_fleet_runway_and_18cr_targets": {"ranked_9_active_pages": []}},
        schedules_by_phase=drift_sched,
    )
    assert res_drift["metrics"]["entertainment_drift_count"] == 1
    assert any(i["code"] == "ENTERTAINMENT_DRIFT_SCHEDULED_CAPTIONS" for i in res_drift["failing_items"])

    # Clean pass fixture
    clean_sched = {
        "p1": [
            {
                "id": "ok1",
                "page_key": "sofia",
                "status": "mbs_scheduled",
                "caption": "Dos gomitas sin azúcar Rootation Berberine antes de cenar en Amazon US.",
            }
        ],
        "p2": [
            {
                "id": "ok2",
                "page_key": "elena",
                "status": "mbs_scheduled",
                "caption": "2 zero-sugar Rootation Berberine gummies after 3 PM shift before dinner.",
            }
        ],
        "p4": [],
    }
    clean_wf = {
        "waterfall": {"us_pr_clicks": 500, "lens_atc": 90, "morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK},
        "per_page": [{"page_key": "sofia", "lens_clicks": 200, "lens_atc": 40}],
    }
    res_pass = evaluate_ogilvy_hook_intent(
        REPO_ROOT,
        waterfall=clean_wf,
        forensic={},
        runway_receipt={"safety_locks": {"morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK}, "task2_fleet_runway_and_18cr_targets": {"ranked_9_active_pages": []}},
        schedules_by_phase=clean_sched,
    )
    assert res_pass["status"] == "PASS"
    assert res_pass["score"] == 100.0
    assert res_pass["metrics"]["vampire_videos"] == []


# ---------------------------------------------------------------------------
# 2. MrBeast Gate (20%)
# ---------------------------------------------------------------------------

def test_mrbeast_flags_low_3s_hold_viral_refill_and_validates_duration():
    res = evaluate_mrbeast_retention_pacing(REPO_ROOT)
    assert res["agent"] == "MrBeast"
    assert res["weight"] == pytest.approx(0.20)
    below_warn = set(res["metrics"]["pages_below_32pct_warn"])
    assert {"grace", "ray", "lupita", "denise", "carlos"}.issubset(below_warn)
    assert res["metrics"]["velocity"]["viral_refill_needed"] is True
    assert res["metrics"]["velocity"]["latest_day_clicks"] == 11
    assert res["metrics"]["velocity"]["prev_day_clicks"] == 47
    assert res["checks"]["rendered_duration_12_to_18s"] is True
    assert res["metrics"]["latest_rendered_duration_s"] == pytest.approx(14.9)
    codes = {i["code"] for i in res["failing_items"]}
    assert "LOW_3S_HOLD_BELOW_WARN_32PCT" in codes
    assert "VIRAL_REFILL_NEEDED" in codes

    # Clean pass + duration out of range failure check
    healthy_rr = {
        "safety_locks": {"morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK},
        "task2_fleet_runway_and_18cr_targets": {
            "ranked_9_active_pages": [{"page_key": pk, "hold_3s_pct": 38.0} for pk in ACTIVE_FB_PAGES]
        },
    }
    healthy_cc = {
        "stats_24h": {
            "data": {
                "chartData": [{"date": "2026-12-15", "clicks": 50}, {"date": "2026-12-16", "clicks": 48}],
                "topCountries": [{"countryCode": "MA", "count": MOROCCO_DEV_CLICKS_LOCK}],
                "topPerformingLinks": [{"shortUrl": "https://linktw.in/lpsneg", "clicks": 709}],
            }
        }
    }
    res_pass = evaluate_mrbeast_retention_pacing(
        REPO_ROOT,
        runway_receipt=healthy_rr,
        waterfall={"waterfall": {"morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK}},
        click_comparison=healthy_cc,
        lt_1d={"data": {"totalClicks": 48, "topPerformingLinks": [{"shortUrl": "https://linktw.in/lpsneg", "clicks": 35}]}},
        tail_fix_receipt={"container_verified": {"duration_s": 14.9}},
    )
    assert res_pass["status"] == "PASS"
    assert res_pass["score"] == 100.0

    res_bad_dur = evaluate_mrbeast_retention_pacing(
        REPO_ROOT,
        runway_receipt=healthy_rr,
        waterfall={"waterfall": {"morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK}},
        click_comparison=healthy_cc,
        lt_1d={"data": {"totalClicks": 48, "topPerformingLinks": []}},
        tail_fix_receipt={"container_verified": {"duration_s": 22.5}},
    )
    assert any(i["code"] == "RENDER_DURATION_OUTSIDE_SWEET_SPOT" for i in res_bad_dur["failing_items"])


# ---------------------------------------------------------------------------
# 3. Berger Gate (17%)
# ---------------------------------------------------------------------------

def test_berger_scores_stepps_and_vetoes_meta_engagement_bait():
    res = evaluate_berger_viral_triggers(REPO_ROOT)
    assert res["agent"] == "Berger"
    assert res["weight"] == pytest.approx(0.17)
    assert res["checks"]["zero_meta_engagement_bait_p0"] is True
    assert res["metrics"]["scheduled_captions_checked"] > 0

    bad_sched = {
        "p1": [
            {
                "id": "bait1",
                "page_key": "sofia",
                "status": "mbs_scheduled",
                "caption": "¿Quieres saber más? Comenta PRECIO o Comment LINK y te mando el enlace!",
            }
        ],
        "p2": [],
        "p4": [],
    }
    res_veto = evaluate_berger_viral_triggers(REPO_ROOT, schedules_by_phase=bad_sched)
    assert res_veto["veto"] is True
    assert res_veto["score"] == 0.0
    assert any(i["code"] == "P0_META_ENGAGEMENT_BAIT_DETECTED" for i in res_veto["failing_items"])


# ---------------------------------------------------------------------------
# 4. McKee Gate (15%)
# ---------------------------------------------------------------------------

def test_mckee_live_audit_and_maya_medical_cliche_vetoes():
    res_live = evaluate_mckee_story_persona(REPO_ROOT)
    assert res_live["agent"] == "McKee"
    assert res_live["weight"] == pytest.approx(0.15)
    assert res_live["checks"]["zero_maya_hard_veto_passed"] is True
    assert res_live["checks"]["active_9_page_roster_complete"] is True
    assert res_live["metrics"]["published_past_due_checked"] + res_live["metrics"]["future_scheduled_checked"] == res_live["metrics"]["scheduled_captions_checked"]

    # Possessive family references ('Mi hija', 'tu hija', 'su hija', 'mis hijas') are allowed;
    # viewer vocatives ('Mija', 'Mijo', 'Compa', standalone 'Hija,') remain strictly blocked.
    family_ok_sched = {
        "p1": [
            {
                "id": "fam1",
                "page_key": "lupita",
                "status": "mbs_scheduled",
                "scheduled_ts": 2000000000,
                "caption": "Mi hija me enseñó a leer la etiqueta: 0g azúcar. Tu hija, su hija y mis hijas también revisan la etiqueta.",
            }
        ],
        "p2": [],
        "p4": [],
    }
    res_fam = evaluate_mckee_story_persona(
        REPO_ROOT,
        schedules_by_phase=family_ok_sched,
        roster_pages=list(ACTIVE_FB_PAGES),
        now_ts=1797435000,
    )
    assert res_fam["metrics"]["gendered_spanish_hits"] == 0
    assert res_fam["metrics"]["future_scheduled_checked"] == 1
    assert res_fam["metrics"]["published_past_due_checked"] == 0

    vocative_bad_sched = {
        "p1": [
            {"id": "v1", "page_key": "lupita", "status": "mbs_scheduled", "scheduled_ts": 1797000000, "caption": "Hija, toma dos gomitas al día."},
            {"id": "v2", "page_key": "lupita", "status": "mbs_scheduled", "scheduled_ts": 1798000000, "caption": "Mija, esto te ayuda a mantener el azúcar en la sangre saludable."},
            {"id": "v3", "page_key": "carlos", "status": "mbs_scheduled", "scheduled_ts": 1798000000, "caption": "Compa, revisa la etiqueta."},
        ],
        "p2": [],
        "p4": [],
    }
    res_voc = evaluate_mckee_story_persona(
        REPO_ROOT,
        schedules_by_phase=vocative_bad_sched,
        roster_pages=list(ACTIVE_FB_PAGES),
        now_ts=1797435000,
    )
    assert res_voc["metrics"]["gendered_spanish_hits"] == 3
    assert res_voc["metrics"]["gendered_spanish_published_hits"] == 1
    assert res_voc["metrics"]["gendered_spanish_future_hits"] == 2
    assert res_voc["metrics"]["medical_claim_hits"] == 1
    assert res_voc["metrics"]["medical_claim_future_hits"] == 1

    # Hard P0 VETO on retired 'maya' persona
    maya_sched = {
        "p1": [],
        "p2": [],
        "p4": [{"id": "m1", "page_key": "maya", "status": "mbs_scheduled", "caption": "Maya afternoon routine"}],
    }
    res_maya = evaluate_mckee_story_persona(
        REPO_ROOT,
        schedules_by_phase=maya_sched,
        roster_pages=list(ACTIVE_FB_PAGES) + ["maya"],
    )
    assert res_maya["veto"] is True
    assert res_maya["score"] == 0.0
    assert any(i["code"] == "P0_MAYA_PERSONA_VETO" for i in res_maya["failing_items"])

    # Medical claim + AI cliché + gendered vocative catch
    bad_copy_sched = {
        "p1": [
            {
                "id": "bad1",
                "page_key": "sofia",
                "status": "mbs_scheduled",
                "caption": "Amiga, este milagro game-changer cura la diabetes y bajé 10 kilos!",
            }
        ],
        "p2": [],
        "p4": [],
    }
    res_bad = evaluate_mckee_story_persona(
        REPO_ROOT,
        schedules_by_phase=bad_copy_sched,
        roster_pages=list(ACTIVE_FB_PAGES),
    )
    codes = {i["code"] for i in res_bad["failing_items"]}
    assert "FDA_FTC_MEDICAL_OR_WEIGHTLOSS_CLAIM" in codes
    assert "ROBOTIC_AI_CLICHE_DETECTED" in codes
    assert "GENDERED_SPANISH_VOCATIVE" in codes


# ---------------------------------------------------------------------------
# 5. Murch Gate (15%)
# ---------------------------------------------------------------------------

def test_murch_verifies_speech_tail_guard_zero_aloop_lufs_and_jar(tmp_path: Path):
    res_live = evaluate_murch_craft_editing(REPO_ROOT)
    assert res_live["agent"] == "Murch"
    assert res_live["weight"] == pytest.approx(0.15)
    assert res_live["status"] == "PASS"
    assert res_live["score"] == 100.0
    assert res_live["checks"]["speech_tail_guard_present"] is True
    assert res_live["checks"]["zero_aloop_verified"] is True
    assert res_live["checks"]["zero_opencv_pixel_hacks"] is True
    assert res_live["checks"]["lufs_minus_14_verified"] is True
    assert res_live["checks"]["official_red_jar_ref_exists"] is True

    # Detect broken builder missing speech-tail guard + active aloop + cv2 + wrong LUFS
    bad_builder = tmp_path / "bad_builder.py"
    bad_builder.write_text('import cv2\nfc_aud = "aloop=loop=-1:size=24000"\n', encoding="utf-8")
    res_bad = evaluate_murch_craft_editing(
        REPO_ROOT,
        builder_path=bad_builder,
        tail_fix_receipt={"container_verified": {"lufs": -9.0}, "xcorr_proof_vs_7.00_7.25": {"zero_aloop": False}, "tail_rms_proof": {"raw_clip_tail_7.50_7.70_dbfs": -20.0}},
        schedule_receipt={"video": {"integrated_lufs": -9.0}},
        jar_ref_path=tmp_path / "missing_jar.jpg",
    )
    codes = {i["code"] for i in res_bad["failing_items"]}
    assert "MISSING_SPEECH_TAIL_GUARD" in codes
    assert "ALOOP_ARTIFACT_OR_INVARIANT_BREACH" in codes
    assert "PIXEL_HACK_OR_CV2_DETECTED" in codes
    assert "LUFS_MASTERING_OFF_TARGET" in codes
    assert "SPEECH_TAIL_NOT_QUIET" in codes
    assert "OFFICIAL_RED_JAR_REF_MISSING" in codes


# ---------------------------------------------------------------------------
# 6. Catmull Gate (13%)
# ---------------------------------------------------------------------------

def test_catmull_verifies_ultra_x4_180cr_antibot_blind_judge_and_wallet_sync():
    res_live = evaluate_catmull_lab_economics(REPO_ROOT)
    assert res_live["agent"] == "Catmull"
    assert res_live["weight"] == pytest.approx(0.13)
    assert res_live["checks"]["flow_ultra_x4_180cr_and_antibot_verified"] is True
    assert res_live["checks"]["ultra_wallet_11604cr_verified"] is True
    assert res_live["checks"]["blind_carbon_method_d_passed"] is True
    assert res_live["checks"]["crazy_lab_isolation_verified"] is True
    assert res_live["checks"]["crazy_lab_registry_ledger_synced"] is True
    assert res_live["checks"]["crazy_lab_zero_72cr_experiments"] is True
    assert res_live["metrics"]["live_ultra_credits_remaining"] == 11604
    assert res_live["metrics"]["ultra_renewal_credits"] == 25000
    assert "Dec 29" in res_live["metrics"]["ultra_resets_at"]
    assert res_live["metrics"]["hard_abs_max_credits"] == 180
    assert res_live["metrics"]["default_max_credits"] == 96
    assert res_live["metrics"]["max_takes"] == 4
    assert res_live["metrics"]["registry_credit_budget_total"] == 11604
    assert res_live["metrics"]["registry_credits_spent"] == 0
    assert res_live["metrics"]["registry_credits_remaining"] == 11604
    assert res_live["metrics"]["historical_m47_credits_spent"] == 216

    # Drift + stale 72cr detection fixture
    drifted_reg = copy.deepcopy(read_json(REPO_ROOT / "plans" / "crazy_growth_lab_registry.json", {}))
    drifted_reg["credit_budget_total"] = 480
    drifted_reg["credits_spent"] = 216
    drifted_reg["credits_remaining"] = 264
    drifted_reg["credit_ledger"] = []
    drifted_reg["experiments"]["EXP-02"]["credits_per_video"] = 72
    res_drift = evaluate_catmull_lab_economics(REPO_ROOT, crazy_lab_registry=drifted_reg)
    assert res_drift["checks"]["crazy_lab_registry_ledger_synced"] is False
    drift_codes = {i["code"] for i in res_drift["failing_items"]}
    assert "ULTRA_WALLET_REGISTRY_LEDGER_DRIFT" in drift_codes
    assert "CRAZY_LAB_STALE_72CR_EXPERIMENTS" in drift_codes

    # Clean synced Crazy Lab + Claire ready_for_live fixture -> PASS 100
    synced_reg = copy.deepcopy(read_json(REPO_ROOT / "plans" / "crazy_growth_lab_registry.json", {}))
    for exp in (synced_reg.get("experiments") or {}).values():
        exp["credits_per_video"] = 24
    synced_rr = copy.deepcopy(read_json(REPO_ROOT / "scratch" / "wave6_linktwin_guard_runway_receipt.json", {}))
    synced_rr["task2_fleet_runway_and_18cr_targets"]["dec17_claire_lab_slot_1_readiness"]["ready_for_live"] = True

    res_pass = evaluate_catmull_lab_economics(REPO_ROOT, crazy_lab_registry=synced_reg, runway_receipt=synced_rr)
    assert res_pass["status"] == "PASS"
    assert res_pass["score"] == 100.0


# ---------------------------------------------------------------------------
# 7. Zero-Click Lock, Weights Sum == 1.0 & Scorecard Runner End-to-End
# ---------------------------------------------------------------------------

def test_zero_click_lock_weights_and_scorecard_runner_end_to_end(tmp_path: Path):
    assert sum(GATE_WEIGHTS.values()) == pytest.approx(1.0)

    with pytest.raises(ValueError, match="Zero-Click Lock violation"):
        assert_zero_external_fetch("https://linktw.in/lpsneg")
    with pytest.raises(ValueError, match="Zero-Click Lock violation"):
        assert_zero_external_fetch("https://linktwin.co/qlcush")
    with pytest.raises(ValueError, match="Zero-Click Lock violation"):
        assert_zero_external_fetch("https://www.amazon.com/dp/B0GSP9ZCBF")

    # Verify live REPO_ROOT evaluation (read-only) + tmp_path write_outputs isolation
    overrides = {
        "Ogilvy": evaluate_ogilvy_hook_intent(REPO_ROOT),
        "MrBeast": evaluate_mrbeast_retention_pacing(REPO_ROOT),
        "Berger": evaluate_berger_viral_triggers(REPO_ROOT),
        "McKee": evaluate_mckee_story_persona(REPO_ROOT),
        "Murch": evaluate_murch_craft_editing(REPO_ROOT),
        "Catmull": evaluate_catmull_lab_economics(REPO_ROOT),
    }
    (tmp_path / "scratch").mkdir(parents=True, exist_ok=True)
    (tmp_path / "scratch" / "wave6_linktwin_guard_runway_receipt.json").write_text(
        (REPO_ROOT / "scratch" / "wave6_linktwin_guard_runway_receipt.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    sc = run_scorecard(tmp_path, write_outputs=True, gate_overrides=overrides)
    assert 0.0 <= sc["hq2_score"] <= 100.0
    assert sc["weights_sum"] == pytest.approx(1.0)
    assert sc["morocco_dev_clicks"] == MOROCCO_DEV_CLICKS_LOCK
    assert sc["zero_click_lock_ok"] is True
    assert sc["zero_maya_ok"] is True
    assert len(sc["top_3_blockers"]) == 3
    assert sc["ranked_18cr_production_targets"][0]["page_key"] == "sofia"
    assert sc["ranked_18cr_production_targets"][1]["page_key"] == "elena"
    assert all(t["page_key"] != "maya" for t in sc["ranked_18cr_production_targets"])

    assert (tmp_path / "scratch" / "hq2_daily_scorecard.json").is_file()
    assert (tmp_path / "scratch" / "hq2_daily_scorecard.md").is_file()

    compact = render_compact(sc)
    assert len(compact.splitlines()) <= 15
    md = render_markdown(sc)
    assert "HQ-2 Daily Creative Performance Scorecard" in md

    # CLI smoke test (--dry-run --compact)
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "hq2" / "run_hq2_daily_scorecard.py"), "--dry-run", "--compact"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert len(proc.stdout.strip().splitlines()) <= 15
    assert "HQ-2 SCORECARD:" in proc.stdout
