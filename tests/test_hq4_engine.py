#!/usr/bin/env python3
"""Comprehensive unit & live-integration tests for the HQ-4 QA, Compliance & Meta Trust/Safety Engine."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.hq4 import (
    ACTIVE_FB_PAGES,
    FORBIDDEN_REMINDER_RE,
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    TIER1_PROTECTED_CASH_COWS,
    assert_zero_external_fetch,
    read_json,
)
from scripts.hq4.gate_deming_media_qa import evaluate_deming_media_qa
from scripts.hq4.gate_gawande_checklist_gates import evaluate_gawande_checklist_gates
from scripts.hq4.gate_kelsey_fda_ftc import (
    evaluate_kelsey_fda_ftc,
    find_fda_medical_claims,
    find_gendered_viewer_vocatives,
)
from scripts.hq4.gate_kim_audit_provenance import evaluate_kim_audit_provenance
from scripts.hq4.gate_stamos_meta_trust_safety import evaluate_stamos_meta_trust_safety
from scripts.hq4.gate_taleb_risk_asymmetry import evaluate_taleb_risk_asymmetry
from scripts.hq4.run_hq4_daily_scorecard import render_compact, render_markdown, run_scorecard


def test_hq4_registry_schema_weights_and_zero_cosplay():
    hq4_dir = REPO_ROOT / "hq" / "hq4_compliance"
    reg = read_json(hq4_dir / "hq4_registry.json")
    assert reg["hq_id"] == "hq4_compliance"
    assert reg["zero_cosplay_law_enforced"] is True
    assert len(ACTIVE_FB_PAGES) == 9
    assert "maya" not in ACTIVE_FB_PAGES
    assert len(TIER1_PROTECTED_CASH_COWS) == 5

    # Verify exact 14 files in hq/hq4_compliance/
    all_files = [p for p in hq4_dir.rglob("*") if p.is_file()]
    assert len(all_files) == 14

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


def test_deming_media_qa_fail_cases_and_live_telemetry():
    # Sanitizer/gaming hack triggers P0 veto
    res_hack = evaluate_deming_media_qa(
        REPO_ROOT,
        preship_script_text="re.sub(r'salons?\\s+cinnamon', 'ceylon cinnamon', txt)\nSHIP_READY",
    )
    assert res_hack["veto"] is True
    assert res_hack["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-DEM-QA-GAMING" for i in res_hack["failing_items"])

    # <250ms speech tail & Blind Carbon < 8.5 fail checks
    res_tail_carbon = evaluate_deming_media_qa(
        REPO_ROOT,
        media_qa_overrides={"speech_tail_pad_ms": 140.0, "blind_carbon_score": 7.9, "pixel_hack_detected": True},
    )
    codes = {i["code"] for i in res_tail_carbon["failing_items"]}
    assert "DEM_SPEECH_TAIL_UNDER_250MS" in codes
    assert "DEM_BLIND_CARBON_BELOW_8_5" in codes
    assert "DEM_PIXEL_HACK_OR_JAR_REF_MISSING" in codes

    # Live baseline honestly surfaces existing REJECT receipts (no fake 100!)
    res_live = evaluate_deming_media_qa(REPO_ROOT)
    assert res_live["veto"] is False
    assert res_live["metrics"]["blind_carbon_best_score"] >= 8.5
    assert res_live["metrics"]["qa_reject_count"] >= 1
    assert res_live["score"] < 100.0


def test_kelsey_fda_claim_injection_gender_neutral_family_and_disclosures():
    # Family nouns preserved while viewer vocatives blocked
    assert find_gendered_viewer_vocatives("Mi hija me enseñó esta rutina diaria.") == []
    assert find_gendered_viewer_vocatives("Mis hijos prefieren las gomitas sin azúcar.") == []
    assert "Compa" in find_gendered_viewer_vocatives("Oye Compa, checa esto")
    assert "Mija" in find_gendered_viewer_vocatives("Mira Mija qué práctico")
    assert "Mijo" in find_gendered_viewer_vocatives("Oye Mijo, pruébalo")

    # FDA claim injection in caption triggers P0 VETO
    bad_sched = {
        "p1": [
            {
                "id": "inject_fda_1",
                "page_key": "sofia",
                "status": "mbs_scheduled",
                "caption": "Toma dos gomitas para bajar el azúcar en la sangre y curar la diabetes.",
                "ig_cross_post": True,
            }
        ],
        "p2": [],
        "p4": [],
    }
    res_fda = evaluate_kelsey_fda_ftc(
        REPO_ROOT,
        schedules_by_phase=bad_sched,
        extra_templates=["Helps lower blood sugar and lose 15 lbs fast!"],
        kelsey_overrides={"require_ai_label_all": False},
    )
    assert res_fda["veto"] is True
    assert res_fda["status"] == "CRITICAL_VETO"
    codes = {i["code"] for i in res_fda["failing_items"]}
    assert "VETO-KEL-FDA-CLAIM" in codes
    assert "KEL_IG_CROSSPOST_ACTIVE_OR_UNGUARDED" in codes
    assert "KEL_AI_LABEL_NOT_UNIVERSAL_ON" in codes
    assert find_fda_medical_claims("blood sugar and lose 15 lbs")


def test_kelsey_immutable_past_published_vs_mutable_future_scheduled():
    now_ref = 1797444000.0
    # 1. Immutable past-published legacy rows (scheduled_ts < now) are surfaced transparently as INFO, NOT CRITICAL_VETO
    legacy_only_sched = {
        "p1": [
            {
                "id": "legacy_lupita_voc",
                "page_key": "lupita",
                "status": "mbs_scheduled",
                "scheduled_ts": now_ref - 3600.0,
                "caption": "¡Mija, deja el azúcar añadido!",
            },
            {
                "id": "future_carlos_clean",
                "page_key": "carlos",
                "status": "mbs_scheduled",
                "scheduled_ts": now_ref + 86400.0,
                "caption": "🇺🇸 3 ingredientes tradicionales con cero azúcar añadida. #ad #LatinosEnUSA",
            },
        ],
        "p2": [
            {
                "id": "legacy_elena_fda",
                "page_key": "elena",
                "status": "mbs_scheduled",
                "scheduled_ts": now_ref - 7200.0,
                "caption": "Para el azúcar en la sangre.",
            }
        ],
        "p4": [],
    }
    res_legacy = evaluate_kelsey_fda_ftc(
        REPO_ROOT,
        schedules_by_phase=legacy_only_sched,
        now_ts=now_ref,
    )
    assert res_legacy["veto"] is False
    assert res_legacy["status"] == "PASS"
    assert res_legacy["score"] == 100.0
    assert res_legacy["checks"]["zero_fda_claims_future_scheduled_captions"] is True
    assert res_legacy["checks"]["add_ai_label_on_enforced"] is True
    assert res_legacy["metrics"]["legacy_published_fda_hits_count"] == 1
    assert res_legacy["metrics"]["legacy_published_fda_ids"] == ["legacy_elena_fda"]
    assert res_legacy["metrics"]["legacy_published_vocative_hits_count"] == 1
    assert any(i["code"] == "KEL_LEGACY_PUBLISHED_AUDIT_INFO" and i["severity"] == "INFO" for i in res_legacy["failing_items"])

    # 2. ANY future scheduled FDA claim STILL triggers CRITICAL_VETO
    future_fda_sched = {
        "p1": [
            {
                "id": "future_bad_remedio",
                "page_key": "carlos",
                "status": "mbs_scheduled",
                "scheduled_ts": now_ref + 86400.0,
                "caption": "¿Cuál remedio tradicional tomaban en tu casa?",
            }
        ],
        "p2": [],
        "p4": [],
    }
    res_future = evaluate_kelsey_fda_ftc(
        REPO_ROOT,
        schedules_by_phase=future_fda_sched,
        now_ts=now_ref,
    )
    assert res_future["veto"] is True
    assert res_future["status"] == "CRITICAL_VETO"
    assert res_future["checks"]["zero_fda_claims_future_scheduled_captions"] is False
    assert any(i["code"] == "VETO-KEL-FDA-CLAIM" and i["severity"] == "CRITICAL" for i in res_future["failing_items"])


def test_stamos_url_engagement_bait_entropy_caps_and_risk_tiers():
    # URL in public comment reply -> P0 VETO
    res_url = evaluate_stamos_meta_trust_safety(
        REPO_ROOT,
        public_reply_samples=["Aquí tienes el enlace directo: https://linktw.in/lpsneg"],
    )
    assert res_url["veto"] is True
    assert any(i["code"] == "VETO-STM-URL-IN-PUBLIC-REPLY" for i in res_url["failing_items"])

    # Engagement-bait ("Comenta PRECIO", "Comment LINK") -> P0 VETO
    res_bait = evaluate_stamos_meta_trust_safety(
        REPO_ROOT,
        public_reply_samples=["Comenta PRECIO abajo y te escribo", "Comment LINK for info"],
    )
    assert res_bait["veto"] is True
    assert any(i["code"] == "VETO-STM-ENGAGEMENT-BAIT" for i in res_bait["failing_items"])

    # Low entropy / duplicated replies
    res_dup = evaluate_stamos_meta_trust_safety(
        REPO_ROOT,
        public_reply_samples=["Mira mi perfil", "Mira mi perfil", "Mira mi perfil", "Mira mi perfil"],
    )
    assert any(i["code"] == "STM_LOW_REPLY_ENTROPY_OR_DUPLICATION" for i in res_dup["failing_items"])

    # Risk-tier violation + rate-cap breach
    res_tier = evaluate_stamos_meta_trust_safety(
        REPO_ROOT,
        stamos_overrides={"risk_tier_violation": True, "public_hr_cap": 30, "c2dm_hr_cap": 12},
    )
    assert res_tier["veto"] is True
    codes = {i["code"] for i in res_tier["failing_items"]}
    assert "VETO-STM-RISK-TIER-MIX" in codes
    assert "VETO-STM-RATE-CAP-EXCEEDED" in codes


def test_taleb_barbell_tier1_ruin_ab_contamination_and_upside_choke():
    # Tier-1 experiment ruin injection
    res_ruin = evaluate_taleb_risk_asymmetry(
        REPO_ROOT,
        taleb_overrides={"tier1_experiment_injected": "sofia:wild_fooh_72cr"},
    )
    assert res_ruin["veto"] is True
    assert any(i["code"] == "VETO-TLB-TIER1-RUIN" for i in res_ruin["failing_items"])

    # Marisol A/B contamination
    res_ab = evaluate_taleb_risk_asymmetry(
        REPO_ROOT,
        taleb_overrides={"ab_control_contaminated": True},
    )
    assert res_ab["veto"] is True
    assert any(i["code"] == "VETO-TLB-AB-CONTAMINATION" for i in res_ab["failing_items"])

    # Choking all Tier-2 experiments out of paranoia is flagged
    res_choke = evaluate_taleb_risk_asymmetry(
        REPO_ROOT,
        taleb_overrides={"choke_all_tier2_experiments": True},
    )
    assert any(i["code"] == "TLB_BARBELL_UPSIDE_CHOKED" for i in res_choke["failing_items"])


def test_gawande_maya_wifi_280_preflight_and_flow_ledger_vetos():
    # Maya injection -> P0 VETO
    maya_sched = {
        "p1": [{"id": "bad_maya", "page_key": "maya", "status": "mbs_scheduled", "caption": "Maya"}],
        "p2": [],
        "p4": [],
    }
    res_maya = evaluate_gawande_checklist_gates(REPO_ROOT, schedules_by_phase=maya_sched)
    assert res_maya["veto"] is True
    assert any(i["code"] == "VETO-GAW-MAYA-DETECTED" for i in res_maya["failing_items"])

    # Missing preflight guard, wifi != 0, morocco_dev_clicks != 280, Flow halt, CAPTCHA bypass
    res_breach = evaluate_gawande_checklist_gates(
        REPO_ROOT,
        gawande_overrides={
            "preflight_missing": True,
            "p2_wifi_on": 1,
            "morocco_dev_clicks": 281,
            "flow_halt_until_ts": 1800000000.0,
            "flow_halt_reason": "ANTIBOT_WARNING",
            "captcha_bypass_attempted": True,
        },
    )
    assert res_breach["veto"] is True
    codes = {i["code"] for i in res_breach["failing_items"]}
    assert "VETO-GAW-PREFLIGHT-MISSING" in codes
    assert "VETO-GAW-WIFI-LEAK" in codes
    assert "VETO-GAW-ZERO-CLICK-280" in codes
    assert "VETO-GAW-FLOW-ANTIBOT-HALT" in codes
    assert "VETO-GAW-CAPTCHA-BYPASS" in codes


def test_kim_git_branch_safety_and_zero_pbcopy_vetos():
    res_branch = evaluate_kim_audit_provenance(
        REPO_ROOT,
        kim_overrides={"git_branch": "main", "pushed_to_origin_main": True},
    )
    assert res_branch["veto"] is True
    assert any(i["code"] == "VETO-KIM-GIT-CHANGE-SAFETY" for i in res_branch["failing_items"])

    res_pb = evaluate_kim_audit_provenance(
        REPO_ROOT,
        kim_overrides={"pbcopy_detected": True},
    )
    assert res_pb["veto"] is True
    assert any(i["code"] == "VETO-KIM-CLIPBOARD-BREACH" for i in res_pb["failing_items"])


def test_zero_click_url_guard_and_empty_dir_graceful(tmp_path: Path):
    with pytest.raises(ValueError):
        assert_zero_external_fetch("https://linktw.in/lpsneg")
    with pytest.raises(ValueError):
        assert_zero_external_fetch("https://www.amazon.com/dp/B0GSP9ZCBF")

    sc = run_scorecard(tmp_path, write_outputs=False)
    assert sc["weights_sum"] == pytest.approx(1.0)
    assert len(sc["gates"]) == 6


def test_live_scorecard_baseline_and_honest_audit():
    sc = run_scorecard(REPO_ROOT, write_outputs=False)
    assert sc["hq_id"] == "hq4_compliance"
    assert sc["weights_sum"] == pytest.approx(1.0)
    assert sc["morocco_dev_clicks"] == MOROCCO_DEV_CLICKS_LOCK
    assert sc["zero_click_lock_ok"] is True
    assert sc["zero_maya_ok"] is True
    assert sc["p2_p4_wifi_zero_ok"] is True
    assert sc["git_branch_safe"] is True
    assert sc["media_qa_summary"]["blind_carbon_best_score"] >= 8.5
    # Zero fake 100s: live repo has real open gaps (legacy caption FDA debt, sofia cap overrun, REJECT QA logs)
    assert sc["hq4_score"] < 100.0
    assert len(sc["failing_items"]) > 0

    serialized = json.dumps(sc, ensure_ascii=False)
    assert not FORBIDDEN_REMINDER_RE.search(serialized)

    compact = render_compact(sc)
    assert len(compact.splitlines()) <= 15
    md = render_markdown(sc)
    assert "HQ-4 Daily QA, Compliance & Meta Trust/Safety Scorecard" in md
