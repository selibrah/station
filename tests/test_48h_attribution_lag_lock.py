#!/usr/bin/env python3
"""Comprehensive regression tests for the 48-Hour Amazon Orders Attribution Lag Lock.

Proves fail-closed enforcement across:
  1. ops/worker.md (<= 45 lines + 48h lag invariant)
  2. hq/knowledge_base/platform_rules.yaml (attribution_lag_policy schema)
  3. scripts/company_os_gate.py (< 400 LOC + KPI #1 lag metadata without threshold gaming)
  4. scripts/hq1/gate_hormozi_roi.py (MIN_MATURE_AGE_HOURS=48 + forensic staleness)
  5. scripts/hq3/vampire_kill_and_revival.py (MIN_MATURE_AGE_HOURS=48 + forensic staleness + Carlos intact)
  6. scripts/hq5/impatient_sleeping_bandit.py (MIN_ORDER_EVAL_AGE_HOURS=72 + no downweight/kill on immature 0 orders)
  7. scripts/hq5/karpathy_autoresearch_ratchet.py (MIN_ORDER_EVAL_AGE_HOURS=72 + HOLD_PENDING_48H_LAG vs REVERT)
  8. fleet-performance-viewer/duckdb_waterfall.py (additive attribution_lag_policy block)
  9. evals/gold.jsonl (permanent regression case)
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "fleet-performance-viewer") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "fleet-performance-viewer"))

import duckdb_waterfall as dw
from scripts.company_os_gate import evaluate_company_os
from scripts.hq1 import gate_hormozi_roi as hq1_hormozi
from scripts.hq2.stripe_ralph_factory import load_compound_kb, load_yaml_file
from scripts.hq3 import vampire_kill_and_revival as hq3_vkr
from scripts.hq5 import impatient_sleeping_bandit as hq5_bandit
from scripts.hq5 import karpathy_autoresearch_ratchet as hq5_ratchet


def test_ops_worker_md_has_48h_lag_lock_and_stays_le_45_lines() -> None:
    worker_md = REPO_ROOT / "ops" / "worker.md"
    lines = worker_md.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 45, f"ops/worker.md must stay <= 45 lines, got {len(lines)}"
    body = "\n".join(lines)
    assert "48h Amazon Orders Attribution Lag Lock" in body
    assert "T-48h" in body
    assert "PENDING_48H_LAG" in body
    assert "72h" in body


def test_platform_rules_yaml_codifies_48h_attribution_lag_policy() -> None:
    pr_path = REPO_ROOT / "hq" / "knowledge_base" / "platform_rules.yaml"
    parsed = load_yaml_file(pr_path)
    kb = load_compound_kb(REPO_ROOT / "hq" / "knowledge_base")
    for doc in (parsed, kb["platform_rules"]):
        pol = doc.get("attribution_lag_policy")
        assert isinstance(pol, dict), "Missing attribution_lag_policy block in platform_rules.yaml"
        assert pol["amazon_orders_attribution_lag_hours"] == 48
        assert pol["mature_cohort_min_age_hours"] == 72
        assert pol["leading_signals_0h_lag"] == ["views", "linktwin_us_clicks"]
        assert set(pol["forbidden_actions_in_lag_window"]) >= {
            "order_based_kill",
            "rpm_ratchet_revert",
            "raw_24h_48h_orders_over_clicks_cvr",
        }


def test_company_os_gate_kpi1_lag_metadata_under_400_loc_and_honest_thresholds(tmp_path: Path) -> None:
    gate_script = REPO_ROOT / "scripts" / "company_os_gate.py"
    loc = len(gate_script.read_text(encoding="utf-8").splitlines())
    assert loc < 400, f"scripts/company_os_gate.py must remain < 400 LOC, got {loc}"

    now_ts = 1797504380.0
    now_iso = dt.datetime.fromtimestamp(now_ts, tz=dt.timezone.utc).isoformat()

    # Build a synthetic repo with snapshots spanning >48h to test exact mature vs last-48h click split
    (tmp_path / "fleet-performance-viewer" / "data").mkdir(parents=True)
    (tmp_path / "plans").mkdir(parents=True)
    (tmp_path / "scratch").mkdir(parents=True)

    wf = {
        "generated_at_utc": now_iso,
        "waterfall": {
            "total_views": 1_887_691,
            "morocco_dev_clicks": 280,
            "external_clicks": 928,
            "lens_orders": 32,
            "lens_sales_usd": 1456.65,
            "est_net_comm_150_usd": 2184.98,
        },
        "per_page": [{"page_key": "sofia", "bio_us_clicks": 494, "dm_us_clicks": 27}],
    }
    (tmp_path / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json").write_text(
        json.dumps(wf), encoding="utf-8"
    )
    (tmp_path / "fleet-performance-viewer" / "data" / "dashboard_payload.json").write_text(
        json.dumps({"generated_at_ts": now_ts - 60}), encoding="utf-8"
    )
    snaps = [
        {"ts": now_ts - 50 * 3600, "clicks": 878, "orders": 23, "rev_usd": 1000.0},
        {"ts": now_ts - 24 * 3600, "clicks": 900, "orders": 28, "rev_usd": 1200.0},
        {"ts": now_ts - 60, "clicks": 928, "orders": 32, "rev_usd": 1456.65},
    ]
    (tmp_path / "fleet-performance-viewer" / "data" / "snapshots.jsonl").write_text(
        "\n".join(json.dumps(s) for s in snaps) + "\n", encoding="utf-8"
    )
    (tmp_path / "plans" / "immune_status.json").write_text(
        json.dumps({"ts": now_ts - 60, "overall_status": "GREEN", "summary": {"p0_alerts": 0, "p1_alerts": 0}, "alerts": []}),
        encoding="utf-8",
    )

    rep = evaluate_company_os(tmp_path, now_ts=now_ts)
    k1 = rep["kpis"]["7d_net_comm_run_rate_usd"]

    # Honest FAIL threshold must NOT be gamed or inflated
    assert k1["status"] == "FAIL"
    assert k1["monthly_run_rate_usd"] == pytest.approx(2184.98)
    assert k1["orders_attribution_lag_hours"] == 48

    mg = k1["maturity_guard"]
    assert mg["orders_attribution_lag_hours"] == 48
    assert mg["mature_orders_window"]["min_cohort_age_hours"] == 48
    assert mg["mature_orders_window"]["full_day_eval_age_hours"] == 72
    assert mg["mature_orders_window"]["cutoff_utc"]
    pending = mg["last_48h_clicks_orders_pending"]
    assert pending["status"] == "PENDING_48H_LAG"
    assert pending["external_clicks_in_lag_window"] == 50
    assert pending["orders_excluded_from_cvr"] is True


def test_hq1_hormozi_holds_immature_cohort_and_surfaces_forensic_staleness() -> None:
    assert hq1_hormozi.MIN_MATURE_AGE_HOURS == 48

    # Immature <48h page with 80 clicks & 0 ATC / 0 orders -> HOLD_PENDING_48H_LAG, NEVER VAMPIRE_KILL
    immature_wf = {
        "waterfall": {"est_net_comm_150_usd": 42000.0, "lens_orders": 600, "orders_needed_40k_net": 576},
        "per_page": [
            {
                "page_key": "elena",
                "bio_ext_clicks": 80,
                "dm_ext_clicks": 0,
                "visits": 1500,
                "bio_ctr_pct": 5.3,
                "lens_clicks": 80,
                "lens_atc": 0,
                "cohort_age_hours": 24.0,
            },
            {
                "page_key": "marisol",
                "bio_ext_clicks": 200,
                "dm_ext_clicks": 0,
                "visits": 4000,
                "bio_ctr_pct": 5.0,
                "lens_clicks": 200,
                "lens_atc": 35,
                "cohort_age_hours": 96.0,
            },
        ],
    }
    fresh_now = 1797504000.0
    fresh_forensic = {
        "generated_at_utc": dt.datetime.fromtimestamp(fresh_now - 3600, tz=dt.timezone.utc).isoformat(),
    }
    res_imm = hq1_hormozi.evaluate_hormozi_roi(
        REPO_ROOT,
        waterfall=immature_wf,
        forensic=fresh_forensic,
        strategy={"north_star_baseline": {"target_monthly_net_usd": 40000.0, "channel_revenue_share": {"bio_click_share_pct": 97.4, "dm_click_share_pct": 2.6}}},
        live_bios_receipt={"bios_deployed_count": 9},
        now_ts=fresh_now,
    )
    assert res_imm["metrics"]["vampire_videos"] == []
    holds = res_imm["metrics"]["vampire_holds_pending_48h_lag"]
    assert len(holds) == 1
    assert holds[0]["page_key"] == "elena"
    assert holds[0]["status"] == "HOLD_PENDING_48H_LAG"
    assert holds[0]["cohort_age_hours"] == 24.0
    assert res_imm["metrics"]["forensic_snapshot_stale"] is False
    assert 0.5 <= res_imm["metrics"]["forensic_snapshot_age_hours"] <= 1.5

    # Mature >=48h (72h) low-ATC page MUST trigger Vampire detection
    mature_wf = copy.deepcopy(immature_wf)
    mature_wf["per_page"][0]["cohort_age_hours"] = 72.0
    res_mat = hq1_hormozi.evaluate_hormozi_roi(
        REPO_ROOT,
        waterfall=mature_wf,
        forensic=fresh_forensic,
        strategy={"north_star_baseline": {"target_monthly_net_usd": 40000.0, "channel_revenue_share": {"bio_click_share_pct": 97.4, "dm_click_share_pct": 2.6}}},
        live_bios_receipt={"bios_deployed_count": 9},
        now_ts=fresh_now,
    )
    assert any(v["page_key"] == "elena" for v in res_mat["metrics"]["vampire_videos"])

    # Live repo evaluation preserves mature Carlos 3.14% ATC AND surfaces stale m43b snapshot (>24h old)
    res_live = hq1_hormozi.evaluate_hormozi_roi(REPO_ROOT)
    assert any(v["page_key"] == "carlos" and v["atc_pct"] == pytest.approx(3.14, abs=0.02) for v in res_live["metrics"]["vampire_videos"])
    assert res_live["metrics"]["forensic_snapshot_age_hours"] is not None
    assert res_live["metrics"]["forensic_snapshot_age_hours"] > 24.0
    assert res_live["metrics"]["forensic_snapshot_stale"] is True


def test_hq3_vampire_kill_holds_immature_48h_and_preserves_mature_carlos() -> None:
    assert hq3_vkr.MIN_MATURE_AGE_HOURS == 48

    # Immature elena cohort (30h old, 95 clicks, 0 ATC, 0 orders, no mature Lens DPV+ATC) -> HOLD_PENDING_48H_LAG
    plan_imm = hq3_vkr.evaluate_vampire_kill_and_revival(
        REPO_ROOT,
        atc_overrides={
            "elena": {
                "clicks": 95,
                "added_to_cart": 0,
                "atc_pct": 0.0,
                "orders": 0,
                "cohort_age_hours": 30.0,
                "mature_lens_backed": False,
            }
        },
    )
    assert "elena" not in plan_imm["summary"]["vampire_pages_flagged"]
    assert "carlos" in plan_imm["summary"]["vampire_pages_flagged"]
    holds = plan_imm["vampire_holds_pending_48h_lag"]
    assert any(h["page_key"] == "elena" and h["status"] == "HOLD_PENDING_48H_LAG" for h in holds)
    lag_guard = plan_imm["attribution_lag_guard"]
    assert lag_guard["min_mature_age_hours"] == 48
    assert lag_guard["orders_attribution_lag_hours"] == 48
    assert lag_guard["forensic_snapshot_age_hours"] is not None
    assert lag_guard["forensic_snapshot_age_hours"] > 24.0
    assert lag_guard["forensic_snapshot_stale"] is True

    # Mature elena cohort (72h old, 95 clicks, 1 ATC = 1.05%) -> MUST trigger VAMPIRE_LOW_ATC_HIGH_CLICKS
    plan_mat = hq3_vkr.evaluate_vampire_kill_and_revival(
        REPO_ROOT,
        atc_overrides={
            "elena": {
                "clicks": 95,
                "added_to_cart": 1,
                "atc_pct": 1.05,
                "orders": 0,
                "cohort_age_hours": 72.0,
            }
        },
    )
    assert "elena" in plan_mat["summary"]["vampire_pages_flagged"]
    assert plan_mat["hard_locks"]["morocco_dev_clicks_lock_ok"] is True


def test_hq5_bandit_refuses_kill_or_downweight_inside_48h_72h_lag_window() -> None:
    assert hq5_bandit.ATTRIBUTION_LAG_HOURS == 48
    assert hq5_bandit.MIN_ORDER_EVAL_AGE_HOURS == 72

    engine = hq5_bandit.ImpatientSleepingBanditEngine(seed=42)
    sofia_mature = hq5_bandit.ArmTelemetry(
        arm_id="page::sofia",
        page_key="sofia",
        phone="phone1",
        language="es-US",
        views=1_100_000,
        hold_3s_pct=37.5,
        visits=11_500,
        completion_proxy=0.45,
        bio_ext_clicks=593,
        bio_us_clicks=494,
        dm_ext_clicks=27,
        dm_us_clicks=27,
        bio_ctr_pct=5.16,
        us_bio_share_pct=83.3,
        cohort_age_hours=168.0,
        observed_orders=25,
        mature_lens_backed=True,
    )
    # Immature 24h arm with 0 orders (even flagged vampire_suspect prematurely!) MUST NOT be killed or downweighted
    elena_immature = hq5_bandit.ArmTelemetry(
        arm_id="page::elena",
        page_key="elena",
        phone="phone2",
        language="es-US",
        views=120_000,
        hold_3s_pct=36.0,
        visits=1_800,
        completion_proxy=0.42,
        bio_ext_clicks=45,
        bio_us_clicks=38,
        dm_ext_clicks=0,
        dm_us_clicks=0,
        bio_ctr_pct=2.5,
        us_bio_share_pct=84.4,
        vampire_suspect=True,
        cohort_age_hours=24.0,
        observed_orders=0,
        mature_lens_backed=False,
    )
    # Mature 72h Carlos vampire arm MUST still trigger AUTO_KILL_VAMPIRE_ANGLE & downweight
    carlos_mature = hq5_bandit.ArmTelemetry(
        arm_id="page::carlos",
        page_key="carlos",
        phone="phone1",
        language="es-US",
        views=548_200,
        hold_3s_pct=31.0,
        visits=5_200,
        completion_proxy=0.35,
        bio_ext_clicks=181,
        bio_us_clicks=93,
        dm_ext_clicks=0,
        dm_us_clicks=0,
        bio_ctr_pct=2.1,
        us_bio_share_pct=51.4,
        vampire_suspect=True,
        cohort_age_hours=120.0,
        observed_orders=1,
        mature_lens_backed=True,
    )

    res = engine.score_arms([sofia_mature, elena_immature, carlos_mature])
    by_pk = {a["page_key"]: a for a in res["arms"]}

    assert by_pk["elena"]["action"] == "HOLD_PENDING_48H_LAG"
    assert by_pk["elena"]["action"] != "AUTO_KILL_VAMPIRE_ANGLE"
    assert by_pk["elena"]["vampire_penalty"] == 1.0
    assert by_pk["elena"]["attribution_lag_status"] == "HOLD_PENDING_48H_LAG"
    assert by_pk["elena"]["signal_mode"] == "US_CLICK_SURROGATE_ONLY"

    # Zero-downweight parity: immature 0-order arm gets identical effective_allocation_score as non-suspect baseline
    elena_clean = copy.deepcopy(elena_immature)
    elena_clean.vampire_suspect = False
    elena_clean.observed_orders = None
    res_clean = hq5_bandit.ImpatientSleepingBanditEngine(seed=42).score_arms([sofia_mature, elena_clean, carlos_mature])
    by_pk_clean = {a["page_key"]: a for a in res_clean["arms"]}
    assert by_pk["elena"]["effective_allocation_score"] == by_pk_clean["elena"]["effective_allocation_score"]

    assert by_pk["carlos"]["action"] == "AUTO_KILL_VAMPIRE_ANGLE"
    assert by_pk["carlos"]["vampire_penalty"] < 1.0
    assert by_pk["carlos"]["attribution_lag_status"] == "MATURE_ELIGIBLE"

    assert res["attribution_lag_policy"]["attribution_lag_hours"] == 48
    assert res["attribution_lag_policy"]["min_order_eval_age_hours"] == 72


def test_hq5_karpathy_ratchet_blocks_false_revert_before_72h_and_allows_mature_eval(tmp_path: Path) -> None:
    assert hq5_ratchet.ATTRIBUTION_LAG_HOURS == 48
    assert hq5_ratchet.MIN_ORDER_EVAL_AGE_HOURS == 72

    # Ensure obsolete T+24h order-RPM label is removed from ratchet source
    ratchet_src = (REPO_ROOT / "scripts" / "hq5" / "karpathy_autoresearch_ratchet.py").read_text(encoding="utf-8")
    assert "live_t24h_7d_bio_rpm" not in ratchet_src
    assert "T+24h-7d Bio-150% RPM" not in ratchet_src

    genome_copy = tmp_path / "hook_dna_genome.json"
    shutil.copy2(REPO_ROOT / "data" / "hook_dna_genome.json", genome_copy)
    tsv_path = tmp_path / "decisions.tsv"
    orig_bytes = genome_copy.read_bytes()
    champ = json.loads(orig_bytes.decode("utf-8"))
    mut_id, good_cand = hq5_ratchet.propose_single_variable_challenger(champ, direction="scale_bio150_winners")

    # 1. At T+24h and T+48h with 0 Amazon orders (candidate_rpm_usd=0.0): MUST NOT REVERT -> HOLD_PENDING_48H_LAG
    for age_h in (24.0, 48.0, 60.0):
        res_hold = hq5_ratchet.run_ratchet_step(
            genome_path=genome_copy,
            candidate_genome=good_cand,
            mutation_id=f"{mut_id}_t{int(age_h)}h",
            decisions_tsv=tsv_path,
            live_metric_override={
                "champion_rpm_usd": 1200.0,
                "candidate_rpm_usd": 0.0,
                "ess": 120.0,
                "cohort_age_hours": age_h,
            },
        )
        assert res_hold["status"] == "HOLD_PENDING_48H_LAG"
        assert res_hold["decision"] == "HOLD_PENDING_48H_LAG"
        assert res_hold["decision"] != "REVERT"
        assert res_hold["signal_mode"] == "US_CLICK_SURROGATE_ONLY"
        assert genome_copy.read_bytes() == orig_bytes

    # 2. Explicit real-time US-click surrogate inside T+24h..T+48h routes strictly to US_CLICK_SURROGATE_ONLY
    res_surr = hq5_ratchet.run_ratchet_step(
        genome_path=genome_copy,
        candidate_genome=good_cand,
        mutation_id=f"{mut_id}_surrogate_t36h",
        decisions_tsv=tsv_path,
        live_metric_override={
            "champion_rpm_usd": 1000.0,
            "candidate_rpm_usd": 1350.0,
            "ess": 120.0,
            "cohort_age_hours": 36.0,
            "metric_kind": "us_click_surrogate_only",
        },
        dry_run=True,
    )
    assert res_surr["signal_mode"] == "US_CLICK_SURROGATE_ONLY"
    assert res_surr["eval_source"] == "live_us_click_surrogate_only"
    assert res_surr["decision"] == "KEEP"

    # 3. Hard Lock violation (Maya injection) even at T+24h MUST STILL REVERT immediately!
    illegal = copy.deepcopy(champ)
    illegal["active_alleles"]["persona_weights"]["maya"] = 0.05
    res_ill = hq5_ratchet.run_ratchet_step(
        genome_path=genome_copy,
        candidate_genome=illegal,
        mutation_id="mut_illegal_maya_at_24h",
        decisions_tsv=tsv_path,
        cohort_age_hours=24.0,
    )
    assert res_ill["decision"] == "REVERT"
    assert res_ill["invariants_ok"] is False

    # 4. Mature cohort (T+72h) with 0 orders MUST fail-closed and REVERT byte-identically
    res_mat_rev = hq5_ratchet.run_ratchet_step(
        genome_path=genome_copy,
        candidate_genome=good_cand,
        mutation_id=f"{mut_id}_mature_zero_t72h",
        decisions_tsv=tsv_path,
        live_metric_override={
            "champion_rpm_usd": 1200.0,
            "candidate_rpm_usd": 0.0,
            "ess": 120.0,
            "cohort_age_hours": 72.0,
        },
    )
    assert res_mat_rev["decision"] == "REVERT"
    assert res_mat_rev["eval_source"] == "live_t72h_7d_bio_rpm"
    assert res_mat_rev["reverted_byte_identical"] is True
    assert genome_copy.read_bytes() == orig_bytes

    # 5. Mature cohort (T+72h) with strict lift -> KEEP and bump version
    res_mat_keep = hq5_ratchet.run_ratchet_step(
        genome_path=genome_copy,
        candidate_genome=good_cand,
        mutation_id=f"{mut_id}_mature_lift_t72h",
        decisions_tsv=tsv_path,
        live_metric_override={
            "champion_rpm_usd": 1200.0,
            "candidate_rpm_usd": 1500.0,
            "ess": 120.0,
            "cohort_age_hours": 72.0,
        },
    )
    assert res_mat_keep["decision"] == "KEEP"
    assert res_mat_keep["eval_source"] == "live_t72h_7d_bio_rpm"
    assert json.loads(genome_copy.read_text(encoding="utf-8"))["genome_version"] == champ["genome_version"] + 1


def test_duckdb_waterfall_emits_additive_attribution_lag_policy(tmp_path: Path) -> None:
    out_path = tmp_path / "duckdb_waterfall_report.json"
    rep = dw.run_duckdb_waterfall(dw.SYNC_CACHE_DIR, out_json=out_path)
    assert out_path.is_file()
    pol = rep.get("attribution_lag_policy")
    assert isinstance(pol, dict), "Missing attribution_lag_policy in duckdb_waterfall report"
    assert pol["orders_lag_hours"] == 48
    assert pol["clicks_lag_hours"] == 0
    assert pol["do_not_divide_recent_orders_by_recent_clicks"] is True
    gen_dt = dt.datetime.fromisoformat(rep["generated_at_utc"].replace("Z", "+00:00"))
    cut_dt = dt.datetime.fromisoformat(pol["mature_cutoff_utc"].replace("Z", "+00:00"))
    delta_hours = (gen_dt - cut_dt).total_seconds() / 3600.0
    assert delta_hours == pytest.approx(48.0, abs=0.01)
    # Non-breaking check: morocco lock & per-page schema preserved
    assert rep["waterfall"]["morocco_dev_clicks"] == 280
    assert len(rep["per_page"]) >= 9


def test_gold_jsonl_contains_48h_attribution_lag_regression_case() -> None:
    gold_path = REPO_ROOT / "evals" / "gold.jsonl"
    cases = [json.loads(line) for line in gold_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    matches = [c for c in cases if "48h" in str(c.get("id", "")).lower() and "lag" in str(c.get("id", "")).lower()]
    assert len(matches) >= 1, "Missing 48h attribution lag regression case in evals/gold.jsonl"
    c = matches[0]
    assert "48" in str(c.get("invariant") or "")
    assert "72" in str(c.get("invariant") or "")
    assert c.get("verified_by")
