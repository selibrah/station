#!/usr/bin/env python3
"""
pc_tunnel_setup.py — 4G Phone Tunnel & Quick Setup Wizard Backend (Pure Python 3 Stdlib)

Routes Desktop Brave (:9222) through a dedicated 4G Android phone's mobile data via
SOCKS5 (microsocks) or HTTP CONNECT proxy over Tailscale or USB ADB, while keeping
Desktop Chrome (:9223 -> Google Flow) on fast home Wi-Fi.

Zero external pip dependencies — implements RFC 1928 SOCKS5 & HTTP CONNECT leak checks
directly over Python's socket + ssl stdlib.
"""
from __future__ import annotations

import json
import os
import re
import socket
import ssl
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import block2_ai
import block6_factory
import block10_safety
import node_platform
import pages_registry

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
_INIT_DATA_DIR = DATA_DIR
TUNNEL_CFG_FILE = DATA_DIR / "pc_tunnel.json"
PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")

VALID_MODES = ("socks5_proxy", "http_proxy", "tailscale_exit", "direct")
VALID_TRANSPORTS = ("tailscale", "usb_adb", "wifi_lan")

DEFAULT_TUNNEL_CONFIG: dict[str, Any] = {
    "enabled": False,
    "mode": "socks5_proxy",
    "phone_transport": "tailscale",
    "proxy_host": "127.0.0.1",
    "proxy_port": 10808,
    "fail_closed": True,
    "last_check": None,
}


