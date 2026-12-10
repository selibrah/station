#!/usr/bin/env python3
"""Strict Webhook-Only Edge Reverse Proxy for Phase 2 (ManyChat External Request + Meta Graph API).

SECURITY INVARIANT (Zero Dashboard Exposure):
  - Accepts ONLY these exact paths and returns HTTP 404 for EVERYTHING else:
      GET  /webhook-health
      GET  /api/v1/webhooks/meta
      POST /api/v1/webhooks/meta
      POST /api/v1/webhooks/manychat/comment
      POST /api/v1/webhooks/manychat/dm_reply
  - Never exposes /api/v1/auth, /reels, /api/v1/pages, or any dashboard/operator route.
  - Forwards raw body bytes & auth headers (`X-Webhook-Secret`, `X-Hub-Signature-256`, `Authorization`)
    verbatim to Phone #1 over Tailscale HTTPS (`https://jazolino-pocket.taile2f93c.ts.net/node-control`).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_PROXY_LOCK = threading.Lock()
_PROXY_STATS: dict[str, int | float] = {
    "forwarded_ok": 0,
    "upstream_401_count": 0,
    "upstream_5xx_count": 0,
    "last_401_ts": 0.0,
    "last_ok_ts": 0.0,
}


def get_proxy_stats() -> dict[str, int | float]:
    with _PROXY_LOCK:
        return dict(_PROXY_STATS)


def reset_proxy_stats() -> None:
    with _PROXY_LOCK:
        _PROXY_STATS.update({
            "forwarded_ok": 0,
            "upstream_401_count": 0,
            "upstream_5xx_count": 0,
            "last_401_ts": 0.0,
            "last_ok_ts": 0.0,
        })

LISTEN_HOST = os.environ.get("WEBHOOK_EDGE_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("WEBHOOK_EDGE_PORT", "19846"))
UPSTREAM_BASE = os.environ.get(
    "WEBHOOK_UPSTREAM_BASE",
    "https://jazolino-pocket.taile2f93c.ts.net/node-control",
).rstrip("/")

ALLOWED_GET_PATHS = frozenset({"/api/v1/webhooks/meta"})
ALLOWED_POST_PATHS = frozenset({
    "/api/v1/webhooks/meta",
    "/api/v1/webhooks/manychat/comment",
    "/api/v1/webhooks/manychat/dm_reply",
})
FORWARD_HEADERS = ("content-type", "x-webhook-secret", "x-hub-signature-256", "authorization", "accept")
MAX_BODY_BYTES = 1024 * 1024


class WebhookEdgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write(f"[webhook-edge] {self.address_string()} - {fmt % args}\n")
        sys.stderr.flush()

    def _send_bytes(self, code: int, body: bytes, content_type: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _forward(self, method: str, path: str, query: str, raw_body: bytes | None) -> None:
        url = f"{UPSTREAM_BASE}{path}" + (f"?{query}" if query else "")
        fwd_headers = {}
        for k, v in self.headers.items():
            kl = k.strip().lower()
            if kl in FORWARD_HEADERS and v:
                fwd_headers[k] = v
        if raw_body is not None and not any(k.lower() == "content-type" for k in fwd_headers):
            fwd_headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=raw_body, method=method, headers=fwd_headers)
        try:
            with urllib.request.urlopen(req, timeout=25.0) as resp:
                data = resp.read()
                ctype = resp.headers.get("Content-Type") or "application/json; charset=utf-8"
                with _PROXY_LOCK:
                    _PROXY_STATS["forwarded_ok"] = int(_PROXY_STATS["forwarded_ok"]) + 1
                    _PROXY_STATS["last_ok_ts"] = time.time()
                self._send_bytes(resp.status, data, ctype)
        except urllib.error.HTTPError as e:
            data = e.read()
            ctype = e.headers.get("Content-Type") or "application/json; charset=utf-8"
            with _PROXY_LOCK:
                if e.code == 401:
                    _PROXY_STATS["upstream_401_count"] = int(_PROXY_STATS["upstream_401_count"]) + 1
                    _PROXY_STATS["last_401_ts"] = time.time()
                elif e.code >= 500:
                    _PROXY_STATS["upstream_5xx_count"] = int(_PROXY_STATS["upstream_5xx_count"]) + 1
            self._send_bytes(e.code, data, ctype)
        except Exception as exc:
            with _PROXY_LOCK:
                _PROXY_STATS["upstream_5xx_count"] = int(_PROXY_STATS["upstream_5xx_count"]) + 1
            err = json.dumps({"ok": False, "error": f"Upstream unreachable: {str(exc)[:140]}"}).encode("utf-8")
            self._send_bytes(502, err)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/webhook-health":
            self._send_bytes(
                200,
                json.dumps({"ok": True, "edge": "phase2-webhook-only", **get_proxy_stats()}).encode("utf-8"),
            )
            return
        if parsed.path not in ALLOWED_GET_PATHS:
            self._send_bytes(404, b'{"ok":false,"error":"Not found"}')
            return
        self._forward("GET", parsed.path, parsed.query, None)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path not in ALLOWED_POST_PATHS:
            self._send_bytes(404, b'{"ok":false,"error":"Not found"}')
            return
        raw_len = int(self.headers.get("Content-Length") or "0")
        if raw_len > MAX_BODY_BYTES:
            self._send_bytes(413, b'{"ok":false,"error":"Payload too large"}')
            return
        raw_body = self.rfile.read(max(0, raw_len)) if raw_len > 0 else b"{}"
        self._forward("POST", parsed.path, parsed.query, raw_body)


def main() -> None:
    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), WebhookEdgeHandler)
    print(f"[webhook-edge] listening on http://{LISTEN_HOST}:{LISTEN_PORT} -> {UPSTREAM_BASE}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
