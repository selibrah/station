#!/usr/bin/env python3
"""
Unit & integration tests for LEGO Brick #14 (Final Polish Wave):
  1. test_01_bitter_capsules_73k_classifies_as_bitter_drops_winner_not_9pm
  2. test_02_parse_meta_content_reels_and_merge_preserves_history_and_max_views
  3. test_03_acknowledge_locked_items_clears_alert_while_blocking_double_send
  4. test_04_block10_vqa_ui_markup_and_zero_raw_html_sinks
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block10_safety  # noqa: E402
import block3_closer  # noqa: E402
import block5_links  # noqa: E402
import block8_insights  # noqa: E402
import block9_strategist  # noqa: E402
import engagement_ledger  # noqa: E402
import server  # noqa: E402


class TestBrick14FinalPolish(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.data_dir = self.tmp_dir / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        block8_insights.invalidate_block8_cache()

    def tearDown(self):
        block8_insights.invalidate_block8_cache()
        self.tmp.cleanup()

    def test_01_bitter_capsules_73k_classifies_as_bitter_drops_winner_not_9pm(self):
        caption = "¿Dejaste la berberina por cápsulas amargas o dolor de estómago? 2 gomitas cero azúcar con tu cena"
        gid, lbl = block8_insights._infer_gene_from_text(caption)
        self.assertEqual(gid, "hook::bitter_drops")
        self.assertEqual(lbl, "Cápsulas/Gotas Amargas vs Gomitas")
        # Also verify accent-folded matching on other accented genes
        self.assertEqual(block8_insights._infer_gene_from_text("Desayuno con café en la mañana")[0], "hook::morning_cafe_pair")
        self.assertEqual(block8_insights._infer_gene_from_text("Cambio después de los 45 años")[0], "hook::age_45_reset")

        # Verify live Meta content_rows feed BOTH collect_block8_status top_reels AND build_hook_revenue_attribution
        meta_f = self.data_dir / "block8_meta_cache.json"
        sync_f = self.data_dir / "last_sync.json"
        lt_f = self.data_dir / "block5_linktwin_cache.json"
        sub_f = self.data_dir / "block5_subslugs.json"
        db_f = self.data_dir / "state.db"

        meta_f.write_text(
            json.dumps({
                "ok": True,
                "views": 300000,
                "by_page": {"sofia": {"views": 300000, "hold_3s_pct": 42.0}},
                "content_rows": [
                    {
                        "page": "Sofía Bienestar",
                        "page_key": "sofia",
                        "caption": caption,
                        "published": "7 Dec",
                        "views": 73906,
                        "likes": 910,
                        "comments": 64,
                        "hold_3s_pct": 41.5,
                        "source": "meta_content_live",
                    },
                    {
                        "page": "Sofía Bienestar",
                        "page_key": "sofia",
                        "caption": "¿Sigues gastando 100 dólares en Costco? Switch 4-in-1 gomitas",
                        "published": "5 Dec",
                        "views": 201800,
                        "likes": 2400,
                        "comments": 150,
                        "hold_3s_pct": 44.0,
                        "source": "meta_content_live",
                    },
                ],
            }),
            encoding="utf-8",
        )
        sync_f.write_text(
            json.dumps({
                "lens_earnings": {
                    "sofiabienestar-es-fb-bio": {"sales_usd": 420.0, "purchases": 12},
                },
                "linktwin_clicks": {"lpsneg": 180},
                "meta_content_rows": [],
            }),
            encoding="utf-8",
        )
        lt_f.write_text(json.dumps({"ok": True, "slug_clicks": {"lpsneg": 180}}), encoding="utf-8")
        sub_f.write_text("[]", encoding="utf-8")

        with mock.patch.object(block8_insights, "DATA_DIR", self.data_dir), \
             mock.patch.object(block5_links, "DATA_DIR", self.data_dir), \
             mock.patch.object(block5_links, "SUBSLUGS_FILE", sub_f), \
             mock.patch.object(block5_links, "LINKTWIN_CACHE_FILE", lt_f), \
             mock.patch.object(block8_insights, "LAST_SYNC_FILE", sync_f), \
             mock.patch.object(block8_insights, "META_CACHE_FILE", meta_f):
            b8 = block8_insights.collect_block8_status(
                meta_cache_file=meta_f,
                sync_file=sync_f,
                db_path=db_f,
            )

        self.assertTrue(b8["ok"])
        self.assertEqual(len(b8["top_reels"]), 2)
        self.assertTrue(any(r["views"] == 73906 for r in b8["top_reels"]))
        by_id = {g["gene_id"]: g for g in b8["hook_attribution"]["genes"]}
        self.assertIn("hook::bitter_drops", by_id)
        self.assertEqual(by_id["hook::bitter_drops"]["views"], 73906)
        self.assertNotIn("hook::9pm_craving", by_id)
        self.assertIn(by_id["hook::bitter_drops"]["grade"], ("WINNER", "SCALE"))

    def test_02_parse_meta_content_reels_and_merge_preserves_history_and_max_views(self):
        snap = {
            "elements": [
                # Header nav (y < 280) must be ignored
                {"role": "text", "label": "Top content header ignored", "bounds": [40, 120, 400, 150]},
                {"role": "text", "label": "999.9K", "bounds": [500, 120, 580, 150]},
                # Row 1 (y ~ 340): explicit "Views" label followed by compact counts
                {"role": "text", "label": "Reels", "bounds": [40, 330, 100, 355]},
                {"role": "text", "label": "¿Dejaste la berberina por cápsulas amargas?", "bounds": [110, 335, 420, 365]},
                {"role": "text", "label": "7 Dec", "bounds": [110, 360, 190, 378]},
                {"role": "text", "label": "Views", "bounds": [460, 338, 510, 358]},
                {"role": "text", "label": "201.8K", "bounds": [520, 338, 585, 358]},
                {"role": "text", "label": "1.2K", "bounds": [610, 338, 660, 358]},
                {"role": "text", "label": "67", "bounds": [680, 338, 720, 358]},
                # Row 2 (y ~ 480): counts directly to the right of caption (no Views label)
                {"role": "button", "label": "Boost post", "bounds": [740, 480, 840, 510]},
                {"role": "text", "label": "Rutina nocturna con dos gomitas sin azúcar", "bounds": [110, 475, 420, 505]},
                {"role": "text", "label": "Yesterday", "bounds": [110, 500, 200, 518]},
                {"role": "text", "label": "8,940", "bounds": [520, 482, 585, 502]},
                {"role": "text", "label": "230", "bounds": [610, 482, 660, 502]},
            ]
        }
        parsed = block8_insights.parse_meta_content_reels_snapshot(
            snap,
            page_key="sofia",
            page_name="Sofía Bienestar",
        )
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["views"], 201800)
        self.assertEqual(parsed[0]["likes"], 1200)
        self.assertEqual(parsed[0]["comments"], 67)
        self.assertEqual(parsed[0]["published"], "7 Dec")
        self.assertEqual(parsed[0]["source"], "meta_content_live")

        self.assertEqual(parsed[1]["views"], 8940)
        self.assertEqual(parsed[1]["likes"], 230)
        self.assertEqual(parsed[1]["comments"], 0)
        self.assertEqual(parsed[1]["published"], "Yesterday")

        # Merge preserves historical rows, keeps max(old, new) views, and refreshes non-zero likes/comments
        base_rows = [
            {
                "page": "Sofía Bienestar",
                "page_key": "sofia",
                "caption": "¿Dejaste la berberina por cápsulas amargas?",
                "published": "7 Dec",
                "views": 250000,
                "likes": 900,
                "comments": 40,
                "hold_3s_pct": 43.2,
            },
            {
                "page": "Carlos Bienestar",
                "page_key": "carlos",
                "caption": "Historical Carlos Reel from two weeks ago",
                "published": "20 Nov",
                "views": 23300,
                "likes": 410,
                "comments": 19,
            },
        ]
        merged = block8_insights.merge_content_reel_rows(base_rows, parsed)
        self.assertEqual(len(merged), 3)
        # Sorted descending by views
        self.assertEqual([m["views"] for m in merged], [250000, 23300, 8940])
        # First row kept higher historical views (250k > 201.8k) AND refreshed non-zero likes/comments + kept hold_3s_pct
        self.assertEqual(merged[0]["likes"], 1200)
        self.assertEqual(merged[0]["comments"], 67)
        self.assertEqual(merged[0]["hold_3s_pct"], 43.2)
        # Historical Carlos row preserved
        self.assertEqual(merged[1]["page_key"], "carlos")

        # Verify sync_meta_insights_in_brave merges content_rows and never fails overview if content scrape returns empty
        cache_f = self.data_dir / "meta_cache.json"
        cache_f.write_text(json.dumps({"ok": True, "views": 1000, "content_rows": base_rows}), encoding="utf-8")
        with mock.patch.object(
            block8_insights,
            "_sync_single_page_insights",
            return_value={"ok": True, "page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": "1538603465993151", "views": 300000},
        ), mock.patch.object(
            block8_insights,
            "_sync_single_page_content_reels",
            return_value=parsed,
        ):
            agg = block8_insights.sync_meta_insights_in_brave(
                cache_file=cache_f,
                pages=[{"page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": "1538603465993151"}],
                include_content=True,
            )
        self.assertTrue(agg["ok"])
        self.assertEqual(len(agg["content_rows"]), 3)
        saved = json.loads(cache_f.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["content_rows"]), 3)

    def test_03_acknowledge_locked_items_clears_alert_while_blocking_double_send(self):
        db_p = self.data_dir / "ledger.db"
        engagement_ledger.init_ledger_db(db_p).close()

        # Create 2 unconfirmed_locked items across direct_dm and c2dm
        a_dm = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="direct_dm",
            actor_name="Lucía Mendoza",
            inbound_text="Hola precio de las gomitas?",
            draft_text="Hola Lucía",
            db_path=db_p,
        )
        self.assertTrue(a_dm["allowed"])
        engagement_ledger.finalize_send_unconfirmed_locked(
            item_id=a_dm["item_id"],
            attempt_id=a_dm["attempt_id"],
            reason="Post-tap confirm timed out",
            db_path=db_p,
        )

        a_c2dm = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="c2dm",
            actor_name="Raúl Vega",
            post_title="Gomitas Berberina",
            post_key="post:987654321",
            inbound_text="Dónde compro?",
            draft_text="Hola Raúl",
            db_path=db_p,
        )
        self.assertTrue(a_c2dm["allowed"])
        engagement_ledger.finalize_send_unconfirmed_locked(
            item_id=a_c2dm["item_id"],
            attempt_id=a_c2dm["attempt_id"],
            reason="Ambiguous C2DM dialog close",
            db_path=db_p,
        )

        ov_before = engagement_ledger.get_engagement_overview(page_key="all", channel="all", queue="locked", db_path=db_p)
        self.assertEqual(ov_before["counts"]["locked"], 2)

        # Acknowledge all unconfirmed_locked items
        ack_res = engagement_ledger.acknowledge_locked_items(db_path=db_p)
        self.assertTrue(ack_res["ok"])
        self.assertEqual(ack_res["acknowledged"], 2)
        self.assertEqual(ack_res["remaining_unconfirmed_locked"], 0)
        self.assertEqual(ack_res["status"], "reviewed_locked")

        # Overview alert drops to 0 while reviewed_locked is tracked separately
        ov_after = engagement_ledger.get_engagement_overview(page_key="all", channel="all", queue="locked", db_path=db_p)
        self.assertEqual(ov_after["counts"]["locked"], 0)
        self.assertEqual(ov_after["counts"]["reviewed_locked"], 2)
        for acc in ov_after["per_account"]:
            self.assertEqual(acc["locked_review_count"], 0)

        # CRITICAL SAFETY INVARIANT: P(duplicate send) MUST remain 0% across exact, mutated post_key, and DM thread!
        dup_dm = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="direct_dm",
            actor_name="Lucía Mendoza",
            inbound_text="Nuevo mensaje distinto",
            draft_text="Otra respuesta",
            db_path=db_p,
        )
        self.assertFalse(dup_dm["allowed"])
        self.assertIn("reviewed_locked", dup_dm["reason"])

        dup_c2dm = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="c2dm",
            actor_name="Raúl Vega",
            post_title="Shifted Meta Title",
            post_key="post:987654321",
            inbound_text="Otro texto",
            draft_text="Otra respuesta",
            db_path=db_p,
        )
        self.assertFalse(dup_c2dm["allowed"])
        self.assertIn("reviewed_locked", dup_c2dm["reason"])

        # Verify record_scan_items cannot downgrade reviewed_locked back to waiting
        engagement_ledger.record_scan_items(
            "sofia",
            "1538603465993151",
            "direct_dm",
            [{"actor_name": "Lucía Mendoza", "inbound_text": "Hola precio de las gomitas?", "needs_reply": True}],
            db_path=db_p,
        )
        blocked, _ = engagement_ledger.is_permanently_blocked("1538603465993151", "direct_dm", "Lucía Mendoza", db_path=db_p)
        self.assertTrue(blocked)

        # Verify HTTP route POST /api/v1/block10/acknowledge-locked returns HTTP 200 and block10 locked_review_count == 0
        with mock.patch.object(server, "DATA_DIR", self.data_dir), \
             mock.patch.object(server, "CONFIG_FILE", self.data_dir / "config.json"), \
             mock.patch.object(server, "EVENTS_FILE", self.data_dir / "events.jsonl"), \
             mock.patch.object(server, "AUTH_FILE", self.data_dir / "auth.json"), \
             mock.patch.object(server, "PASS_HINT_FILE", self.data_dir / "passphrase.txt"):
            server.ensure_auth_config()
            tok = server.issue_session_token()
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
            port = httpd.server_address[1]
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                fake_b10 = {"ok": True, "locked_review_count": 0, "visual_qa": {"last_audit": None, "recent_count": 0, "recent_items": []}}
                with mock.patch.object(engagement_ledger, "DEFAULT_DB_PATH", db_p), \
                     mock.patch.object(block10_safety, "collect_block10_status", return_value=fake_b10):
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/v1/block10/acknowledge-locked",
                        data=json.dumps({"note": "Verified in Meta"}).encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "Cookie": f"{server.SESSION_COOKIE}={tok}",
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        self.assertEqual(resp.status, 200)
                        body = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(body["ok"])
                self.assertEqual(body["block10"]["locked_review_count"], 0)
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_04_block10_vqa_ui_markup_and_zero_raw_html_sinks(self):
        html = (NODE_CONTROL_DIR / "static" / "index.html").read_text(encoding="utf-8")
        for el_id in (
            'id="b10-vqa-panel"',
            'id="b10-vqa-chip"',
            'id="b10-vqa-sub"',
            'id="b10-btn-vqa-capture"',
            'id="b10-btn-vqa-audit"',
            'id="b10-btn-ack-locked"',
            'id="b10-vqa-findings"',
            'id="b10-vqa-grid"',
        ):
            self.assertIn(el_id, html, msg=f"Missing {el_id} in static/index.html")

        app_js = (NODE_CONTROL_DIR / "static" / "app.js").read_text(encoding="utf-8")
        node_bin = Path("/Users/rocket/.nvm/versions/node/v22.23.4/bin/node")
        node_cmd = str(node_bin) if node_bin.is_file() else (shutil.which("node") or "")
        if node_cmd:
            proc = subprocess.run(
                [node_cmd, "--check", str(NODE_CONTROL_DIR / "static" / "app.js")],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

        m = re.search(
            r"// Automated Context Visual QA & Safe Locked-Review Control.*?function renderAlertsConfig",
            app_js,
            re.S,
        )
        self.assertIsNotNone(m)
        vqa_render_block = m.group(0)
        self.assertNotIn("innerHTML", vqa_render_block)
        self.assertNotIn("outerHTML", vqa_render_block)
        self.assertNotIn("insertAdjacentHTML", vqa_render_block)
        self.assertIn("safeAssetUrl", vqa_render_block)
        self.assertIn("safeEl", vqa_render_block)

        for ep in ("api/v1/qa/capture", "api/v1/qa/audit", "api/v1/block10/acknowledge-locked"):
            self.assertIn(ep, app_js)


if __name__ == "__main__":
    unittest.main()
