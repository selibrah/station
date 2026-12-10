#!/usr/bin/env python3
"""Phase 2A Anti-Ban, Per-Page 4h Publish Spacing, Fail-Closed Ledger & Sandbox Auto-Freeze Tests."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block15_account_qa  # noqa: E402
import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import block7_publisher  # noqa: E402
import pages_registry  # noqa: E402


class TestPhase2APublishSpacingAndSandbox(unittest.TestCase):
    def test_01_per_page_4h_cooldown_blocks_31m_and_63m_bursts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pub.db"
            pf = Path(td) / "pages.json"
            t0 = 1_765_300_000.0
            # Seed Sofia publish at t0
            conn = block7_publisher.init_publish_db(db)
            try:
                pg_sofia = pages_registry.get_page("sofia", pages_file=pf)
                conn.execute(
                    "INSERT INTO published_reels(ts, filename, caption, mode, ai_label_set, asset_id, page_name) "
                    "VALUES (?, ?, ?, 'publish_now', 1, ?, ?)",
                    (t0, "SOFIA_Reel1.mp4", "cap", pg_sofia["asset_id"], pg_sofia["page_name"]),
                )
                conn.commit()
            finally:
                conn.close()

            # 31 minutes later -> MUST block Sofia on 4h per-page cooldown
            r_31m = block7_publisher.get_publish_rates(db_path=db, page_key="sofia", pages_file=pf, now_ts=t0 + 1860.0)
            self.assertEqual(r_31m["min_page_publish_gap_sec"], 14400)
            self.assertFalse(r_31m["page_cooldown_ok"])
            self.assertGreater(r_31m["page_cooldown_remaining_sec"], 12000.0)

            # 63 minutes later -> STILL blocked for Sofia, while Carlos is allowed on its own per-page cooldown!
            r_63m_sofia = block7_publisher.get_publish_rates(db_path=db, page_key="sofia", pages_file=pf, now_ts=t0 + 3780.0)
            r_63m_carlos = block7_publisher.get_publish_rates(db_path=db, page_key="carlos", pages_file=pf, now_ts=t0 + 3780.0)
            self.assertFalse(r_63m_sofia["page_cooldown_ok"])
            self.assertTrue(r_63m_carlos["page_cooldown_ok"])
            self.assertTrue(r_63m_carlos["fleet_stagger_ok"])

            # 4h + 10s later -> Sofia cooldown clears cleanly!
            r_4h = block7_publisher.get_publish_rates(db_path=db, page_key="sofia", pages_file=pf, now_ts=t0 + 14410.0)
            self.assertTrue(r_4h["page_cooldown_ok"])
            self.assertEqual(r_4h["page_cooldown_remaining_sec"], 0.0)

    def test_02_start_publish_job_rejects_burst_even_when_preflight_media_ok(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pub.db"
            pf = Path(td) / "pages.json"
            t0 = 1_765_300_000.0
            pg_sofia = pages_registry.get_page("sofia", pages_file=pf)
            # Write-ahead attempt 20 minutes ago MUST also trigger 4h burst lock!
            row_id = block7_publisher.record_publish_write_ahead(
                filename="SOFIA_Ambiguous.mp4",
                caption="cap",
                asset_id=pg_sofia["asset_id"],
                page_name=pg_sofia["page_name"],
                db_path=db,
                now_ts=t0,
            )
            self.assertGreater(row_id, 0)

            fake_pre = {
                "ok": True,
                "errors": [],
                "warnings": ["Per-page 4h publish cooldown active"],
                "duplicate_blocked": False,
                "rates_allowed": True,
                "rates_max_day": 4,
                "page_cooldown_ok": False,
                "page_cooldown_remaining_sec": 13200.0,
                "min_page_publish_gap_sec": 14400,
            }
            with mock.patch.object(block7_publisher, "preflight_reel_for_publish", return_value=fake_pre):
                res = block7_publisher.start_publish_job(
                    filename="SOFIA_Burst2.mp4",
                    caption="cap #ad",
                    mode="publish_now",
                    page_key="sofia",
                    db_path=db,
                    pages_file=pf,
                    now_ts=t0 + 1200.0,
                )
            self.assertFalse(res["ok"])
            self.assertTrue(res.get("burst_blocked"))
            self.assertIn("4h per-page publish cooldown", res["error"])

    def test_03_ledger_wrappers_fail_closed_on_sqlite_lock_and_missing_module(self) -> None:
        lock_err = sqlite3.OperationalError("database is locked")

        # block3_closer: fail CLOSED on OperationalError & on engagement_ledger=None
        with mock.patch.object(block3_closer.engagement_ledger, "is_permanently_blocked", side_effect=lock_err), \
             mock.patch.object(block3_closer.engagement_ledger, "begin_send_intent", side_effect=lock_err):
            blk, reason = block3_closer._ledger_is_blocked("aid1", "dm", "Rosa Test")
            self.assertTrue(blk)
            self.assertIn("fail_closed", reason)
            intent = block3_closer._ledger_begin_send_intent(
                page_key="sofia", asset_id="aid1", channel="dm", actor_name="Rosa Test"
            )
            self.assertFalse(intent["allowed"])
            self.assertIn("fail_closed", intent["reason"])

        with mock.patch.object(block3_closer, "engagement_ledger", None):
            blk_none, _ = block3_closer._ledger_is_blocked("aid1", "dm", "Rosa Test")
            intent_none = block3_closer._ledger_begin_send_intent(
                page_key="sofia", asset_id="aid1", channel="dm", actor_name="Rosa Test"
            )
            self.assertTrue(blk_none)
            self.assertFalse(intent_none["allowed"])

        # block4_comments: fail CLOSED on OperationalError & on engagement_ledger=None
        with mock.patch.object(block4_comments.engagement_ledger, "is_permanently_blocked", side_effect=lock_err), \
             mock.patch.object(block4_comments.engagement_ledger, "begin_send_intent", side_effect=lock_err):
            blk4, reason4 = block4_comments._ledger_is_blocked("aid1", "public", "Rosa Test")
            self.assertTrue(blk4)
            self.assertIn("fail_closed", reason4)
            intent4 = block4_comments._ledger_begin_send_intent(
                page_key="sofia", asset_id="aid1", channel="public", actor_name="Rosa Test"
            )
            self.assertFalse(intent4["allowed"])
            self.assertIn("fail_closed", intent4["reason"])

        with mock.patch.object(block4_comments, "engagement_ledger", None):
            blk4_none, _ = block4_comments._ledger_is_blocked("aid1", "public", "Rosa Test")
            intent4_none = block4_comments._ledger_begin_send_intent(
                page_key="sofia", asset_id="aid1", channel="public", actor_name="Rosa Test"
            )
            self.assertTrue(blk4_none)
            self.assertFalse(intent4_none["allowed"])

    def test_04_detect_account_sandbox_marisol_freeze_vs_hector_healthy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pf = Path(td) / "pages.json"
            # Seed marisol in temp pages.json
            pages = pages_registry.load_pages(pf)
            pages.append({"page_key": "marisol", "page_name": "Marisol Salud", "asset_id": "999", "active": True})
            pages_registry.save_pages(pages, pf)

            # Marisol real Phone #2 pattern: 0, 0, 0 views & 6.7% 3s hold -> MUST flag & auto-freeze!
            marisol_reels = [
                {"views": 0, "hold_3s_pct": 6.0},
                {"views": 0, "hold_3s_pct": 7.0},
                {"views": 0, "hold_3s_pct": 7.1},
            ]
            rep_m = block15_account_qa.detect_account_sandbox(
                "marisol", marisol_reels, auto_freeze=True, pages_file=pf
            )
            self.assertTrue(rep_m["sandboxed"])
            self.assertTrue(rep_m["auto_frozen"])
            self.assertEqual(rep_m["low_view_streak"], 3)
            self.assertTrue(pages_registry.is_page_block_paused("marisol", "publish", pages_file=pf))

            # Hector real Phone #2 breakout pattern: 312 views -> healthy!
            hector_reels = [
                {"views": 312, "hold_3s_pct": 24.1},
                {"views": 18, "hold_3s_pct": 19.0},
                {"views": 9, "hold_3s_pct": 15.5},
            ]
            rep_h = block15_account_qa.detect_account_sandbox(
                "hector", hector_reels, auto_freeze=True, pages_file=pf
            )
            self.assertFalse(rep_h["sandboxed"])
            self.assertFalse(rep_h["auto_frozen"])


if __name__ == "__main__":
    unittest.main()
