#!/usr/bin/env python3
"""Comprehensive TDD & adversarial test suite for Station Memory OS v1 Phase P0."""
from __future__ import annotations

import csv
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
VIEWER_DIR = REPO_ROOT / "fleet-performance-viewer"
for p in (REPO_ROOT, VIEWER_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import duckdb_waterfall  # noqa: E402
from scripts import compile_directives_index as cdi  # noqa: E402
from scripts import compile_world_state as cws  # noqa: E402
from scripts import company_os_gate as cog  # noqa: E402
from scripts import station_mem  # noqa: E402


def _write_json(path: Path, payload: object, mtime: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))


# ---------------------------------------------------------------------------
# Deliverable 1: State Plane .gitignore & Directives Index Compiler
# ---------------------------------------------------------------------------


def test_state_gitignore_and_directives_index_lifecycle(tmp_path: Path) -> None:
    gi = REPO_ROOT / "state" / ".gitignore"
    assert gi.is_file(), "Missing state/.gitignore"
    gi_txt = gi.read_text(encoding="utf-8")
    for pattern in ("ledger.sqlite", "ledger.sqlite-wal", "ledger.sqlite-shm", "world_state.json", "*.lock"):
        assert pattern in gi_txt

    # Synthetic directive lifecycle: ACTIVE -> EXPIRED, countersign positive vs negative, supersedes
    ddir = tmp_path / "ops" / "ceo_directives"
    ddir.mkdir(parents=True)
    (ddir / "2026-12-17_window_auth.md").write_text(
        "# 6h Auto Auth\n"
        "**Issued:** `2026-12-17T17:50Z`\n"
        "**Window:** `2026-12-17 17:50 UTC` -> `2026-12-17 23:50 UTC`\n"
        "Full-auto window with unchanged hard locks.\n",
        encoding="utf-8",
    )
    (ddir / "2026-12-17_old_policy.md").write_text(
        "# Old Policy\n**Issued:** `2026-12-17T10:00Z`\nLegacy rule.\n",
        encoding="utf-8",
    )
    (ddir / "2026-12-17_new_policy.md").write_text(
        "---\nid: 2026-12-17_new_policy\nissued_at_utc: 2026-12-17T12:00:00Z\nsupersedes: 2026-12-17_old_policy\n---\n# New Policy\n",
        encoding="utf-8",
    )

    # Before 23:50Z -> window_auth is ACTIVE
    t_before = 1797548400.0  # 2026-12-17T23:00:00Z
    idx_before = cdi.compile_directives_index(tmp_path, now_ts=t_before)
    by_id = {d["id"]: d for d in idx_before["directives"]}
    assert by_id["2026-12-17_window_auth"]["status"] == "ACTIVE"
    assert by_id["2026-12-17_window_auth"]["countersign_scopes"] == []
    assert by_id["2026-12-17_old_policy"]["status"] == "SUPERSEDED"
    assert by_id["2026-12-17_new_policy"]["status"] == "ACTIVE"

    # After 23:50Z -> window_auth MUST flip to EXPIRED
    t_after = 1797552000.0  # 2026-12-18T00:00:00Z
    idx_after = cdi.compile_directives_index(tmp_path, now_ts=t_after)
    by_id_after = {d["id"]: d for d in idx_after["directives"]}
    assert by_id_after["2026-12-17_window_auth"]["status"] == "EXPIRED"
    assert "2026-12-17_window_auth" not in idx_after["active_ids"]

    # Live repo ops/directives_index.json exists, indexes all 3 live directives, and distinguishes countersign grant vs denial
    live_idx_path = REPO_ROOT / "ops" / "directives_index.json"
    assert live_idx_path.is_file()
    live_idx = json.loads(live_idx_path.read_text(encoding="utf-8"))
    assert live_idx["directives_count"] >= 3
    live_by_id = {d["id"]: d for d in live_idx["directives"]}
    assert live_by_id["2026-12-17_6h_full_auto_authorization"]["countersign_scopes"] == []
    assert "scripts/pre_ship_media_qa_gate.py" in live_by_id["2026-12-17_fp_council_p0_p2_countersign"]["countersign_scopes"]


# ---------------------------------------------------------------------------
# Deliverable 2: Tier-0 World State Compiler (EXPIRED_REFUSED=null, <8KB, <2s)
# ---------------------------------------------------------------------------


