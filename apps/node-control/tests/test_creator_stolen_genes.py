#!/usr/bin/env python3
"""Unit & Contract Tests for the 6 Top-US-Creator-Stolen Technique Genes, Comment-Engine Linter & Anti-Clone Guard."""
from __future__ import annotations

import inspect
import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block2_ai  # noqa: E402
import block9_strategist  # noqa: E402
import broadcast_compositor  # noqa: E402

ALL_6_PERSONAS = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")


class TestCreatorStolenGenesAndLinter(unittest.TestCase):
    def test_01_all_6_stolen_genes_registered_with_all_6_personas(self) -> None:
        genes = block9_strategist.get_creator_stolen_genes()
        self.assertEqual(len(genes), 6)
        for g in genes:
            self.assertEqual(g.get("comment_engine_tier"), "S")
            self.assertTrue(g.get("stolen_from"))
            self.assertTrue(g.get("broll_cue"))
            tpls = g.get("templates") or {}
            for pk in ALL_6_PERSONAS:
                self.assertIn(pk, tpls, f"Missing persona '{pk}' in {g['gene_id']}")
                self.assertGreaterEqual(len(tpls[pk]), 65)
                flow_lint = block2_ai.lint_flow_prompt(tpls[pk], block9_strategist._default_visual_for_page(pk), role="hook")
                self.assertTrue(flow_lint["ok"], f"{g['gene_id']}[{pk}] failed Veo 8s flow lint: {flow_lint}")

    def test_02_every_single_one_of_36_templates_passes_comment_engine_linter_and_uniqueness(self) -> None:
        genes = block9_strategist.get_creator_stolen_genes()
        for g in genes:
            tpls = g["templates"]
            for pk in ALL_6_PERSONAS:
                siblings = [tpls[other] for other in ALL_6_PERSONAS if other != pk]
                res = block9_strategist.lint_comment_engine_script(
                    tpls[pk],
                    sibling_scripts=siblings,
                    require_binary_trigger=True,
                    max_sibling_jaccard=0.55,
                )
                self.assertTrue(
                    res["passed"],
                    f"{g['gene_id']}[{pk}] failed linter: errors={res['errors']} score={res['score']} jacc={res['max_sibling_jaccard']}",
                )
                self.assertGreaterEqual(res["score"], 80, f"{g['gene_id']}[{pk}] low score {res['score']}")
                self.assertLess(res["max_sibling_jaccard"], 0.55, f"{g['gene_id']}[{pk}] too similar to sibling!")
                self.assertEqual(res["medical_violations"], [])

    def test_03_linter_rejects_passive_statements_medical_claims_and_1word_swap_clones(self) -> None:
        # 1. Passive statement with zero question / zero proof -> REJECTED!
        passive = block9_strategist.lint_comment_engine_script(
            "Después de los cuarenta y cinco amiga, esta rutina cambia tus tardes en casa."
        )
        self.assertFalse(passive["passed"])
        self.assertFalse(passive["has_comment_trigger"])

        # 2. Banned medical / Ozempic claim -> REJECTED!
        med = block9_strategist.lint_comment_engine_script(
            "El Ozempic natural que cura la diabetes con 0g azúcar en Amazon EE. UU. ¿Lo pruebas?"
        )
        self.assertFalse(med["passed"])
        self.assertGreaterEqual(len(med["medical_violations"]), 1)

        # 3. Old 1-word swap sibling clone (amiga -> compa) -> REJECTED on Jaccard >= 0.55!
        old_sofia = "Oye amiga, ¿sigues gastando cien dólares en Costco? Mira estas dos gomitas sin azúcar."
        old_carlos = "Oye compa, ¿sigues gastando cien dólares en Costco? Mira estas dos gomitas sin azúcar."
        clone_chk = block9_strategist.lint_comment_engine_script(
            old_carlos, sibling_scripts=[old_sofia], max_sibling_jaccard=0.55
        )
        self.assertFalse(clone_chk["passed"])
        self.assertGreaterEqual(clone_chk["max_sibling_jaccard"], 0.70)

    def test_04_bio_cta_card_default_inoculates_english_amazon_and_0g_sugar(self) -> None:
        sig = inspect.signature(broadcast_compositor.render_bio_cta_card_png)
        default_sub = str(sig.parameters["subtext"].default)
        self.assertIn("0g AZÚCAR", default_sub)
        self.assertIn("EN INGLÉS", default_sub)
        self.assertIn("AMAZON EE. UU.", default_sub)


if __name__ == "__main__":
    unittest.main()
