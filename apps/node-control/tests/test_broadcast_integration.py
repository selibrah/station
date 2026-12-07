import json
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import block2_ai  # noqa: E402
import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import block9_strategist  # noqa: E402
import server  # noqa: E402


class TestBroadcastIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._orig: list[tuple[object, str, object]] = []
        self._orig_build_job = dict(block6_factory._BUILD_JOB)

        self._patch(server, "DATA_DIR", self.root / "srv_data")
        self._patch(server, "CONFIG_FILE", self.root / "srv_data" / "config.json")
        self._patch(server, "EVENTS_FILE", self.root / "srv_data" / "events.jsonl")
        self._patch(server, "AUTH_FILE", self.root / "srv_data" / "auth.json")
        self._patch(server, "PASS_HINT_FILE", self.root / "srv_data" / "passphrase.txt")

        self._patch(block6_factory, "ROOTATION_DIR", self.root / "rootation")
        self._patch(block6_factory, "DATA_DIR", self.root / "b6_data")
        self._patch(block6_factory, "GENERATED_DIR", self.root / "rootation" / "generated")
        self._patch(block6_factory, "READY_DIR", self.root / "rootation" / "ready_to_post")
        self._patch(block6_factory, "ARCHIVE_DIR", self.root / "rootation" / "archive_reels")
        self._patch(block6_factory, "DISCARDED_TAKES_DIR", self.root / "rootation" / "discarded_takes")
        self._patch(block6_factory, "ASSETS_DIR", self.root / "rootation" / "assets")
        self._patch(block6_factory, "DOWNLOADS_DIR", self.root / "downloads")
        self._patch(block6_factory, "THUMB_DIR", self.root / "b6_data" / "b6_thumbs")

        block6_factory._BUILD_JOB.clear()
        block6_factory._BUILD_JOB.update(self._orig_build_job)
        block6_factory._BUILD_JOB["running"] = False
        block6_factory._BUILD_JOB["state"] = "idle"

    def tearDown(self):
        block6_factory._BUILD_JOB.clear()
        block6_factory._BUILD_JOB.update(self._orig_build_job)
        for obj, attr, val in reversed(self._orig):
            setattr(obj, attr, val)
        self.tmp.cleanup()

    def _patch(self, obj, attr: str, val):
        self._orig.append((obj, attr, getattr(obj, attr)))
        setattr(obj, attr, val)

    def _make_clip(self, directory: Path, name: str) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        p = directory / name
        p.write_bytes(b"FAKE_MP4_DATA_" * 1024)
        return p

    @staticmethod
    def _good_probe(p: Path) -> dict:
        return {
            "ok": True,
            "name": p.name,
            "path": str(p),
            "size_mb": 2.4,
            "width": 1080,
            "height": 1920,
            "duration_sec": 12.0,
            "has_audio": True,
            "is_9_16": True,
            "mtime": time.time(),
        }

    def test_server_app_version_and_new_routes(self):
        self.assertEqual(server.APP_VERSION, "3.0.0-broadcast-studio")

        captured_clone = {}

        def fake_start_clone(**kw):
            captured_clone.update({k: v for k, v in kw.items() if k != "on_event"})
            return {"ok": True, "started": True, "count": kw.get("count")}

        fake_cloner = types.SimpleNamespace(
            start_clone_winner_job=fake_start_clone,
            generate_clone_scripts=lambda **kw: [{"angle": "Price", "hook": "¿En Costco cuestan $100?", "kw": kw}],
            get_cloner_job=lambda: {"ok": True, "running": True, "state": "running", "completed": 1, "total": 3, "progress_pct": 33, "stage": "Rendering variant 2/3"},
        )
        self._patch(server, "lipsync_cloner", fake_cloner)
        self._patch(block6_factory, "_STUDIO_IMPORTS_TRIED", True)
        self._patch(block6_factory, "lipsync_cloner", fake_cloner)
        server.ensure_auth_config()
        auth_cookie = f"{server.SESSION_COOKIE}={server.issue_session_token()}"

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            # GET /api/v1/block6/cloner-status
            req_st = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/block6/cloner-status",
                headers={"Cookie": auth_cookie},
            )
            with urllib.request.urlopen(req_st, timeout=5) as resp:
                st = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(st["state"], "running")
            self.assertEqual(st["progress_pct"], 33)

            # POST /api/v1/block6/preview-clones
            req_prev = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/block6/preview-clones",
                data=json.dumps({"page_key": "carlos", "count": 5, "target_lang": "es-US", "source_angle": "Azúcar"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Cookie": auth_cookie},
                method="POST",
            )
            with urllib.request.urlopen(req_prev, timeout=5) as resp:
                prev_res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(prev_res["ok"])
            self.assertEqual(prev_res["clones"][0]["kw"]["page_key"], "carlos")
            self.assertEqual(prev_res["clones"][0]["kw"]["count"], 5)

            # POST /api/v1/block6/clone-winner
            req_clone = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/block6/clone-winner",
                data=json.dumps({
                    "source_file": "WINNER_01.mp4",
                    "page_key": "lupita",
                    "count": 10,
                    "target_lang": "en-US",
                    "mode": "auto",
                    "auto_schedule": True,
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Cookie": auth_cookie},
                method="POST",
            )
            with urllib.request.urlopen(req_clone, timeout=5) as resp:
                clone_res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(clone_res["result"]["started"])
            self.assertEqual(captured_clone["source_file"], "WINNER_01.mp4")
            self.assertEqual(captured_clone["page_key"], "lupita")
            self.assertEqual(captured_clone["count"], 10)
            self.assertTrue(captured_clone["auto_schedule"])
            self.assertIn("archived_reels", clone_res["block6"])

            # POST /api/v1/block6/build-reel forwards broadcast studio params
            captured_build = {}

            def fake_start_build(**kw):
                captured_build.update(kw)
                return {"ok": True, "started": True, "output_name": "SOFIA_Studio.mp4"}

            with mock.patch.object(block6_factory, "start_build_reel_job", side_effect=fake_start_build):
                req_build = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/block6/build-reel",
                    data=json.dumps({
                        "hook_path": "/tmp/fake.mp4",
                        "broadcast_mode": True,
                        "comment_author": "María G.",
                        "comment_question": "¿En Costco cuestan $100?",
                        "callout_badge": "2 Gomitas · 0g Azúcar",
                        "enable_karaoke": True,
                        "enable_face_safe": False,
                        "enable_dynamic_zoom": True,
                        "enable_antidup": False,
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": auth_cookie},
                    method="POST",
                )
                with urllib.request.urlopen(req_build, timeout=5) as resp:
                    build_res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(build_res["result"]["started"])
            self.assertTrue(captured_build["broadcast_mode"])
            self.assertEqual(captured_build["comment_author"], "María G.")
            self.assertEqual(captured_build["comment_question"], "¿En Costco cuestan $100?")
            self.assertEqual(captured_build["callout_badge"], "2 Gomitas · 0g Azúcar")
            self.assertFalse(captured_build["enable_face_safe"])
            self.assertFalse(captured_build["enable_antidup"])
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_block6_broadcast_builder_and_status_fields(self):
        hook = self._make_clip(block6_factory.GENERATED_DIR, "sofia_hook.mp4")
        block6_factory.ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        for i in range(18):
            arc = block6_factory.ARCHIVE_DIR / f"arc_{i:02d}.mp4"
            arc.write_bytes(b"ARC")
        # Hidden/AppleDouble files must be excluded from archived_reels
        (block6_factory.ARCHIVE_DIR / "._arc_hidden.mp4").write_bytes(b"HID")

        compositor_calls = []

        def fake_compose(**kw):
            compositor_calls.append(kw)
            Path(kw["output_path"]).write_bytes(b"BROADCAST_MP4_BYTES")
            if callable(kw.get("progress_cb")):
                kw["progress_cb"]("Rendering Karaoke frames")
            return {
                "ok": True,
                "face_safe_y": 742,
                "karaoke_frames": 96,
                "antidup_seed": "seed_ab12",
                "comment_bubble": kw.get("comment_bubble"),
            }

        fake_comp = types.SimpleNamespace(compose_broadcast_reel=fake_compose)
        fake_cloner = types.SimpleNamespace(get_cloner_job=lambda: {"running": False, "state": "idle"})
        self._patch(block6_factory, "_STUDIO_IMPORTS_TRIED", True)
        self._patch(block6_factory, "broadcast_compositor", fake_comp)
        self._patch(block6_factory, "lipsync_cloner", fake_cloner)

        with mock.patch.object(block6_factory, "check_toolchain", return_value={"ready": True, "ffmpeg": True, "ffprobe": True, "pillow": True, "caption_script": True, "font_path": "/tmp/f.ttf"}), \
             mock.patch.object(block6_factory, "probe_media", side_effect=self._good_probe), \
             mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.0), \
             mock.patch.object(block6_factory, "ensure_thumbnail", return_value=None):
            res = block6_factory.start_build_reel_job(
                hook_path=str(hook),
                script_text="Dos gomitas sin azúcar con la cena. El enlace está en mi bio.",
                output_name="SOFIA_Broadcast_Test",
                page_key="sofia",
                broadcast_mode=True,
                comment_author="María G.",
                comment_question="¿En Costco cuestan $100?",
                callout_badge="2 Gomitas · 0g Azúcar · Amazon EE. UU.",
                enable_karaoke=True,
                enable_face_safe=True,
                enable_dynamic_zoom=True,
                enable_antidup=True,
            )
            self.assertTrue(res["started"])

            deadline = time.time() + 5.0
            while block6_factory._BUILD_JOB["running"] and time.time() < deadline:
                time.sleep(0.05)

            status = block6_factory.collect_block6_status()

        self.assertEqual(len(compositor_calls), 1)
        call_kw = compositor_calls[0]
        self.assertEqual(call_kw["page_key"], "sofia")
        self.assertEqual(call_kw["comment_bubble"], {"author": "María G.", "question": "¿En Costco cuestan $100?"})
        self.assertEqual(call_kw["callout_badge"], "2 Gomitas · 0g Azúcar · Amazon EE. UU.")
        self.assertTrue(call_kw["enable_karaoke"])
        self.assertTrue(call_kw["enable_face_safe"])
        self.assertTrue(call_kw["enable_dynamic_zoom"])
        self.assertTrue(call_kw["enable_antidup"])

        job = status["build_job"]
        self.assertEqual(job["state"], "done")
        self.assertEqual(job["face_safe_y"], 742)
        self.assertEqual(job["karaoke_frames"], 96)
        self.assertEqual(job["antidup_seed"], "seed_ab12")
        self.assertEqual(job["comment_bubble"], {"author": "María G.", "question": "¿En Costco cuestan $100?"})
        self.assertTrue(status["broadcast_ready"])
        self.assertEqual(status["cloner_job"], {"running": False, "state": "idle"})
        self.assertEqual(len(status["archived_reels"]), 15)
        self.assertNotIn("._arc_hidden.mp4", status["archived_reels"])
        self.assertTrue((block6_factory.READY_DIR / "SOFIA_Broadcast_Test.mp4").exists())

    def test_block9_autopilot_passes_broadcast_studio_args(self):
        ap_cfg = self.root / "ap_cfg.json"
        ap_log = self.root / "ap_log.json"
        b9_data = self.root / "b9_data"
        b9_data.mkdir(parents=True, exist_ok=True)
        take_file = self._make_clip(block6_factory.DOWNLOADS_DIR, "flow_winner.mp4")

        captured_b6_args = {}

        def fake_build_reel(**kw):
            captured_b6_args.update(kw)
            return {"ok": True, "started": True, "output_name": "CARLOS_Auto.mp4"}

        with mock.patch.object(block9_strategist, "AUTOPILOT_CFG_FILE", ap_cfg), \
             mock.patch.object(block9_strategist, "AUTOPILOT_LOG_FILE", ap_log), \
             mock.patch.object(block9_strategist, "DATA_DIR", b9_data), \
             mock.patch.object(block9_strategist, "CUSTOM_EXPS_FILE", b9_data / "exps.json"), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(block3_closer, "get_auto_status", return_value={"running_sweep": False}), \
             mock.patch.object(block4_comments, "get_auto_status", return_value={"running_sweep": False}), \
             mock.patch.object(block2_ai, "inspect_flow_ledger", return_value={"live_balance": 20000, "hard_floor_balance": 500}), \
             mock.patch.object(block9_strategist, "generate_ai_growth_brief", return_value={
                 "ok": True, "title": "Sugar Free Test", "arm_a_hook": "Dos gomitas sin azúcar con tu cena.",
                 "arm_b_hook": "", "visual_prompt": "Kitchen selfie holding jar",
                 "bottleneck": "Volume", "isolated_variable": "Angle", "hypothesis": "Wins",
                 "lint_a": {"ok": True, "word_count": 7},
             }), \
             mock.patch.object(block9_strategist, "mine_live_objections", return_value={"ok": True, "top_objections": []}), \
             mock.patch.object(block6_factory, "list_source_clips", return_value={"hooks": [], "broll": []}), \
             mock.patch.object(block9_strategist, "_next_slot_for_page", return_value={"ts": time.time() + 3600, "iso": "2026-12-07T17:00:00Z", "label": "Prime"}), \
             mock.patch.object(block2_ai, "start_flow_generate_job", return_value={"ok": True}), \
             mock.patch.object(block2_ai, "get_flow_job", return_value={"running": False, "state": "done", "file_path": str(take_file)}), \
             mock.patch("block9_strategist.time.sleep", return_value=None), \
             mock.patch.object(block6_factory, "score_video_candidate_qa", return_value={"ok": True, "file": take_file.name, "score": 91, "passed": True, "reasons": []}), \
             mock.patch.object(block6_factory, "start_build_reel_job", side_effect=fake_build_reel), \
             mock.patch.object(block6_factory, "collect_block6_status", return_value={"build_job": {"running": False, "state": "done", "output_file": "CARLOS_Auto.mp4", "qa": {"passed": True}}}), \
             mock.patch.object(block7_publisher, "draft_reel_caption_ai", return_value={"ok": True, "lint_ok": True, "caption": "Enlace en bio #ad"}), \
             mock.patch.object(block7_publisher, "enqueue_scheduled_reel", return_value={"ok": True, "item": {"filename": "CARLOS_Auto.mp4"}}):
            res = block9_strategist.run_autopilot_cycle(force=True, dry_run=False, page_key="carlos")

        self.assertTrue(res["ok"])
        self.assertTrue(captured_b6_args["broadcast_mode"])
        self.assertEqual(captured_b6_args["page_key"], "carlos")
        self.assertTrue(captured_b6_args["enable_karaoke"])
        self.assertTrue(captured_b6_args["enable_face_safe"])
        self.assertTrue(captured_b6_args["enable_dynamic_zoom"])
        self.assertTrue(captured_b6_args["enable_antidup"])
        self.assertEqual(captured_b6_args["comment_author"], "Jorge R.")
        self.assertEqual(captured_b6_args["comment_question"], "¿Sirven sin azúcar?")
        self.assertEqual(captured_b6_args["callout_badge"], "2 Gomitas · 0g Azúcar · Amazon EE. UU.")

    def test_ui_preserves_existing_ids_and_includes_studio_and_cloner(self):
        html = (Path(__file__).resolve().parents[1] / "static" / "index.html").read_text(encoding="utf-8")
        required_ids = [
            "panel-b6-control", "b6-out-name", "b6-hook-select", "b6-broll-select",
            "b6-broll-sec", "b6-script-text", "b6-btn-chunk", "b6-norm-audio", "b6-btn-build",
            "b6-opt-karaoke", "b6-opt-facesafe", "b6-opt-zoom", "b6-opt-antidup",
            "b6-opt-bubble-author", "b6-opt-bubble-q", "b6-btn-fill-objection", "b6-opt-callout",
            "b6-cloner-panel", "b6-clone-source", "b6-clone-page", "b6-clone-count",
            "b6-clone-lang", "b6-clone-autosched", "b6-btn-preview-clones",
            "b6-btn-start-clone", "b6-clone-status", "b6-clone-preview-list",
        ]
        for eid in required_ids:
            self.assertIn(f'id="{eid}"', html, f"Missing UI element id={eid}")


if __name__ == "__main__":
    unittest.main()
