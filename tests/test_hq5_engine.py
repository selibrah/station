#!/usr/bin/env python3
"""Comprehensive tests for HQ-5 Competitive Intelligence, Unit Economics, Strategy & Burner Radar Engine."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.hq5 import (
    ACTIVE_FB_PAGES,
    GATE_WEIGHTS,
    MATHIS_SEARCH_QUERIES,
    MATHIS_STARTER_ACCOUNTS,
    MAYA_RE,
    MOROCCO_DEV_CLICKS_LOCK,
    ProtectedBurnerHandleViolation,
    ZeroClickAttributionViolation,
    assert_safe_burner_handle,
    assert_zero_click_safe_url,
    find_fda_medical_claims,
    find_gendered_viewer_vocatives,
    is_blocked_external_url,
    read_json,
)
from scripts.hq5.burner_outlier_radar import run_radar
from scripts.hq5.gate_campbell_geo_arbitrage import evaluate_campbell_geo_arbitrage
from scripts.hq5.gate_duke_kill_list_ev import evaluate_duke_kill_list_ev
from scripts.hq5.gate_munger_unit_economics import evaluate_munger_unit_economics
from scripts.hq5.gate_porter_outlier_radar import evaluate_porter_outlier_radar
from scripts.hq5.gate_rumelt_strategy_kernel import evaluate_rumelt_strategy_kernel
from scripts.hq5.gate_silver_signal_forecast import evaluate_silver_signal_forecast
from scripts.hq5.ingest_burner_exports import ingest_burner_file
from scripts.hq5.run_hq5_daily_scorecard import render_compact, run_scorecard


def test_hq5_registry_charters_and_starter_pack():
    hq5_dir = REPO_ROOT / "hq" / "hq5_intelligence"
    reg = read_json(hq5_dir / "hq5_registry.json")
    assert reg["hq_id"] == "hq5_intelligence"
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

    assert total_rules >= 48
    assert len(unique_sources) >= 18

    pack_text = (hq5_dir / "BURNER_ACCOUNT_STARTER_PACK.md").read_text(encoding="utf-8")
    for handle in MATHIS_STARTER_ACCOUNTS:
        assert handle in pack_text
    for q in MATHIS_SEARCH_QUERIES:
        assert q in pack_text
    # Darija Arabic-script section & OPSEC lock check
    assert "الدارجة المغربية" in pack_text
    assert "Claire" in pack_text and "Valeria" in pack_text and "Daniel" in pack_text


def test_zero_click_url_sanitizer_and_burner_opsec_locks():
    for bad_url in (
        "https://linktw.in/lpsneg",
        "http://linktwin.co/wrkpfe",
        "https://www.amazon.com/dp/B0GSP9ZCBF?tag=maas",
        "https://amzn.to/3xyz123",
        "linktw.in/oicijc",
    ):
        assert is_blocked_external_url(bad_url) is True
        with pytest.raises(ZeroClickAttributionViolation):
            assert_zero_click_safe_url(bad_url)

    assert assert_zero_click_safe_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ").startswith("https://www.youtube.com")

    for forbidden_handle in (*ACTIVE_FB_PAGES, "claire", "Valeria", "daniel", "MAYA", "@sofiabienestar"):
        with pytest.raises(ProtectedBurnerHandleViolation):
            assert_safe_burner_handle(forbidden_handle)

    assert assert_safe_burner_handle("@mattwalterfit") == "@mattwalterfit"


def test_burner_outlier_radar_offline_fixture_and_compliance(tmp_path: Path):
    # Copy competitors_probe.json into tmp_path
    comp_dir = tmp_path / "ceo-visual-cinema" / "data"
    comp_dir.mkdir(parents=True)
    comp_src = REPO_ROOT / "ceo-visual-cinema" / "data" / "competitors_probe.json"
    comp_dir.joinpath("competitors_probe.json").write_text(comp_src.read_text(encoding="utf-8"), encoding="utf-8")

    # Fixture with FDA medical claim & recent <30d outlier
    res = run_radar(
        tmp_path,
        live=False,
        fixture_candidates=[
            {
                "candidate_id": "fix_fda_1",
                "title": "I cured diabetes and lost 15 lbs lowering blood sugar with Ozempic drink",
                "url": "https://www.youtube.com/watch?v=abc12345",
                "views": 500000,
                "baseline_views": 20000,
                "age_days": 5,
                "niche_lane": "supplements/recipes",
            }
        ],
        write_outputs=True,
    )
    radar = res["radar"]
    briefs = res["briefs"]
    assert radar["summary"]["total_candidates"] >= 13
    assert (tmp_path / "scratch" / "hq5_outlier_radar_latest.json").is_file()
    assert (tmp_path / "plans" / "hq5_to_hq2_hook_briefs.json").is_file()

    flagged = [c for c in radar["candidates"] if c["candidate_id"] == "fix_fda_1"][0]
    assert flagged["fda_ftc_risk"] == "HIGH"
    assert flagged["is_recent_30d"] is True
    assert flagged["recency_boost"] == 1.5
    assert flagged["views_to_baseline_ratio"] == 25.0

    # Generated HQ-2 briefs must NEVER leak FDA claims, Maya, gendered vocatives, or blocked URLs
    assert briefs["briefs_count"] >= 6
    for b in briefs["briefs"]:
        blob = json.dumps(b, ensure_ascii=False)
        text = " ".join(str(b.get(k) or "") for k in ("hook_en", "hook_es", "product_bridge_en", "product_bridge_es", "cta_en", "cta_es"))
        assert not find_fda_medical_claims(text)
        assert not MAYA_RE.search(blob)
        assert not find_gendered_viewer_vocatives(f"{b['hook_es']} {b['product_bridge_es']} {b['cta_es']}")
        assert not is_blocked_external_url(blob)

    # Injecting blocked URL in fixture fails closed
    with pytest.raises(ZeroClickAttributionViolation):
        run_radar(
            tmp_path,
            live=False,
            fixture_candidates=[{"url": "https://linktw.in/lpsneg", "title": "bad"}],
            write_outputs=False,
        )


def test_ingest_burner_exports_valid_and_fail_closed(tmp_path: Path):
    comp_dir = tmp_path / "ceo-visual-cinema" / "data"
    comp_dir.mkdir(parents=True)
    comp_src = REPO_ROOT / "ceo-visual-cinema" / "data" / "competitors_probe.json"
    comp_dir.joinpath("competitors_probe.json").write_text(comp_src.read_text(encoding="utf-8"), encoding="utf-8")

    # 1. Valid JSONL ingest
    inbox_ok = tmp_path / "inbox.jsonl"
    inbox_ok.write_text(
        json.dumps(
            {
                "url": "https://www.instagram.com/reel/CxExample123/",
                "creator": "mattwalterfit",
                "hook_text": "Stop buying overpriced supplements until you check this label",
                "views": 240000,
                "followers": 30000,
                "age_days": 8,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    res = ingest_burner_file(inbox_ok, repo_root=tmp_path, refresh_radar=True)
    assert res["ok"] is True
    assert res["ingested_count"] == 1
    assert (tmp_path / "scratch" / "burner_manual_ingested.json").is_file()
    assert res["radar_summary"]["manual_burner_count"] == 1

    # 2. Fail-closed CLI exit 2 on linktw.in / amazon.com
    bad_url_file = tmp_path / "bad_url.jsonl"
    bad_url_file.write_text(json.dumps({"url": "https://linktw.in/lpsneg", "creator": "mattwalterfit"}) + "\n", encoding="utf-8")
    proc_url = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "hq5" / "ingest_burner_exports.py"), "--input", str(bad_url_file)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_url.returncode == 2
    assert "BURNER_INGEST_REJECTED" in proc_url.stderr

    bad_amz_file = tmp_path / "bad_amz.txt"
    bad_amz_file.write_text("https://www.amazon.com/dp/B0GSP9ZCBF|test hook|1000|100\n", encoding="utf-8")
    proc_amz = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "hq5" / "ingest_burner_exports.py"), "--input", str(bad_amz_file)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_amz.returncode == 2

    # 3. Fail-closed CLI exit 2 on active fleet handle / Claire / Valeria / Daniel / Maya
    bad_handle_file = tmp_path / "bad_handle.csv"
    bad_handle_file.write_text("url,burner_account,hook_text\nhttps://www.instagram.com/reel/Abc/,sofia,test\n", encoding="utf-8")
    proc_handle = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "hq5" / "ingest_burner_exports.py"), "--input", str(bad_handle_file)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_handle.returncode == 2


def test_all_6_hq5_gates_vetos_and_honest_live_scorecard():
    # Porter vetos on blocked URL or FDA leak in briefs
    p_url_veto = evaluate_porter_outlier_radar(
        REPO_ROOT,
        radar_override={"candidates": [{"url": "https://linktw.in/bad", "hook_archetype": "reaction_recipe"}]},
        briefs_override={"briefs": []},
    )
    assert p_url_veto["veto"] is True
    assert p_url_veto["status"] == "CRITICAL_VETO"
    assert any(i["code"] == "VETO-POR-ZERO-CLICK-BREACH" for i in p_url_veto["failing_items"])

    p_fda_veto = evaluate_porter_outlier_radar(
        REPO_ROOT,
        radar_override={"candidates": []},
        briefs_override={"briefs": [{"brief_id": "B1", "hook_en": "Cures diabetes fast", "hook_es": "Maya", "product_bridge_en": "", "product_bridge_es": "", "cta_en": "", "cta_es": ""}]},
    )
    assert p_fda_veto["veto"] is True
    assert any(i["code"] == "VETO-POR-FDA-BRIEF-LEAK" for i in p_fda_veto["failing_items"])

    # Munger veto on MA != 280
    m_veto = evaluate_munger_unit_economics(REPO_ROOT, munger_overrides={"morocco_dev_clicks": 281})
    assert m_veto["veto"] is True
    assert any(i["code"] == "VETO-MUN-ZERO-CLICK-280" for i in m_veto["failing_items"])

    # Duke vetos on Maya & wifi_on != 0
    d_veto = evaluate_duke_kill_list_ev(REPO_ROOT, duke_overrides={"maya_injected": True, "p2_wifi_on": 1})
    assert d_veto["veto"] is True
    d_codes = {i["code"] for i in d_veto["failing_items"]}
    assert "VETO-DUK-MAYA-ACTIVE" in d_codes
    assert "VETO-DUK-WIFI-BREACH" in d_codes

    # Silver veto on MA != 280 & calibrated P10/P50/P90 check
    s_veto = evaluate_silver_signal_forecast(REPO_ROOT, silver_overrides={"morocco_dev_clicks": 279})
    assert s_veto["veto"] is True
    assert any(i["code"] == "VETO-SIL-MA-HYGIENE" for i in s_veto["failing_items"])
    s_live = evaluate_silver_signal_forecast(REPO_ROOT)
    bands = s_live["metrics"]["forecast_30d_bands"]
    assert bands["p10_orders_30d"] <= bands["p50_orders_30d"] <= bands["p90_orders_30d"]

    # Campbell geo arbitrage check
    c_live = evaluate_campbell_geo_arbitrage(REPO_ROOT)
    assert c_live["metrics"]["yt_oicijc_count"] >= 24
    assert c_live["metrics"]["yt_remaining_lpsneg_count"] == 0

    # Rumelt veto on missing/empty briefs feed
    r_veto = evaluate_rumelt_strategy_kernel(REPO_ROOT, briefs_override={"briefs": []})
    assert r_veto["veto"] is True
    assert any(i["code"] == "VETO-RUM-NO-BRIEF-FEED" for i in r_veto["failing_items"])

    # Zero pbcopy calls across scripts/hq5/*.py
    pbcopy_re = re.compile(r"(?:subprocess\.\w+|os\.system|os\.popen|Popen|shutil\.which)\([^)]*['\"]pbcopy['\"]", re.I)
    for pyf in (REPO_ROOT / "scripts" / "hq5").glob("*.py"):
        assert not pbcopy_re.search(pyf.read_text(encoding="utf-8")), f"pbcopy reference in {pyf.name}"

    # Full scorecard dry-run against real workspace (after radar ran)
    sc = run_scorecard(REPO_ROOT, write_outputs=False)
    assert sc["hq_id"] == "hq5_intelligence"
    assert sc["weights_sum"] == pytest.approx(1.0)
    assert sc["morocco_dev_clicks"] == MOROCCO_DEV_CLICKS_LOCK
    assert sc["zero_click_lock_ok"] is True
    assert sc["zero_maya_ok"] is True
    assert sc["p2_p4_wifi_zero_ok"] is True
    assert sc["hq5_score"] < 100.0  # Honest real-data scoring, no fake 100s
    assert len(render_compact(sc).splitlines()) <= 12
