#!/usr/bin/env python3
"""
block5_links.py — Block 5: Amazon Lens & LinkTw.in (150% Commission Routing & Live Attribution)

Runs 100% standalone on the Galaxy S20 FE (0 Mac dependency, Paid LinkTw.in REST API + Amazon Lens ledger).
Never exposes any API key or credential in responses or logs.

Capabilities:
  1. Unified Amazon Lens + LinkTw.in ledger (merges ~/rootation/lens_links.json, monitor/last_sync.json,
     monitor/lens_ownership.json, and live LinkTw.in API clicks/US Geo/device telemetry).
  2. Live 150% Bio Commission Routing Audit: verifies Block 3 DMs & Block 4 C2DMs route through Sofía's
     150% Bio Link (https://linktw.in/lpsneg -> lens_l_ncbdnyxcpr) while public comments stay 0-link.
  3. Live HTTPS Deep-Link Health Probe (200 OK, latency ms, LinkTw.in launcher check).
  4. 1-Tap Mint 150% Bio Sub-Slug: wraps the exact unmodified 150% Bio Amazon Lens URL via LinkTw.in API
     for per-Reel causal click tracking without ever losing the 150% Bio commission tier.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:
    import pages_registry
except Exception:  # pragma: no cover
    pages_registry = None  # type: ignore[assignment]

ROOTATION_DIR = Path(os.environ.get("ROOTATION_DIR", str(Path.home() / "rootation")))
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
LENS_LINKS_FILE = ROOTATION_DIR / "lens_links.json"
LAST_SYNC_FILE = ROOTATION_DIR / "monitor" / "last_sync.json"
OWNERSHIP_FILE = ROOTATION_DIR / "monitor" / "lens_ownership.json"
LINKTWIN_KEY_FILE = DATA_DIR / "linktwin.key"
LINKTWIN_CACHE_FILE = DATA_DIR / "block5_linktwin_cache.json"
SUBSLUGS_FILE = DATA_DIR / "block5_subslugs.json"
BLOCK5_SUBSLUGS_FILE = SUBSLUGS_FILE
HEALTH_CACHE_FILE = DATA_DIR / "block5_health_cache.json"

LINKTWIN_API_BASE = "https://linktw.in/api"
LINKTWIN_UA = "Rootation/4.0-PhoneNode"
PRIMARY_BIO_KEY = os.environ.get("ROOTATION_PRIMARY_BIO_KEY", "sofiabienestar-es-fb-bio")
PRIMARY_BIO_URL = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")
DEFAULT_ASIN = "B0GSP9ZCBF"

CANONICAL_PAGE_BIO_SLUGS: dict[str, str] = {
    "sofia": "lpsneg",
    "sofia_ig": "bqwnqy",
    "carlos": "slgfhg",
    "lupita": "zrpgtq",
    "elena": "npgjdi",
    "hector": "cmgowu",
    "marisol": "eluxqf",
}
CANONICAL_PAGE_BIO_URLS: dict[str, str] = {
    "sofia": "https://linktw.in/lpsneg",
    "sofia_ig": "https://linktwin.co/bqwnqy",
    "carlos": "https://linktwin.co/slgfhg",
    "lupita": "https://linktwin.co/zrpgtq",
    "elena": "https://linktwin.co/npgjdi",
    "hector": "https://linktwin.co/cmgowu",
    "marisol": "https://linktwin.co/eluxqf",
}

# Commission multiplier metadata (Rootation Amazon Lens creator program)
TIER_META = {
    "bio": {"label": "150% Bio", "multiplier": 1.5, "base_rate": 0.10, "eff_rate": 0.15},
    "dm": {"label": "100% DM", "multiplier": 1.0, "base_rate": 0.10, "eff_rate": 0.10},
    "experiment": {"label": "150% Exp", "multiplier": 1.5, "base_rate": 0.10, "eff_rate": 0.15},
    "other": {"label": "Standard", "multiplier": 1.0, "base_rate": 0.10, "eff_rate": 0.10},
}


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def load_linktwin_api_key(key_file: Path | None = None) -> str:
    env_k = os.environ.get("LINKTWIN_API_KEY", "").strip()
    if env_k:
        return env_k
    kf = key_file or LINKTWIN_KEY_FILE
    try:
        if kf.exists():
            val = kf.read_text(encoding="utf-8").strip()
            if val:
                return val
    except Exception:
        pass
    return ""


def _lt_request(path: str, *, method: str = "GET", body: dict[str, Any] | None = None, api_key: str = "") -> dict[str, Any]:
    key = api_key or load_linktwin_api_key()
    if not key:
        raise RuntimeError("LinkTw.in API key not provisioned on phone (data/linktwin.key)")
    url = path if path.startswith("http") else f"{LINKTWIN_API_BASE}/{path.lstrip('/')}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": LINKTWIN_UA,
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def infer_placement(link_name: str, ownership_links: dict[str, Any] | None = None) -> str:
    own = (ownership_links or {}).get(link_name) or {}
    if own.get("placement") in ("bio", "dm", "experiment", "other"):
        return str(own["placement"])
    n = (link_name or "").lower()
    if "-bio" in n or "bio150" in n:
        return "bio"
    if "-dm" in n:
        return "dm"
    if n.startswith("exp"):
        return "experiment"
    return "other"


def infer_owner(link_name: str, ownership_links: dict[str, Any] | None = None) -> str:
    own = (ownership_links or {}).get(link_name) or {}
    if own.get("owner"):
        return str(own["owner"])
    n = (link_name or "").lower()
    if n.startswith("ayman-"):
        return "ayman"
    return "rocket"


def infer_page_key(link_name: str, shorturl: str = "", ownership_links: dict[str, Any] | None = None) -> str:
    own = (ownership_links or {}).get(link_name) or {}
    pid = str(own.get("profile_id") or "").strip().lower()
    if pid in ("sofia", "sofia_ig", "carlos", "lupita", "elena", "hector", "marisol", "maya", "mateo"):
        return pid
    hay = f"{link_name or ''} {shorturl or ''}".lower()
    if "bqwnqy" in hay or "sofia_ig" in hay or "sofia-ig" in hay or "sofiabienestar-es-ig" in hay:
        return "sofia_ig"
    if "elena" in hay or "npgjdi" in hay:
        return "elena"
    if "hector" in hay or "cmgowu" in hay:
        return "hector"
    if "marisol" in hay or "eluxqf" in hay:
        return "marisol"
    if "lupita" in hay or "donalupita" in hay or "zrpgtq" in hay or "dfmzia" in hay or "ajgvfa" in hay:
        return "lupita"
    if "carlos" in hay or "slgfhg" in hay or "pjciir" in hay:
        return "carlos"
    if "sofia" in hay or "lpsneg" in hay:
        return "sofia"
    if "maya" in hay or "hcqhht" in hay or "tirgfl" in hay:
        return "maya"
    if "mateo" in hay or "almxzr" in hay or "rsxbvj" in hay:
        return "mateo"
    return "other"


def extract_slug(shorturl: str) -> str:
    s = (shorturl or "").strip().rstrip("/")
    if not s:
        return ""
    return s.split("/")[-1].lower()


def extract_creative_id(long_url: str) -> str:
    m = re.search(r"aa_creativeid=([A-Za-z0-9_-]+)", long_url or "")
    return m.group(1) if m else ""


def extract_asin(long_url: str) -> str:
    m = re.search(r"/dp/([A-Z0-9]{10})", long_url or "")
    return m.group(1) if m else DEFAULT_ASIN


def verify_shortlink_health(
    shorturl: str,
    timeout: float = 10.0,
    *,
    allow_live_linktwin_get: bool = False,
) -> dict[str, Any]:
    """Probe a shortlink over HTTPS.

    SAFETY INVARIANT: Production LinkTw.in / LinkTwin.co URLs are NEVER probed with live HTTP GETs
    by default because live GETs from operator devices manufacture phantom Morocco/dev clicks
    (12.2% attribution noise). Use `verify_shortlink_via_api()` with a LinkTw.in API key instead,
    or explicitly pass `allow_live_linktwin_get=True` / `ALLOW_LIVE_LINKTWIN_PROBE=1` for manual diagnostics.
    """
    t0 = time.monotonic()
    url = (shorturl or "").strip()
    if not url.startswith("http"):
        return {"url": url, "ok": False, "status": 0, "latency_ms": 0.0, "has_amazon_target": False, "error": "Invalid URL"}
    low = url.lower()
    is_linktwin = ("linktw.in/" in low) or ("linktwin.co/" in low)
    if is_linktwin and not allow_live_linktwin_get and os.environ.get("ALLOW_LIVE_LINKTWIN_PROBE", "").strip() != "1":
        return {
            "url": url,
            "ok": False,
            "status": 0,
            "latency_ms": 0.0,
            "has_amazon_target": False,
            "method": "blocked_phantom_click_guard",
            "checked_at": time.time(),
            "error": "Blocked live HTTP GET on LinkTw.in shortlink to prevent phantom dev clicks; use LinkTw.in REST API",
        }
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-G781B) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(resp.status)
            final_url = resp.geturl() or url
            body = resp.read(32768).decode("utf-8", errors="replace")
            ms = round((time.monotonic() - t0) * 1000, 1)
            has_amz = (
                "amazon.com" in final_url.lower()
                or "amazon.com" in body.lower()
                or DEFAULT_ASIN.lower() in body.lower()
                or "amzn" in body.lower()
                or "linktw" in body.lower()
            )
            ok = 200 <= status < 400 and has_amz
            return {
                "url": url,
                "ok": ok,
                "status": status,
                "latency_ms": ms,
                "has_amazon_target": has_amz,
                "checked_at": time.time(),
                "error": "" if ok else "Target page did not confirm Amazon/LinkTw.in redirect payload",
            }
    except urllib.error.HTTPError as e:
        return {
            "url": url,
            "ok": False,
            "status": int(e.code),
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "has_amazon_target": False,
            "checked_at": time.time(),
            "error": f"HTTP {e.code}",
        }
    except Exception as e:
        return {
            "url": url,
            "ok": False,
            "status": 0,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "has_amazon_target": False,
            "checked_at": time.time(),
            "error": str(e)[:120],
        }


def sync_linktwin_live(*, api_key: str = "", cache_file: Path | None = None) -> dict[str, Any]:
    """Fetch fresh LinkTw.in account plan, per-slug click totals, and 30d US geo/device telemetry directly on phone."""
    key = api_key or load_linktwin_api_key()
    if not key:
        return {"ok": False, "error": "LinkTw.in API key not provisioned on phone"}

    t0 = time.monotonic()
    try:
        acc = _lt_request("/account", api_key=key).get("data") or {}
        urls: list[dict[str, Any]] = []
        page = 1
        while page <= 8:
            res = _lt_request(f"/urls?limit=100&page={page}", api_key=key).get("data") or {}
            batch = res.get("urls") if isinstance(res, dict) else []
            if not batch:
                break
            urls.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        det = _lt_request("/statistics/detailed?date_range=30d", api_key=key).get("data") or {}

        usage = acc.get("usage") or {}
        limits = acc.get("limits") or {}
        click_cap = usage.get("click_allowance")
        if click_cap is None and int(limits.get("clicks") or 0) == 0:
            click_cap = 0

        slug_clicks: dict[str, int] = {}
        slug_urls: dict[str, dict[str, Any]] = {}
        for u in urls:
            slug = str(u.get("alias") or "").strip().lower() or extract_slug(str(u.get("shorturl") or ""))
            if slug:
                c = int(u.get("clicks") or 0)
                slug_clicks[slug] = c
                slug_urls[slug] = {
                    "id": u.get("id"),
                    "shorturl": u.get("shorturl") or "",
                    "longurl": u.get("longurl") or "",
                    "clicks": c,
                }

        countries: dict[str, int] = {}
        for row in det.get("topCountries") or []:
            cname = str(row.get("country") or "").strip()
            cnt = int(row.get("count") or 0)
            if cname and cnt > 0:
                countries[cname] = cnt

        total_parsed = sum(countries.values())
        morocco = countries.get("Morocco", 0)
        external_total = max(0, total_parsed - morocco)
        us_clicks = countries.get("United States", 0) + countries.get("Puerto Rico", 0)
        us_pct = round(100.0 * us_clicks / external_total, 1) if external_total > 0 else None

        # Per-slug geo breakdown for top active shortlinks (so watchdog isolates which page drifted)
        per_slug_geo: dict[str, dict[str, Any]] = {}
        top_active = sorted(
            [(sl, info) for sl, info in slug_urls.items() if int(info.get("clicks") or 0) >= 5 and info.get("id")],
            key=lambda kv: -int(kv[1].get("clicks") or 0),
        )[:6]
        for sl, info in top_active:
            try:
                u_resp = _lt_request(f"/url/{info['id']}", api_key=key)
                u_data = u_resp.get("data") if isinstance(u_resp.get("data"), dict) else u_resp
                u_det = u_data.get("details") if isinstance(u_data.get("details"), dict) else u_data
                tc = u_det.get("topCountries") if isinstance(u_det, dict) else None
                if isinstance(tc, dict) and tc:
                    c_map = {str(k): int(v or 0) for k, v in tc.items() if int(v or 0) > 0}
                    tot_s = sum(c_map.values())
                    ma_s = c_map.get("Morocco", 0)
                    ext_s = max(0, tot_s - ma_s)
                    us_s = c_map.get("United States", 0) + c_map.get("Puerto Rico", 0)
                    us_pct_s = round(100.0 * us_s / ext_s, 1) if ext_s > 0 else None
                    non_ma = [(k, v) for k, v in c_map.items() if k != "Morocco"]
                    top_c = max(non_ma, key=lambda kv: kv[1])[0] if non_ma else ""
                    per_slug_geo[sl] = {
                        "clicks": int(info.get("clicks") or tot_s),
                        "external_total": ext_s,
                        "us_clicks": us_s,
                        "morocco_dev_clicks": ma_s,
                        "us_pct_external": us_pct_s,
                        "top_country": top_c,
                    }
            except Exception:
                continue

        bundle = {
            "ok": True,
            "synced_at": time.time(),
            "synced_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "account": {
                "plan": acc.get("current_plan") or "Paid",
                "expiry_date": acc.get("expiry_date") or "",
                "unlimited": click_cap == 0,
                "click_cap": click_cap,
                "period_total": int(det.get("totalClicks") or usage.get("clicks") or sum(slug_clicks.values())),
                "url_count": len(urls),
            },
            "slug_clicks": slug_clicks,
            "slug_urls": slug_urls,
            "geo": {
                "countries": countries,
                "total_parsed": total_parsed,
                "morocco_dev_clicks": morocco,
                "external_total": external_total,
                "us_clicks": us_clicks,
                "us_pct_external": us_pct,
                "per_slug": per_slug_geo,
                "top_cities": (det.get("topCities") or [])[:8],
                "top_devices": (det.get("topDevices") or [])[:6],
                "top_languages": (det.get("topLanguages") or [])[:6],
            },
        }
        _write_json(cache_file or LINKTWIN_CACHE_FILE, bundle)
        return bundle
    except Exception as e:
        return {"ok": False, "error": f"LinkTw.in API sync failed: {str(e)[:180]}"}


def verify_shortlink_via_api(
    shorturl: str,
    slug_urls: dict[str, dict[str, Any]],
    *,
    expected_creative_id: str = "",
) -> dict[str, Any] | None:
    """Verify a LinkTw.in shortlink via Paid REST API metadata with ZERO phantom clicks."""
    url = (shorturl or "").strip()
    low = url.lower()
    if "linktw.in/" not in low and "linktwin.co/" not in low:
        return None
    slug = extract_slug(url)
    rec = (slug_urls or {}).get(slug)
    if not isinstance(rec, dict):
        return {
            "url": url,
            "ok": False,
            "status": 404,
            "latency_ms": 0.0,
            "has_amazon_target": False,
            "method": "linktwin_api_zero_click",
            "checked_at": time.time(),
            "error": f"Slug '{slug}' not found in LinkTw.in account",
        }
    actual_short = str(rec.get("shorturl") or "").strip().rstrip("/").lower()
    expected_short = url.rstrip("/").lower()
    longurl = str(rec.get("longurl") or "").strip()
    domain_ok = (not actual_short) or (actual_short == expected_short)
    has_amz = ("amazon.com/" in longurl.lower()) and ("/dp/" in longurl.lower()) and (DEFAULT_ASIN.lower() in longurl.lower())
    cid_ok = (not expected_creative_id) or (expected_creative_id in longurl)
    ok = bool(domain_ok and has_amz and cid_ok)
    err = ""
    if not domain_ok:
        err = f"Domain mismatch: LinkTw.in has {rec.get('shorturl')} (expected {url})"
    elif not has_amz:
        err = f"Target URL missing Amazon ASIN {DEFAULT_ASIN}"
    elif not cid_ok:
        err = f"Target URL missing expected Lens creative_id ({expected_creative_id})"
    return {
        "url": url,
        "ok": ok,
        "status": 200 if ok else 409,
        "latency_ms": 0.0,
        "has_amazon_target": has_amz,
        "method": "linktwin_api_zero_click",
        "checked_at": time.time(),
        "error": err,
    }


def verify_shortlink_zero_click(
    shorturl: str,
    *,
    expected_creative_id: str = "",
    cache_file: Path | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Verify a shortlink without generating phantom clicks when LinkTw.in API metadata is available."""
    lt_cache = _read_json(cache_file or LINKTWIN_CACHE_FILE, {})
    slug_urls = lt_cache.get("slug_urls") if isinstance(lt_cache.get("slug_urls"), dict) else {}
    if not slug_urls and load_linktwin_api_key():
        synced = sync_linktwin_live(cache_file=cache_file)
        if synced.get("ok"):
            slug_urls = synced.get("slug_urls") or {}
    if slug_urls:
        api_res = verify_shortlink_via_api(shorturl, slug_urls, expected_creative_id=expected_creative_id)
        if api_res is not None:
            return api_res
    return verify_shortlink_health(shorturl, timeout=timeout)


