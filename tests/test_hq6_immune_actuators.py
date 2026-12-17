"""Deterministic unit tests for Wave 2A HQ-6 Immune Actuators, Mac SSD Hygiene,
P1 HEADER-LOCK rate-limiting, Pocket AI fallback healing, Phantom DM quarantine,
and HQ-1 fcntl-locked Live Telemetry Sync.
"""
from __future__ import annotations

import base64
import fcntl
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
NC_DIR = REPO_ROOT / "apps" / "node-control"
if str(NC_DIR) not in sys.path:
    sys.path.insert(0, str(NC_DIR))

from scripts import mac_ssd_hygiene as ssd
from scripts.hq1 import live_telemetry_sync as lts
from scripts.hq6 import immune_actuators as ia


def _cp(stdout: str = "", stderr: str = "", rc: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["mock"], returncode=rc, stdout=stdout, stderr=stderr)


# ── 1. Mac SSD Safe Purge & Denylist Protection ─────────────────────────────

class TestMacSSDHygiene:
    def test_denylist_blocks_all_protected_paths(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        home = tmp_path / "home"
        repo.mkdir()
        home.mkdir()

        protected_cases = [
            repo / ".git",
            repo / ".git" / "objects",
            repo / "outputs" / "final.mp4",
            repo / "data" / "immune_circuit_breaker.json",
            repo / "plans" / "sofia_batch",
            repo / "daemon" / "target" / "release" / "station",
            home / ".cache" / "whisper" / "ggml-base.bin",
            home / ".cache" / "huggingface" / "hub",
            home / "Desktop" / "video.mp4",
            home / "Library" / "Application Support" / "io.stremiob.kino",
            home / "Library" / "Caches" / "com.google.antigravity",
            home / ".cache" / "uv" / "accidental.sqlite",
            home / ".cache" / "uv" / "state.duckdb",
            home / ".cache" / "uv" / "chrome_profile" / "Default",
            home / ".cache" / "uv" / "pocket-cookies.json",
            home,
            repo,
            Path("/"),
        ]
        for p in protected_cases:
            prot, reason = ssd.is_path_protected(p, repo_root=repo, home_dir=home)
            assert prot is True, f"Expected protected for {p}, got unprotected"
            assert reason

    def test_allowlist_dry_run_and_apply_preserve_protected_and_write_manifest(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        home = tmp_path / "home"
        uv_cache = home / ".cache" / "uv"
        uv_cache.mkdir(parents=True)
        (uv_cache / "wheel1.whl").write_bytes(b"x" * 4096)
        # Plant a protected sqlite file inside a cache dir to confirm per-child skip!
        protected_db = uv_cache / "must_keep.db"
        protected_db.write_bytes(b"SQLITE")

        # Protected repo outputs must remain untouched
        outputs_dir = repo / "outputs"
        outputs_dir.mkdir(parents=True)
        keep_mp4 = outputs_dir / "ship_ready.mp4"
        keep_mp4.write_bytes(b"MP4DATA")

        manifest_path = tmp_path / "manifest.json"
        specs = [
            ssd.AllowlistSpec(id="uv_cache", category="package_cache", description="uv", path=uv_cache, mode="contents"),
            ssd.AllowlistSpec(id="evil_outputs", category="bad", description="should block", path=outputs_dir, mode="dir"),
        ]

        # Dry run deletes nothing
        rep_dry = ssd.run_hygiene(
            apply=False,
            repo_root=repo,
            home_dir=home,
            manifest_path=manifest_path,
            allowlist_override=specs,
            include_ceo_candidates=False,
        )
        assert rep_dry["status"] == "DRY_RUN"
        assert (uv_cache / "wheel1.whl").exists()
        assert len(rep_dry["blocked_by_denylist"]) == 1
        assert rep_dry["blocked_by_denylist"][0]["spec_id"] == "evil_outputs"
        assert manifest_path.is_file()

        # Apply purges wheel1.whl, keeps must_keep.db and outputs/ship_ready.mp4
        rep_apply = ssd.run_hygiene(
            apply=True,
            repo_root=repo,
            home_dir=home,
            manifest_path=manifest_path,
            allowlist_override=specs,
            include_ceo_candidates=False,
        )
        assert rep_apply["status"] == "APPLIED"
        assert not (uv_cache / "wheel1.whl").exists()
        assert protected_db.exists()
        assert keep_mp4.exists()

    def test_delete_target_safe_raises_on_protected_path(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        home = tmp_path / "home"
        git_dir = repo / ".git"
        git_dir.mkdir(parents=True)
        with pytest.raises(ssd.ProtectedPathError):
            ssd._delete_target_safe(
                {"spec_id": "bad", "path": str(git_dir), "mode": "dir", "size_gib": 0.1},
                repo_root=repo,
                home_dir=home,
            )

    def test_stremio_kino_staging_allowlist_protects_state_db_and_library(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        home = tmp_path / "home"
        repo.mkdir()
        kino = home / "Library" / "Application Support" / "io.stremiob.kino"
        bg_pack = kino / "staging" / "bg_packs" / "9856693c161673cabce9b3f48679543cd943fcd3"
        bg_pack.mkdir(parents=True)
        (bg_pack / "orphan_chunk.mkv").write_bytes(b"0" * 4096)
        state_db = kino / "state.db"
        state_db.write_bytes(b"SQLITE")
        lib_dir = kino / "library"
        lib_dir.mkdir(parents=True)
        (lib_dir / "saved.mkv").write_bytes(b"KEEP")

        # Parent dir, state.db, library, and any .db inside staging MUST stay protected
        assert ssd.is_path_protected(kino, repo_root=repo, home_dir=home)[0] is True
        assert ssd.is_path_protected(state_db, repo_root=repo, home_dir=home)[0] is True
        assert ssd.is_path_protected(lib_dir, repo_root=repo, home_dir=home)[0] is True
        assert ssd.is_path_protected(bg_pack / "accidental.db", repo_root=repo, home_dir=home)[0] is True
        assert ssd.is_path_protected(kino / "staging" / "bg_packs", repo_root=repo, home_dir=home)[0] is False

        rep = ssd.run_hygiene(
            apply=True,
            repo_root=repo,
            home_dir=home,
            manifest_path=tmp_path / "manifest.json",
            include_ceo_candidates=False,
        )
        assert rep["status"] == "APPLIED"
        assert not bg_pack.exists()
        assert state_db.exists()
        assert (lib_dir / "saved.mkv").exists()


# ── 2. P1 HEADER-LOCK Dedupe, Rate-Limiter & Storm Compactor ────────────────

class TestP1HeaderLockDedupeAndCompaction:
    def test_chronicle_rate_limits_header_lock_storm_without_losing_real_errors(self, tmp_path: Path) -> None:
        import block12_chronicle as b12

        db = tmp_path / "flight_recorder.db"
        b12.reset_rate_limiter()
        t0 = 1797500000.0

        # Simulate 100 rapid HEADER-LOCK breaker ticks with changing countdowns (59s left .. 0s left)
        first = b12.record_legacy_event(
            "warn",
            "Auto-Closer deferred — direct_dm circuit breaker open (59s left): HEADER-LOCK MISMATCH: Active thread shows 'A'",
            db_path=db,
        )
        assert first and first["ok"] and not first.get("rate_limited")

        rate_limited_count = 0
        for sec in range(58, 0, -1):
            r = b12.record_legacy_event(
                "warn",
                f"Auto-Closer deferred — direct_dm circuit breaker open ({sec}s left): HEADER-LOCK MISMATCH: Active thread shows 'A'",
                db_path=db,
            )
            if r and r.get("rate_limited"):
                rate_limited_count += 1
        assert rate_limited_count == 58

        # Real distinct error MUST NOT be dropped by HEADER-LOCK rate-limiter!
        real_err = b12.record(
            block=5,
            category="error",
            severity="critical",
            event_code="BUYBOX_OUT_OF_STOCK",
            title="ASIN B0GSP9ZCBF out of stock",
            summary="Real distinct P0 error",
            ts=t0 + 5.0,
            db_path=db,
        )
        assert real_err["ok"] and not real_err.get("rate_limited")

        conn = sqlite3.connect(db)
        rows = conn.execute("SELECT event_code, occurrences FROM chronicle_events").fetchall()
        conn.close()
        assert len(rows) == 2
        by_code = {c: occ for c, occ in rows}
        assert by_code["DM_EVENT"] == 1
        assert by_code["BUYBOX_OUT_OF_STOCK"] == 1

    def test_compact_header_lock_storm_preserves_audit_and_non_storm_rows(self, tmp_path: Path) -> None:
        import block12_chronicle as b12

        db = tmp_path / "flight_recorder.db"
        conn = b12.init_db(db)
        # Seed 30 historical storm rows totaling 564,659 occurrences + 2 genuine events
        for i in range(30):
            occ = 564630 if i == 0 else 1
            conn.execute(
                "INSERT INTO chronicle_events "
                "(ts, last_seen_ts, day_utc, block, category, severity, event_code, actor, "
                "title, summary, dedup_key, occurrences, resolved, resolution_note, context_json) "
                "VALUES (?, ?, '2026-12-12', 3, 'error', 'warn', 'DM_EVENT', 'auto_b3', "
                "'Auto-Closer deferred', ?, ?, ?, 0, '', '{}')",
                (1797000000.0 + i, 1797000010.0 + i, f"Auto-Closer deferred — direct_dm circuit breaker open ({i}s left): HEADER-LOCK ABORT", f"k{i}", occ),
            )
        conn.execute(
            "INSERT INTO chronicle_events "
            "(ts, last_seen_ts, day_utc, block, category, severity, event_code, actor, "
            "title, summary, dedup_key, occurrences, resolved, resolution_note, context_json) "
            "VALUES (1797100000.0, 1797100000.0, '2026-12-13', 5, 'revenue', 'ok', 'REVENUE_JUMP', 'system', "
            "'Order confirmed', 'Real order event', 'rev:1', 1, 1, '', '{}')"
        )
        conn.commit()
        conn.close()

        res = b12.compact_header_lock_storm(db_path=db, min_occurrences_threshold=50)
        assert res["compacted"] is True
        assert res["rows_before"] == 30
        assert res["occurrences_before"] == 564659

        conn = sqlite3.connect(db)
        archived = conn.execute("SELECT context_json FROM chronicle_events WHERE event_code='HEADER_LOCK_STORM_ARCHIVED'").fetchone()
        rev = conn.execute("SELECT COUNT(*) FROM chronicle_events WHERE event_code='REVENUE_JUMP'").fetchone()[0]
        remaining_storm = conn.execute("SELECT COUNT(*) FROM chronicle_events WHERE event_code='DM_EVENT'").fetchone()[0]
        conn.close()

        assert archived is not None
        ctx = json.loads(archived[0])
        assert ctx["original_occurrences"] == 564659
        assert ctx["original_rows"] == 30
        assert rev == 1
        assert remaining_storm == 0


# ── 3. P4 SSH Auto-Healer (Circuit Breaker + wifi_on == 0 Guard) ────────────

class TestP4SSHAutoHealer:
    def test_p4_refuses_heal_if_wifi_on_nonzero_before(self, tmp_path: Path) -> None:
        breaker = ia.AtomicImmuneCircuitBreaker(tmp_path / "cb.json")
        calls: list[list[str]] = []

        def fake_run(cmd: list[str], **_kw) -> subprocess.CompletedProcess[str]:
            calls.append(cmd)
            if cmd[:2] == ["adb", "devices"]:
                return _cp(f"List of devices attached\n{ia.P4_USB_SERIAL}\tdevice\n")
            if "wifi_on" in cmd:
                return _cp("1\n")
            return _cp("", "unexpected", 1)

        res = ia.heal_p4_ssh(breaker=breaker, dry_run=False, run_cmd=fake_run, sleep_fn=lambda _: None)
        assert res["status"] == "VETO_WIFI_LOCK_BREACH"
        assert res["wifi_lock_ok"] is False
        assert res["healed"] is False
        assert not any("forward" in c for c in calls)

    def test_p4_heals_adb_forward_and_sshd_preserving_wifi_zero(self, tmp_path: Path) -> None:
        breaker = ia.AtomicImmuneCircuitBreaker(tmp_path / "cb.json")
        ssh_attempts = {"n": 0}
        cmds_seen: list[str] = []

        def fake_run(cmd: list[str], **_kw) -> subprocess.CompletedProcess[str]:
            joined = " ".join(cmd)
            cmds_seen.append(joined)
            if cmd[:2] == ["adb", "devices"]:
                return _cp(f"List of devices attached\n{ia.P4_USB_SERIAL}\tdevice\n")
            if "wifi_on" in cmd:
                return _cp("0\n")
            if cmd[0] == "ssh":
                ssh_attempts["n"] += 1
                if ssh_attempts["n"] <= 2:
                    return _cp("", "Connection refused", 255)
                return _cp("SSH_OK\n", "", 0)
            if "forward" in cmd or "startservice" in cmd:
                return _cp("OK\n", "", 0)
            return _cp("", "", 0)

        res = ia.heal_p4_ssh(breaker=breaker, dry_run=False, run_cmd=fake_run, sleep_fn=lambda _: None)
        assert res["status"] == "HEALED"
        assert res["healed"] is True
        assert res["wifi_on_before"] == 0
        assert res["wifi_on_after"] == 0
        assert res["wifi_lock_ok"] is True
        # Ensure zero destructive adb or wifi-enable commands
        assert all("uninstall" not in c and "pm clear" not in c and "wifi enable" not in c for c in cmds_seen)

    def test_p4_circuit_breaker_caps_at_3_retries(self, tmp_path: Path) -> None:
        breaker = ia.AtomicImmuneCircuitBreaker(tmp_path / "cb.json", max_heals=3)

        def always_fail_ssh(cmd: list[str], **_kw) -> subprocess.CompletedProcess[str]:
            if cmd[:2] == ["adb", "devices"]:
                return _cp(f"List of devices attached\n{ia.P4_USB_SERIAL}\tdevice\n")
            if "wifi_on" in cmd:
                return _cp("0\n")
            if cmd[0] == "ssh":
                return _cp("", "Connection refused", 255)
            return _cp("OK\n", "", 0)

        for i in range(3):
            r = ia.heal_p4_ssh(breaker=breaker, dry_run=False, run_cmd=always_fail_ssh, sleep_fn=lambda _: None)
            assert r["status"] == "HEAL_FAILED", f"attempt {i+1} should fail heal"

        r4 = ia.heal_p4_ssh(breaker=breaker, dry_run=False, run_cmd=always_fail_ssh, sleep_fn=lambda _: None)
        assert r4["status"] == "CIRCUIT_OPEN"

    def test_p4_offline_physical_disconnect_honest_status(self, tmp_path: Path) -> None:
        breaker = ia.AtomicImmuneCircuitBreaker(tmp_path / "cb.json")

        def offline_run(cmd: list[str], **_kw) -> subprocess.CompletedProcess[str]:
            if cmd[:2] == ["adb", "devices"]:
                return _cp("List of devices attached\nRFCR708JM5A\tdevice\n")
            if "tailscale" in cmd[0]:
                return _cp(json.dumps({"Peer": {"k": {"HostName": "jazolino-phone4", "Online": False, "LastSeen": "2026-12-16T13:00:00Z"}}}))
            return _cp("", "Connection timed out", 255)

        res = ia.heal_p4_ssh(breaker=breaker, dry_run=False, run_cmd=offline_run, sleep_fn=lambda _: None)
        assert res["status"] == "PHYSICAL_DISCONNECT_OR_OFFLINE"
        assert res["requires_physical_action"] is True
        assert res["usb_connected"] is False


# ── 4. Pocket AI Fallback & Phantom UNANSWERED_DM_AGING ─────────────────────

class TestPocketAIAndUnansweredDMAging:
    def test_phantom_ui_buyer_name_blocked_and_excluded_from_unanswered(self, tmp_path: Path) -> None:
        import buyer_memory as bm

        assert bm.is_phantom_ui_buyer_name("7h, 7 hours ago, view comment") is True
        assert bm.is_phantom_ui_buyer_name("1d, a day ago, view comment") is True
        assert bm.is_phantom_ui_buyer_name("1w, a week ago, view comment") is True
        assert bm.is_phantom_ui_buyer_name("Ver comentario") is True
        assert bm.is_phantom_ui_buyer_name("María Elena García") is False
        assert bm.is_phantom_ui_buyer_name("Jose Carlos Urrutia Paz") is False

        db = tmp_path / "bm.db"
        # Attempting to ingest phantom UI buyer must be rejected cleanly
        empty = bm.ingest_buyer_touchpoint(
            "8h, 8 hours ago, view comment",
            inbound_messages=["Precio?"],
            page_key="carlos",
            db_path=db,
        )
        assert empty == {}

        # Even if legacy phantom row already exists in DB, count_unanswered_dm_threads ignores it
        conn = bm.init_memory_db(db)
        old_ts = time.time() - 5 * 3600.0
        conn.execute(
            "INSERT INTO buyer_profiles (buyer_key, display_name, page_key, last_inbound_at, last_outbound_at, nudge_dismissed, human_muted_until) "
            "VALUES ('7h, 7 hours ago, view comment', '7h, 7 hours ago, view comment', 'carlos', ?, 0, 0, 0)",
            (old_ts,),
        )
        conn.execute(
            "INSERT INTO buyer_messages (buyer_key, direction, body, ts) VALUES ('7h, 7 hours ago, view comment', 'inbound', 'Cuanto cuesta?', ?)",
            (old_ts,),
        )
        conn.commit()
        conn.close()

        aud = bm.count_unanswered_dm_threads("all", db_path=db, now=time.time())
        assert aud["unanswered_dms_total"] == 0

    def test_closer_concise_copy_strips_dangling_truncation_words(self) -> None:
        import block3_closer as b3
        import conversation_qa as cqa

        # Craft an over-budget draft whose hard word cut would land on a Spanish preposition ("para" / "con")
        draft = (
            "Hola, las gomitas sin azúcar de berberina y canela de Ceilán vienen con 60 por frasco "
            "para tu rutina diaria después de comer y se piden directo en Amazon EE. UU. con envío rápido para la"
        )
        fitted = b3.enforce_concise_closer_copy(
            draft,
            "https://linktwin.co/sofia123",
            max_chars=155,
        )
        ok, issues = cqa.validate_conversational_reply(fitted, channel="dm", dm_link="https://linktwin.co/sofia123")
        assert not any("dangling" in i.lower() or "truncation" in i.lower() for i in issues), f"Unexpected issues: {issues} on '{fitted}'"

    def test_pocket_ai_healer_syncs_cookies_from_auth_peer_to_guest_peer(self, tmp_path: Path) -> None:
        breaker = ia.AtomicImmuneCircuitBreaker(tmp_path / "cb.json")
        fake_cookie_b64 = base64.b64encode(json.dumps({"__Secure-1PSID": "demo_token"}).encode()).decode()
        synced_hosts: list[str] = []
        p2_healed = {"done": False}

        def fake_run(cmd: list[str], input_text: str | None = None, **_kw) -> subprocess.CompletedProcess[str]:
            host = cmd[5] if len(cmd) > 5 and cmd[0] == "ssh" else ""
            if input_text and "19830/health" in input_text:
                if host == "jazolino-s20fe":
                    return _cp(json.dumps({
                        "ssh_ok": True, "health_ok": True, "ready": True, "mode": "authenticated",
                        "cookies_ready": True, "cookies_expired_guest_fallback": False,
                        "cookies_mtime_ms": 200000, "consecutive_failures": 0, "total_ok": 55,
                        "total_err": 1, "error_rate_pct": 1.79, "last_latency_ms": 3200.0, "last_error": "",
                    }))
                if host == "jazolino-phone2":
                    if not p2_healed["done"]:
                        return _cp(json.dumps({
                            "ssh_ok": True, "health_ok": True, "ready": True, "mode": "guest",
                            "cookies_ready": True, "cookies_expired_guest_fallback": True,
                            "cookies_mtime_ms": 100000, "consecutive_failures": 1, "total_ok": 37,
                            "total_err": 8, "error_rate_pct": 17.78, "last_latency_ms": 28027.0,
                            "last_error": "Pocket Station total timeout (28000ms)",
                        }))
                    return _cp(json.dumps({
                        "ssh_ok": True, "health_ok": True, "ready": True, "mode": "authenticated",
                        "cookies_ready": True, "cookies_expired_guest_fallback": False,
                        "cookies_mtime_ms": 200000, "consecutive_failures": 0, "total_ok": 1,
                        "total_err": 0, "error_rate_pct": 0.0, "last_latency_ms": 2400.0, "last_error": "",
                    }))
                return _cp("", "timeout", 255)
            if input_text and "b64encode" in input_text:
                return _cp(fake_cookie_b64)
            if len(cmd) >= 7 and str(cmd[6]).startswith("python3 -c ") and input_text == fake_cookie_b64:
                synced_hosts.append(host)
                return _cp("COOKIES_SYNCED_600\n")
            if input_text and "POCKET_RESTARTED" in input_text:
                p2_healed["done"] = True
                return _cp("POCKET_RESTARTED\n")
            if input_text and "19830/generate" in input_text:
                return _cp(json.dumps({"ok": True, "provider": "pocket-station:cookies", "latency_ms": 2400.0}))
            return _cp("", "unexpected", 1)

        res = ia.heal_pocket_ai_fallback(
            breaker=breaker,
            dry_run=False,
            ab_status_path=tmp_path / "missing_ab.json",
            run_cmd=fake_run,
            sleep_fn=lambda _: None,
        )
        assert res["status"] == "HEALED"
        assert res["donor"] == "P1"
        assert synced_hosts == ["jazolino-phone2"]
        assert len(res["heals"]) == 1
        assert res["heals"][0]["status"] == "HEALED"
        assert res["heals"][0]["after_mode"] == "authenticated"


# ── 5. HQ-1 Live Telemetry Sync (fcntl Lock Idempotency + Zero-Click Lock) ──

class TestLiveTelemetrySync:
    def test_zero_click_url_guard_blocks_external_shortlinks_and_amazon(self) -> None:
        lts.assert_local_only_url("http://127.0.0.1:8800/api/refresh")
        lts.assert_local_only_url("http://localhost:8805/api/status")
        for bad in (
            "https://linktw.in/zrpgtq",
            "https://linktwin.co/sofia123",
            "https://www.amazon.com/dp/B0GSP9ZCBF",
            "https://amzn.to/abc123",
            "https://example.com/api",
        ):
            with pytest.raises(lts.ZeroClickAttributionLockError):
                lts.assert_local_only_url(bad)

    def test_fcntl_lock_prevents_concurrent_overlap_idempotently(self, tmp_path: Path) -> None:
        lock_path = tmp_path / "sync.lock"
        status_path = tmp_path / "status.json"

        # Hold exclusive flock in-process to simulate active sibling worker
        with open(lock_path, "a+", encoding="utf-8") as holder:
            fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                rep = lts.run_sync_once(
                    repo_root=tmp_path,
                    lock_path=lock_path,
                    status_path=status_path,
                    dry_run=False,
                )
            finally:
                fcntl.flock(holder.fileno(), fcntl.LOCK_UN)

        assert rep["status"] == "LOCKED_SKIP"
        assert rep["lock_acquired"] is False

    def test_sync_vetoes_morocco_dev_clicks_drift(self, tmp_path: Path) -> None:
        dp = tmp_path / "fleet-performance-viewer" / "data" / "dashboard_payload.json"
        dp.parent.mkdir(parents=True)
        dp.write_text(json.dumps({"fleet": {"morocco_dev_clicks": 281}}), encoding="utf-8")

        rep = lts.run_sync_once(
            repo_root=tmp_path,
            lock_path=tmp_path / "sync.lock",
            status_path=tmp_path / "status.json",
            refresh_perf_fn=lambda: {"ok": True},
            refresh_ab_fn=lambda: {"ok": True},
            refresh_immune_fn=lambda: {"ok": True},
        )
        assert rep["status"] == "VETO_ATTRIBUTION_DRIFT"
        assert rep["morocco_dev_clicks_ok"] is False

    def test_sync_once_succeeds_cleanly_when_ma_equals_280(self, tmp_path: Path) -> None:
        dp = tmp_path / "fleet-performance-viewer" / "data" / "dashboard_payload.json"
        dp.parent.mkdir(parents=True)
        dp.write_text(json.dumps({"fleet": {"morocco_dev_clicks": 280}}), encoding="utf-8")
        ab = tmp_path / "plans" / "ab_hormozi_voss_status.json"
        ab.parent.mkdir(parents=True)
        ab.write_text(json.dumps({"ok": True}), encoding="utf-8")
        imm = tmp_path / "plans" / "immune_status.json"
        imm.write_text(json.dumps({"modules": {"attribution_buybox": {"morocco_dev_clicks": 280}}}), encoding="utf-8")

        rep = lts.run_sync_once(
            repo_root=tmp_path,
            lock_path=tmp_path / "sync.lock",
            status_path=tmp_path / "status.json",
            sla_min=60.0,
            refresh_perf_fn=lambda: {"ok": True, "method": "mock"},
            refresh_ab_fn=lambda: {"ok": True, "method": "mock"},
            refresh_immune_fn=lambda: {"ok": True, "method": "mock"},
        )
        assert rep["status"] == "SYNC_OK"
        assert rep["lock_acquired"] is True
        assert rep["sla_ok"] is True
        assert rep["morocco_dev_clicks"] == 280
        assert rep["zero_external_clicks_verified"] is True
        assert (tmp_path / "status.json").is_file()
