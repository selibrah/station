"""Layer 1 — Phase 2 Unit, Security Auth, Anti-Repeat SpinTax & Pinned FAQ Tests."""
from __future__ import annotations

import hashlib
import hmac
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block16_official_api  # noqa: E402
import block4_comments  # noqa: E402
import engagement_ledger  # noqa: E402


class TestPhase2UnitAndSecurity(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.sec_file = self.tmp_path / "sec.txt"
        self.tok_file = self.tmp_path / "tok.txt"
        block16_official_api.reset_runtime_windows()

    def tearDown(self) -> None:
        block16_official_api.reset_runtime_windows()
        self.tmp.cleanup()

    def test_01_webhook_auth_fail_closed_hmac_and_shared_secret(self) -> None:
        # 1. No secret provisioned -> fail-closed 503
        ok0, code0, _ = block16_official_api.verify_webhook_auth({}, b"{}", secret_file=self.sec_file)
        self.assertFalse(ok0)
        self.assertEqual(code0, 503)

        # Provision chmod-600 credentials
        creds = block16_official_api.ensure_webhook_credentials(secret_file=self.sec_file, token_file=self.tok_file)
        self.assertTrue(creds["ok"])
        self.assertTrue(creds["secret_configured"])
        raw_sec = self.sec_file.read_text(encoding="utf-8").strip()
        raw_tok = self.tok_file.read_text(encoding="utf-8").strip()

        # 2. Missing header -> 401
        ok1, code1, _ = block16_official_api.verify_webhook_auth({}, b"{}", secret_file=self.sec_file)
        self.assertFalse(ok1)
        self.assertEqual(code1, 401)

        # 3. Wrong X-Webhook-Secret -> 401
        ok2, code2, _ = block16_official_api.verify_webhook_auth({"X-Webhook-Secret": "wrong"}, b"{}", secret_file=self.sec_file)
        self.assertFalse(ok2)
        self.assertEqual(code2, 401)

        # 4. Valid X-Webhook-Secret -> 200
        ok3, code3, mode3 = block16_official_api.verify_webhook_auth({"X-Webhook-Secret": raw_sec}, b"{}", secret_file=self.sec_file)
        self.assertTrue(ok3)
        self.assertEqual(code3, 200)
        self.assertEqual(mode3, "ok_shared_secret")

        # 5. Valid Meta X-Hub-Signature-256 HMAC-SHA256 -> 200; tampered body -> 401
        payload = b'{"object":"page","entry":[]}'
        sig = "sha256=" + hmac.new(raw_sec.encode("utf-8"), payload, hashlib.sha256).hexdigest()
        ok4, code4, mode4 = block16_official_api.verify_webhook_auth({"X-Hub-Signature-256": sig}, payload, secret_file=self.sec_file)
        self.assertTrue(ok4)
        self.assertEqual(code4, 200)
        self.assertEqual(mode4, "ok_hmac_sha256")

        ok5, code5, _ = block16_official_api.verify_webhook_auth({"X-Hub-Signature-256": sig}, payload + b" ", secret_file=self.sec_file)
        self.assertFalse(ok5)
        self.assertEqual(code5, 401)

        # 6. Meta GET verify_token handshake
        ch_ok, ch_code, ch_val = block16_official_api.verify_meta_webhook_challenge(
            {"hub.mode": ["subscribe"], "hub.verify_token": [raw_tok], "hub.challenge": ["CHAL_991"]},
            token_file=self.tok_file,
        )
        self.assertTrue(ch_ok)
        self.assertEqual(ch_code, 200)
        self.assertEqual(ch_val, "CHAL_991")

        bad_ok, bad_code, _ = block16_official_api.verify_meta_webhook_challenge(
            {"hub.mode": ["subscribe"], "hub.verify_token": ["bad"], "hub.challenge": ["CHAL_991"]},
            token_file=self.tok_file,
        )
        self.assertFalse(bad_ok)
        self.assertEqual(bad_code, 403)

    def test_02_all_spintax_variants_lint_clean_and_anti_repeat_8(self) -> None:
        for pk, templates in block16_official_api._PUBLIC_SPINTAX_TEMPLATES.items():
            self.assertGreaterEqual(len(templates), 18, f"Expected >=18 variants for {pk}")
            for tpl in templates:
                rendered = tpl.format(hi_ex="¡Hola Alejandra!")
                ok, issues = block4_comments.lint_public_comment_reply(rendered)
                self.assertTrue(ok, f"SpinTax lint failed for {pk}: {rendered!r} -> {issues}")
                self.assertLessEqual(len(rendered), 160)
                self.assertNotIn("http", rendered.lower())

        seen = [block16_official_api.pick_varied_public_reply("sofia", "Maria") for _ in range(8)]
        self.assertEqual(len(set(seen)), 8, f"Anti-repeat buffer repeated within 8 calls: {seen}")

    def test_03_all_6_pinned_faqs_pass_strict_public_linter(self) -> None:
        for pk in ("sofia", "carlos", "lupita", "elena", "hector", "marisol"):
            res = block16_official_api.generate_pinned_faq(pk)
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["lint_ok"], res["lint_issues"])
            self.assertLessEqual(res["char_count"], 160)
            self.assertNotIn("http", res["pinned_faq_text"].lower())

    def test_04_two_way_handshake_dm1_and_dm2_contracts(self) -> None:
        dm1 = block16_official_api.build_two_way_handshake_dm1("sofia", "Alejandra Escobar", "Price", is_latam=False)
        self.assertNotIn("http", dm1.lower())
        self.assertNotIn("linktw.in", dm1.lower())
        self.assertIn("?", dm1)
        ok1, iss1 = block4_comments._lint_c2dm_with_bio(dm1, allow_no_link=True)
        self.assertTrue(ok1, iss1)

        dm2_us = block16_official_api.build_dm2_affiliate_link_reply(
            "sofia", "Alejandra Escobar", "Sí por favor!", dm_link="https://linktw.in/lpsneg", is_latam=False
        )
        self.assertIn("https://linktw.in/lpsneg", dm2_us)
        self.assertLessEqual(len(dm2_us), 245)

        dm2_latam = block16_official_api.build_dm2_affiliate_link_reply(
            "sofia", "Mateo Bogota", "Estoy en Colombia", dm_link="https://linktw.in/lpsneg", is_latam=True
        )
        self.assertNotIn("http", dm2_latam.lower())
        self.assertNotIn("linktw.in", dm2_latam.lower())

    def test_05_manychat_keyword_trigger_without_comment_text(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ledger.db"
            st = Path(td) / "state.json"
            pf = Path(td) / "pages.json"
            engagement_ledger.init_ledger_db(db).close()
            block16_official_api.reset_runtime_windows()
            # Without trigger_matched_keyword, empty comment_text still skips cleanly
            r_miss = block16_official_api.handle_official_comment_webhook(
                {"page_key": "sofia", "author": "Rosa Test", "comment_text": ""},
                db_path=db, state_file=st, pages_file=pf,
            )
            self.assertEqual(r_miss["action"], "skip_invalid")
            # With trigger_matched_keyword=True (ManyChat FB Comments keyword trigger), runs full handshake + dedup!
            r_ok = block16_official_api.handle_official_comment_webhook(
                {"page_key": "sofia", "author": "Rosa Test", "trigger_matched_keyword": True, "use_ai": False},
                db_path=db, state_file=st, pages_file=pf,
            )
            self.assertEqual(r_ok["action"], "send_dual_handshake")
            self.assertTrue(r_ok["c2dm_handshake_reply"])
            self.assertNotIn("http", r_ok["c2dm_handshake_reply"].lower())
            # Second identical webhook for same buyer is atomically blocked (P(dup)=0%)!
            r_dup = block16_official_api.handle_official_comment_webhook(
                {"page_key": "sofia", "author": "Rosa Test", "trigger_matched_keyword": True, "use_ai": False},
                db_path=db, state_file=st, pages_file=pf,
            )
            self.assertEqual(r_dup["action"], "skip_duplicate")


if __name__ == "__main__":
    unittest.main()
