#!/usr/bin/env python3
"""
sync_amazon_lens_to_s20fe.py — Standalone Amazon Lens -> Galaxy S20 FE Auto-Sync.

Scrapes ONLY https://lens-staging.deeplytrees.com via local Mac Gemini Station
(http://127.0.0.1:19826) in an isolated, minimized ephemeral window (never touches
user tabs and NEVER accesses facebook.com), then pushes:
  - lens_window ("Last 30 days" or "Last 7 days")
  - lens_earnings (per-link sales_usd, purchases, clicks, page_views, added_to_cart)
  - lens_accounts (sofia, carlos, lupita, ... real-time views_30d, videos_30d, followers, connected, status, campaign)

Pushes securely over `ssh jazolino-s20fe` into S20 FE node-control (/api/v1/block8/push-lens)
by reading passphrase.txt locally on S20 FE (never printed, logged, or hardcoded).
"""
from __future__ import annotations

import argparse
import base64
import datetime
import json
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

LENS_ORIGIN = "https://lens-staging.deeplytrees.com"
DEFAULT_CAMPAIGN_ID = "camp_k40m6wc2sf6354eg"
STATION_BASE = "http://127.0.0.1:19826"
STATION_TOKEN_FILE = Path.home() / ".flossi" / "station.token"
AGENT_ID = "amazon-lens-autosync"

PAGE_NAME_TO_KEY = {
    "sofía bienestar": "sofia",
    "sofia bienestar": "sofia",
    "carlos rutina real": "carlos",
    "doña lupita sin filtro": "lupita",
    "dona lupita sin filtro": "lupita",
    "maya's daily stack": "maya",
    "mayas daily stack": "maya",
    "mateo revisa etiquetas": "mateo",
}

REMOTE_PUSH_SNIPPET = r"""
import http.cookiejar, json, sys, urllib.request
from pathlib import Path

payload = json.loads(sys.stdin.read())
pp_path = Path.home() / "station-node-control" / "data" / "passphrase.txt"
if not pp_path.exists():
    print(json.dumps({"ok": False, "error": "passphrase.txt missing on S20 FE"}))
    sys.exit(1)
passphrase = pp_path.read_text(encoding="utf-8").strip()

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

login_req = urllib.request.Request(
    "http://127.0.0.1:19840/api/v1/auth/login",
    data=json.dumps({"passphrase": passphrase}).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with opener.open(login_req, timeout=15) as r:
    login_res = json.loads(r.read().decode("utf-8", errors="replace"))
if not login_res.get("ok"):
    print(json.dumps({"ok": False, "error": f"login failed: {login_res}"}))
    sys.exit(1)

push_req = urllib.request.Request(
    "http://127.0.0.1:19840/api/v1/block8/push-lens",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with opener.open(push_req, timeout=20) as r:
    push_res = json.loads(r.read().decode("utf-8", errors="replace"))

res = push_res.get("result") or {}
print(json.dumps({
    "ok": bool(res.get("ok")),
    "synced_at": res.get("synced_at"),
    "totals": res.get("totals"),
    "error": res.get("error"),
}, ensure_ascii=False))
if not res.get("ok"):
    sys.exit(1)
""".strip()


def log(msg: str) -> None:
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def _assert_lens_url(url: str) -> str:
    if not url.startswith(LENS_ORIGIN + "/"):
        raise ValueError(f"Blocked non-Lens URL: {url}")
    if "facebook.com" in url.lower():
        raise ValueError("Refusing any facebook.com URL on Mac")
    return url


def parse_compact_number(raw: str) -> int:
    s = (raw or "").strip().replace(",", "").upper()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([KMB])?$", s)
    if not m:
        return 0
    val = float(m.group(1))
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(m.group(2) or "", 1)
    return int(round(val * mult))


def parse_money(raw: str) -> float:
    s = re.sub(r"[^0-9.\-]", "", (raw or "").strip())
    try:
        return round(float(s), 2) if s else 0.0
    except ValueError:
        return 0.0


def _read_station_token() -> str:
    if not STATION_TOKEN_FILE.exists():
        raise RuntimeError(f"Station token file missing: {STATION_TOKEN_FILE}")
    tok = STATION_TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not tok:
        raise RuntimeError("Station token file is empty")
    return tok


