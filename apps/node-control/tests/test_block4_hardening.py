#!/usr/bin/env python3
"""Unit tests for Workstream B (block4_comments + block2_ai) v2.9.0 zero-dup hardening."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NODE_DIR = Path(__file__).resolve().parents[1]
if str(NODE_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_DIR))

import block2_ai  # noqa: E402
import block3_closer  # noqa: E402
import block4_comments  # noqa: E402
import pages_registry  # noqa: E402


class FakeEngagementLedger:
    """In-memory deterministic ledger adhering to Workstream A's coordinated contract."""

    def __init__(self) -> None:
        self.items: dict[str, dict] = {}
        self.attempts: list[dict] = []
        self.scans: list[tuple] = []
        self._seq = 0

    def normalize_actor(self, name: str) -> str:
        return block4_comments._normalize_actor(name)

    def _key(self, asset_id: str, channel: str, actor_name: str, post_key: str = "") -> str:
        return f"{asset_id}|{channel}|{self.normalize_actor(actor_name)}|{post_key.strip().lower()}"

    def is_permanently_blocked(
        self,
        asset_id: str,
        channel: str,
        actor_name: str,
        post_key: str = "",
        inbound_text: str = "",
        db_path=None,
    ) -> tuple[bool, str]:
        k = self._key(asset_id, channel, actor_name, post_key)
        it = self.items.get(k)
        if not it:
            return False, ""
        if it["status"] in ("sent_confirmed", "unconfirmed_locked", "skipped_permanent"):
            return True, f"Already {it['status']}"
        return False, ""

    def begin_send_intent(
        self,
        *,
        page_key: str,
        asset_id: str,
        channel: str,
        actor_name: str,
        post_title: str = "",
        inbound_text: str = "",
        draft_text: str = "",
        score: int = 0,
        tier: str = "",
        sweep_id: str = "",
        trigger: str = "manual",
        steps=None,
        db_path=None,
    ) -> dict:
        blocked, reason = self.is_permanently_blocked(asset_id, channel, actor_name, post_key=post_title)
        if blocked:
            return {"allowed": False, "reason": reason, "item_id": None, "attempt_id": None, "idem_key": ""}
        self._seq += 1
        k = self._key(asset_id, channel, actor_name, post_title)
        item_id = f"item-{self._seq}"
        attempt_id = f"att-{self._seq}"
        self.items[k] = {"id": item_id, "status": "in_flight", "actor": actor_name, "channel": channel}
        self.attempts.append({"id": attempt_id, "item_id": item_id, "status": "in_flight", "steps": list(steps or [])})
        return {"allowed": True, "reason": "", "item_id": item_id, "attempt_id": attempt_id, "idem_key": k}

    def finalize_send_confirmed(self, item_id, attempt_id, *, outbound_text="", steps=None, total_ms=0.0, db_path=None):
        for it in self.items.values():
            if it["id"] == item_id:
                it["status"] = "sent_confirmed"
                it["outbound_text"] = outbound_text
        for a in self.attempts:
            if a["id"] == attempt_id:
                a["status"] = "sent_confirmed"
                a["steps"] = list(steps or [])

    def finalize_send_unconfirmed_locked(self, item_id, attempt_id, *, outbound_text="", reason="", steps=None, total_ms=0.0, db_path=None):
        for it in self.items.values():
            if it["id"] == item_id:
                it["status"] = "unconfirmed_locked"
                it["reason"] = reason
        for a in self.attempts:
            if a["id"] == attempt_id:
                a["status"] = "unconfirmed_locked"
                a["reason"] = reason
                a["steps"] = list(steps or [])

    def abort_before_submit(self, item_id, attempt_id, *, reason="", mark_skipped=False, steps=None, total_ms=0.0, db_path=None):
        new_status = "skipped_permanent" if mark_skipped else "aborted_pre_submit"
        for it in self.items.values():
            if it["id"] == item_id:
                it["status"] = new_status
                it["reason"] = reason
        for a in self.attempts:
            if a["id"] == attempt_id:
                a["status"] = new_status
                a["steps"] = list(steps or [])

    def record_attempt_only(self, **kwargs):
        self.attempts.append({"status": kwargs.get("outcome"), **kwargs})

    def record_scan_items(self, page_key, asset_id, channel, items, post_title="", db_path=None):
        self.scans.append((page_key, asset_id, channel, len(items), post_title))


