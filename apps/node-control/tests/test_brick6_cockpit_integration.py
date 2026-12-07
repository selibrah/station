#!/usr/bin/env python3
"""
Unit & integration tests for LEGO Brick #6:
(Executive Sales Cockpit + ManyChat 1-Click UI Toggle + LinkTw.in Attribution)
  1. test_01_cockpit_attribution_matches_linktwin_slugs_and_manychat_state
  2. test_02_manychat_toggle_roundtrip_updates_registry_and_yields_brave
  3. test_03_collect_block3_status_exposes_nudges_cockpit_and_4_breakers
  4. test_04_app_js_syntax_and_zero_unsafe_innerhtml_in_cockpit
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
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
import server


def _seed_buyer(
    db_path: Path,
    name: str,
    *,
    page_key: str,
    funnel_stage: str,
    total_inbound: int = 1,
    total_outbound: int = 1,
    last_inbound_at: float = 1000.0,
    last_outbound_at: float = 1100.0,
    link_sent_at: float = 1100.0,
) -> None:
    conn = buyer_memory.init_memory_db(db_path)
    try:
        bkey = buyer_memory._key(name)
        conn.execute(
            """
            INSERT INTO buyer_profiles (
                buyer_key, page_key, display_name, first_name, persona_id, relationship_tier, funnel_stage,
                city_state, profile_bio, objections_json, notes_json, handling_guide, custom_tags_json,
                human_muted_until, vip_alert, total_inbound, total_outbound,
                first_seen_at, last_seen_at, last_inbound_at, last_outbound_at, link_sent_at,
                first_response_sec, nudge_count, last_nudge_at, nudge_dismissed, stage_updated_at, stage_manual, enriched_at
            ) VALUES (?, ?, ?, ?, 'ready_price_buyer', 'returning', ?, 'Texas, US', '', '[]', '[]', '', '[]',
                      0.0, '', ?, ?, ?, ?, ?, ?, ?, 45.0, 0, 0.0, 0, ?, 0, 0.0)
            """,
            (
                bkey, page_key, name, name.split()[0], funnel_stage,
                total_inbound, total_outbound,
                last_inbound_at, max(last_inbound_at, last_outbound_at),
                last_inbound_at, last_outbound_at, link_sent_at,
                max(last_inbound_at, last_outbound_at),
            ),
        )
        conn.execute(
            "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'inbound', 'Hola cuanto cuesta?', ?)",
            (bkey, last_inbound_at),
        )
        if total_outbound > 0:
            conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'outbound', 'Aqui tienes el link', ?)",
                (bkey, last_outbound_at),
            )
        conn.commit()
    finally:
        conn.close()


class TestBrick6CockpitIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.data_dir = self.tmp_path / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.tmp_path / "brick6.db"

        self.orig_env_data = os.environ.get("NODE_CONTROL_DATA_DIR")
        os.environ["NODE_CONTROL_DATA_DIR"] = str(self.data_dir)

        self.orig_b3_db = block3_closer.STATE_DB
        self.orig_mem_db = buyer_memory.STATE_DB
        self.orig_led_db = engagement_ledger.DEFAULT_DB_PATH
        self.orig_pages_file = pages_registry.PAGES_FILE
        self.orig_breakers = pipeline_guardrails.BREAKERS_PATH
        self.orig_sched = pipeline_guardrails.SCHEDULER_PATH
        self.orig_auto_cfg = block3_closer.AUTO_CFG_FILE
        self.orig_srv_data = server.DATA_DIR
        self.orig_srv_auth = server.AUTH_FILE
        self.orig_srv_events = server.EVENTS_FILE
        self.orig_srv_cfg = server.CONFIG_FILE
        self.orig_srv_pass = server.PASS_HINT_FILE

        block3_closer.STATE_DB = self.db_path
        buyer_memory.STATE_DB = self.db_path
        engagement_ledger.DEFAULT_DB_PATH = self.db_path
        pages_registry.PAGES_FILE = self.data_dir / "pages_registry.json"
        pipeline_guardrails.BREAKERS_PATH = self.data_dir / "circuit_breakers.json"
        pipeline_guardrails.SCHEDULER_PATH = self.data_dir / "sweep_scheduler.json"
        block3_closer.AUTO_CFG_FILE = self.data_dir / "closer_auto.json"
        server.DATA_DIR = self.data_dir
        server.AUTH_FILE = self.data_dir / "auth.json"
        server.EVENTS_FILE = self.data_dir / "events.jsonl"
        server.CONFIG_FILE = self.data_dir / "config.json"
        server.PASS_HINT_FILE = self.data_dir / "passphrase.txt"

        buyer_memory.init_memory_db(self.db_path).close()
        engagement_ledger.init_ledger_db(self.db_path).close()
        pages_registry.load_pages()

    def tearDown(self) -> None:
        if self.orig_env_data is None:
            os.environ.pop("NODE_CONTROL_DATA_DIR", None)
        else:
            os.environ["NODE_CONTROL_DATA_DIR"] = self.orig_env_data
        block3_closer.STATE_DB = self.orig_b3_db
        buyer_memory.STATE_DB = self.orig_mem_db
        engagement_ledger.DEFAULT_DB_PATH = self.orig_led_db
        pages_registry.PAGES_FILE = self.orig_pages_file
        pipeline_guardrails.BREAKERS_PATH = self.orig_breakers
        pipeline_guardrails.SCHEDULER_PATH = self.orig_sched
        block3_closer.AUTO_CFG_FILE = self.orig_auto_cfg
        server.DATA_DIR = self.orig_srv_data
        server.AUTH_FILE = self.orig_srv_auth
        server.EVENTS_FILE = self.orig_srv_events
        server.CONFIG_FILE = self.orig_srv_cfg
        server.PASS_HINT_FILE = self.orig_srv_pass
        self.tmp.cleanup()

    def test_01_cockpit_attribution_matches_linktwin_slugs_and_manychat_state(self) -> None:
        now = time.time()
        # Graceful empty cache when block5_linktwin_cache.json does not exist
        empty_cockpit = block3_closer.build_cockpit_attribution("all", db_path=self.db_path)
        self.assertEqual(empty_cockpit["totals"]["linktwin_clicks"], 0)
        self.assertEqual(empty_cockpit["totals"]["manychat_pages_count"], 0)

        # Write live LinkTw.in slug clicks cache + seed multi-page buyers
        cache_path = self.data_dir / "block5_linktwin_cache.json"
        cache_path.write_text(
            json.dumps({"slug_clicks": {"lpsneg": 412, "slgfhg": 88, "zrpgtq": 17}}),
            encoding="utf-8",
        )
        _seed_buyer(self.db_path, "Sofia Buyer Wait", page_key="sofia", funnel_stage="inquiry", total_outbound=0, last_inbound_at=now - 120, last_outbound_at=0.0, link_sent_at=0.0)
        _seed_buyer(self.db_path, "Sofia Buyer Link", page_key="sofia", funnel_stage="link_sent", last_inbound_at=now - 3600, last_outbound_at=now - 3500, link_sent_at=now - 3500)
        _seed_buyer(self.db_path, "Sofia Buyer Won", page_key="sofia", funnel_stage="purchased", last_inbound_at=now - 7200, last_outbound_at=now - 7000, link_sent_at=now - 7000)
        _seed_buyer(self.db_path, "Carlos Buyer Stalled", page_key="carlos", funnel_stage="stalled_24h", last_inbound_at=now - 90000, last_outbound_at=now - 89000, link_sent_at=now - 89000)
        _seed_buyer(self.db_path, "Lupita Buyer Link", page_key="lupita", funnel_stage="link_sent", last_inbound_at=now - 1800, last_outbound_at=now - 1700, link_sent_at=now - 1700)

        pages_registry.update_page_fields("lupita", {"asset_id": "999888777666", "enabled": True, "manychat_managed": True})

        cockpit = block3_closer.build_cockpit_attribution("all", db_path=self.db_path)
        by_pk = {p["page_key"]: p for p in cockpit["pages"]}

        self.assertEqual(by_pk["sofia"]["slug"], "lpsneg")
        self.assertEqual(by_pk["sofia"]["linktwin_clicks"], 412)
        self.assertEqual(by_pk["sofia"]["waiting_hot"], 1)
        self.assertEqual(by_pk["sofia"]["dm_links_sent"], 2)  # link_sent + purchased
        self.assertFalse(by_pk["sofia"]["manychat_managed"])

        self.assertEqual(by_pk["carlos"]["slug"], "slgfhg")
        self.assertEqual(by_pk["carlos"]["linktwin_clicks"], 88)
        self.assertEqual(by_pk["carlos"]["stalled_24h"], 1)
        self.assertEqual(by_pk["carlos"]["dm_links_sent"], 1)

        self.assertEqual(by_pk["lupita"]["slug"], "zrpgtq")
        self.assertEqual(by_pk["lupita"]["linktwin_clicks"], 17)
        self.assertTrue(by_pk["lupita"]["manychat_managed"])

        self.assertEqual(cockpit["totals"]["linktwin_clicks"], 517)
        self.assertEqual(cockpit["totals"]["dm_links_sent"], 4)
        self.assertEqual(cockpit["totals"]["manychat_pages_count"], 1)

    def test_02_manychat_toggle_roundtrip_updates_registry_and_yields_brave(self) -> None:
        pages_registry.update_page_fields("lupita", {"asset_id": "190011223344", "enabled": True, "manychat_managed": False})
        server.ensure_auth_config()
        tok = server.issue_session_token()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            cookie_hdr = f"{server.SESSION_COOKIE}={tok}"
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/pages/update",
                data=json.dumps({"page_key": "lupita", "manychat_managed": True}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Cookie": cookie_hdr},
            )
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(body["result"]["ok"])
            self.assertTrue(body["page"]["manychat_managed"])
            self.assertIn("block3", body)
            self.assertIn("cockpit", body["block3"])
            lup_c = next(p for p in body["block3"]["cockpit"]["pages"] if p["page_key"] == "lupita")
            self.assertTrue(lup_c["manychat_managed"])
            self.assertTrue(pages_registry.is_manychat_managed("lupita"))

            req_get = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/block3/cockpit?page_key=all",
                method="GET",
                headers={"Cookie": cookie_hdr},
            )
            with urllib.request.urlopen(req_get, timeout=5.0) as resp2:
                cockpit_res = json.loads(resp2.read().decode("utf-8"))
            self.assertTrue(cockpit_res["ok"])
            self.assertEqual(cockpit_res["cockpit"]["totals"]["manychat_pages_count"], 1)
            self.assertEqual(set(cockpit_res["breakers"]["channels"].keys()), {"direct_dm", "public_comment", "c2dm", "direct_dm_nudge"})
        finally:
            httpd.shutdown()
            httpd.server_close()

        # Verify Brave auto-closer yields immediately on ManyChat-managed pages
        res_lup = block3_closer.run_auto_closer_sweep(page_key="lupita", force=True)
        self.assertTrue(res_lup.get("ok"))
        self.assertTrue(res_lup.get("skipped"))
        self.assertIn("ManyChat", res_lup.get("reason", ""))

        # And also verify scheduler excludes ManyChat-managed pages when running Sofia
        pages_registry.update_page_fields("carlos", {"manychat_managed": True})
        with mock.patch.object(block3_closer, "is_closer_paused", return_value=False), \
             mock.patch.object(block3_closer, "is_us_sleep_window", return_value=False), \
             mock.patch.object(block3_closer, "_is_block4_sweep_running", return_value=False), \
             mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
             mock.patch.object(block3_closer, "scan_brave_inbox", return_value={"ok": True, "leads": [], "asset_id": "1538603465993151"}) as m_scan:
            res_sof = block3_closer.run_auto_closer_sweep(page_key="sofia", force=True)
            self.assertTrue(res_sof.get("ok"))
            self.assertFalse(res_sof.get("skipped"))
            self.assertGreaterEqual(m_scan.call_count, 1)

    def test_03_collect_block3_status_exposes_nudges_cockpit_and_4_breakers(self) -> None:
        now = time.time()
        _seed_buyer(
            self.db_path,
            "Elena Nudge Ready",
            page_key="sofia",
            funnel_stage="link_sent",
            last_inbound_at=now - 90000,
            last_outbound_at=now - 89000,
            link_sent_at=now - 89000,
        )
        pipeline_guardrails.record_channel_failure(
            "c2dm",
            error_code="C2DM_HEADER_LOCK_ABORT",
            reason="simulated fault",
            threshold=1,
            cooldown_sec=300.0,
            now=now,
        )
        status = block3_closer.collect_block3_status("all")
        self.assertTrue(status["ok"])
        self.assertIn("nudges", status)
        self.assertIn("cockpit", status)
        self.assertIn("breakers", status)
        self.assertFalse(status["nudges"]["auto_nudge_enabled"])
        self.assertEqual(status["nudges"]["stats"]["r1_eligible"], 1)
        self.assertEqual(
            set(status["breakers"]["channels"].keys()),
            {"direct_dm", "public_comment", "c2dm", "direct_dm_nudge"},
        )
        self.assertTrue(status["breakers"]["channels"]["c2dm"]["open"])
        self.assertFalse(status["breakers"]["channels"]["direct_dm"]["open"])
        # Must serialize cleanly to JSON without Python sets
        dumped = json.dumps(status)
        self.assertIn("Elena Nudge Ready", dumped)

    def test_04_app_js_syntax_and_zero_unsafe_innerhtml_in_cockpit(self) -> None:
        app_js = (NODE_CONTROL_DIR / "static" / "app.js").read_text(encoding="utf-8")
        node_bin = Path("/Users/rocket/.nvm/versions/node/v22.23.4/bin/node")
        node_cmd = str(node_bin) if node_bin.is_file() else (shutil.which("node") or "")
        if node_cmd:
            proc = subprocess.run([node_cmd, "--check", str(NODE_CONTROL_DIR / "static" / "app.js")], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)

        for token in (
            "openB3NudgeReviewModal",
            "b3-breaker-pills",
            "b3-cockpit-strip",
            "b3-mc-toggle",
            "b3-nudge-kpi-bar",
            "api/v1/block3/nudges/draft",
            "api/v1/block3/nudges/send",
            "api/v1/block3/nudges/dismiss",
            "manychat_managed",
        ):
            self.assertIn(token, app_js, f"Missing Brick #6 UI token: {token}")

        m = re.search(r"function openB3NudgeReviewModal\(.*?^\s*function renderBlock3\(", app_js, re.S | re.M)
        self.assertIsNotNone(m)
        self.assertNotIn("innerHTML", m.group(0))

        m2 = re.search(r"const renderFunnelInto = \(container, funnel, pageScope\) => \{.*?^\s*const renderBlock3Funnel =", app_js, re.S | re.M)
        self.assertIsNotNone(m2)
        self.assertNotIn("innerHTML", m2.group(0))


if __name__ == "__main__":
    unittest.main()