def test_compile_world_state_expired_refused_null_and_zero_m41a_fallback(tmp_path: Path) -> None:
    now_ts = 1797550200.0  # 2026-12-17T23:30:00Z
    stale_20h = now_ts - 20 * 3600.0
    stale_3h = now_ts - 3 * 3600.0

    # Stale waterfall (>1h), stale immune (>30m), stale flow balance (>12h), stale live P1 schedule (>12h)
    _write_json(
        tmp_path / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json",
        {
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stale_3h)),
            "waterfall": {"morocco_dev_clicks": 280, "est_net_comm_150_usd": 2184.98},
            "per_page": [{"page_key": "elena", "bio_us_clicks": 1, "dm_us_clicks": 0}],
        },
        mtime=stale_3h,
    )
    _write_json(
        tmp_path / "plans" / "immune_status.json",
        {
            "ts": stale_3h,
            "overall_status": "HEALTHY",
            "summary": {"p0_alerts": 0, "p1_alerts": 0},
            "alerts": [],
            "modules": {"phones": {"P2": {"wifi_on": 0, "ssh_ok": True}, "P4": {"wifi_on": 0, "ssh_ok": True}}},
        },
        mtime=stale_3h,
    )
    _write_json(
        tmp_path / "scratch" / "live_flow_balance_20261216_1545z.json",
        {"captured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stale_20h)), "live_credits_remaining": 11604},
        mtime=stale_20h,
    )
    _write_json(
        tmp_path / "scratch" / "live_p1_block7_schedule.json",
        [{"page_key": "sofia", "status": "mbs_scheduled", "scheduled_ts": now_ts + 8 * 86400}],
        mtime=stale_20h,
    )
    # Plant a tempting m41a file for phone4 (even with fresh future slots) — world_state MUST NEVER read m41a!
    _write_json(
        tmp_path / "scratch" / "m41a" / "p4" / "block7_schedule.json",
        [{"page_key": "grace", "status": "mbs_scheduled", "scheduled_ts": now_ts + 10 * 86400}],
        mtime=now_ts - 60,
    )

    ws = cws.compile_world_state(tmp_path, now_ts=now_ts)
    # Every expired source MUST refuse its value to None (null) with stale_reason
    assert ws["hard_locks"]["morocco_dev_clicks"]["freshness_state"] == "EXPIRED_REFUSED"
    assert ws["hard_locks"]["morocco_dev_clicks"]["value"] is None
    assert ws["hard_locks"]["p2_wifi_on"]["freshness_state"] == "EXPIRED_REFUSED"
    assert ws["hard_locks"]["p2_wifi_on"]["value"] is None
    assert ws["hard_locks"]["p4_wifi_on"]["freshness_state"] == "EXPIRED_REFUSED"
    assert ws["hard_locks"]["p4_wifi_on"]["value"] is None
    assert ws["kpis"]["revenue_30d_mature_usd"]["value"] is None
    assert ws["kpis"]["us_clicks_by_page"]["value"] is None
    assert ws["kpis"]["flow_credits_remaining"]["freshness_state"] == "EXPIRED_REFUSED"
    assert ws["kpis"]["flow_credits_remaining"]["value"] is None
    assert ws["kpis"]["runway_days_by_device"]["phone1"]["freshness_state"] == "EXPIRED_REFUSED"
    assert ws["kpis"]["runway_days_by_device"]["phone1"]["value"] is None
    # m41a for phone4 MUST NOT be substituted!
    assert ws["kpis"]["runway_days_by_device"]["phone4"]["freshness_state"] == "EXPIRED_REFUSED"
    assert ws["kpis"]["runway_days_by_device"]["phone4"]["value"] is None
    assert "EXPIRED_REFUSED:immune_status" in ws["open_p0_blockers"]

    # Now test STALE_WARN (between 1x and 2x max_age_s) vs FRESH
    f_warn = cws.evaluate_freshness(now_ts - 2400, now_ts, 1800, "duckdb_waterfall")
    assert f_warn["freshness_state"] == "STALE_WARN" and f_warn["stale_warning"] is True
    f_ok = cws.evaluate_freshness(now_ts - 120, now_ts, 1800, "duckdb_waterfall")
    assert f_ok["freshness_state"] == "FRESH"


def test_compile_world_state_cli_live_binary_gate() -> None:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "compile_world_state.py"), "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    elapsed_s = time.perf_counter() - t0
    assert proc.returncode == 0, proc.stderr
    assert elapsed_s < 2.0, f"compile_world_state.py took {elapsed_s:.3f}s (>=2s)"
    raw_bytes = len(proc.stdout.encode("utf-8"))
    assert raw_bytes < 8192, f"world_state.json size {raw_bytes} B >= 8192 B"
    data = json.loads(proc.stdout)
    assert data["schema_version"] == "1.0.0"
    assert (REPO_ROOT / "state" / "world_state.json").is_file()
    assert (REPO_ROOT / "state" / "world_state.json").stat().st_size < 8192

    # Verify 0 silent expired fallbacks anywhere in gated fields
    def _assert_no_silent_expired(node: object) -> None:
        if isinstance(node, dict):
            if node.get("freshness_state") == "EXPIRED_REFUSED" and "value" in node:
                assert node["value"] is None, f"Silent expired fallback leaked value: {node}"
                assert node.get("stale_reason"), f"EXPIRED_REFUSED missing stale_reason: {node}"
            for v in node.values():
                _assert_no_silent_expired(v)
        elif isinstance(node, list):
            for v in node:
                _assert_no_silent_expired(v)

    _assert_no_silent_expired(data)


# ---------------------------------------------------------------------------
# Deliverable 3: Zero-Daemon Local Memory Ledger (SQLite WAL/FTS5 + TSV Parity)
# ---------------------------------------------------------------------------


def test_station_mem_admission_gates_supersession_and_tsv_parity(tmp_path: Path) -> None:
    ev_file = tmp_path / "scratch" / "proof.json"
    _write_json(ev_file, {"ok": True})

    # 1. Reject summary > 240 chars
    with pytest.raises(station_mem.LedgerValidationError, match="240"):
        station_mem.append_decision(
            tmp_path,
            {
                "kind": "DISCOVERY",
                "summary": "x" * 241,
                "evidence_paths": ["scratch/proof.json"],
                "producer_conv_id": "conv_a",
            },
        )

    # 2. Reject missing on-disk evidence path
    with pytest.raises(station_mem.LedgerValidationError, match="does not exist"):
        station_mem.append_decision(
            tmp_path,
            {
                "kind": "DISCOVERY",
                "summary": "Valid short summary",
                "evidence_paths": ["scratch/does_not_exist.json"],
                "producer_conv_id": "conv_a",
            },
        )

    # 3. Reject self-verification on VERIFIED_SHIP and LOCK_CHANGE (Builder != Verifier)
    with pytest.raises(station_mem.LedgerValidationError, match="verifier_conv_id"):
        station_mem.append_decision(
            tmp_path,
            {
                "kind": "VERIFIED_SHIP",
                "summary": "Unverified ship attempt",
                "evidence_paths": ["scratch/proof.json"],
                "producer_conv_id": "builder_1",
            },
        )
    with pytest.raises(station_mem.LedgerValidationError, match="self-verification"):
        station_mem.append_decision(
            tmp_path,
            {
                "kind": "LOCK_CHANGE",
                "summary": "Self-verified lock change attempt",
                "evidence_paths": ["scratch/proof.json"],
                "producer_conv_id": "builder_1",
                "verifier_conv_id": "builder_1",
            },
        )

    # 4. Append valid events + supersede one -> verify TSV/JSONL/SQLite exact parity & blind exclusion
    e1 = station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_old_elena",
            "kind": "DISCOVERY",
            "severity": "P0",
            "entities": ["elena", "bio"],
            "scopes": ["bio_plumbing"],
            "summary": "Old hypothesis: elena bio broken",
            "evidence_paths": ["scratch/proof.json"],
            "producer_conv_id": "conv_builder_x",
        },
    )
    e2 = station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_new_elena",
            "kind": "VERIFIED_SHIP",
            "severity": "P0",
            "entities": ["elena", "bio", "npgjdi"],
            "scopes": ["bio_plumbing"],
            "summary": "Elena bio link live with npgjdi us_clicks=1",
            "evidence_paths": ["scratch/proof.json"],
            "supersedes_event_id": e1["event_id"],
            "producer_conv_id": "conv_builder_x",
            "verifier_conv_id": "conv_verifier_y",
        },
    )
    assert e2["verified"] is True

    ver = station_mem.verify_ledger(tmp_path)
    assert ver["ok"] is True, ver["errors"]
    assert ver["jsonl_rows"] == 2
    assert ver["tsv_data_rows"] == 2
    assert ver["sqlite_decision_rows"] == 2
    assert ver["journal_mode"] == "wal"

    # Superseded event hidden by default, shown with include_superseded=True
    rec_default = station_mem.recall_events(tmp_path, "elena bio")
    ids_default = [r["event_id"] for r in rec_default["results"]]
    assert "evt_new_elena" in ids_default
    assert "evt_old_elena" not in ids_default

    rec_all = station_mem.recall_events(tmp_path, "elena bio", include_superseded=True)
    ids_all = [r["event_id"] for r in rec_all["results"]]
    assert "evt_old_elena" in ids_all and "evt_new_elena" in ids_all

    # Blind verifier exclusion removes builder's events
    rec_blind = station_mem.recall_events(tmp_path, "elena bio", exclude_conv="conv_builder_x")
    assert rec_blind["count"] == 0


