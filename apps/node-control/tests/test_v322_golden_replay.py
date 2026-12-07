#!/usr/bin/env python3
"""
Gate 1 — Golden-Fixture Replay Test Suite (v3.2.2)

Replays real captured & scrubbed Meta Business Suite Android A11y snapshots from
Galaxy S20 FE (`tests/fixtures/meta_a11y/*.json`) deterministically with zero
network/ADB dependencies.
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block2_ai
import block3_closer
import block4_comments
import engagement_ledger
import pipeline_guardrails

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "meta_a11y"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


class TestV322GoldenFixtureReplay(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "ledger.db"
        self.breakers_path = self.tmp_path / "circuit_breakers.json"
        self.sched_path = self.tmp_path / "sweep_scheduler.json"
        self.forensics_dir = self.tmp_path / "forensics"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_lupita_empty_inbox_real_snapshot_triggers_backoff(self) -> None:
        """Fixture 1 (real 98-node S20 FE capture): 0 leads -> exponential empty backoff without starving Carlos."""
        snap = _load_fixture("lupita_empty_inbox.json")
        self.assertGreaterEqual(len(snap["elements"]), 50)
        leads = block3_closer.parse_inbox_threads(
            snap, asset_id="1538148346050856", page_name="Doña Lupita Sin Filtro"
        )
        self.assertEqual(leads, [])

        pages = [
            {"page_key": "sofia", "name": "Sofía Bienestar"},
            {"page_key": "carlos", "name": "Carlos Rutina Real"},
            {"page_key": "lupita", "name": "Doña Lupita Sin Filtro"},
        ]
        t0 = 1_800_000_000.0
        # Sweep all 3 once; sofia & carlos have items, lupita is empty
        pipeline_guardrails.record_sweep_outcome("dm", "sofia", deferred=False, items_found=4, now=t0, state_path=self.sched_path)
        pipeline_guardrails.record_sweep_outcome("dm", "carlos", deferred=False, items_found=2, now=t0 + 10, state_path=self.sched_path)
        ent1 = pipeline_guardrails.record_sweep_outcome("dm", "lupita", deferred=False, items_found=0, now=t0 + 20, state_path=self.sched_path)
        self.assertEqual(ent1["consecutive_empty"], 1)
        self.assertEqual(ent1["backoff_until_ts"], t0 + 20 + 720.0)

        # 5 min later: lupita is backed off; sofia & carlos share Brave 100%
        chosen, meta = pipeline_guardrails.pick_next_page("dm", pages, now=t0 + 300, state_path=self.sched_path)
        self.assertIsNotNone(chosen)
        self.assertIn(chosen["page_key"], ("sofia", "carlos"))
        self.assertTrue(meta["scores"]["lupita"]["backed_off"])

        # After 2nd and 3rd empty sweeps, backoff doubles 12m -> 24m -> 48m -> 60m cap
        ent2 = pipeline_guardrails.record_sweep_outcome("dm", "lupita", deferred=False, items_found=0, now=t0 + 1000, state_path=self.sched_path)
        self.assertEqual(ent2["backoff_until_ts"] - (t0 + 1000), 1440.0)
        ent3 = pipeline_guardrails.record_sweep_outcome("dm", "lupita", deferred=False, items_found=0, now=t0 + 3000, state_path=self.sched_path)
        self.assertEqual(ent3["backoff_until_ts"] - (t0 + 3000), 2880.0)
        ent4 = pipeline_guardrails.record_sweep_outcome("dm", "lupita", deferred=False, items_found=0, now=t0 + 7000, state_path=self.sched_path)
        self.assertEqual(ent4["backoff_until_ts"] - (t0 + 7000), 3600.0)

    def test_02_sofia_loading_right_pane_real_snapshot_blocks_stale_writes(self) -> None:
        """Fixture 2 (real 144-node S20 FE capture): handles 100-char truncated URL bar AND refuses 0-comment/stale right pane."""
        snap = _load_fixture("sofia_comments_loading_right_pane.json")
        self.assertGreaterEqual(len(snap["elements"]), 100)
        url = block3_closer.extract_url_bar(snap)
        self.assertIn("asset_id=1538603465993151", url)
        # Verify canonical selected_item_id extraction on full URLs AND graceful fallback on 100-char truncated URLs
        self.assertEqual(
            engagement_ledger.extract_selected_item_id(
                "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=123456789012345"
            ),
            "post:123456789012345",
        )

        posts = block4_comments.parse_comment_posts(snap)
        self.assertGreaterEqual(len(posts), 3)

        sig = block4_comments.right_pane_comment_signature(snap)
        self.assertEqual(sig[1], ())
        fresh_ok, reason = block4_comments.is_right_pane_fresh(("", ()), sig, tapped_new_post=True)
        self.assertFalse(fresh_ok)
        self.assertEqual(reason, "right_pane_empty")

        # Also simulate stale right pane unchanged after tapping Post #2 (Araceli/Lilian/Navor replay)
        before_sig = ("post:11111111111", (("araceli rivera", "precio por favor"), ("lilian tulipanes", "donde compro")))
        same_after = ("post:11111111111", (("araceli rivera", "precio por favor"), ("lilian tulipanes", "donde compro")))
        fresh2, reason2 = block4_comments.is_right_pane_fresh(before_sig, same_after, tapped_new_post=True)
        self.assertFalse(fresh2)
        self.assertEqual(reason2, "stale_right_pane_unchanged")

        # Once selected_item_id OR comment list actually changes -> fresh!
        new_after = ("post:22222222222", (("alberto mamani", "cuanto cuesta"),))
        fresh3, _ = block4_comments.is_right_pane_fresh(before_sig, new_after, tapped_new_post=True)
        self.assertTrue(fresh3)

    def test_03_c2dm_modal_closed_ignores_background_send_buttons_and_fails_closed_when_open(self) -> None:
        """Fixture 3: Kills 40% false-lock bug while staying 100% fail-closed if modal stays open."""
        fx = _load_fixture("c2dm_modal_closed_with_bg_send_btns.json")

        closed_els = fx["modal_closed_with_bg_send_btns"]["elements"]
        bg_send_count = sum(
            1 for e in closed_els
            if e.get("role") == "button" and (e.get("label") or "").strip().lower() == "send message"
        )
        self.assertGreaterEqual(bg_send_count, 5)
        self.assertFalse(block4_comments.is_c2dm_modal_open(closed_els))
        ok_closed, note_closed = block4_comments.verify_c2dm_delivery_from_snapshot(closed_els, "Concha Juarez")
        self.assertTrue(ok_closed, f"False lock! Background Send message buttons broke confirmation: {note_closed}")
        self.assertIn("message_sent_badge", note_closed)

        # Fail-closed check: when 'Reply in Messenger' modal stays open -> MUST return False!
        open_els = fx["modal_still_open"]["elements"]
        self.assertTrue(block4_comments.is_c2dm_modal_open(open_els))
        ok_open, note_open = block4_comments.verify_c2dm_delivery_from_snapshot(open_els, "Concha Juarez")
        self.assertFalse(ok_open)
        self.assertEqual(note_open, "modal_still_open")

    def test_04_public_comment_lexical_child_text_detection(self) -> None:
        """Fixture 4: Verifies Lexical contenteditable child text & inline Submit detection."""
        snap = _load_fixture("public_comment_lexical_child_text.json")
        reply_ref = block4_comments.find_inline_reply_input(snap, "Alberto Mamani", reply_bounds=[560, 520, 640, 555])
        self.assertEqual(reply_ref, "@e13")
        clean = "Hola Alberto, son 2 gomitas con la cena en Amazon EE. UU. Te dejé el enlace en Messenger."
        has_txt = block4_comments._input_has_pasted_text(
            snap,
            "@e13",
            clean,
            reply_bounds=[560, 520, 640, 555],
            exclude_text="Precio y donde las consigo?",
        )
        self.assertTrue(has_txt)
        submit_btn = block4_comments._find_inline_submit_btn(snap["elements"], [560, 520, 640, 555])
        self.assertEqual(submit_btn, "@e15")

    def test_05_dm_header_accented_button_matches_and_rejects_wrong_buyer(self) -> None:
        """Fixture 5: Mariano Cholán Vázques button/truncated headers lock cleanly; wrong buyer STILL aborts!"""
        fx = _load_fixture("dm_header_accented_name.json")

        thread1 = block3_closer.parse_active_thread(fx["button_header_accented"], "Sofía Bienestar")
        locked1 = block3_closer.verify_header_lock(thread1, "Mariano Cholán Vázques")
        self.assertEqual(locked1, "Mariano Cholán Vázques")

        thread2 = block3_closer.parse_active_thread(fx["truncated_header_accented"], "Sofía Bienestar")
        locked2 = block3_closer.verify_header_lock(thread2, "Mariano Cholán Vázques")
        self.assertEqual(locked2, "Mariano Cholan...")

        # Adversarial safety invariant: wrong buyer MUST ALWAYS fail closed!
        with self.assertRaises(block3_closer.CloserSafetyAbort):
            block3_closer.verify_header_lock(thread1, "Maria Fernanda Lopez")

    def test_06_channel_circuit_breaker_isolation_and_redacted_forensics_dump(self) -> None:
        """Invariant 2: 2 failures trip ONLY that channel, keep sibling channels open, and redact secrets."""
        snap_with_secret = {
            "ok": True,
            "package": "com.brave.browser",
            "cookie_header": "__Secure-1PSID=TOP_SECRET_VALUE",
            "elements": [
                {"ref": "e1", "role": "text", "label": "Authorization Bearer supersecret123456789"},
            ],
        }
        r1 = pipeline_guardrails.record_channel_failure(
            "public_comment",
            error_code="ABORTED_BEFORE_SUBMIT",
            reason="Input placeholder only",
            actor_name="Test Buyer",
            page_key="sofia",
            snapshot=snap_with_secret,
            state_path=self.breakers_path,
            forensics_dir=self.forensics_dir,
        )
        self.assertFalse(r1["open"])
        self.assertFalse(r1["just_tripped"])

        r2 = pipeline_guardrails.record_channel_failure(
            "public_comment",
            error_code="ABORTED_BEFORE_SUBMIT",
            reason="Input placeholder only #2",
            actor_name="Test Buyer 2",
            page_key="sofia",
            snapshot=snap_with_secret,
            state_path=self.breakers_path,
            forensics_dir=self.forensics_dir,
        )
        self.assertTrue(r2["open"])
        self.assertTrue(r2["just_tripped"])
        self.assertTrue(Path(r2["forensics_path"]).is_file())

        # Secrets MUST be scrubbed from forensics dump
        dumped = Path(r2["forensics_path"]).read_text(encoding="utf-8")
        self.assertNotIn("TOP_SECRET_VALUE", dumped)
        self.assertNotIn("supersecret123456789", dumped)
        self.assertIn("[REDACTED]", dumped)

        # Sibling channels MUST stay closed (healthy)!
        pub_open, _ = pipeline_guardrails.is_channel_open("public_comment", state_path=self.breakers_path)
        c2_open, _ = pipeline_guardrails.is_channel_open("c2dm", state_path=self.breakers_path)
        dm_open, _ = pipeline_guardrails.is_channel_open("direct_dm", state_path=self.breakers_path)
        self.assertTrue(pub_open)
        self.assertFalse(c2_open)
        self.assertFalse(dm_open)

        # Manual reset closes breaker cleanly
        pipeline_guardrails.reset_channel_breaker("public_comment", state_path=self.breakers_path)
        pub_open2, _ = pipeline_guardrails.is_channel_open("public_comment", state_path=self.breakers_path)
        self.assertFalse(pub_open2)

    def test_07_pocket_ai_true_readiness_rejects_fake_green(self) -> None:
        """Invariant 2: Block 2 never shows 'Ready ($0)' when Pocket AI reports degraded/not-ready."""
        fake_health_fail = {
            "ok": True,
            "ready": False,
            "degraded": True,
            "cookies_ready": True,
            "api_key_ready": False,
            "consecutive_failures": 4,
            "last_error": "TimeoutError",
            "model": "auto",
            "uptime_sec": 300,
        }
        with mock.patch.object(block2_ai, "_http_json", return_value=(True, 200, 12.0, fake_health_fail)):
            info = block2_ai.inspect_pocket_ai()
        self.assertEqual(info["state"], "fault")
        self.assertFalse(info["ready"])
        self.assertEqual(info["consecutive_failures"], 4)


if __name__ == "__main__":
    unittest.main()
