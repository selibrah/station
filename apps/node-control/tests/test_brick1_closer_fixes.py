#!/usr/bin/env python3
"""
Regression tests for LEGO Brick #1 ("The Unbreakable DM Reply Pipe") live S20 FE fixes:
  1. 161-element truncation recovery (Unread -> 134 refs, AND viral-day Unread 160 refs -> Search -> 1 row)
  2. reply_ref vs Add label (e75) trap + 3-column split-pane right-sidebar isolation & y=395 center bubble
  3. Pocket AI error 1211 / 1155 / timeout failover via deterministic_fallback across 3 personas
  4. Explicit Non-US LatAm (0-URL polite close) vs US-LatAm ("Soy de México pero vivo en Texas" -> full LinkTw.in)
  5. manychat_managed=True yield guard (ManyChat page yields while non-ManyChat page continues operating)
"""
from __future__ import annotations

import re
import sys
import tempfile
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


class TestBrick1CloserFixes(unittest.TestCase):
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

        self.db_path = self.tmp_path / "brick1.db"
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
    def _build_truncated_161_snap() -> dict:
        truncated_els = [
            {
                "ref": "e1",
                "role": "input",
                "resource_id": "url_bar",
                "label": "business.facebook.com/latest/inbox/all?asset_id=1538603465993151",
                "bounds": [140, 80, 920, 145],
            },
            {"ref": "e10", "role": "button", "label": "Unread", "bounds": [120, 210, 220, 245]},
            {"ref": "e11", "role": "input", "label": "Search", "bounds": [45, 250, 380, 290]},
        ] + [
            {"ref": f"e{20 + i}", "role": "text", "label": f"Thread {i}", "bounds": [60, 310 + i * 10, 360, 325 + i * 10]}
            for i in range(158)
        ]
        assert len(truncated_els) == 161
        return {"ok": True, "package": "com.brave.browser", "elements": truncated_els}

    def test_01_bug1_truncation_recovery_unread_134_and_viral_search_collapse(self) -> None:
        snap_161 = self._build_truncated_161_snap()
        active = block3_closer.parse_active_thread(snap_161, "Sofía Bienestar")
        self.assertTrue(block3_closer._snapshot_is_truncated_right_pane(snap_161, active))

        # Path A: Primary recovery — Unread tap collapses 161 refs down to 134 refs (< 152)
        # with right-pane composer & buyer message visible (no Search needed!)
        unread_134_els = [
            {
                "ref": "e1",
                "role": "input",
                "resource_id": "url_bar",
                "label": "business.facebook.com/latest/inbox/all?asset_id=1538603465993151",
                "bounds": [140, 80, 920, 145],
            },
            {"ref": "e10", "role": "button", "label": "Unread", "bounds": [120, 210, 220, 245]},
            {"ref": "e50", "role": "text", "label": "Maria A. Terrazas", "bounds": [831, 210, 1020, 245]},
            {"ref": "e38", "role": "text", "label": "California", "bounds": [485, 395, 620, 427]},
            {"ref": "e39", "role": "input", "label": "", "bounds": [496, 2087, 772, 2106]},
            {"ref": "e40", "role": "button", "label": "Attach a file", "bounds": [450, 2115, 490, 2150]},
            {"ref": "e41", "role": "button", "label": "Send a Like", "bounds": [740, 2115, 780, 2150]},
        ] + [
            {"ref": f"e{100 + i}", "role": "text", "label": f"Unread row {i}", "bounds": [60, 310 + i * 10, 360, 325 + i * 10]}
            for i in range(127)
        ]
        self.assertEqual(len(unread_134_els), 134)
        snap_134 = {"ok": True, "package": "com.brave.browser", "elements": unread_134_els}

        acts_primary: list[dict] = []

        def _fake_http_primary(method: str, url: str, body=None, timeout: float = 20.0):
            if "/act" in url:
                acts_primary.append(body or {})
                return True, 200, 10.0, {"ok": True}
            return True, 200, 10.0, {}

        with mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http_primary), \
             mock.patch.object(block3_closer, "_snap_brave", side_effect=[snap_134]), \
             mock.patch.object(block3_closer.time, "sleep", return_value=None):
            res_primary = block3_closer._filter_inbox_for_right_pane(snap_161, target_buyer="Maria A. Terrazas")

        self.assertEqual(len(res_primary["elements"]), 134)
        self.assertEqual(acts_primary, [{"action": "tap", "target": "@e10"}])
        parsed_primary = block3_closer.parse_active_thread(res_primary, "Sofía Bienestar")
        self.assertEqual(parsed_primary["reply_ref"], "@e39")
        self.assertIn("California", parsed_primary["buyer_messages"])

        # Path B: Viral-day fallback — Unread still leaves 160 refs (>= 152) -> Search tap+type collapses to 1 row!
        still_busy_160 = {"ok": True, "package": "com.brave.browser", "elements": snap_161["elements"][:160]}
        self.assertEqual(len(still_busy_160["elements"]), 160)
        collapsed_1_row = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                {
                    "ref": "e1",
                    "role": "input",
                    "resource_id": "url_bar",
                    "label": "business.facebook.com/latest/inbox/all?asset_id=1538603465993151",
                    "bounds": [140, 80, 920, 145],
                },
                {"ref": "e12", "role": "text", "label": "Maria A. Terrazas", "bounds": [60, 340, 350, 375]},
                {"ref": "e50", "role": "text", "label": "Maria A. Terrazas", "bounds": [831, 210, 1020, 245]},
                {"ref": "e38", "role": "text", "label": "California", "bounds": [485, 395, 620, 427]},
                {"ref": "e39", "role": "input", "label": "", "bounds": [496, 2087, 772, 2106]},
            ],
        }
        acts_viral: list[dict] = []

        def _fake_http_viral(method: str, url: str, body=None, timeout: float = 20.0):
            if "/act" in url:
                acts_viral.append(body or {})
                return True, 200, 10.0, {"ok": True}
            return True, 200, 10.0, {}

        with mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http_viral), \
             mock.patch.object(block3_closer, "_snap_brave", side_effect=[still_busy_160, collapsed_1_row]), \
             mock.patch.object(block3_closer.time, "sleep", return_value=None):
            res_viral = block3_closer._filter_inbox_for_right_pane(snap_161, target_buyer="Maria A. Terrazas")

        self.assertEqual(len(res_viral["elements"]), 5)
        self.assertEqual(acts_viral[0], {"action": "tap", "target": "@e10"})
        self.assertEqual(acts_viral[1], {"action": "tap", "target": "@e11"})
        self.assertEqual(acts_viral[2], {"action": "type", "target": "@e11", "value": "Maria", "submit": True})
        parsed_viral = block3_closer.parse_active_thread(res_viral, "Sofía Bienestar")
        self.assertEqual(parsed_viral["reply_ref"], "@e39")

    def test_02_bug2_and_bug3_reply_ref_vs_add_label_trap_and_s20fe_geometry(self) -> None:
        # Exact Galaxy S20 FE 3-column split-pane geometry:
        #   - e39 input [496, 2087, 772, 2106] '' above Attach a file / Send a Like at y=2115
        #   - e75 input [831, 658, 1041, 675] 'Add label' in right sidebar
        #   - 'California' at y=395
        snap = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                {
                    "ref": "e1",
                    "role": "input",
                    "resource_id": "url_bar",
                    "label": "business.facebook.com/latest/inbox/all?asset_id=1538603465993151",
                    "bounds": [140, 80, 920, 145],
                },
                # Left inbox search & row
                {"ref": "e11", "role": "input", "label": "Search", "bounds": [45, 250, 380, 290]},
                {"ref": "e12", "role": "text", "label": "Maria A. Terrazas", "bounds": [60, 340, 350, 375]},
                # Center column early bubbles (y=258..427) + avatar button e37 + 'California' at y=395
                {"ref": "e34", "role": "text", "label": "¡Hola Maria! Claro que sí, te cuento cómo pedirlas.", "bounds": [520, 258, 780, 330]},
                {"ref": "e37", "role": "button", "label": "Maria A. Terrazas", "bounds": [445, 380, 475, 415]},
                {"ref": "e38", "role": "text", "label": "California", "bounds": [485, 395, 620, 427]},
                # Real Messenger composer (empty label above Attach a file / Send a Like at y=2115)
                {"ref": "e39", "role": "input", "label": "", "bounds": [496, 2087, 772, 2106]},
                {"ref": "e40", "role": "button", "label": "Attach a file", "bounds": [450, 2115, 490, 2150]},
                {"ref": "e41", "role": "button", "label": "Send a Like", "bounds": [740, 2115, 780, 2150]},
                # Right profile sidebar (x >= 800) with header e50 + Add label e75 + sidebar noise
                {"ref": "e50", "role": "text", "label": "Maria A. Terrazas", "bounds": [831, 210, 1020, 245]},
                {"ref": "e60", "role": "text", "label": "Outcomes", "bounds": [831, 310, 960, 340]},
                {"ref": "e61", "role": "text", "label": "Order status", "bounds": [831, 360, 960, 390]},
                {"ref": "e62", "role": "text", "label": "Manage labels", "bounds": [831, 590, 980, 620]},
                {"ref": "e63", "role": "text", "label": "Suggested labels", "bounds": [831, 625, 990, 650]},
                {"ref": "e75", "role": "input", "label": "Add label", "bounds": [831, 658, 1041, 675]},
                {"ref": "e76", "role": "text", "label": "New customer", "bounds": [831, 700, 980, 730]},
                {"ref": "e77", "role": "text", "label": "Today's date (12/07)", "bounds": [831, 740, 1010, 770]},
                {"ref": "e78", "role": "text", "label": "Notes", "bounds": [831, 800, 920, 830]},
                {"ref": "e79", "role": "text", "label": "Keep track of important customer interactions.", "bounds": [831, 840, 1040, 900]},
            ],
        }
        parsed = block3_closer.parse_active_thread(snap, "Sofía Bienestar")
        self.assertEqual(parsed["reply_ref"], "@e39")
        self.assertNotEqual(parsed["reply_ref"], "@e75")
        self.assertIn("Maria A. Terrazas", parsed["header_candidates"])
        self.assertEqual(parsed["page_messages"], ["¡Hola Maria! Claro que sí, te cuento cómo pedirlas."])
        self.assertEqual(parsed["buyer_messages"], ["California"])

        sidebar_noise = {"Order status", "Manage labels", "Notes", "Suggested labels", "Outcomes", "New customer"}
        self.assertFalse(sidebar_noise & set(parsed["page_messages"]))
        self.assertFalse(sidebar_noise & set(parsed["buyer_messages"]))

        # Verify Add label (e75) does NOT break verify_dm_post_send!
        sent_ok, meta = block3_closer.verify_dm_post_send(
            snap["elements"],
            "Hola Maria, claro que sí, aquí tienes el enlace: https://linktw.in/lpsneg",
            "https://linktw.in/lpsneg",
        )
        self.assertTrue(sent_ok)
        self.assertTrue(meta["composer_cleared"])
        self.assertFalse(meta["composer_has_draft"])

    def test_03_bug4_pocket_ai_1211_1155_timeout_failover_and_persona_rotation(self) -> None:
        pages_by_key = {
            "sofia": ("1538603465993151", "https://linktw.in/lpsneg", ("amiga", "sofía", "en amazon ee. uu.")),
            "carlos": ("1503088536215663", "https://linktwin.co/slgfhg", ("compa", "directo", "amazon ee. uu.")),
            "lupita": ("1509998887776665", "https://linktwin.co/zrpgtq", ("mi vida", "corazón", "mija", "amazon ee. uu.")),
        }
        pages_registry.update_page(
            "lupita",
            {"asset_id": "1509998887776665", "enabled": True},
            pages_file=self.pages_file,
        )

        failures = [
            ("error_1211", (False, 502, 48.0, {"ok": False, "error": "Gemini Web error code 1211"})),
            ("error_1155", (False, 502, 52.0, {"ok": False, "error": "Gemini Web error code 1155"})),
            ("timeout_28s", TimeoutError("Pocket AI read timed out after 28s")),
        ]

        buyers = [
            ("Elena Gomez", "Vivo en Florida, precio por favor?"),
            ("Rosa Martinez", "Cuánto cuesta el frasco?"),
            ("Mateo Silva", "No tengo tarjeta, pago en efectivo"),
            ("Lucia Herrera", "Cómo se toma y cuántas gomitas al día?"),
        ]

        for pk, (aid, expected_link, _) in pages_by_key.items():
            seen_drafts: set[str] = set()
            for idx, (buyer_name, msg) in enumerate(buyers):
                fail_label, fail_effect = failures[idx % len(failures)]
                snap_us = {
                    "ok": True,
                    "package": "com.brave.browser",
                    "elements": [
                        {
                            "ref": "e1",
                            "role": "input",
                            "resource_id": "url_bar",
                            "label": f"business.facebook.com/latest/inbox/all?asset_id={aid}",
                            "bounds": [140, 80, 920, 145],
                        },
                        {"ref": "e20", "role": "button", "label": buyer_name, "bounds": [455, 220, 760, 245]},
                        {"ref": "e21", "role": "text", "label": msg, "bounds": [480, 520, 780, 570]},
                        {"ref": "e39", "role": "input", "label": "", "bounds": [496, 2087, 772, 2106]},
                    ],
                }

                def _fail_generate(method: str, url: str, body=None, timeout: float = 20.0, _eff=fail_effect):
                    if "/generate" in url:
                        if isinstance(_eff, Exception):
                            raise _eff
                        return _eff
                    return True, 200, 10.0, {"ok": True}

                with mock.patch.object(block3_closer, "_snap_brave", return_value=snap_us), \
                     mock.patch.object(block3_closer, "_http_json", side_effect=_fail_generate):
                    dr = block3_closer.open_and_draft_buyer(buyer_name, page_key=pk)

                self.assertTrue(dr["ok"], f"{pk}/{fail_label} failed: {dr}")
                self.assertEqual(dr["draft_source"], "deterministic_fallback")
                self.assertTrue(dr["lint_ok"], f"Lint failed for {pk}/{fail_label}: {dr['lint_issues']}")
                self.assertIn(expected_link, dr["draft_text"])
                self.assertIsNone(
                    block2_ai.FORBIDDEN_MEDICAL_RE.search(dr["draft_text"]),
                    f"Medical claim found in {dr['draft_text']}",
                )
                seen_drafts.add(dr["draft_text"])
            self.assertGreaterEqual(len(seen_drafts), 3, f"Expected rotating phrasings for persona {pk}")

    def test_04_bug4_non_us_latam_zero_url_vs_us_latam_full_link(self) -> None:
        # Pure Non-US LatAm cases -> is_non_us_latam == True, 0 URLs, polite Solo Amazon EE. UU. answer
        non_us_cases = [
            ("Mariano Cholán", "Cuánto es su precio para cajamarca peru", "cajamarca"),
            ("Camila Rojas", "Hola desde Bogotá Colombia", "colombia"),
        ]
        for buyer_name, msg, expected_loc in non_us_cases:
            self.assertEqual(block3_closer.detect_non_us_latam(msg), expected_loc)
            snap_latam = {
                "ok": True,
                "package": "com.brave.browser",
                "elements": [
                    {
                        "ref": "e1",
                        "role": "input",
                        "resource_id": "url_bar",
                        "label": "business.facebook.com/latest/inbox/all?asset_id=1538603465993151",
                        "bounds": [140, 80, 920, 145],
                    },
                    {"ref": "e20", "role": "button", "label": buyer_name, "bounds": [455, 220, 760, 245]},
                    {"ref": "e21", "role": "text", "label": msg, "bounds": [480, 520, 780, 570]},
                    {"ref": "e39", "role": "input", "label": "", "bounds": [496, 2087, 772, 2106]},
                ],
            }
            with mock.patch.object(block3_closer, "_snap_brave", return_value=snap_latam):
                dr = block3_closer.open_and_draft_buyer(buyer_name, page_key="sofia")

            self.assertTrue(dr["ok"])
            self.assertTrue(dr["is_non_us_latam"])
            self.assertTrue(dr["lint_ok"])
            self.assertFalse(re.search(r"https?://|linktw\.in|linktwin\.co", dr["draft_text"], re.I))
            self.assertTrue(
                ("ee. uu." in dr["draft_text"].lower()) or ("estados unidos" in dr["draft_text"].lower()),
                f"Expected EE. UU. availability note in {dr['draft_text']}",
            )
            lint_ok, lint_issues = block2_ai.lint_sofia_text(dr["draft_text"], require_amazon=False, forbid_urls=True)
            self.assertTrue(lint_ok, f"forbid_urls lint failed: {lint_issues}")

        # US-resident mentioning Mexico ("Soy de México pero vivo en Texas") -> NOT non-US, gets full LinkTw.in!
        us_msg = "Soy de México pero vivo en Texas"
        self.assertEqual(block3_closer.detect_non_us_latam(us_msg), "")
        snap_us_latam = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                {
                    "ref": "e1",
                    "role": "input",
                    "resource_id": "url_bar",
                    "label": "business.facebook.com/latest/inbox/all?asset_id=1538603465993151",
                    "bounds": [140, 80, 920, 145],
                },
                {"ref": "e20", "role": "button", "label": "Óscar Muñoz", "bounds": [455, 220, 760, 245]},
                {"ref": "e21", "role": "text", "label": us_msg, "bounds": [480, 520, 780, 570]},
                {"ref": "e39", "role": "input", "label": "", "bounds": [496, 2087, 772, 2106]},
            ],
        }
        with mock.patch.object(block3_closer, "_snap_brave", return_value=snap_us_latam), \
             mock.patch.object(
                 block3_closer,
                 "_http_json",
                 return_value=(False, 502, 40.0, {"ok": False, "error": "Gemini Web error code 1211"}),
             ):
            dr_us = block3_closer.open_and_draft_buyer("Óscar Muñoz", page_key="sofia")

        self.assertTrue(dr_us["ok"])
        self.assertFalse(dr_us["is_non_us_latam"])
        self.assertTrue(dr_us["lint_ok"])
        self.assertIn("https://linktw.in/lpsneg", dr_us["draft_text"])

    def test_05_bug4_manychat_yield_guard_isolated_per_page(self) -> None:
        bridge_src = (NODE_CONTROL_DIR.parent.parent / "scripts" / "pocket_station_bridge.mjs").read_text(encoding="utf-8")
        self.assertIn("error code 1211", bridge_src)

        pages_registry.update_page("sofia", {"manychat_managed": True}, pages_file=self.pages_file)
        self.assertTrue(pages_registry.is_manychat_managed("sofia", pages_file=self.pages_file))
        self.assertTrue(pages_registry.is_manychat_managed("1538603465993151", pages_file=self.pages_file))
        self.assertFalse(pages_registry.is_manychat_managed("carlos", pages_file=self.pages_file))

        # ManyChat-managed page yields cleanly without scanning or sending Brave DMs
        with mock.patch.object(block3_closer, "is_us_sleep_window", return_value=False), \
             mock.patch.object(block3_closer, "scan_brave_inbox") as m_scan_sofia, \
             mock.patch.object(block3_closer, "send_approved_dm") as m_send_sofia:
            sw_sofia = block3_closer.run_auto_closer_sweep(force=False, page_key="sofia")
        self.assertTrue(sw_sofia["ok"])
        self.assertTrue(sw_sofia["skipped"])
        self.assertEqual(sw_sofia["reason"], "ManyChat managed (Brave auto-DM yielded to prevent duplicates)")
        m_scan_sofia.assert_not_called()
        m_send_sofia.assert_not_called()

        # Non-ManyChat page (Carlos) continues operating normally!
        with mock.patch.object(block3_closer, "is_us_sleep_window", return_value=False), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(block3_closer, "_is_block4_sweep_running", return_value=False), \
             mock.patch.object(block3_closer, "is_brave_lock_held", return_value=False), \
             mock.patch.object(
                 block3_closer,
                 "scan_brave_inbox",
                 return_value={
                     "ok": True,
                     "pending_count": 1,
                     "leads": [{"buyer": "Elena Gomez", "preview": "Precio por favor?", "score": 92, "needs_reply": True}],
                 },
             ), \
             mock.patch.object(
                 block3_closer,
                 "open_and_draft_buyer",
                 return_value={
                     "ok": True,
                     "lint_ok": True,
                     "header_lock_buyer": "Elena Gomez",
                     "draft_text": "Hola Elena, aquí tienes Amazon EE. UU.: https://linktwin.co/slgfhg",
                 },
             ), \
             mock.patch.object(
                 block3_closer,
                 "send_approved_dm",
                 return_value={"ok": True, "sent": True, "latency_ms": 120.0},
             ) as m_send_carlos:
            sw_carlos = block3_closer.run_auto_closer_sweep(force=False, page_key="carlos")

        self.assertTrue(sw_carlos["ok"])
        self.assertFalse(sw_carlos.get("skipped", False))
        self.assertEqual(sw_carlos["sent_count"], 1)
        self.assertEqual(sw_carlos["sent_buyers"], ["Elena Gomez"])
        m_send_carlos.assert_called_once()

        # Block 4 public comment still runs on ManyChat page, C2DM auto-send yields
        fake_scan = {
            "ok": True,
            "posts": [{"title": "Post 1", "ref": "@p1", "has_new": True}],
            "comments": [
                {
                    "author": "Ana Diaz",
                    "text": "Precio por favor",
                    "score": 90,
                    "tier": "hot",
                    "needs_reply": True,
                    "c2dm_eligible": True,
                    "has_c2dm": True,
                    "c2dm_ref": "@m1",
                },
            ],
            "active_post_title": "Post 1",
            "active_post_key": "post:1",
        }
        with mock.patch.object(block4_comments, "scan_facebook_comments", return_value=fake_scan), \
             mock.patch.object(block4_comments, "_is_page_comments_paused", return_value=False), \
             mock.patch.object(block3_closer, "is_us_sleep_window", return_value=False), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(
                 block4_comments,
                 "draft_comment_and_c2dm",
                 return_value={
                     "ok": True,
                     "public_reply": "Hola Ana, son 2 gomitas al día en Amazon EE. UU.",
                     "public_lint_ok": True,
                     "c2dm_reply": "Hola https://linktw.in/lpsneg",
                     "c2dm_lint_ok": True,
                 },
             ), \
             mock.patch.object(block4_comments, "send_public_comment_reply", return_value={"sent": True, "latency_ms": 100}) as m_pub, \
             mock.patch.object(block4_comments, "send_c2dm_private_reply") as m_c2:
            res4 = block4_comments.run_auto_comments_sweep(force=False, page_key="sofia")

        self.assertTrue(res4["ok"])
        self.assertEqual(res4["public_sent"], ["Ana Diaz"])
        self.assertEqual(res4["c2dm_sent"], [])
        m_pub.assert_called_once()
        m_c2.assert_not_called()


if __name__ == "__main__":
    unittest.main()
