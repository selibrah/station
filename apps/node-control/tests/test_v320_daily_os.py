import base64
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block6_factory
import block7_publisher
import block8_insights
import block9_strategist
import block13_profiles
import engagement_ledger
import pages_registry
import server


class TestV320DailyOS(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        server.invalidate_runtime_cache()

    def tearDown(self):
        server.invalidate_runtime_cache()
        self._tmp.cleanup()

    def test_phase1_hotfixes_b7_scheduled_human_b9_audience_b6_folders_and_temp(self):
        # 1. Block 7 survives scheduled item missing 'scheduled_human'
        sf = self.data_dir / "sched.json"
        sf.write_text(json.dumps([
            {"id": "x1", "filename": "CARLOS_Test.mp4", "page_key": "carlos", "status": "scheduled", "scheduled_for": time.time() + 3600},
            {"id": "x2", "filename": "SOFIA_Fail.mp4", "page_key": "sofia", "status": "failed", "scheduled_for": time.time() - 600, "error": "timeout"},
        ]), encoding="utf-8")
        loaded = block7_publisher.load_schedule(sf)
        self.assertTrue(all("scheduled_human" in item and item["scheduled_human"] for item in loaded))

        # Retry failed & update inline & 7-day calendar
        retried = block7_publisher.retry_scheduled_reel("x2", sched_file=sf)
        self.assertTrue(retried["ok"])
        self.assertEqual(retried["item"]["status"], "scheduled")
        self.assertEqual(retried["item"]["error"], "")

        upd = block7_publisher.update_scheduled_reel("x1", caption="Dos gomitas sin azúcar con tu cena. Link en mi bio #ad", sched_file=sf)
        self.assertTrue(upd["ok"])
        self.assertIn("#ad", upd["item"]["caption"])

        cal = block7_publisher.get_calendar_7d(sched_file=sf)
        self.assertTrue(cal["ok"])
        self.assertEqual(len(cal["days"]), 7)
        self.assertIsNotNone(cal["up_next"])

        # 2. Block 9 survives sparse page missing 'audience'
        sparse_pg = {"page_key": "custom1", "page_name": "Custom Wellness", "enabled": True}
        with mock.patch.object(block9_strategist.pages_registry, "get_page", return_value=sparse_pg), \
             mock.patch.object(block9_strategist.urllib.request, "urlopen", side_effect=OSError("offline")):
            res = block9_strategist.generate_ai_growth_brief(page_key="custom1")
        self.assertIn("ok", res)

        # 3. Block 6 multi-folder media resolution & upload
        ready_d = self.root / "ready"
        arc_d = self.root / "archive"
        dl_d = self.root / "downloads"
        for d in (ready_d, arc_d, dl_d):
            d.mkdir(parents=True, exist_ok=True)
        (arc_d / "ARCHIVED_01.mp4").write_bytes(b"MP4DATA")
        (dl_d / "RAW_HOOK.mp4").write_bytes(b"MP4RAW")
        with mock.patch.object(block6_factory, "READY_DIR", ready_d), \
             mock.patch.object(block6_factory, "ARCHIVE_DIR", arc_d), \
             mock.patch.object(block6_factory, "DOWNLOADS_DIR", dl_d):
            self.assertIsNotNone(block6_factory.resolve_safe_media_path("ARCHIVED_01.mp4", "archive"))
            self.assertIsNotNone(block6_factory.resolve_safe_media_path("ARCHIVED_01.mp4", "auto"))
            self.assertIsNotNone(block6_factory.resolve_safe_media_path("RAW_HOOK.mp4", "auto"))
            self.assertIsNone(block6_factory.resolve_safe_media_path("../escape.mp4", "auto"))
            up = block6_factory.save_uploaded_video("New Upload!.mp4", b"FAKE_MP4_BYTES", target="downloads")
            self.assertTrue(up["ok"])
            self.assertTrue((dl_d / up["filename"]).exists())

        # 4. Server build_humanized_summary NEVER outputs 'None°C'
        hum = server.build_humanized_summary(
            battery={"available": True, "percentage": 100, "temperature": None, "plugged": "PLUGGED_AC", "status": "FULL"},
            ram={"total_mb": 8192, "available_mb": 4000, "used_mb": 4192, "swap_total_mb": 0, "swap_free_mb": 0},
            uptime_sec=3600.0,
            services=[],
            boot_scripts=[],
            meta={"ps_ok": True, "ps_ms": 5.0, "a11y_ok": True, "dev_locked": False, "screen_on": True, "brave_focused": True, "ts_ok": True, "fg_pkg": ""},
        )
        self.assertNotIn("None°C", json.dumps(hum))
        self.assertNotIn("null°C", json.dumps(hum))

    def test_phase2_profile_videos_deepdive_and_page_crud(self):
        pf = self.data_dir / "pages.json"
        pages = pages_registry.load_pages(pf)
        created = pages_registry.create_page({
            "page_name": "Elena Natural",
            "asset_id": "999111222",
            "bio_link": "https://linktwin.co/elena150",
            "daily_reel_cap": 2,
        }, pages_file=pf)
        self.assertTrue(created["ok"])
        pk = created["page"]["page_key"]
        self.assertEqual(created["page"]["dm_link"], "https://linktwin.co/elena150")

        updated = pages_registry.update_page_fields(pk, {"daily_reel_cap": 3, "audience": "US Hispanic women 40+"}, pages_file=pf)
        self.assertTrue(updated["ok"])
        self.assertEqual(updated["page"]["daily_reel_cap"], 3)

        # Seed engagement ledger comments matching a video title
        db_p = self.data_dir / "eng.db"
        engagement_ledger.init_ledger_db(db_p).close()
        acq = engagement_ledger.begin_send_intent(
            page_key="carlos", asset_id="1503088536215663", channel="public_comment",
            actor_name="Luis Mendez", post_title="Costco Swap Sin Azúcar",
            inbound_text="Cuanto cuesta en Amazon? Tienen azucar?", draft_text="Cero azucar! Enlace en bio", db_path=db_p
        )
        engagement_ledger.finalize_send_confirmed(item_id=acq["item_id"], attempt_id=acq["attempt_id"], outbound_text="Cero azucar! Enlace en bio", db_path=db_p)

        fake_b8 = {
            "top_reels": [
                {"page_key": "carlos", "page": "Carlos Rutina Real", "caption": "Costco Swap Sin Azúcar #ad", "published": "Dec 6", "views": 18500, "likes": 420, "comments": 31, "shares": 12, "saves": 18, "est_clicks": 22, "est_revenue_usd": 45.0},
                {"page_key": "carlos", "page": "Carlos Rutina Real", "caption": "Rutina 9 PM Cena #ad", "published": "Dec 5", "views": 6500, "likes": 110, "comments": 8, "shares": 2, "saves": 4, "est_clicks": 5, "est_revenue_usd": 0.0},
            ]
        }
        with mock.patch.object(block13_profiles.block8_insights, "collect_block8_status", return_value=fake_b8), \
             mock.patch.object(block13_profiles.block7_publisher, "load_schedule", return_value=[]), \
             mock.patch.object(engagement_ledger, "DEFAULT_DB_PATH", db_p):
            res = block13_profiles.collect_profile_videos("carlos", pages_file=pf)
        self.assertTrue(res["ok"])
        self.assertEqual(res["summary"]["total_videos"], 2)
        self.assertEqual(res["summary"]["total_views"], 25000)
        top_v = res["videos"][0]
        self.assertEqual(top_v["views"], 18500)
        self.assertGreater(top_v["views_vs_avg"], 1.4)
        self.assertGreaterEqual(top_v["comments_replied"], 1)
        self.assertEqual(top_v["comments_list"][0]["actor_name"], "Luis Mendez")

    def test_phase2_unified_inbox_search_buyer_crm_bulk_and_manual_reply(self):
        db_p = self.data_dir / "crm.db"
        engagement_ledger.init_ledger_db(db_p).close()
        a1 = engagement_ledger.begin_send_intent(
            page_key="sofia", asset_id="1538603465993151", channel="dm",
            actor_name="Carmen Acevedo", inbound_text="Hola precio en Costco?", draft_text="Hola Carmen", db_path=db_p
        )
        engagement_ledger.finalize_send_unconfirmed_locked(item_id=a1["item_id"], attempt_id=a1["attempt_id"], reason="ambiguous", db_path=db_p)

        srch = engagement_ledger.search_engagement(q="Costco", db_path=db_p)
        self.assertTrue(srch["ok"])
        self.assertEqual(len(srch["items"]), 1)
        self.assertEqual(srch["items"][0]["actor_name"], "Carmen Acevedo")
        self.assertIn("business.facebook.com", srch["items"][0]["meta_inbox_url"])

        flag = engagement_ledger.set_buyer_flag("Carmen Acevedo", "sofia", vip=True, note="Wants 2 jars", db_path=db_p)
        self.assertTrue(flag["ok"])

        tl = engagement_ledger.get_buyer_timeline("Carmen Acevedo", "sofia", db_path=db_p)
        self.assertTrue(tl["ok"])
        self.assertTrue(tl["flags"]["vip"])
        self.assertEqual(len(tl["items"]), 1)

        # Manual reply works cleanly offline
        man = engagement_ledger.record_manual_reply(a1["item_id"], "Hola Carmen, link en bio!", mark_sent=True, db_path=db_p)
        self.assertTrue(man["ok"])

        # Bulk ignore_forever works even on locked item
        a2 = engagement_ledger.begin_send_intent(
            page_key="sofia", asset_id="1538603465993151", channel="c2dm",
            actor_name="Spam Bot", inbound_text="promo", draft_text="x", db_path=db_p
        )
        engagement_ledger.finalize_send_unconfirmed_locked(item_id=a2["item_id"], attempt_id=a2["attempt_id"], reason="ambiguous", db_path=db_p)
        blk = engagement_ledger.bulk_operator_action([a2["item_id"]], "ignore_forever", db_path=db_p)
        self.assertTrue(blk["ok"])
        self.assertEqual(blk["updated"], 1)

    def test_phase3_http_routes_today_brief_alerts_export_and_version(self):
        self.assertTrue(server.APP_VERSION.startswith("3.2."))
        alerts_f = self.data_dir / "alerts_config.json"
        server.ensure_auth_config()
        cookie = f"{server.SESSION_COOKIE}={server.issue_session_token()}"

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(server, "ALERTS_FILE", alerts_f):
                # GET /api/v1/today/brief
                req = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/today/brief", headers={"Cookie": cookie})
                with urllib.request.urlopen(req, timeout=8) as r:
                    brief = json.loads(r.read().decode("utf-8"))
                self.assertTrue(brief["ok"])
                self.assertIn("money", brief)
                self.assertIn("attention_queue", brief)
                self.assertIn("up_next", brief)
                self.assertIn("pages_pulse", brief)

                # GET /api/v1/export/daily-summary?format=whatsapp & csv
                req_wa = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/export/daily-summary?format=whatsapp", headers={"Cookie": cookie})
                with urllib.request.urlopen(req_wa, timeout=5) as r:
                    wa = json.loads(r.read().decode("utf-8"))
                self.assertTrue(wa["ok"])
                self.assertIn("Station", wa["text"])

                req_csv = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/export/daily-summary?format=csv", headers={"Cookie": cookie})
                with urllib.request.urlopen(req_csv, timeout=5) as r:
                    csv_txt = r.read().decode("utf-8")
                self.assertIn("page_key", csv_txt)

                # POST /api/v1/alerts/config
                req_al = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/alerts/config",
                    data=json.dumps({"telegram_chat_id": "12345", "notify_hot_buyer": True, "notify_failed_upload": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": cookie},
                    method="POST",
                )
                with urllib.request.urlopen(req_al, timeout=5) as r:
                    al_res = json.loads(r.read().decode("utf-8"))
                self.assertTrue(al_res["ok"])
                self.assertEqual(al_res["config"]["telegram_chat_id"], "12345")

                # Offline translate returns human error (NO raw <urlopen error>)
                with mock.patch.object(server, "http_json", return_value=(False, 0, 1.0, "<urlopen error [Errno 61] Connection refused>")):
                    req_tr = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/v1/translate",
                        data=json.dumps({"text": "Hola precio", "target": "en"}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Cookie": cookie},
                        method="POST",
                    )
                    with urllib.request.urlopen(req_tr, timeout=5) as r:
                        tr = json.loads(r.read().decode("utf-8"))
                self.assertFalse(tr["ok"])
                self.assertNotIn("urlopen error", tr.get("error", "").lower())
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
