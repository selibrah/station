import base64
import inspect
import io
import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import block2_ai  # noqa: E402
import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import block10_safety  # noqa: E402
import server  # noqa: E402


class _FakeHTTPResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestV281Fixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.orig_attrs = {}
        self._patch_attr(server, "DATA_DIR", self.root / "srv_data")
        self._patch_attr(server, "CONFIG_FILE", self.root / "srv_data" / "config.json")
        self._patch_attr(server, "EVENTS_FILE", self.root / "srv_data" / "events.jsonl")
        self._patch_attr(server, "AUTH_FILE", self.root / "srv_data" / "auth.json")
        self._patch_attr(server, "PASS_HINT_FILE", self.root / "srv_data" / "passphrase.txt")
        self._patch_attr(block6_factory, "ROOTATION_DIR", self.root / "rootation")
        self._patch_attr(block6_factory, "DATA_DIR", self.root / "b6_data")
        self._patch_attr(block6_factory, "GENERATED_DIR", self.root / "rootation" / "generated")
        self._patch_attr(block6_factory, "READY_DIR", self.root / "rootation" / "ready_to_post")
        self._patch_attr(block6_factory, "ARCHIVE_DIR", self.root / "rootation" / "archive_reels")
        self._patch_attr(block6_factory, "DISCARDED_TAKES_DIR", self.root / "rootation" / "discarded_takes")
        self._patch_attr(block6_factory, "ASSETS_DIR", self.root / "rootation" / "assets")
        self._patch_attr(block6_factory, "DOWNLOADS_DIR", self.root / "downloads")
        self._patch_attr(block6_factory, "THUMB_DIR", self.root / "b6_data" / "b6_thumbs")
        self._patch_attr(block10_safety, "DATA_DIR", self.root / "b10_data")
        self._patch_attr(block10_safety, "SAFETY_STATE_FILE", self.root / "b10_data" / "b10.json")
        server._SYSTEMUI_SNAP_CACHE["ts"] = 0.0
        server._SYSTEMUI_SNAP_CACHE["pkg"] = ""

    def tearDown(self):
        for (mod, name), val in reversed(list(self.orig_attrs.items())):
            setattr(mod, name, val)
        self.tmp.cleanup()

    def _patch_attr(self, mod, name: str, val):
        if (mod, name) not in self.orig_attrs:
            self.orig_attrs[(mod, name)] = getattr(mod, name)
        setattr(mod, name, val)

    def _make_dummy_mp4(self, name: str = "take_test.mp4") -> Path:
        block6_factory.GENERATED_DIR.mkdir(parents=True, exist_ok=True)
        mp4 = block6_factory.GENERATED_DIR / name
        mp4.write_bytes(b"0" * (450 * 1024))
        return mp4

    @staticmethod
    def _good_probe(p: Path) -> dict:
        return {
            "ok": True,
            "name": p.name,
            "path": str(p),
            "size_mb": 1.6,
            "width": 1080,
            "height": 1920,
            "duration_sec": 10.5,
            "has_audio": True,
            "is_9_16": True,
        }

    def test_vision_qa_sends_b64_and_passes_when_bottle_and_face_ok(self):
        mp4 = self._make_dummy_mp4("sofia_good.mp4")
        fake_b64 = base64.b64encode(b"JPEG_STRIP_BYTES").decode("ascii")
        captured = {}

        def fake_urlopen(req, timeout=0):
            captured["url"] = req.full_url
            captured["timeout"] = timeout
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeHTTPResp({
                "ok": True,
                "text": "SCORE: 42\nBOTTLE_OK: YES\nFACE_OK: YES\nREASON: Real burgundy Rootation bottle and natural face.",
            })

        with mock.patch.dict(os.environ, {"NODE_CONTROL_DISABLE_POCKET_AI": ""}), \
             mock.patch.object(block6_factory, "FFMPEG", ""), \
             mock.patch.object(block6_factory, "probe_media", side_effect=self._good_probe), \
             mock.patch.object(block6_factory, "_build_qa_contact_sheet_b64", return_value=fake_b64), \
             mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = block6_factory.score_video_candidate_qa(
                mp4, page_key="sofia", hook_text="Dos gomitas sin azúcar con tu cena.", use_ai=True
            )

        self.assertEqual(captured["url"], "http://127.0.0.1:19830/generate")
        self.assertEqual(captured["timeout"], 18.0)
        self.assertEqual(captured["body"]["max_tokens"], 180)
        self.assertEqual(
            captured["body"]["images"],
            [{"mime_type": "image/jpeg", "data": fake_b64, "filename": "qa_strip.jpg"}],
        )
        self.assertTrue(res["passed"])
        self.assertTrue(res["vision_multimodal"])
        self.assertIs(res["bottle_ok"], True)
        self.assertIs(res["face_ok"], True)
        self.assertGreaterEqual(res["score"], 85)

    def test_vision_qa_fails_closed_when_bottle_no_or_face_no(self):
        mp4 = self._make_dummy_mp4("sofia_bad_bottle.mp4")
        fake_b64 = base64.b64encode(b"JPEG_STRIP_BYTES").decode("ascii")

        def fake_bad_bottle(req, timeout=0):
            return _FakeHTTPResp({
                "ok": True,
                "text": "SCORE: 44\nBOTTLE_OK: NO\nFACE_OK: YES\nREASON: Generic white bottle detected.",
            })

        with mock.patch.dict(os.environ, {"NODE_CONTROL_DISABLE_POCKET_AI": ""}), \
             mock.patch.object(block6_factory, "FFMPEG", ""), \
             mock.patch.object(block6_factory, "probe_media", side_effect=self._good_probe), \
             mock.patch.object(block6_factory, "_build_qa_contact_sheet_b64", return_value=fake_b64), \
             mock.patch("urllib.request.urlopen", side_effect=fake_bad_bottle):
            res = block6_factory.score_video_candidate_qa(mp4, page_key="sofia", use_ai=True)

        self.assertFalse(res["passed"])
        self.assertLessEqual(res["score"], 50)
        self.assertIs(res["bottle_ok"], False)
        self.assertTrue(any("hallucinated/wrong bottle" in r for r in res["reasons"]))

        def fake_bad_face(req, timeout=0):
            return _FakeHTTPResp({
                "ok": True,
                "text": "SCORE: 40\nBOTTLE_OK: YES\nFACE_OK: NO\nREASON: Warped fingers and face.",
            })

        with mock.patch.dict(os.environ, {"NODE_CONTROL_DISABLE_POCKET_AI": ""}), \
             mock.patch.object(block6_factory, "FFMPEG", ""), \
             mock.patch.object(block6_factory, "probe_media", side_effect=self._good_probe), \
             mock.patch.object(block6_factory, "_build_qa_contact_sheet_b64", return_value=fake_b64), \
             mock.patch("urllib.request.urlopen", side_effect=fake_bad_face):
            res_face = block6_factory.score_video_candidate_qa(mp4, page_key="sofia", use_ai=True)

        self.assertFalse(res_face["passed"])
        self.assertLessEqual(res_face["score"], 50)
        self.assertIs(res_face["face_ok"], False)
        self.assertTrue(any("distorted face" in r for r in res_face["reasons"]))

    def test_vision_qa_contact_sheet_cleans_tempfile_and_offline_fallback(self):
        mp4 = self._make_dummy_mp4("sofia_offline.mp4")
        fake_ffmpeg = self.root / "ffmpeg"
        fake_ffmpeg.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        created_paths = []

        def fake_run(cmd, capture_output=True, timeout=18):
            out = Path(cmd[-1])
            created_paths.append(out)
            out.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 400)
            return mock.Mock(returncode=0)

        with mock.patch.object(block6_factory, "FFMPEG", str(fake_ffmpeg)), \
             mock.patch("subprocess.run", side_effect=fake_run):
            b64 = block6_factory._build_qa_contact_sheet_b64(mp4, 10.5)

        self.assertTrue(b64)
        self.assertEqual(len(created_paths), 1)
        self.assertFalse(created_paths[0].exists())

        with mock.patch.dict(os.environ, {"NODE_CONTROL_DISABLE_POCKET_AI": ""}), \
             mock.patch.object(block6_factory, "FFMPEG", ""), \
             mock.patch.object(block6_factory, "probe_media", side_effect=self._good_probe), \
             mock.patch.object(block6_factory, "_build_qa_contact_sheet_b64", return_value=b64), \
             mock.patch("urllib.request.urlopen", side_effect=OSError("connection refused")):
            res = block6_factory.score_video_candidate_qa(mp4, page_key="sofia", use_ai=True)

        self.assertTrue(res["passed"])
        self.assertFalse(res["vision_multimodal"])
        self.assertIsNone(res["bottle_ok"])
        self.assertIsNone(res["face_ok"])

    def test_prune_storage_hygiene_preserves_ready_assets_and_scheduled(self):
        for d in (
            block6_factory.DISCARDED_TAKES_DIR,
            block6_factory.ARCHIVE_DIR,
            block6_factory.THUMB_DIR,
            block6_factory.DATA_DIR / "video_audit_thumbs",
            block6_factory.DOWNLOADS_DIR,
            block6_factory.READY_DIR,
            block6_factory.ASSETS_DIR,
        ):
            d.mkdir(parents=True, exist_ok=True)

        now = time.time()
        old_discard = block6_factory.DISCARDED_TAKES_DIR / "old_take.mp4"
        fresh_discard = block6_factory.DISCARDED_TAKES_DIR / "fresh_take.mp4"
        old_archive = block6_factory.ARCHIVE_DIR / "old_arch.mp4"
        old_thumb = block6_factory.THUMB_DIR / "old_thumb.jpg"
        old_audit_thumb = block6_factory.DATA_DIR / "video_audit_thumbs" / "old_audit.jpg"
        old_dl_stale = block6_factory.DOWNLOADS_DIR / "stale_flow.mp4"
        old_dl_sched = block6_factory.DOWNLOADS_DIR / "scheduled_clip.mp4"
        old_dl_ready = block6_factory.DOWNLOADS_DIR / "already_ready.mp4"
        ready_keep = block6_factory.READY_DIR / "already_ready.mp4"
        asset_keep = block6_factory.ASSETS_DIR / "IMG_jar.MOV"

        for f in (
            old_discard, fresh_discard, old_archive, old_thumb, old_audit_thumb,
            old_dl_stale, old_dl_sched, old_dl_ready, ready_keep, asset_keep,
        ):
            f.write_bytes(b"X" * 4096)

        old_3d = now - (72 * 3600)
        old_10d = now - (10 * 86400)
        os.utime(old_discard, (old_3d, old_3d))
        os.utime(old_archive, (old_10d, old_10d))
        os.utime(old_thumb, (old_3d, old_3d))
        os.utime(old_audit_thumb, (old_3d, old_3d))
        os.utime(old_dl_stale, (old_10d, old_10d))
        os.utime(old_dl_sched, (old_10d, old_10d))
        os.utime(old_dl_ready, (old_10d, old_10d))
        os.utime(ready_keep, (old_10d, old_10d))
        os.utime(asset_keep, (old_10d, old_10d))

        sched_file = self.root / "schedule.json"
        sched_file.write_text(
            json.dumps([{"filename": "scheduled_clip.mp4", "status": "scheduled"}]),
            encoding="utf-8",
        )

        # Healthy free disk skips prune when force=False
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=20 * (1024 ** 3))):
            res_skip = block6_factory.prune_storage_hygiene(force=False, sched_file=sched_file)
        self.assertTrue(res_skip["ok"])
        self.assertTrue(res_skip["skipped"])
        self.assertEqual(res_skip["deleted_count"], 0)
        self.assertTrue(old_discard.exists())

        # Low free disk or force=True prunes only stale non-protected files
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=8 * (1024 ** 3))):
            res_run = block6_factory.prune_storage_hygiene(force=False, sched_file=sched_file)

        self.assertTrue(res_run["ok"])
        self.assertFalse(res_run["skipped"])
        self.assertEqual(res_run["deleted_count"], 5)
        self.assertFalse(old_discard.exists())
        self.assertFalse(old_archive.exists())
        self.assertFalse(old_thumb.exists())
        self.assertFalse(old_audit_thumb.exists())
        self.assertFalse(old_dl_stale.exists())
        # Protected files MUST remain intact
        self.assertTrue(fresh_discard.exists())
        self.assertTrue(old_dl_sched.exists())
        self.assertTrue(old_dl_ready.exists())
        self.assertTrue(ready_keep.exists())
        self.assertTrue(asset_keep.exists())

    def test_samsung_systemui_false_warning_resolved_and_block10_status(self):
        self.assertTrue(server.APP_VERSION.startswith(("2.9.", "3.")))

        def fake_http(method, url, body=None, timeout=4.0):
            if url.endswith("/ping"):
                return True, 200, 12.0, {
                    "a11y_connected": True,
                    "ws_connected": True,
                    "device_locked": False,
                    "screen_interactive": True,
                    "foreground_pkg": "com.android.systemui",
                    "pss_mb": 42,
                    "uptime_ms": 120000,
                }
            if url.endswith("/snapshot"):
                return True, 200, 18.0, {"package": server.BRAVE_PKG}
            if url.endswith("/health"):
                return True, 200, 10.0, {"cookies_ready": True, "connected_phones": ["s20fe"], "uptime_sec": 300}
            return False, 0, 5.0, "offline"

        with mock.patch.object(server, "http_json", side_effect=fake_http), \
             mock.patch.object(server, "read_battery", return_value={"available": True, "percentage": 88, "temperature": 30.0, "plugged": "PLUGGED_AC", "status": "NOT_CHARGING"}), \
             mock.patch.object(server, "read_memory_info", return_value={"total_mb": 5628, "available_mb": 2000, "used_mb": 3628, "swap_total_mb": 4095, "swap_free_mb": 2000}), \
             mock.patch.object(server, "read_uptime_and_load", return_value=(7200.0, 0.4)), \
             mock.patch.object(server, "inspect_boot_scripts", return_value=[{"state": "ok"}] * 5), \
             mock.patch.object(server, "read_tailscale_ip", return_value="100.64.0.1"), \
             mock.patch.object(server, "tcp_open", return_value=(True, 2.0)):
            snap = server.collect_runtime_snapshot(force_sensors=False)

        self.assertTrue(snap["phone_station"]["brave_focused"])
        self.assertEqual(snap["phone_station"]["foreground_pkg"], server.BRAVE_PKG)
        self.assertEqual(snap["humanized"]["level"], "ok")
        brave_svc = next(s for s in snap["services"] if s["id"] == "brave")
        self.assertEqual(brave_svc["state"], "ok")
        self.assertEqual(brave_svc["label"], "Running")

        # Verify Block 10 surfaces storage_free_gb & auto_prune_threshold_gb and stays 100/100
        db_p = self.root / "b3.db"
        sqlite3.connect(str(db_p)).close()
        with mock.patch.object(block10_safety.block3_closer, "get_auto_status", return_value={"paused": False, "running_sweep": False, "config": {"sweep_interval_sec": 120, "max_per_sweep": 3}}), \
             mock.patch.object(block10_safety.block3_closer, "get_rate_stats", return_value={"hr_count": 0, "day_count": 0, "max_day": 30, "allowed": True}), \
             mock.patch.object(block10_safety.block4_comments, "get_auto_status", return_value={"paused": False, "running_sweep": False, "config": {"sweep_interval_sec": 300, "max_per_sweep": 3}}), \
             mock.patch.object(block10_safety.block4_comments, "get_comment_rates", return_value={"c2dm": {"hr_count": 0, "day_count": 0, "max_day": 10, "allowed": True}, "public_comment": {"hr_count": 0, "day_count": 0, "max_day": 20, "allowed": True}}), \
             mock.patch.object(block10_safety.block7_publisher, "load_config", return_value={"scheduler_paused": False}), \
             mock.patch.object(block10_safety.block7_publisher, "get_publish_rates", return_value={"day_count": 0, "max_day": 4, "allowed": True, "by_page": {}}), \
             mock.patch.object(block10_safety.block7_publisher, "load_schedule", return_value=[]), \
             mock.patch.object(block10_safety.block8_insights, "load_config", return_value={"auto_sync_enabled": True, "interval_sec": 3600}), \
             mock.patch.object(block10_safety.block9_strategist, "get_autopilot_status", return_value={"enabled": True, "running": False, "config": {"max_reels_per_day": 2, "max_credits_per_day": 0}, "usage": {"credits_24h": 0}}), \
             mock.patch.object(block10_safety.buyer_memory, "build_clientele_dna", return_value={"vip_alerts": []}), \
             mock.patch.object(block10_safety.block2_ai, "inspect_flow_ledger", return_value={"available": True, "live_balance": 1200}):
            b10 = block10_safety.collect_block10_status(snap, state_file=self.root / "b10_data" / "s.json", db_path=db_p)

        self.assertEqual(b10["score"]["score"], 100)
        self.assertEqual(b10["auto_prune_threshold_gb"], 15.0)
        self.assertIsNotNone(b10["storage_free_gb"])

        # Negative case: systemui + snapshot package != BRAVE_PKG remains warn/unfocused
        server._SYSTEMUI_SNAP_CACHE["ts"] = 0.0
        server._SYSTEMUI_SNAP_CACHE["pkg"] = ""
        server.invalidate_runtime_cache()

        def fake_http_launcher(method, url, body=None, timeout=4.0):
            if url.endswith("/snapshot"):
                return True, 200, 12.0, {"package": "com.sec.android.app.launcher"}
            return fake_http(method, url, body=body, timeout=timeout)

        with mock.patch.object(server, "http_json", side_effect=fake_http_launcher), \
             mock.patch.object(server, "read_battery", return_value={"available": True, "percentage": 88, "temperature": 30.0, "plugged": "PLUGGED_AC", "status": "NOT_CHARGING"}), \
             mock.patch.object(server, "read_memory_info", return_value={"total_mb": 5628, "available_mb": 2000, "used_mb": 3628, "swap_total_mb": 4095, "swap_free_mb": 2000}), \
             mock.patch.object(server, "read_uptime_and_load", return_value=(7200.0, 0.4)), \
             mock.patch.object(server, "inspect_boot_scripts", return_value=[{"state": "ok"}] * 5), \
             mock.patch.object(server, "read_tailscale_ip", return_value="100.64.0.1"), \
             mock.patch.object(server, "tcp_open", return_value=(True, 2.0)):
            snap2 = server.collect_runtime_snapshot(force_sensors=False)
        self.assertFalse(snap2["phone_station"]["brave_focused"])
        brave_svc2 = next(s for s in snap2["services"] if s["id"] == "brave")
        self.assertEqual(brave_svc2["state"], "warn")

    def test_block10_prune_storage_endpoint(self):
        import urllib.request
        from http.server import ThreadingHTTPServer
        import threading

        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            tok = server.issue_session_token()
            prune_res = {"ok": True, "skipped": False, "deleted_count": 2, "freed_mb": 12.5, "free_gb_before": 10.0, "free_gb_after": 10.01, "deleted_files": ["a.mp4", "b.jpg"]}
            with mock.patch.object(block6_factory, "prune_storage_hygiene", return_value=prune_res) as m_prune, \
                 mock.patch.object(server, "collect_runtime_snapshot", return_value={"humanized": {"level": "ok"}, "hardware": {"battery": {}}}), \
                 mock.patch.object(block10_safety, "collect_block10_status", return_value={"ok": True, "score": {"score": 100}, "storage_free_gb": 10.01, "auto_prune_threshold_gb": 15.0}):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/block10/prune-storage",
                    data=json.dumps({"force": True}).encode("utf-8"),
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Cookie": f"{server.SESSION_COOKIE}={tok}",
                    },
                )
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
            m_prune.assert_called_once_with(force=True)
            self.assertEqual(payload["result"]["deleted_count"], 2)
            self.assertEqual(payload["block10"]["auto_prune_threshold_gb"], 15.0)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_preflight_reel_for_publish_and_lint_flow_prompt(self):
        # 1. block2_ai.lint_flow_prompt rejects DM-spam CTA ("comenta precio")
        lint_bad = block2_ai.lint_flow_prompt(
            spoken_line="Si quieres saber más comenta precio aquí abajo hoy mismo.",
            visual_prompt="Handheld smartphone video chest-high natural kitchen window light.",
            role="hook",
        )
        self.assertFalse(lint_bad["ok"])
        self.assertTrue(any("DM CTA" in e for e in lint_bad["errors"]))

        # 2. block7_publisher.preflight_reel_for_publish
        block6_factory.READY_DIR.mkdir(parents=True, exist_ok=True)
        reel_p = block6_factory.READY_DIR / "SOFIA_Reel_Test.mp4"
        reel_p.write_bytes(b"0" * (600 * 1024))
        sched_file = self.root / "sched.json"
        sched_file.write_text(
            json.dumps([{"filename": "SOFIA_Reel_Test.mp4", "page_key": "sofia", "status": "scheduled"}]),
            encoding="utf-8",
        )
        db_p = self.root / "b7.db"
        clean_caption = "Dos gomitas sin azúcar de berberina con tu cena. Link en mi bio. #ad #bienestar"

        sig = inspect.signature(block7_publisher.preflight_reel_for_publish)
        with mock.patch.object(block6_factory, "probe_media", side_effect=self._good_probe), \
             mock.patch.object(block7_publisher, "get_published_filenames", return_value=set()), \
             mock.patch.object(block7_publisher, "get_publish_rates", return_value={"allowed": True, "day_count": 0, "max_day": 4}):
            if "check_schedule_dup" in sig.parameters:
                pre = block7_publisher.preflight_reel_for_publish(
                    "SOFIA_Reel_Test.mp4",
                    clean_caption,
                    db_path=db_p,
                    page_key="sofia",
                    sched_file=sched_file,
                    check_schedule_dup=False,
                )
            else:
                pre = block7_publisher.preflight_reel_for_publish(
                    "SOFIA_Reel_Test.mp4",
                    clean_caption,
                    db_path=db_p,
                    page_key="sofia",
                    sched_file=sched_file,
                    allow_duplicate=True,
                )
        self.assertTrue(pre["ok"], pre.get("errors"))


if __name__ == "__main__":
    unittest.main()
