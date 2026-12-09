"""Layer 3 — Recorded-DOM Replay E2E Tests & Fail-Loud Sweep Canaries (0% Ban Risk).

Replays real captured Phone Station (:19827) Accessibility JSON structures from
Meta Business Suite end-to-end through Block 4 parsers -> bilingual intent_classifier
-> candidate selector -> dual draft & linter -> Fail-Loud Canary, with ZERO network
writes to Facebook.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block4_comments  # noqa: E402
import engagement_ledger  # noqa: E402
import intent_classifier  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "dom_snapshots"


class TestDomReplayE2E(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "replay_ledger.db"
        self._orig_init = engagement_ledger.init_ledger_db
        self._db_patch = mock.patch.object(
            engagement_ledger,
            "init_ledger_db",
            side_effect=lambda *a, **kw: self._orig_init(self.db_path),
        )
        self._db_patch.start()

    def tearDown(self) -> None:
        self._db_patch.stop()
        self.tmp.cleanup()

    def test_01_replay_en_translated_mbs_comments_e2e(self) -> None:
        """Full offline E2E replay of real Sofia MBS English-translated comments snapshot."""
        snap = json.loads((FIXTURES_DIR / "mbs_sofia_en_translated_comments.json").read_text(encoding="utf-8"))

        posts = block4_comments.parse_comment_posts(snap)
        self.assertGreaterEqual(len(posts), 1)
        self.assertTrue(posts[0]["has_new"])

        comments = block4_comments.parse_post_comments(snap)
        by_author = {c["author"]: c for c in comments}

        # 1. Alejandra Escobar ("Price" translated from "Precio") MUST be hot + C2DM eligible!
        self.assertIn("Alejandra Escobar", by_author)
        ale = by_author["Alejandra Escobar"]
        self.assertEqual(ale["tier"], "hot")
        self.assertGreaterEqual(ale["score"], 82)
        self.assertTrue(ale["c2dm_eligible"])
        self.assertTrue(ale["has_c2dm"])

        # 2. Griselle Monduy ("Betsy") MUST be skipped (friend tag)
        self.assertIn("Griselle Monduy", by_author)
        gri = by_author["Griselle Monduy"]
        self.assertEqual(gri["bucket"], intent_classifier.BUCKET_SKIP)
        self.assertFalse(gri["c2dm_eligible"])

        # 3. Rosa Ramirez ("Order them") has NO Send message button -> hot public reply only!
        self.assertIn("Rosa Ramirez", by_author)
        rosa = by_author["Rosa Ramirez"]
        self.assertEqual(rosa["tier"], "hot")
        self.assertFalse(rosa["has_c2dm"])
        self.assertTrue(rosa["needs_reply"])

        # 4. Generic 6+ char chatter ("Que bonito video de hoy") -> Public ONLY, NEVER C2DM!
        self.assertIn("Luis Chatter", by_author)
        luis = by_author["Luis Chatter"]
        self.assertEqual(luis["bucket"], intent_classifier.BUCKET_WARM_PUBLIC)
        self.assertFalse(luis["c2dm_eligible"])

        # 5. Candidate selector picks Alejandra + Rosa (drops Griselle & Luis below min_score=65)
        picked = block4_comments.select_auto_comment_candidates(
            comments,
            min_score=65,
            max_per_sweep=2,
            send_c2dm=True,
        )
        picked_names = [c["author"] for c in picked]
        self.assertEqual(picked_names, ["Alejandra Escobar", "Rosa Ramirez"])

        # 6. Dual draft + compliance check on Alejandra
        pub, c2dm = block4_comments.draft_comment_and_c2dm_fallback(
            ale["author"],
            ale["text"],
            page_key="sofia",
            handshake_only=True,
        )
        p_ok, p_iss = block4_comments.lint_public_comment_reply(pub)
        d_ok, d_iss = block4_comments._lint_c2dm_with_bio(c2dm, allow_no_link=True)
        self.assertTrue(p_ok, p_iss)
        self.assertTrue(d_ok, d_iss)

        # 7. Canary detects EN translation info without false alarm (hot_count == 2!)
        canary = intent_classifier.evaluate_sweep_canary(comments, consecutive_empty_dom=0)
        self.assertTrue(canary["ok"])
        self.assertGreaterEqual(canary["en_translated_short_count"], 2)
        codes = [a["code"] for a in canary["alerts"]]
        self.assertIn("EN_TRANSLATION_DETECTED", codes)
        self.assertNotIn("SILENT_SKIP_SPIKE", codes)

    def test_02_fail_loud_canary_triggers_on_silent_skip_spike(self) -> None:
        """If 8+ non-page comments suddenly produce 0 hot leads & >=70% skips, canary MUST fire warn."""
        fake_broken_comments = [
            {"author": f"Buyer {i}", "text": "xyz", "tier": "low", "bucket": "SKIP", "score": 40}
            for i in range(10)
        ]
        res = intent_classifier.evaluate_sweep_canary(fake_broken_comments, consecutive_empty_dom=0)
        self.assertFalse(res["ok"])
        self.assertEqual(res["severity"], "warn")
        self.assertIn("SILENT_SKIP_SPIKE", [a["code"] for a in res["alerts"]])

    def test_03_fail_loud_canary_triggers_critical_on_selector_drift(self) -> None:
        """3 consecutive empty DOM parses on active Reels MUST fire critical SELECTOR_ZERO_DRIFT."""
        res = intent_classifier.evaluate_sweep_canary([], consecutive_empty_dom=3)
        self.assertFalse(res["ok"])
        self.assertEqual(res["severity"], "critical")
        self.assertIn("SELECTOR_ZERO_DRIFT", [a["code"] for a in res["alerts"]])


if __name__ == "__main__":
    unittest.main()