def test_station_mem_live_rebuild_recall_elena_bio_under_50ms_and_tsv_parity() -> None:
    p_reb = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "station_mem.py"), "rebuild", "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert p_reb.returncode == 0, p_reb.stderr
    reb = json.loads(p_reb.stdout)
    assert reb["ok"] is True and reb["daemons"] == 0
    assert reb["decisions_count"] >= 5
    assert reb["tsv_data_rows"] == reb["decisions_count"]

    # Exact raw JSONL vs TSV data-row parity check
    jsonl_lines = [ln for ln in (REPO_ROOT / "state" / "decisions.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    with open(REPO_ROOT / "state" / "decisions.tsv", "r", encoding="utf-8", newline="") as fh:
        tsv_rows = list(csv.reader(fh, delimiter="\t"))
    assert len(tsv_rows) - 1 == len(jsonl_lines)

    # In-process FTS5 recall strictly < 50ms
    res = station_mem.recall_events(REPO_ROOT, "elena bio")
    assert res["daemons"] == 0
    assert res["elapsed_ms"] < 50.0, f"FTS5 recall took {res['elapsed_ms']}ms (>=50ms)"
    assert res["count"] >= 1
    assert any("elena" in r["summary"].lower() or "npgjdi" in r["summary"].lower() for r in res["results"])

    # Verify CLI recall & verify-ledger exit 0
    p_rec = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "station_mem.py"), "recall", "elena bio", "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert p_rec.returncode == 0, p_rec.stderr
    cli_res = json.loads(p_rec.stdout)
    assert cli_res["count"] >= 1 and cli_res["elapsed_ms"] < 50.0 and cli_res["daemons"] == 0

    p_ver = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "station_mem.py"), "verify-ledger", "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert p_ver.returncode == 0, p_ver.stderr
    assert json.loads(p_ver.stdout)["ok"] is True


# ---------------------------------------------------------------------------
# Deliverable 4: company_os_gate.py Dynamic Balance, Unified Path, m41a Gate
# ---------------------------------------------------------------------------