class StationClient:
    def __init__(self, base_url: str = STATION_BASE) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = _read_station_token()

    def request(self, path: str, body: dict[str, Any] | None = None, timeout: float = 25.0) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers={
                "X-Station-Token": self.token,
                "Content-Type": "application/json",
            },
            method="POST" if body is not None else "GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    def check_health(self) -> None:
        try:
            h = self.request("/health", timeout=5.0)
        except Exception as e:
            raise RuntimeError(f"Gemini Station offline at {self.base_url}: {e}") from e
        if not h.get("ok") or not h.get("cdp_alive"):
            raise RuntimeError(f"Gemini Station unhealthy or CDP down: {h}")

    def acquire_bg_window(self, url: str) -> str:
        _assert_lens_url(url)
        res = self.request("/leases/acquire", {
            "agent_id": AGENT_ID,
            "url": url,
            "new_window": True,
            "background": True,
            "state": "minimized",
            "ephemeral": True,
            "ttl_ms": 90_000,
            "label": "amazon-lens-3h-sync",
        })
        if not res.get("ok") or not (res.get("tab") or {}).get("id"):
            raise RuntimeError(f"Failed to acquire Station window: {res}")
        return str(res["tab"]["id"])

    def release_window(self, target_id: str) -> None:
        try:
            self.request("/leases/release", {
                "agent_id": AGENT_ID,
                "target_id": target_id,
                "close_window": True,
            }, timeout=10.0)
        except Exception:
            pass

    def navigate(self, target_id: str, url: str) -> None:
        _assert_lens_url(url)
        res = self.request("/navigate", {
            "target_id": target_id,
            "agent_id": AGENT_ID,
            "url": url,
        })
        if not res.get("ok"):
            raise RuntimeError(f"Navigate failed for {url}: {res}")

    def eval_js(self, target_id: str, code: str) -> Any:
        res = self.request("/command", {
            "target_id": target_id,
            "agent_id": AGENT_ID,
            "action": "exec",
            "code": code,
        })
        if not res.get("ok"):
            raise RuntimeError(f"Station eval failed: {res.get('error') or res}")
        return res.get("data")


def _check_auth_state(station: StationClient, tid: str) -> None:
    info = station.eval_js(tid, """(() => ({
        href: location.href,
        hasLoginInput: !!document.querySelector('input[type="password"]'),
        bodyHead: (document.body?.innerText || "").slice(0, 400)
    }))()""") or {}
    href = str(info.get("href") or "")
    head = str(info.get("bodyHead") or "").lower()
    if "/login" in href or "/sign-in" in href or info.get("hasLoginInput") or "sign in to" in head:
        raise RuntimeError(
            f"Amazon Lens login required (current URL: {href}). Sign in via Mac Chrome at {LENS_ORIGIN}."
        )


def _wait_for_selector(station: StationClient, tid: str, selector: str, timeout_sec: float = 20.0) -> int:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        _check_auth_state(station, tid)
        count = station.eval_js(tid, f"document.querySelectorAll({json.dumps(selector)}).length")
        if isinstance(count, int) and count > 0:
            return count
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for selector {selector!r} on Lens page")


def scrape_accounts(station: StationClient, tid: str) -> tuple[dict[str, Any], str]:
    _wait_for_selector(station, tid, "table tbody tr", timeout_sec=20.0)
    time.sleep(0.8)
    raw = station.eval_js(tid, """(() => {
      const rows = [...document.querySelectorAll("table tbody tr")].map(tr => {
        const tds = [...tr.querySelectorAll("td")].map(td => (td.innerText || "").trim());
        const campHref = tr.querySelector("a[href*='/campaigns/']")?.getAttribute("href") || "";
        return { tds, campHref };
      });
      const anyCampHref = document.querySelector("a[href*='/campaigns/camp_']")?.getAttribute("href") || "";
      return { rows, anyCampHref };
    })()""") or {}

    campaign_id = DEFAULT_CAMPAIGN_ID
    for candidate in [raw.get("anyCampHref") or ""] + [r.get("campHref") or "" for r in (raw.get("rows") or [])]:
        m = re.search(r"/campaigns/(camp_[A-Za-z0-9_]+)", str(candidate))
        if m:
            campaign_id = m.group(1)
            break

    accounts: dict[str, Any] = {}
    for row in raw.get("rows") or []:
        tds = row.get("tds") or []
        if len(tds) < 6:
            continue
        name = tds[0].splitlines()[0].strip()
        if not name:
            continue
        conn_raw = tds[1].lower()
        connected = ("needs reconnecting" not in conn_raw) and ("disconnected" not in conn_raw)
        status = "connected" if connected else ("needs_reconnecting" if "needs reconnecting" in conn_raw else "disconnected")
        camp_lines = [ln.strip() for ln in tds[2].splitlines() if ln.strip() and ln.strip() not in ("RC", "+ campaign")]
        campaign = camp_lines[0] if camp_lines else "Rootation Creators"
        followers = parse_compact_number(tds[3])
        views_30d = parse_compact_number(tds[4])
        vid_match = re.match(r"^(\d+)", tds[5].strip())
        videos_30d = int(vid_match.group(1)) if vid_match else 0

        pk = PAGE_NAME_TO_KEY.get(name.lower())
        if not pk:
            continue
        entry = {
            "page_name": name,
            "connected": connected,
            "status": status,
            "campaign": campaign,
            "followers": followers,
            "views_30d": views_30d,
            "views": views_30d,
            "videos_30d": videos_30d,
            "videos": videos_30d,
        }
        prev = accounts.get(pk)
        if prev is None or (connected and not prev.get("connected")):
            accounts[pk] = entry

    if not accounts:
        raise RuntimeError("Parsed 0 known accounts from Lens /accounts table")
    return accounts, campaign_id


