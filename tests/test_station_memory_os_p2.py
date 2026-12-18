#!/usr/bin/env python3
"""
Unit & adversarial tests for Station Memory OS P2:
  1. scripts/scratch_hygiene.py (Hot/Warm/Cold TTL, protected shields, APK reference
     protection, safe m41a archive + active-loader gate, manifest SHA-256) + LaunchAgent plist
  2. ~/.local/bin/emem zero-daemon SQLite FTS5 shim (status, recall, retain, <50ms, outside-repo fallback)
  3. scripts/git_checkpoint.py (--dry-run / --check lock acquire+release, main-branch block,
     immutable guard diff block, held-lock refusal, NEVER git push)
  4. scripts/compile_world_state.py corrupt non-numeric expires_at_ts hardening (NEW-R3-P2-1)
  5. evals/gold.jsonl + evals/replay_eval.py gold_028..gold_032 executable Memory-OS invariants
"""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.compile_agent_context import compile_agent_context
from scripts.compile_world_state import compile_world_state
from scripts.git_checkpoint import _check_immutable_guards, run_git_checkpoint
from scripts.scratch_hygiene import (
    M41A_NON_REQUIRED_ALLOWLIST,
    run_scratch_hygiene,
    scan_m41a_active_loaders,
)
from scripts.station_refinery import acquire_lock, release_lock, status_locks


# ---------------------------------------------------------------------------
# 1. scratch_hygiene.py (APK protection, m41a archive, Hot/Warm/Cold TTL, plist)
# ---------------------------------------------------------------------------


def test_scratch_hygiene_apk_reference_protection_and_unreferenced_reclaim(tmp_path: Path) -> None:
    """NEVER delete an APK referenced by deploy_fleet_safe.py or active code; reclaim unreferenced APKs."""
    (tmp_path / "scripts").mkdir(parents=True)
    (tmp_path / "scratch" / "apk").mkdir(parents=True)
    (tmp_path / "scratch" / "hooks_backup_p1_20261218").mkdir(parents=True)
    (tmp_path / "scratch" / "emem_backup_p2_20261218").mkdir(parents=True)

    ref_apk = tmp_path / "scratch" / "apk" / "active-fleet-v3.2.0.apk"
    unref_apk = tmp_path / "scratch" / "app-debug-arm64-stale.apk"
    prot_apk = tmp_path / "scratch" / "hooks_backup_p1_20261218" / "backup.apk"
    outside_apk = tmp_path / "releases" / "canonical.apk"
    outside_apk.parent.mkdir(parents=True)

    ref_apk.write_bytes(b"ACTIVE_APK_PAYLOAD" * 64)
    unref_apk.write_bytes(b"STALE_DUPLICATE_APK" * 128)
    prot_apk.write_bytes(b"PROTECTED_BACKUP_APK" * 32)
    outside_apk.write_bytes(b"RELEASE_CANONICAL_APK" * 64)

    # Active script references active-fleet-v3.2.0.apk
    (tmp_path / "scripts" / "deploy_fleet_safe.py").write_text(
        'APK_FILE = "scratch/apk/active-fleet-v3.2.0.apk"\n',
        encoding="utf-8",
    )

    # Dry-run MUST NOT mutate disk
    dry = run_scratch_hygiene(tmp_path, apply=False)
    assert dry["ok"] is True
    assert dry["mode"] == "dry_run"
    assert len(dry["apk_reclaim"]["reclaimed"]) == 1
    assert len(dry["apk_reclaim"]["skipped_referenced"]) == 1
    assert len(dry["apk_reclaim"]["skipped_protected"]) == 1
    assert unref_apk.is_file()
    assert ref_apk.is_file()

    # Apply reclaims ONLY the unreferenced scratch APK, preserves referenced + protected + releases/
    applied = run_scratch_hygiene(tmp_path, apply=True)
    assert applied["ok"] is True
    assert not unref_apk.exists()
    assert ref_apk.is_file()
    assert prot_apk.is_file()
    assert outside_apk.is_file()
    assert applied["apk_reclaim"]["reclaimed"][0]["sha256"]
    assert applied["manifest_path"] is not None
    manifest_file = tmp_path / applied["manifest_path"]
    assert manifest_file.is_file()
    manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert manifest_data["apk_reclaim"]["reclaimed_bytes"] == len(b"STALE_DUPLICATE_APK" * 128)


