"""Layer 3 — Recorded Official Meta & ManyChat Webhook HTTP Replay E2E Tests (0% Ban Risk).

Spins up an ephemeral local ThreadingHTTPServer using the REAL `server.NodeControlHandler`
and replays captured Official Meta Graph API & ManyChat JSON webhooks end-to-end with
real HMAC-SHA256 / shared-secret auth and isolated temp SQLite storage.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block16_official_api  # noqa: E402
import engagement_ledger  # noqa: E402
import server  # noqa: E402

WEBHOOK_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "webhooks" / "meta_graph_comment_webhook.json"


class TestPhase2WebhookReplayE2E(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "e2e_ledger.db"
        self.state_file = self.tmp_path / "e2e_phase2.json"
        self.sec_file = self.tmp_path / "e2e_sec.txt"
        self.tok_file = self.tmp_path / "e2e_tok.txt"

        block16_official_api.reset_runtime_windows()
        self.orig_sec = block16_official_api.WEBHOOK_SECRET_FILE
        self.orig_tok = block16_official_api.META_VERIFY_TOKEN_FILE
        self.orig_state = block16_official_api.PHASE2_STATE_FILE
        block16_official_api.WEBHOOK_SECRET_FILE = self.sec_file
        block16_official_api.META_VERIFY_TOKEN_FILE = self.tok_file
        block16_official_api.PHASE2_STATE_FILE = self.state_file

        block16_official_api.ensure_webhook_credentials()
        self.secret = self.sec_file.read_text(encoding="utf-8").strip()
        self.verify_tok = self.tok_file.read_text(encoding="utf-8").strip()

        orig_init = engagement_ledger.init_ledger_db
        self._db_patch = mock.patch.object(
            engagement_ledger, "init_ledger_db", side_effect=lambda *a, **kw: orig_init(self.db_path)
        )
        self._db_patch.start()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._db_patch.stop()
        block16_official_api.WEBHOOK_SECRET_FILE = self.orig_sec
        block16_official_api.META_VERIFY_TOKEN_FILE = self.orig_tok
        block16_official_api.PHASE2_STATE_FILE = self.orig_state
        block16_official_api.reset_runtime_windows()
        self.tmp.cleanup()

    def _http(self, method: str, path: str, raw_body: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, str]:
        req = urllib.request.Request(self.base + path, data=raw_body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="replace")

    def test_01_meta_get_challenge_and_hmac_batch_replay_e2e(self) -> None:
        # 1. GET challenge valid -> 200 plain text; invalid -> 403
        st_ok, txt_ok = self._http("GET", f"/api/v1/webhooks/meta?hub.mode=subscribe&hub.verify_token={self.verify_tok}&hub.challenge=CHAL_LIVE_77")
        self.assertEqual(st_ok, 200)
        self.assertEqual(txt_ok, "CHAL_LIVE_77")

        st_bad, _ = self._http("GET", "/api/v1/webhooks/meta?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=CHAL_LIVE_77")
        self.assertEqual(st_bad, 403)

        # 2. POST real Meta Graph API fixture with valid X-Hub-Signature-256
        raw = WEBHOOK_FIXTURE.read_bytes()
        sig = "sha256=" + hmac.new(self.secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()

        # Tampered HMAC MUST fail with 401
        st_401, _ = self._http("POST", "/api/v1/webhooks/meta", raw, {"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=deadbeef"})
        self.assertEqual(st_401, 401)

        # Valid HMAC replays all 4 real comments end-to-end
        st_200, body_200 = self._http("POST", "/api/v1/webhooks/meta", raw, {"Content-Type": "application/json", "X-Hub-Signature-256": sig})
        self.assertEqual(st_200, 200, body_200)
        data = json.loads(body_200)
        self.assertEqual(data["processed"], 4)
        actions = [r["action"] for r in data["results"]]
        self.assertEqual(actions, ["send_dual_handshake", "send_dual_handshake", "skip_intent", "hold_p0"])

        # Replaying the exact same Meta webhook batch a second time blocks duplicates (`P(dup)=0%`)!
        st_rep, body_rep = self._http("POST", "/api/v1/webhooks/meta", raw, {"Content-Type": "application/json", "X-Hub-Signature-256": sig})
        self.assertEqual(st_rep, 200)
        rep_actions = [r["action"] for r in json.loads(body_rep)["results"]]
        self.assertEqual(rep_actions, ["skip_duplicate", "skip_duplicate", "skip_intent", "hold_p0"])

    def test_02_manychat_http_two_way_handshake_e2e(self) -> None:
        hdrs = {"Content-Type": "application/json", "X-Webhook-Secret": self.secret}
        p1 = json.dumps({"page_key": "sofia", "author": "Juan Lopez", "comment_text": "Price", "post_title": "Reel 67K"}).encode("utf-8")
        st1, b1 = self._http("POST", "/api/v1/webhooks/manychat/comment", p1, hdrs)
        self.assertEqual(st1, 200, b1)
        d1 = json.loads(b1)
        self.assertEqual(d1["action"], "send_dual_handshake")
        self.assertNotIn("linktw.in", d1["c2dm_handshake_reply"].lower())

        p2 = json.dumps({"page_key": "sofia", "author": "Juan Lopez", "reply_text": "Yes send me the link!"}).encode("utf-8")
        st2, b2 = self._http("POST", "/api/v1/webhooks/manychat/dm_reply", p2, hdrs)
        self.assertEqual(st2, 200, b2)
        d2 = json.loads(b2)
        self.assertEqual(d2["action"], "send_dm2_us_link")
        self.assertTrue(d2["link_included"])
        self.assertIn("linktw.in", d2["dm_reply"].lower())


if __name__ == "__main__":
    unittest.main()
