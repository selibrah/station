"""Regression tests for Screenshot QA findings (Carol Velasco thread on Carlos Rutina Real):
1. Spanish contracted 'del Salvador' (and San Salvador / Rep. Dominicana / etc.) caught by Non-US LatAm guard.
2. Full-thread & buyer_memory LatAm persistence on Turn-2 messages (unless buyer mentions US family/state).
3. Polite closing acknowledgments ('Okey grasias', 'Ok gracias', '👍') after prior reply produce short 0-link human closing (no 3rd link-card spam or repeated price pitch).
4. Anti-spam link dedupe: once dm_link is already in page_messages, follow-up questions that don't ask for the link omit duplicate URLs (while explicit link requests still send it).
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block3_closer


URL_RE = re.compile(r"https?://|linktw\.in|linktwin\.co|amzn\.to", re.I)


class TestBrick11CarolScreenshotQA(unittest.TestCase):
    def test_01_del_salvador_and_contracted_latam_detected_with_zero_link(self) -> None:
        self.assertTrue(block3_closer.detect_non_us_latam("Si necesito berberina cuánto cuesta soy del Salvador"))
        self.assertTrue(block3_closer.detect_non_us_latam("Hola escribo desde San Salvador"))
        self.assertTrue(block3_closer.detect_non_us_latam("Soy salvadoreña, envían?"))
        self.assertTrue(block3_closer.detect_non_us_latam("Estoy en Rep. Dominicana"))
        # US override still works if they mention US family/state
        self.assertEqual(
            block3_closer.detect_non_us_latam("Soy del Salvador pero tengo familia en Texas"),
            "",
        )

        gen = block3_closer._generate_dm_draft(
            buyer_name="Carol Velasco",
            msgs=["Si necesito berberina cuánto cuesta soy del Salvador"],
            page_messages=[],
            page_name="Carlos Rutina Real",
            page_key="carlos",
            dm_link="https://linktwin.co/slgfhg",
            voice="direct",
            memory_block="",
            steps=[],
            prior_outbound_count=0,
        )
        self.assertTrue(gen["lint_ok"])
        self.assertTrue(gen["is_non_us_latam"])
        self.assertTrue(gen["allow_no_link"])
        self.assertFalse(URL_RE.search(gen["draft_text"]), f"Leaked URL to El Salvador buyer: {gen['draft_text']}")

    def test_02_okey_grasias_after_prior_reply_sends_short_zero_link_closing(self) -> None:
        self.assertTrue(block3_closer.is_polite_closing_message("Okey grasias"))
        self.assertTrue(block3_closer.is_polite_closing_message("Muchas gracias!"))
        self.assertTrue(block3_closer.is_polite_closing_message("👍"))
        # Questions / buying intent must NOT be treated as pure closing
        self.assertFalse(block3_closer.is_polite_closing_message("Gracias, ¿cómo se toman?"))
        self.assertFalse(block3_closer.is_polite_closing_message("Ok gracias, me pasas el link?"))

        with mock.patch.object(block3_closer, "_http_json") as m_ai:
            gen = block3_closer._generate_dm_draft(
                buyer_name="Carol Velasco",
                msgs=["Si necesito berberina cuánto cuesta soy del Salvador", "Okey grasias"],
                page_messages=["¡Hola Carol! Aquí lo pides directo: https://linktwin.co/slgfhg"],
                page_name="Carlos Rutina Real",
                page_key="carlos",
                dm_link="https://linktwin.co/slgfhg",
                voice="direct",
                memory_block="",
                steps=[],
                prior_outbound_count=2,
            )
        m_ai.assert_not_called()
        self.assertTrue(gen["lint_ok"])
        self.assertEqual(gen["draft_source"], "deterministic_polite_close")
        self.assertTrue(gen["allow_no_link"])
        self.assertFalse(URL_RE.search(gen["draft_text"]), f"Spammed link on 'Okey grasias': {gen['draft_text']}")
        self.assertNotIn("$32", gen["draft_text"])
        self.assertLessEqual(len(gen["draft_text"]), 140)

    def test_03_thread_history_remembers_latam_on_turn2_question(self) -> None:
        # Turn 1 said 'del Salvador', Turn 2 asks a follow-up question without repeating country
        gen = block3_closer._generate_dm_draft(
            buyer_name="Carol Velasco",
            msgs=[
                "Si necesito berberina cuánto cuesta soy del Salvador",
                "Y cuánto tarda el envío?",
            ],
            page_messages=["Hola Carol, solo en Amazon EE. UU."],
            page_name="Carlos Rutina Real",
            page_key="carlos",
            dm_link="https://linktwin.co/slgfhg",
            voice="direct",
            memory_block="",
            steps=[],
            prior_outbound_count=1,
        )
        self.assertTrue(gen["lint_ok"])
        self.assertTrue(gen["is_non_us_latam"])
        self.assertTrue(gen["allow_no_link"])
        self.assertFalse(URL_RE.search(gen["draft_text"]))

    def test_04_duplicate_link_suppressed_on_followup_unless_requested(self) -> None:
        prior_page = [
            "¡Hola Elena! Son 60 gomitas sin azúcar en Amazon EE. UU.: https://linktw.in/lpsneg"
        ]
        # Follow-up dosage question when link was ALREADY sent -> suppress duplicate link card even if AI tries to echo it
        ai_with_dup_url = (
            True,
            200,
            120.0,
            {"ok": True, "provider": "pocket-station", "text": "Con gusto Elena, se toman 2 gomitas junto con tu cena diaria. https://linktw.in/lpsneg"},
        )
        with mock.patch.object(block3_closer, "_http_json", return_value=ai_with_dup_url):
            gen_no_dup = block3_closer._generate_dm_draft(
                buyer_name="Elena Morales",
                msgs=["Hola cuánto cuesta?", "Y se toman antes o después de cenar?"],
                page_messages=prior_page,
                page_name="Sofía Bienestar",
                page_key="sofia",
                dm_link="https://linktw.in/lpsneg",
                voice="warm",
                memory_block="",
                steps=[],
                prior_outbound_count=1,
            )
        self.assertTrue(gen_no_dup["lint_ok"])
        self.assertTrue(gen_no_dup["allow_no_link"])
        self.assertFalse(URL_RE.search(gen_no_dup["draft_text"]), f"Duplicate URL leaked: {gen_no_dup['draft_text']}")

        # Explicit link request -> MUST still resend link cleanly!
        ai_resend_link = (
            True,
            200,
            110.0,
            {"ok": True, "provider": "pocket-station", "text": "Claro Elena, aquí tienes de nuevo el enlace de Amazon EE. UU.: https://linktw.in/lpsneg"},
        )
        with mock.patch.object(block3_closer, "_http_json", return_value=ai_resend_link):
            gen_resend = block3_closer._generate_dm_draft(
                buyer_name="Elena Morales",
                msgs=["Se me perdió, me pasas el link otra vez?"],
                page_messages=prior_page,
                page_name="Sofía Bienestar",
                page_key="sofia",
                dm_link="https://linktw.in/lpsneg",
                voice="warm",
                memory_block="",
                steps=[],
                prior_outbound_count=1,
            )
        self.assertTrue(gen_resend["lint_ok"])
        self.assertFalse(gen_resend["allow_no_link"])
        self.assertIn("https://linktw.in/lpsneg", gen_resend["draft_text"])


if __name__ == "__main__":
    unittest.main()
