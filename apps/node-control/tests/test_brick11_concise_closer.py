"""Brick #11 regression tests: Concise DM & C2DM Closer (190-235c sweet spot, objection routing, gender-neutral copy)."""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block2_ai  # noqa: E402
import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import buyer_memory  # noqa: E402
import pages_registry  # noqa: E402

GENDERED_VOCATIVE_RE = re.compile(r"\b(amiga|amigo|compa|mija|mijo|hijo)\b", re.I)
URL_RE = re.compile(r"https?://|linktw\.in|linktwin\.co|amzn\.to", re.I)


class TestBrick11ConciseCloser(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "brick11.db"
        buyer_memory.init_memory_db(self.db_path).close()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_turn1_us_dm_and_c2dm_fallbacks_hit_sweet_spot_all_3_pages(self) -> None:
        pages = {
            "sofia": "https://linktw.in/lpsneg",
            "carlos": "https://linktwin.co/slgfhg",
            "lupita": "https://linktwin.co/zrpgtq",
        }
        for pk, link in pages.items():
            dm = block3_closer.draft_deterministic_fallback(
                "Lucinda Guzman",
                "Precio por favor?",
                page_key=pk,
                dm_link=link,
                prior_outbound_count=0,
            )
            dm_txt = dm["draft_text"]
            self.assertTrue(dm["lint_ok"], dm)
            self.assertGreaterEqual(len(dm_txt), 175, f"{pk} DM too short: {len(dm_txt)} -> {dm_txt}")
            self.assertLessEqual(len(dm_txt), 245, f"{pk} DM too long: {len(dm_txt)} -> {dm_txt}")
            self.assertIn("60 gomitas", dm_txt.lower())
            self.assertIn("$32", dm_txt)
            self.assertIn("$40", dm_txt)
            self.assertIn("rootation berberine gummies", dm_txt.lower())
            self.assertIn(link, dm_txt)
            self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(dm_txt))
            self.assertIsNone(GENDERED_VOCATIVE_RE.search(dm_txt), f"Gendered vocative in {pk} DM: {dm_txt}")

            pub, c2dm = block4_comments.draft_comment_and_c2dm_fallback(
                "Lucinda Guzman",
                "Info y precio por favor",
                page_key=pk,
                dm_link=link,
            )
            self.assertGreaterEqual(len(c2dm), 175, f"{pk} C2DM too short: {len(c2dm)} -> {c2dm}")
            self.assertLessEqual(len(c2dm), 245, f"{pk} C2DM too long: {len(c2dm)} -> {c2dm}")
            self.assertIn("60 gomitas", c2dm.lower())
            self.assertIn("$32", c2dm)
            self.assertIn("$40", c2dm)
            self.assertIn("rootation berberine gummies", c2dm.lower())
            self.assertIn(link, c2dm)
            self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(c2dm))
            self.assertIsNone(GENDERED_VOCATIVE_RE.search(c2dm), f"Gendered vocative in {pk} C2DM: {c2dm}")
            self.assertLessEqual(len(pub), 140)
            self.assertFalse(URL_RE.search(pub))

    def test_02_objection_and_multiturn_and_latam_budgets(self) -> None:
        self.assertEqual(
            block3_closer.classify_dm_copy_budget("No tengo tarjeta, aceptan efectivo?", is_latam=False, prior_outbound_count=0),
            ("objection", 280),
        )
        self.assertEqual(
            block3_closer.classify_dm_copy_budget("Puedo pagar con gift card de Walmart?", is_latam=False, prior_outbound_count=1),
            ("objection", 280),
        )
        self.assertEqual(
            block3_closer.classify_dm_copy_budget("Tienen teléfono para llamar?", is_latam=False, prior_outbound_count=0),
            ("objection", 280),
        )
        self.assertEqual(
            block3_closer.classify_dm_copy_budget("Dónde queda la página?", is_latam=False, prior_outbound_count=1),
            ("multiturn", 230),
        )
        self.assertEqual(
            block3_closer.classify_dm_copy_budget("Cuánto cuesta? Soy de Monterrey México", is_latam=True, prior_outbound_count=0),
            ("latam", 180),
        )
        self.assertEqual(
            block3_closer.classify_dm_copy_budget("Precio por favor?", is_latam=False, prior_outbound_count=0),
            ("turn1_standard", 245),
        )

        latam_fb = block3_closer.draft_deterministic_fallback(
            "Carol Velasco",
            "Cuánto cuestan en San Salvador?",
            page_key="carlos",
            dm_link="https://linktwin.co/slgfhg",
        )
        self.assertTrue(latam_fb["is_non_us_latam"])
        self.assertLessEqual(len(latam_fb["draft_text"]), 180)
        self.assertFalse(URL_RE.search(latam_fb["draft_text"]))

    def test_03_enforce_concise_closer_copy_compresses_chatty_ai_preserving_url(self) -> None:
        live_343c = (
            "Qué bueno saludarte por aquí, Compa. ¿De qué ciudad de EE. UU. nos escribes? "
            "Son un suplemento diario sin azúcar de berberina con canela de Ceilán (2 gomitas en la cena), "
            "solo en Amazon EE. UU. (~$32-$40 por 60 gomitas/1 mes, salen en inglés como Rootation Berberine Gummies, "
            "sin venta por teléfono): https://linktwin.co/slgfhg"
        )
        self.assertGreater(len(live_343c), 320)
        compressed = block3_closer.enforce_concise_closer_copy(
            live_343c,
            "https://linktwin.co/slgfhg",
            max_chars=245,
            strip_unasked_phone=True,
            gender_neutral=True,
        )
        self.assertLessEqual(len(compressed), 245, f"Compressed still too long ({len(compressed)}): {compressed}")
        self.assertNotIn("compa", compressed.lower())
        self.assertNotIn("sin venta por teléfono", compressed.lower())
        self.assertIn("https://linktwin.co/slgfhg", compressed)
        self.assertIn("amazon", compressed.lower())

    def test_04_nudge_templates_concise_and_gender_neutral(self) -> None:
        pages = {
            "sofia": "https://linktw.in/lpsneg",
            "carlos": "https://linktwin.co/slgfhg",
            "lupita": "https://linktwin.co/zrpgtq",
        }
        for pk, link in pages.items():
            for round_num in (1, 2):
                for tmpl in block3_closer.NUDGE_TEMPLATES[pk][round_num]:
                    rendered = tmpl.format(g_name=" Lucinda", dm_link=link)
                    self.assertLessEqual(
                        len(rendered),
                        235,
                        f"Nudge {pk} R{round_num} exceeds 235c ({len(rendered)}): {rendered}",
                    )
                    self.assertNotIn("http", rendered.lower())
                    self.assertIn("enlace", rendered.lower())
                    self.assertIn("arriba", rendered.lower())
                    self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(rendered))
                    self.assertIsNone(GENDERED_VOCATIVE_RE.search(rendered), f"Gendered vocative in {pk} R{round_num}: {rendered}")

    def test_05_public_comment_crisp_zero_url_gender_neutral(self) -> None:
        cases = [
            ("carlos", "Lucinda Guzman Velasquez", "¡Hola Compa! Están en Amazon EE. UU. (60 gomitas sin azúcar). Mira Messenger."),
            ("sofia", "Victor Manuel Ramirez", "¡Hola Amiga! Solo en Amazon EE. UU. (60 gomitas sin azúcar). Te escribí por Messenger."),
            ("lupita", "Roberto Hernandez", "¡Hola Mija! Están en Amazon EE. UU. (60 gomitas sin azúcar). Revisa tu Messenger."),
        ]
        for pk, author, ai_pub in cases:
            pg = pages_registry.get_page(pk)
            link = str(pg.get("dm_link") or pg.get("bio_link"))
            ai_c2dm = f"Hola {author.split()[0]}, salen ~$32-$40 por 60 gomitas (1 mes) en Amazon EE. UU. como Rootation Berberine Gummies. {link}"
            with mock.patch.object(
                block4_comments,
                "_http_json",
                return_value=(True, 200, 30.0, {"ok": True, "text": f"PUBLIC: {ai_pub}\nC2DM: {ai_c2dm}"}),
            ):
                pkt = block4_comments.draft_comment_and_c2dm(
                    author,
                    "Precio por favor?",
                    page_key=pk,
                    db_path=self.db_path,
                )
            self.assertTrue(pkt["ok"], pkt)
            self.assertTrue(pkt["public_lint_ok"], pkt["public_lint_issues"])
            self.assertLessEqual(len(pkt["public_reply"]), 140)
            self.assertFalse(URL_RE.search(pkt["public_reply"]))
            self.assertIsNone(GENDERED_VOCATIVE_RE.search(pkt["public_reply"]), pkt["public_reply"])

            pub_fb, c2dm_fb = block4_comments.draft_comment_and_c2dm_fallback(
                author,
                "Precio por favor?",
                page_key=pk,
                dm_link=link,
            )
            self.assertLessEqual(len(pub_fb), 140)
            self.assertFalse(URL_RE.search(pub_fb))
            self.assertIsNone(GENDERED_VOCATIVE_RE.search(pub_fb), pub_fb)
            self.assertIsNone(GENDERED_VOCATIVE_RE.search(c2dm_fb), c2dm_fb)

    def test_06_full_draft_closer_and_c2dm_integration(self) -> None:
        verbose_390c = (
            "¡Hola Lucinda! Qué bueno saludarte por aquí, Compa. ¿De qué ciudad de EE. UU. nos escribes? "
            "Este producto es un suplemento diario sin azúcar de berberina con canela de Ceilán (2 gomitas en la cena) "
            "para apoyar tu rutina de bienestar, disponible únicamente por Amazon EE. UU. por ~$32-$40 el frasco de "
            "60 gomitas/1 mes, salen en inglés como Rootation Berberine Gummies, sin venta por teléfono: https://linktwin.co/slgfhg"
        )
        self.assertGreater(len(verbose_390c), 380)

        with mock.patch.object(
            block3_closer,
            "_http_json",
            return_value=(True, 200, 45.0, {"ok": True, "provider": "pocket-station", "text": verbose_390c}),
        ):
            dm_res = block3_closer.draft_closer_reply(
                "Lucinda Guzman Velasquez",
                "Cuánto cuestan?",
                page_key="carlos",
                dm_link="https://linktwin.co/slgfhg",
                db_path=self.db_path,
            )
        self.assertTrue(dm_res["ok"], dm_res)
        self.assertTrue(dm_res["lint_ok"], dm_res["lint_issues"])
        self.assertLessEqual(len(dm_res["draft_text"]), 245, dm_res["draft_text"])
        self.assertIn("https://linktwin.co/slgfhg", dm_res["draft_text"])
        self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(dm_res["draft_text"]))
        self.assertIsNone(GENDERED_VOCATIVE_RE.search(dm_res["draft_text"]))

        ai_dual = (
            "PUBLIC: ¡Hola Lucinda! Compa, son 60 gomitas sin azúcar en Amazon EE. UU. Revisa tu Messenger.\n"
            f"C2DM: {verbose_390c}"
        )
        with mock.patch.object(
            block4_comments,
            "_http_json",
            return_value=(True, 200, 50.0, {"ok": True, "text": ai_dual}),
        ):
            c2dm_res = block4_comments.draft_comment_and_c2dm(
                "Lucinda Guzman Velasquez",
                "Información y precio",
                page_key="carlos",
                db_path=self.db_path,
            )
        self.assertTrue(c2dm_res["ok"], c2dm_res)
        self.assertTrue(c2dm_res["public_lint_ok"], c2dm_res["public_lint_issues"])
        self.assertTrue(c2dm_res["c2dm_lint_ok"], c2dm_res["c2dm_lint_issues"])
        self.assertLessEqual(len(c2dm_res["public_reply"]), 140)
        self.assertLessEqual(len(c2dm_res["c2dm_reply"]), 245, c2dm_res["c2dm_reply"])
        self.assertIn("https://linktwin.co/slgfhg", c2dm_res["c2dm_reply"])
        self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(c2dm_res["c2dm_reply"]))
        self.assertIsNone(GENDERED_VOCATIVE_RE.search(c2dm_res["c2dm_reply"]))


if __name__ == "__main__":
    unittest.main()