def test_company_os_gate_no_dec16_hardcode_dynamic_resolution_m41a_gate_and_unified_path(tmp_path: Path) -> None:
    src = (REPO_ROOT / "scripts" / "company_os_gate.py").read_text(encoding="utf-8")
    assert "live_flow_balance_20261216_1545z.json" not in src
    assert len(src.splitlines()) < 400
    assert cog.DEFAULT_OUT_REL == Path("scratch") / "company_os_gate_latest.json"

    now_ts = 1797550200.0
    # Seed valid waterfall, immune, dashboard, submit ledger
    _write_json(
        tmp_path / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json",
        {
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 60)),
            "waterfall": {"total_views": 1000000, "morocco_dev_clicks": 280, "est_net_comm_150_usd": 45000.0, "lens_orders": 500, "lens_sales_usd": 30000.0},
            "per_page": [{"page_key": "sofia", "bio_us_clicks": 500, "dm_us_clicks": 20, "visits": 5000}],
        },
        mtime=now_ts - 60,
    )
    _write_json(
        tmp_path / "fleet-performance-viewer" / "data" / "dashboard_payload.json",
        {"generated_at_ts": now_ts - 60},
        mtime=now_ts - 60,
    )
    _write_json(
        tmp_path / "plans" / "immune_status.json",
        {"ts": now_ts - 60, "overall_status": "HEALTHY", "summary": {"p0_alerts": 0, "p1_alerts": 0}, "alerts": []},
        mtime=now_ts - 60,
    )
    _write_json(
        tmp_path / "scratch" / "flow_ultra_submit_ledger.json",
        {"halt_until_ts": 0.0, "submits": [{"ts": now_ts - 3600, "credits": 1200}]},
        mtime=now_ts - 60,
    )

    # Case A: Stale flow balance (>12h) MUST yield EXPIRED_REFUSED + live_credits_remaining=None (never 11604!)
    _write_json(
        tmp_path / "scratch" / "live_flow_balance_20261216_1545z.json",
        {"captured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 30 * 3600)), "live_credits_remaining": 11604},
        mtime=now_ts - 30 * 3600,
    )
    # Case B: Stale m41a fallback (>2h) for phone4 MUST be REFUSED (no false-green!)
    _write_json(
        tmp_path / "scratch" / "live_p1_block7_schedule.json",
        [{"page_key": "sofia", "status": "mbs_scheduled", "scheduled_ts": now_ts + 8 * 86400}],
        mtime=now_ts - 60,
    )
    # Empty live_p2 MUST NOT fall back to a stale or even populated m41a!
    _write_json(tmp_path / "scratch" / "live_p2_block7_schedule.json", [], mtime=now_ts - 60)
    _write_json(
        tmp_path / "scratch" / "m41a" / "p2" / "block7_schedule.json",
        [{"page_key": "elena", "status": "mbs_scheduled", "scheduled_ts": now_ts + 9 * 86400}],
        mtime=now_ts - 60,
    )
    _write_json(
        tmp_path / "scratch" / "m41a" / "p4" / "block7_schedule.json",
        [{"page_key": "grace", "status": "mbs_scheduled", "scheduled_ts": now_ts + 9 * 86400}],
        mtime=now_ts - 10 * 3600,
    )

    rep_stale = cog.evaluate_company_os(tmp_path, now_ts=now_ts)
    k_flow = rep_stale["kpis"]["flow_credits_burn_velocity"]
    assert k_flow["balance_freshness_state"] == "EXPIRED_REFUSED"
    assert k_flow["live_credits_remaining"] is None
    assert k_flow["status"] == "FAIL"

    k_run = rep_stale["kpis"]["scheduled_runway_days"]["by_device"]
    assert k_run["phone2"]["source"] == "scratch/live_p2_block7_schedule.json"
    assert k_run["phone2"]["runway_days"] == 0.0  # Did NOT fall back to m41a!
    assert k_run["phone4"]["freshness_state"] == "EXPIRED_REFUSED"
    assert k_run["phone4"]["m41a_fallback_refused"] is True
    assert k_run["phone4"]["runway_days_verified"] is None
    assert k_run["phone4"]["status"] == "FAIL"

    # Case C: Fresh state/flow_balance_latest.json dynamically overrides older scratch file & writes unified output + symlink
    _write_json(
        tmp_path / "state" / "flow_balance_latest.json",
        {"as_of_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 120)), "live_credits_remaining": 9500},
        mtime=now_ts - 120,
    )
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "company_os_gate.py"), "--repo-root", str(tmp_path), "--now-ts", str(now_ts), "--json", "--no-fail-exit"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["kpis"]["flow_credits_burn_velocity"]["live_credits_remaining"] == 9500
    assert out["kpis"]["flow_credits_burn_velocity"]["balance_source"] == "state/flow_balance_latest.json"
    assert out["kpis"]["flow_credits_burn_velocity"]["balance_freshness_state"] == "FRESH"
    assert (tmp_path / "scratch" / "company_os_gate_latest.json").is_file()
    compat_link = tmp_path / "scratch" / "company_os_v2_gate_latest.json"
    assert compat_link.is_symlink() or compat_link.is_file()


# ---------------------------------------------------------------------------
# Deliverable 5: duckdb_waterfall.py MISSING vs 0 + Elena npgjdi P0-A Parity
# ---------------------------------------------------------------------------


def test_duckdb_waterfall_missing_slug_returns_none_and_elena_npgjdi_parity(tmp_path: Path) -> None:
    # 1. Direct unit check: absent slug when has_per_slug_geo=True returns (None, None, None), NOT (0, 0, 0)
    assert duckdb_waterfall.parse_slug_geo_metrics(7, None, has_per_slug_geo=True) == (None, None, None)
    assert duckdb_waterfall.parse_slug_geo_metrics(7, {}, has_per_slug_geo=True) == (None, None, None)
    # Confirmed 0 US clicks (present dict) STILL returns (0, 0, 13)
    assert duckdb_waterfall.parse_slug_geo_metrics(
        13, {"clicks": 13, "external_total": 0, "us_clicks": 0, "morocco_dev_clicks": 13}, has_per_slug_geo=True
    ) == (0, 0, 13)

    # 2. Synthetic waterfall: phone1 omits npgjdi -> MISSING (not silently claimed verified 0)
    def _seed_audit(root: Path, include_p2_lt: bool) -> None:
        p1 = root / "phone1" / "station-node-control" / "data"
        p2 = root / "phone2" / "station-node-control" / "data"
        p4 = root / "phone4" / "station-node-control" / "data"
        _write_json(
            p1 / "block5_linktwin_cache.json",
            {
                "synced_at": 1797549000.0,
                "slug_clicks": {"lpsneg": 716, "npgjdi": 7},
                "geo": {
                    "countries": {"United States": 705, "Puerto Rico": 14, "Morocco": 280},
                    "total_parsed": 1218,
                    "morocco_dev_clicks": 280,
                    "per_slug": {
                        "lpsneg": {"clicks": 716, "external_total": 594, "us_clicks": 495, "morocco_dev_clicks": 110},
                    },
                },
            },
        )
        if include_p2_lt:
            _write_json(
                p2 / "block5_linktwin_cache.json",
                {
                    "synced_at": 1797549050.0,
                    "slug_clicks": {"npgjdi": 7},
                    "geo": {
                        "countries": {"United States": 705, "Puerto Rico": 14, "Morocco": 280},
                        "total_parsed": 1218,
                        "morocco_dev_clicks": 280,
                        "per_slug": {
                            "npgjdi": {"clicks": 7, "external_total": 1, "us_clicks": 1, "morocco_dev_clicks": 6},
                        },
                    },
                },
            )
        _write_json(p1 / "pages_registry.json", {"pages": [{"page_key": "sofia", "bio_link": "https://linktw.in/lpsneg"}]})
        _write_json(p2 / "pages_registry.json", {"pages": [{"page_key": "elena", "bio_link": "https://linktw.in/npgjdi"}]})
        _write_json(p4 / "pages_registry.json", {"pages": []})
        _write_json(p1 / "block8_meta_cache.json", {"by_page": {"sofia": {"ok": True, "views": 500000, "visits": 5000}}, "content_rows": []})
        _write_json(p2 / "block8_meta_cache.json", {"by_page": {"elena": {"ok": True, "views": 90000, "visits": 500}}, "content_rows": []})
        _write_json(p4 / "block8_meta_cache.json", {"by_page": {}, "content_rows": []})
        _write_json(p1 / "phase2_official_api_state.json", {"events_total": 0, "webhook_401_count": 0, "pages": {}})
        bt = root / "phone1" / "rootation-sofia" / "brave_transport.db"
        bt.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(bt))
        conn.execute("CREATE TABLE telemetry_snapshots (lens_atc INTEGER, lens_orders INTEGER, lens_sales_usd REAL)")
        conn.execute("INSERT INTO telemetry_snapshots VALUES (100, 20, 1000.0)")
        conn.execute("CREATE TABLE buyer_profiles (funnel_stage TEXT)")
        conn.execute("CREATE TABLE buyer_messages (direction TEXT)")
        conn.commit()
        conn.close()

    r_miss = tmp_path / "missing_p2"
    _seed_audit(r_miss, include_p2_lt=False)
    rep_miss = duckdb_waterfall.run_duckdb_waterfall(r_miss, out_json=None)
    by_p_miss = {r["page_key"]: r for r in rep_miss["per_page"]}
    assert by_p_miss["elena"]["bio_geo_status"] == "MISSING"
    assert by_p_miss["elena"]["bio_us_clicks_verified"] is None
    assert "npgjdi" in by_p_miss["elena"]["missing_geo_slugs"]
    assert "npgjdi" in rep_miss["missing_geo_slugs"]

    r_ok = tmp_path / "with_p2"
    _seed_audit(r_ok, include_p2_lt=True)
    rep_ok = duckdb_waterfall.run_duckdb_waterfall(r_ok, out_json=None)
    by_p_ok = {r["page_key"]: r for r in rep_ok["per_page"]}
    assert rep_ok["waterfall"]["morocco_dev_clicks"] == 280
    assert by_p_ok["elena"]["bio_geo_status"] == "PRESENT"
    assert by_p_ok["elena"]["bio_us_clicks"] >= 1
    assert by_p_ok["elena"]["bio_us_clicks_verified"] == 1
    assert "npgjdi" not in rep_ok["missing_geo_slugs"]

    # 3. Live synced snapshot check (when phone2 cache exists on disk)
    live_p2 = duckdb_waterfall.SYNC_CACHE_DIR / "phone2" / "station-node-control" / "data" / "block5_linktwin_cache.json"
    if live_p2.is_file():
        live_rep = duckdb_waterfall.run_duckdb_waterfall(duckdb_waterfall.SYNC_CACHE_DIR, out_json=None)
        live_by_page = {r["page_key"]: r for r in live_rep["per_page"]}
        assert live_rep["waterfall"]["morocco_dev_clicks"] == 280
        assert live_by_page["elena"]["bio_us_clicks"] >= 1
        assert live_by_page["elena"]["bio_geo_status"] == "PRESENT"


