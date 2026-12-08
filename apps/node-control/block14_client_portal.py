#!/usr/bin/env python3
"""
block14_client_portal.py — Block 14: Isolated Minimalist Client Portal Backend

Provides a strictly isolated, multi-client workspace backend for brand partners
(seeded first with Rootation across Phone #1 + Phone #2) covering:
  1. Workspace Registry & Cryptographic Token Isolation (zero access to operator APIs).
  2. Live Multi-Node Client Telemetry Aggregator (strict allowlist sanitizer:
     Views, Engagement, Clicks, Add-to-Cart, Orders, Gross Sales — zero internal
     operator diagnostics, breakers, credits, or commission splits).
  3. Persistent Video & Creative Feedback / Notes Threads (linked to specific Reels,
     Accounts, Inspiration videos, or General Direction, with Studio replies).
  4. Curated Visual Inspiration Feed ("التغذية البصرية" — 100 verified niche buzz
     short-form videos with server-persisted bookmarks and 1-tap "Request similar").
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import block8_insights
import node_platform
import pages_registry

APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(APP_DIR / "data")))

WORKSPACES_FILE = DATA_DIR / "client_workspaces.json"
PEER_CACHE_FILE = DATA_DIR / "client_peer_cache.json"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
VALID_CATEGORIES = ("revision", "direction", "concept", "priority")
VALID_STATUSES = ("open", "in_progress", "resolved")
VALID_TARGET_TYPES = ("reel", "account", "inspiration", "general")

_LOCK = threading.RLock()
_PEER_MEM_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_PEER_CACHE_TTL_SEC = 45.0

KNOWN_AVATAR_KEYS = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")


def _clean_slug(raw: str) -> str:
    s = (raw or "rootation").strip().lower()
    if SLUG_RE.match(s):
        return s
    return ""


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return default


def _write_json(path: Path, data: Any, *, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    if private:
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
    tmp.replace(path)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _default_peer_nodes_for_host() -> list[dict[str, str]]:
    """
    Determine read-only peer nodes to aggregate for the Rootation workspace.
    - Override via CLIENT_PORTAL_PEERS='[{"label":"Wave 2","urls":["http://100.110.43.26:19840","https://..."]}]'
    - On Phone #1 (s20fe): aggregate Phone #2 (Redmi 13C) over Tailscale / Funnel.
    - On Phone #2 (redmi13c): local only (avoids reverse loops; Phone #1 hosts unified portal).
    - On Mac/PC local preview: aggregate BOTH Phone #1 and Phone #2 live!
    """
    env_raw = (os.environ.get("CLIENT_PORTAL_PEERS") or "").strip()
    if env_raw:
        try:
            parsed = json.loads(env_raw)
            if isinstance(parsed, list):
                return [p for p in parsed if isinstance(p, dict) and p.get("urls")]
        except Exception:
            pass

    node_id = (os.environ.get("NODE_CONTROL_NODE_ID") or "").strip().lower()
    if "phone2" in node_id or "redmi" in node_id or os.environ.get("NODE_CONTROL_CUSTOM_ROSTER") == "1":
        return []
    if node_platform.IS_ANDROID:
        return [
            {
                "node_id": "phone2",
                "label": "Wave 2",
                "urls": [
                    "http://100.110.43.26:19840",
                    "https://jazolino-phone2.taile2f93c.ts.net/node-control",
                ],
            }
        ]
    # Mac / PC local preview: pull both live Android phones seamlessly
    return [
        {
            "node_id": "phone1",
            "label": "Wave 1",
            "urls": [
                "https://jazolino-pocket.taile2f93c.ts.net/node-control",
                "http://100.93.247.46:19840",
            ],
        },
        {
            "node_id": "phone2",
            "label": "Wave 2",
            "urls": [
                "https://jazolino-phone2.taile2f93c.ts.net/node-control",
                "http://100.110.43.26:19840",
            ],
        },
    ]


def _default_workspaces() -> dict[str, dict[str, Any]]:
    env_tok = (os.environ.get("CLIENT_PORTAL_ROOTATION_TOKEN") or "").strip()
    token = env_tok if len(env_tok) >= 16 else secrets.token_urlsafe(24)
    return {
        "rootation": {
            "slug": "rootation",
            "brand_name": "Rootation",
            "subtitle": "Berberine Gummies",
            "niche": "Wellness, Berberine & US-Hispanic Metabolic UGC",
            "token": token,
            "inspiration_file": "inspiration_rootation.json",
            "visible_metrics": ["views", "engagement", "clicks", "atc", "orders", "sales_usd"],
            "include_local": node_platform.IS_ANDROID,
            "peer_nodes": _default_peer_nodes_for_host(),
            "created_at": _now_iso(),
        }
    }


def load_workspaces(workspaces_file: Path | None = None) -> dict[str, dict[str, Any]]:
    wf = workspaces_file or WORKSPACES_FILE
    with _LOCK:
        data = _read_json(wf, None)
        if not isinstance(data, dict) or not data:
            data = _default_workspaces()
            _write_json(wf, data, private=True)
        # Allow env token override for synced fleet deployments
        env_tok = (os.environ.get("CLIENT_PORTAL_ROOTATION_TOKEN") or "").strip()
        if env_tok and len(env_tok) >= 16 and "rootation" in data:
            if data["rootation"].get("token") != env_tok:
                data["rootation"]["token"] = env_tok
                _write_json(wf, data, private=True)
        return data


def save_workspaces(workspaces: dict[str, dict[str, Any]], workspaces_file: Path | None = None) -> None:
    with _LOCK:
        _write_json(workspaces_file or WORKSPACES_FILE, workspaces, private=True)


def get_workspace(slug: str, workspaces_file: Path | None = None) -> dict[str, Any] | None:
    clean = _clean_slug(slug)
    if not clean:
        return None
    ws = load_workspaces(workspaces_file).get(clean)
    return dict(ws) if isinstance(ws, dict) else None


def upsert_workspace(
    *,
    slug: str,
    brand_name: str,
    subtitle: str = "",
    niche: str = "",
    token: str = "",
    peer_nodes: list[dict[str, Any]] | None = None,
    include_local: bool = True,
    workspaces_file: Path | None = None,
) -> dict[str, Any]:
    clean = _clean_slug(slug)
    if not clean:
        return {"ok": False, "error": "Invalid workspace slug (2-40 lowercase alphanumeric/-/_)"}
    bn = (brand_name or "").strip()[:80]
    if not bn:
        return {"ok": False, "error": "Brand name is required"}
    with _LOCK:
        all_ws = load_workspaces(workspaces_file)
        existing = all_ws.get(clean) or {}
        tok = (token or existing.get("token") or secrets.token_urlsafe(24)).strip()
        rec = {
            "slug": clean,
            "brand_name": bn,
            "subtitle": (subtitle or existing.get("subtitle") or "Social Commerce Portal").strip()[:100],
            "niche": (niche or existing.get("niche") or "Short-Form Social Commerce").strip()[:120],
            "token": tok,
            "inspiration_file": existing.get("inspiration_file") or f"inspiration_{clean}.json",
            "visible_metrics": existing.get("visible_metrics") or ["views", "engagement", "clicks", "atc", "orders", "sales_usd"],
            "include_local": bool(include_local),
            "peer_nodes": peer_nodes if peer_nodes is not None else existing.get("peer_nodes", []),
            "created_at": existing.get("created_at") or _now_iso(),
        }
        all_ws[clean] = rec
        save_workspaces(all_ws, workspaces_file)
    return {"ok": True, "workspace": _public_workspace_meta(rec), "token": tok}


def verify_client_token(slug: str, token: str, workspaces_file: Path | None = None) -> dict[str, Any] | None:
    """Verify a client portal token in constant time. Returns workspace dict or None."""
    ws = get_workspace(slug, workspaces_file)
    if not ws:
        return None
    expected = str(ws.get("token") or "")
    provided = str(token or "").strip()
    if not expected or not provided:
        return None
    if not hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8")):
        return None
    return ws


def _public_workspace_meta(ws: dict[str, Any]) -> dict[str, Any]:
    """Strip token and internal peer URLs before returning workspace metadata to the browser."""
    return {
        "slug": ws.get("slug", "rootation"),
        "brand_name": ws.get("brand_name", "Rootation"),
        "subtitle": ws.get("subtitle", ""),
        "niche": ws.get("niche", ""),
        "visible_metrics": list(ws.get("visible_metrics") or ["views", "engagement", "clicks", "atc", "orders", "sales_usd"]),
    }


# ---------------------------------------------------------------------------
# Strict Client-Safe Telemetry Sanitizer & Multi-Node Aggregator
# ---------------------------------------------------------------------------

def _safe_int(val: Any) -> int:
    try:
        return int(round(float(val or 0)))
    except Exception:
        return 0


def _safe_float(val: Any, digits: int = 2) -> float | None:
    if val is None or val == "":
        return None
    try:
        return round(float(val), digits)
    except Exception:
        return None


def _short_audience(raw: str) -> str:
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not text:
        return "US Wellness Audience"
    text = re.sub(r"\([^)]*tone[^)]*\)", "", text, flags=re.I).strip()
    text = re.sub(r"^(?:Crazy\s+)?Viral\s+(?:Crazy\s+)?Lab\s*[·—-]\s*", "", text, flags=re.I).strip()
    text = re.sub(r"\s*·\s*", ", ", text).strip()
    return text[:64]


def _client_stage(views: int, reels_count: int, orders: int) -> str:
    if orders >= 5 or views >= 100_000:
        return "Leading"
    if views >= 5_000 or reels_count >= 5:
        return "Growing"
    if views > 0 or reels_count > 0:
        return "Active"
    return "New Launch"


def _avatar_path(page_key: str) -> str:
    pk = (page_key or "").strip().lower()
    if pk in KNOWN_AVATAR_KEYS:
        return f"static/client/avatars/{pk}.jpg"
    return ""


def _make_reel_id(page_key: str, published: str, caption: str) -> str:
    raw = f"{(page_key or '').strip().lower()}|{(published or '').strip()}|{(caption or '').strip()[:48]}"
    return "reel_" + hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:12]


def collect_local_client_snapshot(
    *,
    b8_override: dict[str, Any] | None = None,
    pages_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Collect and strictly sanitize THIS node's client-facing telemetry.
    Never recurses to peers and never exposes operator/internal metrics.
    """
    b8 = b8_override if isinstance(b8_override, dict) else block8_insights.collect_block8_status()
    pages = pages_override if isinstance(pages_override, list) else pages_registry.load_pages()
    page_meta = {str(p.get("page_key") or "").lower(): p for p in pages if isinstance(p, dict)}

    funnel = b8.get("funnel") if isinstance(b8.get("funnel"), dict) else {}
    meta = b8.get("meta") if isinstance(b8.get("meta"), dict) else {}
    raw_accounts = b8.get("per_account") if isinstance(b8.get("per_account"), list) else []
    raw_reels = b8.get("top_reels") if isinstance(b8.get("top_reels"), list) else []
    raw_trend = b8.get("trend_points") if isinstance(b8.get("trend_points"), list) else []

    # Count reels per page_key
    reels_by_page: dict[str, int] = {}
    reels_clean: list[dict[str, Any]] = []
    for r in raw_reels:
        if not isinstance(r, dict):
            continue
        pk = str(r.get("page_key") or "").strip().lower()
        account_name = str(r.get("page") or page_meta.get(pk, {}).get("page_name") or pk or "Account").strip()
        caption = re.sub(r"\s+", " ", str(r.get("caption") or "")).strip()
        published = str(r.get("published") or "").strip()
        rid = _make_reel_id(pk, published, caption)
        reels_by_page[pk] = reels_by_page.get(pk, 0) + 1
        reels_clean.append(
            {
                "reel_id": rid,
                "page_key": pk,
                "account_name": account_name,
                "avatar_path": _avatar_path(pk),
                "caption": caption[:200],
                "published": published,
                "views": _safe_int(r.get("views")),
                "viewers": _safe_int(r.get("viewers")),
                "hold_3s_pct": _safe_float(r.get("hold_3s_pct"), 1),
                "avg_watch_sec": _safe_float(r.get("avg_watch_sec"), 1),
                "likes": _safe_int(r.get("likes")),
                "comments": _safe_int(r.get("comments")),
                "shares": _safe_int(r.get("shares")),
                "saves": _safe_int(r.get("saves")),
                "engagement_rate_pct": _safe_float(r.get("engagement_rate_pct"), 2),
            }
        )

    accounts_clean: list[dict[str, Any]] = []
    seen_pks: set[str] = set()
    for acc in raw_accounts:
        if not isinstance(acc, dict):
            continue
        pk = str(acc.get("page_key") or "").strip().lower()
        if not pk or pk in seen_pks:
            continue
        if not acc.get("enabled", True):
            continue
        seen_pks.add(pk)
        views = _safe_int(acc.get("views"))
        views_3s = _safe_int(acc.get("views_3s"))
        clicks = max(_safe_int(acc.get("lens_clicks")), _safe_int(acc.get("linktwin_clicks")))
        atc = _safe_int(acc.get("atc"))
        orders = _safe_int(acc.get("orders"))
        sales_usd = round(float(acc.get("sales_usd") or 0.0), 2)
        rc = reels_by_page.get(pk, 0)
        accounts_clean.append(
            {
                "page_key": pk,
                "name": str(acc.get("page_name") or page_meta.get(pk, {}).get("page_name") or pk).strip(),
                "avatar_path": _avatar_path(pk),
                "audience": _short_audience(str(acc.get("audience") or page_meta.get(pk, {}).get("audience") or "")),
                "stage": _client_stage(views, rc, orders),
                "active": True,
                "views": views,
                "viewers": _safe_int(acc.get("viewers")),
                "views_3s": views_3s,
                "hold_3s_pct": _safe_float(acc.get("hold_3s_pct"), 1),
                "watch_time": str(acc.get("watch_time") or "0s"),
                "follows": _safe_int(acc.get("follows")),
                "visits": _safe_int(acc.get("visits")),
                "interactions": _safe_int(acc.get("interactions")),
                "engagement_rate_pct": _safe_float(acc.get("engagement_rate_pct"), 2),
                "clicks": clicks,
                "atc": atc,
                "orders": orders,
                "sales_usd": sales_usd,
                "reels_count": rc,
                "bio_link": str(acc.get("bio_link") or page_meta.get(pk, {}).get("bio_link") or ""),
            }
        )

    # Ensure any enabled page in pages_registry not yet in per_account still appears cleanly
    for p in pages:
        if not isinstance(p, dict) or not p.get("enabled", False):
            continue
        pk = str(p.get("page_key") or "").strip().lower()
        if not pk or pk in seen_pks:
            continue
        seen_pks.add(pk)
        rc = reels_by_page.get(pk, 0)
        accounts_clean.append(
            {
                "page_key": pk,
                "name": str(p.get("page_name") or pk).strip(),
                "avatar_path": _avatar_path(pk),
                "audience": _short_audience(str(p.get("audience") or "")),
                "stage": _client_stage(0, rc, 0),
                "active": True,
                "views": 0,
                "viewers": 0,
                "views_3s": 0,
                "hold_3s_pct": None,
                "watch_time": "0s",
                "follows": 0,
                "visits": 0,
                "interactions": 0,
                "engagement_rate_pct": None,
                "clicks": 0,
                "atc": 0,
                "orders": 0,
                "sales_usd": 0.0,
                "reels_count": rc,
                "bio_link": str(p.get("bio_link") or ""),
            }
        )

    trend_clean: list[dict[str, Any]] = []
    for pt in raw_trend[-24:]:
        if not isinstance(pt, dict):
            continue
        trend_clean.append(
            {
                "label": str(pt.get("label") or ""),
                "views": _safe_int(pt.get("views")),
                "clicks": _safe_int(pt.get("clicks")),
                "atc": _safe_int(pt.get("atc")),
                "orders": _safe_int(pt.get("orders")),
                "sales_usd": round(float(pt.get("sales_usd") or 0.0), 2),
            }
        )

    summary_clicks = max(_safe_int(funnel.get("lens_clicks")), _safe_int(funnel.get("linktwin_clicks")))
    summary = {
        "date_range": str(meta.get("date_range") or "Last 30 days"),
        "synced_at_human": str(meta.get("synced_at_human") or time.strftime("%m-%d %H:%M", time.gmtime())),
        "views": _safe_int(funnel.get("views")),
        "viewers": _safe_int(funnel.get("viewers")),
        "views_3s": _safe_int(funnel.get("views_3s")),
        "hold_3s_pct": _safe_float(funnel.get("hold_3s_pct"), 1),
        "interactions": _safe_int(meta.get("interactions")),
        "follows": _safe_int(meta.get("follows")),
        "visits": _safe_int(funnel.get("visits")),
        "clicks": summary_clicks,
        "atc": _safe_int(funnel.get("atc")),
        "orders": _safe_int(funnel.get("orders")),
        "sales_usd": round(float(funnel.get("sales_usd") or 0.0), 2),
        "us_audience_pct": _safe_float(funnel.get("us_pct"), 1),
        "watch_time": str(meta.get("watch_time") or "0s"),
    }

    return {
        "ok": True,
        "captured_at": time.time(),
        "summary": summary,
        "accounts": accounts_clean,
        "reels": reels_clean,
        "trend": trend_clean,
    }


