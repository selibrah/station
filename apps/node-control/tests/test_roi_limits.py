import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import block9_strategist  # noqa: E402
import block10_safety  # noqa: E402
import block13_profiles  # noqa: E402
import pages_registry  # noqa: E402


class TestRoiLimitsPhase1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_pages_registry_migration_and_update_clamps(self):
        pf = self.tmp_dir / "pages_registry.json"
        # Legacy pre-v2.8 saved pages with Lupita enabled & custom asset_id
        legacy = [
            {
                "page_key": "sofia",
                "page_name": "Sofía Bienestar",
                "asset_id": "1538603465993151",
                "enabled": True,
                "daily_reel_cap": 2,
            },
            {
                "page_key": "carlos",
                "page_name": "Carlos Rutina Real",
                "asset_id": "1503088536215663",
                "enabled": True,
                "daily_reel_cap": 1,
            },
            {
                "page_key": "lupita",
                "page_name": "Doña Lupita Sin Filtro",
                "asset_id": "1538148346050856",
                "enabled": True,
                "daily_reel_cap": 2,
            },
        ]
        pf.write_text(json.dumps(legacy), encoding="utf-8")

        migrated = pages_registry.load_pages(pf)
        by_k = {p["page_key"]: p for p in migrated}
        self.assertEqual(by_k["sofia"]["daily_reel_cap"], 4)
        self.assertEqual(by_k["sofia"]["dm_hr_cap"], 14)
        self.assertEqual(by_k["sofia"]["c2dm_hr_cap"], 7)
        self.assertEqual(by_k["sofia"]["public_hr_cap"], 18)
        self.assertTrue(by_k["sofia"]["limits_v28_migrated"])
        self.assertEqual(by_k["carlos"]["daily_reel_cap"], 3)
        self.assertEqual(by_k["lupita"]["asset_id"], "1538148346050856")
        self.assertTrue(by_k["lupita"]["enabled"])
        self.assertTrue(by_k["lupita"]["auto_ramp_enabled"])

        # After migration, explicit update_page overrides are preserved and clamped
        upd = pages_registry.update_page(
            "sofia",
            {
                "daily_reel_cap": 9,
                "daily_credit_cap": 9999,
                "takes_per_reel": 8,
                "dm_hr_cap": 99,
                "c2dm_day_cap": 2,
                "public_day_cap": 999,
            },
            pages_file=pf,
        )
        self.assertTrue(upd["ok"])
        self.assertEqual(upd["page"]["daily_reel_cap"], 6)
        self.assertEqual(upd["page"]["daily_credit_cap"], 5000)
        self.assertEqual(upd["page"]["takes_per_reel"], 4)
        self.assertEqual(upd["page"]["dm_hr_cap"], 25)
        self.assertEqual(upd["page"]["c2dm_day_cap"], 5)
        self.assertEqual(upd["page"]["public_day_cap"], 250)

        reloaded = {p["page_key"]: p for p in pages_registry.load_pages(pf)}
        self.assertEqual(reloaded["sofia"]["daily_reel_cap"], 6)

    def test_auto_ramp_tiers_age_and_views(self):
        pf = self.tmp_dir / "ramp_pages.json"
        pages_registry.load_pages(pf)
        start = 1796515200.0  # lupita warmup_started_at

        # Tier 1: Warmup D1-4 (day 2, <5k views)
        t1 = pages_registry.get_effective_page_limits(
            "lupita", views_total=1200, now_ts=start + 2 * 86400, pages_file=pf
        )
        self.assertEqual(t1["ramp_stage"], "warmup")
        self.assertEqual(t1["ramp_label"], "Warmup D1-4")
        self.assertEqual(t1["daily_reel_cap"], 2)
        self.assertEqual((t1["dm_hr_cap"], t1["dm_day_cap"]), (6, 35))
        self.assertEqual((t1["c2dm_hr_cap"], t1["c2dm_day_cap"]), (3, 20))
        self.assertEqual((t1["public_hr_cap"], t1["public_day_cap"]), (8, 45))
        self.assertEqual(len(t1["prime_slots_utc"]), 2)

        # Tier 2: Growth D5-10 via age (day 6, <5k views)
        t2_age = pages_registry.get_effective_page_limits(
            "lupita", views_total=900, now_ts=start + 6 * 86400, pages_file=pf
        )
        self.assertEqual(t2_age["ramp_stage"], "growth")
        self.assertEqual(t2_age["ramp_label"], "Growth D5-10")
        self.assertEqual(t2_age["daily_reel_cap"], 3)
        self.assertEqual((t2_age["dm_hr_cap"], t2_age["dm_day_cap"]), (10, 70))
        self.assertEqual(len(t2_age["prime_slots_utc"]), 3)

        # Tier 2: Growth D5-10 via views (day 1, 8000 views)
        t2_views = pages_registry.get_effective_page_limits(
            "lupita", views_total=8000, now_ts=start + 1 * 86400, pages_file=pf
        )
        self.assertEqual(t2_views["ramp_stage"], "growth")
        self.assertEqual(t2_views["daily_reel_cap"], 3)

        # Tier 3: Full Scale D11+ via age (day 12) and via views (30k on day 2)
        t3_age = pages_registry.get_effective_page_limits(
            "lupita", views_total=100, now_ts=start + 12 * 86400, pages_file=pf
        )
        t3_views = pages_registry.get_effective_page_limits(
            "lupita", views_total=30000, now_ts=start + 2 * 86400, pages_file=pf
        )
        for t3 in (t3_age, t3_views):
            self.assertEqual(t3["ramp_stage"], "full")
            self.assertEqual(t3["ramp_label"], "Full Scale")
            self.assertEqual(t3["daily_reel_cap"], 4)
            self.assertEqual((t3["dm_hr_cap"], t3["dm_day_cap"]), (12, 90))
            self.assertEqual((t3["c2dm_hr_cap"], t3["c2dm_day_cap"]), (6, 50))
            self.assertEqual((t3["public_hr_cap"], t3["public_day_cap"]), (12, 80))
            self.assertEqual(len(t3["prime_slots_utc"]), 4)

        # Mature account (Sofia) skips Auto-Ramp
        sof = pages_registry.get_effective_page_limits("sofia", pages_file=pf)
        self.assertEqual(sof["ramp_stage"], "steady")
        self.assertEqual(sof["ramp_label"], "Mature")
        self.assertEqual(sof["daily_reel_cap"], 4)

    def test_block3_and_block4_per_page_and_shared_sim_guardrails(self):
        pf = self.tmp_dir / "sim_pages.json"
        pages_registry.load_pages(pf)
        pages_registry.update_page("lupita", {"asset_id": "1538148346050856"}, pages_file=pf)
        _pgs = pages_registry.load_pages(pf)
        for _p in _pgs:
            if _p.get("page_key") == "lupita":
                _p["warmup_started_at"] = time.time()
        pages_registry.save_pages(_pgs, pf)

        db_p = self.tmp_dir / "sim_rates.db"
        conn = block3_closer.init_db(db_p)
        now = time.time()
        # 12 DMs on Sofia + 10 DMs on Carlos = 22 fleet DMs/hr (shared-SIM ceiling)
        for i in range(12):
            conn.execute(
                "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                (now - i * 30, "direct_dm", "1538603465993151", f"SofBuyer{i}", "hola"),
            )
        for i in range(10):
            conn.execute(
                "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                (now - i * 30, "direct_dm", "1503088536215663", f"CarBuyer{i}", "hola"),
            )
        # 7 C2DM on Sofia (hits Sofia 7/hr cap), 5 on Carlos -> 12 fleet C2DM/hr (hits SIM ceiling)
        for i in range(7):
            conn.execute(
                "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                (now - i * 20, "c2dm", "1538603465993151", f"C2Sof{i}", "hola"),
            )
        for i in range(5):
            conn.execute(
                "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                (now - i * 20, "c2dm", "1503088536215663", f"C2Car{i}", "hola"),
            )
        conn.commit()
        conn.close()

        with mock.patch.object(pages_registry, "PAGES_FILE", pf):
            sof_dm = block3_closer.get_rate_limits("direct_dm", db_path=db_p, asset_id="1538603465993151")
            lup_dm = block3_closer.get_rate_limits("direct_dm", db_path=db_p, asset_id="1538148346050856")
            self.assertEqual(sof_dm["max_hr"], 14)
            self.assertEqual(sof_dm["fleet_hr_count"], 22)
            self.assertEqual(sof_dm["fleet_max_hr"], 22)
            self.assertFalse(sof_dm["allowed"])
            # Lupita has 0/6 DMs herself, yet MUST be blocked by shared-SIM 22/hr ceiling!
            self.assertEqual(lup_dm["hr_count"], 0)
            self.assertFalse(lup_dm["allowed"])
            self.assertIn("Shared-SIM", lup_dm["reason"])

            sof_cm = block4_comments.get_comment_rates(db_path=db_p, asset_id="1538603465993151")
            lup_cm = block4_comments.get_comment_rates(db_path=db_p, asset_id="1538148346050856")
            self.assertEqual(sof_cm["c2dm"]["max_hr"], 7)
            self.assertFalse(sof_cm["c2dm"]["allowed"])
            # Lupita has 0 C2DMs, yet shared-SIM 12/hr C2DM ceiling blocks her!
            self.assertEqual(lup_cm["c2dm"]["hr_count"], 0)
            self.assertFalse(lup_cm["c2dm"]["allowed"])
            self.assertTrue(lup_cm["public_comment"]["allowed"])

    def test_staggered_prime_slot_and_anti_duplicate_guard(self):
        pf = self.tmp_dir / "sched_pages.json"
        pages_registry.load_pages(pf)
        pages_registry.update_page("lupita", {"asset_id": "1538148346050856"}, pages_file=pf)
        _pgs = pages_registry.load_pages(pf)
        for _p in _pgs:
            if _p.get("page_key") == "lupita":
                _p["warmup_started_at"] = time.time()
        pages_registry.save_pages(_pgs, pf)

        now_ts = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc).timestamp()
        with mock.patch.object(pages_registry, "PAGES_FILE", pf):
            # Sofia first slot: 14:00 UTC
            s1 = block7_publisher.next_staggered_prime_slot_for_page("sofia", existing_schedule=[], now_ts=now_ts)
            self.assertIsNotNone(s1)
            self.assertEqual(datetime.fromtimestamp(s1["ts"], tz=timezone.utc).hour, 14)

            # Collision within <30m (existing item at 14:50 UTC on Carlos) forces +30m stagger on 15:00 -> 15:30 UTC
            sched = [
                {"page_key": "sofia", "status": "scheduled", "scheduled_ts": s1["ts"], "filename": "SOFIA_1.mp4"},
                {
                    "page_key": "lupita",
                    "status": "scheduled",
                    "scheduled_ts": datetime(2026, 12, 7, 14, 50, tzinfo=timezone.utc).timestamp(),
                    "filename": "LUPITA_1.mp4",
                },
            ]
            c1 = block7_publisher.next_staggered_prime_slot_for_page("carlos", existing_schedule=sched, now_ts=now_ts)
            self.assertIsNotNone(c1)
            self.assertGreaterEqual(abs(c1["ts"] - sched[1]["scheduled_ts"]), 1800)

            # Respects daily_reel_cap per calendar day (Lupita cap=2 on 2026-12-07 -> moves to 2026-12-08)
            lup_sched = [
                {
                    "page_key": "lupita",
                    "status": "scheduled",
                    "scheduled_ts": datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc).timestamp(),
                    "filename": "LUPITA_A.mp4",
                },
                {
                    "page_key": "lupita",
                    "status": "scheduled",
                    "scheduled_ts": datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc).timestamp(),
                    "filename": "LUPITA_B.mp4",
                },
            ]
            l_next = block7_publisher.next_staggered_prime_slot_for_page(
                "lupita", existing_schedule=lup_sched, now_ts=now_ts, views_total=0
            )
            self.assertIsNotNone(l_next)
            self.assertEqual(datetime.fromtimestamp(l_next["ts"], tz=timezone.utc).day, 8)

        # Anti-duplicate guard + ._* dotfile rejection + dynamic max_per_day=0
        cfg_f = self.tmp_dir / "b7_cfg.json"
        sched_f = self.tmp_dir / "b7_sched.json"
        db_p = self.tmp_dir / "b7_dup.db"
        ready_dir = self.tmp_dir / "ready_to_post"
        ready_dir.mkdir(parents=True, exist_ok=True)
        good_mp4 = ready_dir / "SOFIA_Reel_01.mp4"
        good_mp4.write_bytes(b"fake")
        dot_mp4 = ready_dir / "._SOFIA_Reel_01.mp4"
        dot_mp4.write_bytes(b"dot")

        cfg = block7_publisher.save_config({"max_per_day": 0}, cfg_file=cfg_f)
        self.assertEqual(cfg["max_per_day"], 0)
        cfg14 = block7_publisher.save_config({"max_per_day": 99}, cfg_file=cfg_f)
        self.assertEqual(cfg14["max_per_day"], 14)

        clean_cap = "2 gomitas sin azúcar con mi cena y enlace en mi bio #ad #bienestar"
        qa_ok = {"width": 1080, "height": 1920, "is_9_16": True, "duration_sec": 12.0, "has_audio": True}
        with mock.patch.object(pages_registry, "PAGES_FILE", pf), \
             mock.patch.object(block7_publisher, "PUBLISHER_CFG_FILE", cfg_f), \
             mock.patch.object(block7_publisher, "SCHEDULE_FILE", sched_f), \
             mock.patch.object(block6_factory, "READY_DIR", ready_dir), \
             mock.patch.object(block6_factory, "probe_media", return_value=qa_ok):

            # Reject ._* filename
            bad_dot = block7_publisher.preflight_reel_for_publish("._SOFIA_Reel_01.mp4", clean_cap, db_path=db_p)
            self.assertFalse(bad_dot["ok"])
            self.assertTrue(any("AppleDouble" in e for e in bad_dot["errors"]))

            # Enqueue once succeeds; duplicate schedule blocked
            enq1 = block7_publisher.enqueue_scheduled_reel(
                "SOFIA_Reel_01.mp4", clean_cap, now_ts + 3600, page_key="sofia", sched_file=sched_f, db_path=db_p
            )
            self.assertTrue(enq1["ok"])
            enq_dup = block7_publisher.enqueue_scheduled_reel(
                "SOFIA_Reel_01.mp4", clean_cap, now_ts + 7200, page_key="sofia", sched_file=sched_f, db_path=db_p
            )
            self.assertFalse(enq_dup["ok"])
            self.assertIn("Duplicate schedule", enq_dup["error"])

            # Clear schedule and record published row -> preflight blocks unless allow_duplicate=True
            sched_f.write_text("[]", encoding="utf-8")
            conn = block7_publisher.init_publish_db(db_p)
            conn.execute(
                "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified) VALUES(?,?,?,?,?,?,1,1)",
                (time.time(), "1538603465993151", "Sofía Bienestar", "SOFIA_Reel_01.mp4", clean_cap, "publish_now"),
            )
            conn.commit()
            conn.close()

            self.assertIn("SOFIA_Reel_01.mp4", block7_publisher.get_published_filenames(db_p))
            pre_dup = block7_publisher.preflight_reel_for_publish("SOFIA_Reel_01.mp4", clean_cap, db_path=db_p)
            self.assertFalse(pre_dup["ok"])
            self.assertTrue(any("already published" in e for e in pre_dup["errors"]))
            pre_override = block7_publisher.preflight_reel_for_publish(
                "SOFIA_Reel_01.mp4", clean_cap, db_path=db_p, allow_duplicate=True
            )
            self.assertTrue(pre_override["ok"])

            block7_publisher.save_config({"max_per_day": 0}, cfg_file=cfg_f)
            rates = block7_publisher.get_publish_rates(db_path=db_p, page_key="sofia", now_ts=now_ts)
            self.assertEqual(rates["max_day"], 9)  # 4 + 3 + 2
            self.assertEqual(rates["by_page"]["sofia"]["day_count"], 1)
            self.assertEqual(rates["by_page"]["sofia"]["max_day"], 4)

    def test_block10_and_block13_per_page_quotas_and_limits(self):
        pf = self.tmp_dir / "cockpit_pages.json"
        pages_registry.load_pages(pf)
        pages_registry.update_page("lupita", {"asset_id": "1538148346050856"}, pages_file=pf)
        _pgs = pages_registry.load_pages(pf)
        for _p in _pgs:
            if _p.get("page_key") == "lupita":
                _p["warmup_started_at"] = time.time()
        pages_registry.save_pages(_pgs, pf)

        db_p = self.tmp_dir / "cockpit.db"
        block3_closer.init_db(db_p).close()
        block7_publisher.init_publish_db(db_p).close()
        state_f = self.tmp_dir / "b10_state.json"
        b7_cfg_f = self.tmp_dir / "b7_cfg.json"
        b7_sched_f = self.tmp_dir / "b7_sched.json"
        b9_ap_f = self.tmp_dir / "b9_ap.json"
        b9_ap_f.write_text(json.dumps({"enabled": True, "max_reels_per_day": 0, "max_credits_per_day": 0}), encoding="utf-8")

        with mock.patch.object(pages_registry, "PAGES_FILE", pf), \
             mock.patch.object(block7_publisher, "PUBLISHER_CFG_FILE", b7_cfg_f), \
             mock.patch.object(block7_publisher, "SCHEDULE_FILE", b7_sched_f), \
             mock.patch.object(block9_strategist, "AUTOPILOT_CFG_FILE", b9_ap_f):

            b10 = block10_safety.collect_block10_status(state_file=state_f, db_path=db_p)
            gauge_vals = " | ".join(g["value"] for g in b10["rate_gauges"])
            self.assertIn("22/hr SIM", gauge_vals)
            self.assertIn("12/hr SIM", gauge_vals)
            self.assertIn("30/hr SIM", gauge_vals)
            self.assertIn("0/9 Reels fleet", gauge_vals)
            self.assertIn("Uncapped ROI (500 cr floor)", gauge_vals)

            quotas = {q["page_key"]: q for q in b10["per_page_quotas"]}
            self.assertEqual(set(quotas.keys()), {"sofia", "carlos", "lupita"})
            self.assertEqual(quotas["sofia"]["daily_reel_cap"], 4)
            self.assertEqual(quotas["carlos"]["daily_reel_cap"], 3)
            self.assertEqual(quotas["lupita"]["daily_reel_cap"], 2)
            self.assertEqual(quotas["lupita"]["ramp_stage"], "warmup")

            with mock.patch.object(block3_closer, "STATE_DB", db_p):
                ov = block13_profiles.collect_profiles_overview(pages_file=pf)
            for prof in ov["profiles"]:
                self.assertIn("limits", prof)
                for k in (
                    "daily_reel_cap",
                    "takes_per_reel",
                    "dm_day_cap",
                    "c2dm_day_cap",
                    "public_day_cap",
                    "ramp_stage",
                    "ramp_label",
                ):
                    self.assertIn(k, prof["limits"])


if __name__ == "__main__":
    unittest.main()