def test_scratch_hygiene_m41a_blocks_active_loader_and_archives_when_clean(tmp_path: Path) -> None:
    """Refuses to archive scratch/m41a/ if an active loader reads it; archives verified tar.gz when clean."""
    (tmp_path / "scripts").mkdir(parents=True)
    m41a_file = tmp_path / "scratch" / "m41a" / "p1" / "block7_schedule.json"
    m41a_file.parent.mkdir(parents=True)
    m41a_file.write_text('[{"status":"scheduled"}]\n', encoding="utf-8")

    # Active code loader blocks m41a archiving fail-closed
    active_loader = tmp_path / "scripts" / "live_reader.py"
    active_loader.write_text(
        'from pathlib import Path\nP = Path("scratch/m41a/p1/block7_schedule.json")\n',
        encoding="utf-8",
    )
    blocked = run_scratch_hygiene(tmp_path, apply=True)
    assert blocked["ok"] is False
    assert blocked["m41a_archive"]["status"] == "BLOCKED_ACTIVE_LOADERS"
    assert m41a_file.is_file()

    # Remove active loader -> safe verified tar.gz archive + hot m41a removed
    active_loader.unlink()
    ok_res = run_scratch_hygiene(tmp_path, apply=True)
    assert ok_res["ok"] is True
    assert ok_res["m41a_archive"]["status"] == "ARCHIVED_AND_REMOVED"
    assert not (tmp_path / "scratch" / "m41a").exists()
    arch_rel = ok_res["m41a_archive"]["archive"]["archive_path"]
    arch_file = tmp_path / arch_rel
    assert arch_file.is_file()
    with tarfile.open(arch_file, "r:gz") as tf:
        names = tf.getnames()
    assert "scratch/m41a/p1/block7_schedule.json" in names


def test_scratch_hygiene_hot_warm_cold_ttl_and_protected_receipts(tmp_path: Path) -> None:
    """Hot (<72h) & protected receipts/backups stay untouched; Warm (3-14d) archived; Cold (>14d) pruned."""
    now = 1_800_000_000.0
    sc = tmp_path / "scratch"
    sc.mkdir(parents=True)

    hot_f = sc / "recent_log.txt"
    warm_f = sc / "warm_frames.txt"
    cold_f = sc / "cold_ephemeral.txt"
    prot_old = sc / "memory_os_p1_receipt.json"
    prot_ceo = sc / "ceo_shift_old.json"
    prot_fp = sc / "fp_council_old.json"
    prot_bak = sc / "emem_backup_p2_20261218" / "memory_cli.py.bak"
    prot_bak.parent.mkdir(parents=True)

    for f, age_days in (
        (hot_f, 1.0),
        (warm_f, 6.0),
        (cold_f, 20.0),
        (prot_old, 30.0),
        (prot_ceo, 30.0),
        (prot_fp, 30.0),
        (prot_bak, 30.0),
    ):
        f.write_text(f"payload-{f.name}\n", encoding="utf-8")
        ts = now - age_days * 86400.0
        os.utime(f, (ts, ts))

    res = run_scratch_hygiene(tmp_path, apply=True, now_ts=now)
    assert res["ok"] is True
    assert hot_f.is_file()
    assert prot_old.is_file()
    assert prot_ceo.is_file()
    assert prot_fp.is_file()
    assert prot_bak.is_file()
    assert not warm_f.exists()
    assert not cold_f.exists()
    assert res["ttl_retention"]["warm_archive"]["verified"] is True
    assert len(res["ttl_retention"]["cold_pruned"]) == 1
    assert res["ttl_retention"]["cold_pruned"][0]["sha256"]


