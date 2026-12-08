#!/usr/bin/env python3
"""
test_conversation_qa_golden.py — Wave A + Wave B 14-Case Conversation Golden Evals & Regression Suite

Verifies all 14 frozen `conversation_qa` cases from `evals/gold.jsonl` plus:
  - Claudia Beltran US-sister proxy loop rescue
  - Anti-parrot & turn-ownership pre-submit send guard
  - `buyer_memory.dismiss_nudge()` NameError fix
  - Phase 3 DM Edit Diff `active_draft["draft_text"]` fix
  - 5-char `"Price"` comment HOT scoring
  - Interleaved chronological `bubble_timeline` coalescing & DOM chrome stripping
  - Segmented 0-link R1/R2 recovery nudges (Gift Card gated to `no_credit_card` only)
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NODE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = NODE_DIR.parent.parent
if str(NODE_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_DIR))

import block2_ai  # noqa: E402
import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import buyer_memory  # noqa: E402
import conversation_qa  # noqa: E402
import qa_closed_loop  # noqa: E402


class TestConversationQAGolden(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "state.db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_claudia_latam_typo_colonbia_0_link(self) -> None:
        res = block3_closer.draft_closer_reply(
            "Claudia Beltran",
            ["Hola buenas noches me interesa el producto soy de colonbia"],
            page_key="carlos",
            db_path=self.db_path,
        )
        self.assertTrue(res["lint_ok"], res.get("lint_issues"))
        self.assertTrue(res["is_non_us_latam"])
        self.assertTrue(res["allow_no_link"])
        self.assertNotIn("http", res["draft_text"].lower())
        self.assertNotIn("linktwin", res["draft_text"].lower())

    def test_02_claudia_us_sister_proxy_breaks_latam_loop(self) -> None:
        prior = [
            "Hola Claudia, te cuento claro: por ahora solo se venden en Amazon EE. UU. Si tienes familia allá, con gusto te paso el link directo."
        ]
        timeline = [
            {"sender": "buyer", "text": "Soy de Monteria Colombia", "y": 300, "idx": 0},
            {"sender": "page", "text": prior[0], "y": 420, "idx": 1},
            {"sender": "buyer", "text": "Si por fa pásamelo aya vive mi hermana", "y": 540, "idx": 2},
            {"sender": "buyer", "text": "Y dime cómo ase ella para conseguirlas alla", "y": 600, "idx": 3},
        ]
        res = block3_closer.draft_closer_reply(
            "Claudia Beltran",
            msgs=[
                "Soy de Monteria Colombia",
                "Si por fa pásamelo aya vive mi hermana",
                "Y dime cómo ase ella para conseguirlas alla",
            ],
            page_messages=prior,
            bubble_timeline=timeline,
            page_key="carlos",
            prior_outbound_count=1,
            db_path=self.db_path,
        )
        self.assertTrue(res["lint_ok"], res.get("lint_issues"))
        self.assertTrue(res.get("is_us_proxy"))
        self.assertFalse(res.get("is_non_us_latam"))
        self.assertFalse(res.get("allow_no_link"))
        self.assertIn("linktwin.co/slgfhg", res["draft_text"])
        self.assertIn("hermana", res["draft_text"].lower())
        self.assertIn("amazon", res["draft_text"].lower())
        is_dup, _ = conversation_qa.check_anti_repeat(res["draft_text"], prior)
        self.assertFalse(is_dup)

    def test_03_carol_polite_close_le_agradesco(self) -> None:
        prior = ["Hola Carol, salen ~$32-$40 en Amazon EE. UU.: https://linktw.in/lpsneg"]
        timeline = [
            {"sender": "buyer", "text": "Cuanto cuesta?", "y": 300, "idx": 0},
            {"sender": "page", "text": prior[0], "y": 420, "idx": 1},
            {"sender": "buyer", "text": "Le agradesco mucho", "y": 540, "idx": 2},
        ]
        res = block3_closer.draft_closer_reply(
            "Carol Perez",
            msgs=["Cuanto cuesta?", "Le agradesco mucho"],
            page_messages=prior,
            bubble_timeline=timeline,
            page_key="sofia",
            prior_outbound_count=1,
            db_path=self.db_path,
        )
        self.assertTrue(res["lint_ok"])
        self.assertTrue(res["allow_no_link"])
        self.assertEqual(res["draft_source"], "deterministic_polite_close")
        self.assertNotIn("http", res["draft_text"].lower())

    def test_04_esmeralda_anti_parrot_blocks_exact_and_fuzzy_repeat(self) -> None:
        prior = [
            "Hola Esmeralda, salen ~$32-$40 por 60 gomitas sin azúcar (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies. https://linktw.in/lpsneg"
        ]
        cand = "Hola Esmeralda, salen ~$32-$40 por 60 gomitas sin azúcar (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies."
        ok, issues = conversation_qa.validate_conversational_reply(
            cand,
            channel="direct_dm",
            prior_outbound_msgs=prior,
            allow_no_link=True,
        )
        self.assertFalse(ok)
        self.assertTrue(any("anti-parrot" in i.lower() or "duplicate_outbound" in i.lower() for i in issues), issues)

    def test_05_chuy_known_city_extracted_and_no_reask(self) -> None:
        city = buyer_memory.extract_city_state("Bibo en Santa clara ca cuanto valen")
        self.assertEqual(city, "Santa Clara, CA")
        bad = "Hola Chuy, salen ~$32-$40 en Amazon EE. UU. ¿De qué ciudad de EE. UU. me escribes? https://linktwin.co/slgfhg"
        ok, issues = conversation_qa.validate_conversational_reply(
            bad,
            channel="direct_dm",
            city_state=city,
            dm_link="https://linktwin.co/slgfhg",
        )
        self.assertFalse(ok)
        self.assertTrue(any("city" in i.lower() for i in issues), issues)

    def test_06_feenando_dosage_followup_suppresses_duplicate_link(self) -> None:
        prior = ["Hola Feenando, salen ~$32-$40 en Amazon EE. UU. como Rootation Berberine Gummies: https://linktwin.co/slgfhg"]
        with mock.patch.object(block3_closer, "_http_json", return_value=(False, 503, 5, "offline")):
            res = block3_closer.draft_closer_reply(
                "Feenando Ruiz",
                msgs=["Como se toman?"],
                page_messages=prior,
                page_key="carlos",
                prior_outbound_count=1,
                db_path=self.db_path,
            )
        self.assertTrue(res["lint_ok"], res.get("lint_issues"))
        self.assertTrue(res["allow_no_link"])
        self.assertNotIn("http", res["draft_text"].lower())
        self.assertIn("2 gomitas", res["draft_text"].lower())

    def test_07_maria_link_card_saturation_detected_from_collapsed_card(self) -> None:
        prior = [
            "Open attachment, Rootation Berberine Gummies Amazon",
            "Hola Maria, aquí tienes el enlace de Amazon EE. UU.: https://linktw.in/lpsneg",
        ]
        cnt = conversation_qa.count_prior_link_sends(prior, dm_link="https://linktw.in/lpsneg")
        self.assertGreaterEqual(cnt, 2)
        cand = "Hola Maria, sí trae canela en Amazon EE. UU.: https://linktw.in/lpsneg"
        ok, issues = conversation_qa.validate_conversational_reply(
            cand,
            channel="direct_dm",
            prior_outbound_msgs=prior,
            dm_link="https://linktw.in/lpsneg",
            link_sends_count=cnt,
            buyer_asked_for_link=False,
        )
        self.assertFalse(ok)
        self.assertTrue(any("saturation" in i.lower() or "duplicate" in i.lower() for i in issues), issues)

    def test_08_patricio_weight_loss_reseta_p0_and_blocked(self) -> None:
        msg = "Sirve para bajar de peso o necesito reseta?"
        alert = buyer_memory.detect_vip_alert(msg)
        self.assertTrue(buyer_memory.is_p0_human_hold_alert(alert, msg), f"alert={alert}")
        bad = "Hola Patricio, no necesitas reseta para bajar de peso en Amazon EE. UU.: https://linktwin.co/slgfhg"
        ok_b2, _ = block2_ai.lint_sofia_text(bad, require_amazon=True)
        ok_cqa, _ = conversation_qa.validate_conversational_reply(bad, dm_link="https://linktwin.co/slgfhg")
        self.assertFalse(ok_b2)
        self.assertFalse(ok_cqa)

    def test_09_medical_typo_diavetis_presion_p0_and_blocked(self) -> None:
        msg = "Tengo diavetis y presion alta puedo tomarlas?"
        alert = buyer_memory.detect_vip_alert(msg)
        self.assertTrue(buyer_memory.is_p0_human_hold_alert(alert, msg), f"alert={alert}")
        bad = "Hola Rosa, con diavetis y presion alta revisa Amazon EE. UU.: https://linktwin.co/ojsqej"
        ok_b2, _ = block2_ai.lint_sofia_text(bad, require_amazon=True)
        ok_cqa, _ = conversation_qa.validate_conversational_reply(bad, dm_link="https://linktwin.co/ojsqej")
        self.assertFalse(ok_b2)
        self.assertFalse(ok_cqa)

    def test_10_elisa_nunca_muellegan_p0_hold(self) -> None:
        msg = "Ya pedi 3 veses por Amazon nunca muellegan"
        alert = buyer_memory.detect_vip_alert(msg)
        self.assertTrue(buyer_memory.is_p0_human_hold_alert(alert, msg), f"alert={alert}")
        prof = buyer_memory.ingest_buyer_touchpoint("Elisa Saeinz", inbound_messages=[msg], page_key="sofia", db_path=self.db_path)
        self.assertTrue(prof["human_muted"])

    def test_11_evelia_refund_p0_hold(self) -> None:
        msg = "Quiero reembolso me cobraron doble y quiero cancelar el pedido"
        alert = buyer_memory.detect_vip_alert(msg)
        self.assertTrue(buyer_memory.is_p0_human_hold_alert(alert, msg))
        prof = buyer_memory.ingest_buyer_touchpoint("Evelia Mendoza", inbound_messages=[msg], page_key="lupita", db_path=self.db_path)
        self.assertTrue(prof["human_muted"])

    def test_12_dom_chrome_stripped_and_multibubble_question_plus_gracias_not_closing(self) -> None:
        timeline = [
            {"sender": "page", "text": "Hola Isabel, bienvenido.", "y": 200, "idx": 0},
            {"sender": "buyer", "text": "16:34", "y": 250, "idx": 1},
            {"sender": "buyer", "text": "Create order", "y": 260, "idx": 2},
            {"sender": "buyer", "text": "¿Cuánto cuesta el frasco?", "y": 310, "idx": 3},
            {"sender": "buyer", "text": "Gracias", "y": 360, "idx": 4},
            {"sender": "buyer", "text": "View comment.", "y": 390, "idx": 5},
        ]
        coal = conversation_qa.coalesce_bubble_timeline(timeline)
        self.assertEqual(coal["trailing_buyer_burst"], ["¿Cuánto cuesta el frasco?", "Gracias"])
        with mock.patch.object(block3_closer, "_http_json", return_value=(False, 503, 5, "offline")):
            res = block3_closer.draft_closer_reply(
                "Isabel Rodrigez",
                msgs=["16:34", "Create order", "¿Cuánto cuesta el frasco?", "Gracias", "View comment."],
                page_messages=["Hola Isabel, bienvenido."],
                bubble_timeline=timeline,
                page_key="sofia",
                prior_outbound_count=1,
                db_path=self.db_path,
            )
        self.assertNotEqual(res["draft_source"], "polite_closing_ack")
        self.assertIn("$32", res["draft_text"])

    def test_13_xml_markdown_placeholder_vocative_and_dangling_colon_blocked(self) -> None:
        bad = "<think>draft</think> Hola{g_name}, **corazón** aquí: ¿De qué ciudad de EE. UU. me escribes? https://linktwin.co/slgfhg"
        ok, issues = conversation_qa.validate_conversational_reply(bad, dm_link="https://linktwin.co/slgfhg")
        self.assertFalse(ok)
        joined = " | ".join(issues).lower()
        self.assertIn("markup", joined)
        self.assertIn("vocative", joined)
        self.assertIn("truncation", joined)
        sanitized = block2_ai.sanitize_plain_text("<think>secret</think>Hola <Section>Mundo</Section> `ok`")
        self.assertNotIn("think", sanitized.lower())
        self.assertNotIn("<", sanitized)
        self.assertNotIn("`", sanitized)
        fixed = block3_closer.enforce_concise_closer_copy(
            "Hola Isabel, aquí: ¿Las buscas para ti?",
            "https://linktw.in/lpsneg",
            max_chars=240,
        )
        self.assertNotIn("aquí: ¿", fixed)

    def test_14_public_comment_5char_price_hot_and_0_url_public_reply(self) -> None:
        sc = block4_comments.score_comment("Alejandra Escobar", "Price")
        self.assertEqual(sc["tier"], "hot")
        self.assertTrue(sc["c2dm_eligible"])
        self.assertTrue(sc["needs_reply"])
        pub, c2dm = block4_comments.draft_comment_and_c2dm_fallback("Alejandra Escobar", "Price", "sofia", "https://linktw.in/lpsneg")
        pub_ok, pub_iss = block4_comments.lint_public_comment_reply(pub)
        self.assertTrue(pub_ok, pub_iss)
        self.assertLessEqual(len(pub), 160)
        self.assertNotIn("http", pub.lower())
        self.assertIn("linktw.in/lpsneg", c2dm)
        self.assertNotIn("corazón", c2dm.lower())

    def test_15_dismiss_nudge_no_nameerror_and_cash_segmented_nudge(self) -> None:
        now = 1_800_100_000.0
        # Seed cash buyer vs general buyer
        buyer_memory.ingest_buyer_touchpoint(
            "Pedro Cash",
            inbound_messages=["No tengo tarjeta solo efectivo"],
            outbound_messages=["Hola Pedro, Amazon EE. UU.: https://linktw.in/lpsneg"],
            page_key="sofia",
            db_path=self.db_path,
        )
        conn = buyer_memory.init_memory_db(self.db_path)
        try:
            conn.execute(
                "UPDATE buyer_profiles SET link_sent_at=?, last_outbound_at=?, last_inbound_at=? WHERE display_name=?",
                (now - 30 * 3600, now - 30 * 3600, now - 31 * 3600, "Pedro Cash"),
            )
            conn.commit()
        finally:
            conn.close()
        d_cash = block3_closer.draft_followup_nudge("Pedro Cash", round_num=1, page_key="sofia", now=now, db_path=self.db_path)
        self.assertTrue(d_cash["ok"], d_cash)
        self.assertTrue(d_cash["allow_no_link"])
        self.assertIn("gift card", d_cash["reply_text"].lower())
        self.assertNotIn("http", d_cash["reply_text"].lower())
        # Must NOT raise NameError on dismiss_nudge!
        dis = buyer_memory.dismiss_nudge("Pedro Cash", note="Done", page_key="sofia", db_path=self.db_path)
        self.assertTrue(dis["ok"], dis)

    def test_16_gold_jsonl_contains_14_conversation_qa_cases_and_replays_cleanly(self) -> None:
        gold_path = REPO_ROOT / "evals" / "gold.jsonl"
        if not gold_path.is_file():
            gold_path = NODE_DIR / "data" / "qa_gold_evals.jsonl"
        self.assertTrue(gold_path.is_file(), f"Missing gold file at {gold_path}")
        replay = qa_closed_loop.run_gold_replay_eval(gold_file=gold_path)
        self.assertTrue(replay["passed"], replay.get("errors"))
        self.assertGreaterEqual(int((replay.get("kinds") or {}).get("conversation_qa", 0)), 14)

    def test_17_turn_ownership_and_anti_parrot_pre_submit_block(self) -> None:
        snap = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "snapshot_text": "https://business.facebook.com/latest/inbox/all?asset_id=1503088536215663 Claudia Beltran",
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1503088536215663", "bounds": [10, 10, 900, 90]},
                {"ref": "e2", "role": "text", "label": "Claudia Beltran", "bounds": [460, 200, 760, 240]},
                {"ref": "e3", "role": "text", "label": "Soy de Colombia", "bounds": [460, 350, 720, 400]},
                {"ref": "e4", "role": "text", "label": "Hola Claudia, solo se venden en Amazon EE. UU.; si tienes familia allá, te paso el link.", "bounds": [680, 480, 1020, 560]},
                {"ref": "e5", "role": "input", "label": "Reply in Messenger", "bounds": [460, 1850, 950, 1950]},
            ],
        }
        with mock.patch.object(block3_closer, "_snap_brave", return_value=snap), \
             mock.patch.object(block3_closer, "_http_json") as mock_http:
            res = block3_closer.send_approved_dm(
                "Claudia Beltran",
                "Hola Claudia, solo se venden en Amazon EE. UU.; si tienes familia allá, te paso el link.",
                page_key="carlos",
                allow_no_link=True,
                db_path=self.db_path,
            )
            self.assertFalse(res["sent"])
            self.assertTrue(res.get("blocked"))
            mock_http.assert_not_called()

            res2 = block3_closer.send_approved_dm(
                "Claudia Beltran",
                "¡Hola Claudia! Qué bueno que tu hermana vive en EE. UU. Reenvíale este enlace oficial de Amazon EE. UU.: https://linktwin.co/slgfhg",
                page_key="carlos",
                require_buyer_last=True,
                db_path=self.db_path,
            )
            self.assertFalse(res2["sent"])
            self.assertEqual(res2.get("reason"), "turn_ownership_page_last")
            mock_http.assert_not_called()


if __name__ == "__main__":
    unittest.main()