# ---------------------------------------------------------------------------
# Deliverable 6: Archive CEO_MASTER_CONTEXT.md + <=25-Line Redirect Tombstone
# ---------------------------------------------------------------------------


def test_ceo_master_context_archived_and_tombstone_valid() -> None:
    archived = REPO_ROOT / "docs" / "archive" / "CEO_MASTER_CONTEXT.md"
    tombstone = REPO_ROOT / "CEO_MASTER_CONTEXT.md"
    assert archived.is_file(), "Missing docs/archive/CEO_MASTER_CONTEXT.md"
    assert archived.stat().st_size > 10_000, "Archived CEO_MASTER_CONTEXT.md appears truncated"
    assert tombstone.is_file(), "Missing root CEO_MASTER_CONTEXT.md redirect tombstone"
    lines = tombstone.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 25, f"CEO_MASTER_CONTEXT.md tombstone must be <=25 lines, got {len(lines)}"
    txt = "\n".join(lines)
    for required_ptr in ("ops/worker.md", "state/world_state.json", "ops/directives_index.json"):
        assert required_ptr in txt, f"Tombstone missing pointer to {required_ptr}"


# ---------------------------------------------------------------------------
# Retry #1 Adversarial Regression Tests (P0-1, P0-2, P1-3)
# ---------------------------------------------------------------------------


def test_p0_1_append_decision_auto_rebuilds_missing_or_partial_sqlite(tmp_path: Path) -> None:
    """Fresh checkout without gitignored ledger.sqlite must rebuild N+1 decisions + gold + directives on append."""
    _write_json(tmp_path / "scratch" / "proof.json", {"ok": True})
    (tmp_path / "evals").mkdir(parents=True)
    (tmp_path / "evals" / "gold.jsonl").write_text(
        json.dumps({"id": "gold_elena_npgjdi", "title": "Elena npgjdi regression invariant", "category": "telemetry"}) + "\n",
        encoding="utf-8",
    )
    _write_json(
        tmp_path / "ops" / "directives_index.json",
        {
            "compiled_at_utc": "2026-12-17T23:00:00Z",
            "directives": [
                {
                    "id": "dir_marisol_freeze",
                    "title": "Marisol AB freeze directive",
                    "summary": "Keep Marisol PDP freeze locked",
                    "path": "ops/directives_index.json",
                    "scopes": ["marisol"],
                    "status": "ACTIVE",
                }
            ],
        },
    )

    # Seed 2 valid JSONL rows with NO ledger.sqlite and NO decisions.tsv (clean git checkout state)
    seed_rows = [
        station_mem.validate_event_record(
            {
                "event_id": "evt_seed_1",
                "ts_utc": "2026-12-17T20:00:00Z",
                "kind": "DISCOVERY",
                "severity": "P1",
                "entities": ["elena"],
                "scopes": ["telemetry"],
                "summary": "Seed hypothesis one for elena telemetry",
                "evidence_paths": ["scratch/proof.json"],
                "producer_conv_id": "conv_seed_a",
            },
            tmp_path,
        ),
        station_mem.validate_event_record(
            {
                "event_id": "evt_seed_2",
                "ts_utc": "2026-12-17T21:00:00Z",
                "kind": "DECISION",
                "severity": "P0",
                "entities": ["sofia"],
                "scopes": ["fleet"],
                "summary": "Seed decision two for sofia fleet",
                "evidence_paths": ["scratch/proof.json"],
                "producer_conv_id": "conv_seed_b",
            },
            tmp_path,
        ),
    ]
    st_dir = tmp_path / "state"
    st_dir.mkdir(parents=True)
    (st_dir / "decisions.jsonl").write_text(
        "\n".join(json.dumps(r, separators=(",", ":")) for r in seed_rows) + "\n",
        encoding="utf-8",
    )
    assert not (st_dir / "ledger.sqlite").exists()

    # Append 3rd row (superseding evt_seed_1) BEFORE any explicit rebuild
    station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_append_3",
            "ts_utc": "2026-12-17T22:00:00Z",
            "kind": "VERIFIED_SHIP",
            "severity": "P0",
            "entities": ["elena", "npgjdi"],
            "scopes": ["telemetry"],
            "summary": "Verified elena npgjdi bio fix superseding seed hypothesis",
            "evidence_paths": ["scratch/proof.json"],
            "supersedes_event_id": "evt_seed_1",
            "producer_conv_id": "conv_builder_3",
            "verifier_conv_id": "conv_verifier_3",
        },
    )

    ver = station_mem.verify_ledger(tmp_path)
    assert ver["ok"] is True, ver["errors"]
    assert ver["jsonl_rows"] == 3
    assert ver["tsv_data_rows"] == 3
    assert ver["sqlite_decision_rows"] == 3
    assert ver["journal_mode"] == "wal"

    # Gold evals + directives MUST also be indexed (3 decisions + 1 gold + 1 directive = 5)
    st = station_mem.status_ledger(tmp_path)
    assert st["sqlite_total_indexed"] == 5

    # Supersession & cross-source recall must work immediately
    rec_elena = station_mem.recall_events(tmp_path, "elena")
    ids_elena = [r["event_id"] for r in rec_elena["results"]]
    assert "evt_append_3" in ids_elena
    assert "gold:gold_elena_npgjdi" in ids_elena
    assert "evt_seed_1" not in ids_elena
    assert "dir:dir_marisol_freeze" in [r["event_id"] for r in station_mem.recall_events(tmp_path, "marisol")["results"]]

    # Simulate partial/drifted SQLite DB (1 row deleted out-of-band) -> next append must auto-heal to N+1
    conn = sqlite3.connect(str(st_dir / "ledger.sqlite"))
    conn.execute("DELETE FROM events WHERE event_id = 'evt_seed_2'")
    conn.commit()
    conn.close()
    station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_append_4",
            "ts_utc": "2026-12-17T23:00:00Z",
            "kind": "DECISION",
            "severity": "INFO",
            "entities": ["hector"],
            "scopes": ["fleet"],
            "summary": "Append four after drifted sqlite triggers full auto-rebuild",
            "evidence_paths": ["scratch/proof.json"],
            "producer_conv_id": "conv_builder_4",
        },
    )
    ver2 = station_mem.verify_ledger(tmp_path)
    assert ver2["ok"] is True, ver2["errors"]
    assert (ver2["jsonl_rows"], ver2["tsv_data_rows"], ver2["sqlite_decision_rows"]) == (4, 4, 4)


