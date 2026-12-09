"""Layer 2 — Phase 2 Cross-Module Integration Tests (SQLite P(dup)=0%, Error 368 Overflow, Cutover/Rollback)."""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block16_official_api  # noqa: E402
import block4_comments  # noqa: E402
import engagement_ledger  # noqa: E402
import pages_registry  # noqa: E402


class TestPhase2IntegrationAndCutover(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "engagement_ledger.db"
        self.state_file = self.tmp_path / "phase2_state.json"
        self.sec_file = self.tmp_path / "sec.txt"
        self.tok_file = self.tmp_path / "tok.txt"
        self.pages_file = self.tmp_path / "pages.json"
        pages_registry.save_pages(pages_registry.load_pages(), pages_file=self.pages_file)
        block16_official_api.reset_runtime_windows()

    def tearDown(self) -> None:
        block16_official_api.reset_runtime_windows()
        self.tmp.cleanup()

    def test_01_brave_then_manychat_zero_duplicate_guarantee(self) -> None:
        """If Brave ALREADY replied to Elvia Ruiz in SQLite, ManyChat webhook MUST return skip_duplicate!"""
        aid = "1538603465993151"
        for ch in ("public_comment", "c2dm"):
            res = engagement_ledger.begin_send_intent(
                asset_id=aid,
                channel=ch,
                actor_name="Elvia Ruiz",
                inbound_text="Precio",
                page_key="sofia",
                post_title="Reel 1",
                score=88,
                tier="hot",
                trigger="brave_auto",
                db_path=self.db_path,
            )
            self.assertTrue(res["allowed"])
            engagement_ledger.finalize_send_confirmed(
                res["item_id"], res["attempt_id"], outbound_text="Sent by Brave", db_path=self.db_path
            )

        wh = block16_official_api.handle_official_comment_webhook(
            {"page_key": "sofia", "author": "Elvia Ruiz", "comment_text": "Precio", "post_title": "Reel 1"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
        )
        self.assertEqual(wh["action"], "skip_duplicate", wh)
        self.assertEqual(wh["public_reply"], "")
        self.assertEqual(wh["c2dm_handshake_reply"], "")

    def test_02_full_two_way_handshake_lifecycle_in_sqlite(self) -> None:
        """Comment -> 0-URL Handshake DM #1 -> Retry Blocked -> Buyer Replies -> 150% Link DM #2 (and 0-link LatAm)."""
        # 1. Comment webhook for Alejandra Escobar ("Price")
        r1 = block16_official_api.handle_official_comment_webhook(
            {"page_key": "sofia", "author": "Alejandra Escobar", "comment_text": "Price", "post_title": "Reel 1"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
        )
        self.assertEqual(r1["action"], "send_dual_handshake", r1)
        self.assertGreaterEqual(r1["delay_sec"], 10)
        self.assertLessEqual(r1["delay_sec"], 30)
        self.assertTrue(r1["handshake_zero_url"])
        self.assertNotIn("http", r1["public_reply"].lower())
        self.assertNotIn("http", r1["c2dm_handshake_reply"].lower())
        self.assertNotIn("linktw.in", r1["c2dm_handshake_reply"].lower())

        # 2. Exact webhook retry MUST be blocked by SQLite (`P(dup)=0%`)
        r_dup = block16_official_api.handle_official_comment_webhook(
            {"page_key": "sofia", "author": "Alejandra Escobar", "comment_text": "Price", "post_title": "Reel 1"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
        )
        self.assertEqual(r_dup["action"], "skip_duplicate", r_dup)

        # 3. Buyer replies "Sí por favor!" -> 24h window open -> DM #2 delivers 150% link!
        r2 = block16_official_api.handle_official_dm_reply_webhook(
            {"page_key": "sofia", "author": "Alejandra Escobar", "reply_text": "Sí por favor!"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
        )
        self.assertEqual(r2["action"], "send_dm2_us_link", r2)
        self.assertTrue(r2["link_included"])
        self.assertIn("linktw.in", r2["dm_reply"].lower())

        # 4. LatAm buyer reply -> ZERO affiliate link!
        r_latam = block16_official_api.handle_official_dm_reply_webhook(
            {"page_key": "sofia", "author": "Mateo Bogota", "reply_text": "Sí, envían a Colombia?"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
        )
        self.assertEqual(r_latam["action"], "send_dm2_latam_zero_link", r_latam)
        self.assertFalse(r_latam["link_included"])
        self.assertNotIn("http", r_latam["dm_reply"].lower())

    def test_03_meta_7day_cutoff_p0_medical_hold_and_friend_tag_skip(self) -> None:
        now = time.time()
        # 7.5-day old comment -> skip_expired_7d
        old_res = block16_official_api.handle_official_comment_webhook(
            {"page_key": "sofia", "author": "Stale Buyer", "comment_text": "Precio", "comment_created_ts": now - 7.5 * 86400},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
            now=now,
        )
        self.assertEqual(old_res["action"], "skip_expired_7d", old_res)

        # P0 medical/pregnancy -> hold_p0
        p0_res = block16_official_api.handle_official_comment_webhook(
            {"page_key": "sofia", "author": "Ana Medica", "comment_text": "Estoy embarazada y tomo metformina, las puedo tomar?"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
            now=now,
        )
        self.assertEqual(p0_res["action"], "hold_p0", p0_res)

        # Friend tag "Betsy" -> skip_intent
        betsy_res = block16_official_api.handle_official_comment_webhook(
            {"page_key": "sofia", "author": "Griselle Monduy", "comment_text": "Betsy"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
            now=now,
        )
        self.assertEqual(betsy_res["action"], "skip_intent", betsy_res)

    def test_04_error_368_public_overflow_auto_degrades_to_private_only(self) -> None:
        """After 90 public replies/hr, comment #91 MUST auto-degrade to Private-Only (never trip Error 368!)."""
        now = 1_800_000_000.0
        for i in range(block16_official_api.OFFICIAL_PUBLIC_REPLY_HR_CAP):
            ok, _ = block16_official_api._check_and_record_hr_rate(
                "sofia", "public_comment", block16_official_api.OFFICIAL_PUBLIC_REPLY_HR_CAP, now=now, record=True
            )
            self.assertTrue(ok)

        overflow = block16_official_api.handle_official_comment_webhook(
            {"page_key": "sofia", "author": "Buyer NinetyOne", "comment_text": "Precio"},
            db_path=self.db_path,
            state_file=self.state_file,
            pages_file=self.pages_file,
            now=now + 10.0,
        )
        self.assertEqual(overflow["action"], "send_private_only_handshake", overflow)
        self.assertEqual(overflow["public_reply"], "")
        self.assertTrue(bool(overflow["c2dm_handshake_reply"]))
        self.assertNotIn("http", overflow["c2dm_handshake_reply"].lower())

    def test_05_cutover_to_level4_frees_brave_and_rollback_restores_level3(self) -> None:
        pre = block16_official_api.preflight_page_cutover(
            "sofia",
            mode="manychat_webhook",
            secret_file=self.sec_file,
            token_file=self.tok_file,
            pages_file=self.pages_file,
            db_path=self.db_path,
        )
        self.assertTrue(pre["ready"], pre)
        self.assertTrue(all(c["ok"] for c in pre["checks"]))

        cut = block16_official_api.cutover_page_to_level4(
            "sofia",
            mode="manychat_webhook",
            yield_mode="full",
            secret_file=self.sec_file,
            token_file=self.tok_file,
            pages_file=self.pages_file,
            state_file=self.state_file,
            db_path=self.db_path,
        )
        self.assertTrue(cut["ok"], cut)
        self.assertTrue(cut["manychat_managed"])
        self.assertEqual(cut["manychat_yield_mode"], "full")

        # Verify pages_registry persisted BOTH fields cleanly
        sofia_pg = pages_registry.get_page("sofia", pages_file=self.pages_file)
        self.assertTrue(sofia_pg["manychat_managed"])
        self.assertEqual(sofia_pg["manychat_yield_mode"], "full")

        # Verify Block 4 now skips Brave completely on Sofia (freeing _BRAVE_LOCK 100%!)
        with mock.patch.object(pages_registry, "is_manychat_managed", side_effect=lambda pk: pages_registry.get_page(pk, pages_file=self.pages_file)["manychat_managed"]), \
             mock.patch.object(block4_comments, "scan_facebook_comments") as mock_scan:
            sw = block4_comments.run_auto_comments_sweep(page=sofia_pg, force=False)
        self.assertTrue(sw["skipped"])
        self.assertEqual(sw["reason"], "manychat_managed_full")
        mock_scan.assert_not_called()

        # Instant 1-call rollback restores Level 3
        rb = block16_official_api.rollback_page_to_level3(
            "sofia", pages_file=self.pages_file, state_file=self.state_file
        )
        self.assertTrue(rb["ok"])
        self.assertFalse(rb["manychat_managed"])
        self.assertFalse(pages_registry.get_page("sofia", pages_file=self.pages_file)["manychat_managed"])

    def test_06_custom_pocket_ai_per_buyer_and_fast_timeout_fallback(self) -> None:
        """Dumb-pipe ManyChat keeps 100% CUSTOM Pocket AI + buyer_memory replies, with fast fallback on timeout."""
        # 1. Mock Pocket AI answering a specific Dallas + no-card buyer question
        custom_ai_text = (
            "PUBLIC: ¡Hola Maria! Claro, en Messenger te explico fácil cómo pedir en Dallas sin tarjeta.\n"
            "C2DM: Hola Maria, para Dallas puedes pagar con tarjeta de regalo Amazon en efectivo en Walmart (~$32-$40, 60 gomitas sin azúcar, solo en Amazon EE. UU. como Rootation Berberine Gummies). ¿Te paso el enlace?"
        )
        with mock.patch.object(
            block4_comments,
            "_http_json",
            return_value=(True, 200, 180.0, {"ok": True, "text": custom_ai_text}),
        ):
            r_ai = block16_official_api.handle_official_comment_webhook(
                {
                    "page_key": "sofia",
                    "author": "Maria Dallas",
                    "comment_text": "¿Sirven sin tarjeta? Vivo en Dallas, TX",
                    "post_title": "Reel 67K",
                },
                db_path=self.db_path,
                state_file=self.state_file,
                pages_file=self.pages_file,
            )
        self.assertEqual(r_ai["action"], "send_dual_handshake", r_ai)
        self.assertEqual(r_ai["draft_source"], "pocket_ai", r_ai)
        self.assertIn("Dallas", r_ai["public_reply"])
        self.assertIn("Dallas", r_ai["c2dm_handshake_reply"])
        self.assertNotIn("http", r_ai["public_reply"].lower())
        self.assertNotIn("http", r_ai["c2dm_handshake_reply"].lower())

        # 2. Mock slow Pocket AI exceeding timeout -> MUST NOT hang; falls back cleanly to SpinTax!
        def _slow_ai(*_a, **_kw):
            time.sleep(1.5)
            return (True, 200, 1500.0, {"ok": True, "text": custom_ai_text})

        t0 = time.monotonic()
        with mock.patch.object(block4_comments, "_http_json", side_effect=_slow_ai):
            r_fb = block16_official_api.handle_official_comment_webhook(
                {
                    "page_key": "sofia",
                    "author": "Carlos Slow",
                    "comment_text": "Precio?",
                    "post_title": "Reel 67K",
                    "ai_timeout_sec": 0.25,
                },
                db_path=self.db_path,
                state_file=self.state_file,
                pages_file=self.pages_file,
            )
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.9, f"Timeout fallback hung too long: {elapsed:.2f}s")
        self.assertEqual(r_fb["action"], "send_dual_handshake", r_fb)
        self.assertEqual(r_fb["draft_source"], "spintax_fallback", r_fb)
        self.assertNotIn("http", r_fb["c2dm_handshake_reply"].lower())


if __name__ == "__main__":
    unittest.main()
