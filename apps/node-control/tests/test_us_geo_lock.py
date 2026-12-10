"""US Geo-Lock caption, hashtag, store-anchor, and per-slug US% watchdog tests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block2_ai  # noqa: E402
import block7_publisher  # noqa: E402
import block8_insights  # noqa: E402
import block9_strategist  # noqa: E402


class TestUSGeoLockUpgrades(unittest.TestCase):
    def test_01_all_six_personas_fallback_captions_carry_us_geo_signals_and_zero_warnings(self):
        for pk in ("sofia", "carlos", "lupita", "elena", "hector", "marisol"):
            variants = block7_publisher._FALLBACK_REEL_CAPTIONS.get(pk)
            self.assertTrue(variants, f"Missing fallback captions for {pk}")
            for cap in variants:
                ok, errs, warns = block7_publisher.lint_reel_caption(cap)
                self.assertTrue(ok, f"{pk} caption failed lint: {errs}")
                self.assertEqual(warns, [], f"{pk} caption had warnings: {warns}")
                self.assertIn("🇺🇸", cap, f"{pk} caption missing US flag")
                self.assertTrue(
                    ("#LatinosEnUSA" in cap) or ("#HispanosEnUSA" in cap),
                    f"{pk} caption missing US-Hispanic geo hashtag: {cap}",
                )

    def test_02_ensure_us_geo_caption_upgrades_generic_ai_output(self):
        generic = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"
        upgraded = block7_publisher.ensure_us_geo_caption(generic, require_ad_disclosure=True)
        self.assertIn("🇺🇸", upgraded)
        self.assertIn("#LatinosEnUSA", upgraded)
        self.assertIn("#AmazonUSA", upgraded)
        self.assertIn("#ad", upgraded)
        ok, errs, _ = block7_publisher.lint_reel_caption(upgraded)
        self.assertTrue(ok, f"Upgraded caption failed lint: {errs}")

    def test_03_lint_warns_on_unanchored_costco_mexico_spillover_risk(self):
        risky = "Del recibo de Costco directo al antojo de las 9 PM. Toca el enlace azul en mi bio. #ad #rutina"
        ok, errs, warns = block7_publisher.lint_reel_caption(risky)
        self.assertTrue(ok)
        self.assertEqual(errs, [])
        self.assertTrue(any("Mexico spillover" in w for w in warns), f"Expected spillover warning, got {warns}")

        safe = "Del recibo de Costco en dólares aquí en EE. UU. 🇺🇸 Toca el enlace azul en mi bio. #ad #LatinosEnUSA"
        ok2, errs2, warns2 = block7_publisher.lint_reel_caption(safe)
        self.assertTrue(ok2)
        self.assertEqual(warns2, [])

    def test_04_costco_genes_anchored_to_us_and_within_19_word_veo_limit(self):
        for gid in ("hook::costco_4in1", "hook::costco_skip_amazon_swap"):
            gene = next(g for g in block9_strategist.HOOK_GENE_CATALOG if g["gene_id"] == gid)
            for pk, line in gene["templates"].items():
                words = [w for w in line.split() if w.strip()]
                self.assertLessEqual(len(words), 19, f"{gid}/{pk} exceeds 19 words ({len(words)}): {line}")
                if pk in ("sofia", "carlos", "lupita"):
                    self.assertTrue(
                        any(tok in line.lower() for tok in ("usa", "estados unidos", "dólares", "walgreens", "target", "ee. uu.")),
                        f"{gid}/{pk} missing US geo anchor: {line}",
                    )
                if gid == "hook::costco_skip_amazon_swap":
                    l_res = block9_strategist.lint_comment_engine_script(line)
                    self.assertTrue(l_res.get("passed"), f"{gid}/{pk} failed comment engine lint: {l_res}")

    def test_05_block8_watchdog_surfaces_per_slug_us_breakdown(self):
        events: list[tuple[str, str]] = []
        fake_b5 = {
            "geo": {
                "us_pct_external": 67.8,
                "per_slug": {
                    "lpsneg": {"external_total": 449, "us_pct_external": 76.4, "top_country": "United States"},
                    "slgfhg": {"external_total": 118, "us_pct_external": 27.1, "top_country": "Mexico"},
                },
            }
        }
        with (
            mock.patch.object(block8_insights, "LAST_SYNC_FILE", Path("/nonexistent_sync.json")),
            mock.patch.object(block8_insights.block5_links, "build_link_registry", return_value=fake_b5),
        ):
            block8_insights._check_revenue_watchdog(on_event=lambda lvl, msg: events.append((lvl, msg)))

        us_warns = [msg for lvl, msg in events if "US external traffic" in msg]
        self.assertEqual(len(us_warns), 1)
        self.assertIn("lpsneg=76.4%(OK)", us_warns[0])
        self.assertIn("slgfhg=27.1%(LOW:Mexico)", us_warns[0])


if __name__ == "__main__":
    unittest.main()
