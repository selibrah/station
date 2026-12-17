#!/usr/bin/env python3
"""Comprehensive tests for HQ-6 Infrastructure & SRE Engine and Unified 6-HQ Boardroom Runner."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.hq6 import (
    GATE_WEIGHTS,
    GOLD_014_ID,
    MOROCCO_DEV_CLICKS_LOCK,
    PREFLIGHT_GUARD_MTIME,
    PRE_SHIP_GATE_MTIME,
    read_json,
)
from scripts.hq6.gate_allspaw_incident_freeze import evaluate_allspaw_incident_freeze
from scripts.hq6.gate_gregg_thermal_perf import evaluate_gregg_thermal_perf
from scripts.hq6.gate_hightower_deploy_drift import evaluate_hightower_deploy_drift
from scripts.hq6.gate_majors_observability import evaluate_majors_observability
from scripts.hq6.gate_sloss_fleet_slo import evaluate_sloss_fleet_slo
from scripts.hq6.gate_vogels_isolation_security import evaluate_vogels_isolation_security
from scripts.hq6.run_hq6_daily_scorecard import render_compact, run_scorecard
from scripts.run_all_hqs_boardroom import render_executive_table, run_boardroom


def test_hq6_registry_and_6_charters():
    hq6_dir = REPO_ROOT / "hq" / "hq6_infrastructure"
    assert (hq6_dir / "HQ6_CHARTER.md").is_file()
    reg = read_json(hq6_dir / "hq6_registry.json")
    assert reg["hq_id"] == "hq6_infrastructure"
    assert reg["zero_cosplay_law_enforced"] is True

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

    assert total_rules >= 48
    assert len(unique_sources) >= 18


def test_hq6_all_6_gates_live_and_fail_closed_vetoes():
    # 1. Sloss veto on SSH tunnel down / >=2 phones offline
    s_veto = evaluate_sloss_fleet_slo(REPO_ROOT, sloss_overrides={"ssh_tunnel_ok": False})
    assert s_veto["veto"] is True
    assert s_veto["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-SLO-FLEET-DOWN" for i in s_veto["failing_items"])

    # 2. Hightower veto on node_control_drift != 0 or compile fail
    h_veto = evaluate_hightower_deploy_drift(REPO_ROOT, hightower_overrides={"node_control_drift": {"P2": 1}})
    assert h_veto["veto"] is True
    assert h_veto["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-HGT-DEPLOY-GATE-FAIL" for i in h_veto["failing_items"])

    # 3. Gregg veto on thermal runaway >= 45C
    g_veto = evaluate_gregg_thermal_perf(REPO_ROOT, gregg_overrides={"phones": {"P2": {"temp_c": 46.5}}})
    assert g_veto["veto"] is True
    assert g_veto["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-GRG-THERMAL-OR-DISK-CRIT" for i in g_veto["failing_items"])

    # 4. Majors veto on total telemetry blindness
    m_veto = evaluate_majors_observability(REPO_ROOT, immune_status_override={}, sentinel_override={})
    assert m_veto["veto"] is True
    assert m_veto["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-MAJ-TELEMETRY-BLIND" for i in m_veto["failing_items"])

    # 5. Allspaw veto on missing gold_014 or < 14 gold entries
    a_veto = evaluate_allspaw_incident_freeze(REPO_ROOT, allspaw_overrides={"gold_count": 13, "has_gold_014": False})
    assert a_veto["veto"] is True
    assert a_veto["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-ALL-REGRESSION-UNFROZEN" for i in a_veto["failing_items"])

    # 6. Vogels vetoes on P2 wifi_on=1, MA!=280, Brave, origin/main push, pbcopy
    v_wifi = evaluate_vogels_isolation_security(REPO_ROOT, vogels_overrides={"p2_wifi_on": 1})
    assert v_wifi["veto"] is True
    assert any(i["code"] == "VETO-VOG-WIFI-BREACH" for i in v_wifi["failing_items"])

    v_ma = evaluate_vogels_isolation_security(REPO_ROOT, vogels_overrides={"morocco_dev_clicks": 281})
    assert v_ma["veto"] is True
    assert any(i["code"] == "VETO-VOG-MA-LOCK-BREACH" for i in v_ma["failing_items"])

    v_brave = evaluate_vogels_isolation_security(REPO_ROOT, vogels_overrides={"browser_engines": ["brave-browser"]})
    assert v_brave["veto"] is True
    assert any(i["code"] == "VETO-VOG-BRAVE-BREACH" for i in v_brave["failing_items"])

    v_main = evaluate_vogels_isolation_security(REPO_ROOT, vogels_overrides={"pushed_to_origin_main": True})
    assert v_main["veto"] is True
    assert any(i["code"] == "VETO-VOG-ORIGIN-MAIN-PUSH" for i in v_main["failing_items"])

    v_pb = evaluate_vogels_isolation_security(REPO_ROOT, vogels_overrides={"pbcopy_hits": ["bad.py:1"]})
    assert v_pb["veto"] is True
    assert any(i["code"] == "VETO-VOG-PBCOPY-BREACH" for i in v_pb["failing_items"])


def test_hq6_live_scorecard_honest_and_locks_intact():
    sc = run_scorecard(REPO_ROOT, write_outputs=False)
    assert sc["hq_id"] == "hq6_infrastructure"
    assert sc["weights_sum"] == 1.0
    assert sc["morocco_dev_clicks"] == MOROCCO_DEV_CLICKS_LOCK
    assert sc["zero_click_lock_ok"] is True
    assert sc["zero_maya_ok"] is True
    assert sc["p2_p4_wifi_zero_ok"] is True
    assert sc["geckoview_only_ok"] is True
    assert sc["immutable_guards_ok"] is True
    assert sc["git_branch_safe"] is True
    assert sc["status"] in ("PASS", "WARN")
    assert 0.0 <= sc["hq6_score"] <= 100.0
    assert sc["freeze_summary"]["has_gold_014"] is True
    assert sc["freeze_summary"]["gold_entries_count"] >= 14
    assert sc["security_isolation_summary"]["preship_mtime"] == PRE_SHIP_GATE_MTIME
    assert sc["security_isolation_summary"]["preflight_mtime"] == PREFLIGHT_GUARD_MTIME

    compact = render_compact(sc)
    assert "HQ-6 SCORECARD:" in compact
    assert len(compact.splitlines()) <= 12

    # Simulated scorecard veto roll-up
    veto_gate = evaluate_vogels_isolation_security(REPO_ROOT, vogels_overrides={"p2_wifi_on": 1})
    vetoed_sc = run_scorecard(REPO_ROOT, write_outputs=False, gate_overrides={"Vogels": veto_gate})
    assert vetoed_sc["status"] == "CRITICAL_VETO"
    assert any(v["code"] == "VETO-VOG-WIFI-BREACH" for v in vetoed_sc["hard_vetoes"])


def test_run_all_hqs_boardroom_live_and_fail_closed(tmp_path: Path):
    # Live 6-HQ boardroom execution (dry-run to tmp_path)
    rep = run_boardroom(REPO_ROOT, read_cached=False, write_outputs=False)
    assert rep["hq_count"] == 6
    assert rep["llm_tokens_used"] == 0
    assert rep["spend_usd"] == 0.0
    assert set(rep["hqs"].keys()) == {"HQ-1", "HQ-2", "HQ-3", "HQ-4", "HQ-5", "HQ-6"}
    assert 0.0 <= rep["company_os_score"] <= 100.0
    assert rep["overall_status"] in ("PASS", "WARN", "FAIL", "CRITICAL_VETO")
    assert len(rep["top_5_actions"]) <= 5

    table = render_executive_table(rep)
    assert "COMPANY OS BOARDROOM (6/6 HQs):" in table
    assert len(table.splitlines()) <= 15

    # Fail-closed check: if ANY HQ has CRITICAL_VETO, boardroom MUST be CRITICAL_VETO
    vetoed_rep = run_boardroom(
        REPO_ROOT,
        read_cached=True,
        write_outputs=False,
        hq_overrides={
            "HQ-6": {
                "hq6_score": 85.0,
                "status": "CRITICAL_VETO",
                "hard_vetoes": [{"code": "VETO-VOG-WIFI-BREACH", "severity": "CRITICAL", "owner": "Vogels", "detail": "sim"}],
                "per_agent_scores": {"Sloss": 100.0, "Vogels": 0.0},
                "failing_items": [{"code": "VETO-VOG-WIFI-BREACH", "severity": "CRITICAL", "owner": "Vogels", "detail": "sim"}],
            }
        },
    )
    assert vetoed_rep["overall_status"] == "CRITICAL_VETO"
    assert vetoed_rep["hqs"]["HQ-6"]["hard_vetoes_count"] == 1
    assert vetoed_rep["top_5_actions"][0]["code"] == "VETO-VOG-WIFI-BREACH"