def test_p0_2_rejects_empty_sentinel_and_self_verification_conv_ids(tmp_path: Path) -> None:
    """Reject empty/whitespace/sentinel producer or verifier conv IDs across append AND verify-ledger."""
    _write_json(tmp_path / "scratch" / "proof.json", {"ok": True})

    # Exact adversarial repro: producer_conv_id="" + verifier_conv_id="unknown" on VERIFIED_SHIP
    with pytest.raises(station_mem.LedgerValidationError, match="producer_conv_id"):
        station_mem.append_decision(
            tmp_path,
            {
                "kind": "VERIFIED_SHIP",
                "summary": "Bypass attempt via blank producer and unknown verifier",
                "evidence_paths": ["scratch/proof.json"],
                "producer_conv_id": "",
                "verifier_conv_id": "unknown",
            },
        )
    assert not (tmp_path / "state" / "decisions.jsonl").exists()

    # All sentinel / empty producer_conv_id values rejected on both VERIFIED_SHIP and DISCOVERY
    for bad_prod in ("", "   ", None, "unknown", "UNKNOWN", "none", "None", "null", "n/a", "N / A", "tbd", "placeholder", "-"):
        with pytest.raises(station_mem.LedgerValidationError, match="producer_conv_id"):
            station_mem.append_decision(
                tmp_path,
                {
                    "kind": "DISCOVERY",
                    "summary": "Bad producer sentinel",
                    "evidence_paths": ["scratch/proof.json"],
                    "producer_conv_id": bad_prod,
                },
            )

    # All sentinel / empty verifier_conv_id values rejected on VERIFIED_SHIP, LOCK_CHANGE, and non-verifier kinds
    for bad_ver in ("", "   ", "unknown", "UNKNOWN", "none", "null", "NULL", "n/a", "N/A", "tbd", "placeholder"):
        with pytest.raises(station_mem.LedgerValidationError, match="verifier_conv_id"):
            station_mem.append_decision(
                tmp_path,
                {
                    "kind": "VERIFIED_SHIP",
                    "summary": "Bad verifier sentinel on verified ship",
                    "evidence_paths": ["scratch/proof.json"],
                    "producer_conv_id": "conv_real_builder",
                    "verifier_conv_id": bad_ver,
                },
            )
        with pytest.raises(station_mem.LedgerValidationError, match="verifier_conv_id"):
            station_mem.append_decision(
                tmp_path,
                {
                    "kind": "DISCOVERY",
                    "summary": "Bad verifier sentinel on discovery",
                    "evidence_paths": ["scratch/proof.json"],
                    "producer_conv_id": "conv_real_builder",
                    "verifier_conv_id": bad_ver,
                },
            )

    # Case-insensitive & whitespace-padded self-verification rejected on all kinds
    for kind in ("VERIFIED_SHIP", "LOCK_CHANGE", "DISCOVERY"):
        with pytest.raises(station_mem.LedgerValidationError, match="self-verification"):
            station_mem.append_decision(
                tmp_path,
                {
                    "kind": kind,
                    "summary": "Case/space self-verification attempt",
                    "evidence_paths": ["scratch/proof.json"],
                    "producer_conv_id": "Builder_Conv_1",
                    "verifier_conv_id": "  builder_conv_1  ",
                },
            )

    # Verify path MUST also fail-closed if a poisoned row was hand-edited into decisions.jsonl
    st_dir = tmp_path / "state"
    st_dir.mkdir(parents=True, exist_ok=True)
    poisoned = [
        {
            "event_id": "evt_poison_1",
            "ts_utc": "2026-12-17T23:00:00Z",
            "kind": "VERIFIED_SHIP",
            "severity": "P0",
            "entities": ["x"],
            "scopes": ["y"],
            "summary": "Poisoned empty producer + unknown verifier",
            "evidence_paths": ["scratch/proof.json"],
            "supersedes_event_id": None,
            "producer_role": "builder",
            "producer_conv_id": "",
            "verifier_conv_id": "unknown",
            "verified": True,
            "ttl_days": 90,
        },
        {
            "event_id": "evt_poison_2",
            "ts_utc": "2026-12-17T23:01:00Z",
            "kind": "LOCK_CHANGE",
            "severity": "P0",
            "entities": ["x"],
            "scopes": ["y"],
            "summary": "Poisoned n/a verifier",
            "evidence_paths": ["scratch/proof.json"],
            "supersedes_event_id": None,
            "producer_role": "builder",
            "producer_conv_id": "conv_real_builder",
            "verifier_conv_id": "n/a",
            "verified": True,
            "ttl_days": 90,
        },
    ]
    (st_dir / "decisions.jsonl").write_text(
        "\n".join(json.dumps(r, separators=(",", ":")) for r in poisoned) + "\n",
        encoding="utf-8",
    )
    station_mem.rebuild_ledger(tmp_path)
    ver = station_mem.verify_ledger(tmp_path)
    assert ver["ok"] is False
    assert any("evt_poison_1" in e for e in ver["errors"])
    assert any("evt_poison_2" in e for e in ver["errors"])


