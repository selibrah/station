#!/usr/bin/env python3
"""
pc_station_bridge.py — Zero-Dependency PC CDP Adapter (Exposes Phone Station :19827 Contract)

Allows ALL 12 blocks of Station Node Control to run unmodified on Windows 10/11, macOS,
or Linux by driving real Desktop Brave (:9222) and real Desktop Chrome (:9223) via native
Chrome DevTools Protocol (CDP) using pure Python 3 stdlib (zero pip packages needed!).

Endpoints (100% API-compatible with Android Phone Station v0.5.6 on :19827):
  - GET  /ping                   -> bridge & browser readiness status
  - GET  /snapshot               -> normalized DOM/Accessibility snapshot + url_bar
  - POST /act                    -> open_app | tap | type | swipe | upload_file
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import socket
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BRIDGE_HOST = os.environ.get("PC_STATION_HOST", "127.0.0.1")
BRIDGE_PORT = int(os.environ.get("PC_STATION_PORT", "19827"))
BRAVE_CDP_PORT = int(os.environ.get("PC_BRAVE_CDP_PORT", "9222"))
CHROME_CDP_PORT = int(os.environ.get("PC_CHROME_CDP_PORT", "9223"))

BRAVE_PKG = "com.brave.browser"
CHROME_PKG = "com.android.chrome"

_BRIDGE_LOCK = threading.Lock()
_ACTIVE_BROWSER = "brave"  # "brave" | "chrome"
_START_TS = time.time()


class _SimpleWS:
    """Minimal RFC 6455 client WebSocket over stdlib TCP socket (localhost CDP only)."""

    def __init__(self, ws_url: str, timeout: float = 12.0) -> None:
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query

        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)

        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP WebSocket handshake closed")
            buf += chunk
        header = buf.split(b"\r\n\r\n", 1)[0].decode("latin1")
        if "101" not in header.splitlines()[0]:
            raise RuntimeError(f"CDP WebSocket handshake failed: {header.splitlines()[0]}")
        self._extra = buf.split(b"\r\n\r\n", 1)[1]
        self._msg_id = 0

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        if self._extra:
            take = min(n, len(self._extra))
            out.extend(self._extra[:take])
            self._extra = self._extra[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise RuntimeError("CDP WebSocket closed while reading")
            out.extend(chunk)
        return bytes(out)

    def send_text(self, text: str) -> None:
        data = text.encode("utf-8")
        mask = secrets.token_bytes(4)
        header = bytearray([0x81])  # FIN + text
        length = len(data)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def recv_text(self) -> str:
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x08:  # close
                raise RuntimeError("CDP WebSocket closed by peer")
            if opcode == 0x09:  # ping -> pong
                self.sock.sendall(bytes([0x8A, 0x80]) + secrets.token_bytes(4))
                continue
            if opcode in (0x01, 0x02):
                return payload.decode("utf-8", errors="replace")

    def cdp(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._msg_id += 1
        cid = self._msg_id
        self.send_text(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            raw = self.recv_text()
            msg = json.loads(raw)
            if msg.get("id") == cid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} error: {msg['error']}")
                return msg.get("result") or {}

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


def _cdp_port_for(browser: str) -> int:
    return CHROME_CDP_PORT if browser == "chrome" else BRAVE_CDP_PORT


def _pkg_for(browser: str) -> str:
    return CHROME_PKG if browser == "chrome" else BRAVE_PKG


def _browser_from_pkg(pkg: str) -> str:
    low = (pkg or "").lower()
    if "chrome" in low and "brave" not in low:
        return "chrome"
    return "brave"


def _list_targets(port: int) -> list[dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return [t for t in data if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    except Exception:
        return []


def _pick_target(browser: str, prefer_url: str = "") -> dict[str, Any] | None:
    targets = _list_targets(_cdp_port_for(browser))
    if not targets:
        return None
    if prefer_url:
        host = urllib.parse.urlparse(prefer_url).netloc.lower()
        for t in targets:
            if host and host in (t.get("url") or "").lower():
                return t
    # Prefer non-devtools / non-extension pages
    for t in targets:
        u = (t.get("url") or "").lower()
        if u.startswith("http://") or u.startswith("https://"):
            return t
    return targets[0]


# Normalized DOM walker injected via CDP Runtime.evaluate -> produces Phone Station-compatible snapshot
_DOM_SNAPSHOT_JS = r"""
(() => {
  const out = [];
  window.__sncRefs = {};
  let idx = 0;
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 900;

  function visible(el) {
    if (!el || el.nodeType !== 1) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') < 0.05) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    if (r.bottom < -20 || r.top > vh + 40 || r.right < -20 || r.left > vw + 40) return false;
    return true;
  }

  function clean(s) {
    return String(s || '').replace(/\s+/g, ' ').trim().slice(0, 220);
  }

  const seen = new Set();
  const sel = 'button, a, input, textarea, [role="button"], [role="textbox"], [role="menuitem"], [role="option"], [role="tab"], [contenteditable="true"], h1, h2, h3, p, span, div';
  const nodes = document.querySelectorAll(sel);

  for (const el of nodes) {
    if (idx >= 240) break;
    if (!visible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const roleAttr = (el.getAttribute('role') || '').toLowerCase();
    const isInput = tag === 'input' || tag === 'textarea' || roleAttr === 'textbox' || el.getAttribute('contenteditable') === 'true';
    const isBtn = tag === 'button' || tag === 'a' || roleAttr === 'button' || roleAttr === 'menuitem' || roleAttr === 'option' || roleAttr === 'tab';

    let role = 'text';
    if (isInput) role = 'input';
    else if (isBtn) role = 'button';
    else {
      // Only include leaf-ish text containers so we don't duplicate ancestor wrapper blocks
      if (el.children.length > 0) continue;
    }

    let label = clean(
      el.getAttribute('aria-label')
      || el.getAttribute('placeholder')
      || el.getAttribute('title')
      || (isInput ? (el.value || el.innerText || '') : (el.innerText || el.textContent || ''))
    );
    if (!label && !isInput) continue;

    const r = el.getBoundingClientRect();
    const b = [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)];
    const sig = `${role}|${label.slice(0, 60)}|${Math.round(b[0]/8)}|${Math.round(b[1]/8)}`;
    if (seen.has(sig)) continue;
    seen.add(sig);

    idx += 1;
    const ref = `e${idx}`;
    window.__sncRefs[ref] = el;
    out.push({
      ref,
      role,
      label,
      resource_id: el.id || el.getAttribute('data-testid') || '',
      bounds: b,
      center: [Math.round((b[0] + b[2]) / 2), Math.round((b[1] + b[3]) / 2)],
      clickable: isBtn || isInput,
    });
  }

  // Synthetic url_bar element at top so Block 3/4/7/8 verify_asset_id() works identically to Android Brave!
  const urlClean = location.href.replace(/^https?:\/\//, '');
  out.push({
    ref: `e${idx + 1}`,
    role: 'input',
    label: urlClean,
    resource_id: 'url_bar',
    bounds: [0, 0, vw, 40],
    center: [Math.round(vw / 2), 20],
    clickable: false,
  });

  return { ok: true, url: location.href, title: document.title, elements: out };
})()
"""


def _eval_js(ws: _SimpleWS, expr: str) -> Any:
    res = ws.cdp("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
    if "exceptionDetails" in res:
        raise RuntimeError(f"JS eval error: {res['exceptionDetails']}")
    return (res.get("result") or {}).get("value")


def do_snapshot(browser: str | None = None) -> dict[str, Any]:
    b = browser or _ACTIVE_BROWSER
    target = _pick_target(b)
    if not target:
        return {"ok": False, "error": f"No live CDP tab for {b} on port {_cdp_port_for(b)}", "elements": []}
    ws = _SimpleWS(target["webSocketDebuggerUrl"], timeout=10.0)
    try:
        val = _eval_js(ws, _DOM_SNAPSHOT_JS)
        if not isinstance(val, dict):
            return {"ok": False, "error": "Snapshot returned empty result", "elements": []}
        val["package"] = _pkg_for(b)
        val["browser"] = b
        return val
    finally:
        ws.close()


def do_act(payload: dict[str, Any]) -> dict[str, Any]:
    global _ACTIVE_BROWSER
    action = str(payload.get("action") or "").strip().lower()
    pkg = str(payload.get("package") or "")
    browser = _browser_from_pkg(pkg) if pkg else _ACTIVE_BROWSER

    if action == "open_app":
        _ACTIVE_BROWSER = browser
        url = str(payload.get("url") or "").strip()
        target = _pick_target(browser, prefer_url=url)
        if not target:
            return {"ok": False, "error": f"Desktop {browser} not reachable on CDP :{_cdp_port_for(browser)}"}
        ws = _SimpleWS(target["webSocketDebuggerUrl"], timeout=12.0)
        try:
            ws.cdp("Page.bringToFront")
            if url:
                ws.cdp("Page.navigate", {"url": url})
            return {"ok": True, "browser": browser, "package": _pkg_for(browser), "url": url or target.get("url")}
        finally:
            ws.close()

    target = _pick_target(browser)
    if not target:
        return {"ok": False, "error": f"Desktop {browser} not reachable on CDP :{_cdp_port_for(browser)}"}

    ws = _SimpleWS(target["webSocketDebuggerUrl"], timeout=15.0)
    try:
        if action == "tap":
            ref = str(payload.get("target") or "").lstrip("@")
            rect = _eval_js(
                ws,
                f"""(() => {{
                  const el = (window.__sncRefs || {{}})[{json.dumps(ref)}];
                  if (!el) return null;
                  el.scrollIntoView({{block: 'center', inline: 'center'}});
                  const r = el.getBoundingClientRect();
                  return {{x: r.left + r.width/2, y: r.top + r.height/2}};
                }})()""",
            )
            if not rect:
                return {"ok": False, "error": f"Target @{ref} not found in current DOM snapshot"}
            x, y = float(rect["x"]), float(rect["y"])
            ws.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
            ws.cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
            ws.cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
            return {"ok": True, "action": "tap", "target": "@" + ref}

        if action == "type":
            ref = str(payload.get("target") or "").lstrip("@")
            val = str(payload.get("value") or "")
            submit = bool(payload.get("submit", False))
            focused = _eval_js(
                ws,
                f"""(() => {{
                  const el = (window.__sncRefs || {{}})[{json.dumps(ref)}];
                  if (!el) return false;
                  el.scrollIntoView({{block: 'center'}});
                  el.focus();
                  el.click();
                  return true;
                }})()""",
            )
            if not focused:
                return {"ok": False, "error": f"Input @{ref} not found"}
            time.sleep(0.15)
            ws.cdp("Input.insertText", {"text": val})
            if submit:
                time.sleep(0.15)
                ws.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
                ws.cdp("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
            return {"ok": True, "action": "type", "target": "@" + ref, "chars": len(val)}

        if action == "upload_file":
            # 50ms instant CDP file upload (bypasses native OS file picker completely!)
            fpath = str(payload.get("file_path") or "").strip()
            if not fpath or not Path(fpath).is_file():
                return {"ok": False, "error": f"File does not exist on PC: {fpath}"}
            abs_path = str(Path(fpath).resolve())
            selector = str(payload.get("selector") or 'input[type="file"]')
            ws.cdp("DOM.enable")
            doc = ws.cdp("DOM.getDocument", {"depth": -1, "pierce": True})
            root_id = doc["root"]["nodeId"]
            q = ws.cdp("DOM.querySelectorAll", {"nodeId": root_id, "selector": selector})
            node_ids = q.get("nodeIds") or []
            if not node_ids:
                return {"ok": False, "error": f"No <input type='file'> found on page (selector={selector})"}
            # Prefer last matching file input (active dialog / composer)
            ws.cdp("DOM.setFileInputFiles", {"nodeId": node_ids[-1], "files": [abs_path]})
            return {"ok": True, "action": "upload_file", "file": Path(abs_path).name, "node_id": node_ids[-1]}

        if action == "swipe":
            direction = str(payload.get("direction") or "down").lower()
            dx, dy = {"down": (0, 420), "up": (0, -420), "left": (360, 0), "right": (-360, 0)}.get(direction, (0, 350))
            ws.cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": 640, "y": 450, "deltaX": dx, "deltaY": dy})
            return {"ok": True, "action": "swipe", "direction": direction}

        return {"ok": False, "error": f"Unsupported PC bridge action: {action}"}
    finally:
        ws.close()


class PCBridgeHandler(BaseHTTPRequestHandler):
    server_version = "PCStationBridge/2.3.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send(self, code: int, obj: dict[str, Any]) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/ping":
            brave_tabs = _list_targets(BRAVE_CDP_PORT)
            chrome_tabs = _list_targets(CHROME_CDP_PORT)
            self._send(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "mode": "pc-cdp",
                    "version": "2.3.0-pc-cdp",
                    "a11y_connected": bool(brave_tabs or chrome_tabs),
                    "brave_cdp": bool(brave_tabs),
                    "brave_tabs": len(brave_tabs),
                    "chrome_cdp": bool(chrome_tabs),
                    "chrome_tabs": len(chrome_tabs),
                    "foreground_pkg": _pkg_for(_ACTIVE_BROWSER),
                    "device_locked": False,
                    "screen_interactive": True,
                    "uptime_ms": int((time.time() - _START_TS) * 1000),
                },
            )
            return

        if parsed.path == "/snapshot":
            qs = urllib.parse.parse_qs(parsed.query)
            browser = (qs.get("browser") or [None])[0]
            with _BRIDGE_LOCK:
                try:
                    snap = do_snapshot(browser=browser)
                    self._send(HTTPStatus.OK, snap)
                except Exception as e:
                    self._send(HTTPStatus.OK, {"ok": False, "error": str(e)[:200], "elements": []})
            return

        self._send(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/act":
            self._send(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
        except Exception:
            self._send(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
            return
        with _BRIDGE_LOCK:
            try:
                res = do_act(body if isinstance(body, dict) else {})
                self._send(HTTPStatus.OK, res)
            except Exception as e:
                self._send(HTTPStatus.OK, {"ok": False, "error": str(e)[:220]})


def main() -> None:
    srv = ThreadingHTTPServer((BRIDGE_HOST, BRIDGE_PORT), PCBridgeHandler)
    print(
        f"[pc-station-bridge] listening on http://{BRIDGE_HOST}:{BRIDGE_PORT} "
        f"(Brave CDP :{BRAVE_CDP_PORT}, Chrome CDP :{CHROME_CDP_PORT})",
        flush=True,
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
