#!/usr/bin/env python3
"""Phase 3B Unit & Contract Tests for Tier-0 Market Intelligence Pipeline."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = APP_DIR / "scripts"
for p in (str(APP_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import buyer_memory  # noqa: E402
import intel_competitor_pipeline as icp  # noqa: E402


class TestPhase3BIntelPipeline(unittest.TestCase):
    def test_01_mine_inbound_buyer_objections_ignores_outbound_replies(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "snap.db"
            conn = buyer_memory.init_memory_db(db)
            try:
                conn.execute(
                    "INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, ?, ?, ?)",
                    ("b1", "in", "Me sale en inglés y no sé usar Amazon Prime", 100.0),
                )
                conn.execute(
                    "INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, ?, ?, ?)",
                    ("b2", "in", "¿Tiene 0g azúcar y canela de Ceilán en la etiqueta?", 101.0),
                )
                # Outbound reply MUST be ignored
                conn.execute(
                    "INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, ?, ?, ?)",
                    ("b1", "out", "No tengo tarjeta? Paga con gift card en Walmart https://linktw.in/lpsneg", 102.0),
                )
                conn.commit()
            finally:
                conn.close()

            rep = icp.mine_inbound_buyer_objections(db)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["inbound_messages_scanned"], 2)
            found = {r["objection"] for r in rep["ranked_objections"]}
            self.assertIn("english_amazon_friction", found)
            self.assertIn("label_ingredients_proof", found)
            self.assertNotIn("no_credit_card", found)

    def test_02_filter_comment_engines_rejects_passive_viral_views(self) -> None:
        vids = [
            {"id": "passive_246k", "views": 246500, "comments": 38},   # 0.015% -> REJECT!
            {"id": "engine_nunca", "views": 72900, "comments": 676},   # 0.927% -> WINNER!
            {"id": "engine_costco", "views": 67800, "comments": 279},  # 0.412% -> WINNER!
        ]
        res = icp.filter_comment_engine_competitors(vids)
        self.assertEqual(res["comment_engines_found"], 2)
        self.assertEqual(res["rejected_passive_count"], 1)
        self.assertEqual(res["comment_engines"][0]["id"], "engine_nunca")

    def test_03_build_market_intel_brief_ranks_offers_and_writes_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_f = Path(td) / "brief.json"
            brief = icp.build_market_intel_brief(
                competitor_videos=[{"id": "v1", "views": 50000, "comments": 350}],
                candidate_offers=[
                    {
                        "name": "Magnesium Glycinate Gummies 2-Pack",
                        "comment_rate_pct": 0.72, "aov_usd": 46.0, "commission_pct": 22.0,
                        "rating": 4.6, "reviews": 1800, "spanish_competition_pct": 3.0,
                    },
                    {
                        "name": "Low-Comment Generic Pills",
                        "comment_rate_pct": 0.05, "aov_usd": 19.0, "commission_pct": 10.0,
                        "rating": 4.1, "reviews": 90, "spanish_competition_pct": 40.0,
                    },
                ],
                out_file=out_f,
            )
            self.assertTrue(out_f.is_file())
            loaded = json.loads(out_f.read_text(encoding="utf-8"))
            self.assertEqual(loaded["ranked_candidate_offers"][0]["name"], "Magnesium Glycinate Gummies 2-Pack")
            self.assertTrue(loaded["ranked_candidate_offers"][0]["passed"])
            self.assertFalse(loaded["ranked_candidate_offers"][1]["passed"])
            self.assertIn("rootation_berberine_us", brief["active_catalog_offers"])


if __name__ == "__main__":
    unittest.main()
