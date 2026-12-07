from contextlib import ExitStack
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import block2_ai  # noqa: E402
import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import block8_insights  # noqa: E402
import block9_strategist  # noqa: E402
import node_platform  # noqa: E402


class TestBrick9FlowFactory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.data_dir = self.tmp_dir / "data"
        self.dl_dir = self.tmp_dir / "downloads"
        self.discarded_dir = self.tmp_dir / "discarded"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.dl_dir.mkdir(parents=True, exist_ok=True)
        self.discarded_dir.mkdir(parents=True, exist_ok=True)
        block9_strategist._FALLBACK_STAGE1_ROTATION.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def _enter_autopilot_stack(
        self,
        stack: ExitStack,
        *,
        ap_cfg_f: Path,
        ap_log_f: Path,
        live_balance: int = 20000,
        out_name: str = "OUT.mp4",
    ) -> None:
        patches = [
            mock.patch.object(block9_strategist, "AUTOPILOT_CFG_FILE", ap_cfg_f),
            mock.patch.object(block9_strategist, "AUTOPILOT_LOG_FILE", ap_log_f),
            mock.patch.object(block9_strategist, "DATA_DIR", self.data_dir),
            mock.patch.object(block9_strategist, "CUSTOM_EXPS_FILE", self.data_dir / "exps.json"),
            mock.patch.object(block9_strategist, "EXPERIMENTS_FILE", self.data_dir / "missing_exps.json"),
            mock.patch.object(block9_strategist, "GENE_OVERRIDES_FILE", self.data_dir / "missing_ov.json"),
            mock.patch.object(block6_factory, "DISCARDED_TAKES_DIR", self.discarded_dir),
            mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")),
            mock.patch.object(block3_closer, "get_auto_status", return_value={"running_sweep": False}),
            mock.patch.object(block4_comments, "get_auto_status", return_value={"running_sweep": False}),
            mock.patch.object(block2_ai, "inspect_flow_ledger", return_value={"live_balance": live_balance, "hard_floor_balance": 500}),
            mock.patch.object(block6_factory, "list_source_clips", return_value={"hooks": [], "broll": []}),
            mock.patch.object(block9_strategist, "_next_slot_for_page", return_value={"ts": time.time() + 3600, "iso": "2026-12-07T17:00:00Z", "label": "Prime"}),
            mock.patch("block9_strategist.time.sleep", return_value=None),
            mock.patch.object(block6_factory, "collect_block6_status", return_value={"build_job": {"running": False, "state": "done", "output_file": out_name, "qa": {"passed": True}}}),
            mock.patch.object(block7_publisher, "draft_reel_caption_ai", return_value={"ok": True, "lint_ok": True, "caption": "Enlace en bio #ad"}),
            mock.patch.object(block7_publisher, "enqueue_scheduled_reel", return_value={"ok": True, "item": {"filename": out_name}}),
        ]
        for p in patches:
            stack.enter_context(p)

    def test_01_stage1_deterministic_fallback_passes_flow_preflight_for_all_3_pages(self):
        expected_voc = {"sofia": "amiga", "carlos": "compa", "lupita": "mija"}
        for pk in ("sofia", "carlos", "lupita"):
            hooks_seen = set()
            for _ in range(3):
                with mock.patch.object(block9_strategist, "load_strategy_state", return_value={"genes": {"winning": [{"gene_id": "hook::costco_4in1", "gene_key": "hook", "gene_value": "costco_4in1"}]}}), \
                     mock.patch.object(block8_insights, "collect_block8_status", return_value={"top_reels": [], "funnel": {"views": 10000, "hold_3s_pct": 42.0, "us_pct": 95.0, "atc": 12, "orders": 4, "sales_usd": 160.0}}):
                    brief = block9_strategist.build_deterministic_stage1_brief_fallback(pk)
                self.assertTrue(brief["ok"])
                self.assertEqual(brief["draft_source"], "deterministic_fallback")
                self.assertTrue(brief["lint_a"]["ok"], msg=f"{pk} lint failed: {brief['lint_a']}")
                self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(brief["arm_a_hook"]))
                self.assertIsNone(block2_ai.FORBIDDEN_DM_CTA_RE.search(brief["arm_a_hook"]))
                self.assertIn(expected_voc[pk], brief["arm_a_hook"].lower())
                hooks_seen.add(brief["arm_a_hook"])
            self.assertGreaterEqual(len(hooks_seen), 3, msg=f"Fallback hooks should rotate for {pk}")

        # Verify full Stage 1 wiring in run_autopilot_cycle when Pocket AI fails twice with 1211
        ap_cfg_f = self.data_dir / "ap_cfg.json"
        ap_log_f = self.data_dir / "ap_log.json"
        block9_strategist.save_autopilot_config(
            {"enabled": True, "smart_ready_first": False, "takes_per_reel": 1, "max_credits_per_day": 0, "max_reels_per_day": 0},
            cfg_file=ap_cfg_f,
        )
        events: list[tuple[str, str]] = []
        for pk, pg_name in (("sofia", "Sofía Bienestar"), ("carlos", "Carlos Rutina Real"), ("lupita", "Doña Lupita Sin Filtro")):
            take_file = self.dl_dir / f"{pk}_take1.mp4"
            take_file.write_bytes(b"0" * 150_000)
            events.clear()
            with ExitStack() as stack:
                self._enter_autopilot_stack(stack, ap_cfg_f=ap_cfg_f, ap_log_f=ap_log_f, out_name=f"{pk}_out.mp4")
                mock_ai = stack.enter_context(mock.patch.object(block9_strategist, "generate_ai_growth_brief", return_value={"ok": False, "error": "Pocket AI returned error: {'code': 1211}"}))
                stack.enter_context(mock.patch.object(block8_insights, "collect_block8_status", return_value={"top_reels": [], "funnel": {"views": 5000, "hold_3s_pct": 40.0, "us_pct": 92.0, "atc": 8, "orders": 2, "sales_usd": 80.0}}))
                stack.enter_context(mock.patch.object(block2_ai, "start_flow_generate_job", return_value={"ok": True}))
                stack.enter_context(mock.patch.object(block2_ai, "get_flow_job", return_value={"running": False, "state": "done", "file_path": str(take_file)}))
                stack.enter_context(mock.patch.object(block6_factory, "score_video_candidate_qa", return_value={"ok": True, "file": take_file.name, "score": 90, "passed": True, "reasons": []}))
                stack.enter_context(mock.patch.object(block6_factory, "start_build_reel_job", return_value={"ok": True, "started": True, "output_name": f"{pk}_out.mp4"}))
                res = block9_strategist.run_autopilot_cycle(
                    on_event=lambda lvl, msg: events.append((lvl, msg)),
                    force=True,
                    dry_run=False,
                    page_key=pk,
                )
            self.assertTrue(res["ok"], msg=f"{pk} failed: {res}")
            self.assertEqual(res["draft_source"], "deterministic_fallback")
            self.assertEqual(mock_ai.call_count, 2)
            self.assertTrue(
                any(f"Stage 1 FALLBACK PASS ({pg_name}) — 0 credits wasted on AI stall!" in msg for _, msg in events),
                msg=f"Missing fallback event for {pk}: {events}",
            )

    def test_02_flow_adaptive_render_progress_detector_and_paid_mp4_rescue(self):
        for signal in ("48%", "Generating video...", "Rendering 72%", "Creating clip", "In progress", "Queued", "Generando"):
            ok, matched = block2_ai._detect_flow_render_progress([{"label": signal}])
            self.assertTrue(ok, msg=f"Signal '{signal}' should be detected")
            self.assertTrue(bool(matched))

        self.assertFalse(block2_ai._detect_flow_render_progress([{"label": "Start generation"}, {"label": "Settings trigger"}])[0])
        self.assertFalse(block2_ai._detect_flow_render_progress([{"resource_id": "com.android.systemui:id/battery", "label": "85%"}])[0])

        # Paid MP4 rescue ignores tiny/stale/pre-existing files and rescues fresh >100KB MP4
        now = time.time()
        pre_existing = self.dl_dir / "old_flow.mp4"
        pre_existing.write_bytes(b"A" * 200_000)
        os.utime(pre_existing, (now - 100, now - 100))

        tiny_file = self.dl_dir / "tiny_partial.mp4"
        tiny_file.write_bytes(b"B" * 25_000)

        stale_file = self.dl_dir / "stale_big.mp4"
        stale_file.write_bytes(b"C" * 300_000)
        os.utime(stale_file, (now - 1200, now - 1200))

        before_files = {str(pre_existing): pre_existing.stat().st_mtime}
        with mock.patch.object(node_platform, "downloads_dir", return_value=self.dl_dir):
            p0, sz0 = block2_ai.rescue_recent_flow_download(before_files)
            self.assertEqual((p0, sz0), ("", 0.0))

            fresh_paid = self.dl_dir / "flow_paid_rescue.mp4"
            fresh_paid.write_bytes(b"D" * 262_144)  # 0.25 MB
            p1, sz1 = block2_ai.rescue_recent_flow_download(before_files)
            self.assertEqual(p1, str(fresh_paid))
            self.assertEqual(sz1, 0.25)

        # Exercise _flow_generate_worker: hits active progress near 165s -> extends to 225s -> times out -> rescues fresh paid MP4
        fake_clock = {"t": 1000.0}

        def fake_time():
            return fake_clock["t"]

        def fake_sleep(secs: float):
            fake_clock["t"] += secs

        snap_calls = {"n": 0}

        def fake_snap(timeout: float = 10.0):
            snap_calls["n"] += 1
            if snap_calls["n"] == 1:
                return {"ok": True, "elements": [{"ref": "1", "label": "Settings trigger"}]}
            if snap_calls["n"] in (2, 3):
                return {"ok": True, "elements": [
                    {"ref": "2", "label": "Ingredient"},
                    {"ref": "3", "label": "Ingredient"},
                    {"ref": "4", "label": "Start generation"},
                    {"ref": "5", "role": "input", "resource_id": "prompt", "bounds": [0, 1100, 500, 1200]},
                ]}
            if snap_calls["n"] == 4:
                return {"ok": True, "elements": [{"ref": "4", "label": "Start generation"}]}
            if fake_clock["t"] >= 1210.0 and not (self.dl_dir / "late_paid_video.mp4").exists():
                (self.dl_dir / "late_paid_video.mp4").write_bytes(b"E" * 524_288)
            return {"ok": True, "elements": [{"ref": "9", "label": "Generating 78%"}]}

        block2_ai._set_flow_job(
            running=True, state="running", stage="Starting", started_at=1000.0,
            finished_at=0.0, file_path="", file_size_mb=0.0,
            rescued_paid_credit=False, adaptive_grace_used=False, error="",
        )
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(node_platform, "downloads_dir", return_value=self.dl_dir))
            stack.enter_context(mock.patch.object(node_platform, "IS_ANDROID", False))
            stack.enter_context(mock.patch.object(block2_ai, "open_flow_on_phone", return_value={"ok": True}))
            stack.enter_context(mock.patch.object(block2_ai, "_ensure_flow_editor_ready", return_value=("@1", {"elements": []})))
            stack.enter_context(mock.patch.object(block2_ai, "_ensure_flow_ingredients_attached", return_value=2))
            stack.enter_context(mock.patch.object(block2_ai, "_phone_snap", side_effect=fake_snap))
            stack.enter_context(mock.patch.object(block2_ai, "_phone_act", return_value={"ok": True}))
            stack.enter_context(mock.patch.object(block2_ai, "_record_flow_credit_debit"))
            stack.enter_context(mock.patch("block2_ai.time.time", side_effect=fake_time))
            stack.enter_context(mock.patch("block2_ai.time.sleep", side_effect=fake_sleep))
            block2_ai._flow_generate_worker("test prompt", None, ["jar.png", "sofia.png"], "sofia", "autopilot")

        job = block2_ai.get_flow_job()
        self.assertEqual(job["state"], "done")
        self.assertTrue(job["adaptive_grace_used"])
        self.assertTrue(job["rescued_paid_credit"])
        self.assertEqual(Path(job["file_path"]).name, "late_paid_video.mp4")
        self.assertEqual(job["file_size_mb"], 0.5)
        self.assertGreaterEqual(fake_clock["t"] - 1000.0, 225.0)

    def test_03_tournament_survives_take1_timeout_and_wins_with_take2_and_take3(self):
        ap_cfg_f = self.data_dir / "ap_cfg.json"
        ap_log_f = self.data_dir / "ap_log.json"
        block9_strategist.save_autopilot_config(
            {"enabled": True, "smart_ready_first": False, "takes_per_reel": 3, "max_credits_per_day": 0, "max_reels_per_day": 0},
            cfg_file=ap_cfg_f,
        )
        take2 = self.dl_dir / "flow_take_2.mp4"
        take3 = self.dl_dir / "flow_take_3.mp4"
        take2.write_bytes(b"2" * 200_000)
        take3.write_bytes(b"3" * 200_000)

        call_idx = {"n": 0}

        def fake_start(**kw):
            call_idx["n"] += 1
            return {"ok": True}

        def fake_get_job():
            if call_idx["n"] == 1:
                return {"running": False, "state": "error", "stage": "Failed", "error": "Timed out waiting for Flow video render"}
            if call_idx["n"] == 2:
                return {"running": False, "state": "done", "file_path": str(take2), "rescued_paid_credit": True}
            return {"running": False, "state": "done", "file_path": str(take3), "rescued_paid_credit": False}

        scores = {"flow_take_2.mp4": 82, "flow_take_3.mp4": 94}
        built_hooks: list[str] = []
        events: list[tuple[str, str]] = []

        with ExitStack() as stack:
            self._enter_autopilot_stack(stack, ap_cfg_f=ap_cfg_f, ap_log_f=ap_log_f, out_name="CARLOS_Auto_Win.mp4")
            stack.enter_context(mock.patch.object(block9_strategist, "generate_ai_growth_brief", return_value={
                "ok": True, "title": "Costco Switch", "arm_a_hook": "Oye compa, ¿sigues gastando cien dólares en Costco? Mira estas dos gomitas sin azúcar.",
                "arm_b_hook": "", "visual_prompt": "Handheld smartphone video chest-high eye-level",
                "bottleneck": "Volume", "isolated_variable": "Angle", "hypothesis": "Wins",
                "lint_a": {"ok": True, "word_count": 14},
            }))
            stack.enter_context(mock.patch.object(block2_ai, "start_flow_generate_job", side_effect=fake_start))
            stack.enter_context(mock.patch.object(block2_ai, "get_flow_job", side_effect=fake_get_job))
            stack.enter_context(mock.patch.object(block6_factory, "score_video_candidate_qa", side_effect=lambda vp, **kw: {"ok": True, "file": vp.name, "score": scores[vp.name], "passed": True, "reasons": []}))
            stack.enter_context(mock.patch.object(block6_factory, "start_build_reel_job", side_effect=lambda **kw: (built_hooks.append(kw["hook_path"]), {"ok": True, "started": True, "output_name": "CARLOS_Auto_Win.mp4"})[1]))
            res = block9_strategist.run_autopilot_cycle(
                on_event=lambda lvl, msg: events.append((lvl, msg)),
                force=True,
                dry_run=False,
                page_key="carlos",
            )

        self.assertTrue(res["ok"])
        self.assertEqual(res["winner_score"], 94)
        self.assertEqual(res["takes_attempted"], 3)
        self.assertEqual(res["takes_succeeded"], 2)
        self.assertEqual(res["takes_failed"], 1)
        self.assertEqual(res["credits_rescued"], 24)
        self.assertEqual(built_hooks[0], str(take3))
        self.assertTrue((self.discarded_dir / "flow_take_2.mp4").exists())
        self.assertTrue(any(lvl == "warn" and "Take 1/3 failed" in msg for lvl, msg in events))

        tlog = json.loads((self.data_dir / "block9_tournament_log.json").read_text(encoding="utf-8"))
        self.assertEqual(tlog[0]["takes_attempted"], 3)
        self.assertEqual(tlog[0]["takes_succeeded"], 2)
        self.assertEqual(tlog[0]["takes_failed"], 1)
        self.assertEqual(tlog[0]["credits_rescued"], 24)
        self.assertEqual(tlog[0]["winner_file"], "flow_take_3.mp4")

    def test_04_credit_floor_stop_loss_still_enforced(self):
        ap_cfg_f = self.data_dir / "ap_cfg.json"
        ap_log_f = self.data_dir / "ap_log.json"
        block9_strategist.save_autopilot_config(
            {"enabled": True, "smart_ready_first": False, "takes_per_reel": 3, "max_credits_per_day": 0, "max_reels_per_day": 0},
            cfg_file=ap_cfg_f,
        )

        # Case A: live_balance = 548, FLOW_HARD_FLOOR = 500 -> allows Take 1 (524) + Take 2 (500), stops before Take 3 (476 < 500)
        take_files = [self.dl_dir / f"floor_take_{i}.mp4" for i in (1, 2, 3)]
        for tf in take_files:
            tf.write_bytes(b"F" * 150_000)

        call_idx = {"n": 0}
        with ExitStack() as stack:
            self._enter_autopilot_stack(stack, ap_cfg_f=ap_cfg_f, ap_log_f=ap_log_f, live_balance=548, out_name="SOFIA_Floor.mp4")
            stack.enter_context(mock.patch.object(block9_strategist, "generate_ai_growth_brief", return_value={
                "ok": True, "title": "Floor Test", "arm_a_hook": "Oye amiga, mira estas dos gomitas sin azúcar en Amazon USA.",
                "arm_b_hook": "", "visual_prompt": "Handheld smartphone selfie chest-high eye-level",
                "bottleneck": "Volume", "isolated_variable": "Angle", "hypothesis": "Wins",
                "lint_a": {"ok": True, "word_count": 11},
            }))
            stack.enter_context(mock.patch.object(block2_ai, "start_flow_generate_job", side_effect=lambda **kw: (call_idx.__setitem__("n", call_idx["n"] + 1), {"ok": True})[1]))
            stack.enter_context(mock.patch.object(block2_ai, "get_flow_job", side_effect=lambda: {"running": False, "state": "done", "file_path": str(take_files[call_idx["n"] - 1])}))
            stack.enter_context(mock.patch.object(block6_factory, "score_video_candidate_qa", return_value={"ok": True, "file": "floor.mp4", "score": 88, "passed": True, "reasons": []}))
            stack.enter_context(mock.patch.object(block6_factory, "start_build_reel_job", return_value={"ok": True, "started": True, "output_name": "SOFIA_Floor.mp4"}))
            res = block9_strategist.run_autopilot_cycle(force=True, dry_run=False, page_key="sofia")

        self.assertTrue(res["ok"])
        self.assertEqual(res["takes_attempted"], 2)
        self.assertEqual(res["credits_used"], 48)
        self.assertGreaterEqual(548 - res["credits_used"], block9_strategist.FLOW_HARD_FLOOR)

        # Case B: live_balance = 510 -> below floor after 24 cr -> skipped with 0 credits spent
        with ExitStack() as stack:
            self._enter_autopilot_stack(stack, ap_cfg_f=ap_cfg_f, ap_log_f=ap_log_f, live_balance=510)
            mock_flow = stack.enter_context(mock.patch.object(block2_ai, "start_flow_generate_job"))
            res_low = block9_strategist.run_autopilot_cycle(force=True, dry_run=False, page_key="sofia")

        self.assertTrue(res_low["ok"])
        self.assertTrue(res_low.get("skipped"))
        self.assertIn("floor", res_low.get("reason", "").lower())
        mock_flow.assert_not_called()


if __name__ == "__main__":
    unittest.main()