def test_p1_missing_bio_geo_never_collapses_to_zero_in_gate_and_world_state(tmp_path: Path) -> None:
    """bio_geo_status=='MISSING' / bio_us_clicks_verified is None MUST NOT collapse to 0 downstream."""
    wf = {
        "waterfall": {"morocco_dev_clicks": 280, "est_net_comm_150_usd": 2184.98},
        "per_page": [
            {
                "page_key": "sofia",
                "bio_us_clicks": 496,
                "bio_geo_status": "PRESENT",
                "bio_us_clicks_verified": 496,
                "dm_us_clicks": 30,
                "dm_geo_status": "PRESENT",
                "dm_us_clicks_verified": 30,
            },
            {
                "page_key": "elena",
                "bio_us_clicks": 0,
                "bio_geo_status": "MISSING",
                "bio_us_clicks_verified": None,
                "dm_us_clicks": 0,
                "dm_geo_status": "PRESENT",
                "dm_us_clicks_verified": 0,
            },
            {
                "page_key": "hector",
                "bio_us_clicks": 0,
                "bio_geo_status": "PRESENT",
                "bio_us_clicks_verified": 0,
                "dm_us_clicks": 0,
                "dm_geo_status": "PRESENT",
                "dm_us_clicks_verified": 0,
            },
            {
                "page_key": "lupita",
                "bio_us_clicks": 0,
                "bio_geo_status": "MISSING",
                "dm_us_clicks": 0,
            },
            {
                "page_key": "ray",
                "bio_us_clicks": 0,
                "bio_us_clicks_verified": None,
                "dm_us_clicks": 0,
            },
            {
                "page_key": "grace",
                "bio_us_clicks": 0,
                "bio_geo_status": "PRESENT",
                "bio_us_clicks_verified": 3,
                "dm_us_clicks": 1,
                "dm_geo_status": "PRESENT",
                "dm_us_clicks_verified": 1,
            },
        ],
    }

    # 1. company_os_gate._kpi_us_clicks_by_page()
    k2 = cog._kpi_us_clicks_by_page(wf)
    assert k2["missing_geo_pages"] == ["elena", "lupita", "ray"]
    assert k2["missing_geo_count"] == 3
    assert k2["zero_us_click_pages"] == ["hector"]
    assert k2["zero_us_click_count"] == 1
    assert "elena" not in k2["zero_us_click_pages"]
    assert k2["pages_with_us_clicks"] == 2  # sofia (526) + grace (4)
    assert k2["total_verified_page_us_clicks"] == 530
    assert k2["by_page"]["elena"]["bio_us_clicks_verified"] is None
    assert k2["by_page"]["elena"]["total_us_clicks"] is None
    assert k2["by_page"]["grace"]["bio_us_clicks_verified"] == 3
    assert k2["top_page"] == "sofia"

    # All-pages-missing edge case MUST NOT crash top_page or claim PASS / zero_us_click_pages
    k2_all_miss = cog._kpi_us_clicks_by_page(
        {
            "waterfall": {"morocco_dev_clicks": 280},
            "per_page": [{"page_key": "elena", "bio_us_clicks": 0, "dm_us_clicks": 0, "bio_geo_status": "MISSING", "bio_us_clicks_verified": None}],
        }
    )
    assert k2_all_miss["zero_us_click_pages"] == []
    assert k2_all_miss["missing_geo_pages"] == ["elena"]
    assert k2_all_miss["pages_with_us_clicks"] == 0
    assert k2_all_miss["top_page"] == "none"
    assert k2_all_miss["status"] == "WARN"

    # 2. compile_world_state.compile_world_state()
    now_ts = 1797550200.0
    _write_json(
        tmp_path / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json",
        {
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 60)),
            **wf,
        },
        mtime=now_ts - 60,
    )
    ws = cws.compile_world_state(tmp_path, now_ts=now_ts)
    clicks_val = ws["kpis"]["us_clicks_by_page"]["value"]
    assert clicks_val["sofia"] == 526
    assert clicks_val["grace"] == 4
    assert clicks_val["hector"] == 0
    assert clicks_val["elena"] is None
    assert clicks_val["lupita"] is None
    assert clicks_val["ray"] is None
    assert ws["kpis"]["missing_geo_pages"] == ["elena", "lupita", "ray"]


