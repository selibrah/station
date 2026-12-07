#!/usr/bin/env python3
"""
Regression tests for LEGO Brick #2 ("Unread-First Discovery & Deep Backlog Drain"):
  1. Iconless Meta Business Suite row parsing on Unread / inbox/messenger (Bug 2A)
  2. scan_brave_inbox() Unread filter pass + bounded deep scroll pass (Bug 2B)
  3. select_auto_candidates() fresh-first + controlled backlog drain (Bug 2C)
  4. page_key=pk stamped on scan/enrich + smart provable backfill_funnel_stages (Bug 2D)
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block3_closer
import buyer_memory
import engagement_ledger
import pages_registry
import pipeline_guardrails


class TestBrick2UnreadBacklog(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.orig_db = block3_closer.STATE_DB
        self.orig_mem_db = buyer_memory.STATE_DB
        self.orig_ledger_db = engagement_ledger.DEFAULT_DB_PATH
        self.orig_pause = block3_closer.CLOSER_PAUSE_FILE
        self.orig_auto_cfg = block3_closer.AUTO_CFG_FILE
        self.orig_pages_file = pages_registry.PAGES_FILE
        self.orig_breakers = pipeline_guardrails.BREAKERS_PATH
        self.orig_scheduler = pipeline_guardrails.SCHEDULER_PATH
        self.orig_forensics = pipeline_guardrails.FORENSICS_DIR

        self.db_path = self.tmp_path / "brick2.db"
        self.pages_file = self.tmp_path / "pages.json"
        block3_closer.STATE_DB = self.db_path
        buyer_memory.STATE_DB = self.db_path
        engagement_ledger.DEFAULT_DB_PATH = self.db_path
        block3_closer.CLOSER_PAUSE_FILE = self.tmp_path / ".closer_paused"
        block3_closer.AUTO_CFG_FILE = self.tmp_path / "closer_auto.json"
        pages_registry.PAGES_FILE = self.pages_file
        pipeline_guardrails.BREAKERS_PATH = self.tmp_path / "circuit_breakers.json"
        pipeline_guardrails.SCHEDULER_PATH = self.tmp_path / "sweep_scheduler.json"
        pipeline_guardrails.FORENSICS_DIR = self.tmp_path / "forensics"

        block3_closer._CLOSER_CACHE_BY_PAGE.clear()
        block3_closer.init_db(self.db_path).close()
        engagement_ledger.init_ledger_db(self.db_path).close()
        pages_registry.load_pages(self.pages_file)

    def tearDown(self) -> None:
        block3_closer.STATE_DB = self.orig_db
        buyer_memory.STATE_DB = self.orig_mem_db
        engagement_ledger.DEFAULT_DB_PATH = self.orig_ledger_db
        block3_closer.CLOSER_PAUSE_FILE = self.orig_pause
        block3_closer.AUTO_CFG_FILE = self.orig_auto_cfg
        pages_registry.PAGES_FILE = self.orig_pages_file
        pipeline_guardrails.BREAKERS_PATH = self.orig_breakers
        pipeline_guardrails.SCHEDULER_PATH = self.orig_scheduler
        pipeline_guardrails.FORENSICS_DIR = self.orig_forensics
        block3_closer._CLOSER_CACHE_BY_PAGE.clear()
        self.tmp.cleanup()

    @staticmethod
    def _url_el(aid: str = "1538603465993151", path: str = "all") -> dict:
        return {
            "ref": "e1",
            "role": "input",
            "resource_id": "url_bar",
            "label": f"business.facebook.com/latest/inbox/{path}?asset_id={aid}",
            "bounds": [140, 80, 920, 145],
        }

    def test_01_iconless_unread_row_parsing(self) -> None:
        # Exact live S20 FE Unread snapshot proof (no Messenger image before Edgar Rocael)
        # + mixed iconed row (Maria Lopez) to verify zero duplicates + UI chrome filtering
        snap = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                self._url_el(path="unread"),
                {"ref": "e20", "role": "button", "label": "Unread", "bounds": [78, 210, 140, 235]},
                {"ref": "e21", "role": "text", "label": "Connect to Instagram", "bounds": [110, 220, 360, 235]},
                {"ref": "e22", "role": "button", "label": "Filters", "bounds": [368, 235, 423, 235]},
                {"ref": "e23", "role": "text", "label": "Edgar Rocael", "bounds": [127, 235, 200, 235]},
                {"ref": "e24", "role": "text", "label": "Hola", "bounds": [127, 235, 340, 235]},
                {
                    "ref": "e25",
                    "role": "button",
                    "label": "Move to Done · Move to Done · Mark as Follow up",
                    "bounds": [404, 235, 438, 248],
                },
                # Classic iconed row that ALSO has a Move to Done button -> must NOT be duplicated!
                {"ref": "e26", "role": "image", "label": "Messenger", "bounds": [95, 290, 120, 315]},
                {"ref": "e27", "role": "text", "label": "María López", "bounds": [127, 290, 260, 315]},
                {"ref": "e28", "role": "text", "label": "Cuanto cuesta el frasco?", "bounds": [127, 316, 360, 340]},
                {"ref": "e29", "role": "text", "label": "Today", "bounds": [320, 290, 370, 310]},
                {"ref": "e30", "role": "button", "label": "Move to Done", "bounds": [404, 295, 438, 325]},
                # Iconless Mark as Follow up row with Today chrome text inside left bounds
                {"ref": "e31", "role": "text", "label": "Carlos Vega", "bounds": [127, 360, 250, 382]},
                {"ref": "e32", "role": "text", "label": "Me interesa en Texas", "bounds": [127, 384, 340, 408]},
                {"ref": "e33", "role": "text", "label": "Yesterday", "bounds": [127, 410, 200, 425]},
                {"ref": "e34", "role": "button", "label": "Mark as Follow up", "bounds": [404, 365, 438, 395]},
            ],
        }
        threads = block3_closer.parse_inbox_threads(
            snap, asset_id="1538603465993151", page_name="Sofía Bienestar", db_path=self.db_path
        )
        buyers = [t["buyer"] for t in threads]
        self.assertEqual(len(threads), 3, f"Expected exactly 3 unique rows, got {buyers}")
        self.assertEqual(buyers.count("María López"), 1)
        edgar = next(t for t in threads if t["buyer"] == "Edgar Rocael")
        self.assertEqual(edgar["ref"], "@e23")
        self.assertEqual(edgar["preview"], "Hola")
        self.assertTrue(edgar["needs_reply"])
        self.assertGreaterEqual(edgar["score"], 65)

        carlos = next(t for t in threads if t["buyer"] == "Carlos Vega")
        self.assertEqual(carlos["ref"], "@e31")
        self.assertEqual(carlos["preview"], "Me interesa en Texas")
        self.assertEqual(carlos["day"], "Yesterday")
        self.assertTrue(carlos["needs_reply"])

    def _make_replied_inbox_snap(self, count: int = 8) -> dict:
        els = [
            self._url_el(),
            {"ref": "e10", "role": "button", "label": "All messages", "bounds": [78, 210, 165, 235]},
            {"ref": "e11", "role": "button", "label": "Unread", "bounds": [170, 210, 240, 235]},
            {"ref": "e12", "role": "button", "label": "Filters", "bounds": [368, 210, 423, 235]},
        ]
        for idx in range(count):
            base = 20 + idx * 3
            y = 260 + idx * 70
            els.extend([
                {"ref": f"e{base}", "role": "image", "label": "Messenger", "bounds": [95, y, 120, y + 24]},
                {"ref": f"e{base+1}", "role": "text", "label": f"Replied Buyer {idx}", "bounds": [127, y, 290, y + 24]},
                {"ref": f"e{base+2}", "role": "text", "label": "You: Aqui tienes el link https://linktw.in/lpsneg", "bounds": [127, y + 26, 360, y + 50]},
            ])
        assert len(els) >= 20
        return {"ok": True, "package": "com.brave.browser", "screen_hash": "all_replied_v1", "elements": els}

    def test_02_scan_brave_inbox_triggers_unread_and_bounded_scroll(self) -> None:
        # Case A: All 8 top rows are You: ... (pending=0) -> Unread yields 2 buyers -> Scroll 1 yields 1 more -> stops at 3!
        snap_all = self._make_replied_inbox_snap(8)
        snap_unread = {
            "ok": True,
            "package": "com.brave.browser",
            "screen_hash": "unread_v1",
            "elements": [
                self._url_el(),
                {"ref": "e11", "role": "button", "label": "Unread", "bounds": [170, 210, 240, 235]},
                {"ref": "e23", "role": "text", "label": "Edgar Rocael", "bounds": [127, 260, 220, 285]},
                {"ref": "e24", "role": "text", "label": "Hola", "bounds": [127, 286, 340, 310]},
                {"ref": "e25", "role": "button", "label": "Move to Done", "bounds": [404, 265, 438, 295]},
                {"ref": "e26", "role": "text", "label": "Rosa Perez", "bounds": [127, 330, 240, 355]},
                {"ref": "e27", "label": "Cuanto cuesta?", "role": "text", "bounds": [127, 356, 340, 380]},
                {"ref": "e28", "role": "button", "label": "Move to Done", "bounds": [404, 335, 438, 365]},
            ],
        }
        snap_scroll1 = {
            "ok": True,
            "package": "com.brave.browser",
            "screen_hash": "scroll_v1",
            "elements": [
                self._url_el(),
                {"ref": "e40", "role": "text", "label": "Lupe Torres", "bounds": [127, 420, 260, 445]},
                {"ref": "e41", "role": "text", "label": "Precio para Texas?", "bounds": [127, 446, 350, 470]},
                {"ref": "e42", "role": "button", "label": "Move to Done", "bounds": [404, 425, 438, 455]},
            ],
        }
        acts_a: list[dict] = []

        def _fake_http_a(method: str, url: str, body=None, timeout: float = 20.0):
            if "/act" in url:
                acts_a.append(body or {})
                return True, 200, 10.0, {"ok": True}
            return True, 200, 10.0, {}

        with mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http_a), \
             mock.patch.object(block3_closer, "_snap_brave", side_effect=[snap_all, snap_unread, snap_scroll1]), \
             mock.patch.object(block3_closer.time, "sleep", return_value=None):
            res_a = block3_closer.scan_brave_inbox(ensure_open=True, page_key="sofia", deep_unread=True, max_scrolls=2)

        self.assertTrue(res_a["ok"])
        self.assertTrue(res_a["unread_pass_used"])
        self.assertEqual(res_a["scrolls_performed"], 1)
        self.assertEqual(res_a["pending_count"], 3)
        self.assertEqual(res_a["backlog_pending_count"], 3)
        self.assertEqual(res_a["fresh_pending_count"], 0)
        self.assertEqual(acts_a[0], {"action": "tap", "target": "@e11"})
        self.assertEqual(acts_a[1], {"action": "scroll", "direction": "down", "x": 220, "y": 900})

        by_name = {ld["buyer"]: ld for ld in res_a["leads"]}
        self.assertEqual(by_name["Edgar Rocael"]["discovery_source"], "unread_filter")
        self.assertTrue(by_name["Edgar Rocael"]["is_unread"])
        self.assertTrue(by_name["Edgar Rocael"]["is_backlog"])
        self.assertEqual(by_name["Lupe Torres"]["discovery_source"], "deep_scroll")
        self.assertTrue(by_name["Lupe Torres"]["is_backlog"])
        self.assertEqual(by_name["Replied Buyer 0"]["discovery_source"], "top_visible")
        self.assertFalse(by_name["Replied Buyer 0"]["is_backlog"])
        self.assertEqual(by_name["Replied Buyer 6"]["discovery_source"], "below_top")
        self.assertTrue(by_name["Replied Buyer 6"]["is_backlog"])

        # Case B: Scroll hits bottom immediately (unchanged screen_hash) -> stops at 1 scroll!
        snap_unread_empty = {
            "ok": True,
            "package": "com.brave.browser",
            "screen_hash": "unread_empty_hash",
            "elements": [self._url_el(), {"ref": "e11", "role": "button", "label": "Unread", "bounds": [170, 210, 240, 235]}],
        }
        snap_scroll_same = {
            "ok": True,
            "package": "com.brave.browser",
            "screen_hash": "unread_empty_hash",
            "elements": [self._url_el()],
        }
        acts_b: list[dict] = []

        def _fake_http_b(method: str, url: str, body=None, timeout: float = 20.0):
            if "/act" in url:
                acts_b.append(body or {})
                # Also exercise fallback scroll payload when x/y fails
                if (body or {}).get("action") == "scroll" and "x" in (body or {}):
                    return False, 400, 5.0, {"ok": False}
                return True, 200, 10.0, {"ok": True}
            return True, 200, 10.0, {}

        with mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http_b), \
             mock.patch.object(block3_closer, "_snap_brave", side_effect=[snap_all, snap_unread_empty, snap_scroll_same]), \
             mock.patch.object(block3_closer.time, "sleep", return_value=None):
            res_b = block3_closer.scan_brave_inbox(ensure_open=True, page_key="sofia", deep_unread=True, max_scrolls=2)

        self.assertTrue(res_b["unread_pass_used"])
        self.assertEqual(res_b["scrolls_performed"], 1)
        self.assertEqual(acts_b[2], {"action": "scroll", "direction": "down"})

        # Case C: Bounded max_scrolls=2 cap respected even when screen_hash changes each scroll
        snap_scroll_1_empty = {"ok": True, "package": "com.brave.browser", "screen_hash": "s1_hash", "elements": [self._url_el()]}
        snap_scroll_2_lead = {
            "ok": True,
            "package": "com.brave.browser",
            "screen_hash": "s2_hash",
            "elements": [
                self._url_el(),
                {"ref": "e50", "role": "text", "label": "Ana Diaz", "bounds": [127, 300, 240, 325]},
                {"ref": "e51", "role": "text", "label": "Hola info porfa", "bounds": [127, 326, 330, 350]},
                {"ref": "e52", "role": "button", "label": "Move to Done", "bounds": [404, 305, 438, 335]},
            ],
        }
        with mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http_a), \
             mock.patch.object(block3_closer, "_snap_brave", side_effect=[snap_all, snap_unread_empty, snap_scroll_1_empty, snap_scroll_2_lead]), \
             mock.patch.object(block3_closer.time, "sleep", return_value=None):
            res_c = block3_closer.scan_brave_inbox(ensure_open=True, page_key="sofia", deep_unread=True, max_scrolls=2)

        self.assertEqual(res_c["scrolls_performed"], 2)
        self.assertEqual(res_c["pending_count"], 1)

    def test_03_select_auto_candidates_fresh_never_starves_and_backlog_drains(self) -> None:
        fresh_leads = [
            {"buyer": f"Fresh {i}", "needs_reply": True, "score": 85 + i, "is_backlog": False, "is_unread": False}
            for i in range(3)
        ]
        backlog_leads = [
            {"buyer": f"Backlog {i}", "needs_reply": True, "score": 70 + i, "is_backlog": True, "is_unread": (i % 2 == 0)}
            for i in range(10)
        ]
        # Safety traps inside backlog/fresh must remain excluded
        traps = [
            {"buyer": "Muted Fresh", "needs_reply": True, "score": 99, "is_backlog": False, "human_muted": True},
            {"buyer": "Complaint Backlog", "needs_reply": True, "score": 99, "is_backlog": True, "vip_alert": "Order issue / Complaint"},
        ]

        # (a) 3 fresh + 10 backlog with max_per_sweep=3 -> picks 3 fresh, 0 backlog!
        pick_a = block3_closer.select_auto_candidates(
            backlog_leads + traps + fresh_leads,
            min_score=65,
            max_per_sweep=3,
            max_backlog_per_sweep=2,
        )
        self.assertEqual(len(pick_a), 3)
        self.assertTrue(all(not c.get("is_backlog") for c in pick_a))
        self.assertEqual([c["buyer"] for c in pick_a], ["Fresh 2", "Fresh 1", "Fresh 0"])

        # (b) 1 fresh + 10 backlog with max_per_sweep=3, max_backlog_per_sweep=2 -> 1 fresh + 2 backlog (unread prioritized!)
        pick_b = block3_closer.select_auto_candidates(
            backlog_leads + [fresh_leads[0]],
            min_score=65,
            max_per_sweep=3,
            max_backlog_per_sweep=2,
        )
        self.assertEqual(len(pick_b), 3)
        self.assertEqual(pick_b[0]["buyer"], "Fresh 0")
        self.assertTrue(all(c.get("is_backlog") and c.get("is_unread") for c in pick_b[1:]))

        # (c) 0 fresh + 10 backlog with max_per_sweep=3, max_backlog_per_sweep=2 -> 2 backlog!
        pick_c = block3_closer.select_auto_candidates(
            backlog_leads,
            min_score=65,
            max_per_sweep=3,
            max_backlog_per_sweep=2,
        )
        self.assertEqual(len(pick_c), 2)
        self.assertTrue(all(c.get("is_backlog") for c in pick_c))

    def test_04_page_key_stamped_on_scan_and_provable_backfill(self) -> None:
        # 1) Live scan on Carlos stamps page_key='carlos' into buyer_profiles
        snap_carlos = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                self._url_el(aid="1503088536215663"),
                {"ref": "e23", "role": "text", "label": "Mateo Silva", "bounds": [127, 260, 240, 285]},
                {"ref": "e24", "role": "text", "label": "Precio para Houston TX?", "bounds": [127, 286, 340, 310]},
                {"ref": "e25", "role": "button", "label": "Move to Done", "bounds": [404, 265, 438, 295]},
            ],
        }
        with mock.patch.object(block3_closer, "_snap_brave", return_value=snap_carlos):
            scan_res = block3_closer.scan_brave_inbox(ensure_open=True, page_key="carlos", deep_unread=False)
        self.assertTrue(scan_res["ok"])
        prof_mateo = buyer_memory.get_buyer_profile("Mateo Silva", db_path=self.db_path)
        self.assertEqual(prof_mateo["page_key"], "carlos")

        # 2) Provable backfill_funnel_stages():
        #    - Pre-Carlos legacy row (first_seen_at < 1796576000) -> 'sofia'
        #    - Accent-normalized brave_sends asset_id match -> 'carlos'
        #    - Post-multi-page unknown row (first_seen_at >= 1796576000, no sends) -> remains ''
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "INSERT INTO buyer_profiles(buyer_key, page_key, display_name, total_inbound, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?)",
            ("legacy sofia buyer", "", "Legacy Sofia Buyer", 1, 1796570000.0, 1796570000.0),
        )
        conn.execute(
            "INSERT INTO buyer_profiles(buyer_key, page_key, display_name, total_inbound, total_outbound, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?)",
            ("jose angel", "", "Jose Angel", 1, 1, 1796600000.0, 1796600100.0),
        )
        conn.execute(
            "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES (?,?,?,?,?,1)",
            (1796600100.0, "direct_dm", "1503088536215663", "José Ángel", "https://linktwin.co/slgfhg"),
        )
        conn.execute(
            "INSERT INTO buyer_profiles(buyer_key, page_key, display_name, total_inbound, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?)",
            ("unknown modern", "", "Unknown Modern", 1, 1796605000.0, 1796605000.0),
        )
        conn.commit()
        conn.close()

        bf = buyer_memory.backfill_funnel_stages(db_path=self.db_path, now=1796610000.0)
        self.assertGreaterEqual(bf["updated"], 2)

        self.assertEqual(buyer_memory.get_buyer_profile("Legacy Sofia Buyer", db_path=self.db_path)["page_key"], "sofia")
        self.assertEqual(buyer_memory.get_buyer_profile("Jose Angel", db_path=self.db_path)["page_key"], "carlos")
        self.assertEqual(buyer_memory.get_buyer_profile("Unknown Modern", db_path=self.db_path)["page_key"], "")


if __name__ == "__main__":
    unittest.main()