class Block4HardeningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test_b4.db"
        block3_closer.init_db(self.db_path).close()
        self.orig_caches = (
            dict(block4_comments._COMMENTS_CACHE),
            dict(block4_comments._COMMENTS_CACHE_BY_PAGE),
        )
        block4_comments._COMMENTS_CACHE.clear()
        block4_comments._COMMENTS_CACHE.update(block4_comments._empty_page_cache())
        block4_comments._COMMENTS_CACHE_BY_PAGE.clear()
        block4_comments._COMMENTS_CACHE_BY_PAGE["sofia"] = block4_comments._COMMENTS_CACHE

    def tearDown(self) -> None:
        block4_comments._COMMENTS_CACHE.clear()
        block4_comments._COMMENTS_CACHE.update(self.orig_caches[0])
        block4_comments._COMMENTS_CACHE_BY_PAGE.clear()
        block4_comments._COMMENTS_CACHE_BY_PAGE.update(self.orig_caches[1])
        block4_comments._set_cur_page(None)
        self.tmp.cleanup()

    def test_block2_medical_regex_and_sofia_dm_required_url(self):
        # 'te mando el enlace' must NOT trigger FORBIDDEN_MEDICAL_RE
        self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search("Hola amiga, te mando el enlace por aqui"))
        self.assertIsNotNone(block2_ai.FORBIDDEN_DM_CTA_RE.search("te mando el enlace"))

        # Newly added Spanish medical claims MUST be blocked
        for term in ["glucosa", "azúcar en la sangre", "prediabetes", "diabético", "diabéticas", "colesterol", "hipertensión", "remedio", "adelgazar"]:
            ok, issues = block2_ai.lint_sofia_text(f"Ayuda con {term} en Amazon EE. UU.", require_amazon=True)
            self.assertFalse(ok, f"Expected medical term '{term}' to be blocked")
            self.assertTrue(any("medical" in i.lower() for i in issues))

        # 'sin azúcar' remains allowed
        ok_clean, issues_clean = block2_ai.lint_sofia_text(
            f"Son 2 gomitas sin azúcar con la cena en Amazon EE. UU. {block2_ai.BIO_LINK}",
            require_amazon=True,
            required_url=block2_ai.BIO_LINK,
        )
        self.assertTrue(ok_clean, issues_clean)

        # run_live_ai_prompt for sofia_dm enforces required_url=BIO_LINK
        with mock.patch.object(
            block2_ai,
            "_http_json",
            return_value=(True, 200, 25.0, {"ok": True, "text": "Solo en Amazon EE. UU. 2 gomitas sin azúcar con la cena.", "latency_ms": 25}),
        ):
            res = block2_ai.run_live_ai_prompt(preset="sofia_dm")
        self.assertTrue(res["ok"])
        self.assertFalse(res["lint_ok"])
        self.assertTrue(any("Missing required link" in i for i in res["lint_issues"]))

    def test_comment_hot_re_and_zero_link_linter(self):
        # COMMENT_HOT_RE must NOT match 'así' or 'siempre'
        s_asi = block4_comments.score_comment("Ana", "Así es amiga siempre las veo")
        self.assertNotEqual(s_asi["tier"], "hot")

        # COMMENT_HOT_RE MUST match '¿Cuánto cuesta en México?'
        s_mx = block4_comments.score_comment("Carlos", "¿Cuánto cuesta en México?")
        self.assertEqual(s_mx["tier"], "hot")
        self.assertTrue(s_mx["c2dm_eligible"])

        # 0-Link linter catches obfuscated URLs and DM bait
        for bad in [
            "Búscalas en linktw . in/lpsneg",
            "Mira linktwin[.]co/slgfhg",
            "Entra a linktr.ee/sofia",
            "Ve a miperfil.bio hoy",
            "Ve a ofertas.app ya",
            "Comenta precio para enviarte info",
            "Hola amiga te mando el enlace ahorita",
        ]:
            ok, _ = block4_comments.lint_public_comment_reply(bad)
            self.assertFalse(ok, f"Expected 0-Link linter to block: {bad}")

        ok_good, errs = block4_comments.lint_public_comment_reply("¡Hola Carlos! Son 2 gomitas sin azúcar con la cena, disponibles en Amazon EE. UU.")
        self.assertTrue(ok_good, errs)

    def test_parse_post_comments_spanish_timestamps_badges_multiline_and_dom_inline_reply(self):
        snap = {
            "ok": True,
            "elements": [
                # Comment 1: Carlos Mendez with 'Author' badge, '1 h' Spanish timestamp, 2-line comment, followed by Sofía's inline reply!
                {"ref": "1", "role": "button", "label": "Carlos Mendez", "bounds": [500, 200, 650, 230]},
                {"ref": "2", "role": "button", "label": "Author", "bounds": [660, 200, 720, 230]},
                {"ref": "3", "role": "button", "label": "1 h", "bounds": [730, 200, 770, 230]},
                {"ref": "4", "role": "text", "label": "Hola, cuánto cuesta", "bounds": [500, 235, 880, 260]},
                {"ref": "5", "role": "text", "label": "en México?", "bounds": [500, 262, 720, 285]},
                {"ref": "6", "role": "button", "label": "Me gusta", "bounds": [500, 290, 560, 315]},
                {"ref": "7", "role": "button", "label": "Reply", "bounds": [570, 290, 620, 315]},
                {"ref": "8", "role": "button", "label": "Send message", "bounds": [630, 290, 740, 315]},
                # Inline reply by Carlos Rutina Real (another one of our pages!)
                {"ref": "9", "role": "button", "label": "Carlos Rutina Real", "bounds": [540, 330, 700, 355]},
                {"ref": "10", "role": "button", "label": "Hace 5 min", "bounds": [710, 330, 790, 355]},
                {"ref": "11", "role": "text", "label": "¡Hola compa! Te escribí por Messenger.", "bounds": [540, 360, 920, 385]},
                {"ref": "12", "role": "button", "label": "Reply", "bounds": [540, 395, 590, 420]},
                # Comment 2: Elena Gomez with collapsed "Sofía Bienestar respondió" DOM indicator
                {"ref": "20", "role": "button", "label": "Elena Gomez", "bounds": [500, 440, 640, 470]},
                {"ref": "21", "role": "text", "label": "Hace 5 min", "bounds": [650, 440, 740, 470]},
                {"ref": "22", "role": "text", "label": "Precio por favor", "bounds": [500, 475, 800, 500]},
                {"ref": "23", "role": "button", "label": "Responder", "bounds": [500, 510, 580, 535]},
                {"ref": "24", "role": "button", "label": "Enviar mensaje", "bounds": [590, 510, 700, 535]},
                {"ref": "25", "role": "text", "label": "Sofía Bienestar respondió · 1 respuesta", "bounds": [540, 545, 850, 570]},
                # Comment 3: Unhandled buyer Rosa Diaz
                {"ref": "30", "role": "button", "label": "Rosa Diaz", "bounds": [500, 600, 640, 630]},
                {"ref": "31", "role": "button", "label": "2 replies", "bounds": [650, 600, 730, 630]},
                {"ref": "32", "role": "text", "label": "Sirve para envíos a Texas?", "bounds": [500, 635, 850, 660]},
                {"ref": "33", "role": "button", "label": "Reply", "bounds": [500, 670, 560, 695]},
            ],
        }
        parsed = block4_comments.parse_post_comments(snap)
        by_author = {c["author"]: c for c in parsed}
        self.assertIn("Carlos Mendez", by_author)
        self.assertEqual(by_author["Carlos Mendez"]["age"], "1 h")
        self.assertEqual(by_author["Carlos Mendez"]["text"], "Hola, cuánto cuesta en México?")
        self.assertTrue(by_author["Carlos Mendez"]["already_replied"])
        self.assertFalse(by_author["Carlos Mendez"]["needs_reply"])

        self.assertIn("Elena Gomez", by_author)
        self.assertTrue(by_author["Elena Gomez"]["already_replied"])
        self.assertFalse(by_author["Elena Gomez"]["needs_reply"])

        self.assertEqual(by_author["Carlos Rutina Real"]["tier"], "page")

        self.assertIn("Rosa Diaz", by_author)
        self.assertFalse(by_author["Rosa Diaz"]["already_replied"])
        self.assertTrue(by_author["Rosa Diaz"]["needs_reply"])

    def test_find_inline_reply_input_rejects_top_level_boxes(self):
        # Top-level 'Write a comment' and distant 'Reply as Sofía Bienestar' must be rejected
        snap_top_only = {
            "elements": [
                {"ref": "e1", "role": "input", "bounds": [530, 1200, 920, 1240], "label": "Write a comment..."},
                {"ref": "e2", "role": "input", "bounds": [530, 1500, 920, 1540], "label": "Reply as Sofía Bienestar"},
            ]
        }
        self.assertIsNone(block4_comments.find_inline_reply_input(snap_top_only, "Rosa Diaz", [560, 400, 620, 430]))

        # Even close to reply_bounds, 'Write a comment' top-level box must NEVER match
        snap_write_near = {
            "elements": [
                {"ref": "e3", "role": "input", "bounds": [530, 450, 920, 490], "label": "Write a comment"},
            ]
        }
        self.assertIsNone(block4_comments.find_inline_reply_input(snap_write_near, "Rosa Diaz", [560, 400, 620, 430]))

        # Explicit @mention match works even without bounds
        snap_mention = {
            "elements": [
                {"ref": "e4", "role": "input", "bounds": [550, 720, 920, 760], "label": "@Rosa Diaz"},
            ]
        }
        self.assertEqual(block4_comments.find_inline_reply_input(snap_mention, "Rosa Diaz", None), "@e4")

    def test_send_public_comment_never_double_submits_and_honors_write_ahead_lock(self):
        ledger = FakeEngagementLedger()
        reply_text = "¡Hola Carlos! Son 2 gomitas sin azúcar con la cena en Amazon EE. UU."
        snap1 = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "10", "role": "button", "label": "Carlos Mendez", "bounds": [500, 300, 650, 330]},
                {"ref": "11", "role": "text", "label": "Cuánto cuesta?", "bounds": [500, 335, 800, 365]},
                {"ref": "12", "role": "button", "label": "Reply", "bounds": [560, 375, 620, 405]},
            ],
        }
        snap2 = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "10", "role": "button", "label": "Carlos Mendez", "bounds": [500, 220, 650, 250]},
                {"ref": "11", "role": "text", "label": "Cuánto cuesta?", "bounds": [500, 255, 800, 285]},
                {"ref": "12", "role": "button", "label": "Reply", "bounds": [560, 295, 620, 325]},
                {"ref": "20", "role": "input", "bounds": [560, 340, 900, 380], "label": "Carlos Mendez"},
            ],
        }
        mid_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "20", "role": "input", "bounds": [560, 340, 900, 380], "label": " " + reply_text},
                {"ref": "21", "role": "button", "label": "Comentar", "bounds": [820, 345, 910, 380]},
            ],
        }
        post_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "30", "role": "text", "label": reply_text, "bounds": [540, 390, 910, 430]},
            ],
        }

        act_calls: list[dict] = []

        def fake_http(method, url, body=None, timeout=25.0):
            if url.endswith("/act"):
                act_calls.append(dict(body or {}))
            return (True, 200, 5.0, {"ok": True})

        snaps = [snap2, mid_snap, post_snap]

        with mock.patch.object(block4_comments, "engagement_ledger", ledger), \
             mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(snap1, "1538603465993151", {"author": "Carlos Mendez", "text": "Cuánto cuesta?", "reply_ref": "@12", "score": 90, "tier": "hot"})), \
             mock.patch.object(block4_comments, "_snap_comments_page", side_effect=lambda navigate=False: snaps.pop(0)), \
             mock.patch.object(block4_comments, "_http_json", side_effect=fake_http), \
             mock.patch.object(block4_comments.time, "sleep", return_value=None):
            res1 = block4_comments.send_public_comment_reply("Carlos Mendez", reply_text, db_path=self.db_path)

        self.assertTrue(res1["ok"])
        self.assertTrue(res1["sent"])
        # Verify paste used submit=False and explicit submit button tapped EXACTLY ONCE (never submit=True!)
        type_calls = [c for c in act_calls if c.get("action") == "type"]
        submit_taps = [c for c in act_calls if c.get("action") == "tap" and c.get("target") == "@21"]
        self.assertEqual(len(type_calls), 1)
        self.assertFalse(type_calls[0]["submit"])
        self.assertEqual(len(submit_taps), 1)

        # Second send to same commenter is blocked immediately with 0 Brave actions!
        act_calls.clear()
        with mock.patch.object(block4_comments, "engagement_ledger", ledger):
            res2 = block4_comments.send_public_comment_reply("Carlos Mendez", reply_text, db_path=self.db_path)
        self.assertFalse(res2["sent"])
        self.assertTrue(res2.get("blocked_duplicate"))
        self.assertEqual(len(act_calls), 0)

    def test_ambiguous_post_send_locks_as_unconfirmed_and_blocks_retry(self):
        ledger = FakeEngagementLedger()
        reply_text = "¡Hola Ana! Son 2 gomitas sin azúcar en Amazon EE. UU."
        snap1 = {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": [{"ref": "12", "role": "button", "label": "Reply", "bounds": [560, 295, 620, 325]}]}
        snap2 = {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": [{"ref": "12", "role": "button", "label": "Reply", "bounds": [560, 295, 620, 325]}, {"ref": "20", "role": "input", "bounds": [560, 340, 900, 380], "label": "Ana Ruiz"}]}
        mid_snap = {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": [{"ref": "20", "role": "input", "bounds": [560, 340, 900, 380], "label": " " + reply_text}, {"ref": "21", "role": "button", "label": "Comment", "bounds": [820, 345, 910, 380]}]}
        # Post-send snaps still show text stuck inside input & absent from non-input DOM -> ambiguous!
        ambig_snap = {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": [{"ref": "20", "role": "input", "bounds": [560, 340, 900, 380], "label": " " + reply_text}]}

        snaps = [snap2, mid_snap, ambig_snap, ambig_snap, ambig_snap, ambig_snap, ambig_snap]
        with mock.patch.object(block4_comments, "engagement_ledger", ledger), \
             mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(snap1, "1538603465993151", {"author": "Ana Ruiz", "text": "Precio?", "reply_ref": "@12", "score": 90, "tier": "hot"})), \
             mock.patch.object(block4_comments, "_snap_comments_page", side_effect=lambda navigate=False: snaps.pop(0)), \
             mock.patch.object(block4_comments, "_http_json", return_value=(True, 200, 5.0, {"ok": True})), \
             mock.patch.object(block4_comments.time, "sleep", return_value=None):
            res = block4_comments.send_public_comment_reply("Ana Ruiz", reply_text, db_path=self.db_path)

        self.assertFalse(res["sent"])
        self.assertTrue(res.get("unconfirmed_locked"))
        blocked, reason = ledger.is_permanently_blocked("1538603465993151", "public_comment", "Ana Ruiz")
        self.assertTrue(blocked)
        self.assertIn("unconfirmed_locked", reason)

        # Next attempt is blocked permanently!
        with mock.patch.object(block4_comments, "engagement_ledger", ledger):
            res_retry = block4_comments.send_public_comment_reply("Ana Ruiz", reply_text, db_path=self.db_path)
        self.assertFalse(res_retry["sent"])
        self.assertTrue(res_retry.get("blocked_duplicate"))

    def test_c2dm_modal_scoping_and_missing_send_message_permanent_skip(self):
        ledger = FakeEngagementLedger()
        # 1. Elvia Ruiz: no Send message button -> abort_before_submit(mark_skipped=True)
        with mock.patch.object(block4_comments, "engagement_ledger", ledger), \
             mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=({"ok": True}, "1538603465993151", {"author": "Elvia Ruiz", "text": "Precio?", "reply_ref": "@1", "c2dm_ref": "", "score": 90, "tier": "hot"})), \
             mock.patch.object(block4_comments, "get_comment_rates", return_value={"c2dm": {"allowed": True, "hr_count": 0, "day_count": 0}}):
            r_no_btn = block4_comments.send_c2dm_private_reply(
                "Elvia Ruiz",
                f"Hola Elvia! En Amazon EE. UU. tienes el frasco: {block4_comments.BIO_LINK}",
                db_path=self.db_path,
            )
        self.assertFalse(r_no_btn["sent"])
        blocked, reason = ledger.is_permanently_blocked("1538603465993151", "c2dm", "Elvia Ruiz")
        self.assertTrue(blocked)
        self.assertIn("skipped_permanent", reason)

        # 2. Modal input scoping ignores background search input outside modal bounds
        modal_els = [
            {"ref": "bg_search", "role": "input", "label": "Search comments", "bounds": [50, 100, 400, 140]},
            {"ref": "bg_top", "role": "input", "label": "Reply as Sofía", "bounds": [300, 200, 700, 240]},
            {"ref": "hdr", "role": "text", "label": "Reply in Messenger", "bounds": [300, 400, 560, 440]},
            {"ref": "recip", "role": "text", "label": "Maria Lopez", "bounds": [300, 450, 560, 485]},
            {"ref": "modal_inp", "role": "input", "label": "Write a message", "bounds": [300, 520, 760, 620]},
            {"ref": "send_btn", "role": "button", "label": "Send Message", "bounds": [620, 660, 760, 700]},
        ]
        after_els = [{"ref": "done", "role": "text", "label": "Comment inbox", "bounds": [100, 100, 300, 130]}]
        snaps = [
            {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": modal_els},
            {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": after_els},
        ]
        act_calls: list[dict] = []

        def fake_http(method, url, body=None, timeout=25.0):
            if url.endswith("/act"):
                act_calls.append(dict(body or {}))
            return (True, 200, 5.0, {"ok": True})

        with mock.patch.object(block4_comments, "engagement_ledger", ledger), \
             mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=({"ok": True}, "1538603465993151", {"author": "Maria Lopez", "text": "Precio?", "c2dm_ref": "@c1"})), \
             mock.patch.object(block4_comments, "_snap_comments_page", side_effect=lambda navigate=False: snaps.pop(0)), \
             mock.patch.object(block4_comments, "_http_json", side_effect=fake_http), \
             mock.patch.object(block4_comments, "get_comment_rates", return_value={"c2dm": {"allowed": True, "hr_count": 0, "day_count": 0}}), \
             mock.patch.object(block4_comments.time, "sleep", return_value=None):
            r_ok = block4_comments.send_c2dm_private_reply(
                "Maria Lopez",
                f"Hola Maria! En Amazon EE. UU. tienes el frasco: {block4_comments.BIO_LINK}",
                db_path=self.db_path,
            )
        self.assertTrue(r_ok["sent"])
        paste_targets = [c.get("target") for c in act_calls if c.get("action") == "type"]
        self.assertEqual(paste_targets, ["@modal_inp"])

    def test_multipage_cache_isolation_dm_link_pause_and_draft_recovery(self):
        # 1. Per-page cache isolation (sofia vs carlos vs lupita)
        c_sof = block4_comments._get_page_cache("sofia")
        c_car = block4_comments._get_page_cache("carlos")
        c_lup = block4_comments._get_page_cache("lupita")
        c_sof["active_post_title"] = "Reel Sofia"
        c_car["active_post_title"] = "Reel Carlos"
        c_lup["active_post_title"] = "Reel Lupita"
        self.assertEqual(block4_comments._COMMENTS_CACHE["active_post_title"], "Reel Sofia")
        self.assertEqual(block4_comments._COMMENTS_CACHE_BY_PAGE["carlos"]["active_post_title"], "Reel Carlos")
        self.assertEqual(block4_comments._COMMENTS_CACHE_BY_PAGE["lupita"]["active_post_title"], "Reel Lupita")

        # 2. _cur_dm_link prefers page.dm_link over bio_link
        with block4_comments._PageContext(page={"page_key": "lupita", "page_name": "Doña Lupita Sin Filtro", "bio_link": "https://linktwin.co/zrpgtq", "dm_link": "https://linktwin.co/dfmzia"}):
            self.assertEqual(block4_comments._cur_dm_link(), "https://linktwin.co/dfmzia")
            # Draft recovery replaces wrong link & trims oversized public/C2DM cleanly
            long_pub = "Hola mija! " + ("son dos gomitas sin azúcar con la cena en Amazon EE. UU. " * 4)
            long_dm = "Hola mija! Son 2 gomitas sin azúcar en Amazon EE. UU. https://linktw.in/lpsneg " + ("muy prácticas para ti " * 20)
            with mock.patch.object(
                block4_comments,
                "_http_json",
                return_value=(True, 200, 40.0, {"ok": True, "text": f"**PUBLICO:** {long_pub}\n**C2DM:** {long_dm}"}),
            ):
                draft = block4_comments.draft_comment_and_c2dm("Luz", "Cuánto cuesta?")
            self.assertTrue(draft["ok"])
            self.assertLessEqual(len(draft["public_reply"]), 160)
            self.assertLessEqual(len(draft["c2dm_reply"]), 410)
            self.assertIn("https://linktwin.co/dfmzia", draft["c2dm_reply"])
            self.assertNotIn("lpsneg", draft["c2dm_reply"])
            self.assertTrue(draft["c2dm_lint_ok"], draft["c2dm_lint_issues"])

        # 3. save_auto_config clamps min_score to 45..95 and preserves 65
        orig_cfg_file = block4_comments.AUTO_CFG_FILE
        try:
            block4_comments.AUTO_CFG_FILE = Path(self.tmp.name) / "auto.json"
            s_low = block4_comments.save_auto_config({"min_score": 20})
            self.assertEqual(s_low["min_score"], 45)
            s_65 = block4_comments.save_auto_config({"min_score": 65})
            self.assertEqual(s_65["min_score"], 65)
            self.assertEqual(block4_comments.load_auto_config()["min_score"], 65)
        finally:
            block4_comments.AUTO_CFG_FILE = orig_cfg_file

        # 4. VIP alerts: Bulk allowed, complaint/refund/issue skipped
        picked = block4_comments.select_auto_comment_candidates([
            {"author": "Bulk Buyer", "tier": "hot", "score": 90, "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True, "vip_alert": "Bulk / Multi-bottle buyer"},
            {"author": "Angry Buyer", "tier": "hot", "score": 95, "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True, "vip_alert": "Order issue / Complaint — handle personally"},
        ], min_score=65, max_per_sweep=2)
        self.assertEqual([c["author"] for c in picked], ["Bulk Buyer"])

        # 5. Per-page comments_paused skips Carlos without pausing Sofía
        with mock.patch.object(pages_registry, "is_page_block_paused", side_effect=lambda pk, blk: pk == "carlos" and blk == "comments", create=True), \
             mock.patch.object(block4_comments, "load_auto_config", return_value=dict(block4_comments.DEFAULT_AUTO_CONFIG, paused=False, circadian_sleep_enabled=False)):
            r_carlos = block4_comments.run_auto_comments_sweep(page=pages_registry.get_page("carlos"))
        self.assertTrue(r_carlos["skipped"])
        self.assertIn("carlos", r_carlos["reason"].lower())


if __name__ == "__main__":
    unittest.main()
