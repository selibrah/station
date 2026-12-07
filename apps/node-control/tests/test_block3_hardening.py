#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("NODE_CONTROL_DISABLE_WATCHDOG", "1")

import block3_closer  # noqa: E402
import block10_safety  # noqa: E402
import pages_registry  # noqa: E402
import server  # noqa: E402


class TestBlock3Hardening(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "brave_test.db"
        self.pause_file = self.tmp_path / ".closer_paused"
        self.pages_file = self.tmp_path / "pages_registry.json"
        self.orig_db = block3_closer.STATE_DB
        self.orig_pause = block3_closer.CLOSER_PAUSE_FILE
        self.orig_pages_file = pages_registry.PAGES_FILE
        block3_closer.STATE_DB = self.db_path
        block3_closer.CLOSER_PAUSE_FILE = self.pause_file
        pages_registry.PAGES_FILE = self.pages_file
        block3_closer._CLOSER_CACHE_BY_PAGE.clear()
        block3_closer._CLOSER_CACHE_BY_PAGE["sofia"] = {
            "last_scan_ts": 0.0,
            "last_enrich_ts": 0.0,
            "asset_verified": "",
            "leads": [],
            "active_draft": None,
        }

    def tearDown(self) -> None:
        block3_closer.STATE_DB = self.orig_db
        block3_closer.CLOSER_PAUSE_FILE = self.orig_pause
        pages_registry.PAGES_FILE = self.orig_pages_file
        self.tmp.cleanup()

    def test_header_lock_rejects_left_pane_and_accepts_truncated_accented_right_pane(self):
        # Left-column inbox row (x=220 < 440) MUST NEVER appear in header_candidates
        snap_left_only = {
            "elements": [
                {"role": "text", "label": "Jose Carlos Urrutia Paz", "bounds": [220, 260, 410, 295]},
                {"role": "text", "label": "Different Buyer", "bounds": [480, 220, 720, 260]},
            ]
        }
        th_left = block3_closer.parse_active_thread(snap_left_only, "Sofía Bienestar")
        self.assertEqual(th_left["header_candidates"], ["Different Buyer"])
        with self.assertRaises(block3_closer.CloserSafetyAbort):
            block3_closer.verify_header_lock(th_left, "Jose Carlos Urrutia Paz", expected_preview="Precio")

        # Right-pane header supports truncated "..." and accent folding
        snap_right_trunc = {
            "elements": [
                {"role": "text", "label": "Sandra Luz Anguiano...", "bounds": [460, 210, 760, 250]},
            ]
        }
        th_trunc = block3_closer.parse_active_thread(snap_right_trunc, "Sofía Bienestar")
        self.assertEqual(
            block3_closer.verify_header_lock(th_trunc, "Sandra Luz Anguiano Perez"),
            "Sandra Luz Anguiano...",
        )

        snap_accented = {
            "elements": [
                {"role": "text", "label": "José Carlos Urrutia Paz", "bounds": [460, 210, 760, 250]},
            ]
        }
        th_acc = block3_closer.parse_active_thread(snap_accented, "Sofía Bienestar")
        self.assertEqual(
            block3_closer.verify_header_lock(th_acc, "Jose Carlos Urrutia Paz"),
            "José Carlos Urrutia Paz",
        )

        # Generic short previews ("Hola"/"Precio") must NOT pass preview fallback
        th_generic = {"seen_buyer": "", "header_candidates": [], "buyer_messages": ["Precio", "Hola"]}
        with self.assertRaises(block3_closer.CloserSafetyAbort):
            block3_closer.verify_header_lock(th_generic, "New Buyer", expected_preview="Precio")

        # Unique >=18-char preview IS allowed
        th_long_prev = {
            "seen_buyer": "",
            "header_candidates": [],
            "buyer_messages": ["Hola buenas tardes cuanto cuesta el frasco en Texas?"],
        }
        self.assertEqual(
            block3_closer.verify_header_lock(
                th_long_prev,
                "New Buyer",
                expected_preview="Hola buenas tardes cuanto cuesta el frasco en Texas?",
            ),
            "New Buyer",
        )

    def test_long_wrapped_outbound_bubble_and_sidebar_filtering(self):
        snap = {
            "elements": [
                # Left inbox button (x < 440) -> filtered out
                {"role": "button", "label": "Jose Carlos Precio", "bounds": [180, 320, 420, 380]},
                # Right profile sidebar button (x >= 1050) -> filtered out
                {"role": "button", "label": "View customer profile", "bounds": [1080, 320, 1260, 370]},
                # Long wrapped outbound bubble (bounds[0]=380 < 540, bounds[2]=960 >= 900) -> outbound!
                {
                    "role": "text",
                    "label": "Hola Jose, este suplemento diario de berberina con canela se vende en linea.",
                    "bounds": [380, 500, 960, 620],
                },
                # Genuine buyer message on left side of right pane
                {"role": "text", "label": "Cuanto cuesta el frasco?", "bounds": [450, 640, 760, 690]},
            ]
        }
        parsed = block3_closer.parse_active_thread(snap, "Sofía Bienestar")
        self.assertEqual(
            parsed["page_messages"],
            ["Hola Jose, este suplemento diario de berberina con canela se vende en linea."],
        )
        self.assertEqual(parsed["buyer_messages"], ["Cuanto cuesta el frasco?"])

    def test_write_ahead_lock_blocks_duplicate_with_zero_taps(self):
        ledger = SimpleNamespace(
            normalize_actor=lambda n: n.strip().lower(),
            begin_send_intent=mock.MagicMock(
                return_value={
                    "allowed": False,
                    "reason": "unconfirmed_locked",
                    "item_id": 42,
                    "attempt_id": 99,
                    "idem_key": "k1",
                }
            ),
        )
        act_mock = mock.MagicMock()
        dm_text = "Hola Jose, lo consigues solo en Amazon EE. UU.: https://linktw.in/lpsneg"
        with mock.patch.object(block3_closer, "engagement_ledger", ledger), \
             mock.patch.object(block3_closer, "_http_json", act_mock):
            res = block3_closer.send_approved_dm("Jose Carlos Urrutia Paz", dm_text)

        self.assertFalse(res["sent"])
        self.assertTrue(res["blocked"])
        self.assertEqual(res["reason"], "unconfirmed_locked")
        act_mock.assert_not_called()

    def test_no_double_paste_on_missing_send_ref_and_placeholder_fix(self):
        abort_mock = mock.MagicMock()
        ledger = SimpleNamespace(
            normalize_actor=lambda n: n.strip().lower(),
            begin_send_intent=mock.MagicMock(
                return_value={"allowed": True, "reason": "", "item_id": 7, "attempt_id": 11, "idem_key": "k7"}
            ),
            abort_before_submit=abort_mock,
            finalize_send_unconfirmed_locked=mock.MagicMock(),
            finalize_send_confirmed=mock.MagicMock(),
        )
        pre_snap = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1538603465993151"},
                {"role": "text", "label": "Jose Carlos Urrutia Paz", "bounds": [460, 210, 760, 250]},
                {"role": "input", "ref": "r1", "resource_id": "", "label": "Escribe una respuesta"},
            ],
        }
        # Mid-snap only has placeholder input (no Send button) -> must NOT treat placeholder as filled & must NOT double-type!
        mid_snap_placeholder_only = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"role": "input", "ref": "r1", "resource_id": "", "label": "Reply in Messenger..."},
                {"role": "input", "ref": "r2", "resource_id": "", "label": "Escribe una respuesta"},
            ],
        }
        act_calls = []

        def fake_http(method, url, body=None, timeout=10.0):
            act_calls.append((method, url, body))
            if url.endswith("/act"):
                return True, 200, 5.0, {"ok": True, "method": "paste"}
            return True, 200, 5.0, {}

        dm_text = "Hola Jose, lo consigues solo en Amazon EE. UU.: https://linktw.in/lpsneg"
        with mock.patch.object(block3_closer, "engagement_ledger", ledger), \
             mock.patch.object(block3_closer, "_snap_brave", side_effect=[pre_snap, mid_snap_placeholder_only, mid_snap_placeholder_only]), \
             mock.patch.object(block3_closer, "_http_json", side_effect=fake_http), \
             mock.patch.object(block3_closer.time, "sleep", return_value=None):
            res = block3_closer.send_approved_dm("Jose Carlos Urrutia Paz", dm_text)

        self.assertFalse(res["sent"])
        # Exactly 1 paste (submit=False), ZERO submit=True double-paste!
        self.assertEqual(len(act_calls), 1)
        self.assertFalse(act_calls[0][2]["submit"])
        abort_mock.assert_called_once()

    def test_ambiguous_post_send_locks_unconfirmed_after_4_polls(self):
        lock_mock = mock.MagicMock()
        confirm_mock = mock.MagicMock()
        ledger = SimpleNamespace(
            normalize_actor=lambda n: n.strip().lower(),
            begin_send_intent=mock.MagicMock(
                return_value={"allowed": True, "reason": "", "item_id": 8, "attempt_id": 12, "idem_key": "k8"}
            ),
            abort_before_submit=mock.MagicMock(),
            finalize_send_unconfirmed_locked=lock_mock,
            finalize_send_confirmed=confirm_mock,
        )
        dm_text = "Hola Jose, lo consigues solo en Amazon EE. UU.: https://linktw.in/lpsneg"
        pre_snap = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1538603465993151"},
                {"role": "text", "label": "Jose Carlos Urrutia Paz", "bounds": [460, 210, 760, 250]},
                {"role": "input", "ref": "r1", "resource_id": "", "label": "Reply in Messenger"},
            ],
        }
        mid_snap_with_send = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"role": "input", "ref": "r1", "resource_id": "", "label": dm_text},
                {"role": "button", "ref": "s1", "resource_id": "", "label": "Send"},
            ],
        }
        # Still sitting in input across all 4 polls -> ambiguous after tap -> unconfirmed_locked!
        post_ambiguous = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"role": "input", "ref": "r1", "resource_id": "", "label": dm_text},
                {"role": "button", "ref": "s1", "resource_id": "", "label": "Send"},
            ],
        }
        sleep_calls = []
        with mock.patch.object(block3_closer, "engagement_ledger", ledger), \
             mock.patch.object(
                 block3_closer,
                 "_snap_brave",
                 side_effect=[pre_snap, mid_snap_with_send, post_ambiguous, post_ambiguous, post_ambiguous, post_ambiguous],
             ), \
             mock.patch.object(block3_closer, "_http_json", return_value=(True, 200, 5.0, {"ok": True})), \
             mock.patch.object(block3_closer.time, "sleep", side_effect=lambda s: sleep_calls.append(s)):
            res = block3_closer.send_approved_dm("Jose Carlos Urrutia Paz", dm_text)

        self.assertFalse(res["sent"])
        self.assertTrue(res["unconfirmed_locked"])
        self.assertEqual(sleep_calls.count(1.2), 4)
        lock_mock.assert_called_once()
        confirm_mock.assert_not_called()

    def test_soft_block_detection_triggers_safety_abort(self):
        for pat in ("You're temporarily blocked from sending messages", "Action blocked — try again later"):
            with self.assertRaises(block3_closer.CloserSafetyAbort):
                block3_closer.assert_brave_valid(
                    {"ok": True, "package": block3_closer.BRAVE_PKG, "snapshot_text": pat}
                )

    def test_per_page_cache_isolation_and_dm_paused(self):
        pages = [
            {
                "page_key": "sofia",
                "page_name": "Sofía Bienestar",
                "asset_id": "1538603465993151",
                "bio_link": "https://linktw.in/lpsneg",
                "dm_link": "https://linktw.in/lpsneg",
                "enabled": True,
                "mode": "exploit",
            },
            {
                "page_key": "carlos",
                "page_name": "Carlos Rutina Real",
                "asset_id": "1503088536215663",
                "bio_link": "https://linktwin.co/slgfhg",
                "dm_link": "https://linktwin.co/slgfhg",
                "enabled": True,
                "mode": "exploit",
            },
            {
                "page_key": "lupita",
                "page_name": "Doña Lupita Sin Filtro",
                "asset_id": "1538148346050856",
                "bio_link": "https://linktwin.co/zrpgtq",
                "dm_link": "https://linktwin.co/zrpgtq",
                "enabled": True,
                "mode": "crazy_lab",
                "dm_paused": True,
            },
        ]
        pages_registry.save_pages(pages, self.pages_file)

        block3_closer._get_closer_cache("sofia")["leads"] = [{"buyer": "Ana Sofia", "needs_reply": True, "tier": "hot", "score": 90}]
        block3_closer._get_closer_cache("carlos")["leads"] = [{"buyer": "Luis Carlos", "needs_reply": True, "tier": "hot", "score": 88}]
        block3_closer._get_closer_cache("lupita")["active_draft"] = {"header_lock_buyer": "Rosa Lupita", "draft_text": "Hola https://linktwin.co/zrpgtq"}

        st_sofia = block3_closer.collect_block3_status(page_key="sofia")
        st_carlos = block3_closer.collect_block3_status(page_key="carlos")
        st_lupita = block3_closer.collect_block3_status(page_key="lupita")

        self.assertEqual([l["buyer"] for l in st_sofia["leads"]], ["Ana Sofia"])
        self.assertEqual([l["buyer"] for l in st_carlos["leads"]], ["Luis Carlos"])
        self.assertEqual(st_lupita["dm_link"], "https://linktwin.co/zrpgtq")
        self.assertEqual(st_lupita["active_draft"]["header_lock_buyer"], "Rosa Lupita")
        self.assertIsNone(st_sofia["active_draft"])
        self.assertTrue(st_lupita["dm_paused"])

        # Per-page dm_paused skips sweep cleanly
        with mock.patch.object(block3_closer, "is_us_sleep_window", return_value=False), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")):
            sw = block3_closer.run_auto_closer_sweep(force=False, page_key="lupita")
        self.assertTrue(sw["skipped"])
        self.assertIn("paused", sw["reason"].lower())

        # Block 10 includes locked_review_count & per-page dm_paused/comments_paused
        ledger = SimpleNamespace(
            get_engagement_overview=mock.MagicMock(return_value={"ok": True, "counts": {"unconfirmed_locked": 2}, "items": []})
        )
        with mock.patch.object(block10_safety, "engagement_ledger", ledger), \
             mock.patch.object(block3_closer, "STATE_DB", self.db_path):
            b10 = block10_safety.collect_block10_status(state_file=self.tmp_path / "b10.json", db_path=self.db_path)
        self.assertEqual(b10["locked_review_count"], 2)
        self.assertTrue(any("unconfirmed send(s) locked for human review" in n for n in b10["score"]["notes"]))
        lup_q = next(q for q in b10["per_page_quotas"] if q["page_key"] == "lupita")
        self.assertTrue(lup_q["dm_paused"])
        self.assertIn("comments_paused", lup_q)

        # server.py version bump
        self.assertTrue(server.APP_VERSION.startswith(("2.9.", "3.")))

    def test_real_engagement_ledger_write_ahead_prevents_double_send(self):
        # End-to-end against real engagement_ledger.py SQLite DB (no mock!)
        dm_text = "Hola Jose, lo consigues solo en Amazon EE. UU.: https://linktw.in/lpsneg"
        pre_snap = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1538603465993151"},
                {"role": "text", "label": "Jose Carlos Urrutia Paz", "bounds": [460, 210, 760, 250]},
                {"role": "input", "ref": "r1", "resource_id": "", "label": "Reply in Messenger"},
            ],
        }
        mid_snap = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"role": "input", "ref": "r1", "resource_id": "", "label": dm_text},
                {"role": "button", "ref": "s1", "resource_id": "", "label": "Send"},
            ],
        }
        post_ambiguous = dict(mid_snap)
        with mock.patch.object(
            block3_closer,
            "_snap_brave",
            side_effect=[pre_snap, mid_snap, post_ambiguous, post_ambiguous, post_ambiguous, post_ambiguous],
        ), mock.patch.object(
            block3_closer, "_http_json", return_value=(True, 200, 5.0, {"ok": True})
        ), mock.patch.object(block3_closer.time, "sleep", return_value=None):
            res1 = block3_closer.send_approved_dm("Jose Carlos Urrutia Paz", dm_text, db_path=self.db_path)

        self.assertFalse(res1["sent"])
        self.assertTrue(res1["unconfirmed_locked"])

        # Second attempt MUST be blocked immediately at begin_send_intent with ZERO /act or /snapshot calls!
        snap_mock = mock.MagicMock()
        act_mock = mock.MagicMock()
        with mock.patch.object(block3_closer, "_snap_brave", snap_mock), \
             mock.patch.object(block3_closer, "_http_json", act_mock):
            res2 = block3_closer.send_approved_dm("José Carlos Urrutia Paz", dm_text, db_path=self.db_path)
        self.assertFalse(res2["sent"])
        self.assertTrue(res2["blocked"])
        snap_mock.assert_not_called()
        act_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