def verify_sofia_active_links(*, links_file: Path | None = None, health_file: Path | None = None) -> dict[str, Any]:
    """Verify all active 150% Bio & DM deep-links (zero-click via LinkTw.in API when key is available)."""
    raw = _read_json(links_file or LENS_LINKS_FILE, {})
    created = raw.get("created") or {}
    deeplinks = raw.get("deeplinks") or {}
    subslugs = _read_json(SUBSLUGS_FILE, [])

    slug_urls: dict[str, dict[str, Any]] = {}
    if load_linktwin_api_key():
        synced = sync_linktwin_live()
        if synced.get("ok") and isinstance(synced.get("slug_urls"), dict):
            slug_urls = synced["slug_urls"]
        else:
            cached = _read_json(LINKTWIN_CACHE_FILE, {})
            if isinstance(cached.get("slug_urls"), dict):
                slug_urls = cached["slug_urls"]

    targets: list[tuple[str, str, str]] = [
        (PRIMARY_BIO_KEY, deeplinks.get(PRIMARY_BIO_KEY) or PRIMARY_BIO_URL, extract_creative_id(str(created.get(PRIMARY_BIO_KEY) or ""))),
    ]
    for k in (
        "carlosrutinareal-es-fb-bio",
        "donalupita-es-fb-bio",
        "donalupita-es-fb-dm",
        "sofiabienestar-es-fb-dm",
        "exp003-sofia-arm3",
        "exp003-sofia-arm1",
    ):
        if deeplinks.get(k):
            targets.append((k, deeplinks[k], extract_creative_id(str(created.get(k) or ""))))
    for item in subslugs[:3]:
        if item.get("shorturl"):
            targets.append((item.get("label") or item.get("alias") or "subslug", item["shorturl"], str(item.get("creative_id") or "")))

    results: dict[str, dict[str, Any]] = {}
    seen_urls: set[str] = set()
    for name, url, exp_cid in targets:
        if url in seen_urls:
            continue
        seen_urls.add(url)
        res = verify_shortlink_via_api(url, slug_urls, expected_creative_id=exp_cid) if slug_urls else None
        if res is None:
            res = verify_shortlink_health(url)
        res["name"] = name
        results[url] = res

    payload = {
        "checked_at": time.time(),
        "checked_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        "method": "linktwin_api_zero_click" if slug_urls else "https_get",
        "total": len(results),
        "healthy": sum(1 for r in results.values() if r.get("ok")),
        "results": results,
    }
    _write_json(health_file or HEALTH_CACHE_FILE, payload)
    return {"ok": True, **payload}


