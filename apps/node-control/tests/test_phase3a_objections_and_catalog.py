#!/usr/bin/env python3
"""Phase 3A Regression Tests: 92%-Objection Closer Pack, Ceylon Cinnamon Preservation & OfferCatalog."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block16_official_api  # noqa: E402
import block3_closer  # noqa: E402
import buyer_memory  # noqa: E402
import offer_catalog  # noqa: E402


class TestPhase3AObjectionsAndOfferCatalog(unittest.TestCase):
    def test_01_enforce_concise_closer_copy_preserves_canela_de_ceilan(self) -> None:
        long_draft = (
            "Hola Rosa, son un suplemento diario sin azúcar de berberina con canela de Ceilán "
            "para apoyar tu rutina diaria de bienestar en EE. UU., puedes verlas y pedirlas en "
            "la página de Amazon EE. UU. aquí: https://linktw.in/lpsneg"
        )
        compressed = block3_closer.enforce_concise_closer_copy(
            long_draft, "https://linktw.in/lpsneg", max_chars=230
        )
        self.assertIn("https://linktw.in/lpsneg", compressed)
        self.assertIn("canela de Ceilán", compressed)
        self.assertLessEqual(len(compressed), 235)

    def test_02_amazon_envio_and_azucar_ingredientes_intents_and_fallbacks(self) -> None:
        self.assertEqual(block3_closer._classify_dm_intent("Está en inglés la página, ¿cómo pido con Prime?"), "amazon_envio")
        self.assertEqual(block3_closer._classify_dm_intent("¿Tienen foto de la tabla nutricional y canela de Ceilán?"), "azucar_ingredientes")

        res_env = block3_closer.draft_deterministic_fallback(
            "Roberto Dominguez",
            "Me sale en inglés y no sé cuánto tarda el envío",
            page_key="sofia",
            dm_link="https://linktw.in/lpsneg",
        )
        self.assertTrue(res_env["lint_ok"], res_env["lint_issues"])
        txt_env = res_env["draft_text"].lower()
        self.assertIn("inglés", txt_env)
        self.assertIn("add to cart", txt_env)
        self.assertIn("https://linktw.in/lpsneg", txt_env)

        res_ing = block3_closer.draft_deterministic_fallback(
            "Alejandra Escobar",
            "¿Qué dice la etiqueta? ¿0g azúcar y canela de Ceilán?",
            page_key="sofia",
            dm_link="https://linktw.in/lpsneg",
        )
        self.assertTrue(res_ing["lint_ok"], res_ing["lint_issues"])
        txt_ing = res_ing["draft_text"].lower()
        self.assertIn("0g", txt_ing)
        self.assertIn("ceilán", txt_ing)
        self.assertIn("https://linktw.in/lpsneg", txt_ing)

    def test_03_pinned_faq_and_dm2_templates_pass_limits_and_inoculate_english_checkout(self) -> None:
        for pk, faq in block16_official_api._PINNED_FAQ_TEMPLATES.items():
            self.assertLessEqual(len(faq), 160, f"FAQ too long for {pk}: {len(faq)}")
            self.assertNotIn("http", faq.lower())
            self.assertNotIn("linktw", faq.lower())
            self.assertIn("0g azúcar", faq.lower())
            self.assertIn("ceilán", faq.lower())
            self.assertIn("inglés", faq.lower())

        for tpl in block16_official_api._HANDSHAKE_DM2_LINK_TEMPLATES:
            rendered = tpl.format(hi="Hola Rosa", link="https://linktw.in/lpsneg")
            self.assertIn("inglés", rendered.lower())
            self.assertIn("0g azúcar", rendered.lower())
            self.assertIn("ceilán", rendered.lower())
            self.assertIn("https://linktw.in/lpsneg", rendered)

    def test_04_buyer_memory_detects_expanded_92pct_objections(self) -> None:
        objs1 = buyer_memory.detect_objections("¿Tiene envío gratis con Prime? Me aparece en inglés")
        self.assertIn("english_amazon_friction", objs1)
        objs2 = buyer_memory.detect_objections("Quiero ver la tabla nutricional y si trae canela de Ceilán")
        self.assertIn("label_ingredients_proof", objs2)

    def test_05_offer_catalog_decoupling_and_5_variable_filter(self) -> None:
        for pk in ("sofia", "sofia_ig", "carlos", "lupita", "elena", "hector", "marisol"):
            spec = offer_catalog.get_offer_for_page(pk)
            self.assertEqual(spec["asin"], "B0GSP9ZCBF")

        good = offer_catalog.score_candidate_offer(
            comment_rate_pct=0.65, aov_usd=48.0, commission_pct=22.0,
            rating=4.5, reviews=1200, spanish_competition_pct=4.0,
        )
        self.assertTrue(good["passed"])
        self.assertGreater(good["ev_index"], 1.5)

        passive_bad = offer_catalog.score_candidate_offer(
            comment_rate_pct=0.02, aov_usd=45.0, commission_pct=20.0,
            rating=4.6, reviews=2000, spanish_competition_pct=3.0,
        )
        self.assertFalse(passive_bad["passed"])

        medical_bad = offer_catalog.score_candidate_offer(
            comment_rate_pct=0.90, aov_usd=50.0, commission_pct=25.0,
            rating=4.8, reviews=3000, spanish_competition_pct=2.0,
            has_medical_cure_claims=True,
        )
        self.assertFalse(medical_bad["passed"])


if __name__ == "__main__":
    unittest.main()
