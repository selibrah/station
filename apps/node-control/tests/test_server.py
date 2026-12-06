import os
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import block2_ai  # noqa: E402
import block3_closer  # noqa: E402
import buyer_memory  # noqa: E402
import server  # noqa: E402


class TestNodeControlBlock1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        server.DATA_DIR = Path(self.tmp.name)
        server.CONFIG_FILE = server.DATA_DIR / "config.json"
        server.EVENTS_FILE = server.DATA_DIR / "events.jsonl"
        server.AUTH_FILE = server.DATA_DIR / "auth.json"
        server.PASS_HINT_FILE = server.DATA_DIR / "passphrase.txt"

    def tearDown(self):
        self.tmp.cleanup()

    def test_auth_passphrase_and_session_token(self):
        server.ensure_auth_config()
        pin = server.PASS_HINT_FILE.read_text(encoding="utf-8").strip()
        self.assertGreaterEqual(len(pin), 6)
        self.assertTrue(server.verify_passphrase(pin))
        self.assertFalse(server.verify_passphrase("wrong-pin"))
        tok = server.issue_session_token()
        self.assertTrue(server.verify_session_token(tok))
        self.assertFalse(server.verify_session_token(tok + "tampered"))

    def test_guards_persist_and_reload(self):
        saved = server.save_guards({"keep_screen_awake": False, "auto_refocus_brave": True})
        self.assertFalse(saved["keep_screen_awake"])
        self.assertTrue(saved["auto_refocus_brave"])
        reloaded = server.load_guards()
        self.assertFalse(reloaded["keep_screen_awake"])
        self.assertTrue(reloaded["thermal_power_guard"])

    def test_humanized_healthy_vs_brave_bg_vs_fault(self):
        batt_ok = {"available": True, "percentage": 85, "temperature": 28.5, "voltage": 4050, "plugged": "PLUGGED_AC", "status": "NOT_CHARGING", "health": "GOOD"}
        ram_ok = {"total_mb": 5628, "available_mb": 1600, "used_mb": 4028, "swap_total_mb": 4095, "swap_free_mb": 1700}
        svcs_ok = [{"id": "mcp_gateway", "name": "MCP", "state": "ok"}, {"id": "pocket_ai", "name": "AI", "state": "ok"}, {"id": "monitor", "name": "Mon", "state": "ok"}]
        boot_ok = [{"state": "ok"}] * 5
        meta_ok = {"ps_ok": True, "ps_ms": 42.0, "a11y_ok": True, "ws_ok": True, "dev_locked": False, "screen_on": True, "brave_focused": True, "fg_pkg": "com.brave.browser", "ts_ok": True}

        h1 = server.build_humanized_summary(batt_ok, ram_ok, 72000, svcs_ok, boot_ok, meta_ok)
        self.assertEqual(h1["level"], "ok")
        self.assertEqual(h1["cta"], "")

        meta_bg = dict(meta_ok, brave_focused=False, fg_pkg="com.android.systemui")
        h2 = server.build_humanized_summary(batt_ok, ram_ok, 72000, svcs_ok, boot_ok, meta_bg)
        self.assertEqual(h2["level"], "warn")
        self.assertEqual(h2["cta_action"], "focus_brave")

        batt_hot = dict(batt_ok, temperature=42.1, plugged="UNPLUGGED", percentage=22)
        h3 = server.build_humanized_summary(batt_hot, ram_ok, 72000, svcs_ok, boot_ok, meta_ok)
        self.assertEqual(h3["level"], "fault")
        self.assertEqual(h3["cards"]["power"]["level"], "fault")

    def test_events_append_and_clear(self):
        server.append_event("ok", "Test event 1")
        server.append_event("warn", "Test event 2")
        evs = server.read_events(10)
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0]["message"], "Test event 2")
        server.clear_events()
        evs2 = server.read_events(10)
        self.assertEqual(len(evs2), 1)
        self.assertIn("cleared", evs2[0]["message"])

    def test_block2_compliance_and_flow_linters(self):
        # Sofia compliance pass
        ok, issues = block2_ai.lint_sofia_text(
            "Hola Maria! Son gomitas sin azúcar de berberina. Solo en Amazon EE. UU.: https://linktw.in/lpsneg",
            require_amazon=True,
        )
        self.assertTrue(ok, issues)

        # Sofia compliance blocks medical claim & markdown
        ok2, issues2 = block2_ai.lint_sofia_text("Estas gomitas curan la diabetes [link](https://x.co)", require_amazon=True)
        self.assertFalse(ok2)
        self.assertGreaterEqual(len(issues2), 2)

        # Public comment blocks links
        ok3, _ = block2_ai.lint_sofia_text("Miralas aqui https://linktw.in/lpsneg", require_amazon=False, forbid_urls=True)
        self.assertFalse(ok3)

        # Flow prompt linter pass
        fl_ok = block2_ai.lint_flow_prompt(
            spoken_line="Yo ya me cansé de tragar cápsulas grandes después de cenar, ahora tomo dos gomitas.",
            visual_prompt="Handheld smartphone video in home kitchen, bottle held chest-high at eye-level.",
            role="hook",
        )
        self.assertTrue(fl_ok["ok"], fl_ok["errors"])
        self.assertLessEqual(fl_ok["word_count"], 19)

        # Flow prompt linter catches AI sheen + brand in hook + word overflow
        fl_bad = block2_ai.lint_flow_prompt(
            spoken_line="Rootation Berberine Gummies " + " ".join(["palabra"] * 20),
            visual_prompt="Cinematic 8K studio ring light glossy commercial shot",
            role="hook",
        )
        self.assertFalse(fl_bad["ok"])
        self.assertGreaterEqual(len(fl_bad["errors"]), 4)

    def test_block2_flow_ledger_and_humanizer(self):
        ledger = Path(self.tmp.name) / "credit_ledger.json"
        ledger.write_text(
            '{"account":"selibrah13@gmail.com","flow_project_url":"https://flow.google.com/p/1","starting_balance":25050,"authorized_budget":5000,"hard_floor_balance":20050,"spent_total":1144,"entries":[{"ts":"2026-12-02T23:37:00Z","clip_id":"clip1","model":"Omni 1.2 Flash","credits":24,"live_balance_after":23906,"bytes":4800000,"status":"ok"}]}',
            encoding="utf-8",
        )
        orig = block2_ai.LEDGER_PATH
        try:
            block2_ai.LEDGER_PATH = ledger
            fl = block2_ai.inspect_flow_ledger()
            self.assertTrue(fl["available"])
            self.assertEqual(fl["live_balance"], 23906)
            self.assertEqual(fl["clips_remaining_est"], 160)
            h = block2_ai.build_block2_humanized(
                {"reachable": True, "state": "ok", "label": "Ready ($0)", "model": "gemini-2.5-flash", "cookies_ready": True, "api_key_ready": False, "cookie_age_human": "2m ago", "stats": {}},
                fl,
            )
            self.assertEqual(h["level"], "ok")
        finally:
            block2_ai.LEDGER_PATH = orig

    def test_block2_generate_job_rejects_bad_prompt_fail_closed(self):
        res = block2_ai.start_flow_generate_job(
            spoken_line="Rootation curan diabetes",
            visual_prompt="Cinematic 8K studio ring light",
            role="hook",
        )
        self.assertFalse(res["ok"])
        self.assertFalse(res["lint"]["ok"])

    def test_block3_scorer_header_lock_and_rate_db(self):
        hot = block3_closer.score_buyer_lead("Eliada Cruz", "Como. La consigo. Y. Cuanto. Es")
        self.assertEqual(hot["tier"], "hot")
        self.assertTrue(hot["needs_reply"])
        self.assertGreaterEqual(hot["score"], 85)

        rep = block3_closer.score_buyer_lead("Lucia Figueroa", "You: Aquí te dejo el enlace")
        self.assertFalse(rep["needs_reply"])
        self.assertEqual(rep["tier"], "replied")

        gif = block3_closer.score_buyer_lead("Raul Rodriguez", "Raul sent a GIF from GIPHY.")
        self.assertFalse(gif["needs_reply"])

        # Header-Lock pass & mismatch abort
        th = {"seen_buyer": "Veronica Cordova", "header_candidates": [], "buyer_messages": []}
        self.assertEqual(block3_closer.verify_header_lock(th, "Veronica Cordova"), "Veronica Cordova")
        with self.assertRaises(block3_closer.CloserSafetyAbort):
            block3_closer.verify_header_lock(th, "Wrong Buyer")

        # Unread buyer fallback via header match
        th_unread = {"seen_buyer": "", "header_candidates": ["Eliada Cruz"], "buyer_messages": ["Como. La consigo. Y. Cuanto. Es"]}
        self.assertEqual(block3_closer.verify_header_lock(th_unread, "Eliada Cruz"), "Eliada Cruz")

        # SQLite rate stats + Master Pause
        db_p = Path(self.tmp.name) / "brave.db"
        pause_p = Path(self.tmp.name) / ".closer_paused"
        orig_pause = block3_closer.CLOSER_PAUSE_FILE
        try:
            block3_closer.CLOSER_PAUSE_FILE = pause_p
            self.assertTrue(block3_closer.set_closer_paused(True))
            self.assertFalse(block3_closer.set_closer_paused(False))
            stats = block3_closer.get_rate_stats("direct_dm", db_path=db_p)
            self.assertTrue(stats["allowed"])
            self.assertEqual(stats["hr_count"], 0)
        finally:
            block3_closer.CLOSER_PAUSE_FILE = orig_pause

    def test_buyer_memory_personas_dna_and_human_mute(self):
        db_p = Path(self.tmp.name) / "crm.db"
        p1 = buyer_memory.ingest_buyer_touchpoint(
            "Ramirez Francisco Ramirez",
            inbound_messages=["Como puedo conseguir uno asi pero no tengo tarjeta"],
            db_path=db_p,
        )
        self.assertEqual(p1["persona_id"], "no_card_cash_buyer")
        self.assertIn("no_credit_card", p1["objections"])

        p2 = buyer_memory.ingest_buyer_touchpoint(
            "Evelia Palafox",
            inbound_messages=["Pork tambien compre la verberina en gotas y nada por 2 meses"],
            db_path=db_p,
        )
        self.assertEqual(p2["persona_id"], "burned_skeptic")

        p3 = buyer_memory.ingest_buyer_touchpoint(
            "Veronica Cordova",
            inbound_messages=["Hola buenos en Indio californiaaa", "Esas son para Regular él Azúcar"],
            db_path=db_p,
        )
        self.assertEqual(p3["persona_id"], "wellness_sugar_seeker")
        self.assertEqual(p3["city_state"], "Indio, CA")

        p4 = buyer_memory.ingest_buyer_touchpoint(
            "Carlos VIP",
            inbound_messages=["Quiero 3 frascos para mi familia en Houston"],
            manual_human_detected=True,
            db_path=db_p,
        )
        self.assertTrue(p4["human_muted"])
        self.assertIn("Bulk", p4["vip_alert"])
        self.assertEqual(p4["city_state"], "Houston, TX")

        # Update owner handling guide & verify injected into AI prompt block
        upd = buyer_memory.update_buyer_profile_manual(
            "Ramirez Francisco Ramirez",
            handling_guide="Explain Walmart Amazon Gift Card step by step",
            db_path=db_p,
        )
        self.assertTrue(upd["ok"])
        prompt_block = buyer_memory.format_memory_and_persona_for_prompt("Ramirez Francisco Ramirez", db_path=db_p)
        self.assertIn("Walmart Amazon Gift Card", prompt_block)
        self.assertIn("NO CREDIT CARD", prompt_block)

        # Verify Clientele DNA aggregation
        dna = buyer_memory.build_clientele_dna(db_path=db_p)
        self.assertEqual(dna["total_profiles"], 4)
        self.assertEqual(dna["muted_count"], 1)
        self.assertGreaterEqual(len(dna["top_objections"]), 3)
        self.assertGreaterEqual(len(dna["top_cities"]), 2)
        self.assertEqual(len(dna["vip_alerts"]), 1)

        # Verify Persona Playbook editing
        pb_res = buyer_memory.update_persona_playbook("burned_skeptic", "Custom skeptic playbook", db_path=db_p)
        self.assertTrue(pb_res["ok"])

    def test_auto_closer_safety_candidate_filter_and_config(self):
        leads = [
            {"buyer": "Hot Muted", "needs_reply": True, "score": 98, "human_muted": True, "vip_alert": ""},
            {"buyer": "Complaint VIP", "needs_reply": True, "score": 96, "human_muted": False, "vip_alert": "Order issue / Complaint — handle personally"},
            {"buyer": "Failed Recently", "needs_reply": True, "score": 95, "human_muted": False, "vip_alert": ""},
            {"buyer": "Eliada Cruz", "needs_reply": True, "score": 94, "human_muted": False, "vip_alert": ""},
            {"buyer": "Lupe Heredia", "needs_reply": True, "score": 94, "human_muted": False, "vip_alert": ""},
            {"buyer": "Victor Menera", "needs_reply": True, "score": 94, "human_muted": False, "vip_alert": ""},
            {"buyer": "Low Warm", "needs_reply": True, "score": 68, "human_muted": False, "vip_alert": ""},
        ]
        now = 10000.0
        picked = block3_closer.select_auto_candidates(
            leads,
            min_score=75,
            max_per_sweep=2,
            recent_fail_buyers={"failed recently": now - 600.0},
            now=now,
        )
        self.assertEqual([c["buyer"] for c in picked], ["Eliada Cruz", "Lupe Heredia"])

        orig_cfg = block3_closer.AUTO_CFG_FILE
        try:
            block3_closer.AUTO_CFG_FILE = Path(self.tmp.name) / "auto.json"
            saved = block3_closer.save_auto_config({"sweep_interval_sec": 30, "max_per_sweep": 99, "min_score": 10})
            self.assertEqual(saved["sweep_interval_sec"], 120)  # clamped safe min
            self.assertEqual(saved["max_per_sweep"], 3)         # clamped safe max
            self.assertEqual(saved["min_score"], 60)            # clamped safe min
        finally:
            block3_closer.AUTO_CFG_FILE = orig_cfg


if __name__ == "__main__":
    unittest.main()
