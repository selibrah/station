import datetime
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parents[1]
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

_TMP_ROOT = tempfile.TemporaryDirectory(prefix="roi_test_env_")
os.environ.setdefault("NODE_CONTROL_DATA_DIR", _TMP_ROOT.name)

import block2_ai  # noqa: E402
import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import block8_insights  # noqa: E402
import block9_strategist  # noqa: E402
import buyer_memory  # noqa: E402
import pages_registry  # noqa: E402
import server  # noqa: E402


class TestROIEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.rootation_dir = self.root / "rootation"
        self.ready_dir = self.rootation_dir / "ready_to_post"
        self.archive_dir = self.rootation_dir / "archive_reels"
        self.discarded_dir = self.rootation_dir / "discarded_takes"
        self.gen_dir = self.rootation_dir / "generated"
        self.dl_dir = self.root / "downloads"
        self.assets_dir = self.rootation_dir / "assets"
        for d in (self.data_dir, self.ready_dir, self.gen_dir, self.dl_dir, self.assets_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "state.db"
        self.sched_file = self.data_dir / "block7_schedule.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_appledouble_filter_status_badges_and_archive(self):
        (self.ready_dir / "._SOFIA_Reel_ghost.mp4").write_bytes(b"junk")
        (self.ready_dir / ".hidden.mp4").write_bytes(b"junk")
        (self.ready_dir / "SOFIA_Reel_live.mp4").write_bytes(b"live")
        (self.ready_dir / "CARLOS_Reel_sched.mp4").write_bytes(b"sched")
        (self.ready_dir / "LUPITA_Reel_ready.mp4").write_bytes(b"ready")
        (self.gen_dir / "._bad_gen.mp4").write_bytes(b"junk")
        (self.gen_dir / "SOFIA_gen_01.mp4").write_bytes(b"ok")
        (self.assets_dir / "._IMG_01.MOV").write_bytes(b"junk")
        (self.assets_dir / "IMG_01.MOV").write_bytes(b"ok")

        def fake_probe(p: Path):
            return {
                "ok": True,
                "name": p.name,
                "path": str(p),
                "size_mb": 2.4,
                "mtime": 1000.0,
                "mtime_human": "12-06 10:00",
                "width": 1080,
                "height": 1920,
                "duration_sec": 12.0,
                "fps": 30.0,
                "has_audio": True,
                "is_9_16": True,
            }

        conn = block7_publisher.init_publish_db(self.db_path)
        conn.execute(
            "INSERT INTO published_reels (ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (time.time(), "1538603465993151", "Sofía Bienestar", "SOFIA_Reel_live.mp4", "Cap #ad", "publish_now", 1, 1),
        )
        conn.commit()
        conn.close()

        block7_publisher.save_schedule(
            [{
                "id": "pub_1",
                "filename": "CARLOS_Reel_sched.mp4",
                "page_key": "carlos",
                "status": "scheduled",
                "scheduled_ts": time.time() + 3600,
                "scheduled_human": "12-07 17:00 UTC",
            }],
            sched_file=self.sched_file,
        )

        with mock.patch.object(block6_factory, "READY_DIR", self.ready_dir), \
             mock.patch.object(block6_factory, "ARCHIVE_DIR", self.archive_dir), \
             mock.patch.object(block6_factory, "GENERATED_DIR", self.gen_dir), \
             mock.patch.object(block6_factory, "DOWNLOADS_DIR", self.dl_dir), \
             mock.patch.object(block6_factory, "ASSETS_DIR", self.assets_dir), \
             mock.patch.object(block6_factory, "DATA_DIR", self.data_dir), \
             mock.patch.object(block6_factory, "probe_media", side_effect=fake_probe), \
             mock.patch.object(block7_publisher, "SCHEDULE_FILE", self.sched_file), \
             mock.patch.object(block3_closer, "STATE_DB", self.db_path):
            self.assertIsNone(block6_factory.resolve_safe_media_path("._SOFIA_Reel_ghost.mp4", "ready"))
            self.assertIsNone(block6_factory.resolve_safe_media_path(".hidden.mp4", "ready"))

            srcs = block6_factory.list_source_clips()
            self.assertEqual([h["name"] for h in srcs["hooks"]], ["SOFIA_gen_01.mp4"])
            self.assertEqual([b["name"] for b in srcs["broll"]], ["IMG_01.MOV"])

            reels = block6_factory.list_ready_reels()
            by_name = {r["name"]: r for r in reels}
            self.assertNotIn("._SOFIA_Reel_ghost.mp4", by_name)
            self.assertNotIn(".hidden.mp4", by_name)
            self.assertEqual(by_name["SOFIA_Reel_live.mp4"]["status_badge"], "LIVE")
            self.assertEqual(by_name["SOFIA_Reel_live.mp4"]["page_key"], "sofia")
            self.assertEqual(by_name["CARLOS_Reel_sched.mp4"]["status_badge"], "SCHEDULED")
            self.assertEqual(by_name["CARLOS_Reel_sched.mp4"]["scheduled_for"], "12-07 17:00 UTC")
            self.assertEqual(by_name["CARLOS_Reel_sched.mp4"]["page_key"], "carlos")
            self.assertEqual(by_name["LUPITA_Reel_ready.mp4"]["status_badge"], "READY")
            self.assertEqual(by_name["LUPITA_Reel_ready.mp4"]["page_key"], "lupita")

            arch = block6_factory.archive_ready_reel("LUPITA_Reel_ready.mp4", reason="Duplicate take")
            self.assertTrue(arch["ok"])
            self.assertFalse((self.ready_dir / "LUPITA_Reel_ready.mp4").exists())
            self.assertTrue((self.archive_dir / "LUPITA_Reel_ready.mp4").exists())
            log_data = json.loads((self.data_dir / "block6_archive_log.json").read_text(encoding="utf-8"))
            self.assertEqual(log_data[0]["reason"], "Duplicate take")

    def test_score_video_candidate_qa_pass_and_fail(self):
        good_mp4 = self.gen_dir / "take_good.mp4"
        bad_mp4 = self.gen_dir / "take_bad.mp4"
        good_mp4.write_bytes(b"0" * (450 * 1024))
        bad_mp4.write_bytes(b"bad")

        def probe_switch(p: Path):
            if p.name == "take_good.mp4":
                return {
                    "ok": True, "name": p.name, "path": str(p), "size_mb": 1.8,
                    "width": 1080, "height": 1920, "duration_sec": 11.5, "has_audio": True, "is_9_16": True,
                }
            return {
                "ok": True, "name": p.name, "path": str(p), "size_mb": 0.1,
                "width": 1920, "height": 1080, "duration_sec": 3.0, "has_audio": False, "is_9_16": False,
            }

        with mock.patch.object(block6_factory, "FFMPEG", ""), \
             mock.patch.object(block6_factory, "probe_media", side_effect=probe_switch):
            res_ok = block6_factory.score_video_candidate_qa(
                good_mp4, page_key="sofia", hook_text="Dos gomitas sin azúcar con tu cena en Amazon EE. UU.", use_ai=False
            )
            self.assertTrue(res_ok["passed"])
            self.assertGreaterEqual(res_ok["score"], 80)

            res_bad = block6_factory.score_video_candidate_qa(
                bad_mp4, page_key="sofia", hook_text="Esto cura la diabetes rapido", use_ai=False
            )
            self.assertFalse(res_bad["passed"])
            self.assertLess(res_bad["score"], 65)

    def test_uncapped_roi_credits_and_floor_guard(self):
        cfg = block9_strategist.save_autopilot_config(
            {
                "enabled": True,
                "max_reels_per_day": 0,
                "max_credits_per_day": 0,
                "takes_per_reel": 3,
                "night_factory_enabled": True,
                "smart_ready_first": True,
            },
            cfg_file=self.data_dir / "ap.json",
        )
        self.assertEqual(cfg["max_reels_per_day"], 0)
        self.assertEqual(cfg["max_credits_per_day"], 0)
        self.assertEqual(cfg["takes_per_reel"], 3)

        # Even at 480 credits used today, uncapped (0) + balance 20000 > 500 floor passes!
        ok_uncapped, _ = block9_strategist.can_run_autopilot_now(
            cfg,
            {"reels_24h": 1, "credits_24h": 480, "by_page": {"sofia": {"reels_24h": 1, "credits_24h": 480}}},
            {"live_balance": 20000, "hard_floor_balance": 0},
            page_key="sofia",
            page_effective_cap=4,
        )
        self.assertTrue(ok_uncapped)

        # Emergency 500 cr floor guard triggers when balance - 24 < 500
        ok_floor, reason_floor = block9_strategist.can_run_autopilot_now(
            cfg,
            {"reels_24h": 0, "credits_24h": 0, "by_page": {}},
            {"live_balance": 510, "hard_floor_balance": 100},
            page_key="sofia",
            page_effective_cap=4,
        )
        self.assertFalse(ok_floor)
        self.assertIn("floor", reason_floor.lower())

        # Per-page cap check blocks when page reached its daily cap
        ok_pg, reason_pg = block9_strategist.can_run_autopilot_now(
            cfg,
            {"reels_24h": 2, "credits_24h": 72, "by_page": {"lupita": {"reels_24h": 2, "credits_24h": 72}}},
            {"live_balance": 5000, "hard_floor_balance": 500},
            page_key="lupita",
            page_effective_cap=2,
        )
        self.assertFalse(ok_pg)
        self.assertIn("lupita", reason_pg.lower())

    def test_next_autopilot_page_never_starves_zero_scheduled(self):
        pages = [
            {"page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": "1538603465993151", "enabled": True, "daily_reel_cap": 4},
            {"page_key": "carlos", "page_name": "Carlos Rutina Real", "asset_id": "1503088536215663", "enabled": True, "daily_reel_cap": 3},
            {"page_key": "lupita", "page_name": "Doña Lupita Sin Filtro", "asset_id": "1503088536299999", "enabled": True, "daily_reel_cap": 2},
        ]
        # Suppose Sofia already has 2 scheduled (gap=2), Carlos has 0 scheduled (gap=3), Lupita has 0 scheduled (gap=2)
        with mock.patch.object(pages_registry, "get_active_pages", return_value=pages), \
             mock.patch.object(block9_strategist, "_count_page_published_24h", return_value={}), \
             mock.patch.object(block9_strategist, "_count_page_scheduled_next_24h", return_value={"sofia": 2, "carlos": 0, "lupita": 0}), \
             mock.patch.object(block9_strategist, "_get_effective_page_limits", side_effect=lambda pk: {"daily_reel_cap": 4 if pk == "sofia" else (3 if pk == "carlos" else 2)}):
            picked = block9_strategist._next_autopilot_page()
            self.assertEqual(picked["page_key"], "carlos")

        # Tie on gap=2 between sofia (1 scheduled) and lupita (0 scheduled) -> lupita wins tie!
        with mock.patch.object(pages_registry, "get_active_pages", return_value=pages), \
             mock.patch.object(block9_strategist, "_count_page_published_24h", return_value={}), \
             mock.patch.object(block9_strategist, "_count_page_scheduled_next_24h", return_value={"sofia": 2, "carlos": 3, "lupita": 0}), \
             mock.patch.object(block9_strategist, "_get_effective_page_limits", side_effect=lambda pk: {"daily_reel_cap": 4 if pk == "sofia" else (3 if pk == "carlos" else 2)}):
            picked2 = block9_strategist._next_autopilot_page()
            self.assertEqual(picked2["page_key"], "lupita")

    def test_smart_ready_first_zero_credits(self):
        ready_mp4 = self.ready_dir / "CARLOS_Reel_existing.mp4"
        ready_mp4.write_bytes(b"ready_reel")
        slot = {"ts": time.time() + 7200, "iso": "2026-12-07T17:00:00Z", "label": "Mon Dec 07 · 12:00 PM EST (Lunch Prime)", "page_key": "carlos"}
        ap_cfg_f = self.data_dir / "ap.json"
        ap_log_f = self.data_dir / "ap_log.json"
        block9_strategist.save_autopilot_config({"enabled": True, "smart_ready_first": True}, cfg_file=ap_cfg_f)

        ready_item = {
            "name": "CARLOS_Reel_existing.mp4",
            "page_key": "carlos",
            "status_badge": "READY",
            "qa": {"passed": True, "label": "Sentinel PASS"},
        }
        with mock.patch.object(block9_strategist, "AUTOPILOT_CFG_FILE", ap_cfg_f), \
             mock.patch.object(block9_strategist, "AUTOPILOT_LOG_FILE", ap_log_f), \
             mock.patch.object(block9_strategist, "DATA_DIR", self.data_dir), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(block3_closer, "get_auto_status", return_value={"running_sweep": False}), \
             mock.patch.object(block4_comments, "get_auto_status", return_value={"running_sweep": False}), \
             mock.patch.object(block2_ai, "inspect_flow_ledger", return_value={"live_balance": 10000, "hard_floor_balance": 500}), \
             mock.patch.object(block2_ai, "start_flow_generate_job") as mock_flow, \
             mock.patch.object(block6_factory, "list_ready_reels", return_value=[ready_item]), \
             mock.patch.object(block7_publisher, "load_schedule", return_value=[]), \
             mock.patch.object(block9_strategist, "_get_published_filenames", return_value=set()), \
             mock.patch.object(block9_strategist, "_next_slot_for_page", return_value=slot), \
             mock.patch.object(block7_publisher, "draft_reel_caption_ai", return_value={"ok": True, "lint_ok": True, "caption": "Dos gomitas sin azúcar. Enlace en mi bio #ad"}), \
             mock.patch.object(block7_publisher, "enqueue_scheduled_reel", return_value={"ok": True, "item": {"filename": "CARLOS_Reel_existing.mp4"}}) as mock_enq:
            res = block9_strategist.run_autopilot_cycle(force=True, dry_run=False, page_key="carlos")
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "smart_ready_first")
            self.assertEqual(res["credits_used"], 0)
            mock_flow.assert_not_called()
            mock_enq.assert_called_once()

    def test_best_of_3_tournament_picks_winner_and_discards_losers(self):
        ap_cfg_f = self.data_dir / "ap.json"
        ap_log_f = self.data_dir / "ap_log.json"
        block9_strategist.save_autopilot_config(
            {"enabled": True, "smart_ready_first": False, "takes_per_reel": 3, "max_credits_per_day": 0, "max_reels_per_day": 0},
            cfg_file=ap_cfg_f,
        )
        take_files = [self.gen_dir / f"flow_take_{i}.mp4" for i in (1, 2, 3)]
        for tf in take_files:
            tf.write_bytes(b"mp4")

        call_idx = {"n": 0}
        visuals_seen: list[str] = []

        def fake_flow_start(spoken_line, visual_prompt, role="hook", on_event=None, page_key=""):
            visuals_seen.append(visual_prompt)
            call_idx["n"] += 1
            return {"ok": True}

        def fake_flow_job():
            p = take_files[call_idx["n"] - 1]
            return {"running": False, "state": "done", "file_path": str(p)}

        scores_by_name = {"flow_take_1.mp4": 71, "flow_take_2.mp4": 93, "flow_take_3.mp4": 78}

        def fake_qa(vp: Path, **kw):
            sc = scores_by_name[vp.name]
            return {"ok": True, "file": vp.name, "score": sc, "passed": True, "reasons": [f"score={sc}"]}

        slot = {"ts": time.time() + 7200, "iso": "2026-12-07T17:00:00Z", "label": "Mon Dec 07 · 12:00 PM EST"}
        built_hook_seen: list[str] = []

        def fake_build_reel(**kw):
            built_hook_seen.append(kw["hook_path"])
            return {"ok": True, "started": True, "output_name": "SOFIA_Auto_Tourney.mp4"}

        with mock.patch.object(block9_strategist, "AUTOPILOT_CFG_FILE", ap_cfg_f), \
             mock.patch.object(block9_strategist, "AUTOPILOT_LOG_FILE", ap_log_f), \
             mock.patch.object(block9_strategist, "DATA_DIR", self.data_dir), \
             mock.patch.object(block9_strategist, "CUSTOM_EXPS_FILE", self.data_dir / "exps.json"), \
             mock.patch.object(block6_factory, "DISCARDED_TAKES_DIR", self.discarded_dir), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(block3_closer, "get_auto_status", return_value={"running_sweep": False}), \
             mock.patch.object(block4_comments, "get_auto_status", return_value={"running_sweep": False}), \
             mock.patch.object(block2_ai, "inspect_flow_ledger", return_value={"live_balance": 20000, "hard_floor_balance": 500}), \
             mock.patch.object(block9_strategist, "generate_ai_growth_brief", return_value={
                 "ok": True, "title": "Costco Switch", "arm_a_hook": "Oye amiga, mira estas dos gomitas sin azúcar en Amazon USA.",
                 "arm_b_hook": "", "visual_prompt": "Handheld kitchen selfie holding burgundy Rootation jar",
                 "bottleneck": "Volume", "isolated_variable": "Angle", "hypothesis": "Wins 3s hold",
                 "lint_a": {"ok": True, "word_count": 11},
             }), \
             mock.patch.object(block6_factory, "list_source_clips", return_value={"hooks": [], "broll": []}), \
             mock.patch.object(block9_strategist, "_next_slot_for_page", return_value=slot), \
             mock.patch.object(block2_ai, "start_flow_generate_job", side_effect=fake_flow_start), \
             mock.patch.object(block2_ai, "get_flow_job", side_effect=fake_flow_job), \
             mock.patch("block9_strategist.time.sleep", return_value=None), \
             mock.patch.object(block6_factory, "score_video_candidate_qa", side_effect=fake_qa), \
             mock.patch.object(block6_factory, "start_build_reel_job", side_effect=fake_build_reel), \
             mock.patch.object(block6_factory, "collect_block6_status", return_value={
                 "build_job": {"running": False, "state": "done", "output_file": "SOFIA_Auto_Tourney.mp4", "qa": {"passed": True}}
             }), \
             mock.patch.object(block7_publisher, "draft_reel_caption_ai", return_value={"ok": True, "lint_ok": True, "caption": "Enlace en mi bio #ad"}), \
             mock.patch.object(block7_publisher, "enqueue_scheduled_reel", return_value={"ok": True, "item": {"filename": "SOFIA_Auto_Tourney.mp4"}}):
            res = block9_strategist.run_autopilot_cycle(force=True, dry_run=False, page_key="sofia")
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "tournament")
            self.assertEqual(res["winner_score"], 93)
            self.assertEqual(res["takes_count"], 3)
            self.assertEqual(res["credits_used"], 72)
            self.assertEqual(len(visuals_seen), 3)
            self.assertNotEqual(visuals_seen[0], visuals_seen[1])
            self.assertEqual(built_hook_seen[0], str(take_files[1]))
            self.assertTrue((self.discarded_dir / "flow_take_1.mp4").exists())
            self.assertTrue((self.discarded_dir / "flow_take_3.mp4").exists())
            self.assertFalse((self.discarded_dir / "flow_take_2.mp4").exists())
            tlog = json.loads((self.data_dir / "block9_tournament_log.json").read_text(encoding="utf-8"))
            self.assertEqual(tlog[0]["winner_file"], "flow_take_2.mp4")

    def test_night_factory_window_and_cadence(self):
        self.assertEqual(block9_strategist.NIGHT_FACTORY_POLL_SEC, 900)
        # 03:30 EST = 08:30 UTC -> inside 01:00..07:00 America/New_York
        est_330am = datetime.datetime(2026, 12, 6, 8, 30, tzinfo=datetime.timezone.utc).timestamp()
        # 14:30 EST = 19:30 UTC -> outside sleep window
        est_230pm = datetime.datetime(2026, 12, 6, 19, 30, tzinfo=datetime.timezone.utc).timestamp()
        self.assertTrue(block9_strategist.is_night_factory_active({"night_factory_enabled": True}, now_ts=est_330am))
        self.assertFalse(block9_strategist.is_night_factory_active({"night_factory_enabled": True}, now_ts=est_230pm))
        self.assertFalse(block9_strategist.is_night_factory_active({"night_factory_enabled": False}, now_ts=est_330am))

    def test_mine_live_objections_and_build_winner_clones(self):
        conn = buyer_memory.init_memory_db(self.db_path)
        now = time.time()
        conn.execute(
            "INSERT INTO buyer_messages (buyer_key, direction, body, ts) VALUES (?, ?, ?, ?)",
            ("b1", "in", "Cuánto cuesta en Costco y tienen envío en Amazon EE. UU.?", now),
        )
        conn.execute(
            "INSERT INTO buyer_messages (buyer_key, direction, body, ts) VALUES (?, ?, ?, ?)",
            ("b2", "in", "Cuántas gomitas se toman en la cena y tienen azúcar?", now),
        )
        conn.commit()
        conn.close()

        with mock.patch.object(block9_strategist, "DATA_DIR", self.data_dir), \
             mock.patch.object(block4_comments, "_COMMENTS_CACHE", {"comments": [{"text": "Tiene azúcar o stevia? Cuánto cuesta?"}]}):
            mined = block9_strategist.mine_live_objections(db_path=self.db_path, limit=8)
            self.assertTrue(mined["ok"])
            self.assertGreaterEqual(mined["total_scanned"], 3)
            codes = {c["code"]: c["count"] for c in mined["clusters"]}
            self.assertGreaterEqual(codes["precio_costco"], 2)
            self.assertGreaterEqual(codes["azucar_ingredientes"], 2)
            self.assertGreaterEqual(codes["amazon_envio"], 1)
            self.assertTrue((self.data_dir / "block9_live_objections.json").exists())

            # Verify generate_ai_growth_brief injects top objections into Pocket AI prompt
            seen_prompts: list[str] = []

            class FakeResp:
                def __init__(self, body: dict):
                    self._b = json.dumps(body).encode("utf-8")
                def read(self):
                    return self._b
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            def fake_urlopen(req, timeout=45.0):
                payload = json.loads(req.data.decode("utf-8"))
                seen_prompts.append(payload["prompt"])
                return FakeResp({
                    "ok": True,
                    "text": (
                        "TITLE: Respuesta Real Costco\n"
                        "HYPOTHESIS: Answering live price objection lifts clicks.\n"
                        "VARIABLE: Price transparency\n"
                        "ARM_A: Amiga, en Amazon EE. UU. estas dos gomitas sin azúcar cuestan menos de cuarenta.\n"
                        "ARM_B: En Costco pagas cien dólares por botes, aquí son dos gomitas sin azúcar.\n"
                        "VISUAL: Handheld smartphone selfie in US kitchen, 48yo woman holding burgundy Rootation jar chest-high."
                    ),
                })

            with mock.patch.object(block8_insights, "collect_block8_status", return_value={"funnel": {"views": 10000, "hold_3s_pct": 38.0, "us_pct": 82.0, "atc": 10, "orders": 3, "sales_usd": 100.0}}), \
                 mock.patch.object(block9_strategist, "load_strategy_state", return_value={"genes": {"winning": [], "blacklisted": []}, "experiments": [], "counts": {}}), \
                 mock.patch.object(buyer_memory, "build_clientele_dna", return_value={"top_objections": []}), \
                 mock.patch.object(buyer_memory, "STATE_DB", self.db_path), \
                 mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                br = block9_strategist.generate_ai_growth_brief(page_key="sofia", brief_file=self.data_dir / "brief.json")
                self.assertTrue(br["ok"])
                self.assertTrue(seen_prompts)
                self.assertIn("TOP 3 LIVE BUYER OBJECTIONS TO ANSWER", seen_prompts[0])

            # Winner Cloner offline deterministic fallback
            with mock.patch.object(block8_insights, "collect_block8_status", return_value={
                "top_reels": [{"caption": "Costco 4 en 1", "hold_3s_pct": 42.1, "engagement_rate_pct": 1.8}],
            }), \
                 mock.patch.object(block9_strategist, "load_strategy_state", return_value={
                     "genes": {"winning": [{"gene_key": "opener", "gene_value": "costco_4in1"}], "blacklisted": []},
                     "experiments": [],
                     "counts": {},
                 }), \
                 mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
                clones = block9_strategist.build_winner_clones(page_key="carlos", count=3)
                self.assertTrue(clones["ok"])
                self.assertEqual(clones["count"], 3)
                self.assertEqual(len(clones["clones"]), 3)
                self.assertTrue(all(c["lint"]["ok"] for c in clones["clones"]))
                self.assertTrue((self.data_dir / "block9_winner_clones.json").exists())

            st9 = block9_strategist.collect_block9_status()
            self.assertIn("tournament_log", st9)
            self.assertIn("live_objections", st9)
            self.assertIn("winner_clones", st9)
            self.assertIn("night_factory_active", st9)

    def test_server_version_and_routes_present(self):
        self.assertTrue(server.APP_VERSION.startswith(("2.", "3.")))
        src = (NODE_CONTROL_DIR / "server.py").read_text(encoding="utf-8")
        for route in (
            "/api/v1/block6/archive-reel",
            "/api/v1/block9/mine-objections",
            "/api/v1/block9/clone-winners",
        ):
            self.assertIn(route, src)


if __name__ == "__main__":
    unittest.main()