def test_p1_corrupt_non_sqlite_ledger_recovery_and_fail_closed_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-1: Corrupt non-SQLite bytes in derived ledger.sqlite must fail-closed on verify and self-heal elsewhere."""
    _write_json(tmp_path / "scratch" / "proof.json", {"ok": True})
    (tmp_path / "evals").mkdir(parents=True)
    (tmp_path / "evals" / "gold.jsonl").write_text(
        json.dumps(
            {
                "id": "gold_corrupt_recovery",
                "title": "Elena npgjdi regression guard",
                "category": "telemetry",
                "severity": "P0",
                "tags": ["elena", "npgjdi"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    _write_json(
        tmp_path / "ops" / "directives_index.json",
        {
            "compiled_at_utc": "2026-12-17T23:00:00Z",
            "directives": [
                {
                    "id": "dir_corrupt_recovery",
                    "title": "Zero-click lock directive",
                    "summary": "Keep morocco_dev_clicks locked at 280",
                    "path": "ops/directives_index.json",
                    "scopes": ["hard_locks"],
                    "status": "ACTIVE",
                }
            ],
        },
    )

    # Seed 3 valid decisions (including 1 supersession) via canonical append
    station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_c1",
            "ts_utc": "2026-12-17T20:00:00Z",
            "kind": "DISCOVERY",
            "severity": "P1",
            "entities": ["elena", "bio"],
            "scopes": ["telemetry"],
            "summary": "Initial elena bio diagnosis hypothesis",
            "evidence_paths": ["scratch/proof.json"],
            "producer_conv_id": "conv_c1",
        },
    )
    station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_c2",
            "ts_utc": "2026-12-17T21:00:00Z",
            "kind": "VERIFIED_SHIP",
            "severity": "P0",
            "entities": ["elena", "npgjdi"],
            "scopes": ["telemetry"],
            "summary": "Elena npgjdi bio fix verified superseding initial hypothesis",
            "evidence_paths": ["scratch/proof.json"],
            "supersedes_event_id": "evt_c1",
            "producer_conv_id": "conv_c2_builder",
            "verifier_conv_id": "conv_c2_verifier",
        },
    )
    station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_c3",
            "ts_utc": "2026-12-17T22:00:00Z",
            "kind": "DECISION",
            "severity": "INFO",
            "entities": ["sofia"],
            "scopes": ["fleet"],
            "summary": "Sofia fleet cadence decision",
            "evidence_paths": ["scratch/proof.json"],
            "producer_conv_id": "conv_c3",
        },
    )

    corrupt_bytes = b"NOT_A_SQLITE_DB_CORRUPT_GARBAGE_BYTES"
    db_path = tmp_path / "state" / "ledger.sqlite"
    wal_path = tmp_path / "state" / "ledger.sqlite-wal"
    shm_path = tmp_path / "state" / "ledger.sqlite-shm"

    def _corrupt_db() -> None:
        db_path.write_bytes(corrupt_bytes)
        wal_path.write_bytes(b"STALE_CORRUPT_WAL_BYTES")
        shm_path.write_bytes(b"STALE_CORRUPT_SHM_BYTES")

    # 1. verify-ledger returns structured fail-closed error (NO unhandled sqlite3.DatabaseError, NO mutation)
    _corrupt_db()
    ver_corrupt = station_mem.verify_ledger(tmp_path)
    assert ver_corrupt["ok"] is False
    assert ver_corrupt["jsonl_rows"] == 3
    assert ver_corrupt["tsv_data_rows"] == 3
    assert ver_corrupt["sqlite_decision_rows"] == 0
    assert any("SQLite" in e or "database" in e.lower() for e in ver_corrupt["errors"])
    assert db_path.read_bytes() == corrupt_bytes

    p_ver = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "station_mem.py"), "--repo-root", str(tmp_path), "verify-ledger", "--json"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert p_ver.returncode == 2
    assert "Traceback" not in p_ver.stderr
    cli_ver = json.loads(p_ver.stdout)
    assert cli_ver["ok"] is False and cli_ver["errors"]
    assert db_path.read_bytes() == corrupt_bytes

    # status also fails-closed without traceback or mutating corrupt DB
    st_corrupt = station_mem.status_ledger(tmp_path)
    assert st_corrupt["ok"] is False and st_corrupt.get("sqlite_error")
    assert db_path.read_bytes() == corrupt_bytes

    # 2. rebuild recovers cleanly with full parity (decisions + gold + directives + WAL)
    reb = station_mem.rebuild_ledger(tmp_path)
    assert reb["ok"] is True
    assert reb["decisions_count"] == 3
    assert reb["gold_evals_indexed"] == 1
    assert reb["directives_indexed"] == 1
    ver_after_reb = station_mem.verify_ledger(tmp_path)
    assert ver_after_reb["ok"] is True, ver_after_reb["errors"]
    assert (ver_after_reb["jsonl_rows"], ver_after_reb["tsv_data_rows"], ver_after_reb["sqlite_decision_rows"]) == (3, 3, 3)
    assert ver_after_reb["journal_mode"] == "wal"

    # 3. append_decision recovers cleanly from corrupt bytes WITHOUT split-brain (N+1 == N+1 + verify PASS)
    _corrupt_db()
    station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_c4",
            "ts_utc": "2026-12-17T23:00:00Z",
            "kind": "DECISION",
            "severity": "P1",
            "entities": ["hector"],
            "scopes": ["creative"],
            "summary": "Hector native audio append after corrupt sqlite bytes",
            "evidence_paths": ["scratch/proof.json"],
            "producer_conv_id": "conv_c4",
        },
    )
    ver_after_app = station_mem.verify_ledger(tmp_path)
    assert ver_after_app["ok"] is True, ver_after_app["errors"]
    assert (ver_after_app["jsonl_rows"], ver_after_app["tsv_data_rows"], ver_after_app["sqlite_decision_rows"]) == (4, 4, 4)
    assert ver_after_app["journal_mode"] == "wal"
    st_after_app = station_mem.status_ledger(tmp_path)
    assert st_after_app["ok"] is True and st_after_app["sqlite_total_indexed"] == 6  # 4 decisions + 1 gold + 1 directive

    # Verify atomicity: if temp SQLite staging fails while DB is corrupt, JSONL and TSV MUST NOT mutate
    _corrupt_db()
    jsonl_before = (tmp_path / "state" / "decisions.jsonl").read_text(encoding="utf-8")
    tsv_before = (tmp_path / "state" / "decisions.tsv").read_text(encoding="utf-8")

    def _fail_stage(*args: object, **kwargs: object) -> object:
        raise sqlite3.DatabaseError("simulated temp staging failure")

    monkeypatch.setattr(station_mem, "_build_sqlite_temp_unlocked", _fail_stage)
    with pytest.raises(sqlite3.DatabaseError, match="simulated temp staging failure"):
        station_mem.append_decision(
            tmp_path,
            {
                "event_id": "evt_c5_must_not_land",
                "ts_utc": "2026-12-17T23:05:00Z",
                "kind": "DECISION",
                "severity": "INFO",
                "entities": ["hector"],
                "scopes": ["creative"],
                "summary": "Must never mutate JSONL or TSV if SQLite staging fails",
                "evidence_paths": ["scratch/proof.json"],
                "producer_conv_id": "conv_c5",
            },
        )
    monkeypatch.undo()
    assert (tmp_path / "state" / "decisions.jsonl").read_text(encoding="utf-8") == jsonl_before
    assert (tmp_path / "state" / "decisions.tsv").read_text(encoding="utf-8") == tsv_before

    # 4. recall_events auto-rebuilds cleanly from corrupt non-SQLite bytes
    _corrupt_db()
    rec = station_mem.recall_events(tmp_path, "elena npgjdi")
    rec_ids = [r["event_id"] for r in rec["results"]]
    assert "evt_c2" in rec_ids
    assert "evt_c1" not in rec_ids  # supersession preserved on auto-rebuild
    assert station_mem.verify_ledger(tmp_path)["ok"] is True

    # 5. query_events auto-rebuilds cleanly from corrupt non-SQLite bytes
    _corrupt_db()
    qry = station_mem.query_events(tmp_path, entity="hector", source="decision")
    assert qry["count"] == 1
    assert qry["results"][0]["event_id"] == "evt_c4"
    assert station_mem.verify_ledger(tmp_path)["ok"] is True

    # 6. Truncated/malformed SQLite binary (valid SQLite header + garbage body) fails verify cleanly and self-heals
    valid_bytes = db_path.read_bytes()
    db_path.write_bytes(valid_bytes[:100] + b"\xff" * 4096)
    ver_trunc = station_mem.verify_ledger(tmp_path)
    assert ver_trunc["ok"] is False and ver_trunc["errors"]
    assert station_mem.rebuild_ledger(tmp_path)["ok"] is True
    assert station_mem.verify_ledger(tmp_path)["ok"] is True


def test_p2_non_string_conv_ids_and_empty_valid_sqlite_gold_indexing(tmp_path: Path) -> None:
    """P2 hardening: reject non-string conv_id primitives and index gold/directives on 0-row pre-existing SQLite."""
    _write_json(tmp_path / "scratch" / "proof.json", {"ok": True})
    (tmp_path / "evals").mkdir(parents=True)
    (tmp_path / "evals" / "gold.jsonl").write_text(
        json.dumps({"id": "gold_p2_check", "title": "P2 gold indexing check", "category": "eval", "severity": "P0"}) + "\n",
        encoding="utf-8",
    )

    for bad_val in (False, True, 0, 123, [], {}):
        with pytest.raises(station_mem.LedgerValidationError, match="producer_conv_id"):
            station_mem.append_decision(
                tmp_path,
                {
                    "kind": "DISCOVERY",
                    "summary": "Non-string producer primitive",
                    "evidence_paths": ["scratch/proof.json"],
                    "producer_conv_id": bad_val,
                },
            )
        with pytest.raises(station_mem.LedgerValidationError, match="verifier_conv_id"):
            station_mem.append_decision(
                tmp_path,
                {
                    "kind": "VERIFIED_SHIP",
                    "summary": "Non-string verifier primitive",
                    "evidence_paths": ["scratch/proof.json"],
                    "producer_conv_id": "conv_real_builder",
                    "verifier_conv_id": bad_val,
                },
            )

    # Pre-create a valid WAL SQLite DB with empty schema (0 decisions, 0 gold) and 0-row JSONL
    db_path = tmp_path / "state" / "ledger.sqlite"
    conn = station_mem._connect_sqlite(db_path)
    station_mem._init_schema(conn)
    conn.close()

    station_mem.append_decision(
        tmp_path,
        {
            "event_id": "evt_first_after_empty_sqlite",
            "ts_utc": "2026-12-17T23:30:00Z",
            "kind": "DECISION",
            "severity": "INFO",
            "entities": ["memory_os"],
            "scopes": ["architecture"],
            "summary": "First decision after pre-existing empty valid sqlite",
            "evidence_paths": ["scratch/proof.json"],
            "producer_conv_id": "conv_first",
        },
    )
    st = station_mem.status_ledger(tmp_path)
    assert st["ok"] is True
    assert st["sqlite_total_indexed"] == 2  # 1 decision + 1 gold
    assert station_mem.verify_ledger(tmp_path)["ok"] is True
