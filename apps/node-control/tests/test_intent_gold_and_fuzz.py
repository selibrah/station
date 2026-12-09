"""Layer 1 — Unit + Golden Corpus + Property Fuzz Tests for Bilingual Intent Classifier.

Freezes every real production buyer & failure mode so Block 3 (Direct DMs) and
Block 4 (Reels Comments + C2DM) can NEVER drift apart again.
"""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import intent_classifier  # noqa: E402


class TestIntentGoldAndFuzz(unittest.TestCase):
    def test_01_single_source_of_truth_regex_binding(self) -> None:
        """Block 3 and Block 4 MUST point to the exact same compiled bilingual regex object."""
        self.assertIs(block4_comments.COMMENT_HOT_RE, intent_classifier.HOT_BUYER_RE)
        self.assertIs(block3_closer.HOT_INTENT_RE, intent_classifier.HOT_BUYER_RE)
        self.assertIs(block4_comments.COMMENT_LOW_RE, intent_classifier.COMMENT_LOW_RE)
        self.assertIs(block3_closer.WARM_INTENT_RE, intent_classifier.WARM_DM_RE)
        self.assertIs(block3_closer.OBJECTION_OR_QUESTION_RE, intent_classifier.OBJECTION_OR_QUESTION_RE)

    def test_02_real_production_gold_buyers_both_channels(self) -> None:
        """Every real EN + ES buyer from S20 FE ledger MUST classify hot in BOTH Block 4 & Block 3."""
        hot_cases = [
            ("Alejandra Escobar", "Price"),
            ("Juan Lopez", "Price"),
            ("Elvia Ruiz", "Precio"),
            ("Roberto Dominguez", "Sorry, only on Amazon?"),
            ("Rosa Ramirez", "Order them"),
            ("Maria Texas", "How much do the gummies cost?"),
            ("Linda US", "Where can I buy berberine gummies"),
            ("Carlos Buyer", "Presio por favor en Amason"),
            ("Elena Buyer", "I want to purchase 2 bottles"),
            ("Sofia Buyer", "Interested in shipping to California"),
        ]
        for author, text in hot_cases:
            c4 = block4_comments.score_comment(author, text)
            self.assertEqual(c4["tier"], "hot", f"Block 4 missed real buyer {author}: {text!r} -> {c4}")
            self.assertGreaterEqual(c4["score"], 82, f"Block 4 low score for {text!r}: {c4}")
            self.assertTrue(c4["c2dm_eligible"], f"Block 4 c2dm_eligible False for {text!r}")
            self.assertTrue(c4["needs_reply"], f"Block 4 needs_reply False for {text!r}")
            self.assertEqual(c4["classifier_version"], intent_classifier.CLASSIFIER_VERSION)

            c3 = intent_classifier.classify_dm_intent(text, recently_sent=False)
            self.assertEqual(c3["tier"], "hot", f"Block 3 missed real DM buyer {author}: {text!r} -> {c3}")
            self.assertGreaterEqual(c3["score"], 82, f"Block 3 low score for {text!r}: {c3}")
            self.assertTrue(c3["needs_reply"])

    def test_03_correct_skips_and_decoupled_public_only_buckets(self) -> None:
        """Friend tags, spam, skeptics, laughs -> SKIP; warm praise & generic chatter -> Public ONLY (0 C2DM!)."""
        # Friend tag (Griselle Monduy -> "Betsy")
        betsy = block4_comments.score_comment("Griselle Monduy", "Betsy")
        self.assertEqual(betsy["bucket"], intent_classifier.BUCKET_SKIP)
        self.assertEqual(betsy["score"], 40)
        self.assertFalse(betsy["c2dm_eligible"])
        self.assertFalse(betsy["needs_reply"])

        # Skeptic checked BEFORE 'sirve' hot keyword!
        skeptic = block4_comments.score_comment("Troll User", "Esto no sirve es una estafa")
        self.assertEqual(skeptic["bucket"], intent_classifier.BUCKET_SKIP)
        self.assertEqual(skeptic["score"], 10)
        self.assertFalse(skeptic["c2dm_eligible"])

        # Spam promo link
        spam = block4_comments.score_comment("Bot Promo", "Check https://scam.xyz for bitcoin promo")
        self.assertEqual(spam["bucket"], intent_classifier.BUCKET_SKIP)
        self.assertEqual(spam["score"], 0)
        self.assertFalse(spam["c2dm_eligible"])

        # Laugh noise MUST NOT burn C2DM
        laugh = block4_comments.score_comment("Random User", "jajajajaja 😂😂😂")
        self.assertEqual(laugh["bucket"], intent_classifier.BUCKET_SKIP)
        self.assertFalse(laugh["c2dm_eligible"])

        # Friendly reaction -> WARM_PUBLIC (45), Public ONLY, 0 C2DM
        warm_emoji = block4_comments.score_comment("Maria Lopez", "Gracias ❤️❤️")
        self.assertEqual(warm_emoji["bucket"], intent_classifier.BUCKET_WARM_PUBLIC)
        self.assertEqual(warm_emoji["score"], 45)
        self.assertFalse(warm_emoji["c2dm_eligible"])
        self.assertTrue(warm_emoji["needs_reply"])

        # Generic >=6-char chatter -> WARM_PUBLIC (58), Public ONLY, NEVER wastes C2DM!
        chatter = block4_comments.score_comment("Ana", "Así es amiga siempre las veo")
        self.assertEqual(chatter["bucket"], intent_classifier.BUCKET_WARM_PUBLIC)
        self.assertNotEqual(chatter["tier"], "hot")
        self.assertFalse(chatter["c2dm_eligible"])

    def test_04_latam_bucket_and_zero_url_fallback(self) -> None:
        sc = block4_comments.score_comment("Mateo Bogota", "¿Envían a Colombia?")
        self.assertEqual(sc["tier"], "hot")
        self.assertEqual(sc["bucket"], intent_classifier.BUCKET_HOT_LATAM)
        self.assertTrue(sc["is_latam"])
        pub, dm = block4_comments.draft_comment_and_c2dm_fallback("Mateo Bogota", "¿Envían a Colombia?", "sofia")
        self.assertNotIn("http", pub.lower())
        self.assertNotIn("http", dm.lower())
        self.assertNotIn("linktw.in", dm.lower())

    def test_05_recently_sent_dm_allows_english_followup_question(self) -> None:
        """Within 24h DM window, an English follow-up ('How much to ship?') MUST wake Block 3 up."""
        res_en = intent_classifier.classify_dm_intent("How much for shipping on Amazon?", recently_sent=True)
        self.assertEqual(res_en["tier"], "hot")
        self.assertTrue(res_en["needs_reply"])

        res_ack = intent_classifier.classify_dm_intent("ok gracias", recently_sent=True)
        self.assertEqual(res_ack["tier"], "replied")
        self.assertFalse(res_ack["needs_reply"])

    def test_06_deterministic_property_fuzz_b3_b4_agreement(self) -> None:
        """120 randomized EN+ES buyer perturbations must score hot identically across Block 3 & Block 4."""
        rng = random.Random(20261209)
        seeds = [
            "Price",
            "Precio",
            "How much",
            "Cuanto cuesta",
            "Order them",
            "Buy gummies",
            "Where to buy",
            "Only on Amazon?",
            "Me interesa",
            "Presio porfa",
            "Cost",
            "Link please",
        ]
        prefixes = ["", " ", "Hola ", "Hi ", "   ", "disculpa "]
        suffixes = ["", "!", "!!", "?", " please", " por favor", " 🙏", "   "]

        for _ in range(120):
            base = rng.choice(seeds)
            mode = rng.choice(["orig", "lower", "upper", "title"])
            if mode == "lower":
                base = base.lower()
            elif mode == "upper":
                base = base.upper()
            elif mode == "title":
                base = base.title()
            sample = rng.choice(prefixes) + base + rng.choice(suffixes)

            r4 = intent_classifier.classify_comment_intent(sample)
            r3 = intent_classifier.classify_dm_intent(sample, recently_sent=False)
            self.assertEqual(r4["tier"], "hot", f"Fuzz Block 4 failed on {sample!r}: {r4}")
            self.assertEqual(r3["tier"], "hot", f"Fuzz Block 3 failed on {sample!r}: {r3}")
            self.assertEqual(r4["score"], r3["score"], f"Score drift between B4 & B3 on {sample!r}")


if __name__ == "__main__":
    unittest.main()
