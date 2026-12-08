#!/usr/bin/env python3
"""Regression tests for Non-US Auto-Nudge Exclusion & Mention-Safe Public Comment Paste."""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block3_closer
import block4_comments
import buyer_memory


class TestNonUsNudgeAndMentionCursor(unittest.TestCase):
    def test_01_non_us_city_detection_and_zero_us_false_positives(self) -> None:
        for non_us in ("Montería", "Saludos desde Monteria", "Bucaramanga Colombia", "Arequipa", "Punta Cana", "Sevilla"):
            self.assertTrue(bool(block3_closer.detect_non_us_latam(non_us)), f"Expected non-US match for {non_us!r}")
        for us_city in (
            "San Jose, California",
            "Atlanta, Georgia",
            "Carolina del Norte",
            "Valencia, CA",
            "Hola soy Carlos Ponce de León desde Miami",
        ):
            self.assertFalse(bool(block3_closer.detect_non_us_latam(us_city)), f"False positive on US buyer: {us_city!r}")

    def test_02_list_nudge_candidates_excludes_non_us_across_full_history_and_closures(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "mem.db"
            t_old = time.time() - 30 * 3600

            # Case A: Claudia Beltran mentioned Monteria in message #1, then "Gracias" in message #2 + US-only closure outbound
            buyer_memory.ingest_buyer_touchpoint(
                "Claudia Beltran",
                inbound_messages=["Hola desde Montería", "Muchas gracias"],
                outbound_messages=[
                    "¡Qué gusto saludarte hasta Montería, Claudia! Por ahora las gomitas solo se venden en Amazon EE. UU. y no hacemos envíos directos. https://linktwin.co/slgfhg"
                ],
                page_key="carlos",
                db_path=db,
            )
            # Case B: Buyer from unlisted small town, but we ALREADY sent a US-only closure reply
            buyer_memory.ingest_buyer_touchpoint(
                "Rosa Smalltown",
                inbound_messages=["Hola, estoy en un pueblito"],
                outbound_messages=[
                    "Por ahora solo se venden en Amazon EE. UU. y no hacemos envíos directos; si tienes familiar o conocido allá aquí está: https://linktw.in/lpsneg"
                ],
                page_key="sofia",
                db_path=db,
            )
            # Case C: Genuine US buyer from Atlanta who received link >24h ago -> MUST stay eligible!
            buyer_memory.ingest_buyer_touchpoint(
                "Maribel Atlanta",
                inbound_messages=["Hola desde Atlanta, Georgia"],
                outbound_messages=[
                    "¡Qué lindo saludarte hasta Atlanta! Aquí tienes el enlace en Amazon EE. UU.: https://linktw.in/lpsneg"
                ],
                page_key="sofia",
                db_path=db,
            )

            # Backdate timestamps 30h so R1 (>=20h silent) would fire if not excluded
            conn = buyer_memory.init_memory_db(db)
            conn.execute("UPDATE buyer_profiles SET last_inbound_at=?, last_outbound_at=?, link_sent_at=?", (t_old - 60, t_old, t_old))
            conn.commit()
            conn.close()

            res = buyer_memory.list_nudge_candidates("all", db_path=db)
            names = [c["display_name"] for c in res["candidates"]]
            self.assertNotIn("Claudia Beltran", names)
            self.assertNotIn("Rosa Smalltown", names)
            self.assertIn("Maribel Atlanta", names)

    def test_03_public_comment_prefers_focused_paste_to_preserve_mention_and_falls_back(self) -> None:
        # Verify the @focused-first helper logic and fallback path in send_public_comment_reply
        calls: list[dict] = []
        reply_text = "¡Hola Maribel! El frasco trae 60 gomitas sin azúcar en Amazon EE. UU., revisa tu Messenger."

        def make_snap(has_pasted: bool, has_submit: bool = True, delivered: bool = False):
            els = [
                {"ref": "e10", "role": "button", "label": "Reply", "bounds": [300, 600, 380, 640]},
                {
                    "ref": "e20",
                    "role": "input",
                    "label": ("Maribel Quintanilla " + reply_text) if has_pasted else "Reply as Sofía Bienestar",
                    "bounds": [300, 650, 720, 720],
                },
            ]
            if has_submit:
                els.append({"ref": "e21", "role": "button", "label": "Comment", "bounds": [730, 660, 790, 710]})
            if delivered:
                els.append({"ref": "e30", "role": "text", "label": "Maribel Quintanilla " + reply_text, "bounds": [300, 740, 780, 800]})
            return {"ok": True, "package": "com.brave.browser", "elements": els}

        def fake_http(method, url, payload=None, timeout=10.0):
            if payload:
                calls.append(dict(payload))
            return True, 200, "", {"ok": True}

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "b4.db"
            # Scenario 1: @focused succeeds cleanly -> NEVER calls type with target='@e20'
            snap_seq = [
                make_snap(has_pasted=False, has_submit=False),                  # snap2 after tapping Reply
                make_snap(has_pasted=True, has_submit=True),                    # chk_snap after @focused
                make_snap(has_pasted=True, has_submit=True),                    # mid_snap confirm
                make_snap(has_pasted=False, has_submit=False, delivered=True),  # post-submit snap
            ]
            it = iter(snap_seq)
            with (
                mock.patch.object(block4_comments.node_platform, "IS_PC", False),
                mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(make_snap(False, False), "1538603465993151", {"reply_ref": "@e10", "text": "What is the price", "already_replied": False})),
                mock.patch.object(block4_comments, "_snap_comments_page", side_effect=lambda **kw: next(it, make_snap(False, False, delivered=True))),
                mock.patch.object(block4_comments.block3_closer, "assert_brave_valid", return_value=None),
                mock.patch.object(block4_comments, "_refresh_reply_bounds_in_snap", return_value=[300, 600, 380, 640]),
                mock.patch.object(block4_comments, "find_inline_reply_input", return_value="@e20"),
                mock.patch.object(block4_comments, "_http_json", side_effect=fake_http),
                mock.patch.object(block4_comments, "get_comment_rates", return_value={"public_comment": {"allowed": True}}),
                mock.patch.object(block4_comments, "_ledger_is_blocked", return_value=(False, "")),
                mock.patch.object(block4_comments, "_ledger_begin_send_intent", return_value={"allowed": True, "item_id": 1, "attempt_id": 1, "idem_key": "k1"}),
                mock.patch.object(block4_comments, "_ledger_confirm", return_value=None),
                mock.patch.object(block4_comments.block3_closer, "record_send", return_value=None),
                mock.patch.object(block4_comments.qa_screenshots, "capture_qa_evidence", return_value=None),
                mock.patch("time.sleep", return_value=None),
            ):
                res = block4_comments.send_public_comment_reply("Maribel Quintanilla", reply_text, page_key="sofia", db_path=db)
                self.assertTrue(res.get("sent"), res)
                type_calls = [c for c in calls if c.get("action") == "type"]
                self.assertEqual(len(type_calls), 1)
                self.assertEqual(type_calls[0]["target"], "@focused")

            # Scenario 2: @focused ignored by Lexical -> automatically falls back to '@e20'
            calls.clear()
            snap_seq2 = [
                make_snap(has_pasted=False, has_submit=False),                  # snap2
                make_snap(has_pasted=False, has_submit=False),                  # chk_snap: @focused didn't stick!
                make_snap(has_pasted=True, has_submit=True),                    # mid_snap after fallback @e20
                make_snap(has_pasted=False, has_submit=False, delivered=True),  # post-submit
            ]
            it2 = iter(snap_seq2)
            with (
                mock.patch.object(block4_comments.node_platform, "IS_PC", False),
                mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(make_snap(False, False), "1538603465993151", {"reply_ref": "@e10", "text": "What is the price", "already_replied": False})),
                mock.patch.object(block4_comments, "_snap_comments_page", side_effect=lambda **kw: next(it2, make_snap(False, False, delivered=True))),
                mock.patch.object(block4_comments.block3_closer, "assert_brave_valid", return_value=None),
                mock.patch.object(block4_comments, "_refresh_reply_bounds_in_snap", return_value=[300, 600, 380, 640]),
                mock.patch.object(block4_comments, "find_inline_reply_input", return_value="@e20"),
                mock.patch.object(block4_comments, "_http_json", side_effect=fake_http),
                mock.patch.object(block4_comments, "get_comment_rates", return_value={"public_comment": {"allowed": True}}),
                mock.patch.object(block4_comments, "_ledger_is_blocked", return_value=(False, "")),
                mock.patch.object(block4_comments, "_ledger_begin_send_intent", return_value={"allowed": True, "item_id": 2, "attempt_id": 2, "idem_key": "k2"}),
                mock.patch.object(block4_comments, "_ledger_confirm", return_value=None),
                mock.patch.object(block4_comments.block3_closer, "record_send", return_value=None),
                mock.patch.object(block4_comments.qa_screenshots, "capture_qa_evidence", return_value=None),
                mock.patch("time.sleep", return_value=None),
            ):
                res2 = block4_comments.send_public_comment_reply("Maribel Quintanilla", reply_text, page_key="sofia", db_path=db)
                self.assertTrue(res2.get("sent"), res2)
                type_calls2 = [c for c in calls if c.get("action") == "type"]
                self.assertEqual([c["target"] for c in type_calls2], ["@focused", "@e20"])


if __name__ == "__main__":
    unittest.main()
