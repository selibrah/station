import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block4_comments
import block7_publisher
import block9_strategist
import block11_fleet
import engagement_ledger
import pages_registry
import server


class TestV310Fixes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._orig_env_pass = os.environ.get("NODE_CONTROL_PASS")

    def tearDown(self):
        if self._orig_env_pass is None:
            os.environ.pop("NODE_CONTROL_PASS", None)
        else:
            os.environ["NODE_CONTROL_PASS"] = self._orig_env_pass
        server.invalidate_runtime_cache()
        self._tmp.cleanup()

    def test_ensure_auth_config_preserves_hmac_secret_with_env_pass(self):
        auth_file = self.data_dir / "auth.json"
        os.environ["NODE_CONTROL_PASS"] = "rocket-v310-pass"
        with mock.patch.object(server, "DATA_DIR", self.data_dir), \
             mock.patch.object(server, "AUTH_FILE", auth_file):
            cfg1 = server.ensure_auth_config()
            tok = server.issue_session_token()
            cfg2 = server.ensure_auth_config()
            self.assertEqual(cfg1["hmac_secret"], cfg2["hmac_secret"])
            self.assertEqual(cfg1["salt"], cfg2["salt"])
            self.assertTrue(server.verify_session_token(tok))

            # Changing env pass rotates the secret intentionally
            os.environ["NODE_CONTROL_PASS"] = "different-pass-999"
            cfg3 = server.ensure_auth_config()
            self.assertNotEqual(cfg1["hmac_secret"], cfg3["hmac_secret"])
            self.assertFalse(server.verify_session_token(tok))

    def test_favicon_returns_200_svg(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.ico", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("image/svg+xml", resp.headers.get("Content-Type", ""))
                body = resp.read().decode("utf-8")
                self.assertIn("<svg", body)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_night_factory_skips_capped_sofia_to_carlos_and_lupita(self):
        pages = [
            {"page_key": "sofia", "page_name": "Sofía Bienestar", "enabled": True, "asset_id": "1", "daily_reel_cap": 4},
            {"page_key": "carlos", "page_name": "Carlos Rutina Real", "enabled": True, "asset_id": "2", "daily_reel_cap": 3},
            {"page_key": "lupita", "page_name": "Doña Lupita Sin Filtro", "enabled": True, "asset_id": "3", "daily_reel_cap": 2},
        ]
        # Sofía is at 4/4 -> must advance to Carlos
        usage_sofia_full = {
            "by_page": {
                "sofia": {"reels_24h": 4},
                "carlos": {"reels_24h": 0},
                "lupita": {"reels_24h": 0},
            }
        }
        with mock.patch.object(block9_strategist.pages_registry, "get_active_pages", return_value=pages), \
             mock.patch.object(block9_strategist, "_get_effective_page_limits", side_effect=lambda pk: {"daily_reel_cap": {"sofia": 4, "carlos": 3, "lupita": 2}[pk]}), \
             mock.patch.object(block9_strategist, "get_autopilot_today_usage", return_value=usage_sofia_full), \
             mock.patch.object(block9_strategist, "_count_page_published_24h", return_value={}), \
             mock.patch.object(block9_strategist, "_count_page_scheduled_next_24h", return_value={}):
            pg = block9_strategist._next_autopilot_page()
            self.assertEqual(pg["page_key"], "carlos")

        # Both Sofía (4/4) and Carlos (3/3) capped -> must advance to Lupita
        usage_two_full = {
            "by_page": {
                "sofia": {"reels_24h": 4},
                "carlos": {"reels_24h": 3},
                "lupita": {"reels_24h": 1},
            }
        }
        with mock.patch.object(block9_strategist.pages_registry, "get_active_pages", return_value=pages), \
             mock.patch.object(block9_strategist, "_get_effective_page_limits", side_effect=lambda pk: {"daily_reel_cap": {"sofia": 4, "carlos": 3, "lupita": 2}[pk]}), \
             mock.patch.object(block9_strategist, "get_autopilot_today_usage", return_value=usage_two_full), \
             mock.patch.object(block9_strategist, "_count_page_published_24h", return_value={}), \
             mock.patch.object(block9_strategist, "_count_page_scheduled_next_24h", return_value={}):
            pg2 = block9_strategist._next_autopilot_page()
            self.assertEqual(pg2["page_key"], "lupita")

    def test_block4_contenteditable_child_text_detection(self):
        # Android Brave Lexical editor keeps role="input" label as "Write a reply..."
        # while placing pasted text inside a child role="text" node near reply_bounds.
        snap = {
            "elements": [
                {"role": "text", "label": "Hola cuánto cuesta en Amazon?", "bounds": [480, 1200, 980, 1260]},
                {"role": "input", "label": "Write a reply...", "bounds": [480, 1400, 960, 1480]},
                {"role": "text", "label": "Hola! Te pasé el enlace por mensaje 😊", "bounds": [490, 1412, 950, 1470]},
            ]
        }
        ok = block4_comments._input_has_pasted_text(
            snap,
            "Write a reply...",
            "Hola! Te pasé el enlace por mensaje 😊",
            reply_bounds=[480, 1400, 960, 1480],
            exclude_text="Hola cuánto cuesta en Amazon?",
        )
        self.assertTrue(ok)

        # If only the placeholder exists and NO pasted child text exists, must remain False
        snap_empty = {
            "elements": [
                {"role": "text", "label": "Hola cuánto cuesta en Amazon?", "bounds": [480, 1200, 980, 1260]},
                {"role": "input", "label": "Write a reply...", "bounds": [480, 1400, 960, 1480]},
            ]
        }
        ok_empty = block4_comments._input_has_pasted_text(
            snap_empty,
            "Write a reply...",
            "Hola! Te pasé el enlace por mensaje 😊",
            reply_bounds=[480, 1400, 960, 1480],
            exclude_text="Hola cuánto cuesta en Amazon?",
        )
        self.assertFalse(ok_empty)

    def test_boot_sweep_locks_fresh_sending_rows_when_max_age_zero(self):
        db_p = self.data_dir / "ledger.db"
        conn = engagement_ledger.init_ledger_db(db_p)
        conn.close()
        acq = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="dm",
            actor_name="Carmen Test",
            inbound_text="Hola precio",
            draft_text="Hola Carmen",
            db_path=db_p,
        )
        self.assertTrue(acq["allowed"])
        swept = engagement_ledger.sweep_stale_sending_on_boot(max_age_sec=0.0, db_path=db_p)
        self.assertEqual(swept, 1)
        ov = engagement_ledger.get_engagement_overview(db_path=db_p)
        self.assertEqual(ov["counts"]["locked"], 1)

    def test_lupita_dm_link_migrates_legacy_dfmzia_but_keeps_custom(self):
        pf = self.data_dir / "pages_v310.json"
        legacy = [
            {
                "page_key": "lupita",
                "page_name": "Doña Lupita Sin Filtro",
                "asset_id": "1538148346050856",
                "bio_link": "https://linktwin.co/zrpgtq",
                "dm_link": "https://linktwin.co/dfmzia",
                "enabled": True,
            }
        ]
        pf.write_text(json.dumps(legacy), encoding="utf-8")
        loaded = pages_registry.load_pages(pf)
        lupita = next(p for p in loaded if p["page_key"] == "lupita")
        self.assertEqual(lupita["dm_link"], "https://linktwin.co/zrpgtq")

        # Custom non-legacy DM link must be preserved
        custom = [dict(legacy[0], dm_link="https://linktwin.co/custom150")]
        pf.write_text(json.dumps(custom), encoding="utf-8")
        loaded2 = pages_registry.load_pages(pf)
        lupita2 = next(p for p in loaded2 if p["page_key"] == "lupita")
        self.assertEqual(lupita2["dm_link"], "https://linktwin.co/custom150")

    def test_block7_bio_first_caption_and_block11_dynamic_version(self):
        captured = {}

        def fake_http(method, url, body=None, timeout=45.0):
            captured["prompt"] = (body or {}).get("prompt", "")
            return True, 200, 50.0, {"ok": True, "text": "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"}

        with mock.patch.object(block7_publisher, "_http_json", side_effect=fake_http):
            cap = block7_publisher.draft_reel_caption_ai(filename="SOFIA_Test.mp4", angle="Rutina nocturna", page_key="sofia")
        self.assertTrue(cap["ok"])
        self.assertIn("NEVER ask viewers to comment 'PRECIO'", captured["prompt"])
        self.assertIn("enlace azul en mi bio", captured["prompt"])
        self.assertIn("#ad", cap["caption"])

        b11 = block11_fleet.collect_block11_status()
        local_node = next(n for n in b11["nodes"] if n.get("is_local"))
        self.assertEqual(local_node["version"], server.APP_VERSION)
        self.assertEqual(server.APP_VERSION, "3.1.0-ux-sync-perfection")


if __name__ == "__main__":
    unittest.main()