def _cfg_path(cfg_file: Path | None = None) -> Path:
    if cfg_file is not None:
        return cfg_file
    if DATA_DIR != _INIT_DATA_DIR and TUNNEL_CFG_FILE == _INIT_DATA_DIR / "pc_tunnel.json":
        return DATA_DIR / "pc_tunnel.json"
    return TUNNEL_CFG_FILE


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _sanitize_config(raw: dict[str, Any] | None, base: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(base or DEFAULT_TUNNEL_CONFIG)
    if not isinstance(raw, dict):
        return cfg

    if "enabled" in raw:
        cfg["enabled"] = bool(raw["enabled"])
    if "mode" in raw:
        m = str(raw["mode"] or "").strip().lower()
        if m in VALID_MODES:
            cfg["mode"] = m
    if "phone_transport" in raw:
        t = str(raw["phone_transport"] or "").strip().lower()
        if t in VALID_TRANSPORTS:
            cfg["phone_transport"] = t
    if "proxy_host" in raw:
        host = str(raw["proxy_host"] or "").strip()
        # Strip accidental scheme or port suffix if user pasted host:port
        host = re.sub(r"^(socks5|https?)://", "", host, flags=re.IGNORECASE).split("/", 1)[0]
        if ":" in host and not host.startswith("["):
            host_part, _, port_part = host.partition(":")
            host = host_part.strip()
            if port_part.isdigit() and "proxy_port" not in raw:
                cfg["proxy_port"] = max(1, min(65535, int(port_part)))
        if host:
            cfg["proxy_host"] = host[:128]
    if "proxy_port" in raw:
        try:
            cfg["proxy_port"] = max(1, min(65535, int(raw["proxy_port"])))
        except (TypeError, ValueError):
            pass
    if "fail_closed" in raw:
        cfg["fail_closed"] = bool(raw["fail_closed"])
    if "last_check" in raw:
        lc = raw["last_check"]
        cfg["last_check"] = dict(lc) if isinstance(lc, dict) else None
    return cfg


def load_tunnel_config(cfg_file: Path | None = None) -> dict[str, Any]:
    p = _cfg_path(cfg_file)
    raw = _read_json(p, None)
    if not isinstance(raw, dict):
        return dict(DEFAULT_TUNNEL_CONFIG)
    return _sanitize_config(raw, DEFAULT_TUNNEL_CONFIG)


def save_tunnel_config(updates: dict[str, Any], cfg_file: Path | None = None) -> dict[str, Any]:
    p = _cfg_path(cfg_file)
    cur = load_tunnel_config(p)
    merged = _sanitize_config(updates if isinstance(updates, dict) else {}, cur)
    merged["updated_at"] = time.time()
    _write_json(p, merged)
    return merged


def build_proxy_url(cfg: dict[str, Any]) -> str:
    """Return Brave --proxy-server URL, or '' when tunnel is disabled/direct/tailscale_exit."""
    if not cfg or not cfg.get("enabled"):
        return ""
    mode = str(cfg.get("mode") or "socks5_proxy").strip().lower()
    if mode in ("direct", "tailscale_exit"):
        return ""
    host = str(cfg.get("proxy_host") or "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = max(1, min(65535, int(cfg.get("proxy_port") or 10808)))
    except (TypeError, ValueError):
        port = 10808
    scheme = "http" if mode == "http_proxy" else "socks5"
    return f"{scheme}://{host}:{port}"


def _http_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 5.0) -> tuple[bool, int, Any]:
    data_bytes = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data_bytes is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return True, int(resp.status), json.loads(raw)
            except Exception:
                return True, int(resp.status), raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace") if e.fp else str(e)
        return False, int(e.code), raw[:300]
    except Exception as e:
        return False, 0, str(e)[:200]


def _direct_https_json(url: str, timeout: float = 5.0) -> tuple[bool, Any, str]:
    """Fetch JSON directly bypassing any system/env proxy so home IP check is never skewed."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "StationNodeControl/2.3"},
        method="GET",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return True, json.loads(raw), ""
    except Exception as e:
        return False, None, str(e)[:180]


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Unexpected EOF from proxy socket")
        buf.extend(chunk)
    return bytes(buf)


def _decode_chunked_body(raw_body: bytes) -> bytes:
    out = bytearray()
    pos = 0
    while pos < len(raw_body):
        line_end = raw_body.find(b"\r\n", pos)
        if line_end == -1:
            break
        size_str = raw_body[pos:line_end].split(b";", 1)[0].strip()
        if not size_str:
            pos = line_end + 2
            continue
        chunk_len = int(size_str, 16)
        pos = line_end + 2
        if chunk_len == 0:
            break
        out.extend(raw_body[pos:pos + chunk_len])
        pos += chunk_len + 2
    return bytes(out)


def _https_get_json_over_sock(raw_sock: socket.socket, target_host: str, path: str, timeout: float = 6.0) -> dict[str, Any]:
    ctx = ssl.create_default_context()
    tls_sock = ctx.wrap_socket(raw_sock, server_hostname=target_host)
    tls_sock.settimeout(timeout)
    try:
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {target_host}\r\n"
            f"User-Agent: StationNodeControl/2.3\r\n"
            f"Accept: application/json\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii")
        tls_sock.sendall(req)

        chunks: list[bytes] = []
        while True:
            data = tls_sock.recv(8192)
            if not data:
                break
            chunks.append(data)
        raw_resp = b"".join(chunks)
    finally:
        try:
            tls_sock.close()
        except Exception:
            pass

    head_bytes, sep, body_bytes = raw_resp.partition(b"\r\n\r\n")
    if not sep:
        raise ValueError("Malformed HTTP response through tunnel")
    head_text = head_bytes.decode("iso-8859-1", errors="replace")
    status_line = head_text.splitlines()[0] if head_text else ""
    if " 200 " not in status_line and not status_line.endswith(" 200"):
        raise RuntimeError(f"HTTP error from {target_host}: {status_line[:80]}")
    if "transfer-encoding: chunked" in head_text.lower():
        body_bytes = _decode_chunked_body(body_bytes)
    return json.loads(body_bytes.decode("utf-8", errors="replace"))


def _fetch_json_via_socks5(
    proxy_host: str,
    proxy_port: int,
    target_host: str,
    target_port: int,
    path: str,
    timeout: float = 6.0,
) -> dict[str, Any]:
    """Pure-Python RFC 1928 SOCKS5 CONNECT handshake + TLS GET."""
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        # Greeting: VER=5, NMETHODS=1, METHOD=0x00 (No Auth)
        sock.sendall(b"\x05\x01\x00")
        choice = _recv_exact(sock, 2)
        if choice[0] != 5:
            raise RuntimeError(f"Invalid SOCKS5 version byte: {choice[0]}")
        if choice[1] != 0:
            raise RuntimeError(f"SOCKS5 proxy rejected no-auth (method={choice[1]})")

        # CONNECT request with ATYP=3 (remote DNS resolution on 4G phone — zero PC DNS leak)
        host_b = target_host.encode("ascii")
        req = b"\x05\x01\x00\x03" + bytes([len(host_b)]) + host_b + struct.pack("!H", target_port)
        sock.sendall(req)

        rep_hdr = _recv_exact(sock, 4)
        if rep_hdr[0] != 5 or rep_hdr[1] != 0:
            raise RuntimeError(f"SOCKS5 CONNECT failed (rep={rep_hdr[1]})")
        atyp = rep_hdr[3]
        if atyp == 1:
            _recv_exact(sock, 6)
        elif atyp == 3:
            ln = _recv_exact(sock, 1)[0]
            _recv_exact(sock, ln + 2)
        elif atyp == 4:
            _recv_exact(sock, 18)
        else:
            raise RuntimeError(f"Unsupported SOCKS5 ATYP={atyp}")

        return _https_get_json_over_sock(sock, target_host, path, timeout=timeout)
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        raise


def _fetch_json_via_http_connect(
    proxy_host: str,
    proxy_port: int,
    target_host: str,
    target_port: int,
    path: str,
    timeout: float = 6.0,
) -> dict[str, Any]:
    """Pure-Python HTTP CONNECT tunnel + TLS GET."""
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        connect_req = (
            f"CONNECT {target_host}:{target_port} HTTP/1.1\r\n"
            f"Host: {target_host}:{target_port}\r\n\r\n"
        ).encode("ascii")
        sock.sendall(connect_req)

        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("HTTP proxy closed during CONNECT")
            buf.extend(chunk)
            if len(buf) > 16384:
                raise RuntimeError("HTTP proxy CONNECT header too large")

        status_line = buf.split(b"\r\n", 1)[0].decode("iso-8859-1", errors="replace")
        parts = status_line.split(" ", 2)
        if len(parts) < 2 or not parts[1].startswith("2"):
            raise RuntimeError(f"HTTP CONNECT rejected: {status_line[:80]}")

        return _https_get_json_over_sock(sock, target_host, path, timeout=timeout)
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        raise


def _probe_exit_via_proxy(mode: str, host: str, port: int) -> tuple[bool, dict[str, Any], str]:
    fetcher = _fetch_json_via_http_connect if mode == "http_proxy" else _fetch_json_via_socks5
    targets = (("ipinfo.io", 443, "/json"), ("api.ipify.org", 443, "/?format=json"))
    last_err = ""
    for thost, tport, tpath in targets:
        try:
            data = fetcher(host, port, thost, tport, tpath, timeout=6.0)
            if isinstance(data, dict) and data.get("ip"):
                return True, data, ""
            last_err = f"No ip field from {thost}"
        except Exception as e:
            last_err = str(e)[:180]
    return False, {}, last_err or "Tunnel probe failed"


def test_tunnel_ip(cfg_file: Path | None = None) -> dict[str, Any]:
    """Compare PC direct home IP against exit IP routed through the 4G Phone Tunnel."""
    cfg = load_tunnel_config(cfg_file)
    mode = str(cfg.get("mode") or "socks5_proxy")
    host = str(cfg.get("proxy_host") or "127.0.0.1")
    port = int(cfg.get("proxy_port") or 10808)

    home_ok, home_data, home_err = _direct_https_json("https://api.ipify.org?format=json", timeout=5.0)
    home_ip = str(home_data.get("ip") or "") if home_ok and isinstance(home_data, dict) else ""

    tunnel_ok = False
    tunnel_ip = ""
    carrier = ""
    city = ""
    tunnel_err = ""

    if mode == "direct":
        tunnel_err = "Mode is set to direct (no 4G proxy configured)"
    elif mode == "tailscale_exit":
        ok_ts, ts_data, ts_err = _direct_https_json("https://ipinfo.io/json", timeout=6.0)
        if ok_ts and isinstance(ts_data, dict) and ts_data.get("ip"):
            tunnel_ok = True
            tunnel_ip = str(ts_data.get("ip") or "")
            carrier = str(ts_data.get("org") or "")
            city = str(ts_data.get("city") or "")
        else:
            tunnel_err = ts_err or "Tailscale exit node probe failed"
    else:
        tunnel_ok, t_data, tunnel_err = _probe_exit_via_proxy(mode, host, port)
        if tunnel_ok:
            tunnel_ip = str(t_data.get("ip") or "")
            carrier = str(t_data.get("org") or "")
            city = str(t_data.get("city") or "")

    isolated = bool(tunnel_ok and tunnel_ip and (not home_ip or tunnel_ip != home_ip))
    level = "ok" if isolated else ("warn" if tunnel_ok else "fault")

    if isolated:
        badge = "4G ISOLATED"
        loc = f" ({carrier}" + (f", {city})" if city else ")") if carrier else (f" ({city})" if city else "")
        message = f"Zero-leak verified: Brave exits via {tunnel_ip}{loc} != Home IP {home_ip or 'unavailable'}"
    elif tunnel_ok:
        badge = "SAME IP LEAK"
        message = f"Leak warning: Tunnel IP {tunnel_ip} matches Home IP {home_ip}. Turn off phone Wi-Fi and keep 4G cellular ON."
    else:
        badge = "TUNNEL DOWN"
        detail = tunnel_err or home_err or "proxy unreachable"
        message = f"4G Tunnel unreachable at {host}:{port} ({detail})"

    result: dict[str, Any] = {
        "ok": True,
        "home_ip": home_ip,
        "tunnel_ip": tunnel_ip,
        "carrier": carrier,
        "city": city,
        "isolated": isolated,
        "level": level,
        "badge": badge,
        "message": message,
        "checked_at": time.time(),
    }
    save_tunnel_config({"last_check": result}, cfg_file=cfg_file)
    return result


def open_setup_browser(target: str) -> dict[str, Any]:
    """Open Business Suite (Brave) or Google Flow (Chrome) via the Station Bridge."""
    t = (target or "facebook").strip().lower()
    if t == "facebook":
        payload = {
            "action": "open_app",
            "package": "com.brave.browser",
            "url": "https://business.facebook.com/latest/home",
        }
    elif t == "flow":
        payload = {
            "action": "open_app",
            "package": "com.android.chrome",
            "url": "https://flow.google.com/",
        }
    else:
        return {"ok": False, "target": t, "error": f"Unknown browser target: {target}", "message": f"Unknown target '{target}'"}

    ok, code, data = _http_json("POST", f"{PHONE_STATION_URL}/act", payload, timeout=10.0)
    bridge_ok = bool(ok and isinstance(data, dict) and data.get("ok", True))
    if bridge_ok:
        msg = f"Opened {t} in {'Brave' if t == 'facebook' else 'Chrome'} via Station Bridge"
    else:
        err = data.get("error") if isinstance(data, dict) else str(data)
        msg = f"Could not open {t} (bridge HTTP {code}: {err or 'unreachable'})"
    return {
        "ok": bridge_ok,
        "target": t,
        "bridge_response": data,
        "message": msg,
    }


def _extract_snap_url(snap: dict[str, Any]) -> str:
    if not isinstance(snap, dict):
        return ""
    if snap.get("url"):
        return str(snap["url"])
    for el in snap.get("elements") or []:
        if isinstance(el, dict) and el.get("resource_id") == "url_bar":
            return str(el.get("label") or "")
    m = re.search(r'"([^"]+)"\s+#url_bar', str(snap.get("snapshot_text") or ""))
    return m.group(1) if m else ""


def _snapshot_text_blob(snap: dict[str, Any]) -> str:
    parts: list[str] = [str(snap.get("title") or ""), str(snap.get("snapshot_text") or "")]
    for el in snap.get("elements") or []:
        if isinstance(el, dict):
            lbl = str(el.get("label") or "")
            if lbl:
                parts.append(lbl)
    return " | ".join(parts).lower()


def verify_facebook_setup(page_key: str = "") -> dict[str, Any]:
    """Verify Brave is connected to Meta Business Suite and capture asset_id."""
    pk = (page_key or "").strip().lower()
    ping_ok, _, ping = _http_json("GET", f"{PHONE_STATION_URL}/ping", timeout=2.0)
    brave_ready = bool(
        ping_ok
        and isinstance(ping, dict)
        and (ping.get("brave_cdp") or ping.get("a11y_connected"))
    )

    snap_ok, _, snap = _http_json("GET", f"{PHONE_STATION_URL}/snapshot?browser=brave", timeout=8.0)
    snap_dict = snap if isinstance(snap, dict) else {}
    url = _extract_snap_url(snap_dict) if snap_ok else ""
    url_low = url.lower()

    m = re.search(r"asset_id=(\d+)", url)
    asset_id = m.group(1) if m else ""
    redacted_luhn = (not asset_id) and ("asset_id=[REDACTED_CARD]" in url)
    on_mbs = "business.facebook.com" in url_low
    is_login_gate = any(k in url_low for k in ("/login", "checkpoint", "two_step_verification"))
    logged_in = bool(snap_ok and snap_dict.get("ok", True) and on_mbs and not is_login_gate)

    page_updated = False
    if asset_id and pk:
        upd = pages_registry.update_page(pk, {"asset_id": asset_id, "enabled": True})
        page_updated = bool(upd.get("ok"))

    ok = bool(brave_ready and logged_in)
    if ok and asset_id:
        msg = f"Facebook Business Suite verified (asset_id={asset_id})" + (f" and saved to '{pk}'" if page_updated else "")
    elif ok and redacted_luhn:
        msg = "Facebook Business Suite verified (Android privacy redactor masked Luhn Page ID in URL bar)"
    elif ok:
        msg = "Facebook Business Suite open in Brave — select your Page so asset_id appears in URL"
    elif not brave_ready:
        msg = "Brave CDP / Accessibility bridge is offline — start PC Node or Brave first"
    else:
        msg = f"Brave is not logged into business.facebook.com yet (current URL: {url or 'none'})"

    return {
        "ok": ok,
        "brave_ready": brave_ready,
        "logged_in": logged_in,
        "url": url,
        "asset_id": asset_id,
        "page_updated": page_updated,
        "message": msg,
    }


def verify_flow_setup() -> dict[str, Any]:
    """Verify Chrome is logged into Google Flow and check Product Lock assets."""
    ping_ok, _, ping = _http_json("GET", f"{PHONE_STATION_URL}/ping", timeout=2.0)
    chrome_ready = bool(
        ping_ok
        and isinstance(ping, dict)
        and (ping.get("chrome_cdp") or ping.get("a11y_connected"))
    )

    snap_ok, _, snap = _http_json("GET", f"{PHONE_STATION_URL}/snapshot?browser=chrome", timeout=8.0)
    snap_dict = snap if isinstance(snap, dict) else {}
    url = _extract_snap_url(snap_dict) if snap_ok else ""
    blob = _snapshot_text_blob(snap_dict) if snap_ok else ""

    has_flow_url = "flow.google.com" in url.lower()
    has_flow_controls = any(tok in blob for tok in ("settings trigger", "add ingredients", "projects"))
    flow_logged_in = bool(snap_ok and snap_dict.get("ok", True) and has_flow_url and has_flow_controls)

    product_lock = block2_ai.inspect_product_lock()
    ok = bool(chrome_ready and flow_logged_in)

    if ok and product_lock.get("ready"):
        msg = "Google Flow is logged in on Chrome and Rootation Product Lock images are staged"
    elif ok:
        msg = "Google Flow is logged in on Chrome (stage Product Lock images in RootationRef to finish)"
    elif not chrome_ready:
        msg = "Chrome CDP / Accessibility bridge is offline — start Chrome first"
    else:
        msg = f"Chrome is not ready on flow.google.com yet (current URL: {url or 'none'})"

    return {
        "ok": ok,
        "chrome_ready": chrome_ready,
        "flow_logged_in": flow_logged_in,
        "product_lock": product_lock,
        "message": msg,
    }


def _build_phone_guides(cfg: dict[str, Any], plat: dict[str, Any]) -> list[dict[str, Any]]:
    port = int(cfg.get("proxy_port") or 10808)
    ts_ip = node_platform.detect_tailscale_ip() or "<PC_TAILSCALE_IP>"
    n1 = f"Turn OFF Wi-Fi on the 4G phone, keep 4G/5G cellular ON, then point proxy_host to Phone Tailscale IP (or 127.0.0.1 with `adb forward tcp:{port} tcp:{port}`)."
    n2 = f"Desktop Brave (:9222) is locked to {build_proxy_url(cfg) or 'direct'} with --host-resolver-rules DNS leak block; Chrome (:9223) stays on fast Wi-Fi ({plat.get('os_label', 'PC')})."
    n3 = "Access this Quick Setup Wizard & all 12 Blocks from any device on your Tailscale mesh."
    return [
        {
            "id": "phone_4g_tunnel",
            "title": "1. Dedicated 4G Phone Tunnel (Termux)",
            "command": f"bash ops/start-4g-phone-tunnel.sh {port}",
            "detail": n1,
            "notes": n1,
        },
        {
            "id": "pc_brave_lock",
            "title": "2. Launch PC Node with Brave 4G Lock",
            "command": "python3 apps/node-control/start_pc.py",
            "detail": n2,
            "notes": n2,
        },
        {
            "id": "remote_dashboard",
            "title": "3. Remote Control URL",
            "command": f"http://{ts_ip}:19840/",
            "detail": n3,
            "notes": n3,
        },
    ]


def collect_setup_status(cfg_file: Path | None = None) -> dict[str, Any]:
    """Fast non-blocking snapshot of the 4-step Quick Setup Wizard state."""
    cfg = load_tunnel_config(cfg_file)
    proxy_url = build_proxy_url(cfg)
    plat = node_platform.platform_info()
    pages = pages_registry.load_pages()
    product_lock = block2_ai.inspect_product_lock()
    toolchain = block6_factory.check_toolchain()
    safety_state = block10_safety.load_safety_state()

    ping_ok, _, ping = _http_json("GET", f"{PHONE_STATION_URL}/ping", timeout=1.5)
    ping_dict = ping if ping_ok and isinstance(ping, dict) else {}

    last_check = cfg.get("last_check") if isinstance(cfg.get("last_check"), dict) else None
    tunnel_isolated = bool(last_check and last_check.get("isolated"))
    native_phone_4g = (not plat.get("is_pc")) and (not cfg.get("enabled"))
    tunnel_passed = bool(native_phone_4g or (cfg.get("enabled") and tunnel_isolated))

    brave_up = bool(ping_ok and (ping_dict.get("brave_cdp") or ping_dict.get("a11y_connected")))
    chrome_up = bool(ping_ok and (ping_dict.get("chrome_cdp") or ping_dict.get("a11y_connected")))
    active_pages = [
        pg for pg in pages
        if pg.get("enabled") and re.fullmatch(r"\d{8,24}", str(pg.get("asset_id") or "").strip())
    ]
    fb_passed = bool(brave_up and active_pages)
    flow_passed = bool(chrome_up and product_lock.get("ready"))
    ready_passed = bool(
        tunnel_passed
        and fb_passed
        and flow_passed
        and toolchain.get("ready")
        and not safety_state.get("emergency_halted")
    )

    tun_label = "On-Phone 4G" if native_phone_4g else ("4G Isolated" if tunnel_passed else ("Needs Leak Check" if cfg.get("enabled") else "Needs Setup"))
    tun_detail = (
        "Running natively on Android phone 4G/cellular (PC split-tunnel proxy not required here)."
        if native_phone_4g
        else ((last_check or {}).get("message") or ("Enabled — press Test 4G IP & Leak Check" if cfg.get("enabled") else "Configure 4G SOCKS5/HTTP proxy & run IP Leak Check"))
    )

    steps: dict[str, dict[str, Any]] = {
        "tunnel": {
            "ok": tunnel_passed,
            "passed": tunnel_passed,
            "state": "ok" if tunnel_passed else ("warn" if cfg.get("enabled") else "pending"),
            "label": tun_label,
            "detail": tun_detail,
            "last_check": last_check,
        },
        "facebook": {
            "ok": fb_passed,
            "passed": fb_passed,
            "state": "ok" if fb_passed else ("warn" if active_pages else "pending"),
            "label": "Connected" if fb_passed else "Pending",
            "detail": f"{len(active_pages)} active Page(s), Brave bridge {'online' if brave_up else 'offline'}",
            "brave_ready": brave_up,
            "active_pages": len(active_pages),
        },
        "flow": {
            "ok": flow_passed,
            "passed": flow_passed,
            "state": "ok" if flow_passed else ("warn" if (chrome_up or product_lock.get("ready")) else "pending"),
            "label": "Locked" if flow_passed else "Pending",
            "detail": f"Chrome bridge {'online' if chrome_up else 'offline'}, Product Lock {'ready' if product_lock.get('ready') else 'missing assets'}",
            "chrome_ready": chrome_up,
            "product_lock_ready": bool(product_lock.get("ready")),
        },
        "ready": {
            "ok": ready_passed,
            "passed": ready_passed,
            "state": "ok" if ready_passed else ("warn" if toolchain.get("ready") else "pending"),
            "label": "24/7 Active" if ready_passed else "Waiting",
            "detail": f"Toolchain {'ready' if toolchain.get('ready') else 'incomplete'}, emergency_halted={bool(safety_state.get('emergency_halted'))}",
            "toolchain": toolchain,
            "emergency_halted": bool(safety_state.get("emergency_halted")),
        },
    }
    steps_passed = sum(1 for s in steps.values() if s["passed"])

    return {
        "ok": True,
        "platform": plat,
        "tunnel": cfg,
        "proxy_url": proxy_url,
        "steps": steps,
        "steps_passed": steps_passed,
        "steps_total": 4,
        "phone_guides": _build_phone_guides(cfg, plat),
        "pages": pages,
    }