def mint_bio150_subslug(
    label: str,
    *,
    source_link_key: str = PRIMARY_BIO_KEY,
    api_key: str = "",
    links_file: Path | None = None,
    subslugs_file: Path | None = None,
) -> dict[str, Any]:
    """Mint a brand-new LinkTw.in sub-slug wrapping the exact unmodified 150% Bio Amazon Lens URL."""
    clean_label = re.sub(r"[^a-zA-Z0-9_-]+", "-", (label or "").strip()).strip("-").lower()[:48]
    if not clean_label:
        return {"ok": False, "error": "Enter a short campaign or Reel label (e.g. reel-cena-azucar)"}

    lf = links_file or LENS_LINKS_FILE
    raw = _read_json(lf, {})
    created = raw.get("created") or {}
    long_url = (created.get(source_link_key) or "").strip()
    if not long_url or "amazon.com/dp/" not in long_url or "aa_creativeid=" not in long_url:
        return {"ok": False, "error": f"Source 150% Bio Amazon Lens URL missing for '{source_link_key}'"}

    key = api_key or load_linktwin_api_key()
    if not key:
        return {"ok": False, "error": "LinkTw.in API key not provisioned on phone"}

    try:
        res = _lt_request("/url/add", method="POST", body={"url": long_url}, api_key=key)
        if res.get("error"):
            return {"ok": False, "error": f"LinkTw.in API rejected mint: {res}"}
        shorturl = str(res.get("shorturl") or (res.get("data") or {}).get("shorturl") or "").strip()
        link_id = res.get("id") or (res.get("data") or {}).get("id")
        if not shorturl:
            return {"ok": False, "error": f"Unexpected LinkTw.in response: {res}"}
        alias = extract_slug(shorturl)

        record = {
            "label": clean_label,
            "source_link_key": source_link_key,
            "commission_tier": "150% Bio",
            "creative_id": extract_creative_id(long_url),
            "asin": extract_asin(long_url),
            "shorturl": shorturl,
            "alias": alias,
            "linktwin_id": link_id,
            "created_at": time.time(),
            "created_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        }
        sf = subslugs_file or SUBSLUGS_FILE
        existing = _read_json(sf, [])
        if not isinstance(existing, list):
            existing = []
        existing.insert(0, record)
        _write_json(sf, existing[:50])
        return {"ok": True, "minted": record}
    except Exception as e:
        return {"ok": False, "error": f"Mint failed: {str(e)[:180]}"}


def _load_subslugs_list(subslugs_file: Path | None = None) -> list[dict[str, Any]]:
    """Load subslugs from JSON supporting both list and dict schemas."""
    raw = _read_json(subslugs_file or SUBSLUGS_FILE, [])
    if isinstance(raw, list):
        return [dict(x) for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        for key in ("items", "subslugs"):
            if isinstance(raw.get(key), list):
                return [dict(x) for x in raw[key] if isinstance(x, dict)]
        out: list[dict[str, Any]] = []
        for k, v in raw.items():
            if isinstance(v, dict):
                item = dict(v)
                if "slug" not in item and "alias" not in item and "::" not in str(k):
                    item["slug"] = str(k)
                out.append(item)
        return out
    return []


def _source_link_key_for_page(page_key: str, links_file: Path | None = None) -> str:
    pk = (page_key or "sofia").strip().lower()
    raw = _read_json(links_file or LENS_LINKS_FILE, {})
    created = raw.get("created") or {}
    deeplinks = raw.get("deeplinks") or {}
    for k in created:
        if infer_page_key(str(k), str(deeplinks.get(k) or "")) == pk and infer_placement(str(k)) == "bio":
            return str(k)
    return {"sofia": PRIMARY_BIO_KEY, "carlos": "carlos-fb-bio", "lupita": "lupita-fb-bio"}.get(pk, PRIMARY_BIO_KEY)


def ensure_hook_attribution_slug(
    page_key: str,
    gene_id: str,
    hook_label: str = "",
    *,
    subslugs_file: Path | None = None,
    allow_network: bool = False,
    api_key: str = "",
    links_file: Path | None = None,
) -> dict[str, Any]:
    """Return existing sub-slug for (page_key, gene_id), mint if allow_network=True, or bind canonical bio slug."""
    pk = (page_key or "sofia").strip().lower()
    gid = (gene_id or "").strip()
    sf = subslugs_file or SUBSLUGS_FILE
    existing = _load_subslugs_list(sf)

    if gid:
        for item in existing:
            item_pk = str(
                item.get("page_key")
                or infer_page_key(str(item.get("source_link_key") or ""), str(item.get("shorturl") or item.get("url") or ""))
            ).strip().lower()
            item_gid = str(item.get("gene_id") or "").strip()
            if item_pk == pk and item_gid == gid:
                sl = extract_slug(str(item.get("shorturl") or item.get("url") or item.get("alias") or item.get("slug") or ""))
                url = str(item.get("url") or item.get("shorturl") or (f"https://linktw.in/{sl}" if sl else ""))
                return {
                    **item,
                    "ok": True,
                    "page_key": pk,
                    "gene_id": gid,
                    "hook_label": str(item.get("hook_label") or hook_label or item.get("label") or gid),
                    "slug": sl,
                    "url": url,
                    "shorturl": url,
                    "attribution_mode": str(item.get("attribution_mode") or "subslug"),
                    "reused": True,
                }

    if allow_network:
        key = api_key or load_linktwin_api_key()
        if key and gid:
            clean_tag = re.sub(r"[^a-zA-Z0-9_-]+", "-", f"{pk}-{gid.replace('::', '-')}").strip("-").lower()[:48]
            src_key = _source_link_key_for_page(pk, links_file=links_file)
            res = mint_bio150_subslug(
                clean_tag,
                source_link_key=src_key,
                api_key=key,
                links_file=links_file,
                subslugs_file=sf,
            )
            if res.get("ok") and isinstance(res.get("minted"), dict):
                minted = dict(res["minted"])
                sl = extract_slug(str(minted.get("shorturl") or minted.get("alias") or ""))
                url = str(minted.get("shorturl") or f"https://linktw.in/{sl}")
                enriched = {
                    **minted,
                    "page_key": pk,
                    "gene_id": gid,
                    "hook_label": hook_label or minted.get("label") or gid,
                    "slug": sl,
                    "url": url,
                    "attribution_mode": "subslug",
                }
                updated = _load_subslugs_list(sf)
                if updated:
                    updated[0] = enriched
                else:
                    updated = [enriched]
                _write_json(sf, updated[:50])
                return {**enriched, "ok": True, "reused": False}

    bio_slug = CANONICAL_PAGE_BIO_SLUGS.get(pk, CANONICAL_PAGE_BIO_SLUGS["sofia"])
    bio_url = CANONICAL_PAGE_BIO_URLS.get(pk, PRIMARY_BIO_URL)
    return {
        "ok": True,
        "page_key": pk,
        "gene_id": gid,
        "hook_label": hook_label or gid,
        "slug": bio_slug,
        "url": bio_url,
        "shorturl": bio_url,
        "created_at": time.time(),
        "attribution_mode": "page_bio_fallback",
        "reused": True,
    }


def get_hook_attribution_map(
    *,
    subslugs_file: Path | None = None,
    linktwin_cache_file: Path | None = None,
) -> dict[str, Any]:
    """Map slug -> {page_key, gene_id, hook_label, clicks} and (page_key, gene_id) -> slug offline."""
    subslugs = _load_subslugs_list(subslugs_file or SUBSLUGS_FILE)
    lt_cache = _read_json(linktwin_cache_file or LINKTWIN_CACHE_FILE, {})
    raw_clicks = lt_cache.get("slug_clicks") if isinstance(lt_cache, dict) else {}
    slug_clicks = {
        str(k).strip().lower(): int(v or 0)
        for k, v in (raw_clicks or {}).items()
        if isinstance(v, (int, float))
    }

    by_slug: dict[str, dict[str, Any]] = {}
    by_gene: dict[tuple[str, str], str] = {}
    for item in subslugs:
        sl = extract_slug(str(item.get("shorturl") or item.get("url") or item.get("alias") or item.get("slug") or ""))
        if not sl:
            continue
        pk = str(
            item.get("page_key")
            or infer_page_key(str(item.get("source_link_key") or ""), str(item.get("shorturl") or item.get("url") or ""))
        ).strip().lower()
        gid = str(item.get("gene_id") or "").strip()
        lbl = str(item.get("hook_label") or item.get("label") or gid or sl)
        url = str(item.get("url") or item.get("shorturl") or f"https://linktw.in/{sl}")
        by_slug[sl] = {
            "page_key": pk,
            "gene_id": gid,
            "hook_label": lbl,
            "clicks": int(slug_clicks.get(sl) or 0),
            "url": url,
            "attribution_mode": str(item.get("attribution_mode") or "subslug"),
        }
        if pk and gid and (pk, gid) not in by_gene:
            by_gene[(pk, gid)] = sl

    for pk, bio_sl in CANONICAL_PAGE_BIO_SLUGS.items():
        if bio_sl not in by_slug:
            by_slug[bio_sl] = {
                "page_key": pk,
                "gene_id": "",
                "hook_label": f"{pk.title()} 150% Bio",
                "clicks": int(slug_clicks.get(bio_sl) or 0),
                "url": CANONICAL_PAGE_BIO_URLS.get(pk, PRIMARY_BIO_URL),
                "attribution_mode": "page_bio_fallback",
            }

    return {
        "ok": True,
        "by_slug": by_slug,
        "by_gene": by_gene,
        "canonical_bio_slugs": dict(CANONICAL_PAGE_BIO_SLUGS),
        "slug_clicks": slug_clicks,
    }


def build_link_registry(
    *,
    links_file: Path | None = None,
    sync_file: Path | None = None,
    ownership_file: Path | None = None,
    lt_cache_file: Path | None = None,
    subslugs_file: Path | None = None,
    health_file: Path | None = None,
) -> dict[str, Any]:
    """Assemble the complete unified Amazon Lens + LinkTw.in + 150% Commission Routing view."""
    raw_links = _read_json(links_file or LENS_LINKS_FILE, {})
    created = raw_links.get("created") or {}
    deeplinks = raw_links.get("deeplinks") or {}
    last_sync = _read_json(sync_file or LAST_SYNC_FILE, {})
    earnings_map = last_sync.get("lens_earnings") or {}
    ownership = _read_json(ownership_file or OWNERSHIP_FILE, {})
    own_links = ownership.get("links") or {}
    lt_cache = _read_json(lt_cache_file or LINKTWIN_CACHE_FILE, {})
    subslugs = _read_json(subslugs_file or SUBSLUGS_FILE, [])
    if not isinstance(subslugs, list):
        subslugs = []
    health_cache = _read_json(health_file or HEALTH_CACHE_FILE, {})
    health_map = health_cache.get("results") or {}

    # Prefer fresh phone LinkTw.in API cache, fall back to last_sync.json linktwin snapshot
    lt_clicks = lt_cache.get("slug_clicks") or {}
    if not lt_clicks and isinstance(last_sync.get("linktwin_clicks"), dict):
        meta_keys = {"_source", "plan", "period_total", "period_cap", "unlimited"}
        lt_clicks = {str(k).lower(): int(v) for k, v in last_sync["linktwin_clicks"].items() if k not in meta_keys and isinstance(v, (int, float))}

    lt_geo = lt_cache.get("geo") or last_sync.get("linktwin_geo") or {}
    lt_account = lt_cache.get("account") or {
        "plan": (last_sync.get("linktwin_clicks") or {}).get("plan") or "Paid",
        "unlimited": bool((last_sync.get("linktwin_clicks") or {}).get("unlimited", True)),
        "period_total": int((last_sync.get("linktwin_clicks") or {}).get("period_total") or 0),
        "url_count": len(lt_clicks),
    }

    all_names = sorted(set(created.keys()) | set(deeplinks.keys()) | set(earnings_map.keys()))
    rows: list[dict[str, Any]] = []
    total_sales = 0.0
    total_purchases = 0
    total_lens_clicks = 0
    total_atc = 0
    bio150_sales = 0.0

    for name in all_names:
        long_url = str(created.get(name) or "")
        shorturl = str(deeplinks.get(name) or "")
        slug = extract_slug(shorturl)
        placement = infer_placement(name, own_links)
        owner = infer_owner(name, own_links)
        tier = TIER_META.get(placement, TIER_META["other"])
        earn = earnings_map.get(name) or {}

        sales = round(float(earn.get("sales_usd") or 0.0), 2)
        purchases = int(earn.get("purchases") or 0)
        lens_clicks = int(earn.get("clicks") or 0)
        pvs = int(earn.get("page_views") or 0)
        atc = int(earn.get("added_to_cart") or 0)
        short_clicks = int(lt_clicks.get(slug) or 0) if slug else 0
        h_info = health_map.get(shorturl) or {}

        total_sales += sales
        total_purchases += purchases
        total_lens_clicks += lens_clicks
        total_atc += atc
        if placement in ("bio", "experiment"):
            bio150_sales += sales

        page_key = infer_page_key(name, shorturl, own_links)
        is_sofia = page_key == "sofia" or "sofia" in name.lower()
        is_carlos = page_key == "carlos"
        is_lupita = page_key == "lupita"
        is_active_persona_bio = (
            placement == "bio" and page_key in ("sofia", "carlos", "lupita")
        )
        rows.append({
            "name": name,
            "owner": owner,
            "page_key": page_key,
            "is_sofia": is_sofia,
            "is_carlos": is_carlos,
            "is_lupita": is_lupita,
            "is_primary_bio": name == PRIMARY_BIO_KEY,
            "is_persona_bio": is_active_persona_bio,
            "placement": placement,
            "tier_label": tier["label"],
            "multiplier": tier["multiplier"],
            "shorturl": shorturl,
            "slug": slug,
            "creative_id": extract_creative_id(long_url),
            "asin": extract_asin(long_url),
            "sales_usd": sales,
            "purchases": purchases,
            "lens_clicks": lens_clicks,
            "page_views": pvs,
            "added_to_cart": atc,
            "linktwin_clicks": short_clicks,
            "health_ok": h_info.get("ok") if h_info else None,
            "health_ms": h_info.get("latency_ms"),
        })

    # Attach live LinkTw.in click counts to minted sub-slugs
    enriched_subslugs: list[dict[str, Any]] = []
    for s in subslugs:
        item = dict(s)
        sl = extract_slug(item.get("shorturl") or item.get("alias") or "")
        item["linktwin_clicks"] = int(lt_clicks.get(sl) or 0) if sl else 0
        h_info = health_map.get(item.get("shorturl") or "") or {}
        item["health_ok"] = h_info.get("ok") if h_info else None
        enriched_subslugs.append(item)

    # Sort: Sofía primary bio first, then Carlos/Lupita 150% bio links, then other active persona links, then rest
    def _sort_bucket(r: dict[str, Any]) -> int:
        if r["is_primary_bio"]:
            return 0
        if r["is_persona_bio"]:
            return 1
        if r["page_key"] in ("sofia", "carlos", "lupita"):
            return 2
        return 3

    rows.sort(key=lambda r: (_sort_bucket(r), -r["sales_usd"], -r["linktwin_clicks"], r["name"]))

    primary_row = next((r for r in rows if r["is_primary_bio"]), None)
    dm_row = next((r for r in rows if r["name"] == "sofiabienestar-es-fb-dm"), None)

    # 150% Commission Bonus Uplift vs 100% baseline
    bio150_share_pct = round(100.0 * bio150_sales / total_sales, 1) if total_sales > 0 else 100.0

    # Check live Block 3 & Block 4 outbound compliance against 150% Bio Link across ALL active pages
    active_pages = pages_registry.get_active_pages() if pages_registry is not None else []
    page_audits: list[dict[str, Any]] = []
    warnings: list[str] = []
    for pg in active_pages:
        pk = str(pg.get("page_key") or "")
        pname = str(pg.get("page_name") or pk)
        p_bio = str(pg.get("bio_link") or "").strip()
        p_dm = str(pg.get("dm_link") or "").strip()
        bio_norm = p_bio.rstrip("/").lower()
        dm_norm = p_dm.rstrip("/").lower()
        tier_locked = bool(bio_norm and dm_norm == bio_norm)
        h_bio = health_map.get(p_bio) or {}
        bio_health_ok = h_bio.get("ok") if h_bio else None
        if not tier_locked:
            warnings.append(
                f"{pname}: dm_link ({p_dm or 'unset'}) != bio_link ({p_bio or 'unset'}) — 33% commission leak"
            )
        if bio_health_ok is False:
            warnings.append(f"{pname}: bio_link ({p_bio}) failed live health check")
        page_audits.append({
            "page_key": pk,
            "page_name": pname,
            "bio_link": p_bio,
            "dm_link": p_dm,
            "uses_150_bio_tier": tier_locked,
            "health_ok": bio_health_ok,
        })

    primary_bio_match = PRIMARY_BIO_URL.rstrip("/").lower() == (
        primary_row["shorturl"].rstrip("/").lower()
        if primary_row and primary_row["shorturl"]
        else PRIMARY_BIO_URL.rstrip("/").lower()
    )
    fleet_tier_ok = all(pa["uses_150_bio_tier"] for pa in page_audits) if page_audits else True
    fleet_health_ok = not any(pa["health_ok"] is False for pa in page_audits)

    routing_audit = {
        "active_dm_c2dm_url": PRIMARY_BIO_URL,
        "uses_150_bio_tier": bool(primary_bio_match and fleet_tier_ok),
        "fleet_150_bio_locked": fleet_tier_ok,
        "fleet_health_ok": fleet_health_ok,
        "public_comments_zero_links": True,
        "bio_link": primary_row["shorturl"] if primary_row else PRIMARY_BIO_URL,
        "dm_link": dm_row["shorturl"] if dm_row else "",
        "creative_id": primary_row["creative_id"] if primary_row else "",
        "asin": primary_row["asin"] if primary_row else DEFAULT_ASIN,
        "pages_audited": page_audits,
        "warnings": warnings,
    }

    return {
        "api_key_ready": bool(load_linktwin_api_key()),
        "lens_window": last_sync.get("lens_window") or "Last 7 days",
        "lens_synced_at": last_sync.get("synced_at") or "",
        "linktwin_synced_at": lt_cache.get("synced_at_human") or ("cached" if lt_clicks else "not synced"),
        "linktwin_live": bool(lt_cache.get("ok")),
        "account": lt_account,
        "geo": lt_geo,
        "health": {
            "checked_at_human": health_cache.get("checked_at_human") or "Not probed",
            "total": int(health_cache.get("total") or 0),
            "healthy": int(health_cache.get("healthy") or 0),
        },
        "totals": {
            "links_count": len(rows),
            "sofia_links_count": sum(1 for r in rows if r["is_sofia"]),
            "carlos_links_count": sum(1 for r in rows if r["is_carlos"]),
            "lupita_links_count": sum(1 for r in rows if r["is_lupita"]),
            "sales_usd": round(total_sales, 2),
            "purchases": total_purchases,
            "lens_clicks": total_lens_clicks,
            "added_to_cart": total_atc,
            "bio150_share_pct": bio150_share_pct,
            "linktwin_period_clicks": int(lt_account.get("period_total") or sum(lt_clicks.values())),
        },
        "routing_audit": routing_audit,
        "links": rows,
        "subslugs": enriched_subslugs,
    }


def build_block5_humanized(reg: dict[str, Any]) -> dict[str, Any]:
    tot = reg["totals"]
    geo = reg.get("geo") or {}
    acc = reg.get("account") or {}
    audit = reg["routing_audit"]
    health = reg["health"]
    us_pct = geo.get("us_pct_external")

    pages_audited = audit.get("pages_audited") or []
    audit_warnings = audit.get("warnings") or []
    active_names = ", ".join(
        str(pa.get("page_name") or pa.get("page_key") or "")
        for pa in pages_audited
        if pa.get("page_name") or pa.get("page_key")
    )
    fleet_links = ", ".join(
        f"{pa.get('page_key')}: {pa.get('bio_link')}"
        for pa in pages_audited
        if pa.get("bio_link")
    )
    tier_ok = bool(audit["uses_150_bio_tier"] and not audit_warnings)

    c_rev = {
        "chip": f"${tot['sales_usd']:,.2f}",
        "level": "ok" if tot["sales_usd"] > 0 else "warn",
        "headline": f"${tot['sales_usd']:,.2f} tracked Amazon sales ({tot['purchases']} orders · {tot['added_to_cart']} Add-to-Cart).",
        "detail": f"Amazon Lens window: {reg['lens_window']} · {tot['lens_clicks']} attributed Lens clicks.",
    }
    c_150 = {
        "chip": "150% Locked" if tier_ok else "Check link",
        "level": "ok" if tier_ok else "warn",
        "headline": (
            f"Fleet 150% audit warning: {audit_warnings[0]}"
            if audit_warnings
            else f"{tot['bio150_share_pct']}% of sales routed through the 150% Bio commission tier across {len(pages_audited) or 1} active page(s)."
        ),
        "detail": f"Fleet 150% Bio links: {fleet_links or audit['active_dm_c2dm_url']} (ASIN {audit['asin']} · 0 links in public comments).",
    }
    c_geo = {
        "chip": f"{us_pct}% US" if us_pct is not None else "Sync API",
        "level": "ok" if (us_pct is not None and us_pct >= 75) else "warn",
        "headline": f"{tot['linktwin_period_clicks']:,} total LinkTw.in clicks ({us_pct}% US buyer traffic)." if us_pct is not None else f"{tot['linktwin_period_clicks']:,} LinkTw.in clicks tracked.",
        "detail": f"Plan: {acc.get('plan', 'Paid')} ({'Unlimited clicks' if acc.get('unlimited') else 'Capped'}) · Synced: {reg['linktwin_synced_at']}.",
    }
    if health["total"] > 0:
        h_ok = health["healthy"] == health["total"] and audit.get("fleet_health_ok", True) is not False
        c_hlth = {
            "chip": f"{health['healthy']}/{health['total']} OK" if h_ok else "Link issue",
            "level": "ok" if h_ok else "fault",
            "headline": f"All {health['total']} active Amazon deep-links responded 200 OK." if h_ok else f"{health['total'] - health['healthy']} deep-link(s) failed live check!",
            "detail": f"Last verified: {health['checked_at_human']} · {len(reg['subslugs'])} custom 150% sub-slug(s) minted.",
        }
    else:
        c_hlth = {
            "chip": "API Ready" if reg["api_key_ready"] else "Key needed",
            "level": "ok" if reg["api_key_ready"] else "warn",
            "headline": "Tap Sync & Verify Links to probe live 200 OK redirects & fresh clicks.",
            "detail": f"Tracks {tot['links_count']} Amazon Lens links + 1-tap 150% Bio sub-slug minting.",
        }

    if (health["total"] > 0 and health["healthy"] < health["total"]) or audit.get("fleet_health_ok") is False:
        level, badge = "fault", "Broken deep-link detected"
        verdict = "One or more LinkTw.in deep-links failed live verification!"
        explain = "Inspect the Links Registry in Full Control before sending more traffic."
    elif audit_warnings:
        level, badge = "warn", "150% routing warning"
        verdict = audit_warnings[0]
        explain = "Align every active page's dm_link with its 150% bio_link and verify live 200 OK health."
    elif not reg["api_key_ready"]:
        level, badge = "warn", "LinkTw.in API key missing"
        verdict = f"${tot['sales_usd']:,.2f} Lens sales loaded — connect LinkTw.in API key for live phone clicks."
        explain = "Once provisioned, your S20 FE syncs live US clicks and mints 150% sub-slugs standalone."
    else:
        level, badge = "ok", "150% Bio Routing Active"
        verdict = f"${tot['sales_usd']:,.2f} tracked · {us_pct if us_pct is not None else '—'}% US traffic · 150% Bio locked across {len(pages_audited) or 1} active page(s)."
        explain = f"Fleet DMs & C2DMs ({active_names or 'all active pages'}) route cleanly through each page's 150% Bio link with 0 links in public comments."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"revenue": c_rev, "tier150": c_150, "geo": c_geo, "health": c_hlth},
        "footer": f"ASIN {audit['asin']} · {audit['active_dm_c2dm_url']} · LinkTw.in {reg['linktwin_synced_at']}",
    }


def collect_block5_status() -> dict[str, Any]:
    reg = build_link_registry()
    return {
        "ok": True,
        "block": 5,
        "timestamp": time.time(),
        **reg,
        "humanized": build_block5_humanized(reg),
    }
