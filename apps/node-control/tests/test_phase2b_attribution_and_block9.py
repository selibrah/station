#!/usr/bin/env python3
"""Phase 2B Truthful Attribution, Cohort-Lag Quant Model, Dedupe & Closed-Loop Block 9 Tests."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block13_profiles  # noqa: E402
import block8_insights  # noqa: E402
import block9_strategist  # noqa: E402
import buyer_memory  # noqa: E402
import cohort_lag_model  # noqa: E402


class TestPhase2BAttributionAndBlock9(unittest.TestCase):
    def test_01_synthetic_top_viral_reel_mirror_row_suppressed_when_real_twin_exists(self) -> None:
        fake_b8 = {
            "top_reels": [
                {"page_key": "sofia", "caption": "Nunca tomes berberina en ayunas sin leer esto", "views": 54000, "comments": 120},
                # MBS UI chrome row mirroring 53.9K (within +-10% of 54K!) -> MUST be suppressed!
                {"page_key": "sofia", "caption": "Edit sidebar navigation", "views": 53900, "comments": 0},
                {"page_key": "carlos", "caption": "En Costco pagas $100 por 2 frascos", "views": 33900, "comments": 9},
                # MBS UI chrome row mirroring Carlos 33.8K -> MUST be suppressed!
                {"page_key": "carlos", "caption": "Edit sidebar navigation", "views": 33800, "comments": 0},
            ],
            "per_account": [
                {"page_key": "sofia", "lens_clicks": 570, "sales_usd": 807.81},
                {"page_key": "carlos", "lens_clicks": 38, "sales_usd": 0.0},
            ],
        }
        with (
            mock.patch.object(block13_profiles.block8_insights, "collect_block8_status", return_value=fake_b8),
            mock.patch.object(block13_profiles, "_load_published_rows", return_value=[]),
            mock.patch.object(block13_profiles.block7_publisher, "load_schedule", return_value=[]),
            mock.patch.object(block13_profiles, "_scan_playable_media_index", return_value=[]),
            mock.patch.object(block13_profiles, "engagement_ledger", None),
        ):
            res_sofia = block13_profiles.collect_profile_videos("sofia")
            res_carlos = block13_profiles.collect_profile_videos("carlos")

        self.assertEqual(len(res_sofia["videos"]), 1)
        self.assertNotIn("Top Viral Reel", res_sofia["videos"][0]["caption"])
        self.assertEqual(len(res_carlos["videos"]), 1)
        self.assertNotIn("Top Viral Reel", res_carlos["videos"][0]["caption"])

    def test_02_hook_gene_grading_crowns_comment_engines_over_passive_views(self) -> None:
        # Sofia #5: 72.9K views, 676 comments (0.93% cmt rate) -> WINNER!
        g5, _, r5 = block8_insights._grade_hook_gene(
            reels_count=1, views=72900, hold_3s_pct=36.0, clicks=2, rpm_per_1k_views=0.5, median_rpm=1.0,
            comments=676, comment_rate_pct=0.93,
        )
        self.assertEqual(g5, "WINNER")
        self.assertIn("Comment Engine", r5)

        # Sofia #1 passive: 246.5K views, 38 comments (0.015% cmt rate), 0 direct clicks -> NOT WINNER!
        g1, _, _ = block8_insights._grade_hook_gene(
            reels_count=1, views=246500, hold_3s_pct=28.0, clicks=0, rpm_per_1k_views=0.2, median_rpm=1.0,
            comments=38, comment_rate_pct=0.015,
        )
        self.assertNotEqual(g1, "WINNER")

    def test_03_cohort_lag_model_strips_casablanca_and_adjusts_wave2_lag(self) -> None:
        # Realistic Dec 1-9 Wave #1 (settled ~25% ATC->Buy) + Wave #2 (Dec 8-9 unsettled)
        daily = [
            {"date": "2026-12-01", "clicks": 150, "atcs": 24, "purchases": 6, "sales_usd": 268.68},
            {"date": "2026-12-02", "clicks": 180, "atcs": 28, "purchases": 7, "sales_usd": 313.46},
            {"date": "2026-12-03", "clicks": 120, "atcs": 20, "purchases": 5, "sales_usd": 223.90},
            {"date": "2026-12-08", "clicks": 170, "atcs": 25, "purchases": 1, "sales_usd": 44.76},
            {"date": "2026-12-09", "clicks": 159, "atcs": 22, "purchases": 0, "sales_usd": 0.0},
        ]
        rep = cohort_lag_model.compute_cohort_adjusted_funnel(
            daily, as_of_date="2026-12-09", lag_days=2, morocco_dev_clicks=78, commission_rate=0.20
        )
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["raw_clicks"], 779)
        self.assertEqual(rep["external_clicks"], 701)
        self.assertEqual(rep["naive_atc_to_buy_pct"], 16.0)
        self.assertEqual(rep["settled_cohort"]["settled_atc_to_buy_pct"], 25.0)
        self.assertGreater(rep["unsettled_lag_window"]["expected_pending_orders"], 9.0)
        self.assertGreater(rep["projected_total_sales_usd"], 1250.0)

        dev = cohort_lag_model.strip_dev_clicks(641, morocco_dev_clicks=78, us_clicks=414)
        self.assertEqual(dev["external_clicks"], 563)
        self.assertEqual(dev["dev_noise_pct"], 12.2)
        self.assertEqual(dev["us_share_external_pct"], 73.5)

    def test_04_mine_live_objections_excludes_outbound_self_echoes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "state.db"
            conn = buyer_memory.init_memory_db(db)
            try:
                conn.execute(
                    "INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, ?, ?, ?)",
                    ("buyer1", "in", "¿Tiene azúcar o canela de Ceilán en la etiqueta?", 1000.0),
                )
                # Outbound reply containing our own Amazon LinkTwin URL -> MUST NEVER be mined as a buyer objection!
                conn.execute(
                    "INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, ?, ?, ?)",
                    ("buyer1", "out", "Aquí te dejo el enlace de Amazon EE. UU. con envío Prime: https://linktw.in/lpsneg", 1005.0),
                )
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS brave_sends (id INTEGER PRIMARY KEY, ts REAL, reply_text TEXT)"
                )
                conn.execute(
                    "INSERT INTO brave_sends(ts, reply_text) VALUES (?, ?)",
                    (1006.0, "Compra en Amazon aquí https://linktw.in/lpsneg envío gratis"),
                )
                conn.commit()
            finally:
                conn.close()

            with mock.patch.object(block9_strategist.block4_comments, "_COMMENTS_CACHE", {"comments": []}):
                res = block9_strategist.mine_live_objections(db_path=db)

            # Verify zero outbound linktw.in replies leaked into mined examples!
            all_examples = " ".join(
                ex
                for c in (res.get("clusters") or [])
                for ex in (c.get("examples") or [])
            ).lower()
            self.assertNotIn("linktw.in", all_examples)
            self.assertNotIn("aquí te dejo el enlace", all_examples)

    def test_05_reconcile_phone_experiments_hydrates_exp_p01_and_p02(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            exp_f = Path(td) / "block9_experiments.json"
            meta_f = Path(td) / "block8_meta_cache.json"
            exp_f.write_text(
                json.dumps([
                    {
                        "exp_id": "EXP-P01",
                        "title": "Nunca en ayunas vs desayuno",
                        "arm_a_hook": "Nunca tomes berberina en ayunas antes de cenar",
                        "arm_b_hook": "4 frascos en Costco vs 2 gomitas sin azúcar",
                        "top_views": 0,
                        "variants": [],
                    }
                ]),
                encoding="utf-8",
            )
            meta_f.write_text(
                json.dumps({
                    "reels": [
                        {
                            "page_key": "sofia",
                            "caption": "Nunca tomes berberina en ayunas sin saber esto",
                            "views": 72900,
                            "comments": 676,
                            "hold_3s_pct": 38.2,
                        },
                        {
                            "page_key": "sofia",
                            "caption": "4 frascos en Costco vs 2 gomitas sin azúcar",
                            "views": 67800,
                            "comments": 279,
                            "hold_3s_pct": 37.1,
                        },
                    ]
                }),
                encoding="utf-8",
            )
            out = block9_strategist.reconcile_phone_experiments(
                custom_exps_file=exp_f, meta_cache_file=meta_f, db_path=Path(td) / "none.db"
            )
            self.assertTrue(out["ok"])
            self.assertEqual(out["updated"], 1)
            exp0 = json.loads(exp_f.read_text())[0]
            self.assertEqual(exp0["top_views"], 72900)
            self.assertEqual(exp0["top_comments"], 676)
            self.assertGreater(exp0["best_comment_rate_pct"], 0.90)
            self.assertEqual(len(exp0["variants"]), 2)


if __name__ == "__main__":
    unittest.main()
