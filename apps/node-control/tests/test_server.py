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

    def test_block4_0link_linter_comment_scoring_and_parsers(self):
        import time
        import block4_comments

        # 0-Link Public Comment Linter
        ok_pub, issues_pub = block4_comments.lint_public_comment_reply(
            "Hola Palmy! Son 2 gomitas sin azúcar con la cena. Te dejé los detalles por Messenger!"
        )
        self.assertTrue(ok_pub, f"Clean public comment should pass: {issues_pub}")

        for bad in [
            "Aquí tienes el enlace https://linktw.in/lpsneg",
            "Búscalas en linktw.in/lpsneg hoy",
            "Cómpralas en amazon.com ahora",
            "Visita www.amazon.com para pedirlas",
            "Estas gomitas curan la diabetes rápido",
            "Hola " + ("a" * 165),
        ]:
            ok_bad, _ = block4_comments.lint_public_comment_reply(bad)
            self.assertFalse(ok_bad, f"Should block forbidden public reply: {bad}")

        # Comment scoring
        s_hot = block4_comments.score_comment("Palmy Adams", "Unos dicen una y tu dices 2")
        self.assertEqual(s_hot["tier"], "hot")
        self.assertTrue(s_hot["c2dm_eligible"])

        s_warm = block4_comments.score_comment("Maria Lopez", "Gracias bendiciones")
        self.assertEqual(s_warm["tier"], "warm")
        self.assertFalse(s_warm["c2dm_eligible"])

        s_page = block4_comments.score_comment("Sofía Bienestar", "Hola amigas")
        self.assertEqual(s_page["tier"], "page")
        self.assertFalse(s_page["needs_reply"])

        # Snapshot parsers (left posts + right comments)
        fake_snap = {
            "ok": True,
            "elements": [
                {"ref": 10, "role": "image", "label": "Facebook", "bounds": [80, 220, 110, 250]},
                {"ref": 11, "role": "text", "label": "Dos gomitas sin azúcar con la cena", "bounds": [120, 220, 410, 250]},
                {"ref": 12, "role": "text", "label": "Palmy Adams commented", "bounds": [120, 255, 410, 280]},
                {"ref": 13, "role": "text", "label": "Today", "bounds": [360, 255, 420, 280]},
                {"ref": 50, "role": "button", "label": "Palmy Adams", "bounds": [500, 300, 650, 330]},
                {"ref": 51, "role": "button", "label": "2h", "bounds": [660, 300, 700, 330]},
                {"ref": 52, "role": "text", "label": "Unos dicen una y tu dices 2", "bounds": [500, 335, 950, 370]},
                {"ref": 53, "role": "button", "label": "Like", "bounds": [500, 380, 550, 410]},
                {"ref": 54, "role": "button", "label": "Reply", "bounds": [560, 380, 620, 410]},
                {"ref": 55, "role": "button", "label": "Send message", "bounds": [630, 380, 740, 410]},
            ],
        }
        posts = block4_comments.parse_comment_posts(fake_snap)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["ref"], "@11")
        self.assertTrue(posts[0]["has_new"])

        comments = block4_comments.parse_post_comments(fake_snap)
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["author"], "Palmy Adams")
        self.assertEqual(comments[0]["reply_ref"], "@54")
        self.assertEqual(comments[0]["c2dm_ref"], "@55")
        self.assertTrue(comments[0]["c2dm_eligible"])

        # Inline reply input matcher (Meta replaces placeholder with @mentioned commenter's name)
        reply_snap = {
            "elements": [
                {"ref": "e131", "role": "input", "bounds": [629, 1059, 795, 1078], "label": "Olga Gomez"},
                {"ref": "e158", "role": "input", "bounds": [479, 2093, 915, 2111], "label": "Comment as Sofía Bienestar"},
            ]
        }
        self.assertEqual(block4_comments.find_inline_reply_input(reply_snap, "Olga Gomez", [630, 1035, 656, 1048]), "@e131")

        # Single-call dual draft parser
        pub_p, c2_p = block4_comments.parse_dual_draft_output(
            "PUBLIC: ¡Hola Ana! Te mandé el precio y detalles por Messenger.\n"
            "C2DM: ¡Hola Ana! Son 2 gomitas sin azúcar en Amazon EE. UU. (~$32-$40): https://linktw.in/lpsneg"
        )
        self.assertIn("Messenger", pub_p)
        self.assertNotIn("http", pub_p)
        self.assertIn("https://linktw.in/lpsneg", c2_p)

        # SQLite C2DM (Sofía risk-calibrated 7/hr) & Public Comment (18/hr) rate caps
        db_p = Path(self.tmp.name) / "b4_rates.db"
        conn = block3_closer.init_db(db_p)
        now = time.time()
        for idx in range(7):
            conn.execute(
                "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                (now - idx * 60, "c2dm", "1538603465993151", f"Buyer {idx}", "Hola"),
            )
        conn.commit()
        conn.close()
        rates = block4_comments.get_comment_rates(db_p)
        self.assertEqual(rates["c2dm"]["hr_count"], 7)
        self.assertFalse(rates["c2dm"]["allowed"])
        self.assertTrue(rates["public_comment"]["allowed"])

        # Anti-Ban Auto-Comments candidate filter & clamped config
        cands = [
            {"author": "Sofía Bienestar", "tier": "page", "score": 0, "needs_reply": False, "c2dm_eligible": False, "has_c2dm": False},
            {"author": "Muted User", "tier": "hot", "score": 95, "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True, "human_muted": True},
            {"author": "Failed Recently", "tier": "hot", "score": 92, "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True},
            {"author": "Ana Maria", "tier": "hot", "score": 88, "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True},
            {"author": "Ana Maria", "tier": "hot", "score": 88, "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True},
            {"author": "Palmy Adams", "tier": "hot", "score": 88, "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True},
        ]
        picked = block4_comments.select_auto_comment_candidates(
            cands,
            min_score=80,
            max_per_sweep=2,
            send_c2dm=True,
            recent_fail_authors={"failed recently": now - 300.0},
            now=now,
        )
        # Deduplicates Ana Maria and skips page/muted/recent-fail
        self.assertEqual([c["author"] for c in picked], ["Ana Maria", "Palmy Adams"])

        orig_b4_cfg = block4_comments.AUTO_CFG_FILE
        try:
            block4_comments.AUTO_CFG_FILE = Path(self.tmp.name) / "b4_auto.json"
            saved = block4_comments.save_auto_config({"sweep_interval_sec": 30, "max_per_sweep": 10, "min_score": 20})
            self.assertEqual(saved["sweep_interval_sec"], 360)  # anti-ban min 6 min
            self.assertEqual(saved["max_per_sweep"], 2)         # anti-ban max 2
            self.assertEqual(saved["min_score"], 45)            # v2.9 min 45 (covers warm/friendly replies)
        finally:
            block4_comments.AUTO_CFG_FILE = orig_b4_cfg

    def test_block5_lens_registry_150_routing_and_humanizer(self):
        import json
        import block5_links

        tmp = Path(self.tmp.name)
        links_f = tmp / "lens_links.json"
        sync_f = tmp / "last_sync.json"
        own_f = tmp / "lens_ownership.json"
        lt_f = tmp / "lt_cache.json"
        sub_f = tmp / "subslugs.json"
        hlth_f = tmp / "health.json"

        links_f.write_text(json.dumps({
            "created": {
                "sofiabienestar-es-fb-bio": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=abc&aa_creativeid=lens_l_ncbdnyxcpr",
                "sofiabienestar-es-fb-dm": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=abc&aa_creativeid=lens_l_k68p6g8gns",
                "ayman-p1-en-fb-bio": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=abc&aa_creativeid=lens_l_aym1",
            },
            "deeplinks": {
                "sofiabienestar-es-fb-bio": "https://linktw.in/lpsneg",
                "sofiabienestar-es-fb-dm": "https://linktwin.co/cxwbts",
                "ayman-p1-en-fb-bio": "https://linktwin.co/wankri",
            },
        }))
        sync_f.write_text(json.dumps({
            "lens_window": "Last 7 days",
            "lens_earnings": {
                "sofiabienestar-es-fb-bio": {"sales_usd": 555.87, "purchases": 12, "clicks": 410, "page_views": 445, "added_to_cart": 59},
                "sofiabienestar-es-fb-dm": {"sales_usd": 40.00, "purchases": 1, "clicks": 20, "page_views": 22, "added_to_cart": 2},
            },
        }))
        lt_f.write_text(json.dumps({
            "ok": True,
            "synced_at_human": "12-06 15:30",
            "account": {"plan": "Paid", "unlimited": True, "period_total": 620, "url_count": 25},
            "slug_clicks": {"lpsneg": 480, "cxwbts": 25},
            "geo": {"countries": {"United States": 410, "Morocco": 40, "Mexico": 10}, "us_pct_external": 97.6},
        }))
        hlth_f.write_text(json.dumps({
            "checked_at_human": "12-06 15:31",
            "total": 2,
            "healthy": 2,
            "results": {"https://linktw.in/lpsneg": {"ok": True, "latency_ms": 142.0}},
        }))

        reg = block5_links.build_link_registry(
            links_file=links_f,
            sync_file=sync_f,
            ownership_file=own_f,
            lt_cache_file=lt_f,
            subslugs_file=sub_f,
            health_file=hlth_f,
        )
        self.assertEqual(reg["totals"]["links_count"], 3)
        self.assertAlmostEqual(reg["totals"]["sales_usd"], 595.87, places=2)
        self.assertEqual(reg["totals"]["purchases"], 13)
        self.assertTrue(reg["routing_audit"]["uses_150_bio_tier"])
        self.assertEqual(reg["links"][0]["name"], "sofiabienestar-es-fb-bio")
        self.assertEqual(reg["links"][0]["tier_label"], "150% Bio")
        self.assertEqual(reg["links"][0]["linktwin_clicks"], 480)
        self.assertEqual(reg["links"][0]["asin"], "B0GSP9ZCBF")

        h = block5_links.build_block5_humanized(reg)
        self.assertIn("595.87", h["cards"]["revenue"]["headline"])
        self.assertEqual(h["cards"]["tier150"]["chip"], "150% Locked")
        self.assertEqual(h["cards"]["health"]["chip"], "2/2 OK")

    def test_block6_caption_chunker_sentinel_linter_and_qa(self):
        import block6_factory

        beats = block6_factory.build_caption_beats_from_script(
            "Me cansé de cápsulas gigantes. Ahora tomo dos gomitas sin azúcar de berberina. El enlace está en mi bio.",
            total_duration=8.0,
        )
        self.assertGreaterEqual(len(beats), 3)
        self.assertEqual(beats[0]["start"], 0.0)
        self.assertAlmostEqual(beats[-1]["end"], 8.0, places=1)
        self.assertTrue(any(b.get("highlight") for b in beats))

        ok, errs, _ = block6_factory.lint_caption_beats(beats)
        self.assertTrue(ok, f"Clean captions should pass: {errs}")

        # Forbidden medical claim & 50%-cannibalization DM phrase must fail closed
        bad_med = [{"start": 0.0, "end": 2.0, "text": "Estas gomitas curan la diabetes rápido"}]
        ok_m, errs_m, _ = block6_factory.lint_caption_beats(bad_med)
        self.assertFalse(ok_m)
        self.assertTrue(any("medical" in e.lower() for e in errs_m))

        bad_dm = [{"start": 0.0, "end": 2.0, "text": "Comenta PRECIO y te mando el enlace"}]
        ok_d, errs_d, _ = block6_factory.lint_caption_beats(bad_dm)
        self.assertFalse(ok_d)
        self.assertTrue(any("50%" in e for e in errs_d))

        # Sentinel QA evaluation
        qa_pass = block6_factory.evaluate_reel_qa(
            {"width": 1080, "height": 1920, "is_9_16": True, "duration_sec": 12.5, "has_audio": True},
            lufs=-14.2,
        )
        self.assertTrue(qa_pass["passed"])

        qa_fail = block6_factory.evaluate_reel_qa(
            {"width": 1920, "height": 1080, "is_9_16": False, "duration_sec": 3.0, "has_audio": False},
            lufs=-28.0,
        )
        self.assertFalse(qa_fail["passed"])

        # Path traversal protection
        self.assertIsNone(block6_factory.resolve_safe_media_path("../passphrase.txt", "ready"))

    def test_block7_caption_linter_prime_slots_and_scheduler(self):
        import time
        import block7_publisher

        ok, errs, _ = block7_publisher.lint_reel_caption(
            "2 gomitas sin azúcar con mi cena y adiós antojos nocturnos. Te dejé el enlace en mi bio #ad #bienestar"
        )
        self.assertTrue(ok, f"Clean #ad 0-link caption should pass: {errs}")

        # Must block missing #ad, URLs, and medical claims
        for bad in [
            "2 gomitas sin azúcar con mi cena y enlace en mi bio",
            "Cómpralas aquí https://linktw.in/lpsneg #ad",
            "Estas gomitas curan la diabetes rápido #ad",
        ]:
            ok_b, _, _ = block7_publisher.lint_reel_caption(bad)
            self.assertFalse(ok_b, f"Should block invalid caption: {bad}")

        # US Prime-Time slots
        slots = block7_publisher.next_us_prime_slots(now_ts=1796560000.0)
        self.assertEqual(len(slots), 4)
        self.assertTrue(all(s["ts"] > 1796560000.0 for s in slots))

        # Daily publish cap in SQLite
        db_p = Path(self.tmp.name) / "b7_pub.db"
        conn = block7_publisher.init_publish_db(db_p)
        now = time.time()
        for idx in range(block7_publisher.MAX_REELS_PER_DAY):
            conn.execute(
                "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified) VALUES(?,?,?,?,?,?,1,1)",
                (now - idx * 600, "1538603465993151", "Sofía Bienestar", f"reel_{idx}.mp4", "Hola #ad", "publish_now"),
            )
        conn.commit()
        conn.close()
        rates = block7_publisher.get_publish_rates(db_p)
        self.assertEqual(rates["day_count"], block7_publisher.MAX_REELS_PER_DAY)
        self.assertFalse(rates["allowed"])

    def test_block8_meta_overview_parser_funnel_and_history(self):
        import block8_insights

        self.assertEqual(block8_insights.parse_compact_number("594.2K"), 594200)
        self.assertEqual(block8_insights.parse_compact_number("309,655"), 309655)
        self.assertEqual(block8_insights.parse_compact_number("1.6K"), 1600)

        fake_snap = {
            "elements": [
                {"role": "button", "label": "Last 28 days: 8 Nov 2026 - 5 Dec 2026"},
                {"role": "text", "label": "Views"},
                {"role": "text", "label": "594.2K"},
                {"role": "text", "label": "From non-followers"},
                {"role": "text", "label": "99.0%"},
                {"role": "text", "label": "Viewers"},
                {"role": "text", "label": "309,655"},
                {"role": "text", "label": "Follows"},
                {"role": "text", "label": "1.6K"},
                {"role": "text", "label": "Net follows"},
                {"role": "text", "label": "1,560"},
                {"role": "text", "label": "Facebook visits"},
                {"role": "text", "label": "6.1K"},
                {"role": "text", "label": "Content interactions"},
                {"role": "text", "label": "7.5K"},
                {"role": "text", "label": "3-second views"},
                {"role": "text", "label": "222.4K"},
                {"role": "text", "label": "Watch time"},
                {"role": "text", "label": "47d 10h"},
                {"role": "text", "label": "Conversations started"},
                {"role": "text", "label": "75"},
                {"role": "text", "label": "Response rate"},
                {"role": "text", "label": "80.5%"},
            ]
        }
        meta = block8_insights.parse_meta_insights_overview(fake_snap)
        self.assertTrue(meta["ok"])
        self.assertEqual(meta["views"], 594200)
        self.assertEqual(meta["viewers"], 309655)
        self.assertEqual(meta["net_follows"], 1560)
        self.assertAlmostEqual(meta["hold_3s_pct"], 37.4, places=1)
        self.assertEqual(meta["watch_time"], "47d 10h")
        self.assertEqual(meta["response_rate_pct"], 80.5)

        funnel = block8_insights.compute_funnel_metrics(
            meta,
            {
                "totals": {"linktwin_period_clicks": 512, "lens_clicks": 546, "added_to_cart": 73, "purchases": 19, "sales_usd": 850.80, "bio150_share_pct": 100.0},
                "geo": {"us_pct_external": 70.9},
            },
        )
        self.assertAlmostEqual(funnel["aov_usd"], 44.78, places=2)
        self.assertAlmostEqual(funnel["rpm_usd"], 1.43, places=2)
        self.assertAlmostEqual(funnel["atc_to_order_pct"], 26.0, places=1)

        db_p = Path(self.tmp.name) / "b8_tel.db"
        block8_insights.record_telemetry_snapshot({"meta": meta, "funnel": funnel, "ops": {"dms_24h": 7, "c2dms_24h": 2}}, db_path=db_p)
        hist = block8_insights.get_telemetry_history(5, db_path=db_p)
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["meta_views"], 594200)
        self.assertEqual(hist[0]["lens_orders"], 19)

    def test_block9_bottleneck_gene_memory_and_brief_parser(self):
        import json
        import block9_strategist

        bn_geo = block9_strategist.diagnose_bottleneck({"views": 500000, "hold_3s_pct": 37.4, "us_pct": 70.9, "click_to_atc_pct": 13.4, "atc_to_order_pct": 26.0})
        self.assertEqual(bn_geo["id"], "us_geo_share")

        bn_scale = block9_strategist.diagnose_bottleneck({"views": 500000, "hold_3s_pct": 38.0, "us_pct": 82.0, "click_to_atc_pct": 14.0, "atc_to_order_pct": 25.0})
        self.assertEqual(bn_scale["id"], "scale_winning_volume")

        tmp = Path(self.tmp.name)
        exp_f = tmp / "experiments.json"
        exp_f.write_text(json.dumps({
            "experiments": [{"exp_id": "EXP-006", "status": "RUNNING", "target_bottleneck": "Scale", "isolated_variable": "Costco hook"}],
            "variants": [{"variant_id": "V1", "exp_id": "EXP-006"}],
            "telemetry_snapshots": [{"variant_id": "V1", "views": 60870, "hold_3s_pct": 36.9}],
            "decision_log": [{"variant_id": "V1", "verdict": "WIN"}],
            "gene_memory": [
                {"gene_key": "opener", "gene_value": "costco_4in1", "wins": 3, "kills": 0, "status": "WINNING", "avg_hold_3s_pct": 38.0},
                {"gene_key": "caption", "gene_value": "dark_box_pill", "wins": 0, "kills": 7, "status": "BLACKLISTED", "avg_hold_3s_pct": 25.0},
            ],
        }))
        st = block9_strategist.load_strategy_state(experiments_file=exp_f, custom_exps_file=tmp / "c.json", gene_overrides_file=tmp / "g.json")
        self.assertEqual(st["counts"]["winning_genes"], 1)
        self.assertEqual(st["counts"]["blacklisted_genes"], 1)
        self.assertEqual(st["experiments"][0]["top_views"], 60870)

        # Override gene & create custom experiment
        ov = block9_strategist.update_gene_status("opener::costco_4in1", "BLACKLISTED", gene_overrides_file=tmp / "g.json")
        self.assertTrue(ov["ok"])
        ce = block9_strategist.create_phone_experiment(
            title="US Costco Price Hook", target_bottleneck="US Geo %", isolated_variable="Store name",
            arm_a_hook="Casi pago cien dólares en Costco por cuatro frascos distintos.", custom_exps_file=tmp / "c.json",
        )
        self.assertTrue(ce["ok"])

        parsed = block9_strategist.parse_ab_brief_output(
            "TITLE: Costco vs Walmart US Hook\nHYPOTHESIS: Mentioning Costco raises US share.\nVARIABLE: Store anchor\n"
            "ARM_A: Casi pago cien dólares en Costco hasta que hallé dos gomitas sin azúcar.\n"
            "ARM_B: En Walmart gastaba demasiado en cuatro frascos y ahora tomo dos gomitas.\n"
            "VISUAL: Handheld smartphone video in warm home kitchen, woman 48 holding bottle chest-high."
        )
        self.assertIn("Costco", parsed["arm_a_hook"])
        self.assertIn("Walmart", parsed["arm_b_hook"])

        # Autopilot user-editable ROI caps & fail-closed budget enforcement
        ap_cfg = block9_strategist.save_autopilot_config(
            {"enabled": True, "max_reels_per_day": 20, "max_credits_per_day": 5000, "auto_publish_mode": "schedule_prime"},
            cfg_file=tmp / "ap.json",
        )
        self.assertEqual(ap_cfg["max_reels_per_day"], 14)       # fleet anti-ban ceiling 14
        self.assertEqual(ap_cfg["max_credits_per_day"], 3000)   # explicit override ceiling 3000 (0 = uncapped)

        ok1, _ = block9_strategist.can_run_autopilot_now(
            {"max_reels_per_day": 1, "max_credits_per_day": 24},
            {"reels_24h": 0, "credits_24h": 0},
            {"live_balance": 23900, "hard_floor_balance": 20000},
        )
        self.assertTrue(ok1)

        ok_reel_cap, reason1 = block9_strategist.can_run_autopilot_now(
            {"max_reels_per_day": 1, "max_credits_per_day": 48},
            {"reels_24h": 1, "credits_24h": 24},
            {"live_balance": 23900, "hard_floor_balance": 20000},
        )
        self.assertFalse(ok_reel_cap)
        self.assertIn("Reel cap", reason1)

        ok_cr_cap, reason2 = block9_strategist.can_run_autopilot_now(
            {"max_reels_per_day": 3, "max_credits_per_day": 24},
            {"reels_24h": 0, "credits_24h": 24},
            {"live_balance": 23900, "hard_floor_balance": 20000},
        )
        self.assertFalse(ok_cr_cap)
        self.assertIn("credit cap", reason2)

    def test_block10_safety_score_and_halt_state(self):
        import block10_safety

        safe = block10_safety.compute_safety_score(
            halted=False,
            rates=[{"name": "DM", "allowed": True, "value": "2/12"}],
            vip_count=0,
            audit={"passed": 6, "total": 6},
            runtime_level="ok",
        )
        self.assertEqual(safe["score"], 100)
        self.assertEqual(safe["threat"], "SAFE")

        halted = block10_safety.compute_safety_score(
            halted=True,
            rates=[],
            vip_count=0,
            audit=None,
            runtime_level="ok",
        )
        self.assertEqual(halted["score"], 0)
        self.assertEqual(halted["threat"], "HALTED")

        warn = block10_safety.compute_safety_score(
            halted=False,
            rates=[{"name": "C2DM", "allowed": False, "value": "6/6"}],
            vip_count=2,
            audit={"passed": 5, "total": 6},
            runtime_level="warn",
        )
        self.assertLess(warn["score"], 85)
        self.assertIn(warn["threat"], ("CAUTION", "ALERT"))

    def test_block11_fleet_registry_and_provision_blueprint(self):
        import block11_fleet

        fleet_f = Path(self.tmp.name) / "fleet.json"
        nodes = block11_fleet.load_fleet(fleet_f)
        self.assertEqual(len(nodes), 3)
        self.assertEqual(nodes[0]["node_id"], block11_fleet.LOCAL_NODE_ID)
        self.assertTrue(nodes[0]["is_local"])

        # Registering Carlos replaces his ready slot cleanly
        reg = block11_fleet.register_fleet_node(
            name="Galaxy A54 · Carlos",
            page_name="Carlos Rutina Real",
            page_key="carlos",
            tailscale_ip="100.77.88.99",
            bio_link="https://linktwin.co/slgfhg",
            fleet_file=fleet_f,
        )
        self.assertTrue(reg["ok"])
        self.assertEqual(reg["node"]["endpoint"], "http://100.77.88.99:19840")
        after = block11_fleet.load_fleet(fleet_f)
        self.assertEqual(len(after), 3)  # replaced slot-carlos

        # Primary node cannot be removed; custom node can be removed
        bad_rm = block11_fleet.remove_fleet_node(block11_fleet.LOCAL_NODE_ID, fleet_file=fleet_f)
        self.assertFalse(bad_rm["ok"])
        good_rm = block11_fleet.remove_fleet_node(reg["node"]["node_id"], fleet_file=fleet_f)
        self.assertTrue(good_rm["ok"])
        self.assertEqual(len(block11_fleet.load_fleet(fleet_f)), 2)

        # Provisioning blueprint (Android & Windows PC PowerShell) + humanized summary
        bp = block11_fleet.build_provision_blueprint(
            page_key="maya",
            page_name="Maya's Daily Stack",
            asset_id="999888777",
            bio_link="https://linktw.in/hcqhht",
            adb_serial="192.168.100.125:5555",
            ssh_host="rootation-maya",
            device_type="android",
        )
        self.assertTrue(bp["ok"])
        self.assertIn("./ops/provision-brave-phone-node.sh", bp["command"])
        self.assertIn("--page-key maya", bp["command"])
        self.assertIn("--bio-link https://linktw.in/hcqhht", bp["command"])
        self.assertEqual(len(bp["steps"]), 4)

        bp_win = block11_fleet.build_provision_blueprint(
            page_key="lupita",
            page_name="Doña Lupita Sin Filtro",
            bio_link="https://linktw.in/lpsneg",
            device_type="pc_windows",
        )
        self.assertTrue(bp_win["ok"])
        self.assertEqual(bp_win["device_type"], "pc_windows")
        self.assertIn("provision-pc-node.ps1", bp_win["command"])
        self.assertIn('-PageKey "lupita"', bp_win["command"])
        self.assertIn("-InstallStartupTask", bp_win["command"])

        status = block11_fleet.collect_block11_status(fleet_file=fleet_f)
        self.assertEqual(status["block"], 11)
        self.assertEqual(status["humanized"]["cards"]["scale"]["chip"], "13 / 13 Complete")

    def test_block12_flight_recorder_dedup_redaction_deltas_and_ai_pack(self):
        import block12_chronicle

        db_f = Path(self.tmp.name) / "flight_recorder.db"

        # 1. Noise suppression on legacy events
        self.assertIsNone(block12_chronicle.record_legacy_event("ok", "Auto-Heal finished: all services already healthy", db_path=db_f))
        self.assertIsNone(block12_chronicle.record_legacy_event("ok", "Scan finished: 0 eligible leads", db_path=db_f))

        # 2. Secret redaction in text & context
        r1 = block12_chronicle.record(
            block=2,
            category="config",
            severity="ok",
            event_code="CONFIG_CHANGED",
            actor="owner",
            title="Updated key passphrase=supersecret123 snc_session=abcd1234",
            summary="API key lt_secret1234567890abcd saved",
            context={"api_key": "raw_secret", "max_credits": 96},
            db_path=db_f,
        )
        self.assertTrue(r1["ok"])
        evs = block12_chronicle.query_events(window="7d", db_path=db_f)
        self.assertEqual(len(evs), 1)
        self.assertNotIn("supersecret123", evs[0]["title"])
        self.assertNotIn("abcd1234", evs[0]["title"])
        self.assertNotIn("lt_secret1234567890abcd", evs[0]["summary"])
        self.assertEqual(evs[0]["context"]["api_key"], "[REDACTED]")
        self.assertEqual(evs[0]["context"]["max_credits"], 96)

        # 3. Coalescing identical repeating error bursts into occurrences=2
        e1 = block12_chronicle.record(
            block=4, category="error", severity="error", event_code="SELECTOR_DRIFT",
            actor="auto_b4", title="Reply input not found", dedup_key="b4:reply_input", db_path=db_f,
        )
        e2 = block12_chronicle.record(
            block=4, category="error", severity="error", event_code="SELECTOR_DRIFT",
            actor="auto_b4", title="Reply input not found", dedup_key="b4:reply_input", db_path=db_f,
        )
        self.assertFalse(e1["coalesced"])
        self.assertTrue(e2["coalesced"])
        self.assertEqual(e2["occurrences"], 2)

        # 4. Zero-noise state-delta observer + auto-resolution on recovery
        svcs_ok = [{"id": "pocket_ai", "name": "Pocket AI", "state": "ok", "metric": "2ms"}]
        svcs_down = [{"id": "pocket_ai", "name": "Pocket AI", "state": "fault", "metric": "timeout"}]
        self.assertEqual(len(block12_chronicle.observe_state_deltas(services=svcs_ok, db_path=db_f)), 0)  # baseline set
        self.assertEqual(len(block12_chronicle.observe_state_deltas(services=svcs_ok, db_path=db_f)), 0)  # unchanged = 0 noise
        d_down = block12_chronicle.observe_state_deltas(services=svcs_down, db_path=db_f)
        self.assertEqual(len(d_down), 1)
        d_rec = block12_chronicle.observe_state_deltas(services=svcs_ok, db_path=db_f)
        self.assertEqual(len(d_rec), 1)

        # SERVICE_DOWN should be auto-resolved by SERVICE_RECOVERED
        down_rows = [x for x in block12_chronicle.query_events(window="7d", db_path=db_f) if x["event_code"] == "SERVICE_DOWN"]
        self.assertEqual(len(down_rows), 1)
        self.assertTrue(down_rows[0]["resolved"])

        # 5. AI Context Pack & Humanized summary
        pack = block12_chronicle.build_ai_context_pack(window="7d", db_path=db_f)
        self.assertTrue(pack["ok"])
        self.assertIn("STATION FLIGHT RECORDER — AI DIAGNOSTIC PACK", pack["markdown"])
        self.assertIn("SELECTOR_DRIFT", pack["markdown"])
        self.assertEqual(pack["kpis"]["open_issues"], 1)  # only SELECTOR_DRIFT remains open
        self.assertEqual(pack["kpis"]["auto_heals"], 1)
        st = block12_chronicle.collect_block12_status(window="7d", db_path=db_f)
        self.assertEqual(st["block"], 12)
        self.assertEqual(st["humanized"]["cards"]["issues"]["chip"], "1 open")

    def test_block2_product_lock_and_grounded_prompt(self):
        import block2_ai

        p = block2_ai.build_product_locked_prompt(
            "Handheld smartphone eye-level in bright US kitchen",
            "En Costco pagas el doble por cuatro botes.",
        )
        self.assertIn("attached persona ingredient", p)
        self.assertIn("matte burgundy Rootation Berberine Gummies jar", p)
        self.assertIn("attached jar ingredient", p)
        self.assertIn("En Costco pagas el doble por cuatro botes.", p)

        lock_info = block2_ai.inspect_product_lock()
        self.assertTrue(lock_info["enforced"])
        self.assertEqual(lock_info["mode"], "FAIL_CLOSED_INGREDIENTS_ONLY")
        self.assertEqual(lock_info["jar_asset"], "01_Rootation_Jar_Official.jpg")

    def test_multipage_registry_and_crazy_lab_graduation(self):
        import pages_registry
        import block9_strategist

        pf = Path(self.tmp.name) / "pages.json"
        pages = pages_registry.load_pages(pf)
        self.assertEqual([p["page_key"] for p in pages], ["sofia", "carlos", "lupita"])
        active = pages_registry.get_active_pages(pf)
        self.assertEqual([p["page_key"] for p in active], ["sofia", "carlos"])

        # Enabling Lupita without asset_id fails closed; setting valid asset_id auto-enables
        bad = pages_registry.update_page("lupita", {"enabled": True}, pages_file=pf)
        self.assertFalse(bad["ok"])
        ok = pages_registry.update_page("lupita", {"asset_id": "1999888777666555"}, pages_file=pf)
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["page"]["enabled"])
        self.assertEqual(len(pages_registry.get_active_pages(pf)), 3)

        # Filename page inference
        self.assertEqual(pages_registry.infer_page_key_from_filename("EXP007_Carlos_Arm1_Costco100_Bio150.mp4"), "carlos")
        self.assertEqual(pages_registry.infer_page_key_from_filename("LUPITA_Lab_Telenovela.mp4"), "lupita")

        # Crazy Lab graduation promotes WINNING gene + creates Sofía & Carlos experiments
        go_f = Path(self.tmp.name) / "genes.json"
        ce_f = Path(self.tmp.name) / "exps.json"
        grad = block9_strategist.graduate_lab_winner(
            title="10 PM Fridge Ambush",
            hook="¡Mija, suelta ese pan dulce a las diez! Mejor toma dos gomitas.",
            angle="Midnight Fridge Ambush",
            gene_overrides_file=go_f,
            custom_exps_file=ce_f,
        )
        self.assertTrue(grad["ok"])
        self.assertTrue(grad["gene_id"].startswith("lab_graduated::"))
        self.assertIn("[Graduated -> Sofía]", grad["sofia_exp"]["title"])
        self.assertIn("[Graduated -> Carlos]", grad["carlos_exp"]["title"])

    def test_node_platform_and_pc_station_bridge(self):
        import node_platform
        import pc_station_bridge

        info = node_platform.platform_info()
        self.assertIn(info["device_type"], ("android", "pc_windows", "pc_mac", "pc_linux"))
        self.assertTrue(info["downloads_dir"])
        self.assertTrue(node_platform.read_pc_storage()["available"])
        ram = node_platform.read_pc_ram()
        self.assertTrue(ram["available"])
        self.assertGreater(ram["total_mb"], 256)
        batt = node_platform.read_pc_battery()
        self.assertTrue(batt["available"])

        # Bridge routing helpers
        self.assertEqual(pc_station_bridge._browser_from_pkg("com.brave.browser"), "brave")
        self.assertEqual(pc_station_bridge._browser_from_pkg("com.android.chrome"), "chrome")
        self.assertEqual(pc_station_bridge._pkg_for("chrome"), "com.android.chrome")
        self.assertEqual(pc_station_bridge._pkg_for("brave"), "com.brave.browser")

    def test_luhn_redacted_asset_id_fail_closed(self):
        import block3_closer

        sofia_aid = "1538603465993151"   # Luhn=False
        carlos_aid = "1503088536215663"  # Luhn=True -> redacted by Phone Station APK
        self.assertFalse(block3_closer.is_luhn_valid(sofia_aid))
        self.assertTrue(block3_closer.is_luhn_valid(carlos_aid))

        redacted_snap = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                {
                    "role": "input",
                    "resource_id": "url_bar",
                    "label": "business.facebook.com/latest/inbox/all?asset_id=[REDACTED_CARD]&mailbox_id=[REDACTED_CARD]&selected_",
                },
                {"role": "image", "label": "Seen by Ale Mayli at Sat 19:21"},
            ],
        }
        # Carlos (Luhn=True) passes cleanly on Luhn-redacted Business Suite URL
        self.assertEqual(block3_closer.verify_asset_id(redacted_snap, carlos_aid), carlos_aid)

        # Sofía (Luhn=False) MUST FAIL CLOSED on Luhn-redacted URL
        with self.assertRaises(block3_closer.CloserSafetyAbort):
            block3_closer.verify_asset_id(redacted_snap, sofia_aid)

        # Cross-page leak guard: if 'Seen by Sofía Bienestar' appears while expecting Carlos -> FAIL CLOSED
        cross_snap = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                {
                    "role": "input",
                    "resource_id": "url_bar",
                    "label": "business.facebook.com/latest/inbox/all?asset_id=[REDACTED_CARD]",
                },
                {"role": "image", "label": "Seen by Sofía Bienestar at Sat 19:21"},
            ],
        }
        with self.assertRaises(block3_closer.CloserSafetyAbort):
            block3_closer.verify_asset_id(cross_snap, carlos_aid)

        # url_matches_asset_id requires explicit note_navigated_asset_id for Luhn-redacted URLs
        redacted_url = "business.facebook.com/latest/inbox/facebook?asset_id=[REDACTED_CARD]"
        block3_closer.note_navigated_asset_id("")
        self.assertFalse(block3_closer.url_matches_asset_id(redacted_url, carlos_aid))
        block3_closer.note_navigated_asset_id(carlos_aid)
        self.assertTrue(block3_closer.url_matches_asset_id(redacted_url, carlos_aid))
        self.assertFalse(block3_closer.url_matches_asset_id(redacted_url, sofia_aid))

    def test_pc_tunnel_setup_and_wizard_status(self):
        import pc_tunnel_setup

        cfg_f = Path(self.tmp.name) / "pc_tunnel.json"
        saved = pc_tunnel_setup.save_tunnel_config(
            {
                "enabled": True,
                "mode": "socks5_proxy",
                "phone_transport": "tailscale",
                "proxy_host": "100.88.77.66",
                "proxy_port": 10808,
                "fail_closed": True,
            },
            cfg_file=cfg_f,
        )
        self.assertTrue(saved["enabled"])
        self.assertEqual(pc_tunnel_setup.build_proxy_url(saved), "socks5://100.88.77.66:10808")

        http_cfg = pc_tunnel_setup.save_tunnel_config({"mode": "http_proxy", "proxy_port": 8080}, cfg_file=cfg_f)
        self.assertEqual(pc_tunnel_setup.build_proxy_url(http_cfg), "http://100.88.77.66:8080")

        off_cfg = pc_tunnel_setup.save_tunnel_config({"enabled": False}, cfg_file=cfg_f)
        self.assertEqual(pc_tunnel_setup.build_proxy_url(off_cfg), "")

        st = pc_tunnel_setup.collect_setup_status(cfg_file=cfg_f)
        self.assertTrue(st["ok"])
        self.assertEqual(st["steps_total"], 4)
        for key in ("tunnel", "facebook", "flow", "ready"):
            self.assertIn("ok", st["steps"][key])
            self.assertIn("label", st["steps"][key])
            self.assertIn("detail", st["steps"][key])
        self.assertTrue(all("detail" in g and "command" in g for g in st["phone_guides"]))
        self.assertGreaterEqual(len(st["pages"]), 3)

    def test_sprint_a_hotfixes(self):
        import threading
        import time
        import block2_ai
        import block3_closer
        import block4_comments
        import block9_strategist

        # 1. RLock-safe is_brave_lock_held() works across threads
        self.assertFalse(block3_closer.is_brave_lock_held())
        held_seen = []
        ready = threading.Event()
        release = threading.Event()
        def _holder():
            with block3_closer._BRAVE_LOCK:
                ready.set()
                release.wait(timeout=3.0)
        t = threading.Thread(target=_holder)
        t.start()
        ready.wait(timeout=2.0)
        held_seen.append(block3_closer.is_brave_lock_held())
        release.set()
        t.join(timeout=2.0)
        self.assertEqual(held_seen, [True])
        self.assertFalse(block3_closer.is_brave_lock_held())

        # 2. Multi-turn objection reply within 24h is NOT silenced; plain thanks IS suppressed
        obj = block3_closer.score_buyer_lead("Maria Test", "No tengo tarjeta, ¿cómo pago en Amazon?", recently_sent=True)
        self.assertTrue(obj["needs_reply"])
        self.assertGreaterEqual(obj["score"], 80)
        thx = block3_closer.score_buyer_lead("Maria Test", "Muchas gracias!", recently_sent=True)
        self.assertFalse(thx["needs_reply"])

        # 3. Per-asset_id rate isolation & >12 buyers 24h dedup (no LIMIT 12 drop)
        db = Path(self.tmp.name) / "sprint_a_rates.db"
        conn = block3_closer.init_db(db)
        try:
            for i in range(15):
                conn.execute(
                    "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                    (time.time(), "direct_dm", "1538603465993151", f"Buyer {i}", "hola"),
                )
            conn.commit()
        finally:
            conn.close()
        r_sofia = block3_closer.get_rate_stats("direct_dm", db_path=db, asset_id="1538603465993151")
        r_carlos = block3_closer.get_rate_stats("direct_dm", db_path=db, asset_id="1503088536215663")
        self.assertEqual(len(r_sofia["recent_buyers_24h"]), 15)
        self.assertEqual(r_carlos["hr_count"], 0)
        self.assertTrue(r_carlos["allowed"])

        # 4. Expanded Block 4 hot keywords catch 'me interesa' / 'para qué sirve' for C2DM
        sc = block4_comments.score_comment("Chuy Hernandez", "Me interesa, para qué sirve?")
        self.assertTrue(sc["c2dm_eligible"])
        self.assertGreaterEqual(sc["score"], 65)

        # 5. Unified compliance regex blocks ozempic + enforces required_url
        ok_oz, errs_oz = block2_ai.lint_sofia_text("Mejor que ozempic en Amazon EE. UU. https://linktwin.co/slgfhg", require_amazon=True)
        self.assertFalse(ok_oz)
        ok_url, errs_url = block2_ai.lint_sofia_text(
            "Solo en Amazon EE. UU. 2 gomitas con la cena https://linktw.in/lpsneg",
            require_amazon=True,
            required_url="https://linktwin.co/slgfhg",
        )
        self.assertFalse(ok_url)

        # 6. Crazy Lab graduation NEVER leaks 67yo grandmother prompt into Sofía/Carlos
        go_f = Path(self.tmp.name) / "sa_genes.json"
        ce_f = Path(self.tmp.name) / "sa_exps.json"
        grad = block9_strategist.graduate_lab_winner(
            title="Pastillas Gigantes",
            hook="¡Mija, suelta esas pastillas de caballo!",
            angle="Telenovela",
            visual_prompt="67-year-old Mexican-American grandmother in cardigan",
            gene_overrides_file=go_f,
            custom_exps_file=ce_f,
        )
        self.assertTrue(grad["ok"])
        self.assertNotIn("67-year-old", grad["sofia_exp"]["visual_prompt"].lower())
        self.assertNotIn("grandmother", grad["carlos_exp"]["visual_prompt"].lower())

    def test_block13_profiles_overview_and_asset_allowlist(self):
        import block13_profiles

        pf = Path(self.tmp.name) / "b13_pages.json"
        ov = block13_profiles.collect_profiles_overview(pages_file=pf)
        self.assertTrue(ov["ok"])
        self.assertEqual(ov["summary"]["total_profiles"], 3)
        keys = [p["page_key"] for p in ov["profiles"]]
        self.assertEqual(keys, ["sofia", "carlos", "lupita"])
        for p in ov["profiles"]:
            self.assertIn("health", p)
            self.assertIn("metrics", p)
            self.assertIn("assets", p)
            self.assertIn("reels", p)
            self.assertIn(p["health"]["level"], ("ok", "warn", "fault"))

        # Strict path traversal & kind allowlist enforcement
        self.assertIsNone(block13_profiles.resolve_profile_asset("../etc/passwd", "avatar"))
        self.assertIsNone(block13_profiles.resolve_profile_asset("sofia", "../../etc/hosts"))
        self.assertIsNone(block13_profiles.resolve_profile_asset("sofia", "unknown_kind"))

    def test_lupita_isolated_links_multipage_insights_and_fleet(self):
        import json
        import block5_links
        import block8_insights
        import block11_fleet

        tmp = Path(self.tmp.name)
        links_f = tmp / "lupita_links.json"
        sync_f = tmp / "lupita_sync.json"
        own_f = tmp / "lupita_own.json"
        lt_f = tmp / "lupita_lt.json"
        sub_f = tmp / "lupita_sub.json"
        hlth_f = tmp / "lupita_hlth.json"

        links_f.write_text(json.dumps({
            "created": {
                "sofiabienestar-es-fb-bio": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=abc&aa_creativeid=lens_l_ncbdnyxcpr",
                "carlosrutinareal-es-fb-bio": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=abc&aa_creativeid=lens_l_carlos123",
                "donalupita-es-fb-bio": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=abc&aa_creativeid=lens_l_tt7b8n8xwc",
                "donalupita-es-fb-dm": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=abc&aa_creativeid=lens_l_n6pdr8nqsc",
            },
            "deeplinks": {
                "sofiabienestar-es-fb-bio": "https://linktw.in/lpsneg",
                "carlosrutinareal-es-fb-bio": "https://linktwin.co/slgfhg",
                "donalupita-es-fb-bio": "https://linktwin.co/zrpgtq",
                "donalupita-es-fb-dm": "https://linktwin.co/dfmzia",
            },
        }))
        lt_f.write_text(json.dumps({
            "ok": True,
            "synced_at_human": "12-06 20:55",
            "account": {"plan": "Paid", "unlimited": True, "period_total": 500, "url_count": 4},
            "slug_clicks": {"lpsneg": 400, "slgfhg": 20, "zrpgtq": 15, "dfmzia": 2},
            "geo": {"countries": {"United States": 430}, "us_pct_external": 98.0},
        }))

        reg = block5_links.build_link_registry(
            links_file=links_f,
            sync_file=sync_f,
            ownership_file=own_f,
            lt_cache_file=lt_f,
            subslugs_file=sub_f,
            health_file=hlth_f,
        )
        self.assertEqual(reg["totals"]["lupita_links_count"], 2)
        self.assertEqual(reg["totals"]["carlos_links_count"], 1)
        lup_bio = next(r for r in reg["links"] if r["name"] == "donalupita-es-fb-bio")
        self.assertEqual(lup_bio["page_key"], "lupita")
        self.assertTrue(lup_bio["is_lupita"])
        self.assertEqual(lup_bio["tier_label"], "150% Bio")
        self.assertEqual(lup_bio["creative_id"], "lens_l_tt7b8n8xwc")
        self.assertEqual(lup_bio["linktwin_clicks"], 15)
        # All 3 active personas' 150% Bio links sort to top 3
        top3 = {r["name"] for r in reg["links"][:3]}
        self.assertEqual(top3, {"sofiabienestar-es-fb-bio", "carlosrutinareal-es-fb-bio", "donalupita-es-fb-bio"})

        # Block 8 multi-page Meta insights aggregation (Sofía + Carlos + Doña Lupita)
        agg = block8_insights.aggregate_meta_insights_by_page({
            "sofia": {
                "ok": True, "page_key": "sofia", "page_name": "Sofía Bienestar",
                "views": 594200, "views_raw": "594.2K", "viewers": 309655,
                "views_3s": 222400, "views_3s_raw": "222.4K", "hold_3s_pct": 37.4,
                "watch_time": "47d 10h", "follows": 1600, "net_follows": 1560,
                "visits": 6100, "visits_raw": "6.1K", "interactions": 7500, "interactions_raw": "7.5K",
                "conversations": 75, "non_follower_pct": 99.0, "response_rate_pct": 80.5,
            },
            "carlos": {
                "ok": True, "page_key": "carlos", "page_name": "Carlos Rutina Real",
                "views": 5800, "views_raw": "5.8K", "viewers": 3400,
                "views_3s": 2100, "views_3s_raw": "2.1K", "hold_3s_pct": 36.2,
                "watch_time": "6h 10m", "follows": 40, "net_follows": 40,
                "visits": 120, "visits_raw": "120", "interactions": 150, "interactions_raw": "150",
                "conversations": 3, "non_follower_pct": 95.0, "response_rate_pct": 100.0,
            },
            "lupita": {
                "ok": False, "page_key": "lupita", "page_name": "Doña Lupita Sin Filtro",
                "views": 0, "views_raw": "0", "viewers": 0, "views_3s": 0,
                "follows": 0, "net_follows": 0, "visits": 0, "interactions": 0, "conversations": 0,
            },
        })
        self.assertTrue(agg["ok"])
        self.assertEqual(agg["views"], 600000)
        self.assertEqual(agg["views_raw"], "600.0K")
        self.assertEqual(agg["net_follows"], 1600)
        self.assertEqual(set(agg["pages_synced"]), {"sofia", "carlos", "lupita"})
        self.assertIn("lupita", agg["by_page"])

        # Block 11 Fleet Lupita blueprint + default slot carry isolated bio_link & asset_id
        lup_bp = next(b for b in block11_fleet.PERSONA_BLUEPRINTS if b["page_key"] == "lupita")
        self.assertEqual(lup_bp["bio_link"], "https://linktwin.co/zrpgtq")
        self.assertEqual(lup_bp["dm_link"], "https://linktwin.co/dfmzia")
        self.assertEqual(lup_bp["asset_id"], "1538148346050856")
        fleet_f = tmp / "lupita_fleet.json"
        b11 = block11_fleet.collect_block11_status(fleet_file=fleet_f)
        lup_slot = next(n for n in b11["nodes"] if n["page_key"] == "lupita")
        self.assertEqual(lup_slot["asset_id"], "1538148346050856")
        self.assertEqual(lup_slot["bio_link"], "https://linktwin.co/zrpgtq")

    def test_v262_audit_hardening_fixes(self):
        import time
        import block3_closer
        import block4_comments
        import block8_insights
        import block13_profiles

        # 1. Elisa Taborda >420-char auto-fit preserves exact 150% Bio URL cleanly
        long_reply = (
            "¡Hola Elisa! Qué alegría saludarte por aquí, amiga. "
            "Este suplemento diario sin azúcar de berberina con canela de Ceilán (2 gomitas con la cena) "
            "para apoyar tu rutina de bienestar se vende únicamente por Amazon EE. UU. por unos $32-$40 el frasco "
            "de 60 gomitas para un mes completo, y no vendemos por teléfono ni en farmacias locales. "
            "En Amazon aparece en inglés como Rootation Berberine Gummies para que la reconozcas fácil: https://linktw.in/lpsneg"
        )
        self.assertGreater(len(long_reply), 420)
        fitted = block3_closer.fit_reply_within_limit(long_reply, "https://linktw.in/lpsneg", max_chars=410)
        self.assertLessEqual(len(fitted), 410)
        self.assertIn("https://linktw.in/lpsneg", fitted)

        # 2. Elisa Saeinz post-send verification immune to static Search/placeholder inputs!
        post_els_with_search = [
            {"role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/all?asset_id=1538603465993151"},
            {"role": "input", "resource_id": "", "label": "Search"},
            {"role": "input", "resource_id": "", "label": "Reply in Messenger..."},
            {"role": "button", "resource_id": "", "label": "Send a Like"},
        ]
        ok_sent, meta = block3_closer.verify_dm_post_send(post_els_with_search, fitted, "https://linktw.in/lpsneg")
        self.assertTrue(ok_sent)
        self.assertTrue(meta["like_restored"])
        self.assertTrue(meta["composer_cleared"])

        # Fails closed if typed draft is STILL sitting in the composer!
        post_els_unsent = [
            {"role": "input", "resource_id": "", "label": fitted},
            {"role": "button", "resource_id": "", "label": "Send"},
        ]
        ok_unsent, meta_u = block3_closer.verify_dm_post_send(post_els_unsent, fitted, "https://linktw.in/lpsneg")
        self.assertFalse(ok_unsent)
        self.assertFalse(meta_u["composer_cleared"])

        # 3. Meta UI chrome ignored in Block 3 parse_active_thread & Block 4 score_comment
        noisy_snap = {
            "elements": [
                {"role": "text", "label": "Leads", "bounds": [200, 300, 400, 340]},
                {"role": "text", "label": "Message settings", "bounds": [200, 340, 400, 380]},
                {"role": "text", "label": "To-dos", "bounds": [200, 380, 400, 420]},
                {"role": "text", "label": "Ad replies", "bounds": [200, 420, 400, 460]},
                {"role": "text", "label": "Meta symbol Liked your Page. 18 hours ago", "bounds": [200, 460, 500, 500]},
                {"role": "text", "label": "Como lo consigo las gomitas?", "bounds": [200, 520, 600, 560]},
            ]
        }
        parsed_t = block3_closer.parse_active_thread(noisy_snap, "Sofía Bienestar")
        self.assertEqual(parsed_t["buyer_messages"], ["Como lo consigo las gomitas?"])

        chrome_c = block4_comments.score_comment("View information about identity badges", "Precio")
        self.assertEqual(chrome_c["tier"], "page")
        self.assertFalse(chrome_c["needs_reply"])

        # 4. Multi-page all_pages=True aggregation across Sofía + Carlos
        db_p = Path(self.tmp.name) / "v262_fleet.db"
        conn = block3_closer.init_db(db_p)
        now = time.time()
        conn.execute("INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)", (now, "direct_dm", "1538603465993151", "Ana", "hi",))
        conn.execute("INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)", (now, "direct_dm", "1503088536215663", "Luis", "hola",))
        conn.execute("INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)", (now, "public_comment", "1538603465993151", "Rosa", "2 gomitas",))
        conn.commit()
        conn.close()
        sof_only = block3_closer.get_rate_stats("direct_dm", db_path=db_p, asset_id="1538603465993151", all_pages=False)
        fleet_all = block3_closer.get_rate_stats("direct_dm", db_path=db_p, all_pages=True)
        self.assertEqual(sof_only["day_count"], 1)
        self.assertEqual(fleet_all["day_count"], 2)

        # 5. Block 8 per_account + Block 13 real public_day & Meta/Lens metrics
        b8 = block8_insights.collect_block8_status(db_path=db_p)
        self.assertIn("per_account", b8)
        self.assertEqual(b8["ops"]["dms_24h"], 2)
        self.assertEqual(b8["ops"]["public_24h"], 1)
        ov = block13_profiles.collect_profiles_overview(pages_file=Path(self.tmp.name) / "v262_pages.json")
        m0 = ov["profiles"][0]["metrics"]
        for k in ("public_hr", "public_day", "meta_views", "lens_sales_usd", "lens_orders", "lens_atc"):
            self.assertIn(k, m0)

    def test_block8_per_account_attribution_and_shares(self):
        import block8_insights

        pages = [
            {"page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": "1538603465993151", "enabled": True, "mode": "exploit", "audience": "US Hispanic Women 45+", "bio_link": "https://linktw.in/lpsneg"},
            {"page_key": "carlos", "page_name": "Carlos Rutina Real", "asset_id": "1503088536215663", "enabled": True, "mode": "exploit", "audience": "US Hispanic Men 45+", "bio_link": "https://linktwin.co/slgfhg"},
            {"page_key": "lupita", "page_name": "Doña Lupita Sin Filtro", "asset_id": "1538148346050856", "enabled": True, "mode": "crazy_lab", "audience": "Crazy Lab", "bio_link": "https://linktwin.co/zrpgtq"},
        ]
        meta = {
            "views": 620800,
            "by_page": {
                "sofia": {"views": 594200, "views_raw": "594.2K", "viewers": 309655, "views_3s": 222400, "hold_3s_pct": 37.4, "net_follows": 1560, "visits": 6100, "interactions": 7500, "conversations": 75, "response_rate_pct": 80.5},
                "carlos": {"views": 26600, "views_raw": "26.6K", "viewers": 18090, "views_3s": 9700, "hold_3s_pct": 36.5, "net_follows": 90, "visits": 477, "interactions": 257, "conversations": 14, "response_rate_pct": 14.3},
                "lupita": {"views": 0, "views_raw": "0", "viewers": 0, "views_3s": 0, "net_follows": 0, "visits": 0, "interactions": 0, "conversations": 0},
            },
        }
        b5 = {
            "geo": {"us_pct_external": 72.0},
            "links": [
                {"name": "sofiabienestar-es-fb-bio", "page_key": "sofia", "slug": "lpsneg", "placement": "bio", "linktwin_clicks": 396, "lens_clicks": 467, "added_to_cart": 65, "purchases": 15, "sales_usd": 684.84},
                {"name": "exp003-sofia-arm4", "page_key": "sofia", "slug": "lpsneg", "placement": "experiment", "linktwin_clicks": 396, "lens_clicks": 0, "added_to_cart": 0, "purchases": 0, "sales_usd": 0.0},
                {"name": "carlosrutinareal-es-fb-bio", "page_key": "carlos", "slug": "slgfhg", "placement": "bio", "linktwin_clicks": 22, "lens_clicks": 23, "added_to_cart": 0, "purchases": 0, "sales_usd": 0.0},
                {"name": "donalupita-es-fb-bio", "page_key": "lupita", "slug": "zrpgtq", "placement": "bio", "linktwin_clicks": 5, "lens_clicks": 0, "added_to_cart": 0, "purchases": 0, "sales_usd": 0.0},
            ],
        }
        db_p = Path(self.tmp.name) / "b8_attr.db"
        accs, shares = block8_insights.build_per_account_attribution(pages=pages, meta=meta, b5=b5, db_path=db_p)
        by_k = {a["page_key"]: a for a in accs}

        # Exact % shares and slug deduplication
        self.assertAlmostEqual(by_k["sofia"]["views_share_pct"], 95.7, places=1)
        self.assertAlmostEqual(by_k["carlos"]["views_share_pct"], 4.3, places=1)
        self.assertEqual(by_k["lupita"]["views_share_pct"], 0.0)
        self.assertEqual(by_k["sofia"]["linktwin_clicks"], 396)  # lpsneg deduped!
        self.assertEqual(by_k["sofia"]["sales_share_pct"], 100.0)
        self.assertGreater(by_k["sofia"]["epc_usd"], 1.0)
        self.assertAlmostEqual(by_k["carlos"]["visit_to_click_pct"], 4.6, places=1)
        self.assertEqual(by_k["sofia"]["status_chip"], "Cash Cow")
        self.assertEqual(by_k["carlos"]["status_chip"], "Inbox Bottleneck")
        self.assertEqual(by_k["lupita"]["status_chip"], "Launch Phase")
        self.assertEqual(shares["totals"]["views"], 620800)
        self.assertEqual(len(shares["views"]), 3)

    def test_quick_wins_bundle(self):
        import time
        from datetime import datetime, timedelta, timezone
        from unittest import mock
        import block3_closer
        import block4_comments
        import block6_factory
        import block7_publisher
        import block11_fleet

        # 1. Circadian Sleep Window (01:00-07:00 America/New_York)
        est_tz = timezone(timedelta(hours=-5))
        ts_0330_est = datetime(2026, 1, 15, 3, 30, tzinfo=est_tz).timestamp()
        ts_1400_est = datetime(2026, 1, 15, 14, 0, tzinfo=est_tz).timestamp()
        self.assertTrue(block3_closer.is_us_sleep_window(ts_0330_est))
        self.assertFalse(block3_closer.is_us_sleep_window(ts_1400_est))
        self.assertTrue(block3_closer.DEFAULT_AUTO_CONFIG["circadian_sleep_enabled"])
        self.assertTrue(block4_comments.DEFAULT_AUTO_CONFIG["circadian_sleep_enabled"])

        # 2. Messenger right-aligned outbound bubble detection
        thread_snap = {
            "elements": [
                {"role": "text", "label": "Hola, precio?", "bounds": [190, 420, 480, 470]},
                {"role": "text", "label": "Claro, con gusto te ayudo!", "bounds": [560, 500, 960, 550]},
                {"role": "text", "label": "Como lo tomo?", "bounds": [200, 580, 520, 620]},
            ]
        }
        parsed = block3_closer.parse_active_thread(thread_snap, "Sofía Bienestar")
        self.assertEqual(parsed["page_messages"], ["Claro, con gusto te ayudo!"])
        self.assertEqual(parsed["buyer_messages"], ["Hola, precio?", "Como lo tomo?"])

        # 3. Parallel fleet probing preserves original node order
        fleet_file = Path(self.tmp.name) / "fleet_parallel.json"
        nodes_in = [
            {"id": f"node-{i}", "name": f"Node {i}", "url": f"http://100.64.0.{i}:19840", "status": "offline"}
            for i in range(1, 11)
        ]
        block11_fleet.save_fleet(nodes_in, fleet_file)

        def _fake_probe(node):
            if node["id"] in ("node-2", "node-7"):
                time.sleep(0.03)
            return {**node, "status": "online", "latency_ms": 5.0, "last_checked": time.time()}

        with mock.patch.object(block11_fleet, "probe_node_health", side_effect=_fake_probe):
            res_fleet = block11_fleet.probe_all_fleet_nodes(fleet_file=fleet_file)
        self.assertTrue(res_fleet["ok"])
        self.assertEqual(res_fleet["online"], 10)
        self.assertEqual([n["id"] for n in res_fleet["nodes"]], [f"node-{i}" for i in range(1, 11)])

        # 4. server.py cross-origin Origin rejection helper
        self.assertTrue(server.is_allowed_post_origin(None, "100.64.0.1:19840"))
        self.assertTrue(server.is_allowed_post_origin("", "100.64.0.1:19840"))
        self.assertTrue(server.is_allowed_post_origin("http://localhost:19840", "100.64.0.1:19840"))
        self.assertTrue(server.is_allowed_post_origin("http://127.0.0.1:19840", "100.64.0.1:19840"))
        self.assertTrue(server.is_allowed_post_origin("https://s20fe.tail1234.ts.net", "s20fe.tail1234.ts.net"))
        self.assertTrue(server.is_allowed_post_origin("http://100.64.0.1:19840", "100.64.0.1:19840"))
        self.assertFalse(server.is_allowed_post_origin("https://evil.example.com", "100.64.0.1:19840"))
        self.assertFalse(server.is_allowed_post_origin("null", "100.64.0.1:19840"))

        # 5. Block 4 C2DM modal scoping rejects author name outside modal bounds
        fake_els = [
            {"ref": "1", "role": "button", "label": "Send message", "bounds": [600, 180, 750, 210]},
            {"ref": "2", "role": "text", "label": "Maria Lopez", "bounds": [500, 120, 650, 150]},
            {"ref": "3", "role": "text", "label": "Reply in Messenger", "bounds": [300, 400, 560, 440]},
            {"ref": "4", "role": "text", "label": "Another Person", "bounds": [300, 460, 560, 495]},
            {"ref": "5", "role": "input", "label": "Write a message", "bounds": [300, 520, 760, 620]},
            {"ref": "6", "role": "button", "label": "Send Message", "bounds": [620, 660, 760, 700]},
        ]
        with mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=({"ok": True}, "1538603465993151", {"c2dm_ref": "@1"})), \
             mock.patch.object(block4_comments, "_http_json", return_value=(True, 200, 5.0, {"ok": True})), \
             mock.patch.object(block4_comments, "_snap_comments_page", return_value={"ok": True, "package": block4_comments.BRAVE_PKG, "elements": fake_els}), \
             mock.patch.object(block4_comments, "get_comment_rates", return_value={"c2dm": {"allowed": True, "hr_count": 0, "day_count": 0}}):
            c2_res = block4_comments.send_c2dm_private_reply(
                "Maria Lopez",
                "Hola Maria, en Amazon EE. UU. tienes el frasco aqui: https://linktw.in/lpsneg",
            )
        self.assertFalse(c2_res["sent"])
        self.assertIn("HEADER-LOCK ABORT", c2_res["error"])

        # 6. Block 6 ambient source & Block 7 staged cleanup safety
        self.assertIn("anoisesrc", block6_factory.broll_ambient_audio_source())
        dl_dir = Path(self.tmp.name) / "dl"
        ready_dir = Path(self.tmp.name) / "ready_to_post"
        dl_dir.mkdir(parents=True, exist_ok=True)
        ready_dir.mkdir(parents=True, exist_ok=True)
        (dl_dir / "CARLOS_Reel_01.mp4").write_bytes(b"staged")
        (ready_dir / "CARLOS_Reel_01.mp4").write_bytes(b"master")
        with mock.patch.object(block7_publisher, "DOWNLOADS_DIR", dl_dir), \
             mock.patch.object(block6_factory, "READY_DIR", ready_dir):
            self.assertTrue(block7_publisher._cleanup_staged_download("CARLOS_Reel_01.mp4"))
            self.assertFalse(block7_publisher._cleanup_staged_download("../ready_to_post/CARLOS_Reel_01.mp4"))
        self.assertFalse((dl_dir / "CARLOS_Reel_01.mp4").exists())
        self.assertTrue((ready_dir / "CARLOS_Reel_01.mp4").exists())

    def test_v272_zero_click_verify_and_lens_same_day_views(self):
        import block5_links
        import block8_insights

        slug_urls = {
            "zrpgtq": {
                "id": 9733491,
                "shorturl": "https://linktwin.co/zrpgtq",
                "longurl": "https://www.amazon.com/dp/B0GSP9ZCBF?maas=x&aa_creativeid=lens_l_tt7b8n8xwc",
                "clicks": 5,
            }
        }
        ok_res = block5_links.verify_shortlink_via_api(
            "https://linktwin.co/zrpgtq",
            slug_urls,
            expected_creative_id="lens_l_tt7b8n8xwc",
        )
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["method"], "linktwin_api_zero_click")

        bad_dom = block5_links.verify_shortlink_via_api("https://linktw.in/zrpgtq", slug_urls)
        self.assertFalse(bad_dom["ok"])
        self.assertIn("Domain mismatch", bad_dom["error"])

        bad_cid = block5_links.verify_shortlink_via_api(
            "https://linktwin.co/zrpgtq",
            slug_urls,
            expected_creative_id="lens_l_ncbdnyxcpr",
        )
        self.assertFalse(bad_cid["ok"])
        self.assertIn("creative_id", bad_cid["error"])

        pages = [
            {"page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": "1538603465993151", "enabled": True, "mode": "exploit", "bio_link": "https://linktw.in/lpsneg"},
            {"page_key": "lupita", "page_name": "Doña Lupita Sin Filtro", "asset_id": "1538148346050856", "enabled": True, "mode": "crazy_lab", "bio_link": "https://linktwin.co/zrpgtq"},
        ]
        meta = {
            "views": 594200,
            "by_page": {
                "sofia": {"views": 594200, "views_raw": "594.2K"},
                "lupita": {"views": 0, "views_raw": "0"},
            },
        }
        lens_accounts = {
            "sofia": {"views_30d": 595400, "followers": 1600, "videos_30d": 11, "connected": True},
            "lupita": {"views_30d": 39, "followers": 0, "videos_30d": 1, "connected": True},
        }
        accs, shares = block8_insights.build_per_account_attribution(
            pages=pages,
            meta=meta,
            b5={"links": [], "geo": {}},
            lens_accounts=lens_accounts,
            db_path=Path(self.tmp.name) / "v272.db",
        )
        by_k = {a["page_key"]: a for a in accs}
        self.assertEqual(by_k["sofia"]["views"], 594200)
        self.assertEqual(by_k["sofia"]["views_source"], "meta_28d")
        self.assertEqual(by_k["lupita"]["views"], 39)
        self.assertEqual(by_k["lupita"]["views_raw"], "39")
        self.assertEqual(by_k["lupita"]["views_source"], "lens_realtime")
        self.assertEqual(by_k["lupita"]["status_chip"], "Live Debut")
        self.assertEqual(shares["totals"]["views"], 594239)


if __name__ == "__main__":
    unittest.main()
