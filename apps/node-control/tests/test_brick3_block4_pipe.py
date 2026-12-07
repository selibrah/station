#!/usr/bin/env python3
"""
Regression tests for LEGO Brick #3 (Bulletproof Block 4 — Comments + C2DM Pipe):
  1. Bug 3A: _input_has_pasted_text, _find_inline_submit_btn & shifted-ref @e69 (x=323) recovery
  2. Bug 3B: STALE_RIGHT_PANE already-open post allowance, 161-ref truncation shrink, and genuine stale switch abort
  3. Bug 3C: Deterministic fallback on Pocket AI 1211 / 1155 / timeout across sofia/carlos/lupita (+ non-US LatAm 0-link)
  4. Bug 3D: page_key stamped on all buyer_memory.ingest_buyer_touchpoint calls in Block 4
  5. Dual-channel multi-threaded _BRAVE_LOCK contention with Block 3 (0 deadlocks, 0 duplicates)
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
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
import buyer_memory
import engagement_ledger
import pages_registry
import pipeline_guardrails


class TestBrick3Block4Pipe(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.orig_db = block3_closer.STATE_DB
        self.orig_mem_db = buyer_memory.STATE_DB
        self.orig_ledger_db = engagement_ledger.DEFAULT_DB_PATH
        self.orig_pages_file = pages_registry.PAGES_FILE
        self.orig_breakers = pipeline_guardrails.BREAKERS_PATH
        self.orig_scheduler = pipeline_guardrails.SCHEDULER_PATH
        self.orig_forensics = pipeline_guardrails.FORENSICS_DIR
        self.orig_b4_cfg = block4_comments.AUTO_CFG_FILE

        self.db_path = self.tmp_path / "brick3.db"
        self.pages_file = self.tmp_path / "pages.json"
        block3_closer.STATE_DB = self.db_path
        buyer_memory.STATE_DB = self.db_path
        engagement_ledger.DEFAULT_DB_PATH = self.db_path
        pages_registry.PAGES_FILE = self.pages_file
        pipeline_guardrails.BREAKERS_PATH = self.tmp_path / "circuit_breakers.json"
        pipeline_guardrails.SCHEDULER_PATH = self.tmp_path / "sweep_scheduler.json"
        pipeline_guardrails.FORENSICS_DIR = self.tmp_path / "forensics"
        block4_comments.AUTO_CFG_FILE = self.tmp_path / "b4_auto.json"

        block3_closer._CLOSER_CACHE_BY_PAGE.clear()
        block4_comments._COMMENTS_CACHE_BY_PAGE.clear()
        block3_closer.init_db(self.db_path).close()
        buyer_memory.init_memory_db(self.db_path).close()
        engagement_ledger.init_ledger_db(self.db_path).close()
        pages_registry.load_pages(self.pages_file)

    def tearDown(self) -> None:
        block3_closer.STATE_DB = self.orig_db
        buyer_memory.STATE_DB = self.orig_mem_db
        engagement_ledger.DEFAULT_DB_PATH = self.orig_ledger_db
        pages_registry.PAGES_FILE = self.orig_pages_file
        pipeline_guardrails.BREAKERS_PATH = self.orig_breakers
        pipeline_guardrails.SCHEDULER_PATH = self.orig_scheduler
        pipeline_guardrails.FORENSICS_DIR = self.orig_forensics
        block4_comments.AUTO_CFG_FILE = self.orig_b4_cfg
        block3_closer._CLOSER_CACHE_BY_PAGE.clear()
        block4_comments._COMMENTS_CACHE_BY_PAGE.clear()
        self.tmp.cleanup()

    def test_01_input_has_pasted_text_catches_x323_and_shifted_ref_e69(self) -> None:
        clean = "¡Hola, Amiga! Son gomitas sin azúcar de berberina con canela en Amazon EE. UU. Te mandé los detalles por Messenger."
        # Exact S20 FE forensics (fail_public_comment_1796659741511.json):
        # typing shifted @e68 -> @e69, bounds=[323, 1128, 876, 1222], Facebook prepended @mention
        mid_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {
                    "ref": "e1",
                    "role": "input",
                    "resource_id": "url_bar",
                    "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1540171165836381",
                    "bounds": [140, 80, 920, 145],
                },
                {"ref": "e10", "role": "input", "label": "Search", "bounds": [45, 250, 310, 290]},
                {"ref": "e53", "role": "input", "label": "Write a comment...", "bounds": [323, 920, 876, 970]},
                {"ref": "e65", "role": "button", "label": "Jsalomonespino Espino", "bounds": [323, 1020, 680, 1055]},
                {"ref": "e66", "role": "text", "label": "Precio por favor?", "bounds": [323, 1060, 740, 1095]},
                {
                    "ref": "e69",
                    "role": "input",
                    "label": "Jsalomonespin ¡Hola, Amiga! Son gomitas sin azúcar de berber",
                    "bounds": [323, 1128, 876, 1222],
                },
                {"ref": "e70", "role": "button", "label": "Comment", "bounds": [380, 1230, 500, 1275]},
            ],
        }
        self.assertTrue(
            block4_comments._input_has_pasted_text(
                mid_snap,
                "@e68",
                clean,
                reply_bounds=[323, 1110, 440, 1145],
                exclude_text="Precio por favor?",
            )
        )
        self.assertEqual(
            block4_comments._find_active_pasted_input(mid_snap, "@e68", clean, reply_bounds=[323, 1110, 440, 1145]),
            "@e69",
        )
        self.assertEqual(
            block4_comments._find_inline_submit_btn(mid_snap["elements"], [323, 1110, 440, 1145]),
            "@e70",
        )
        # Ensure placeholder-only snapshot WITHOUT pasted text STILL fails closed!
        placeholder_only = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e53", "role": "input", "label": "Write a reply...", "bounds": [323, 1128, 876, 1222]},
            ],
        }
        self.assertFalse(
            block4_comments._input_has_pasted_text(
                placeholder_only,
                "@e53",
                clean,
                reply_bounds=[323, 1110, 440, 1145],
                exclude_text="Precio por favor?",
            )
        )

        # Full end-to-end send_public_comment_reply with shifted ref + Enter submit (no explicit submit button)
        snap1 = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1540171165836381", "bounds": [140, 80, 920, 145]},
                {"ref": "e65", "role": "button", "label": "Jsalomonespino Espino", "bounds": [500, 1020, 740, 1055]},
                {"ref": "e66", "role": "text", "label": "Precio por favor?", "bounds": [500, 1060, 760, 1095]},
                {"ref": "e67", "role": "button", "label": "Reply", "bounds": [520, 1100, 610, 1135]},
            ],
        }
        snap2 = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1540171165836381", "bounds": [140, 80, 920, 145]},
                {"ref": "e65", "role": "button", "label": "Jsalomonespino Espino", "bounds": [500, 1020, 740, 1055]},
                {"ref": "e66", "role": "text", "label": "Precio por favor?", "bounds": [500, 1060, 760, 1095]},
                {"ref": "e68", "role": "input", "label": "Reply to Jsalomonespino Espino...", "bounds": [520, 1128, 876, 1222]},
            ],
        }
        mid_no_btn = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [e for e in mid_snap["elements"] if e.get("ref") != "e70"],
        }
        post_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1540171165836381", "bounds": [140, 80, 920, 145]},
                {"ref": "e65", "role": "button", "label": "Jsalomonespino Espino", "bounds": [500, 1020, 740, 1055]},
                {"ref": "e66", "role": "text", "label": "Precio por favor?", "bounds": [500, 1060, 760, 1095]},
                {"ref": "e71", "role": "text", "label": clean, "bounds": [323, 1140, 876, 1210]},
            ],
        }
        snaps = [snap1, snap2, mid_no_btn, post_snap]
        act_calls = []

        def fake_http(method, url, body=None, timeout=10.0):
            if url.endswith("/act"):
                act_calls.append(dict(body or {}))
                return True, 200, 10.0, {"ok": True}
            return True, 200, 10.0, snaps.pop(0) if snaps else post_snap

        with mock.patch.object(block4_comments, "_http_json", side_effect=fake_http), \
             mock.patch.object(block4_comments.time, "sleep"):
            res = block4_comments.send_public_comment_reply(
                "Jsalomonespino Espino",
                clean,
                page_key="sofia",
                inbound_text="Precio por favor?",
                db_path=self.db_path,
            )

        self.assertTrue(res["sent"], res)
        enter_calls = [c for c in act_calls if c.get("action") == "type" and c.get("submit") is True]
        self.assertEqual(len(enter_calls), 1)
        self.assertEqual(enter_calls[0]["target"], "@e69")
        open_br, _ = pipeline_guardrails.is_channel_open("public_comment")
        self.assertFalse(open_br)

    def test_02_stale_right_pane_allows_already_selected_post_and_blocks_real_stale_switch(self) -> None:
        # 1) Already-selected post in right pane (`post:1540171165836381`, 'Lo único que sí mantuve...')
        #    MUST NOT trigger false STALE_RIGHT_PANE when tapped!
        already_open_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1540171165836381", "bounds": [140, 80, 920, 145]},
                {"ref": "e10", "role": "image", "label": "Facebook", "bounds": [60, 310, 95, 345]},
                {"ref": "e11", "role": "text", "label": "Lo único que sí mantuve...", "bounds": [105, 310, 340, 345]},
                {"ref": "e12", "role": "text", "label": "María López", "bounds": [105, 345, 340, 370]},
                {"ref": "e13", "role": "text", "label": "2m", "bounds": [105, 370, 200, 395]},
                {"ref": "e20", "role": "image", "label": "Facebook", "bounds": [60, 420, 95, 455]},
                {"ref": "e21", "role": "text", "label": "Otro Reel Diferente", "bounds": [105, 420, 340, 455]},
                {"ref": "e22", "role": "text", "label": "Juan Perez", "bounds": [105, 455, 340, 480]},
                {"ref": "e23", "role": "text", "label": "1h", "bounds": [105, 480, 200, 505]},
                {"ref": "e40", "role": "text", "label": "Lo único que sí mantuve en mi rutina", "bounds": [450, 210, 980, 260]},
                {"ref": "e41", "role": "text", "label": "703 comments", "bounds": [450, 265, 650, 295]},
                {"ref": "e50", "role": "button", "label": "Jsalomonespino Espino", "bounds": [500, 410, 740, 445]},
                {"ref": "e51", "role": "text", "label": "Precio por favor?", "bounds": [500, 450, 760, 485]},
                {"ref": "e52", "role": "button", "label": "Reply", "bounds": [520, 490, 600, 520]},
                {"ref": "e53", "role": "button", "label": "Send message", "bounds": [615, 490, 740, 520]},
            ],
        }
        with mock.patch.object(block4_comments, "_http_json", return_value=(True, 200, 10.0, {"ok": True})), \
             mock.patch.object(block4_comments, "_snap_comments_page", return_value=already_open_snap), \
             mock.patch.object(block4_comments.time, "sleep"):
            scan_ok = block4_comments.scan_facebook_comments(post_ref="@e11", page_key="sofia", db_path=self.db_path)
        self.assertFalse(scan_ok["stale_right_pane"])
        self.assertGreaterEqual(scan_ok["comments_count"], 1)

        # 2) Genuine stale switch: tapping @e21 ('Otro Reel Diferente') still leaves ONLY post:1540171165836381
        #    and 'Lo único que sí mantuve' in the right pane -> MUST still abort STALE_RIGHT_PANE!
        with mock.patch.object(block4_comments, "_http_json", return_value=(True, 200, 10.0, {"ok": True})), \
             mock.patch.object(block4_comments, "_snap_comments_page", return_value=already_open_snap), \
             mock.patch.object(block4_comments.time, "sleep"):
            scan_stale = block4_comments.scan_facebook_comments(post_ref="@e21", page_key="sofia", db_path=self.db_path)
        self.assertTrue(scan_stale["stale_right_pane"])
        self.assertEqual(scan_stale["comments_count"], 0)

        # 3) 161-ref truncation on inbox/facebook -> taps Page comments once -> shrinks under 160 -> parses comments cleanly!
        truncated_161 = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1540171165836381", "bounds": [140, 80, 920, 145]},
                {"ref": "e5", "role": "button", "label": "Page comments", "bounds": [200, 387, 302, 411]},
            ] + [
                {"ref": f"e{20 + i}", "role": "text", "label": f"Post row {i}", "bounds": [60, 300 + i * 5, 340, 310 + i * 5]}
                for i in range(159)
            ],
        }
        self.assertEqual(len(truncated_161["elements"]), 161)
        act_targets = []

        def fake_act(method, url, body=None, timeout=10.0):
            if url.endswith("/act"):
                act_targets.append((body or {}).get("target"))
                return True, 200, 10.0, {"ok": True}
            return True, 200, 10.0, already_open_snap

        snaps_trunc = [truncated_161, already_open_snap, already_open_snap]
        with mock.patch.object(block4_comments, "_http_json", side_effect=fake_act), \
             mock.patch.object(block4_comments, "_snap_comments_page", side_effect=lambda navigate=False: snaps_trunc.pop(0) if snaps_trunc else already_open_snap), \
             mock.patch.object(block4_comments.time, "sleep"):
            scan_rescued = block4_comments.scan_facebook_comments(page_key="sofia", db_path=self.db_path)
        self.assertIn("@e5", act_targets)
        self.assertFalse(scan_rescued["stale_right_pane"])
        self.assertGreaterEqual(scan_rescued["comments_count"], 1)

    def test_03_draft_comment_and_c2dm_1211_fallback_zero_urls_public_and_valid_c2dm(self) -> None:
        errors = [
            (False, 502, 50.0, {"ok": False, "error": "1211 Model busy"}),
            (False, 504, 32000.0, "timeout"),
            (True, 200, 25.0, {"ok": True, "text": "Sorry cannot help"}),
        ]
        for pk in ("sofia", "carlos", "lupita"):
            pg = pages_registry.get_page(pk)
            expected_link = str(pg.get("dm_link") or pg.get("bio_link") or "")
            seen_pubs = set()
            for idx, err_resp in enumerate(errors):
                author = f"Cliente {pk} {idx}"
                with mock.patch.object(block4_comments, "_http_json", return_value=err_resp):
                    pkt = block4_comments.draft_comment_and_c2dm(
                        author,
                        f"Precio por favor? variante {idx}",
                        page_key=pk,
                        db_path=self.db_path,
                    )
                self.assertTrue(pkt["ok"], pkt)
                self.assertEqual(pkt["draft_source"], "deterministic_fallback")
                self.assertTrue(pkt["public_lint_ok"], pkt["public_lint_issues"])
                self.assertTrue(pkt["c2dm_lint_ok"], pkt["c2dm_lint_issues"])
                self.assertLessEqual(len(pkt["public_reply"]), 120)
                self.assertLessEqual(len(pkt["c2dm_reply"]), 320)
                self.assertIn(expected_link, pkt["c2dm_reply"])
                self.assertNotIn("http", pkt["public_reply"].lower())
                self.assertNotRegex(pkt["public_reply"].lower(), r"\b(amiga|amigo|compa|mija|mijo)\b")
                self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(pkt["public_reply"]))
                self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(pkt["c2dm_reply"]))
                seen_pubs.add(pkt["public_reply"])
            self.assertGreaterEqual(len(seen_pubs), 2)

        # Explicit non-US LatAm comment -> 0-link polite close in C2DM, passes lint!
        pkt_latam = block4_comments.draft_comment_and_c2dm(
            "Rosa Monterrey",
            "Soy de Monterrey, México, dónde las compro?",
            page_key="sofia",
            db_path=self.db_path,
        )
        self.assertTrue(pkt_latam["ok"])
        self.assertTrue(pkt_latam["is_non_us_latam"])
        self.assertTrue(pkt_latam["public_lint_ok"])
        self.assertTrue(pkt_latam["c2dm_lint_ok"], pkt_latam["c2dm_lint_issues"])
        self.assertNotIn("http", pkt_latam["c2dm_reply"].lower())

    def test_04_block4_stamps_page_key_on_buyer_memory_ingest(self) -> None:
        scan_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=2538603465993222&selected_item_id=999111222", "bounds": [140, 80, 920, 145]},
                {"ref": "e40", "role": "text", "label": "Reel de Carlos", "bounds": [450, 210, 980, 260]},
                {"ref": "e50", "role": "button", "label": "Elena Vargas", "bounds": [500, 410, 740, 445]},
                {"ref": "e51", "role": "text", "label": "Cuánto cuesta el frasco?", "bounds": [500, 450, 760, 485]},
                {"ref": "e52", "role": "button", "label": "Reply", "bounds": [520, 490, 600, 520]},
                {"ref": "e53", "role": "button", "label": "Send message", "bounds": [615, 490, 740, 520]},
            ],
        }
        def fake_get_page(pk, *_a, **_kw):
            return {
                "page_key": pk,
                "page_name": f"Page {pk}",
                "asset_id": "2538603465993222" if pk == "carlos" else "1538603465993151",
                "dm_link": "https://linktw.in/carlos" if pk == "carlos" else "https://linktw.in/lpsneg",
                "bio_link": "https://linktw.in/carlos",
                "voice": "warm",
                "active": True,
                "ramp_tier": "mature",
            }

        with mock.patch.object(pages_registry, "get_page", side_effect=fake_get_page), \
             mock.patch.object(block4_comments, "_snap_comments_page", return_value=scan_snap):
            block4_comments.scan_facebook_comments(page_key="carlos", db_path=self.db_path)

        with mock.patch.object(block4_comments, "_http_json", return_value=(False, 502, 10.0, {"error": "1211"})):
            block4_comments.draft_comment_and_c2dm("Mateo Diaz", "Precio en Texas?", page_key="lupita", db_path=self.db_path)

        modal_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=2538603465993222&selected_item_id=999111222", "bounds": [140, 80, 920, 145]},
                {"ref": "m1", "role": "text", "label": "Reply in Messenger", "bounds": [280, 350, 780, 410]},
                {"ref": "m2", "role": "text", "label": "Elena Vargas", "bounds": [280, 420, 680, 460]},
                {"ref": "m3", "role": "input", "label": "Send a message...", "bounds": [280, 650, 780, 740]},
                {"ref": "m4", "role": "button", "label": "Send Message", "bounds": [640, 780, 780, 830]},
            ],
        }
        closed_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=2538603465993222&selected_item_id=999111222", "bounds": [140, 80, 920, 145]},
                {"ref": "b1", "role": "text", "label": "Message sent", "bounds": [480, 1200, 780, 1250]},
            ],
        }
        with mock.patch.object(pages_registry, "get_page", side_effect=fake_get_page), \
             mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(scan_snap, "2538603465993222", {"author": "Elena Vargas", "text": "Cuánto cuesta?", "c2dm_ref": "@e53", "score": 90, "tier": "hot"})), \
             mock.patch.object(block4_comments, "_http_json", return_value=(True, 200, 10.0, {"ok": True})), \
             mock.patch.object(block4_comments, "_snap_comments_page", side_effect=[modal_snap, closed_snap]), \
             mock.patch.object(block4_comments.time, "sleep"):
            c_res = block4_comments.send_c2dm_private_reply(
                "Elena Vargas",
                "Hola Elena! Son 60 gomitas sin azúcar en Amazon EE. UU.: https://linktw.in/carlos",
                page_key="carlos",
                inbound_text="Cuánto cuesta el frasco?",
                db_path=self.db_path,
            )
        self.assertTrue(c_res["sent"], c_res)

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        rows = {r["buyer_key"]: r["page_key"] for r in conn.execute("SELECT buyer_key, page_key FROM buyer_profiles").fetchall()}
        conn.close()
        self.assertEqual(rows.get("elena vargas"), "carlos")
        self.assertEqual(rows.get("mateo diaz"), "lupita")
        self.assertTrue(all(pk_val for pk_val in rows.values()), f"Found empty page_key rows: {rows}")

    def test_05_dual_channel_brave_lock_no_deadlock_with_block3(self) -> None:
        errors: list[str] = []
        done = {"b3": 0, "b4": 0}
        lock_counter = {"active": 0, "max_concurrent": 0}
        guard = threading.Lock()

        def worker_b3() -> None:
            try:
                for i in range(6):
                    with block3_closer._BRAVE_LOCK:
                        with guard:
                            lock_counter["active"] += 1
                            lock_counter["max_concurrent"] = max(lock_counter["max_concurrent"], lock_counter["active"])
                        time.sleep(0.005)
                        with guard:
                            lock_counter["active"] -= 1
                    done["b3"] += 1
            except Exception as exc:
                errors.append(f"b3:{exc}")

        def worker_b4() -> None:
            try:
                for i in range(6):
                    with mock.patch.object(block4_comments, "_http_json", return_value=(False, 502, 5.0, {"error": "1211"})):
                        pkt = block4_comments.draft_comment_and_c2dm(f"User {i}", "Precio?", page_key="sofia", db_path=self.db_path)
                        assert pkt["ok"] and pkt["public_lint_ok"] and pkt["c2dm_lint_ok"]
                    with block3_closer._BRAVE_LOCK:
                        with guard:
                            lock_counter["active"] += 1
                            lock_counter["max_concurrent"] = max(lock_counter["max_concurrent"], lock_counter["active"])
                        time.sleep(0.005)
                        with guard:
                            lock_counter["active"] -= 1
                    done["b4"] += 1
            except Exception as exc:
                errors.append(f"b4:{exc}")

        t1 = threading.Thread(target=worker_b3)
        t2 = threading.Thread(target=worker_b4)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        self.assertFalse(t1.is_alive(), "Block 3 thread deadlocked on _BRAVE_LOCK")
        self.assertFalse(t2.is_alive(), "Block 4 thread deadlocked on _BRAVE_LOCK")
        self.assertEqual(errors, [])
        self.assertEqual(done["b3"], 6)
        self.assertEqual(done["b4"], 6)
        self.assertEqual(lock_counter["max_concurrent"], 1)

    def test_06_shrink_never_taps_unread_and_rejects_no_comments(self) -> None:
        els = [{"ref": f"x{i}", "role": "text", "label": f"filler {i}", "bounds": [120, 400 + i, 360, 415 + i]} for i in range(155)]
        els[0] = {"ref": "e19", "role": "button", "label": "Unread", "bounds": [78, 387, 132, 411]}
        els[1] = {"ref": "e21", "role": "button", "label": "Page comments", "bounds": [200, 387, 302, 411]}
        snap = {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": els}
        wiped_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [{"ref": "e24", "role": "text", "label": "No comments", "bounds": [144, 664, 352, 682]}],
        }
        tapped: list[str] = []

        def fake_http(method: str, url: str, payload: dict | None = None, **kwargs):
            if payload and payload.get("action") == "tap":
                tapped.append(str(payload.get("target") or ""))
            return True, 200, 5.0, {"ok": True}

        with mock.patch.object(block4_comments, "_http_json", side_effect=fake_http), \
             mock.patch.object(block4_comments, "_snap_comments_page", return_value=wiped_snap), \
             mock.patch.object(block4_comments.time, "sleep"):
            out_snap, ok = block4_comments._try_shrink_truncated_comments_snap(snap)
        self.assertEqual(tapped, ["@e21"], f"Must tap Page comments (@e21), NEVER Unread (@e19): {tapped}")
        self.assertFalse(ok, "Must reject filter result that wiped posts to 'No comments'")
        self.assertIs(out_snap, snap)

    def test_07_post_switch_resolves_fresh_ref_by_title_instead_of_stale_e32(self) -> None:
        base_els = [
            {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1111111111", "bounds": [42, 88, 844, 235]},
            {"ref": "e24", "role": "image", "label": "Facebook", "bounds": [101, 458, 115, 473]},
            {"ref": "e25", "role": "text", "label": "4 frascos en Costco y Walmart vs 2 gomitas", "bounds": [127, 430, 385, 447]},
            {"ref": "e26", "role": "text", "label": "Mario Mol commented", "bounds": [127, 446, 340, 463]},
            {"ref": "e31", "role": "image", "label": "Facebook", "bounds": [101, 524, 115, 539]},
            {"ref": "e32", "role": "text", "label": "Another post shifted into e32", "bounds": [127, 495, 385, 513]},
            {"ref": "e33", "role": "text", "label": "Someone commented", "bounds": [127, 512, 340, 528]},
            {"ref": "e38", "role": "image", "label": "Facebook", "bounds": [101, 591, 115, 605]},
            {"ref": "e39", "role": "text", "label": "Lo único que sí mantuve cada noche con mi cena", "bounds": [127, 562, 385, 580]},
            {"ref": "e40", "role": "text", "label": "Rosa Paulino commented", "bounds": [127, 578, 340, 594]},
            # Right pane currently on Post #1
            {"ref": "e60", "role": "button", "label": "Mario Mol", "bounds": [604, 994, 654, 1008]},
            {"ref": "e62", "role": "text", "label": "Price", "bounds": [604, 1006, 684, 1025]},
            {"ref": "e66", "role": "button", "label": "Reply", "bounds": [630, 1035, 656, 1048]},
        ]
        switched_els = [
            {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=2222222222", "bounds": [42, 88, 844, 235]},
            {"ref": "e26", "role": "text", "label": "Lo único que sí mantuve cada noche con mi cena", "bounds": [497, 355, 856, 372]},
            {"ref": "e60", "role": "button", "label": "Rosa Paulino", "bounds": [604, 994, 700, 1008]},
            {"ref": "e62", "role": "text", "label": "Precio", "bounds": [604, 1006, 684, 1025]},
            {"ref": "e66", "role": "button", "label": "Reply", "bounds": [630, 1035, 656, 1048]},
            {"ref": "e67", "role": "button", "label": "Send message", "bounds": [675, 1035, 742, 1048]},
        ]
        tapped: list[str] = []

        def fake_http(method: str, url: str, payload: dict | None = None, **kwargs):
            if payload and payload.get("action") == "tap":
                tapped.append(str(payload.get("target") or ""))
            return True, 200, 5.0, {"ok": True}

        with mock.patch.object(block4_comments, "_http_json", side_effect=fake_http), \
             mock.patch.object(
                 block4_comments,
                 "_snap_comments_page",
                 side_effect=[
                     {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": base_els},
                     {"ok": True, "package": block4_comments.BRAVE_PKG, "elements": switched_els},
                 ],
             ), \
             mock.patch.object(block4_comments.time, "sleep"):
            res = block4_comments.scan_facebook_comments(
                post_ref="@e32",
                post_title="Lo único que sí mantuve cada noche con mi cena",
                page_key="sofia",
                db_path=self.db_path,
            )
        self.assertEqual(tapped, ["@e39"], f"Must resolve shifted title to fresh @e39 instead of stale @e32: {tapped}")
        self.assertFalse(res.get("stale_right_pane"))
        self.assertEqual([c["author"] for c in res.get("comments", [])], ["Rosa Paulino"])

    def test_08_zoomed_in_comment_pane_x276_x325_parses_comments_and_reply_input(self) -> None:
        # Exact zoomed-in S20 FE geometry from fail_public_comment_1796669082634.json (Mely De Cruz at x=276, Reply at x=325, input at x=323)
        zoomed_snap = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e70", "role": "button", "label": "Mely De Cruz", "bounds": [276, 556, 400, 585]},
                {"ref": "e71", "role": "button", "label": "6d", "bounds": [414, 562, 437, 579]},
                {"ref": "e72", "role": "text", "label": "Good afternoon, how much do you want the gomitae?", "bounds": [276, 583, 843, 647]},
                {"ref": "e76", "role": "button", "label": "Reply", "bounds": [325, 666, 375, 690]},
                {"ref": "e77", "role": "button", "label": "Send message", "bounds": [410, 666, 536, 690]},
                {"ref": "e89", "role": "input", "label": "Reply as Sofía Bienestar", "bounds": [323, 810, 635, 845]},
                {"ref": "e95", "role": "input", "label": "Comment as Sofía Bienestar", "bounds": [43, 2148, 860, 2148]},
            ],
        }
        comments = block4_comments.parse_post_comments(zoomed_snap, db_path=self.db_path)
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["author"], "Mely De Cruz")
        self.assertEqual(comments[0]["reply_ref"], "@e76")
        self.assertEqual(comments[0]["c2dm_ref"], "@e77")
        inp = block4_comments.find_inline_reply_input(zoomed_snap, "Mely De Cruz", reply_bounds=[325, 666, 375, 690])
        self.assertEqual(inp, "@e89")

    def test_09_clipped_y235_reply_input_scrolls_into_view_before_submit(self) -> None:
        reply_txt = "¡Hola! Son 2 gomitas sin azúcar con la cena en Amazon EE. UU., te mandé los detalles por Messenger."
        snap1 = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1234567890", "bounds": [42, 88, 844, 235]},
                {"ref": "e67", "role": "button", "label": "Jsalomonespino Espino", "bounds": [488, 600, 705, 630]},
                {"ref": "e69", "role": "text", "label": "Price, how can I buy it?", "bounds": [488, 632, 754, 660]},
                {"ref": "e58", "role": "button", "label": "Reply", "bounds": [548, 665, 598, 690]},
            ],
        }
        snap2_box = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": snap1["elements"] + [
                {"ref": "e73", "role": "input", "label": "Reply as Sofía Bienestar", "bounds": [546, 700, 960, 750]},
            ],
        }
        # Mid snap clipped at y=235 (exact fail_public_comment_1796670266649.json failure mode!)
        mid_clipped = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1234567890", "bounds": [42, 88, 844, 235]},
                {"ref": "e73", "role": "input", "label": f"Jsalomonespin {reply_txt[:45]}", "bounds": [546, 235, 1080, 235]},
            ],
        }
        # After scroll up, e73 is visible at y=720 AND Comment submit button @e74 appears!
        mid_scrolled = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1234567890", "bounds": [42, 88, 844, 235]},
                {"ref": "e73", "role": "input", "label": f"Jsalomonespin {reply_txt[:45]}", "bounds": [546, 720, 960, 780]},
                {"ref": "e74", "role": "button", "label": "Comment", "bounds": [970, 730, 1040, 775]},
            ],
        }
        post_ok = {
            "ok": True,
            "package": block4_comments.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "business.facebook.com/latest/inbox/facebook?asset_id=1538603465993151&selected_item_id=1234567890", "bounds": [42, 88, 844, 235]},
                {"ref": "e75", "role": "text", "label": reply_txt, "bounds": [546, 720, 960, 780]},
            ],
        }
        actions: list[dict] = []

        def fake_http(method: str, url: str, payload: dict | None = None, **kwargs):
            if payload:
                actions.append(dict(payload))
            return True, 200, 10.0, {"ok": True}

        target_obj = {"author": "Jsalomonespino Espino", "text": "Price, how can I buy it?", "reply_ref": "@e58", "score": 88, "tier": "hot", "already_replied": False}
        with mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(snap1, "1538603465993151", target_obj)), \
             mock.patch.object(block4_comments, "_http_json", side_effect=fake_http), \
             mock.patch.object(block4_comments, "_snap_comments_page", side_effect=[snap2_box, mid_clipped, mid_scrolled, post_ok]), \
             mock.patch.object(block4_comments.time, "sleep"):
            res = block4_comments.send_public_comment_reply(
                "Jsalomonespino Espino",
                reply_txt,
                page_key="sofia",
                inbound_text="Price, how can I buy it?",
                post_title="Lo único que sí mantuve",
                db_path=self.db_path,
            )
        self.assertTrue(res["sent"], res)
        self.assertTrue(any(a.get("action") == "scroll" and a.get("direction") == "up" for a in actions), f"Expected scroll up recovery: {actions}")
        self.assertTrue(any(a.get("action") == "tap" and a.get("target") == "@e74" for a in actions), f"Expected tap on revealed @e74 Comment btn: {actions}")


if __name__ == "__main__":
    unittest.main()
