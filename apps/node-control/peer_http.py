#!/usr/bin/env python3
"""
peer_http.py — Zero-dependency stdlib HTTP helper with automatic Tailscale SOCKS5 routing.

Android Termux hosts running userspace Tailscale (`tailscaled --socks5-server=localhost:1055`)
cannot dial `100.64.0.0/10` Tailscale peer IPs via standard kernel sockets. This module
transparently tunnels `http://100.x.y.z:...` peer requests through local SOCKS5 (RFC 1928)
when available, and falls back directly to `urllib.request.urlopen` for all other URLs.
"""
from __future__ import annotations

import http.client
import ipaddress
import os
import socket
import struct
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

_TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")


def _is_tailscale_ip(host: str) -> bool:
    try:
        return ipaddress.ip_address((host or "").strip("[]")) in _TAILSCALE_NET
    except ValueError:
        return False


def _socks5_addr() -> tuple[str, int]:
    host = (os.environ.get("TAILSCALE_SOCKS5_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = int(os.environ.get("TAILSCALE_SOCKS5_PORT") or "1055")
    except ValueError:
        port = 1055
    return host, port


def _connect_socks5(dst_host: str, dst_port: int, timeout: float) -> socket.socket:
    proxy_host, proxy_port = _socks5_addr()
    sock = socket.create_connection((proxy_host, proxy_port), timeout=min(timeout, 3.0))
    sock.settimeout(timeout)
    try:
        # Greeting: SOCKS5, 1 method, NO AUTH (0x00)
        sock.sendall(b"\x05\x01\x00")
        hdr = _recv_exact(sock, 2)
        if hdr != b"\x05\x00":
            raise OSError(f"SOCKS5 auth failed: {hdr!r}")

        # CONNECT request
        try:
            ip = ipaddress.ip_address(dst_host.strip("[]"))
            if ip.version == 4:
                addr_bytes = b"\x01" + ip.packed
            else:
                addr_bytes = b"\x04" + ip.packed
        except ValueError:
            host_b = dst_host.encode("utf-8")
            addr_bytes = b"\x03" + bytes([len(host_b)]) + host_b

        sock.sendall(b"\x05\x01\x00" + addr_bytes + struct.pack("!H", dst_port))
        rep = _recv_exact(sock, 4)
        if len(rep) < 4 or rep[0] != 0x05 or rep[1] != 0x00:
            raise OSError(f"SOCKS5 connect rejected: code={rep[1] if len(rep) > 1 else -1}")
        atyp = rep[3]
        if atyp == 1:
            _recv_exact(sock, 4 + 2)
        elif atyp == 3:
            ln = _recv_exact(sock, 1)[0]
            _recv_exact(sock, ln + 2)
        elif atyp == 4:
            _recv_exact(sock, 16 + 2)
        return sock
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        raise


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise OSError("Unexpected EOF on SOCKS5 socket")
        buf.extend(chunk)
    return bytes(buf)


class _SocksHTTPConnection(http.client.HTTPConnection):
    def connect(self) -> None:
        self.sock = _connect_socks5(self.host, self.port, float(self.timeout or 8.0))


class _SocksResponseWrapper:
    def __init__(self, conn: _SocksHTTPConnection, resp: http.client.HTTPResponse) -> None:
        self._conn = conn
        self._resp = resp
        self.status = resp.status
        self.headers = resp.headers

    def getcode(self) -> int:
        return self._resp.status

    def read(self, amt: int | None = None) -> bytes:
        return self._resp.read() if amt is None else self._resp.read(amt)

    def close(self) -> None:
        try:
            self._resp.close()
        finally:
            try:
                self._conn.close()
            except Exception:
                pass

    def __enter__(self) -> "_SocksResponseWrapper":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def urlopen(req_or_url: str | urllib.request.Request, timeout: float = 8.0) -> Any:
    """Drop-in replacement for urllib.request.urlopen with automatic Tailscale SOCKS5 support."""
    if isinstance(req_or_url, urllib.request.Request):
        url = req_or_url.full_url
        method = req_or_url.get_method()
        headers = dict(req_or_url.header_items())
        body = req_or_url.data
    else:
        url = str(req_or_url)
        method = "GET"
        headers = {}
        body = None

    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    if parsed.scheme == "http" and _is_tailscale_ip(host):
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        conn = _SocksHTTPConnection(host, port, timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            # Fall back to direct kernel socket if local SOCKS5 isn't running (e.g., kernel VPN hosts)
            return urllib.request.urlopen(req_or_url, timeout=timeout)

        if resp.status >= 400:
            err_body = resp.read(4096)
            hdrs = resp.headers
            code = resp.status
            reason = resp.reason
            resp.close()
            conn.close()
            raise urllib.error.HTTPError(url, code, reason, hdrs, fp=None) from OSError(err_body.decode("utf-8", errors="replace"))
        return _SocksResponseWrapper(conn, resp)

    return urllib.request.urlopen(req_or_url, timeout=timeout)
