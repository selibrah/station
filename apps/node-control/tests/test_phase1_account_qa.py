#!/usr/bin/env python3
"""
Phase 1 Account QA Control Plane — Comprehensive Verification Suite.

Covers:
  1. Page-scoped circuit breakers (`pipeline_guardrails.py`): sibling isolation,
     success isolation, unscoped compatibility, page-scoped reset.
  2. Atomic 4-Loop Account Freeze (`pages_registry.py`, `block7_publisher.py`, `block9_strategist.py`):
     freezing one page blocks dm + comments + publish + autopilot without affecting sibling pages.
  3. Tiered Pre-Publish Creative Gate (`block7_publisher.py`, `block6_factory.py`):
     Warmup/Growth pages enqueue into `pending_qa` with QA packet; `run_due_scheduled_reels`
     skips `pending_qa`; `approve_scheduled_reel` unlocks publishing; `reject_scheduled_reel`
     demotes steady page back to strict `pending_qa`; LUFS preflight wired cleanly.
  4. Proof-linked Engagement Ledger (`engagement_ledger.py`): non-destructive migration
     of existing DBs + `attach_qa_proof` persistence on items & attempts.
  5. Composite Account Quality Score (`AQS 0..100`), hardware degradation (`block11_fleet.py`),
     fleet QA aggregation, SSRF media guard, and `/qa` + `/api/v1/qa/*` HTTP routes (`block15_account_qa.py`, `server.py`).
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block6_factory
import block7_publisher
import block9_strategist
import block11_fleet
import block14_client_portal
import block15_account_qa
import engagement_ledger
import pages_registry
import pipeline_guardrails
import server


class TestPageScopedBreakersAndAtomicFreeze(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.breakers = self.root / "breakers.json"
        self.forensics = self.root / "forensics"
        self.pages_file = self.root / "pages.json"
        pages_registry.save_pages(
            [
                {
                    "page_key": "elena",
                    "page_name": "Elena En Turno",
                    "asset_id": "111",
                    "enabled": True,
                    "auto_ramp_enabled": True,
                    "warmup_started_at": time.time(),
                    "daily_reel_cap": 2,
                },
                {
                    "page_key": "hector",
                    "page_name": "Héctor En Ruta",
                    "asset_id": "222",
                    "enabled": True,
                    "auto_ramp_enabled": False,
                    "daily_reel_cap": 2,
                },
            ],
            self.pages_file,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_page_scoped_breaker_isolates_siblings_and_success_never_wipes_other_page(self) -> None:
        t0 = 1_750_000_000.0
        # Elena fails once -> not open yet
        r1 = pipeline_guardrails.record_channel_failure(
            "direct_dm",
            error_code="UNCONFIRMED_SEND",
            reason="Elena glitch #1",
            page_key="elena",
            threshold=2,
            now=t0,
            state_path=self.breakers,
            forensics_dir=self.forensics,
        )
        self.assertFalse(r1["open"])

        # Hector succeeds on direct_dm -> MUST NOT wipe Elena's failure streak!
        pipeline_guardrails.record_channel_success(
            "direct_dm", page_key="hector", now=t0 + 5, state_path=self.breakers
        )

        # Elena fails a 2nd time -> trips ONLY elena:direct_dm!
        r2 = pipeline_guardrails.record_channel_failure(
            "direct_dm",
            error_code="UNCONFIRMED_SEND",
            reason="Elena glitch #2",
            page_key="elena",
            threshold=2,
            now=t0 + 10,
            state_path=self.breakers,
            forensics_dir=self.forensics,
        )
        self.assertTrue(r2["open"])
        self.assertTrue(r2["just_tripped"])

        elena_open, _ = pipeline_guardrails.is_channel_open("direct_dm", page_key="elena", now=t0 + 15, state_path=self.breakers)
        hector_open, _ = pipeline_guardrails.is_channel_open("direct_dm", page_key="hector", now=t0 + 15, state_path=self.breakers)
        elena_pub_open, _ = pipeline_guardrails.is_channel_open("public_comment", page_key="elena", now=t0 + 15, state_path=self.breakers)
        self.assertTrue(elena_open)
        self.assertFalse(hector_open)
        self.assertFalse(elena_pub_open)

        # Resetting ONLY hector does not clear elena; resetting elena clears elena
        pipeline_guardrails.reset_channel_breaker("direct_dm", page_key="hector", now=t0 + 20, state_path=self.breakers)
        elena_still, _ = pipeline_guardrails.is_channel_open("direct_dm", page_key="elena", now=t0 + 20, state_path=self.breakers)
        self.assertTrue(elena_still)

        pipeline_guardrails.reset_channel_breaker("direct_dm", page_key="elena", now=t0 + 25, state_path=self.breakers)
        elena_after, _ = pipeline_guardrails.is_channel_open("direct_dm", page_key="elena", now=t0 + 25, state_path=self.breakers)
        self.assertFalse(elena_after)

    def test_02_atomic_4_loop_account_freeze_blocks_only_frozen_page(self) -> None:
        res = pages_registry.freeze_page_all_loops(
            "elena",
            frozen=True,
            reason="Face drift detected during QA",
            actor="qa_lead",
            pages_file=self.pages_file,
        )
        self.assertTrue(res["ok"])
        self.assertTrue(pages_registry.is_page_frozen("elena", self.pages_file))
        for blk in ("dm", "comments", "publish", "autopilot", "both", "all"):
            self.assertTrue(pages_registry.is_page_block_paused("elena", blk, self.pages_file), blk)
            self.assertFalse(pages_registry.is_page_block_paused("hector", blk, self.pages_file), blk)

        # Publisher must refuse start_publish_job on frozen Elena immediately
        pub_res = block7_publisher.start_publish_job(
            filename="ELENA_Test.mp4",
            caption="Test caption #ad",
            mode="publish_now",
            page_key="elena",
            pages_file=self.pages_file,
        )
        self.assertFalse(pub_res["ok"])
        self.assertTrue(pub_res.get("page_frozen"))

        # Unfreezing restores all 4 loops atomically
        pages_registry.freeze_page_all_loops("elena", frozen=False, pages_file=self.pages_file)
        self.assertFalse(pages_registry.is_page_frozen("elena", self.pages_file))
        self.assertFalse(pages_registry.is_page_block_paused("elena", "publish", self.pages_file))


class TestPendingQaGateAndProofLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pages_file = self.root / "pages.json"
        self.sched_file = self.root / "schedule.json"
        self.db_path = self.root / "ledger.db"
        self.ready_dir = self.root / "ready"
        self.ready_dir.mkdir(parents=True, exist_ok=True)
        self.dummy_mp4 = self.ready_dir / "ELENA_Auto_Test_DailyLife.mp4"
        self.dummy_mp4.write_bytes(b"fake-mp4-bytes-001")
        self.hector_mp4 = self.ready_dir / "HECTOR_Auto_Test_DailyLife.mp4"
        self.hector_mp4.write_bytes(b"fake-mp4-bytes-002")

        pages_registry.save_pages(
            [
                {
                    "page_key": "elena",
                    "page_name": "Elena En Turno",
                    "asset_id": "111",
                    "enabled": True,
                    "auto_ramp_enabled": True,
                    "warmup_started_at": time.time(),
                    "daily_reel_cap": 2,
                },
                {
                    "page_key": "hector",
                    "page_name": "Héctor En Ruta",
                    "asset_id": "222",
                    "enabled": True,
                    "auto_ramp_enabled": False,
                    "daily_reel_cap": 2,
                },
            ],
            self.pages_file,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_03_tiered_pending_qa_gate_approve_and_reject_demotion(self) -> None:
        fake_probe = {"width": 1080, "height": 1920, "is_9_16": True, "duration_sec": 8.0, "has_audio": True}
        now = 1_750_000_000.0

        with mock.patch.object(block6_factory, "resolve_safe_media_path", side_effect=lambda fn, _k="ready": self.ready_dir / fn), \
             mock.patch.object(block6_factory, "probe_media", return_value=fake_probe), \
             mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.2), \
             mock.patch.object(block6_factory, "build_reel_qa_packet", return_value={"lufs": -14.2, "duration_sec": 8.0, "sentinel_passed": True, "contact_sheet_url": "/api/v1/qa/packet/x_3f.jpg"}):
            # Warmup Elena with auto_gate=True -> MUST land in pending_qa!
            enq_elena = block7_publisher.enqueue_scheduled_reel(
                self.dummy_mp4.name,
                "Primer descanso del turno en el hospital. ¿A quién más le pasa?",
                now - 60,
                page_key="elena",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=now,
                auto_gate=True,
            )
            self.assertTrue(enq_elena["ok"], enq_elena)
            self.assertTrue(enq_elena["pending_qa"])
            self.assertEqual(enq_elena["item"]["status"], "pending_qa")
            self.assertEqual(enq_elena["item"]["lufs"], -14.2)

            # run_due_scheduled_reels MUST skip pending_qa items (even though scheduled_ts <= now)
            with mock.patch.object(block7_publisher, "load_config", return_value={"scheduler_paused": False}):
                tick = block7_publisher.run_due_scheduled_reels(
                    now_ts=now, sched_file=self.sched_file, db_path=self.db_path, pages_file=self.pages_file
                )
            self.assertFalse(tick["ran"])

            # Human 1-tap approval transitions pending_qa -> scheduled!
            app = block7_publisher.approve_scheduled_reel(
                enq_elena["item"]["id"],
                approved_by="rocket",
                edited_caption="Descanso rápido antes de seguir el turno. ¿Cómo van hoy?",
                sched_file=self.sched_file,
                now_ts=now + 30,
            )
            self.assertTrue(app["ok"], app)
            self.assertEqual(app["item"]["status"], "scheduled")
            self.assertEqual(app["item"]["approved_by"], "rocket")

            # Steady Hector with auto_gate=True -> auto-schedules cleanly, then human reject demotes Hector!
            enq_hector = block7_publisher.enqueue_scheduled_reel(
                self.hector_mp4.name,
                "Café caliente en la ruta antes de salir. ¿Listos?",
                now + 3600,
                page_key="hector",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=now,
                auto_gate=True,
            )
            self.assertTrue(enq_hector["ok"], enq_hector)
            self.assertEqual(enq_hector["item"]["status"], "scheduled")

            rej = block7_publisher.reject_scheduled_reel(
                enq_hector["item"]["id"],
                reason_code="REEL_FACE_DRIFT",
                note="Profile drift on frame 2",
                demote_page=True,
                sched_file=self.sched_file,
                pages_file=self.pages_file,
            )
            self.assertTrue(rej["ok"])
            self.assertTrue(rej["page_demoted"])
            need_qa, _ = block7_publisher.should_require_pre_publish_qa("hector", pages_file=self.pages_file)
            self.assertTrue(need_qa)

    def test_04_lufs_out_of_range_fails_preflight(self) -> None:
        fake_probe = {"width": 1080, "height": 1920, "is_9_16": True, "duration_sec": 8.0, "has_audio": True}
        with mock.patch.object(block6_factory, "resolve_safe_media_path", return_value=self.dummy_mp4), \
             mock.patch.object(block6_factory, "probe_media", return_value=fake_probe), \
             mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-28.5):
            pre = block7_publisher.preflight_reel_for_publish(
                self.dummy_mp4.name,
                "Un respiro en medio del turno.",
                db_path=self.db_path,
                page_key="elena",
                pages_file=self.pages_file,
            )
            self.assertFalse(pre["ok"])
            self.assertTrue(any("Loudness" in e for e in pre["errors"]), pre["errors"])

    def test_05_ledger_proof_columns_migrate_and_persist(self) -> None:
        # Create a legacy-schema engagement DB without qa_capture_id columns
        conn = sqlite3.connect(str(self.db_path))
        conn.executescript(
            """
            CREATE TABLE engagement_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idem_key TEXT NOT NULL UNIQUE,
                page_key TEXT NOT NULL,
                asset_id TEXT NOT NULL,
                channel TEXT NOT NULL,
                actor_name TEXT NOT NULL,
                actor_norm TEXT NOT NULL,
                post_key TEXT NOT NULL DEFAULT '',
                post_title TEXT NOT NULL DEFAULT '',
                inbound_text TEXT NOT NULL DEFAULT '',
                inbound_hash TEXT NOT NULL DEFAULT '',
                outbound_text TEXT NOT NULL DEFAULT '',
                draft_text TEXT NOT NULL DEFAULT '',
                score INTEGER NOT NULL DEFAULT 0,
                tier TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'waiting',
                reason TEXT NOT NULL DEFAULT '',
                attempt_count INTEGER NOT NULL DEFAULT 0,
                locked_by TEXT NOT NULL DEFAULT '',
                first_seen_ts REAL NOT NULL,
                last_attempt_ts REAL NOT NULL DEFAULT 0,
                replied_ts REAL NOT NULL DEFAULT 0,
                updated_ts REAL NOT NULL
            );
            CREATE TABLE engagement_attempts (
                attempt_id TEXT PRIMARY KEY,
                item_id INTEGER NOT NULL,
                idem_key TEXT NOT NULL,
                page_key TEXT NOT NULL,
                asset_id TEXT NOT NULL,
                channel TEXT NOT NULL,
                actor_name TEXT NOT NULL,
                post_title TEXT NOT NULL DEFAULT '',
                sweep_id TEXT NOT NULL DEFAULT '',
                trigger TEXT NOT NULL DEFAULT 'auto',
                outcome TEXT NOT NULL,
                error_code TEXT NOT NULL DEFAULT '',
                total_ms REAL NOT NULL DEFAULT 0,
                steps_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL
            );
            CREATE TABLE ledger_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE buyer_flags (
                actor_norm TEXT NOT NULL, page_key TEXT NOT NULL,
                vip INTEGER NOT NULL DEFAULT 0, blocked INTEGER NOT NULL DEFAULT 0,
                note TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL,
                PRIMARY KEY(actor_norm, page_key)
            );
            INSERT INTO engagement_items(idem_key, page_key, asset_id, channel, actor_name, actor_norm, status, first_seen_ts, updated_ts)
            VALUES ('k1', 'elena', '111', 'direct_dm', 'Ana', 'ana', 'replied', 100, 100);
            INSERT INTO engagement_attempts(attempt_id, item_id, idem_key, page_key, asset_id, channel, actor_name, outcome, created_at)
            VALUES ('att_1', 1, 'k1', 'elena', '111', 'direct_dm', 'Ana', 'replied', 100);
            """
        )
        conn.commit()
        conn.close()

        ok = engagement_ledger.attach_qa_proof(
            1,
            "att_1",
            qa_capture_id="qa_cap_99",
            qa_image_url="/api/v1/qa/evidence/qa_cap_99.jpg",
            qa_flags={"spot_audited": True, "verdict": "pass"},
            db_path=self.db_path,
        )
        self.assertTrue(ok)
        ov = engagement_ledger.get_engagement_overview(page_key="elena", channel="all", queue="replied", db_path=self.db_path)
        self.assertEqual(len(ov["items"]), 1)
        self.assertEqual(ov["items"][0]["qa_capture_id"], "qa_cap_99")
        self.assertEqual(ov["items"][0]["qa_image_url"], "/api/v1/qa/evidence/qa_cap_99.jpg")


class TestAqsFleetHealthAndHttpSurface(unittest.TestCase):
    def test_06_aqs_formula_hard_caps_and_tiers(self) -> None:
        # Healthy steady page -> Green + 12% Spot-Audit
        g = block15_account_qa.compute_account_quality_score(
            hold_3s_pct=36.0, us_geo_pct=84.0, response_rate_pct=96.0, rpm_usd=1.4, ramp_stage="full"
        )
        self.assertGreaterEqual(g["score"], 85)
        self.assertEqual(g["traffic_light"], "green")
        self.assertEqual(g["sampling_tier"], "12% Spot-Audit")

        # Meta wall -> hard-capped to 0 Red + 100% Gate
        wall = block15_account_qa.compute_account_quality_score(meta_wall_detected=True)
        self.assertEqual(wall["score"], 0)
        self.assertEqual(wall["traffic_light"], "red")
        self.assertEqual(wall["sampling_tier"], "100% Gate")

        # Degraded node -> Red even if metrics healthy
        deg = block15_account_qa.compute_account_quality_score(node_degraded=True, ramp_stage="full")
        self.assertEqual(deg["traffic_light"], "red")

    def test_07_probe_node_health_detects_degraded_a11y(self) -> None:
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = json.dumps(
            {
                "ok": True,
                "status": "degraded",
                "device_type": "android",
                "version": "2.9",
                "blocks": [1, 15],
                "hw_gates": {
                    "a11y_ok": False,
                    "degraded_reasons": ["A11Y_DROPPED: Accessibility bridge :19827 unreachable"],
                },
            }
        ).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            out = block11_fleet.probe_node_health({"node_id": "phone2", "endpoint": "https://example.ts.net/node-control"})
        self.assertEqual(out["status"], "degraded")
        self.assertEqual(len(out["degraded_reasons"]), 1)

    def test_08_http_qa_routes_auth_isolation_and_health_contract(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            # 1) /api/v1/health exposes hw_gates and block 15
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=5) as r:
                health = json.loads(r.read().decode("utf-8"))
            self.assertTrue(health["ok"])
            self.assertIn(15, health["blocks"])
            self.assertIn("hw_gates", health)
            self.assertIsInstance(health["hw_gates"]["a11y_ok"], bool)
            self.assertIsNotNone(health["hw_gates"]["free_gb"])
            self.assertGreater(health["hw_gates"]["free_gb"], 0)

            # 2) /api/v1/qa/dashboard rejects unauthenticated requests with 401
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/qa/dashboard", timeout=5)
            self.assertEqual(ctx.exception.code, 401)

            # 3) /api/v1/qa/peer-snapshot rejects random X-QA-Peer-Key with 401, accepts valid peer key with 200
            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/qa/peer-snapshot",
                headers={"X-QA-Peer-Key": "wrong_key_0000000000000000"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(bad_req, timeout=5)
            self.assertEqual(ctx2.exception.code, 401)

            good_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/qa/peer-snapshot",
                headers={"X-QA-Peer-Key": block15_account_qa.ensure_qa_peer_key()},
            )
            with urllib.request.urlopen(good_req, timeout=8) as r2:
                snap = json.loads(r2.read().decode("utf-8"))
            self.assertTrue(snap["ok"])
            self.assertIn("accounts", snap)
            self.assertIn("exceptions", snap)

            # 4) SSRF guard rejects arbitrary unregistered peer media endpoints
            self.assertIsNone(
                block15_account_qa.fetch_peer_media_bytes("http://169.254.169.254", "/api/v1/qa/evidence/x.jpg")
            )
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
