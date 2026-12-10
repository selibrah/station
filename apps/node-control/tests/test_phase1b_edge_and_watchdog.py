#!/usr/bin/env python3
"""Phase 1B Solid Contract, Security & Fault-Injection Tests.

Covers previously ZERO_TESTS edge modules + Phase 1B hardening:
  - block5_links.py (7-slug parity incl. sofia_ig, infer_page_key, phantom-click guard, Spanish /-/es/dp/ URL)
  - scripts/webhook_edge_proxy.py (zero dashboard exposure, secret forwarding, 401 counter)
  - server.py + qa_alerts.py (/health alias, silent 401 burst, >2h US silence, Lens disconnect, sandbox freeze)
  - peer_http.py, phone_onboard.py, start_pc.py, scripts/post_deploy_canary.py
  - scripts/check_fleet_parity.py, scripts/tier0_fleet_watchdog.py, scripts/opsec_airgap_audit.py
"""
from __future__ import annotations

import datetime
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = APP_DIR / "scripts"
for p in (str(APP_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import block5_links  # noqa: E402
import check_fleet_parity  # noqa: E402
import opsec_airgap_audit  # noqa: E402
import peer_http  # noqa: E402
import phone_onboard  # noqa: E402
import post_deploy_canary  # noqa: E402
import qa_alerts  # noqa: E402
import server  # noqa: E402
import start_pc  # noqa: E402
import tier0_fleet_watchdog  # noqa: E402
import webhook_edge_proxy  # noqa: E402


class TestPhase1BBlock5LinksAndOPSEC(unittest.TestCase):
    def test_01_all_7_canonical_slugs_and_infer_page_key(self) -> None:
        expected = {
            "sofia": "lpsneg",
            "sofia_ig": "bqwnqy",
            "carlos": "slgfhg",
            "lupita": "zrpgtq",
            "elena": "npgjdi",
            "hector": "cmgowu",
            "marisol": "eluxqf",
        }
        for pk, slug in expected.items():
            self.assertEqual(block5_links.CANONICAL_PAGE_BIO_SLUGS.get(pk), slug)
            self.assertIn(slug, block5_links.CANONICAL_PAGE_BIO_URLS.get(pk, ""))
            self.assertEqual(block5_links.infer_page_key("", f"https://linktwin.co/{slug}"), pk)

    def test_02_phantom_click_guard_blocks_live_linktwin_get(self) -> None:
        with mock.patch("urllib.request.urlopen") as m_open:
            res = block5_links.verify_shortlink_health("https://linktw.in/lpsneg")
            res_co = block5_links.verify_shortlink_health("https://linktwin.co/bqwnqy")
        self.assertEqual(m_open.call_count, 0, "NEVER fire live HTTP GET against production LinkTw.in URLs!")
        self.assertFalse(res["ok"])
        self.assertEqual(res["method"], "blocked_phantom_click_guard")
        self.assertEqual(res_co["method"], "blocked_phantom_click_guard")

    def test_03_verify_shortlink_via_api_accepts_spanish_amazon_storefront(self) -> None:
        slug_urls = {
            "bqwnqy": {
                "shorturl": "https://linktwin.co/bqwnqy",
                "longurl": "https://www.amazon.com/-/es/dp/B0GSP9ZCBF?maas=maas_adg_1&aa_creativeid=lens_l_ncbdnyxcpr",
                "clicks": 0,
            }
        }
        res = block5_links.verify_shortlink_via_api(
            "https://linktwin.co/bqwnqy", slug_urls, expected_creative_id="lens_l_ncbdnyxcpr"
        )
        self.assertIsNotNone(res)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["has_amazon_target"])

    def test_04_opsec_airgap_blocks_phone2_on_mac_and_phone1(self) -> None:
        for pk in ("elena", "hector", "marisol"):
            ok_mac, msg_mac = opsec_airgap_audit.assert_account_allowed_on_host(pk, host_zone="mac")
            ok_p1, _ = opsec_airgap_audit.assert_account_allowed_on_host(pk, host_zone="phone1")
            ok_p2, _ = opsec_airgap_audit.assert_account_allowed_on_host(pk, host_zone="phone2")
            self.assertFalse(ok_mac)
            self.assertIn("OPSEC_VIOLATION", msg_mac)
            self.assertFalse(ok_p1)
            self.assertTrue(ok_p2)

        rep_clean = opsec_airgap_audit.audit_airgap_invariants(
            phase2_allowed_pages=["sofia", "sofia_ig"],
            mac_browser_pages=["sofia", "carlos"],
        )
        self.assertTrue(rep_clean["ok"], rep_clean)

        rep_bad = opsec_airgap_audit.audit_airgap_invariants(
            phase2_allowed_pages=["sofia", "elena"],
            mac_browser_pages=["marisol"],
        )
        self.assertFalse(rep_bad["ok"])
        self.assertEqual(len(rep_bad["violations"]), 2)


class TestPhase1BWebhookProxyAndWatchdog(unittest.TestCase):
    def test_05_webhook_edge_proxy_security_and_401_telemetry(self) -> None:
        received: list[tuple[str, str, bytes]] = []

        class FakeUpstream(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                pass

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length") or "0")
                body = self.rfile.read(n)
                sec = self.headers.get("X-Webhook-Secret") or ""
                received.append((self.path, sec, body))
                if sec != "super-secret-64":
                    out = b'{"ok":false,"error":"Missing X-Webhook-Secret"}'
                    self.send_response(401)
                else:
                    out = b'{"ok":true,"action":"send_dm2"}'
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        up = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
        up_port = up.server_address[1]
        up_thr = threading.Thread(target=up.serve_forever, daemon=True)
        up_thr.start()

        webhook_edge_proxy.reset_proxy_stats()
        edge = ThreadingHTTPServer(("127.0.0.1", 0), webhook_edge_proxy.WebhookEdgeHandler)
        edge_port = edge.server_address[1]
        edge_thr = threading.Thread(target=edge.serve_forever, daemon=True)
        edge_thr.start()

        try:
            with mock.patch.object(webhook_edge_proxy, "UPSTREAM_BASE", f"http://127.0.0.1:{up_port}"):
                # 1. Dashboard routes MUST return 404 (zero exposure!)
                for blocked in ("/api/v1/auth", "/reels", "/api/v1/pages", "/health"):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{edge_port}{blocked}", timeout=5):
                            self.fail(f"Expected 404 for {blocked}")
                    except urllib.error.HTTPError as e:
                        self.assertEqual(e.code, 404)
                        e.close()

                # 2. Missing secret -> upstream 401 counted cleanly
                req401 = urllib.request.Request(
                    f"http://127.0.0.1:{edge_port}/api/v1/webhooks/manychat/dm_reply",
                    data=b'{"author":"Alejandra"}',
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req401, timeout=5):
                        self.fail("Expected 401")
                except urllib.error.HTTPError as e:
                    self.assertEqual(e.code, 401)
                    e.close()

                # 3. Valid secret -> 200 forwarded verbatim
                req200 = urllib.request.Request(
                    f"http://127.0.0.1:{edge_port}/api/v1/webhooks/manychat/dm_reply",
                    data=b'{"author":"Roberto"}',
                    headers={"Content-Type": "application/json", "X-Webhook-Secret": "super-secret-64"},
                    method="POST",
                )
                with urllib.request.urlopen(req200, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    body = json.loads(resp.read().decode())
                    self.assertEqual(body["action"], "send_dm2")

                # 4. /webhook-health exposes 401 + ok telemetry
                with urllib.request.urlopen(f"http://127.0.0.1:{edge_port}/webhook-health", timeout=5) as hresp:
                    hdata = json.loads(hresp.read().decode())
                    self.assertTrue(hdata["ok"])
                    self.assertEqual(hdata["upstream_401_count"], 1)
                    self.assertEqual(hdata["forwarded_ok"], 1)
        finally:
            edge.shutdown()
            edge.server_close()
            up.shutdown()
            up.server_close()

    def test_06_silent_failure_alerts_401_silence_lens_and_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sf = Path(td) / "alerts_state.json"
            lf = Path(td) / "alerts_log.jsonl"
            # 14:00 EST (19:00 UTC) = US prime hours
            prime_ts = datetime.datetime(2026, 12, 9, 19, 0, tzinfo=datetime.timezone.utc).timestamp()

            emitted = qa_alerts.evaluate_silent_failure_alerts(
                webhook_telemetry={
                    "webhook_401_streak": 2,
                    "webhook_401_recent_15m": 2,
                    "last_401_path": "/api/v1/webhooks/manychat/dm_reply",
                    "last_401_error": "Missing X-Webhook-Secret",
                    "last_webhook_ok_ts": prime_ts - 9000.0,  # 2.5h silent!
                },
                lens_sync={"fb_connected": False, "warning": "Your Facebook login lost its connection"},
                sandbox_reports=[{"page_key": "marisol", "sandboxed": True, "reason": "3 consecutive 0-view Reels"}],
                node_label="Phone1",
                phase2_active=True,
                now_ts=prime_ts,
                state_file=sf,
                log_file=lf,
            )
            self.assertEqual(len(emitted), 4)
            self.assertTrue(all(x.get("dispatched") for x in emitted))
            keys = {x["alert"]["dedup_key"] for x in emitted}
            self.assertIn("webhook_401_burst:Phone1", keys)
            self.assertIn("webhook_silence:Phone1", keys)
            self.assertIn("lens_fb_disconnected:Phone1", keys)
            self.assertIn("account_sandbox:marisol", keys)

    def test_07_server_webhook_401_triggers_p0_alert_and_telemetry_resets_on_ok(self) -> None:
        server.reset_webhook_telemetry()
        with mock.patch.object(server.qa_alerts, "emit_alert") as m_emit:
            snap1 = server.record_webhook_auth_failure(
                "/api/v1/webhooks/manychat/dm_reply", 401, "Missing X-Webhook-Secret", now_ts=1000.0
            )
            self.assertEqual(snap1["webhook_401_streak"], 1)
            self.assertEqual(m_emit.call_count, 1)
            self.assertEqual(m_emit.call_args.kwargs["tier"], "P0")

            snap_ok = server.record_webhook_success("/api/v1/webhooks/manychat/dm_reply", now_ts=1010.0)
            self.assertEqual(snap_ok["webhook_401_streak"], 0)
            self.assertEqual(snap_ok["webhook_ok_count"], 1)

    def test_08_previously_untested_edge_modules_contracts(self) -> None:
        # peer_http: Tailscale CGNAT detection (100.64.0.0/10)
        self.assertTrue(peer_http._is_tailscale_ip("100.100.42.10"))
        self.assertTrue(peer_http._is_tailscale_ip("100.127.255.254"))
        self.assertFalse(peer_http._is_tailscale_ip("192.168.1.50"))
        self.assertFalse(peer_http._is_tailscale_ip("127.0.0.1"))

        # phone_onboard: token lifecycle & constant-time verification
        with tempfile.TemporaryDirectory() as td:
            tf = Path(td) / "onboard_token.txt"
            with mock.patch.object(phone_onboard, "TOKEN_FILE", tf):
                tok = phone_onboard.ensure_onboard_token()
                self.assertGreaterEqual(len(tok), 24)
                self.assertTrue(phone_onboard.verify_onboard_token(tok))
                self.assertFalse(phone_onboard.verify_onboard_token("wrong-token"))
                html = phone_onboard.render_onboard_html("https://example.ts.net", tok)
                self.assertIn(tok, html)

        # start_pc: .env parser
        with tempfile.TemporaryDirectory() as td:
            ef = Path(td) / ".env"
            ef.write_text('# comment\nFOO_TEST_BAR="hello_world"\nEMPTY=\n', encoding="utf-8")
            with mock.patch.dict("os.environ", {}, clear=False):
                start_pc._load_env_file(ef)
                import os
                self.assertEqual(os.environ.get("FOO_TEST_BAR"), "hello_world")

        # check_fleet_parity: hash diffing & canonical slug check
        d = check_fleet_parity.diff_hash_maps({"a.py": "111", "b.py": "222"}, {"a.py": "111", "b.py": "999"}, "p1")
        self.assertEqual(d["same_count"], 1)
        self.assertEqual(d["drift_count"], 1)
        self.assertEqual(d["drift"][0]["file"], "b.py")
        self.assertTrue(check_fleet_parity.check_local_canonical_slugs()["ok"])

        # tier0_fleet_watchdog: snapshot evaluator detects silent 401 & Lens disconnect
        ev = tier0_fleet_watchdog.evaluate_node_snapshot(
            "phone1",
            {
                "ok": True,
                "status": "degraded",
                "lens_connected": False,
                "webhook_401_streak": 3,
                "hw_gates": {"degraded_reasons": []},
            },
            phase2_active=True,
            emit_to_qa=False,
        )
        self.assertFalse(ev["ok"])
        self.assertIn("webhook_401_streak=3", ev["issues"])
        self.assertIn("amazon_lens_fb_disconnected", ev["issues"])

        # post_deploy_canary: module contract check
        self.assertTrue(callable(post_deploy_canary._public_get_json))
        self.assertTrue(callable(post_deploy_canary._node_local_get_json))


if __name__ == "__main__":
    unittest.main()
