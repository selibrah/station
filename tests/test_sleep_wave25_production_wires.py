#!/usr/bin/env python3
"""Regression tests for SLEEP-WAVE-2.5's 4 production wires (Company OS v2 live wiring)."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import company_os_gate as cog
from scripts import run_all_hqs_boardroom as br
from scripts import run_compounding_flywheel_daily as cfd
from scripts.hq1 import live_telemetry_sync as lts


def test_company_os_gate_flow_cap_matches_clean_flow_single_clip() -> None:
    assert cog.FLOW_MAX_SUBMITS_PER_3H == 3
    loc = len((REPO_ROOT / "scripts" / "company_os_gate.py").read_text(encoding="utf-8").splitlines())
    assert loc < 400


def test_live_telemetry_sync_wires_company_os_gate_failsafe(tmp_path: Path) -> None:
    # Missing script inside isolated tmp_path must gracefully skip without breaking sync
    skipped = lts._refresh_company_os_gate(tmp_path)
    assert skipped["ok"] is True
    assert skipped["skipped"] is True

    # Real gate execution with mocked run_cmd writes scratch/company_os_gate_latest.json
    (tmp_path / "scripts").mkdir(parents=True)
    (tmp_path / "scripts" / "company_os_gate.py").write_text("# stub\n", encoding="utf-8")
    fake_payload = {
        "overall_verdict": "PASS",
        "gate_pass": True,
        "truth_score": 91.5,
        "kpis": {"active_p0_count": {"p0_count": 0}},
    }

    def fake_run(cmd: list[str], *, timeout: float = 45.0) -> subprocess.CompletedProcess[str]:
        assert "--json" in cmd
        assert "--no-fail-exit" in cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(fake_payload), stderr="")

    res = lts._refresh_company_os_gate(tmp_path, run_cmd=fake_run)
    assert res["ok"] is True
    assert res["overall_verdict"] == "PASS"
    assert res["truth_score"] == 91.5
    assert res["active_p0_count"] == 0
    assert (tmp_path / "scratch" / "company_os_gate_latest.json").is_file()
    assert (tmp_path / "scratch" / "company_os_v2_gate_latest.json").is_file()


def test_compounding_flywheel_plist_and_invariants() -> None:
    xml = cfd.render_launchd_plist(REPO_ROOT, hour=6, minute=0)
    assert "com.station.compounding-flywheel" in xml
    assert "<key>StartCalendarInterval</key>" in xml
    assert "<integer>6</integer>" in xml
    assert "ELEMENTAL_NO_CLIPBOARD" in xml

    # Negative check: vampire invariant checker catches weakened lag lock or Maya/Marisol breach
    bad_vampire = {
        "hard_locks": {
            "morocco_dev_clicks_lock_ok": True,
            "experiment_protected": "wrong",
            "no_maya_verified": False,
            "marisol_frozen": False,
            "marisol_new_ai_reels_queued": 1,
        },
        "attribution_lag_guard": {"orders_attribution_lag_hours": 12, "min_mature_age_hours": 12.0},
        "summary": {"vampire_existing_scheduled_preserved": False},
        "revival_beads": [{"page_key": "maya"}, {"page_key": "marisol"}],
    }
    viols = cfd._verify_vampire_invariants(bad_vampire)
    assert any("VAMPIRE_LAG_LOCK_WEAKENED" in v for v in viols)
    assert any("VAMPIRE_MAYA_BEAD_EMITTED" in v for v in viols)
    assert any("VAMPIRE_MARISOL_BEAD_EMITTED" in v for v in viols)


def test_boardroom_deprecation_banner_preserves_backward_compat() -> None:
    assert br.DEPRECATED is True
    assert br.SUPERSEDED_BY == "scripts/company_os_gate.py"
    rep = br.run_boardroom(REPO_ROOT, read_cached=True, write_outputs=False)
    assert rep["deprecated"] is True
    assert rep["superseded_by"] == "scripts/company_os_gate.py"
    table = br.render_executive_table(rep)
    assert "DEPRECATED: Superseded by scripts/company_os_gate.py" in table
    assert "COMPANY OS BOARDROOM (6/6 HQs):" in table
    assert len(table.splitlines()) <= 15


def test_pre_commit_hook_and_worker_pointers_present() -> None:
    hook = REPO_ROOT / ".git" / "hooks" / "pre-commit"
    assert hook.is_file()
    assert os.access(hook, os.X_OK)
    txt = hook.read_text(encoding="utf-8")
    assert "station_arch_linter.py" in txt
    assert "test_48h_attribution_lag_lock.py" in txt
    assert "ROOT_COUNTERSIGN" in txt
    assert "preflight_browser_guard.py" in txt
    assert "pre_ship_media_qa_gate.py" in txt

    for pointer in (REPO_ROOT / "AGENTS.md", REPO_ROOT / ".gemini" / "GEMINI.md"):
        assert pointer.is_file()
        assert "ops/worker.md" in pointer.read_text(encoding="utf-8")


def test_fleet_immune_system_repo_and_bin_sha256_match() -> None:
    repo_f = REPO_ROOT / "scripts" / "fleet_immune_system.py"
    bin_f = Path("/Users/rocket/.station/bin/fleet_immune_system.py")
    assert repo_f.is_file()
    if bin_f.is_file():
        assert hashlib.sha256(repo_f.read_bytes()).hexdigest() == hashlib.sha256(bin_f.read_bytes()).hexdigest()
