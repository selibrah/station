#!/usr/bin/env python3
"""Unit tests for Phone #2 3-Persona Cast, Daily-Life Sitcom Engine, Custom Roster Isolation & 720p Calibration."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import block2_ai
import block3_closer
import block5_links
import block9_strategist
import pages_registry


class TestPhone2CastAndDailyLife(unittest.TestCase):
    def test_01_all_daily_life_episodes_pass_flow_lint(self):
        for pk in ("elena", "hector", "marisol", "sofia"):
            eps = block9_strategist.DAILY_LIFE_EPISODES.get(pk) or []
            self.assertGreaterEqual(len(eps), 2, f"Expected episodes for {pk}")
            for ep in eps:
                lint = block2_ai.lint_flow_prompt(
                    spoken_line=ep["spoken_line"],
                    visual_prompt=ep["visual_prompt"],
                    role="hook",
                )
                self.assertTrue(
                    lint.get("ok"),
                    f"Episode {ep['episode_id']} failed Flow lint: {lint}",
                )

    def test_02_andromeda_set_rotation_never_repeats_consecutive_set(self):
        ep1 = block9_strategist.pick_daily_life_episode("elena", recent_episode_ids=[], recent_set_ids=[])
        self.assertIsNotNone(ep1)
        ep2 = block9_strategist.pick_daily_life_episode(
            "elena",
            recent_episode_ids=[ep1["episode_id"]],
            recent_set_ids=[ep1["set_id"]],
        )
        self.assertIsNotNone(ep2)
        self.assertNotEqual(ep1["set_id"], ep2["set_id"])
        self.assertNotEqual(ep1["episode_id"], ep2["episode_id"])

    def test_03_daily_life_prompt_locks_persona_without_forcing_jar(self):
        for pk, expected_token in (
            ("elena", "06_Persona_Elena_ES.jpg"),
            ("hector", "07_Persona_Hector_ES.jpg"),
            ("marisol", "08_Persona_Marisol_ES.jpg"),
        ):
            self.assertEqual(block2_ai.PERSONA_FLOW_ASSETS.get(pk), expected_token)
            p_dl = block2_ai.build_product_locked_prompt(
                "Handheld selfie in parked car at dusk.",
                "Salir de un turno de doce horas y quedarte muda diez minutos en el carro.",
                page_key=pk,
                include_jar=False,
            )
            self.assertIn("attached persona ingredient", p_dl.lower())
            self.assertNotIn("rootation", p_dl.lower())
            p_jar = block2_ai.build_product_locked_prompt(
                "Kitchen counter morning light.",
                "Dos gomitas ricas y listo.",
                page_key=pk,
                include_jar=True,
            )
            self.assertIn("rootation", p_jar.lower())

    def test_04_custom_roster_isolation_and_aggressive_cap(self):
        with tempfile.TemporaryDirectory() as td:
            pf = Path(td) / "pages_registry.json"
            phone2_pages = [
                {
                    "page_key": "elena",
                    "page_name": "Elena En Turno",
                    "asset_id": "1486844127846637",
                    "page_id": "61597200906595",
                    "bio_link": "https://linktwin.co/npgjdi",
                    "dm_link": "https://linktwin.co/npgjdi",
                    "enabled": True,
                    "experiment_arm": "control",
                    "daily_life_ratio": 0.67,
                    "daily_reel_cap": 3,
                },
                {
                    "page_key": "marisol",
                    "page_name": "Marisol Al Día",
                    "asset_id": "",
                    "page_id": "",
                    "bio_link": "https://linktwin.co/eluxqf",
                    "dm_link": "https://linktwin.co/eluxqf",
                    "enabled": False,
                    "experiment_arm": "aggressive",
                    "daily_life_ratio": 0.67,
                    "daily_reel_cap": 10,
                },
            ]
            pf.write_text(json.dumps(phone2_pages), encoding="utf-8")
            old = os.environ.get("NODE_CONTROL_CUSTOM_ROSTER")
            os.environ["NODE_CONTROL_CUSTOM_ROSTER"] = "1"
            try:
                loaded = pages_registry.load_pages(pf)
                keys = [p["page_key"] for p in loaded]
                self.assertEqual(keys, ["elena", "marisol"])
                self.assertNotIn("sofia", keys)

                res_ok = pages_registry.update_page("marisol", {"daily_reel_cap": 10, "experiment_arm": "aggressive"}, pages_file=pf)
                self.assertTrue(res_ok["ok"])
                self.assertEqual(res_ok["page"]["daily_reel_cap"], 10)

                res_ctrl = pages_registry.update_page("elena", {"daily_reel_cap": 10}, pages_file=pf)
                self.assertTrue(res_ctrl["ok"])
                self.assertEqual(res_ctrl["page"]["daily_reel_cap"], 6)
            finally:
                if old is None:
                    os.environ.pop("NODE_CONTROL_CUSTOM_ROSTER", None)
                else:
                    os.environ["NODE_CONTROL_CUSTOM_ROSTER"] = old

    def test_05_canonical_phone2_bio_links_registered(self):
        self.assertEqual(block5_links.CANONICAL_PAGE_BIO_URLS.get("elena"), "https://linktwin.co/npgjdi")
        self.assertEqual(block5_links.CANONICAL_PAGE_BIO_URLS.get("hector"), "https://linktwin.co/cmgowu")
        self.assertEqual(block5_links.CANONICAL_PAGE_BIO_URLS.get("marisol"), "https://linktwin.co/eluxqf")

    def test_06_parse_active_thread_720p_redmi13c_calibration(self):
        snap_720 = {
            "elements": [
                {"ref": "e1", "role": "button", "label": "Rosa Gomez", "bounds": [70, 290, 320, 340]},
                {"ref": "e2", "role": "text", "label": "Maria Perez", "bounds": [360, 175, 540, 210]},
                {"ref": "e3", "role": "text", "label": "Hola Elena donde consigo las gomitas?", "bounds": [365, 520, 660, 580]},
                {"ref": "e4", "role": "input", "label": "Reply in Messenger...", "bounds": [360, 1180, 680, 1250]},
                {"ref": "e5", "role": "button", "label": "Send", "bounds": [640, 1270, 700, 1320]},
            ]
        }
        parsed = block3_closer.parse_active_thread(snap_720, "Elena En Turno")
        self.assertIn("Maria Perez", parsed.get("header_candidates") or [])
        self.assertEqual(parsed.get("reply_ref"), "@e4")
        self.assertTrue(any("donde consigo" in m.lower() for m in (parsed.get("buyer_messages") or [])))

    def test_07_should_pick_daily_life_slot_uses_tournament_log_cleanly(self):
        self.assertTrue(block9_strategist.should_pick_daily_life_slot("elena", 0.67))
        self.assertFalse(block9_strategist.should_pick_daily_life_slot("elena", 0.0))

    def test_08_find_flow_more_button_720p_and_1080p(self):
        # Exact Phone #2 Redmi 13C (720x1600) Flow video edit toolbar
        els_720 = [
            {"ref": "e3", "role": "button", "label": "Show asset info", "bounds": [360, 110, 428, 178]},
            {"ref": "e4", "role": "button", "label": "", "bounds": [444, 110, 512, 178]},
            {"ref": "e5", "role": "button", "label": "Show/hide history", "bounds": [528, 110, 596, 178]},
            {"ref": "e6", "role": "button", "label": "Done editing", "bounds": [612, 110, 680, 178]},
            {"ref": "e8", "role": "button", "label": "", "bounds": [504, 244, 574, 312]},
        ]
        self.assertEqual(block2_ai._find_flow_more_button(els_720), "@e4")

        # Exact Phone #1 Galaxy S20 FE (1080x2400) toolbar
        els_1080 = [
            {"ref": "e3", "role": "button", "label": "Show asset info", "bounds": [540, 160, 640, 260]},
            {"ref": "e4", "role": "button", "label": "", "bounds": [670, 160, 770, 260]},
            {"ref": "e5", "role": "button", "label": "Show/hide history", "bounds": [800, 160, 900, 260]},
            {"ref": "e20", "role": "button", "label": "Chrome", "bounds": [920, 2200, 1080, 2400]},
        ]
        self.assertEqual(block2_ai._find_flow_more_button(els_1080), "@e4")

        # Proportional fallback when anchor labels are absent
        els_fallback_720 = [
            {"ref": "e4", "role": "button", "label": "", "bounds": [444, 110, 512, 178]},
            {"ref": "e20", "role": "button", "label": "Bottom", "bounds": [0, 1450, 720, 1600]},
        ]
        self.assertEqual(block2_ai._find_flow_more_button(els_fallback_720), "@e4")

    def test_09_daily_life_4s_sentinel_qa_and_organic_caption_ftc_rule(self):
        import block6_factory
        import block7_publisher

        # 4.1s pure Daily Life clip passes Sentinel QA; 3.0s still fails
        qa_4s = block6_factory.evaluate_reel_qa(
            {"width": 1080, "height": 1920, "is_9_16": True, "duration_sec": 4.1, "has_audio": True},
            lufs=-14.5,
        )
        self.assertTrue(qa_4s["passed"])
        qa_3s = block6_factory.evaluate_reel_qa(
            {"width": 1080, "height": 1920, "is_9_16": True, "duration_sec": 3.0, "has_audio": True},
            lufs=-14.5,
        )
        self.assertFalse(qa_3s["passed"])

        # Pure organic Daily Life caption (0 product/link mentions) allowed without #ad
        ok_org, errs_org, _ = block7_publisher.lint_reel_caption(
            "Dime que no soy la única que almuerza café helado en días ocupados ☕😅",
            require_ad_disclosure=False,
        )
        self.assertTrue(ok_org, errs_org)

        # Commercial mention STILL triggers FTC check
        self.assertTrue(bool(block7_publisher._COMMERCIAL_MENTION_RE.search("Mira mis gomitas de berberina en bio")))
        self.assertTrue(bool(block7_publisher._COMMERCIAL_MENTION_RE.search("Cómpralas hoy mismo en Amazon")))
        self.assertFalse(bool(block7_publisher._COMMERCIAL_MENTION_RE.search("Dime que no soy la única que almuerza café helado")))
        self.assertFalse(bool(block7_publisher._COMMERCIAL_MENTION_RE.search("Día de tienda #TJMaxx #Compras #LatinaEnUSA")))

    def test_10_every_daily_life_episode_passes_organic_ftc_preflight_without_false_positive(self):
        """Regression for Marisol 12-10 05:46Z: no DailyLife episode caption may collide with _COMMERCIAL_MENTION_RE."""
        import block7_publisher
        for pk, episodes in block9_strategist.DAILY_LIFE_EPISODES.items():
            for ep in episodes:
                cap = str(ep.get("caption") or "").strip()
                self.assertTrue(cap, f"Empty caption on {pk}/{ep.get('episode_id')}")
                matched = block7_publisher._COMMERCIAL_MENTION_RE.findall(cap)
                self.assertEqual(
                    matched,
                    [],
                    f"DailyLife episode {pk}/{ep.get('episode_id')} collided with _COMMERCIAL_MENTION_RE ({matched}): {cap}",
                )
                ok, errs, _ = block7_publisher.lint_reel_caption(cap, require_ad_disclosure=False)
                self.assertTrue(ok, f"DailyLife episode {pk}/{ep.get('episode_id')} failed organic lint: {errs}")


if __name__ == "__main__":
    unittest.main()
