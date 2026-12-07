#!/usr/bin/env python3
"""
Phase 1 (of 10) — Block 3 DM Sales Funnel Truth, Bug Purge & API Integration Tests
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block3_closer
import buyer_memory
import server


class TestBlock3Phase1Funnel(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "phase1_funnel.db"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_additive_migration_and_backfill_on_legacy_schema(self) -> None:
        """Legacy pre-Phase-1 buyer_profiles DB upgrades cleanly with 0 data loss and classifies stalled 24h+ buyers."""
        now = 1_800_000_000.0
        # Create OLD pre-Phase-1 schema manually
        conn = sqlite3.connect(str(self.db_path))
        conn.executescript(
            """
            CREATE TABLE buyer_profiles (
                buyer_key TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                first_name TEXT NOT NULL DEFAULT '',
                persona_id TEXT NOT NULL DEFAULT 'curious_general',
                relationship_tier TEXT NOT NULL DEFAULT 'new',
                city_state TEXT NOT NULL DEFAULT '',
                profile_bio TEXT NOT NULL DEFAULT '',
                objections_json TEXT NOT NULL DEFAULT '[]',
                notes_json TEXT NOT NULL DEFAULT '[]',
                handling_guide TEXT NOT NULL DEFAULT '',
                custom_tags_json TEXT NOT NULL DEFAULT '[]',
                human_muted_until REAL NOT NULL DEFAULT 0,
                vip_alert TEXT NOT NULL DEFAULT '',
                total_inbound INTEGER NOT NULL DEFAULT 0,
                total_outbound INTEGER NOT NULL DEFAULT 0,
                first_seen_at REAL NOT NULL DEFAULT 0,
                last_seen_at REAL NOT NULL DEFAULT 0,
                enriched_at REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE buyer_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                buyer_key TEXT NOT NULL,
                direction TEXT NOT NULL,
                body TEXT NOT NULL,
                ts REAL NOT NULL,
                UNIQUE(buyer_key, direction, body)
            );
            CREATE TABLE persona_playbooks (
                persona_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                badge TEXT NOT NULL,
                detection_summary TEXT NOT NULL,
                playbook_prompt TEXT NOT NULL,
                hook_angle TEXT NOT NULL,
                updated_at REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE brave_sends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                kind TEXT NOT NULL,
                asset_id TEXT NOT NULL,
                buyer_name TEXT NOT NULL,
                reply_text TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 1
            );
            """
        )
        # Seed 3 legacy buyers:
        # 1) Stalled > 24h after link sent (sofia)
        conn.execute(
            "INSERT INTO buyer_profiles(buyer_key, display_name, persona_id, objections_json, total_inbound, total_outbound, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?)",
            ("maria lopez", "Maria Lopez", "ready_price_buyer", '["price_or_how_to_buy"]', 1, 1, now - 90000, now - 89000),
        )
        conn.execute("INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES ('maria lopez', 'inbound', 'Cuanto cuesta?', ?)", (now - 90000,))
        conn.execute("INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES ('maria lopez', 'outbound', 'Aqui esta el link https://linktw.in/lpsneg', ?)", (now - 89400,))
        conn.execute("INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES (?, 'direct_dm', '1538603465993151', 'Maria Lopez', 'https://linktw.in/lpsneg', 1)", (now - 89400,))
        # 2) Fresh link sent 2h ago (carlos)
        conn.execute(
            "INSERT INTO buyer_profiles(buyer_key, display_name, persona_id, objections_json, total_inbound, total_outbound, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?)",
            ("juan perez", "Juan Perez", "no_card_cash_buyer", '["no_credit_card"]', 2, 1, now - 8000, now - 7200),
        )
        conn.execute("INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES ('juan perez', 'inbound', 'No tengo tarjeta', ?)", (now - 8000,))
        conn.execute("INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES ('juan perez', 'outbound', 'Usa gift card en Amazon https://linktwin.co/slgfhg', ?)", (now - 7200,))
        conn.execute("INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES (?, 'direct_dm', '1503088536215663', 'Juan Perez', 'https://linktwin.co/slgfhg', 1)", (now - 7200,))
        # 3) Waiting hot (never replied)
        conn.execute(
            "INSERT INTO buyer_profiles(buyer_key, display_name, persona_id, objections_json, total_inbound, total_outbound, first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?)",
            ("rosa diaz", "Rosa Diaz", "ready_price_buyer", '["price_or_how_to_buy"]', 1, 0, now - 1200, now - 1200),
        )
        conn.execute("INSERT INTO buyer_messages(buyer_key, direction, body, ts) VALUES ('rosa diaz', 'inbound', 'Precio por favor', ?)", (now - 1200,))
        conn.commit()
        conn.close()

        # Run Phase 1 funnel summary (auto-migrates + auto-backfills)
        funnel = buyer_memory.build_sales_funnel_summary(page_key="all", now=now, db_path=self.db_path)
        self.assertEqual(funnel["counts"]["total"], 3)
        self.assertEqual(funnel["counts"]["stalled_24h"], 1)
        self.assertEqual(funnel["counts"]["link_sent"], 1)
        self.assertEqual(funnel["counts"]["waiting_hot"], 1)
        self.assertEqual(funnel["per_page"]["sofia"]["stalled_24h"], 1)
        self.assertEqual(funnel["per_page"]["carlos"]["link_sent"], 1)
        self.assertGreater(funnel["est_recoverable_usd"], 0)
        # TTFR measured for maria (600s) and juan (800s)
        self.assertEqual(funnel["sla"]["measured_count"], 2)
        self.assertIn(funnel["sla"]["median_ttfr_sec"], (600.0, 800.0))

        # Page-scoped filter returns only Sofia
        sofia_f = buyer_memory.build_sales_funnel_summary(page_key="sofia", now=now, db_path=self.db_path)
        self.assertEqual(sofia_f["counts"]["total"], 1)
        self.assertEqual(sofia_f["counts"]["stalled_24h"], 1)

    def test_02_operator_stage_override_locks_purchased_across_touchpoints(self) -> None:
        """Marking a buyer Won ('purchased') persists even when subsequent messages are ingested."""
        buyer_memory.ingest_buyer_touchpoint(
            "Elena Ruiz",
            inbound_messages=["Quiero comprar 2 frascos"],
            outbound_messages=["Aqui tienes https://linktw.in/lpsneg"],
            page_key="sofia",
            db_path=self.db_path,
        )
        res = buyer_memory.set_buyer_funnel_stage("Elena Ruiz", "won", note="Ordered 2 bottles", page_key="sofia", db_path=self.db_path)
        self.assertTrue(res["ok"])
        self.assertEqual(res["stage"], "purchased")

        # Subsequent thank-you message MUST NOT downgrade 'purchased' back to 'inquiry' or 'link_sent'
        prof2 = buyer_memory.ingest_buyer_touchpoint(
            "Elena Ruiz",
            inbound_messages=["Gracias ya lo pedi!"],
            page_key="sofia",
            db_path=self.db_path,
        )
        self.assertEqual(prof2["funnel_stage"], "purchased")

        funnel = buyer_memory.build_sales_funnel_summary(page_key="sofia", db_path=self.db_path)
        self.assertEqual(funnel["counts"]["purchased"], 1)
        self.assertEqual(funnel["rates"]["won_rate_pct"], 100.0)

    def test_03_parse_active_thread_strips_meta_comment_banner_and_buyer_name(self) -> None:
        """Regression test for Carmen (#187) & Feenando (#200) Meta banner/name inbound pollution."""
        snap = {
            "ok": True,
            "package": "com.brave.browser",
            "elements": [
                {"ref": "e1", "role": "image", "label": "Seen by Carmen Acevedo at 10:02", "bounds": [500, 900, 540, 940]},
                {"ref": "e2", "role": "text", "label": "You are responding to a user comment to a post on your Page.", "bounds": [480, 450, 880, 500]},
                {"ref": "e3", "role": "text", "label": "Carmen Acevedo", "bounds": [480, 510, 660, 545]},
                {"ref": "e4", "role": "text", "label": "Vivo en Kissimmee FL, cuanto cuestan?", "bounds": [480, 560, 860, 610]},
                {"ref": "e5", "role": "input", "label": "Reply in Messenger...", "bounds": [470, 1760, 960, 1840]},
            ],
        }
        active = block3_closer.parse_active_thread(snap, "Sofía Bienestar")
        self.assertEqual(active["buyer_messages"], ["Vivo en Kissimmee FL, cuanto cuestan?"])

    def test_04_static_ui_fixes_and_funnel_containers_present(self) -> None:
        """Verifies Phase 1 UI bug fixes (Skipped tab whitelist, hourly cap reading, funnel containers)."""
        app_js = (NODE_CONTROL_DIR / "static" / "app.js").read_text(encoding="utf-8")
        idx_html = (NODE_CONTROL_DIR / "static" / "index.html").read_text(encoding="utf-8")
        srv_py = (NODE_CONTROL_DIR / "server.py").read_text(encoding="utf-8")

        self.assertIn("['waiting', 'replied', 'skipped', 'effort', 'locked']", app_js)
        self.assertIn("`${r.hr_count} / ${r.max_hr} this hr`", app_js)
        self.assertIn("api('POST', 'api/v1/block3/stage'", app_js)
        self.assertIn('id="b3-top-funnel"', idx_html)
        self.assertLess(idx_html.index('id="b3-top-funnel"'), idx_html.index('id="inbox-unified-panel"'))
        # Verify pkill self-kill regex bracket fix in server.py
        self.assertIn("pkill -f '[p]ocket_station_bridge.mjs'", srv_py)
        self.assertIn('if path == "/api/v1/block3/funnel":', srv_py)
        self.assertIn('if path == "/api/v1/block3/stage":', srv_py)


if __name__ == "__main__":
    unittest.main()