def test_scratch_hygiene_launchd_plist_valid_and_daily() -> None:
    plist_path = REPO_ROOT / "ops" / "launchd" / "com.station.scratch-hygiene.plist"
    assert plist_path.is_file()
    pl = plistlib.loads(plist_path.read_bytes())
    assert pl["Label"] == "com.station.scratch-hygiene"
    assert "--apply" in pl["ProgramArguments"]
    assert "--json" in pl["ProgramArguments"]
    assert pl["EnvironmentVariables"]["ELEMENTAL_NO_CLIPBOARD"] == "1"
    assert pl["RunAtLoad"] is False
    assert "StartCalendarInterval" in pl
    proc = subprocess.run(["plutil", "-lint", str(plist_path)], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ---------------------------------------------------------------------------
# 2. ~/.local/bin/emem Zero-Daemon Compatibility Shim (<50ms)
# ---------------------------------------------------------------------------


def test_emem_shim_status_recall_and_outside_repo_fallback(tmp_path: Path) -> None:
    emem_bin = Path.home() / ".local" / "bin" / "emem"
    assert emem_bin.is_file() and os.access(emem_bin, os.X_OK)
    env = dict(os.environ, ELEMENTAL_NO_CLIPBOARD="1")

    # Warm one call then measure status latency (<50ms SLA)
    subprocess.run([str(emem_bin), "status"], env=env, capture_output=True, text=True, timeout=10)
    t0 = time.perf_counter()
    p_st = subprocess.run([str(emem_bin), "status"], env=env, capture_output=True, text=True, timeout=10)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert p_st.returncode == 0, p_st.stderr
    assert elapsed_ms < 50.0, f"emem status took {elapsed_ms:.1f}ms (>= 50ms)"
    st_data = json.loads(p_st.stdout)
    assert st_data["ok"] is True
    assert st_data["daemons"] == 0
    assert st_data["backend"] == "sqlite_wal_fts5_stdlib"
    assert st_data["journal_mode"] == "wal"
    assert st_data["sqlite_path"].endswith("state/ledger.sqlite")

    # Recall query backed by state/ledger.sqlite
    p_rc = subprocess.run(
        [str(emem_bin), "recall", "auto", "elena", "--json", "--limit", "3"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert p_rc.returncode == 0, p_rc.stderr
    rc_data = json.loads(p_rc.stdout)
    assert rc_data["ok"] is True
    assert rc_data["daemons"] == 0
    assert rc_data["count"] >= 1

    # Graceful fallback outside repo (zero crash, zero daemon, rc=0)
    empty_dir = tmp_path / "outside_repo"
    empty_dir.mkdir()
    fb_env = dict(env, STATION_REPO_ROOT=str(empty_dir))
    p_fb = subprocess.run([str(emem_bin), "status"], cwd=str(empty_dir), env=fb_env, capture_output=True, text=True, timeout=10)
    assert p_fb.returncode == 0, p_fb.stderr
    fb_data = json.loads(p_fb.stdout)
    assert fb_data["ok"] is True
    assert fb_data["daemons"] == 0
    assert fb_data["mode"] == "fallback_outside_repo"

    # Legacy retain in isolated temp repo (never pollutes real repo!)
    iso = tmp_path / "iso_repo"
    (iso / "scripts").mkdir(parents=True)
    (iso / "scripts" / "station_mem.py").symlink_to(REPO_ROOT / "scripts" / "station_mem.py")
    iso_env = dict(env, STATION_REPO_ROOT=str(iso))
    p_rt = subprocess.run(
        [str(emem_bin), "retain", "auto", "isolated p2 retain check", "--json"],
        env=iso_env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert p_rt.returncode == 0, p_rt.stderr
    rt_data = json.loads(p_rt.stdout)
    assert rt_data["ok"] is True
    assert rt_data["daemons"] == 0
    assert (iso / "state" / "discoveries.jsonl").is_file()


# ---------------------------------------------------------------------------
# 3. scripts/git_checkpoint.py (Refinery lock acquire+release, hard locks)
# ---------------------------------------------------------------------------


def _init_temp_git_repo(tmp_path: Path, branch: str = "feat/p2-test") -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", branch], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@station.local"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "Station Test"], cwd=str(repo), check=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "preflight_browser_guard.py").write_text("# guard\n", encoding="utf-8")
    (repo / "scripts" / "pre_ship_media_qa_gate.py").write_text("# qa\n", encoding="utf-8")
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)
    return repo


def test_git_checkpoint_dry_run_acquires_and_releases_lock(tmp_path: Path) -> None:
    repo = _init_temp_git_repo(tmp_path, branch="feat/p2-test")
    res = run_git_checkpoint(repo, mode="dry_run", owner="conv_p2_test", skip_pytest=True)
    assert res["ok"] is True
    assert res["lock_acquired"] is True
    assert res["lock_released"] is True
    assert res["immutable_guards_diff_bytes"] == 0
    assert res["git_push_allowed"] is False

    # Lock MUST be FREE after exit
    rc_st, st_payload = status_locks(repo / "scratch" / "refinery_locks", leases_file=repo / "state" / "leases.json")
    assert rc_st == 0
    locks_map = st_payload.get("resources") or st_payload.get("locks") or {}
    assert locks_map["git-commit"]["state"] == "FREE"


def test_git_checkpoint_blocks_main_branch_guard_diff_and_held_lock(tmp_path: Path) -> None:
    # A. Blocks main branch & still releases lock cleanly in finally:
    main_repo = _init_temp_git_repo(tmp_path / "m", branch="main")
    res_main = run_git_checkpoint(main_repo, mode="dry_run", owner="conv_m", skip_pytest=True)
    assert res_main["ok"] is False
    assert any("BRANCH_MAIN_BLOCKED" in e for e in res_main["errors"])
    assert res_main["lock_released"] is True

    # B. Blocks immutable guard diff & still releases lock cleanly in finally:
    feat_repo = _init_temp_git_repo(tmp_path / "f", branch="feat/safe")
    (feat_repo / "scripts" / "preflight_browser_guard.py").write_text("# tampered\n", encoding="utf-8")
    res_guard = run_git_checkpoint(feat_repo, mode="dry_run", owner="conv_f", skip_pytest=True)
    assert res_guard["ok"] is False
    assert res_guard["immutable_guards_diff_bytes"] > 0
    assert any("IMMUTABLE_GUARD_MODIFIED" in e for e in res_guard["errors"])
    assert res_guard["lock_released"] is True

    # C. Refuses when git-commit lock is held by another owner (and does NOT steal/release it)
    lock_dir = feat_repo / "scratch" / "refinery_locks"
    leases_file = feat_repo / "state" / "leases.json"
    rc_h, _ = acquire_lock(lock_dir, "git-commit", owner="other_owner", ttl_sec=120, leases_file=leases_file)
    assert rc_h == 0
    try:
        res_held = run_git_checkpoint(feat_repo, mode="dry_run", owner="conv_challenger", skip_pytest=True)
        assert res_held["ok"] is False
        assert res_held["lock_acquired"] is False
        assert any("REFINERY_LOCK_HELD" in e for e in res_held["errors"])
        rc_st, st_payload = status_locks(lock_dir, leases_file=leases_file)
        assert rc_st == 0
        gc = (st_payload.get("resources") or st_payload.get("locks") or {})["git-commit"]
        assert gc["state"] == "HELD" and gc["owner"] == "other_owner"
    finally:
        release_lock(lock_dir, "git-commit", owner="other_owner", leases_file=leases_file)


# ---------------------------------------------------------------------------
# 4. compile_world_state.py corrupt expires_at_ts hardening (NEW-R3-P2-1)
# ---------------------------------------------------------------------------


def test_compile_world_state_survives_corrupt_lease_expires_at_ts(tmp_path: Path) -> None:
    (tmp_path / "ops").mkdir(parents=True)
    (tmp_path / "ops" / "worker.md").write_text("# kernel\n", encoding="utf-8")
    (tmp_path / "state").mkdir(parents=True)
    now = time.time()
    (tmp_path / "state" / "leases.json").write_text(
        json.dumps(
            {
                "leases": {
                    "l_str": {"owner_conv_id": "bad1", "expires_at_ts": "bad"},
                    "l_bool": {"owner_conv_id": "bad2", "expires_at_ts": True},
                    "l_nan": {"owner_conv_id": "bad3", "expires_at_ts": "nan"},
                    "l_inf": {"owner_conv_id": "bad4", "expires_at_ts": "inf"},
                    "l_list": {"owner_conv_id": "bad5", "expires_at_ts": [9999999999]},
                    "l_good": {"owner_conv_id": "good_owner_123", "expires_at_ts": now + 600},
                }
            }
        ),
        encoding="utf-8",
    )

    ws = compile_world_state(tmp_path, now_ts=now)
    assert len(ws["active_leases"]) == 1
    assert ws["active_leases"][0]["resource"] == "l_good"

    # Exact NEW-R3-P2-1 repro: compile_agent_context with missing world_state.json + corrupt leases.json
    res = compile_agent_context(role="builder", scope="test", repo_root=tmp_path, no_refresh=True)
    assert res["brief_markdown"].startswith("MANDATORY FIRST READ:")
    assert res["est_tokens"] <= 2500


# ---------------------------------------------------------------------------
# 5. gold_028..gold_032 executable Memory-OS invariants in evals/replay_eval.py
# ---------------------------------------------------------------------------


def test_replay_eval_executes_and_passes_gold_028_through_032() -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "evals" / "replay_eval.py"), "--json"],
        cwd=str(REPO_ROOT),
        env=dict(os.environ, ELEMENTAL_NO_CLIPBOARD="1"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["gold_cases_count"] >= 32
    assert payload["executed_invariants_failed"] == 0

    inv_map = {r["id"]: r for r in payload["invariant_results"]}
    expected_ids = (
        "gold_028_world_state_expired_refused_null_no_m41a_fallback",
        "gold_029_station_mem_sqlite_wal_fts5_parity_zero_daemons",
        "gold_030_compile_agent_context_budget_line1_and_blind_isolation",
        "gold_031_station_refinery_unified_leases_and_glob_collision",
        "gold_032_router_hook_fail_open_and_handoff_relay_ceo_delta_guard",
    )
    for gid in expected_ids:
        assert gid in inv_map, f"Missing executable invariant {gid}"
        assert inv_map[gid]["ok"] is True, f"Invariant {gid} failed: {inv_map[gid]}"


# ---------------------------------------------------------------------------
# 6. Fix Round 1 Regression Tests (P2-VER-001 through P2-VER-006)
# ---------------------------------------------------------------------------


def test_p2_ver_001_scratch_hygiene_refuses_symlink_m41a_and_escaping_subentries(tmp_path: Path) -> None:
    """P2-VER-001: Refuse symlinked scratch/, symlinked scratch/m41a, and escaping sub-symlinks without tar or rmtree."""
    outside = tmp_path / "outside_secret"
    outside.mkdir()
    victim = outside / "victim.txt"
    victim.write_text("TOP_SECRET_OUTSIDE_DATA\n", encoding="utf-8")

    # Case A: scratch/m41a is a symlink to ../outside_secret
    repo_a = tmp_path / "repo_a"
    (repo_a / "scratch").mkdir(parents=True)
    (repo_a / "scratch" / "m41a").symlink_to(outside)
    res_a = run_scratch_hygiene(repo_a, apply=True)
    assert res_a["ok"] is False
    assert res_a["m41a_archive"]["status"] == "SKIPPED_SYMLINK"
    assert any("M41A_SYMLINK_REFUSED" in e for e in res_a["errors"])
    assert not (repo_a / "docs" / "archive" / "scratch_hygiene" / "scratch_m41a_20261216.tar.gz").exists()
    assert victim.read_text(encoding="utf-8") == "TOP_SECRET_OUTSIDE_DATA\n"
    assert (repo_a / "scratch" / "m41a").is_symlink()

    # Case B: scratch/m41a is a real dir containing an escaping symlinked file & subdir
    repo_b = tmp_path / "repo_b"
    m41a_b = repo_b / "scratch" / "m41a"
    m41a_b.mkdir(parents=True)
    (m41a_b / "legit.json").write_text("{}\n", encoding="utf-8")
    (m41a_b / "evil_file.txt").symlink_to(victim)
    (m41a_b / "evil_dir").symlink_to(outside)
    res_b = run_scratch_hygiene(repo_b, apply=True)
    assert res_b["ok"] is False
    assert res_b["m41a_archive"]["status"] == "SKIPPED_SYMLINK"
    assert len(res_b["m41a_archive"].get("escaped_symlinks", [])) >= 2
    assert not (repo_b / "docs" / "archive" / "scratch_hygiene" / "scratch_m41a_20261216.tar.gz").exists()
    assert victim.read_text(encoding="utf-8") == "TOP_SECRET_OUTSIDE_DATA\n"
    assert (m41a_b / "legit.json").is_file()

    # Case C: scratch/ itself is a symlink to outside_secret
    repo_c = tmp_path / "repo_c"
    repo_c.mkdir()
    (repo_c / "scratch").symlink_to(outside)
    res_c = run_scratch_hygiene(repo_c, apply=True)
    assert res_c["ok"] is False
    assert any("SCRATCH_DIR_IS_SYMLINK" in e for e in res_c["errors"])
    assert victim.read_text(encoding="utf-8") == "TOP_SECRET_OUTSIDE_DATA\n"


def test_p2_ver_002_git_checkpoint_blocks_directory_secrets_lockfiles_and_restores_index(tmp_path: Path) -> None:
    """P2-VER-002: Enforce BAD_STAGED_RE on expanded dir paths + post-add staged index, restoring index on failure."""
    # Case A: --commit --paths . with .env, .mp4, and runtime Refinery lockfiles MUST fail with clean index
    repo_a = _init_temp_git_repo(tmp_path / "dir_secret", branch="feat/test")
    (repo_a / ".env").write_text("SECRET_TOKEN=leaked\n", encoding="utf-8")
    (repo_a / "raw.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    head_before = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(repo_a), capture_output=True, text=True, check=True
    ).stdout.strip()

    res_a = run_git_checkpoint(repo_a, mode="commit", message="sneaky env", paths=["."], skip_pytest=True)
    assert res_a["ok"] is False
    assert res_a["commit_sha"] is None
    assert res_a["lock_released"] is True
    assert any("SECRET_OR_MEDIA_STAGED" in e for e in res_a["errors"])
    head_after = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(repo_a), capture_output=True, text=True, check=True
    ).stdout.strip()
    assert head_after == head_before
    cached_a = subprocess.run(
        ["git", "diff", "--cached", "--name-only"], cwd=str(repo_a), capture_output=True, text=True, check=True
    ).stdout.strip()
    assert cached_a == "", f"Dirty staged index left behind: {cached_a}"

    # Case B: Post-add immutable guard staging via directory path (`--paths scripts`) MUST unstage & restore index
    repo_b = tmp_path / "post_add_rollback"
    repo_b.mkdir()
    subprocess.run(["git", "init", "-b", "feat/rollback"], cwd=str(repo_b), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@station.local"], cwd=str(repo_b), check=True)
    subprocess.run(["git", "config", "user.name", "Station Test"], cwd=str(repo_b), check=True)
    (repo_b / ".gitignore").write_text("scratch/\nstate/leases.json\nstate/.leases.json.lock\n", encoding="utf-8")
    (repo_b / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo_b), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo_b), check=True, capture_output=True)

    # Plant untouched real preflight_browser_guard.py (untracked -> matches pinned SHA-256 on pre-check)
    (repo_b / "scripts").mkdir()
    real_guard_bytes = (REPO_ROOT / "scripts" / "preflight_browser_guard.py").read_bytes()
    (repo_b / "scripts" / "preflight_browser_guard.py").write_bytes(real_guard_bytes)
    (repo_b / "scripts" / "ok_helper.py").write_text("x = 1\n", encoding="utf-8")

    res_b = run_git_checkpoint(repo_b, mode="commit", message="sneaky guard", paths=["scripts"], skip_pytest=True)
    assert res_b["ok"] is False
    assert res_b["commit_sha"] is None
    assert res_b.get("index_restored") is True
    assert any("IMMUTABLE_GUARD_STAGED_AFTER_ADD" in e for e in res_b["errors"])
    cached_b = subprocess.run(
        ["git", "diff", "--cached", "--name-only"], cwd=str(repo_b), capture_output=True, text=True, check=True
    ).stdout.strip()
    assert cached_b == "", f"Failed post-add guard check left dirty staged index: {cached_b}"