def _fetch_peer_snapshot(peer: dict[str, Any], slug: str, token: str, timeout: float = 4.0) -> dict[str, Any] | None:
    node_id = str(peer.get("node_id") or peer.get("label") or "peer")
    urls = peer.get("urls") or ([] if not peer.get("url") else [peer["url"]])
    now = time.time()

    with _LOCK:
        cached = _PEER_MEM_CACHE.get(f"{slug}:{node_id}")
        if cached and (now - cached[0]) < _PEER_CACHE_TTL_SEC:
            return cached[1]

    qs = urllib.parse.urlencode({"slug": slug, "token": token})
    for base in urls:
        clean_base = str(base or "").strip().rstrip("/")
        if not clean_base:
            continue
        url = f"{clean_base}/api/v1/client/peer-snapshot?{qs}"
        req = urllib.request.Request(url, headers={"Accept": "application/json", "X-Client-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if isinstance(data, dict) and data.get("ok") and isinstance(data.get("accounts"), list):
                        with _LOCK:
                            _PEER_MEM_CACHE[f"{slug}:{node_id}"] = (time.time(), data)
                            disk = _read_json(PEER_CACHE_FILE, {})
                            if not isinstance(disk, dict):
                                disk = {}
                            disk[f"{slug}:{node_id}"] = data
                            _write_json(PEER_CACHE_FILE, disk)
                        return data
        except Exception:
            continue

    # Graceful stale-while-revalidate fallback from disk cache
    disk = _read_json(PEER_CACHE_FILE, {})
    if isinstance(disk, dict) and isinstance(disk.get(f"{slug}:{node_id}"), dict):
        return disk[f"{slug}:{node_id}"]
    return None


def merge_client_snapshots(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge local + peer sanitized client snapshots without double-counting accounts or reels."""
    accounts_map: dict[str, dict[str, Any]] = {}
    reels_map: dict[str, dict[str, Any]] = {}
    best_date_range = "Last 30 days"
    best_synced = ""
    best_watch_time = "0s"
    best_trend: list[dict[str, Any]] = []
    us_weighted_num = 0.0
    us_weighted_den = 0.0

    seen_snap_sigs: set[tuple[str, ...]] = set()
    unique_snapshots: list[dict[str, Any]] = []
    for snap in snapshots:
        if not isinstance(snap, dict):
            continue
        pks = tuple(sorted(str(a.get("page_key") or "").lower() for a in (snap.get("accounts") or []) if isinstance(a, dict) and a.get("page_key")))
        if pks and pks in seen_snap_sigs:
            continue
        if pks:
            seen_snap_sigs.add(pks)
        unique_snapshots.append(snap)

    for snap in unique_snapshots:
        s = snap.get("summary") if isinstance(snap.get("summary"), dict) else {}
        if s.get("date_range") and len(str(s["date_range"])) > len(best_date_range):
            best_date_range = str(s["date_range"])
        if s.get("synced_at_human") and str(s["synced_at_human"]) > best_synced:
            best_synced = str(s["synced_at_human"])
        if s.get("watch_time") and s.get("watch_time") != "0s" and best_watch_time == "0s":
            best_watch_time = str(s["watch_time"])
        if s.get("us_audience_pct") is not None and _safe_int(s.get("views")) > 0:
            w = max(1, _safe_int(s.get("views")))
            us_weighted_num += float(s["us_audience_pct"]) * w
            us_weighted_den += w
        tr = snap.get("trend") if isinstance(snap.get("trend"), list) else []
        if len(tr) > len(best_trend):
            best_trend = tr

        for acc in snap.get("accounts") or []:
            if not isinstance(acc, dict):
                continue
            pk = str(acc.get("page_key") or "").lower()
            if not pk:
                continue
            prev = accounts_map.get(pk)
            if prev is None or _safe_int(acc.get("views")) > _safe_int(prev.get("views")):
                accounts_map[pk] = dict(acc)

        for r in snap.get("reels") or []:
            if not isinstance(r, dict):
                continue
            rid = str(r.get("reel_id") or "")
            if not rid:
                continue
            prev = reels_map.get(rid)
            if prev is None or _safe_int(r.get("views")) > _safe_int(prev.get("views")):
                reels_map[rid] = dict(r)

    accounts = sorted(
        accounts_map.values(),
        key=lambda a: (_safe_int(a.get("views")), _safe_int(a.get("reels_count")), a.get("name", "")),
        reverse=True,
    )
    reels = sorted(reels_map.values(), key=lambda r: _safe_int(r.get("views")), reverse=True)

    # Recompute unified totals from deduplicated accounts (falling back to snapshot summary if higher)
    acc_views = sum(_safe_int(a.get("views")) for a in accounts)
    acc_viewers = sum(_safe_int(a.get("viewers")) for a in accounts)
    acc_views_3s = sum(_safe_int(a.get("views_3s")) for a in accounts)
    acc_interactions = sum(_safe_int(a.get("interactions")) for a in accounts)
    acc_follows = sum(_safe_int(a.get("follows")) for a in accounts)
    acc_visits = sum(_safe_int(a.get("visits")) for a in accounts)
    acc_clicks = sum(_safe_int(a.get("clicks")) for a in accounts)
    acc_atc = sum(_safe_int(a.get("atc")) for a in accounts)
    acc_orders = sum(_safe_int(a.get("orders")) for a in accounts)
    acc_sales = round(sum(float(a.get("sales_usd") or 0.0) for a in accounts), 2)

    snap_views = sum(_safe_int((sn.get("summary") or {}).get("views")) for sn in unique_snapshots)
    snap_clicks = sum(_safe_int((sn.get("summary") or {}).get("clicks")) for sn in unique_snapshots)
    snap_atc = sum(_safe_int((sn.get("summary") or {}).get("atc")) for sn in unique_snapshots)
    snap_orders = sum(_safe_int((sn.get("summary") or {}).get("orders")) for sn in unique_snapshots)
    snap_sales = round(sum(float((sn.get("summary") or {}).get("sales_usd") or 0.0) for sn in unique_snapshots), 2)
    snap_views_3s = sum(_safe_int((sn.get("summary") or {}).get("views_3s")) for sn in unique_snapshots)
    snap_interactions = sum(_safe_int((sn.get("summary") or {}).get("interactions")) for sn in unique_snapshots)

    total_views = max(acc_views, snap_views)
    total_views_3s = max(acc_views_3s, snap_views_3s)
    total_interactions = max(acc_interactions, snap_interactions)
    total_clicks = max(acc_clicks, snap_clicks)
    total_atc = max(acc_atc, snap_atc)
    total_orders = max(acc_orders, snap_orders)
    total_sales = max(acc_sales, snap_sales)

    hold_pct = round((total_views_3s / total_views) * 100.0, 1) if total_views > 0 and total_views_3s > 0 else None
    eng_pct = round((total_interactions / total_views) * 100.0, 2) if total_views > 0 and total_interactions > 0 else None
    us_pct = round(us_weighted_num / us_weighted_den, 1) if us_weighted_den > 0 else None

    return {
        "summary": {
            "date_range": best_date_range,
            "synced_at_human": best_synced or time.strftime("%m-%d %H:%M", time.gmtime()),
            "active_accounts": len(accounts),
            "total_reels": len(reels),
            "views": total_views,
            "viewers": acc_viewers,
            "hold_3s_pct": hold_pct,
            "interactions": total_interactions,
            "engagement_rate_pct": eng_pct,
            "follows": acc_follows,
            "visits": acc_visits,
            "clicks": total_clicks,
            "atc": total_atc,
            "orders": total_orders,
            "sales_usd": total_sales,
            "us_audience_pct": us_pct,
            "watch_time": best_watch_time,
        },
        "accounts": accounts,
        "reels": reels,
        "trend": best_trend,
    }


def collect_client_session(ws: dict[str, Any], *, data_dir: Path | None = None) -> dict[str, Any]:
    """Aggregate local + peer snapshots for a verified client workspace."""
    snapshots: list[dict[str, Any]] = []
    if ws.get("include_local", True):
        try:
            snapshots.append(collect_local_client_snapshot())
        except Exception:
            pass

    peers = ws.get("peer_nodes") if isinstance(ws.get("peer_nodes"), list) else []
    slug = str(ws.get("slug") or "rootation")
    tok = str(ws.get("token") or "")
    if peers:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(peers))) as ex:
            futs = [ex.submit(_fetch_peer_snapshot, p, slug, tok) for p in peers]
            for f in futs:
                try:
                    res = f.result(timeout=5.0)
                    if isinstance(res, dict) and res.get("ok"):
                        snapshots.append(res)
                except Exception:
                    pass

    merged = merge_client_snapshots(snapshots)
    # Annotate reels with attached notes count
    notes = load_notes(slug, data_dir=data_dir)
    reel_note_counts: dict[str, int] = {}
    for n in notes:
        if n.get("target_type") == "reel" and n.get("target_id"):
            tid = str(n["target_id"])
            reel_note_counts[tid] = reel_note_counts.get(tid, 0) + 1
    for r in merged["reels"]:
        r["notes_count"] = reel_note_counts.get(r["reel_id"], 0)
    return merged


# ---------------------------------------------------------------------------
# Client Feedback & Notes Persistence
# ---------------------------------------------------------------------------

def _notes_path(slug: str, data_dir: Path | None = None) -> Path:
    base = data_dir or DATA_DIR
    return base / f"client_notes_{_clean_slug(slug) or 'rootation'}.json"


def _bookmarks_path(slug: str, data_dir: Path | None = None) -> Path:
    base = data_dir or DATA_DIR
    return base / f"client_bookmarks_{_clean_slug(slug) or 'rootation'}.json"


def load_notes(slug: str, *, data_dir: Path | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        items = _read_json(_notes_path(slug, data_dir), [])
        return items if isinstance(items, list) else []


def create_note(
    *,
    slug: str,
    body: str,
    author_name: str = "Client Team",
    category: str = "revision",
    target_type: str = "general",
    target_id: str = "",
    target_label: str = "",
    target_url: str = "",
    data_dir: Path | None = None,
) -> dict[str, Any]:
    clean = _clean_slug(slug)
    if not clean:
        return {"ok": False, "error": "Invalid workspace"}
    text = (body or "").strip()
    if len(text) < 2:
        return {"ok": False, "error": "Please write a note before saving"}
    if len(text) > 2000:
        text = text[:2000]

    cat = category if category in VALID_CATEGORIES else "revision"
    ttype = target_type if target_type in VALID_TARGET_TYPES else "general"
    author = re.sub(r"\s+", " ", (author_name or "Client Team")).strip()[:60] or "Client Team"
    t_url = (target_url or "").strip()[:300]
    if t_url and not t_url.startswith(("https://", "http://")):
        t_url = ""

    now = _now_iso()
    note = {
        "id": "note_" + secrets.token_hex(5),
        "slug": clean,
        "author_name": author,
        "category": cat,
        "status": "open",
        "target_type": ttype,
        "target_id": (target_id or "").strip()[:80],
        "target_label": re.sub(r"\s+", " ", (target_label or "")).strip()[:160],
        "target_url": t_url,
        "body": text,
        "created_at": now,
        "updated_at": now,
        "replies": [],
    }
    with _LOCK:
        notes = load_notes(clean, data_dir=data_dir)
        notes.insert(0, note)
        _write_json(_notes_path(clean, data_dir), notes)
    return {"ok": True, "note": note, "notes": notes}


def add_note_reply(
    *,
    slug: str,
    note_id: str,
    body: str,
    author_name: str = "Client Team",
    role: str = "client",
    data_dir: Path | None = None,
) -> dict[str, Any]:
    clean = _clean_slug(slug)
    text = (body or "").strip()
    if not clean or not note_id:
        return {"ok": False, "error": "Missing workspace or note_id"}
    if len(text) < 1:
        return {"ok": False, "error": "Reply cannot be empty"}
    if len(text) > 1500:
        text = text[:1500]
    safe_role = "studio" if role == "studio" else "client"
    author = re.sub(r"\s+", " ", (author_name or ("Studio Team" if safe_role == "studio" else "Client Team"))).strip()[:60]
    now = _now_iso()

    with _LOCK:
        notes = load_notes(clean, data_dir=data_dir)
        target = next((n for n in notes if n.get("id") == note_id), None)
        if not target:
            return {"ok": False, "error": "Note not found"}
        reply = {
            "id": "rep_" + secrets.token_hex(4),
            "author_name": author,
            "role": safe_role,
            "body": text,
            "created_at": now,
        }
        target.setdefault("replies", []).append(reply)
        target["updated_at"] = now
        _write_json(_notes_path(clean, data_dir), notes)
    return {"ok": True, "note": target, "reply": reply, "notes": notes}


def update_note_status(
    *,
    slug: str,
    note_id: str,
    status: str,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    clean = _clean_slug(slug)
    if status not in VALID_STATUSES:
        return {"ok": False, "error": f"Status must be one of: {', '.join(VALID_STATUSES)}"}
    with _LOCK:
        notes = load_notes(clean, data_dir=data_dir)
        target = next((n for n in notes if n.get("id") == note_id), None)
        if not target:
            return {"ok": False, "error": "Note not found"}
        target["status"] = status
        target["updated_at"] = _now_iso()
        _write_json(_notes_path(clean, data_dir), notes)
    return {"ok": True, "note": target, "notes": notes}


# ---------------------------------------------------------------------------
# Visual Inspiration Feed (100 Niche Buzz Videos) & Bookmarks
# ---------------------------------------------------------------------------

def load_bookmarks(slug: str, *, data_dir: Path | None = None) -> list[str]:
    with _LOCK:
        raw = _read_json(_bookmarks_path(slug, data_dir), [])
        if isinstance(raw, list):
            return [str(x) for x in raw if isinstance(x, str)]
        return []


def toggle_bookmark(slug: str, video_id: str, *, data_dir: Path | None = None) -> dict[str, Any]:
    clean = _clean_slug(slug)
    vid = (video_id or "").strip()[:64]
    if not clean or not vid:
        return {"ok": False, "error": "Invalid workspace or video_id"}
    with _LOCK:
        marks = load_bookmarks(clean, data_dir=data_dir)
        if vid in marks:
            marks = [m for m in marks if m != vid]
            saved = False
        else:
            marks.insert(0, vid)
            saved = True
        _write_json(_bookmarks_path(clean, data_dir), marks)
    return {"ok": True, "video_id": vid, "saved": saved, "bookmarks": marks}


def load_inspiration_feed(
    ws: dict[str, Any],
    *,
    category: str = "all",
    lang: str = "all",
    query: str = "",
    saved_only: bool = False,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    slug = str(ws.get("slug") or "rootation")
    fname = Path(str(ws.get("inspiration_file") or f"inspiration_{slug}.json")).name
    base_data = data_dir or DATA_DIR
    custom_path = base_data / fname
    asset_path = ASSETS_DIR / fname
    fallback_path = ASSETS_DIR / "inspiration_rootation.json"

    raw = None
    for cand in (custom_path, asset_path, fallback_path):
        if cand.is_file():
            raw = _read_json(cand, None)
            if isinstance(raw, dict) and isinstance(raw.get("videos"), list):
                break
    if not isinstance(raw, dict):
        raw = {"niche": ws.get("niche", ""), "updated_at": _now_iso(), "categories": [], "videos": []}

    bookmarks = set(load_bookmarks(slug, data_dir=data_dir))
    notes = load_notes(slug, data_dir=data_dir)
    insp_notes_count: dict[str, int] = {}
    for n in notes:
        if n.get("target_type") == "inspiration" and n.get("target_id"):
            tid = str(n["target_id"])
            insp_notes_count[tid] = insp_notes_count.get(tid, 0) + 1

    all_videos = raw.get("videos") or []
    cat_counts: dict[str, int] = {"all": len(all_videos)}
    lang_counts: dict[str, int] = {"all": len(all_videos), "EN": 0, "ES": 0}
    for v in all_videos:
        ck = str(v.get("category") or "")
        if ck:
            cat_counts[ck] = cat_counts.get(ck, 0) + 1
        lg = str(v.get("language") or "EN").upper()
        lang_counts[lg] = lang_counts.get(lg, 0) + 1

    cat_f = (category or "all").strip().lower()
    lang_f = (lang or "all").strip().upper()
    q_f = (query or "").strip().lower()

    filtered: list[dict[str, Any]] = []
    for v in all_videos:
        vid = str(v.get("id") or v.get("video_id") or "")
        is_saved = vid in bookmarks
        if saved_only and not is_saved:
            continue
        if cat_f and cat_f != "all" and str(v.get("category") or "").lower() != cat_f:
            continue
        if lang_f and lang_f != "ALL" and str(v.get("language") or "").upper() != lang_f:
            continue
        if q_f:
            hay = f"{v.get('hook', '')} {v.get('title', '')} {v.get('creator', '')} {v.get('category_label', '')} {v.get('why_it_works', '')}".lower()
            if q_f not in hay:
                continue
        item = dict(v)
        item["saved"] = is_saved
        item["notes_count"] = insp_notes_count.get(vid, 0)
        filtered.append(item)

    cats_with_counts = []
    for c in raw.get("categories") or []:
        ck = str(c.get("key") or "")
        cats_with_counts.append({
            "key": ck,
            "label": str(c.get("label") or ck),
            "count": cat_counts.get(ck, 0),
        })

    return {
        "ok": True,
        "niche": str(raw.get("niche") or ws.get("niche") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
        "total_count": len(all_videos),
        "filtered_count": len(filtered),
        "saved_count": len(bookmarks),
        "categories": cats_with_counts,
        "lang_counts": lang_counts,
        "videos": filtered,
    }


def collect_client_bootstrap(ws: dict[str, Any], *, data_dir: Path | None = None) -> dict[str, Any]:
    """Single fast bootstrap response for initial Client Portal render."""
    slug = str(ws.get("slug") or "rootation")
    session = collect_client_session(ws, data_dir=data_dir)
    notes = load_notes(slug, data_dir=data_dir)
    bookmarks = load_bookmarks(slug, data_dir=data_dir)
    insp = load_inspiration_feed(ws, data_dir=data_dir)
    open_notes = sum(1 for n in notes if n.get("status") != "resolved")
    return {
        "ok": True,
        "workspace": _public_workspace_meta(ws),
        "session": session,
        "notes": notes,
        "open_notes_count": open_notes,
        "bookmarks": bookmarks,
        "inspiration_meta": {
            "niche": insp["niche"],
            "total_count": insp["total_count"],
            "saved_count": insp["saved_count"],
            "categories": insp["categories"],
            "lang_counts": insp["lang_counts"],
            "updated_at": insp["updated_at"],
        },
    }


def collect_operator_portal_summary(
    *,
    base_url: str = "",
    workspaces_file: Path | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Operator-only view listing all client workspaces, share links, and open client notes."""
    all_ws = load_workspaces(workspaces_file)
    base = (base_url or "").rstrip("/")
    rows = []
    for slug, ws in all_ws.items():
        notes = load_notes(slug, data_dir=data_dir)
        open_cnt = sum(1 for n in notes if n.get("status") != "resolved")
        tok = str(ws.get("token") or "")
        share_path = f"/client/{slug}?token={tok}"
        rows.append(
            {
                "slug": slug,
                "brand_name": ws.get("brand_name"),
                "subtitle": ws.get("subtitle"),
                "niche": ws.get("niche"),
                "share_path": share_path,
                "share_url": f"{base}{share_path}" if base else share_path,
                "total_notes": len(notes),
                "open_notes": open_cnt,
                "recent_notes": notes[:10],
            }
        )
    return {"ok": True, "workspaces": rows}
