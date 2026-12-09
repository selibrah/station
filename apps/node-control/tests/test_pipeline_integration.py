"""Layer 2 — Cross-Module Integration Tests (Real SQLite WAL + Config + Scheduler + /reels API).

Catches multi-file glue bugs that isolated unit tests miss:
  - Config load/save clamp round-trip drift (`max_posts_check`, `c2dm_handshake_only`, `manychat_yield_mode`)
  - Two-Way Handshake C2DM #1 (0 URLs in DM #1) vs standard direct link mode
  - `classifier_version` auto-rescue on real SQLite DB while preserving `P(dup) = 0%` & 7-day Meta cutoff
  - `manychat_managed` full yield skipping `_BRAVE_LOCK` completely
  - Weighted deficit page scheduling prioritizing Sofia over low-view accounts
  - `/reels` profile bundle surfacing `reason` and `skip_summary` on skipped comments
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block13_profiles  # noqa: E402
import block4_comments  # noqa: E402
import engagement_ledger  # noqa: E402
import intent_classifier  # noqa: E402
import pages_registry  # noqa: E402
import pipeline_guardrails  # noqa: E402


class TestPipelineIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "engagement_ledger.db"
        self.orig_cfg_file = block4_comments.AUTO_CFG_FILE
        block4_comments.AUTO_CFG_FILE = self.tmp_path / "block4_auto.json"

    def tearDown(self) -> None:
        block4_comments.AUTO_CFG_FILE = self.orig_cfg_file
        self.tmp.cleanup()

    def test_01_auto_config_load_save_roundtrip_no_silent_clamps(self) -> None:
        saved = block4_comments.save_auto_config({
            "sweep_interval_sec": 360,
            "max_per_sweep": 2,
            "min_score": 65,
            "max_posts_check": 4,
            "c2dm_handshake_only": True,
            "manychat_yield_mode": "full",
        })
        loaded = block4_comments.load_auto_config()
        self.assertEqual(saved, loaded)
        self.assertEqual(loaded["max_posts_check"], 4)
        self.assertTrue(loaded["c2dm_handshake_only"])
        self.assertEqual(loaded["manychat_yield_mode"], "full")

        # Also verify upper bound 5 survives round-trip (was previously silently clamped to 3!)
        saved5 = block4_comments.save_auto_config({"max_posts_check": 5})
        self.assertEqual(saved5["max_posts_check"], 5)
        self.assertEqual(block4_comments.load_auto_config()["max_posts_check"], 5)

    def test_02_two_way_handshake_c2dm_zero_url_in_dm1(self) -> None:
        # Fallback path with handshake_only=True
        pub, dm = block4_comments.draft_comment_and_c2dm_fallback(
            "Alejandra Escobar",
            "Price",
            page_key="sofia",
            dm_link="https://linktw.in/lpsneg",
            handshake_only=True,
        )
        self.assertNotIn("http", pub.lower())
        self.assertNotIn("http", dm.lower())
        self.assertNotIn("linktw.in", dm.lower())
        self.assertIn("?", dm)
        dm_ok, dm_iss = block4_comments._lint_c2dm_with_bio(dm, allow_no_link=True)
        self.assertTrue(dm_ok, dm_iss)

        # Full draft_comment_and_c2dm path with mocked Pocket AI returning handshake copy
        ai_out = (
            "PUBLIC: ¡Hola Alejandra! Con gusto te compartí los detalles por Messenger.\n"
            "C2DM: Hola Alejandra, salen ~$32-$40 por 60 gomitas sin azúcar solo en Amazon EE. UU. como Rootation Berberine Gummies. ¿Te comparto el enlace?"
        )
        with mock.patch.object(
            block4_comments,
            "_http_json",
            return_value=(True, 200, 22.0, {"ok": True, "text": ai_out}),
        ):
            pkt = block4_comments.draft_comment_and_c2dm(
                "Alejandra Escobar",
                "Price",
                page_key="sofia",
                db_path=self.db_path,
                handshake_only=True,
            )
        self.assertTrue(pkt["ok"], pkt)
        self.assertTrue(pkt["handshake_only"])
        self.assertTrue(pkt["public_lint_ok"], pkt["public_lint_issues"])
        self.assertTrue(pkt["c2dm_lint_ok"], pkt["c2dm_lint_issues"])
        self.assertNotIn("linktw.in", pkt["c2dm_reply"].lower())
        self.assertNotIn("http", pkt["c2dm_reply"].lower())

    def test_03_classifier_version_auto_rescue_protects_zero_duplicates(self) -> None:
        """Rescue ONLY valid <7d unhandled 'Price' rows while NEVER touching replied/operator/no-btn/noise/>7d."""
        conn = engagement_ledger.init_ledger_db(self.db_path)
        now = time.time()
        aid = "1538603465993151"
        rows_to_insert = [
            # 3 valid <7d orphaned "Price" buyers -> MUST BE RESCUED
            ("k_alejandra_pub", "sofia", aid, "public_comment", "Alejandra Escobar", "alejandra escobar", "Reel 1", "reel1", "Price", "skipped", 40, "low", "Short / low signal", "", now - 3600),
            ("k_alejandra_c2dm", "sofia", aid, "c2dm", "Alejandra Escobar", "alejandra escobar", "Reel 1", "reel1", "Price", "skipped", 40, "low", "Short / low signal", "", now - 3600),
            ("k_juan_pub", "sofia", aid, "public_comment", "Juan Lopez", "juan lopez", "Reel 1", "reel1", "Price", "skipped", 40, "low", "Short / low signal", "", now - 7200),
            # 1 friend tag -> MUST STAY SKIPPED
            ("k_betsy", "sofia", aid, "public_comment", "Griselle Monduy", "griselle monduy", "Reel 1", "reel1", "Betsy", "skipped", 40, "low", "Short / low signal", "", now - 3600),
            # 1 permanently skipped (No 'Send message' button) -> MUST STAY SKIPPED
            ("k_rosa_nobtn", "sofia", aid, "c2dm", "Rosa Ramirez", "rosa ramirez", "Reel 1", "reel1", "Order them", "skipped", 88, "hot", "No 'Send message' button on post", "", now - 3600),
            # 1 operator-locked skip -> MUST STAY SKIPPED
            ("k_op_lock", "sofia", aid, "public_comment", "Manual Mute", "manual mute", "Reel 1", "reel1", "Price", "skipped", 40, "low", "Operator muted", "operator", now - 3600),
            # 1 already-replied duplicate actor -> MUST STAY PROTECTED (P(dup)=0%)
            ("k_elvia_replied", "sofia", aid, "public_comment", "Elvia Ruiz", "elvia ruiz", "Reel 1", "reel1", "Precio", "replied", 88, "hot", "Sent", "", now - 5000),
            ("k_elvia_dup_skip", "sofia", aid, "public_comment", "Elvia Ruiz", "elvia ruiz", "Reel 1", "reel1", "Price", "skipped", 40, "low", "Short / low signal", "", now - 2000),
            # 1 stale >7d row (9 days old) -> MUST NOT BE RESCUED (Meta 7-day rule!)
            ("k_old_9d", "sofia", aid, "public_comment", "Old Buyer", "old buyer", "Reel 1", "reel1", "Price", "skipped", 40, "low", "Short / low signal", "", now - 9 * 86400),
        ]
        try:
            with conn:
                for row in rows_to_insert:
                    conn.execute(
                        """
                        INSERT INTO engagement_items(
                            idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                            post_title, post_key, inbound_text, status, score, tier,
                            reason, locked_by, first_seen_ts, updated_ts
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (*row, row[-1]),
                    )
        finally:
            conn.close()

        # Dry run first: counts must match, DB MUST NOT change
        dry = engagement_ledger.rescue_skipped_by_classifier_upgrade(self.db_path, max_age_days=7.0, dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["rescued"], 3, dry)
        self.assertEqual(dry["already_handled_protected"], 1, dry)
        self.assertEqual(dry["permanently_skipped_protected"], 2, dry)
        self.assertEqual(dry["still_skipped"], 1, dry)

        # Real run
        real = engagement_ledger.rescue_skipped_by_classifier_upgrade(self.db_path, max_age_days=7.0, dry_run=False)
        self.assertEqual(real["rescued"], 3)

        conn2 = engagement_ledger.init_ledger_db(self.db_path)
        try:
            by_key = {
                r["idem_key"]: dict(r)
                for r in conn2.execute("SELECT idem_key, status, score, tier, reason FROM engagement_items").fetchall()
            }
            meta = {r["key"]: r["value"] for r in conn2.execute("SELECT key, value FROM ledger_meta").fetchall()}
        finally:
            conn2.close()

        # Rescued rows transitioned cleanly to waiting + hot
        for k in ("k_alejandra_pub", "k_alejandra_c2dm", "k_juan_pub"):
            self.assertEqual(by_key[k]["status"], "waiting")
            self.assertEqual(by_key[k]["tier"], "hot")
            self.assertGreaterEqual(by_key[k]["score"], 82)
            self.assertIn(intent_classifier.CLASSIFIER_VERSION, by_key[k]["reason"])

        # Protected rows NEVER touched
        for k in ("k_betsy", "k_rosa_nobtn", "k_op_lock", "k_elvia_dup_skip", "k_old_9d"):
            self.assertEqual(by_key[k]["status"], "skipped", f"Row {k} should have stayed skipped!")
        self.assertEqual(by_key["k_elvia_replied"]["status"], "replied")
        self.assertEqual(meta.get("last_rescue_classifier_version"), intent_classifier.CLASSIFIER_VERSION)
        self.assertEqual(meta.get("last_rescue_count"), "3")

        # Idempotent second run -> 0 rescued!
        second = engagement_ledger.rescue_skipped_by_classifier_upgrade(self.db_path, max_age_days=7.0, dry_run=False)
        self.assertEqual(second["rescued"], 0)

    def test_04_manychat_full_yield_skips_brave_scan_completely(self) -> None:
        block4_comments.save_auto_config({"manychat_yield_mode": "full", "paused": False})
        with mock.patch.object(pages_registry, "is_manychat_managed", return_value=True), \
             mock.patch.object(block4_comments, "scan_facebook_comments") as mock_scan:
            res = block4_comments.run_auto_comments_sweep(page_key="sofia", force=False)
        self.assertTrue(res["ok"])
        self.assertTrue(res["skipped"])
        self.assertEqual(res["reason"], "manychat_managed_full")
        mock_scan.assert_not_called()

    def test_05_weighted_deficit_scheduler_prioritizes_sofia(self) -> None:
        sched_path = self.tmp_path / "sched.json"
        pages = [
            {"page_key": "lupita", "page_name": "Doña Lupita"},
            {"page_key": "carlos", "page_name": "Carlos Rutina"},
            {"page_key": "sofia", "page_name": "Sofía Bienestar"},
        ]
        weights = block4_comments._compute_page_sweep_weights(pages)
        self.assertGreater(weights["sofia"], weights["carlos"])
        self.assertGreater(weights["carlos"], weights["lupita"])

        chosen, meta = pipeline_guardrails.pick_next_page(
            "comments",
            pages,
            page_weights=weights,
            now=10000.0,
            state_path=sched_path,
        )
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["page_key"], "sofia")
        self.assertGreater(meta["scores"]["sofia"]["priority"], meta["scores"]["lupita"]["priority"])

    def test_06_reels_inspector_surfaces_skip_reason(self) -> None:
        conn = engagement_ledger.init_ledger_db(self.db_path)
        now = time.time()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO engagement_items(
                        idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                        post_title, post_key, inbound_text, status, score, tier,
                        reason, first_seen_ts, updated_ts
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "k_reels_betsy",
                        "sofia",
                        "1538603465993151",
                        "public_comment",
                        "Griselle Monduy",
                        "griselle monduy",
                        "Dos gomitas sin azucar",
                        "dos gomitas",
                        "Betsy",
                        "skipped",
                        40,
                        "low",
                        "Short / friend tag or low signal",
                        now - 100,
                        now - 100,
                    ),
                )
        finally:
            conn.close()

        orig_init = engagement_ledger.init_ledger_db
        with mock.patch.object(engagement_ledger, "init_ledger_db", side_effect=lambda *a, **kw: orig_init(self.db_path)):
            bundle = block13_profiles.collect_profile_videos("sofia")
        all_cm = list(bundle.get("unmatched_comments") or [])
        for v in bundle.get("videos") or []:
            all_cm.extend(v.get("comments_list") or [])
        betsy_rows = [c for c in all_cm if c.get("actor_name") == "Griselle Monduy"]
        self.assertEqual(len(betsy_rows), 1, all_cm)
        self.assertIn("Short", betsy_rows[0]["reason"])
        self.assertTrue(bool(betsy_rows[0].get("skip_summary")))


if __name__ == "__main__":
    unittest.main()