def test_p2_ver_004_m41a_allowlist_narrowed_zero_blocking_loaders_and_xray_warning() -> None:
    """P2-VER-004: Narrow M41A_NON_REQUIRED_ALLOWLIST strictly to guards/scanner; attribution_xray warns explicitly."""
    assert M41A_NON_REQUIRED_ALLOWLIST == frozenset(
        {
            "scripts/scratch_hygiene.py",
            "scripts/compile_world_state.py",
            "scripts/company_os_gate.py",
        }
    )
    audit = scan_m41a_active_loaders(REPO_ROOT)
    assert audit["blocking_count"] == 0, f"Unexpected active m41a loaders: {audit['blocking_loaders']}"

    import scripts.attribution_xray as ax

    reg = ax.build_master_registry(root_dir=REPO_ROOT, refresh_local_apis=False)
    assert reg["scratch_snapshot_status"] == "ABSENT_ARCHIVED"
    assert reg["warnings"], "Expected explicit archived-snapshot warning when --scratch-dir is omitted"
    assert any("scratch_m41a_20261216.tar.gz" in w for w in reg["warnings"])


def test_p2_ver_005_emem_hindsight_pg0_process_audit_ignores_homebrew_and_vsz_noise() -> None:
    """P2-VER-005: Process audit matches ONLY genuine hindsight/pg0 daemons (0 live), never Homebrew postgres/ollama."""
    emem_bin = Path.home() / ".local" / "bin" / "emem"
    env = dict(os.environ, ELEMENTAL_NO_CLIPBOARD="1")
    proc = subprocess.run(
        [str(emem_bin), "status", "--audit-procs"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["ok"] is True
    assert data["daemons"] == 0
    assert data["hindsight_pg0_running_procs"] == 0

    # Unit-test the exact matcher against unrelated Homebrew daemons, VSZ 8889 noise, and real Hindsight/pg0 procs
    from importlib.machinery import SourceFileLoader
    import importlib.util

    loader = SourceFileLoader("emem_shim_mod", str(emem_bin))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    synthetic_ps = [
        "1781 /opt/homebrew/opt/postgresql@14/bin/postgres -D /opt/homebrew/var/postgresql@14",
        "1786 /opt/homebrew/opt/ollama/bin/ollama serve",
        "2012 postgres: checkpointer",
        "42021 /System/Library/PrivateFrameworks/AppStoreDaemon.framework/Support/appstoreagent",
        "99001 /Users/rocket/.pg0/instances/hindsight-embed-elemental/bin/postgres -D /Users/rocket/.pg0/data",
        "99002 /opt/homebrew/bin/python3 -m hindsight_api --port 8889",
    ]
    matches = mod.audit_hindsight_pg0_procs(synthetic_ps)
    matched_pids = [m["pid"] for m in matches]
    assert matched_pids == ["99001", "99002"], f"Unexpected process matches: {matches}"


def test_p2_ver_006_git_checkpoint_catches_untracked_guard_tampering(tmp_path: Path) -> None:
    """P2-VER-006: _check_immutable_guards detects tampering on untracked guard files via pinned SHA-256."""
    repo = tmp_path / "untracked_guard_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "feat/untracked-guard"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@station.local"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "Station Test"], cwd=str(repo), check=True)
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    # Untracked guard matching pinned real-repo SHA-256 passes check cleanly
    (repo / "scripts").mkdir()
    guard = repo / "scripts" / "preflight_browser_guard.py"
    guard.write_bytes((REPO_ROOT / "scripts" / "preflight_browser_guard.py").read_bytes())
    clean_res = _check_immutable_guards(repo)
    assert clean_res["ok"] is True
    assert clean_res["diff_bytes"] == 0
    assert "scripts/preflight_browser_guard.py" in clean_res["untracked_pinned_ok"]

    # Modifying the untracked guard on disk MUST be caught immediately by --check / --dry-run!
    guard.write_text("# tampered untracked guard\n", encoding="utf-8")
    tampered_res = run_git_checkpoint(repo, mode="check", owner="conv_ver006", skip_pytest=True)
    assert tampered_res["ok"] is False
    assert tampered_res["immutable_guards_diff_bytes"] > 0
    assert any("IMMUTABLE_GUARD_MODIFIED" in e for e in tampered_res["errors"])
    violations = tampered_res["gates"]["immutable_guards"]["untracked_violations"]
    assert any(
        v["path"] == "scripts/preflight_browser_guard.py" and v["reason"] == "untracked_guard_sha256_mismatch"
        for v in violations
    )
    assert tampered_res["lock_released"] is True