def scrape_earnings_preset(station: StationClient, tid: str, campaign_id: str, preset: str) -> tuple[str, dict[str, dict[str, Any]]]:
    url = f"{LENS_ORIGIN}/campaigns/{campaign_id}/earnings?preset={preset}"
    station.navigate(tid, url)
    _wait_for_selector(station, tid, "table tbody tr th b", timeout_sec=20.0)
    time.sleep(0.5)

    # Expand all rows if "See all" pagination button is present
    expanded = station.eval_js(tid, """(() => {
      const btn = [...document.querySelectorAll("button")].find(b => (b.innerText || "").includes("See all"));
      if (btn) { btn.click(); return true; }
      return false;
    })()""")
    if expanded:
        time.sleep(0.5)

    data = station.eval_js(tid, """(() => {
      const dateBtn = [...document.querySelectorAll("button")].find(b => /Last \\d+ days/i.test(b.innerText || ""));
      const dateLabel = (dateBtn?.innerText || "").split("\\n")[0].trim();
      const rows = [...document.querySelectorAll("table tbody tr")].map(tr => ({
        name: (tr.querySelector("th b")?.innerText || "").trim(),
        cells: [...tr.querySelectorAll("td")].map(td => (td.innerText || "").trim()),
      }));
      return { dateLabel, rows };
    })()""") or {}

    lens_window = str(data.get("dateLabel") or ("Last 7 days" if preset == "7d" else "Last 30 days")).strip()
    earnings: dict[str, dict[str, Any]] = {}
    for row in data.get("rows") or []:
        name = str(row.get("name") or "").strip()
        cells = row.get("cells") or []
        if not name or name.lower() == "link attribution pending" or len(cells) < 5:
            continue
        sales = parse_money(cells[0])
        purchases = parse_compact_number(cells[1])
        clicks = parse_compact_number(cells[2])
        page_views = parse_compact_number(cells[3])
        atc = parse_compact_number(cells[4])
        earnings[name] = {
            "sales_usd": sales,
            "purchases": purchases,
            "clicks": clicks,
            "page_views": page_views,
            "added_to_cart": atc,
        }

    if not earnings:
        raise RuntimeError(f"Parsed 0 link rows from Lens earnings ({preset})")
    return lens_window, earnings


def push_to_s20fe(payload: dict[str, Any], ssh_host: str) -> dict[str, Any]:
    b64 = base64.b64encode(REMOTE_PUSH_SNIPPET.encode("utf-8")).decode("ascii")
    remote_cmd = f'python3 -c "import base64;exec(base64.b64decode(\'{b64}\'))"'
    proc = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", ssh_host, remote_cmd],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=40,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:300]
        raise RuntimeError(f"SSH push to {ssh_host} failed (rc={proc.returncode}): {err}")
    out = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "{}"
    return json.loads(out)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Amazon Lens earnings & /accounts views to Galaxy S20 FE")
    parser.add_argument("--window", choices=["7d", "30d"], default="30d", help="Primary window to push (default: 30d)")
    parser.add_argument("--ssh-host", default="jazolino-s20fe", help="SSH host alias for S20 FE")
    parser.add_argument("--dry-run", action="store_true", help="Scrape Lens and print summary without pushing")
    args = parser.parse_args()

    station = StationClient()
    station.check_health()

    tid = station.acquire_bg_window(f"{LENS_ORIGIN}/accounts")
    try:
        lens_accounts, campaign_id = scrape_accounts(station, tid)
        win_7d, earn_7d = scrape_earnings_preset(station, tid, campaign_id, "7d")
        win_30d, earn_30d = scrape_earnings_preset(station, tid, campaign_id, "30d")
    finally:
        station.release_window(tid)

    sum_7d = round(sum(v["sales_usd"] for v in earn_7d.values()), 2)
    ord_7d = sum(v["purchases"] for v in earn_7d.values())
    sum_30d = round(sum(v["sales_usd"] for v in earn_30d.values()), 2)
    ord_30d = sum(v["purchases"] for v in earn_30d.values())
    views_summary = ", ".join(f"{k}={v['views_30d']}" for k, v in lens_accounts.items())
    log(
        f"Scraped Lens: 7d=${sum_7d:.2f} ({ord_7d} orders, {len(earn_7d)} links) | "
        f"30d=${sum_30d:.2f} ({ord_30d} orders, {len(earn_30d)} links) | views: {views_summary}"
    )

    chosen_window = win_7d if args.window == "7d" else win_30d
    chosen_earnings = earn_7d if args.window == "7d" else earn_30d
    payload = {
        "lens_window": chosen_window,
        "lens_earnings": chosen_earnings,
        "lens_accounts": lens_accounts,
    }

    if args.dry_run:
        print(json.dumps({"dry_run": True, "lens_window": chosen_window, "links": len(chosen_earnings), "accounts": lens_accounts}, indent=2, ensure_ascii=False))
        return 0

    res = push_to_s20fe(payload, args.ssh_host)
    log(f"Pushed to {args.ssh_host}: {json.dumps(res, ensure_ascii=False)}")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        log(f"ERROR: {exc}")
        sys.exit(1)
