import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import block3_closer  # noqa: E402
import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import node_platform  # noqa: E402
import pages_registry  # noqa: E402


GOOD_QA = {
    "width": 1080,
    "height": 1920,
    "is_9_16": True,
    "duration_sec": 12.0,
    "has_audio": True,
}


class TestBrick8PublisherHardening(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ready_dir = self.root / "ready_to_post"
        self.ready_dir.mkdir(parents=True, exist_ok=True)
        self.dl_dir = self.root / "downloads"
        self.dl_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "state.db"
        self.sched_file = self.root / "block7_schedule.json"
        self.cfg_file = self.root / "block7_config.json"
        self.pages_file = self.root / "pages_registry.json"
        pages_registry.load_pages(self.pages_file)
        block7_publisher.save_config({"scheduler_paused": False, "max_per_day": 0}, cfg_file=self.cfg_file)
        block7_publisher._PUB_JOB.update({
            "running": False,
            "state": "idle",
            "mode": "",
            "stage": "",
            "file": "",
            "started_at": 0.0,
            "finished_at": 0.0,
            "error": "",
            "error_stage": "",
        })

    def tearDown(self):
        block7_publisher._PUB_JOB["running"] = False
        self.tmp.cleanup()

    def test_01_preschedule_dedupe_by_filename_and_sha256_prevents_failed_clutter(self):
        # Legacy DB without file_sha256 column -> init_publish_db safely migrates it
        legacy_conn = sqlite3.connect(str(self.db_path))
        legacy_conn.execute(
            """
            CREATE TABLE published_reels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                asset_id TEXT NOT NULL,
                page_name TEXT NOT NULL,
                filename TEXT NOT NULL,
                caption TEXT NOT NULL,
                mode TEXT NOT NULL,
                ai_label_set INTEGER NOT NULL DEFAULT 0,
                verified INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        legacy_conn.commit()
        legacy_conn.close()

        conn = block7_publisher.init_publish_db(self.db_path)
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(published_reels)").fetchall()}
        self.assertIn("file_sha256", cols)
        conn.close()

        payload = b"UNIQUE_MP4_BYTES_FOR_SOFIA_BIO150" * 100
        orig_mp4 = self.ready_dir / "SOFIA_VerifiedRootation_1206_Bio150.mp4"
        orig_mp4.write_bytes(payload)
        renamed_mp4 = self.ready_dir / "SOFIA_RenamedDuplicate_1207_Bio150.mp4"
        renamed_mp4.write_bytes(payload)

        expected_sha = block7_publisher._compute_file_sha256(orig_mp4)
        self.assertEqual(len(expected_sha), 64)
        self.assertEqual(block7_publisher._compute_file_sha256(self.ready_dir / "MISSING.mp4"), "")

        caption = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"
        now_ts = 1796600000.0

        with mock.patch.object(block6_factory, "READY_DIR", self.ready_dir), \
             mock.patch.object(block6_factory, "probe_media", return_value=GOOD_QA):
            enq1 = block7_publisher.enqueue_scheduled_reel(
                orig_mp4.name,
                caption,
                now_ts + 3600,
                page_key="sofia",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=now_ts,
            )
            self.assertTrue(enq1["ok"], enq1)
            item = enq1["item"]
            self.assertEqual(item["attempts"], 0)
            self.assertEqual(item["max_attempts"], 3)
            self.assertEqual(item["next_retry_ts"], 0.0)
            self.assertEqual(item["file_sha256"], expected_sha)
            self.assertEqual(item["error_stage"], "")

            # Exact filename duplicate rejected cleanly without adding failed row
            dup_name = block7_publisher.enqueue_scheduled_reel(
                orig_mp4.name,
                caption,
                now_ts + 7200,
                page_key="sofia",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=now_ts,
            )
            self.assertFalse(dup_name["ok"])
            self.assertTrue(dup_name.get("duplicate_blocked"))

            # Renamed byte-identical MP4 caught by file_sha256 without adding failed row
            dup_sha = block7_publisher.enqueue_scheduled_reel(
                renamed_mp4.name,
                caption,
                now_ts + 10800,
                page_key="sofia",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=now_ts,
            )
            self.assertFalse(dup_sha["ok"])
            self.assertTrue(dup_sha.get("duplicate_blocked"))
            self.assertIn("sha256", dup_sha["error"].lower())

            sched_rows = block7_publisher.load_schedule(self.sched_file)
            self.assertEqual(len(sched_rows), 1)
            self.assertFalse(any(r.get("status") == "failed" for r in sched_rows))

            # Clear schedule and record original as published with file_sha256 -> renamed MP4 still blocked!
            block7_publisher.save_schedule([], self.sched_file)
            c2 = block7_publisher.init_publish_db(self.db_path)
            c2.execute(
                "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified, file_sha256) VALUES(?,?,?,?,?,?,?,?,?)",
                (now_ts, "1538603465993151", "Sofía Bienestar", orig_mp4.name, caption, "publish_now", 1, 1, expected_sha),
            )
            c2.commit()
            c2.close()

            dup_pub_sha = block7_publisher.enqueue_scheduled_reel(
                renamed_mp4.name,
                caption,
                now_ts + 14400,
                page_key="sofia",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=now_ts,
            )
            self.assertFalse(dup_pub_sha["ok"])
            self.assertTrue(dup_pub_sha.get("duplicate_blocked"))
            self.assertEqual(block7_publisher.load_schedule(self.sched_file), [])

    def test_02_prepublish_upload_timeout_retries_with_backoff_and_succeeds(self):
        mp4 = self.ready_dir / "CARLOS_RetryTest_01.mp4"
        mp4.write_bytes(b"CARLOS_RETRY_VIDEO_BYTES" * 100)
        caption = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #rutinareal"
        t0 = 1796600000.0

        with mock.patch.object(block6_factory, "READY_DIR", self.ready_dir), \
             mock.patch.object(block6_factory, "probe_media", return_value=GOOD_QA):
            enq = block7_publisher.enqueue_scheduled_reel(
                mp4.name,
                caption,
                t0 - 10.0,
                page_key="carlos",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=t0,
            )
            self.assertTrue(enq["ok"])
            item_id = enq["item"]["id"]

        call_count = {"n": 0}

        def fake_start_publish_job(**kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                block7_publisher._PUB_JOB.update({
                    "running": False,
                    "state": "error",
                    "error": "Video upload did not finish in Reels Composer before timeout — aborted publish fail-closed",
                    "error_stage": "pre_publish",
                })
                return {"ok": True, "started": True}
            conn = block7_publisher.init_publish_db(self.db_path)
            conn.execute(
                "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified, file_sha256) VALUES(?,?,?,?,?,?,?,?,?)",
                (t0 + 605.0, "1503088536215663", "Carlos Rutina Real", mp4.name, caption, "publish_now", 1, 1, block7_publisher._compute_file_sha256(mp4)),
            )
            conn.commit()
            conn.close()
            block7_publisher._PUB_JOB.update({
                "running": False,
                "state": "done",
                "error": "",
                "error_stage": "",
            })
            return {"ok": True, "started": True}

        with mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(block7_publisher, "start_publish_job", side_effect=fake_start_publish_job):
            # Tick 1 at t0: pre_publish failure -> stays 'scheduled' with attempts=1, next_retry_ts = t0 + 600
            r1 = block7_publisher.run_due_scheduled_reels(
                now_ts=t0,
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                cfg_file=self.cfg_file,
                poll_sec=0.01,
            )
            self.assertTrue(r1["ran"])
            self.assertFalse(r1["published"])
            rows1 = block7_publisher.load_schedule(self.sched_file)
            self.assertEqual(rows1[0]["status"], "scheduled")
            self.assertEqual(rows1[0]["error_stage"], "pre_publish")
            self.assertEqual(rows1[0]["attempts"], 1)
            self.assertEqual(rows1[0]["next_retry_ts"], t0 + 600.0)
            self.assertIn("Video upload did not finish", rows1[0]["last_error"])

            # Tick at t0 + 300s (before backoff expires) -> skipped
            r_early = block7_publisher.run_due_scheduled_reels(
                now_ts=t0 + 300.0,
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                cfg_file=self.cfg_file,
                poll_sec=0.01,
            )
            self.assertFalse(r_early["ran"])
            self.assertEqual(call_count["n"], 1)

            # Tick at t0 + 605s -> retried & published cleanly!
            r2 = block7_publisher.run_due_scheduled_reels(
                now_ts=t0 + 605.0,
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                cfg_file=self.cfg_file,
                poll_sec=0.01,
            )
            self.assertTrue(r2["ran"])
            self.assertTrue(r2["published"])
            rows2 = block7_publisher.load_schedule(self.sched_file)
            self.assertEqual(rows2[0]["id"], item_id)
            self.assertEqual(rows2[0]["status"], "published")
            self.assertEqual(call_count["n"], 2)

        # Also verify max_attempts=3 exhaustion marks 'failed' cleanly with 600s -> 1800s backoff
        item = {"attempts": 0, "max_attempts": 3, "status": "publishing"}
        block7_publisher._apply_publish_outcome(item, ok=False, error="timeout 1", error_stage="pre_publish", now_ts=1000.0)
        self.assertEqual((item["status"], item["attempts"], item["next_retry_ts"]), ("scheduled", 1, 1600.0))
        block7_publisher._apply_publish_outcome(item, ok=False, error="timeout 2", error_stage="pre_publish", now_ts=2000.0)
        self.assertEqual((item["status"], item["attempts"], item["next_retry_ts"]), ("scheduled", 2, 3800.0))
        block7_publisher._apply_publish_outcome(item, ok=False, error="timeout 3", error_stage="pre_publish", now_ts=4000.0)
        self.assertEqual((item["status"], item["attempts"], item["next_retry_ts"]), ("failed", 3, 0.0))

    def test_03_post_submit_ambiguity_locks_unconfirmed_and_never_double_publishes(self):
        mp4 = self.ready_dir / "SOFIA_PostSubmitCrash_01.mp4"
        mp4.write_bytes(b"SOFIA_POST_SUBMIT_BYTES" * 100)
        caption = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"
        t0 = 1796600000.0

        with mock.patch.object(block6_factory, "READY_DIR", self.ready_dir), \
             mock.patch.object(block6_factory, "probe_media", return_value=GOOD_QA):
            enq = block7_publisher.enqueue_scheduled_reel(
                mp4.name,
                caption,
                t0 - 5.0,
                page_key="sofia",
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                now_ts=t0,
            )
            self.assertTrue(enq["ok"])
            item_id = enq["item"]["id"]

        # Exercise REAL start_publish_job worker on PC Reels Composer path crashing AFTER tapping Share
        tap_actions = []

        def fake_http(method, url, body=None, timeout=10.0):
            if url.endswith("/act"):
                act = (body or {}).get("action")
                tap_actions.append((act, (body or {}).get("target")))
                if act == "upload_file":
                    return True, 200, 10.0, {"ok": True}
                if act == "tap" and (body or {}).get("target") == "@share1":
                    # Tapped final Share button, then network/DB crashes before confirmation!
                    return True, 200, 10.0, {"ok": True}
            return True, 200, 5.0, {"ok": True}

        snaps = iter([
            {
                "ok": True,
                "package": block7_publisher.BRAVE_PKG,
                "elements": [
                    {"ref": "url", "resource_id": "url_bar", "label": "business.facebook.com/latest/reels_composer?asset_id=1538603465993151"},
                    {"ref": "pg", "role": "text", "label": "Sofía Bienestar"},
                    {"ref": "add1", "role": "button", "label": "Add video"},
                    {"ref": "cap1", "role": "input", "label": "Let viewers know what your reel is about"},
                ],
            },
            {
                "ok": True,
                "package": block7_publisher.BRAVE_PKG,
                "elements": [
                    {"ref": "rep1", "role": "button", "label": "Replace video"},
                    {"ref": "nxt1", "role": "button", "label": "Next"},
                ],
            },
            {
                "ok": True,
                "package": block7_publisher.BRAVE_PKG,
                "elements": [{"ref": "nxt2", "role": "button", "label": "Next"}],
            },
            {
                "ok": True,
                "package": block7_publisher.BRAVE_PKG,
                "elements": [{"ref": "share1", "role": "button", "label": "Share"}],
            },
            {
                "ok": True,
                "package": block7_publisher.BRAVE_PKG,
                "elements": [{"ref": "share1", "role": "button", "label": "Share"}],
            },
        ])

        orig_init_db = block7_publisher.init_publish_db

        def crash_on_worker_db(p=None):
            # Allow preflight & rate check (first calls), fail only on post-tap worker DB insert
            if any(t[1] == "@share1" for t in tap_actions):
                raise RuntimeError("Simulated post-Share network/SQLite crash before confirmation")
            return orig_init_db(p or self.db_path)

        with mock.patch.object(node_platform, "IS_PC", True), \
             mock.patch.object(block6_factory, "READY_DIR", self.ready_dir), \
             mock.patch.object(block6_factory, "probe_media", return_value=GOOD_QA), \
             mock.patch.object(block7_publisher, "DOWNLOADS_DIR", self.dl_dir), \
             mock.patch.object(block7_publisher, "_http_json", side_effect=fake_http), \
             mock.patch.object(block7_publisher, "_snap", side_effect=lambda: next(snaps)), \
             mock.patch.object(block7_publisher, "init_publish_db", side_effect=crash_on_worker_db), \
             mock.patch.object(block7_publisher.time, "sleep", return_value=None), \
             mock.patch.object(block3_closer, "assert_brave_valid", return_value=None), \
             mock.patch.object(block3_closer, "verify_asset_id", return_value="1538603465993151"), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")):
            r1 = block7_publisher.run_due_scheduled_reels(
                now_ts=t0,
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                cfg_file=self.cfg_file,
                poll_sec=0.01,
            )

        self.assertTrue(r1["ran"])
        self.assertFalse(r1["published"])
        rows = block7_publisher.load_schedule(self.sched_file)
        self.assertEqual(rows[0]["status"], "unconfirmed_locked")
        self.assertEqual(rows[0]["error_stage"], "post_submit")
        share_taps_first_run = sum(1 for a, tgt in tap_actions if a == "tap" and tgt == "@share1")
        self.assertEqual(share_taps_first_run, 1)

        # Second & third daemon ticks NEVER touch unconfirmed_locked -> P(double_publish) == 0!
        with mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(block7_publisher, "start_publish_job") as spy_start:
            r2 = block7_publisher.run_due_scheduled_reels(
                now_ts=t0 + 600.0,
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                cfg_file=self.cfg_file,
                poll_sec=0.01,
            )
            r3 = block7_publisher.run_due_scheduled_reels(
                now_ts=t0 + 3600.0,
                sched_file=self.sched_file,
                db_path=self.db_path,
                pages_file=self.pages_file,
                cfg_file=self.cfg_file,
                poll_sec=0.01,
            )
            self.assertFalse(r2["ran"])
            self.assertFalse(r3["ran"])
            spy_start.assert_not_called()

        # Manual retry refuses unconfirmed_locked unless confirm_unconfirmed=True
        refused = block7_publisher.retry_scheduled_reel(item_id, sched_file=self.sched_file)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused.get("unconfirmed_locked"))

    def test_04_adaptive_upload_progress_detector_and_caption_1211_fallback(self):
        # 1. _detect_upload_progress_signal covers %, English, and Spanish cues
        self.assertEqual(
            block7_publisher._detect_upload_progress_signal([{"label": "Uploading video 42%"}]),
            (True, "42%"),
        )
        self.assertEqual(
            block7_publisher._detect_upload_progress_signal([{"label": "Subiendo tu Reel..."}]),
            (True, "subiendo"),
        )
        self.assertEqual(
            block7_publisher._detect_upload_progress_signal([{"label": "Processing video"}]),
            (True, "processing"),
        )
        self.assertEqual(
            block7_publisher._detect_upload_progress_signal([{"label": "Preparando vista previa"}]),
            (True, "preparando"),
        )
        self.assertEqual(
            block7_publisher._detect_upload_progress_signal([{"label": "Cancel"}]),
            (False, ""),
        )

        # 2. Adaptive grace saves slow upload completing inside +60s grace after base timeout
        # base=10s, grace=20s, step=2.5s -> base=4 polls, total=12 polls. Completes on poll 7!
        poll_snaps = [
            {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "Uploading 30%"}]},
            {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "Uploading 45%"}]},
            {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "Uploading 60%"}]},
            {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "Uploading 72%"}]},
            {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "Uploading 85%"}]},
            {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "Processing 96%"}]},
            {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "100% uploaded"}]},
        ]
        idx = {"i": 0}

        def next_prog_snap():
            s = poll_snaps[min(idx["i"], len(poll_snaps) - 1)]
            idx["i"] += 1
            return s

        with mock.patch.object(block7_publisher.time, "sleep", return_value=None):
            ok_up, sig_up = block7_publisher._wait_for_reels_composer_upload(
                snap_fn=next_prog_snap,
                base_timeout_sec=10.0,
                adaptive_grace_sec=20.0,
                poll_interval_sec=2.5,
            )
        self.assertTrue(ok_up)
        self.assertEqual(idx["i"], 7)

        # Stalled forever at 40% is bounded by base + grace and aborts fail-closed
        with mock.patch.object(block7_publisher.time, "sleep", return_value=None):
            ok_stall, sig_stall = block7_publisher._wait_for_reels_composer_upload(
                snap_fn=lambda: {"package": block7_publisher.BRAVE_PKG, "elements": [{"label": "Uploading 40%"}]},
                base_timeout_sec=10.0,
                adaptive_grace_sec=20.0,
                poll_interval_sec=2.5,
            )
        self.assertFalse(ok_stall)
        self.assertEqual(sig_stall, "40%")

        # 3. Pocket AI 1211 / 1155 / timeout / lint-fail fallback across sofia, carlos, lupita
        def fake_1211(*args, **kwargs):
            return False, 502, 14.0, {"ok": False, "code": 1211, "error": "Pocket AI error 1211"}

        with mock.patch.object(block7_publisher, "_http_json", side_effect=fake_1211):
            for pk in ("sofia", "carlos", "lupita"):
                seen_variants = set()
                for v in range(8):
                    res = block7_publisher.draft_reel_caption_ai(
                        f"{pk.upper()}_Reel_{v}.mp4",
                        angle=f"Hook angle {v}",
                        page_key=pk,
                    )
                    self.assertTrue(res["ok"])
                    self.assertTrue(res["lint_ok"], res)
                    self.assertEqual(res["draft_source"], "deterministic_fallback")
                    cap = res["caption"]
                    self.assertIn("#ad", cap.lower())
                    self.assertFalse(block7_publisher.FORBIDDEN_URL_RE.search(cap))
                    self.assertEqual(block6_factory.FORBIDDEN_MEDICAL_RE.findall(cap), [])
                    self.assertEqual(block6_factory.FORBIDDEN_DM_CTA_RE.findall(cap), [])
                    ok_lint, errs, _ = block7_publisher.lint_reel_caption(cap)
                    self.assertTrue(ok_lint, errs)
                    seen_variants.add(cap)
                self.assertGreaterEqual(len(seen_variants), 2, f"Expected variant rotation for {pk}")


if __name__ == "__main__":
    unittest.main()
