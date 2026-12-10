#!/usr/bin/env python3
"""
block8_insights.py — Block 8: Unified On-Phone Insights & Telemetry Sync

Runs 100% standalone on the Galaxy S20 FE. Unifies ALL revenue and audience signals into ONE
real-time conversion funnel & SQLite time-series ledger:
  1. Live Meta Business Suite Insights Overview scraped directly from Android Brave (:19827)
     under shared block3_closer._BRAVE_LOCK (Views, Viewers, 3s Hold %, Watch Time, Net Follows,
     Page Visits, Interactions, Conversations, Response Rate).
  2. Live Paid LinkTw.in API telemetry (clicks, US external %, top US cities).
  3. Amazon Lens attribution (sales_usd, purchases, clicks, Add-to-Cart, 150% Bio share).
  4. On-phone Operations telemetry (Block 3 DMs, Block 4 Public/C2DM, Buyer Memory dossiers, Block 7 Publishes).
  5. Per-Reel Top Performers table (views, 3s hold %, avg watch sec, likes, comments, shares, saves).
  6. 3-hour staggered auto-sync daemon + SQLite `telemetry_snapshots` history with deltas.
"""
from __future__ import annotations

import datetime
import json
import math
import os
import re
import sqlite3
import statistics
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import block3_closer
import block4_comments
import block5_links
import block6_factory
import block7_publisher
import buyer_memory
import pages_registry

PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
DEFAULT_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
ROOTATION_DIR = Path(os.environ.get("ROOTATION_DIR", str(Path.home() / "rootation")))
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
LAST_SYNC_FILE = ROOTATION_DIR / "monitor" / "last_sync.json"
META_CACHE_FILE = DATA_DIR / "block8_meta_cache.json"
AUTO_CFG_FILE = DATA_DIR / "block8_config.json"

DEFAULT_CFG = {
    "auto_sync_enabled": True,
    "interval_sec": 10800,  # 3 hours (clamped 1800..43200s)
}

_SYNC_LOCK = threading.Lock()
_B8_CACHE_LOCK = threading.Lock()
_B8_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
B8_CACHE_TTL_SEC = 8.0
_SYNC_STATE: dict[str, Any] = {
    "running": False,
    "last_sync_ts": 0.0,
    "last_error": "",
    "syncs_total": 0,
}


def invalidate_block8_cache() -> None:
    with _B8_CACHE_LOCK:
        _B8_CACHE["ts"] = 0.0
        _B8_CACHE["data"] = None


def _http_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 15.0) -> tuple[bool, int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, resp.status, json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as e:
        return False, 0, str(e)[:200]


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


def parse_compact_number(raw: str) -> int:
    """Parse Meta compact counts like '594.2K', '309,655', '1.6K', '1.2M', '75' into exact ints."""
    s = (raw or "").strip().replace(",", "").upper()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([KMB])?$", s)
    if not m:
        return 0
    val = float(m.group(1))
    suf = m.group(2) or ""
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suf, 1)
    return int(round(val * mult))


def parse_pct(raw: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", raw or "")
    return round(float(m.group(1)), 1) if m else None


def _fold_gene_text(text: str) -> str:
    """Fold Unicode combining marks, collapse whitespace, and lowercase for deterministic matching."""
    raw = str(text or "")
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", raw) if not unicodedata.combining(ch)
    )
    return re.sub(r"\s+", " ", folded).strip().lower()


_META_CONTENT_UI_LABELS = frozenset({
    "boost post", "create post", "views", "reach", "published", "all", "reels",
    "posts", "stories", "see details", "view insights", "promote", "share",
    "likes", "comments", "likes and reactions", "sort", "filter", "date",
    "last 28 days", "last 7 days", "last 90 days", "export", "search",
    "content", "insights", "overview", "top content", "impressions",
    "engagement", "interactions", "saves", "shares",
})

_META_DATE_RE = re.compile(
    r"^(?:"
    r"(?:today|yesterday|hoy|ayer)(?:\s+at\s+.+|\s+\d{1,2}:\d{2}.*)?"
    r"|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|ene|abr|ago|dic)[a-z]*(?:\s+\d{2,4})?(?:\s+at\s+.+)?"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|ene|abr|ago|dic)[a-z]*\s+\d{1,2}(?:,?\s+\d{2,4})?(?:\s+at\s+.+)?"
    r"|\d{1,2}/\d{1,2}(?:/\d{2,4})?"
    r"|\d+[hdwm](?:\s+ago)?"
    r")$",
    re.IGNORECASE,
)

_META_COMPACT_METRIC_RE = re.compile(r"^\d[\d,\.]*\s*[KMBkmb]?$")


def _extract_el_xy(el: dict[str, Any]) -> tuple[int, int]:
    b = el.get("bounds")
    bx = int(b[0]) if isinstance(b, (list, tuple)) and len(b) >= 2 else 0
    by = int(b[1]) if isinstance(b, (list, tuple)) and len(b) >= 2 else 0
    x = int(el["x"]) if el.get("x") is not None else bx
    y = int(el["y"]) if el.get("y") is not None else (int(el["top"]) if el.get("top") is not None else by)
    return x, y


def parse_meta_content_reels_snapshot(
    snap: dict[str, Any],
    *,
    page_key: str,
    page_name: str,
) -> list[dict[str, Any]]:
    """Parse Meta Business Suite /latest/insights/content accessibility snapshot into per-Reel rows."""
    els = snap.get("elements") if isinstance(snap, dict) else None
    if not isinstance(els, list) or not els:
        return []

    visible: list[dict[str, Any]] = []
    for raw in els:
        if not isinstance(raw, dict):
            continue
        lbl = re.sub(r"\s+", " ", str(raw.get("label") or raw.get("text") or "")).strip()
        if not lbl:
            continue
        x, y = _extract_el_xy(raw)
        if y < 280:
            continue
        visible.append({"x": x, "y": y, "role": str(raw.get("role") or "").strip().lower(), "label": lbl})

    if not visible:
        return []

    visible.sort(key=lambda item: (item["y"], item["x"]))

    bands: list[dict[str, Any]] = []
    for item in visible:
        if not bands or abs(item["y"] - bands[-1]["anchor_y"]) > 34:
            bands.append({"anchor_y": item["y"], "items": [item]})
        else:
            bands[-1]["items"].append(item)

    pk = str(page_key or "").strip().lower() or _infer_page_key_from_name(page_name)
    pname = str(page_name or pk).strip()
    out: list[dict[str, Any]] = []

    for band in bands:
        items = sorted(band["items"], key=lambda it: (it["x"], it["y"]))
        caption_cand: dict[str, Any] | None = None
        published = ""

        for it in items:
            lbl = it["label"]
            low = lbl.lower()
            if not published and _META_DATE_RE.match(lbl):
                published = lbl
                continue
            if _META_COMPACT_METRIC_RE.match(lbl) or "%" in lbl or lbl in ("-", "--", "—"):
                continue
            if low in _META_CONTENT_UI_LABELS:
                continue
            if len(lbl) >= 12:
                if caption_cand is None or len(lbl) > len(caption_cand["label"]):
                    caption_cand = it

        if caption_cand is None:
            continue

        # Locate numeric/compact metrics: prefer metrics following a "Views" label, else metrics to the right of caption
        views_label_idx: int | None = None
        for idx, it in enumerate(items):
            low = it["label"].lower()
            if low == "views" or low.startswith("views:") or low.startswith("views "):
                views_label_idx = idx
                break

        metric_vals: list[int] = []
        if views_label_idx is not None:
            for it in items[views_label_idx + 1:]:
                if _META_COMPACT_METRIC_RE.match(it["label"]):
                    metric_vals.append(parse_compact_number(it["label"]))
        else:
            cap_x = caption_cand["x"]
            for it in items:
                if it is caption_cand:
                    continue
                if it["x"] >= cap_x and _META_COMPACT_METRIC_RE.match(it["label"]):
                    metric_vals.append(parse_compact_number(it["label"]))
            if not metric_vals:
                cap_idx = items.index(caption_cand)
                for it in items[cap_idx + 1:]:
                    if _META_COMPACT_METRIC_RE.match(it["label"]):
                        metric_vals.append(parse_compact_number(it["label"]))

        if not metric_vals:
            continue

        views_i = max(0, int(metric_vals[0]))
        likes_i = max(0, int(metric_vals[1])) if len(metric_vals) >= 2 else 0
        comments_i = max(0, int(metric_vals[2])) if len(metric_vals) >= 3 else 0

        out.append({
            "page": pname,
            "page_key": pk,
            "caption": caption_cand["label"],
            "published": published,
            "views": views_i,
            "likes": likes_i,
            "comments": comments_i,
            "source": "meta_content_live",
        })

    return out


def merge_content_reel_rows(
    base_rows: list[dict[str, Any]] | None,
    fresh_rows: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Upsert fresh per-Reel content rows over historical rows, keeping max views & zero lost history."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}

    def _upsert(rows: list[dict[str, Any]] | None, *, is_fresh: bool) -> None:
        if not isinstance(rows, list):
            return
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            raw_cap = str(raw.get("caption") or "").replace("\u200b", "").strip()
            # Strip Meta Business Suite platform prefix ('Facebook ', 'Instagram ', 'Reel ') so fresh & legacy rows dedupe 100%
            cap = re.sub(r"^(?:facebook|instagram|reels?)\s+", "", raw_cap, flags=re.I).strip()
            folded_cap = _fold_gene_text(cap).strip('"\'«»¿¡ ')
            if not folded_cap or folded_cap.startswith(("open drop-down", "open dropdown")):
                continue
            pname = str(raw.get("page") or raw.get("page_name") or "Sofía Bienestar").strip()
            pk = str(raw.get("page_key") or "").strip().lower() or _infer_page_key_from_name(pname)
            key = (pk, folded_cap[:40])

            views_i = max(0, int(raw.get("views") or 0))
            likes_i = max(0, int(raw.get("likes") or 0))
            comments_i = max(0, int(raw.get("comments") or 0))
            shares_i = max(0, int(raw.get("shares") or 0))
            saves_i = max(0, int(raw.get("saves") or 0))
            viewers_i = max(0, int(raw.get("viewers") or 0))
            pub_str = str(raw.get("published") or raw.get("published_label") or "").strip()
            hold_val = raw.get("hold_3s_pct")
            watch_val = raw.get("avg_watch_sec")
            src_str = str(raw.get("source") or "").strip()

            cur = merged.get(key)
            if cur is None:
                entry: dict[str, Any] = {
                    "page": pname,
                    "page_key": pk,
                    "caption": cap,
                    "published": pub_str,
                    "views": views_i,
                    "likes": likes_i,
                    "comments": comments_i,
                    "source": src_str or ("meta_content_live" if is_fresh else "last_sync"),
                }
                if hold_val is not None:
                    entry["hold_3s_pct"] = hold_val
                if watch_val is not None:
                    entry["avg_watch_sec"] = watch_val
                if shares_i > 0:
                    entry["shares"] = shares_i
                if saves_i > 0:
                    entry["saves"] = saves_i
                if viewers_i > 0:
                    entry["viewers"] = viewers_i
                merged[key] = entry
            else:
                cur["views"] = max(int(cur.get("views") or 0), views_i)
                if len(cap) > len(str(cur.get("caption") or "")):
                    cur["caption"] = cap
                if pname and (is_fresh or not cur.get("page")):
                    cur["page"] = pname
                if pub_str and (is_fresh or not cur.get("published")):
                    cur["published"] = pub_str
                if likes_i > 0:
                    cur["likes"] = likes_i
                if comments_i > 0:
                    cur["comments"] = comments_i
                if shares_i > 0:
                    cur["shares"] = shares_i
                if saves_i > 0:
                    cur["saves"] = saves_i
                if viewers_i > 0:
                    cur["viewers"] = viewers_i
                if hold_val not in (None, 0, 0.0):
                    cur["hold_3s_pct"] = hold_val
                if watch_val not in (None, 0, 0.0):
                    cur["avg_watch_sec"] = watch_val
                if is_fresh and src_str:
                    cur["source"] = src_str

    _upsert(base_rows, is_fresh=False)
    _upsert(fresh_rows, is_fresh=True)

    rows_out = list(merged.values())
    rows_out.sort(key=lambda r: (-int(r.get("views") or 0), str(r.get("caption") or "")))
    return rows_out[:60]


def parse_meta_insights_overview(snap: dict[str, Any]) -> dict[str, Any]:
    """Deterministic parser for Meta Business Suite /latest/insights/overview accessibility snapshot."""
    els = snap.get("elements") or []
    texts = [(e.get("role"), (e.get("label") or "").strip()) for e in els if (e.get("label") or "").strip()]

    def next_value_after(exact_label: str, *, require_pct: bool = False, require_watch: bool = False) -> str:
        target = exact_label.strip().lower()
        for i, (role, lbl) in enumerate(texts):
            if role == "text" and lbl.lower() == target:
                for j in range(i + 1, min(i + 5, len(texts))):
                    r2, l2 = texts[j]
                    if r2 != "text" or l2.lower() == target:
                        continue
                    if require_watch and re.search(r"\d+[dhms]", l2.lower()):
                        return l2
                    if require_pct and "%" in l2:
                        return l2
                    if not require_pct and not require_watch and re.match(r"^\d[\d,\.]*[KMBkmb]?$", l2):
                        return l2
        return ""

    date_range = ""
    for role, lbl in texts:
        if "last 28 days" in lbl.lower() or re.search(r"\d{4}\s*-\s*\d{1,2}\s+[A-Za-z]+\s+\d{4}", lbl):
            date_range = lbl
            break

    views_raw = next_value_after("Views")
    viewers_raw = next_value_after("Viewers")
    non_fol_raw = next_value_after("From non-followers", require_pct=True)
    follows_raw = next_value_after("Follows")
    net_follows_raw = next_value_after("Net follows")
    visits_raw = next_value_after("Facebook visits")
    interactions_raw = next_value_after("Content interactions")
    views_3s_raw = next_value_after("3-second views")
    watch_time_raw = next_value_after("Watch time", require_watch=True)
    convs_raw = next_value_after("Conversations started")
    resp_rate_raw = next_value_after("Response rate", require_pct=True)

    views = parse_compact_number(views_raw)
    viewers = parse_compact_number(viewers_raw)
    views_3s = parse_compact_number(views_3s_raw)
    hold_3s_pct = round(100.0 * views_3s / views, 1) if views > 0 and views_3s > 0 else None

    return {
        "ok": views > 0 or viewers > 0 or bool(visits_raw),
        "synced_at": time.time(),
        "synced_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        "date_range": date_range or "Last 28 days",
        "views": views,
        "views_raw": views_raw or "0",
        "viewers": viewers,
        "non_follower_pct": parse_pct(non_fol_raw),
        "views_3s": views_3s,
        "views_3s_raw": views_3s_raw or "0",
        "hold_3s_pct": hold_3s_pct,
        "watch_time": watch_time_raw or "—",
        "follows": parse_compact_number(follows_raw),
        "net_follows": parse_compact_number(net_follows_raw),
        "visits": parse_compact_number(visits_raw),
        "visits_raw": visits_raw or "0",
        "interactions": parse_compact_number(interactions_raw),
        "interactions_raw": interactions_raw or "0",
        "conversations": parse_compact_number(convs_raw),
        "response_rate_pct": parse_pct(resp_rate_raw),
    }


def init_telemetry_db(db_path: Path | None = None) -> sqlite3.Connection:
    conn = block3_closer.init_db(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS telemetry_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            meta_views INTEGER NOT NULL DEFAULT 0,
            meta_viewers INTEGER NOT NULL DEFAULT 0,
            meta_views_3s INTEGER NOT NULL DEFAULT 0,
            meta_net_follows INTEGER NOT NULL DEFAULT 0,
            meta_visits INTEGER NOT NULL DEFAULT 0,
            meta_conversations INTEGER NOT NULL DEFAULT 0,
            lt_clicks INTEGER NOT NULL DEFAULT 0,
            lt_us_pct REAL,
            lens_sales_usd REAL NOT NULL DEFAULT 0.0,
            lens_orders INTEGER NOT NULL DEFAULT 0,
            lens_atc INTEGER NOT NULL DEFAULT 0,
            dms_sent INTEGER NOT NULL DEFAULT 0,
            c2dms_sent INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()
    return conn


def record_telemetry_snapshot(summary: dict[str, Any], db_path: Path | None = None) -> None:
    meta = summary.get("meta") or {}
    funnel = summary.get("funnel") or {}
    ops = summary.get("ops") or {}
    conn = init_telemetry_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO telemetry_snapshots(
                ts, meta_views, meta_viewers, meta_views_3s, meta_net_follows, meta_visits,
                meta_conversations, lt_clicks, lt_us_pct, lens_sales_usd, lens_orders, lens_atc,
                dms_sent, c2dms_sent
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                time.time(),
                int(meta.get("views") or 0),
                int(meta.get("viewers") or 0),
                int(meta.get("views_3s") or 0),
                int(meta.get("net_follows") or 0),
                int(meta.get("visits") or 0),
                int(meta.get("conversations") or 0),
                int(funnel.get("linktwin_clicks") or 0),
                funnel.get("us_pct"),
                float(funnel.get("sales_usd") or 0.0),
                int(funnel.get("orders") or 0),
                int(funnel.get("atc") or 0),
                int(ops.get("dms_24h") or 0),
                int(ops.get("c2dms_24h") or 0),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_telemetry_history(limit: int = 12, db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = init_telemetry_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT ts, meta_views, meta_net_follows, meta_visits, meta_conversations,
                   lt_clicks, lt_us_pct, lens_sales_usd, lens_orders, lens_atc
            FROM telemetry_snapshots ORDER BY ts DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "ts": float(r[0]),
            "time": time.strftime("%m-%d %H:%M", time.localtime(float(r[0]))),
            "meta_views": int(r[1]),
            "meta_net_follows": int(r[2]),
            "meta_visits": int(r[3]),
            "meta_conversations": int(r[4]),
            "lt_clicks": int(r[5]),
            "lt_us_pct": r[6],
            "lens_sales_usd": round(float(r[7]), 2),
            "lens_orders": int(r[8]),
            "lens_atc": int(r[9]),
        }
        for r in rows
    ]


def load_config(cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_CFG)
    raw = _read_json(cfg_file or AUTO_CFG_FILE, {})
    if isinstance(raw, dict):
        cfg.update(raw)
    cfg["auto_sync_enabled"] = bool(cfg.get("auto_sync_enabled", True))
    cfg["interval_sec"] = max(1800, min(43200, int(cfg.get("interval_sec", 10800))))
    return cfg


def save_config(updates: dict[str, Any], cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = load_config(cfg_file)
    if "auto_sync_enabled" in updates:
        cfg["auto_sync_enabled"] = bool(updates["auto_sync_enabled"])
    if "interval_sec" in updates:
        cfg["interval_sec"] = max(1800, min(43200, int(updates["interval_sec"])))
    _write_json(cfg_file or AUTO_CFG_FILE, cfg)
    return cfg


def format_compact_number(n: int) -> str:
    """Format an integer back into Meta-style compact string (e.g. 594200 -> '594.2K', 1560 -> '1.6K')."""
    val = int(n or 0)
    if val >= 1_000_000:
        return f"{val / 1_000_000:.1f}M"
    if val >= 1_000:
        return f"{val / 1_000:.1f}K"
    return str(val)


def aggregate_meta_insights_by_page(by_page: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Combine per-page Meta Business Suite Insights snapshots into unified totals + per-page breakdown."""
    valid_pages = [p for p in by_page.values() if isinstance(p, dict)]
    if not valid_pages:
        return {
            "ok": False,
            "synced_at": time.time(),
            "synced_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
            "date_range": "Last 28 days",
            "views": 0,
            "views_raw": "0",
            "viewers": 0,
            "views_3s": 0,
            "views_3s_raw": "0",
            "hold_3s_pct": None,
            "watch_time": "—",
            "follows": 0,
            "net_follows": 0,
            "visits": 0,
            "visits_raw": "0",
            "interactions": 0,
            "interactions_raw": "0",
            "conversations": 0,
            "non_follower_pct": None,
            "response_rate_pct": None,
            "by_page": {},
            "pages_synced": [],
        }

    # Pick leader page (highest views) for qualitative fields like watch_time / date_range / non_follower_pct
    leader = max(valid_pages, key=lambda p: int(p.get("views") or 0))
    views = sum(int(p.get("views") or 0) for p in valid_pages)
    viewers = sum(int(p.get("viewers") or 0) for p in valid_pages)
    views_3s = sum(int(p.get("views_3s") or 0) for p in valid_pages)
    follows = sum(int(p.get("follows") or 0) for p in valid_pages)
    net_follows = sum(int(p.get("net_follows") or 0) for p in valid_pages)
    visits = sum(int(p.get("visits") or 0) for p in valid_pages)
    interactions = sum(int(p.get("interactions") or 0) for p in valid_pages)
    conversations = sum(int(p.get("conversations") or 0) for p in valid_pages)
    hold_3s_pct = round(100.0 * views_3s / views, 1) if views > 0 and views_3s > 0 else leader.get("hold_3s_pct")

    pages_with_views = [p for p in valid_pages if int(p.get("views") or 0) > 0]
    use_leader_raw = len(pages_with_views) <= 1

    return {
        "ok": any(bool(p.get("ok")) for p in valid_pages) or views > 0 or viewers > 0 or visits > 0,
        "synced_at": time.time(),
        "synced_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        "date_range": leader.get("date_range") or "Last 28 days",
        "views": views,
        "views_raw": (leader.get("views_raw") or format_compact_number(views)) if use_leader_raw else format_compact_number(views),
        "viewers": viewers,
        "non_follower_pct": leader.get("non_follower_pct"),
        "views_3s": views_3s,
        "views_3s_raw": (leader.get("views_3s_raw") or format_compact_number(views_3s)) if use_leader_raw else format_compact_number(views_3s),
        "hold_3s_pct": hold_3s_pct,
        "watch_time": leader.get("watch_time") or "—",
        "follows": follows,
        "net_follows": net_follows,
        "visits": visits,
        "visits_raw": (leader.get("visits_raw") or format_compact_number(visits)) if use_leader_raw else format_compact_number(visits),
        "interactions": interactions,
        "interactions_raw": (leader.get("interactions_raw") or format_compact_number(interactions)) if use_leader_raw else format_compact_number(interactions),
        "conversations": conversations,
        "response_rate_pct": leader.get("response_rate_pct"),
        "by_page": by_page,
        "pages_synced": list(by_page.keys()),
    }


def _sync_single_page_insights(asset_id: str, page_key: str, page_name: str) -> dict[str, Any]:
    """Pull live Meta Business Suite Insights Overview for a single active Facebook Page inside Brave."""
    url = f"https://business.facebook.com/latest/insights/overview?asset_id={asset_id}"
    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG, "url": url}, timeout=10.0)
    time.sleep(5.5)
    ok, _, snap = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
    if not ok or not isinstance(snap, dict):
        return {
            "ok": False,
            "page_key": page_key,
            "page_name": page_name,
            "asset_id": asset_id,
            "views": 0,
            "error": f"Phone Station snapshot failed: {snap}",
        }

    parsed = parse_meta_insights_overview(snap)
    for _ in range(3):
        if parsed.get("ok"):
            break
        time.sleep(2.0)
        ok, _, snap = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
        if ok and isinstance(snap, dict):
            parsed = parse_meta_insights_overview(snap)

    try:
        block3_closer.assert_brave_valid(snap)
        block3_closer.verify_asset_id(snap, asset_id)
    except Exception as exc:
        return {
            "ok": False,
            "page_key": page_key,
            "page_name": page_name,
            "asset_id": asset_id,
            "views": 0,
            "error": str(exc)[:180],
        }

    return {
        **parsed,
        "page_key": page_key,
        "page_name": page_name,
        "asset_id": asset_id,
    }


def _sync_single_page_content_reels(asset_id: str, page_key: str, page_name: str) -> list[dict[str, Any]]:
    """Best-effort live Meta Business Suite per-Reel views scrape under Brave lock (fail-safe, never breaks overview)."""
    try:
        url = f"https://business.facebook.com/latest/insights/content?asset_id={asset_id}"
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG, "url": url}, timeout=10.0)
        time.sleep(4.5)
        ok, _, snap = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
        if not ok or not isinstance(snap, dict):
            return []
        rows = parse_meta_content_reels_snapshot(snap, page_key=page_key, page_name=page_name)
        for _ in range(2):
            if rows:
                break
            time.sleep(2.0)
            ok, _, snap = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
            if ok and isinstance(snap, dict):
                rows = parse_meta_content_reels_snapshot(snap, page_key=page_key, page_name=page_name)
        block3_closer.assert_brave_valid(snap)
        block3_closer.verify_asset_id(snap, asset_id)
        return rows
    except Exception:
        return []


def sync_meta_insights_in_brave(
    *,
    cache_file: Path | None = None,
    pages: list[dict[str, Any]] | None = None,
    include_content: bool = True,
) -> dict[str, Any]:
    """Pull live Meta Business Suite Insights Overview (+ optional per-Reel content views) across ALL active pages."""
    target_pages = pages if pages is not None else pages_registry.get_active_pages()
    if not target_pages:
        target_pages = [{"page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": DEFAULT_ASSET_ID}]

    by_page: dict[str, dict[str, Any]] = {}
    fresh_content_rows: list[dict[str, Any]] = []
    with block3_closer._BRAVE_LOCK:
        for pg in target_pages:
            aid = str(pg.get("asset_id") or "").strip()
            pk = str(pg.get("page_key") or "sofia").strip().lower()
            pname = str(pg.get("page_name") or pk).strip()
            if not aid:
                continue
            by_page[pk] = _sync_single_page_insights(aid, pk, pname)
            if include_content and by_page[pk].get("ok"):
                fresh_content_rows.extend(_sync_single_page_content_reels(aid, pk, pname))

    agg = aggregate_meta_insights_by_page(by_page)
    if not agg.get("ok"):
        return {"ok": False, "error": "Could not parse Meta Insights metrics from Brave screen", "by_page": by_page}

    target_cache = cache_file or META_CACHE_FILE
    prior_cache = _read_json(target_cache, {})
    prior_content = prior_cache.get("content_rows") if isinstance(prior_cache, dict) else None
    merged_content = merge_content_reel_rows(prior_content, fresh_content_rows if include_content else None)
    agg["content_rows"] = merged_content

    _write_json(target_cache, agg)
    return agg


def push_lens_earnings_update(
    lens_window: str,
    lens_earnings: dict[str, Any],
    *,
    lens_accounts: dict[str, Any] | None = None,
    sync_file: Path | None = None,
) -> dict[str, Any]:
    """Accept a fresh Amazon Lens earnings (+ optional per-account same-day views) push into last_sync.json."""
    if (not isinstance(lens_earnings, dict) or not lens_earnings) and not (isinstance(lens_accounts, dict) and lens_accounts):
        return {"ok": False, "error": "lens_earnings or lens_accounts dictionary is required"}
    p = sync_file or LAST_SYNC_FILE
    d = _read_json(p, {})
    d["synced_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    d["status"] = "ok"
    if lens_window:
        d["lens_window"] = lens_window
    if isinstance(lens_earnings, dict) and lens_earnings:
        cur = dict(d.get("lens_earnings") or {})
        cur.update(lens_earnings)
        d["lens_earnings"] = cur
    if isinstance(lens_accounts, dict) and lens_accounts:
        cur_acc = dict(d.get("lens_accounts") or {})
        cur_acc.update(lens_accounts)
        d["lens_accounts"] = cur_acc
    _write_json(p, d)
    invalidate_block8_cache()
    summary = collect_block8_status(sync_file=p)
    record_telemetry_snapshot(summary)
    return {"ok": True, "synced_at": d["synced_at"], "totals": summary["funnel"]}


def sync_all_telemetry(*, include_meta: bool = True, include_linktwin: bool = True, on_event: Any = None) -> dict[str, Any]:
    """Run unified live telemetry sync directly on the phone (Meta Insights + LinkTw.in API + SQLite snapshot)."""
    if not _SYNC_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "Telemetry sync already running"}
    t0 = time.monotonic()
    meta_res: dict[str, Any] = {"ok": False, "skipped": True}
    lt_res: dict[str, Any] = {"ok": False, "skipped": True}
    try:
        _SYNC_STATE["running"] = True
        _SYNC_STATE["last_error"] = ""

        if include_linktwin:
            lt_res = block5_links.sync_linktwin_live()

        if include_meta:
            busy, reason = block3_closer._is_phone_busy_with_chrome_or_locked()
            if busy:
                meta_res = {"ok": False, "error": f"Deferred Meta Brave sync: {reason}"}
            else:
                meta_res = sync_meta_insights_in_brave()

        sync_ok = bool(lt_res.get("ok") or meta_res.get("ok"))
        invalidate_block8_cache()
        summary = collect_block8_status()
        record_telemetry_snapshot(summary)
        ms = round((time.monotonic() - t0) * 1000, 1)

        if sync_ok:
            _SYNC_STATE["last_sync_ts"] = time.time()
            _SYNC_STATE["syncs_total"] += 1
            if callable(on_event):
                try:
                    f = summary["funnel"]
                    m = summary["meta"]
                    on_event("ok", f"Block 8 telemetry synced ({ms}ms): {m.get('views_raw', '0')} views, {f['linktwin_clicks']} clicks, ${f['sales_usd']:.2f} ({f['orders']} orders)")
                except Exception:
                    pass
            return {"ok": True, "latency_ms": ms, "meta": meta_res, "linktwin": lt_res}

        err_parts: list[str] = []
        if include_linktwin and not lt_res.get("ok"):
            err_parts.append(f"LinkTw.in: {lt_res.get('error') or 'failed'}")
        if include_meta and not meta_res.get("ok"):
            err_parts.append(f"Meta: {meta_res.get('error') or 'failed'}")
        err_msg = "; ".join(err_parts) or "All telemetry sources failed"
        _SYNC_STATE["last_error"] = err_msg[:180]
        if callable(on_event):
            try:
                on_event("fault", f"Block 8 telemetry sync failed ({ms}ms): {err_msg[:160]}")
            except Exception:
                pass
        return {"ok": False, "error": err_msg[:180], "latency_ms": ms, "meta": meta_res, "linktwin": lt_res}
    except Exception as e:
        _SYNC_STATE["last_error"] = str(e)[:180]
        if callable(on_event):
            try:
                on_event("fault", f"Block 8 telemetry sync fault: {str(e)[:160]}")
            except Exception:
                pass
        return {"ok": False, "error": str(e)[:180]}
    finally:
        _SYNC_STATE["running"] = False
        _SYNC_LOCK.release()


def _check_revenue_watchdog(on_event: Any = None) -> None:
    if not callable(on_event):
        return
    try:
        stale_hours: float | None = None
        if LAST_SYNC_FILE.exists():
            d = _read_json(LAST_SYNC_FILE, {})
            synced_at = str(d.get("synced_at") or "").strip() if isinstance(d, dict) else ""
            sync_ts = 0.0
            if synced_at:
                try:
                    dt = datetime.datetime.fromisoformat(synced_at.replace("Z", "+00:00"))
                    sync_ts = dt.timestamp()
                except Exception:
                    sync_ts = 0.0
            if sync_ts <= 0.0:
                sync_ts = LAST_SYNC_FILE.stat().st_mtime
            stale_hours = (time.time() - sync_ts) / 3600.0
        else:
            stale_hours = 999.0
        if stale_hours is not None and stale_hours > 24.0:
            on_event("warn", f"Block 8 watchdog: last_sync.json is {stale_hours:.1f}h stale (>24h)")
    except Exception:
        pass
    try:
        b5 = block5_links.build_link_registry()
        geo = b5.get("geo") or {}
        us_pct = geo.get("us_pct_external")
        if us_pct is not None and float(us_pct) < 70.0:
            per_slug = geo.get("per_slug") if isinstance(geo.get("per_slug"), dict) else {}
            detail_parts: list[str] = []
            for sl, sgeo in sorted(per_slug.items(), key=lambda kv: -int((kv[1] or {}).get("external_total") or 0))[:4]:
                if not isinstance(sgeo, dict) or sgeo.get("us_pct_external") is None:
                    continue
                sp = float(sgeo["us_pct_external"])
                tag = "OK" if sp >= 70.0 else f"LOW:{sgeo.get('top_country') or 'non-US'}"
                detail_parts.append(f"{sl}={sp:.1f}%({tag})")
            suffix = f" [{' · '.join(detail_parts)}]" if detail_parts else ""
            on_event("warn", f"Block 8 watchdog: US external traffic dropped to {float(us_pct):.1f}% (<70%){suffix}")
    except Exception:
        pass


def auto_telemetry_daemon_loop(on_event: Any = None) -> None:
    """Staggered 3-hour background telemetry sync so Insights & LinkTw.in stay fresh 24/7."""
    time.sleep(150.0)
    while True:
        sleep_sec = 10800.0
        try:
            cfg = load_config()
            sleep_sec = float(cfg.get("interval_sec") or 10800)
            if cfg.get("auto_sync_enabled"):
                if not block3_closer.get_auto_status().get("running_sweep") and not block4_comments.get_auto_status().get("running_sweep"):
                    sync_all_telemetry(include_meta=True, include_linktwin=True, on_event=on_event)
            _check_revenue_watchdog(on_event=on_event)
        except Exception as e:
            if callable(on_event):
                try:
                    on_event("fault", f"Block 8 telemetry daemon fault: {str(e)[:160]}")
                except Exception:
                    pass
            sleep_sec = min(sleep_sec, 300.0)
        time.sleep(max(60.0, sleep_sec))


def compute_funnel_metrics(
    meta: dict[str, Any],
    b5: dict[str, Any],
    attribution_totals: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tot = b5.get("totals") or {}
    geo = b5.get("geo") or {}
    attr_tot = attribution_totals if isinstance(attribution_totals, dict) else {}
    views = int(meta.get("views") or 0)
    attr_views = int(attr_tot.get("views") or 0)
    if attr_views > views:
        views = attr_views
    viewers = int(meta.get("viewers") or 0)
    views_3s = int(meta.get("views_3s") or 0)
    visits = int(meta.get("visits") or 0)
    lt_clicks = int(attr_tot.get("linktwin_clicks") if attr_tot.get("linktwin_clicks") is not None else (tot.get("linktwin_period_clicks") or 0))
    lens_clicks = int(attr_tot.get("lens_clicks") if attr_tot.get("lens_clicks") is not None else (tot.get("lens_clicks") or 0))
    atc = int(attr_tot.get("atc") if attr_tot.get("atc") is not None else (tot.get("added_to_cart") or 0))
    orders = int(attr_tot.get("orders") if attr_tot.get("orders") is not None else (tot.get("purchases") or 0))
    sales = round(float(attr_tot.get("sales_usd") if attr_tot.get("sales_usd") is not None else (tot.get("sales_usd") or 0.0)), 2)

    hold_3s = round(100.0 * views_3s / views, 1) if views > 0 and views_3s > 0 else meta.get("hold_3s_pct")
    visit_rate = round(100.0 * visits / viewers, 2) if viewers > 0 and visits > 0 else None
    click_to_atc = round(100.0 * atc / lens_clicks, 1) if lens_clicks > 0 else None
    atc_to_order = round(100.0 * orders / atc, 1) if atc > 0 else None
    aov = round(sales / orders, 2) if orders > 0 else 0.0
    rpm = round(sales / (views / 1000.0), 2) if views > 0 else 0.0

    return {
        "views": views,
        "viewers": viewers,
        "views_3s": views_3s,
        "hold_3s_pct": hold_3s,
        "visits": visits,
        "visit_rate_pct": visit_rate,
        "linktwin_clicks": lt_clicks,
        "us_pct": geo.get("us_pct_external"),
        "lens_clicks": lens_clicks,
        "atc": atc,
        "click_to_atc_pct": click_to_atc,
        "orders": orders,
        "atc_to_order_pct": atc_to_order,
        "sales_usd": sales,
        "aov_usd": aov,
        "rpm_usd": rpm,
        "bio150_share_pct": tot.get("bio150_share_pct", 100.0),
    }


def build_block8_humanized(meta: dict[str, Any], funnel: dict[str, Any], ops: dict[str, Any], top_reels: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    views_lbl = meta.get("views_raw") or f"{funnel['views']:,}"
    c_reach = {
        "chip": f"{funnel['hold_3s_pct']}%" if funnel.get("hold_3s_pct") else "Sync Brave",
        "level": "ok" if funnel["views"] > 0 else "warn",
        "headline": f"{views_lbl} views ({funnel['viewers']:,} viewers · {meta.get('watch_time', '—')} watch time)." if funnel["views"] > 0 else "Tap Sync All Telemetry to pull live Meta Insights from Brave.",
        "detail": f"{meta.get('non_follower_pct', '—')}% non-followers · +{meta.get('net_follows', 0):,} net follows · {meta.get('visits_raw', '0')} page visits.",
    }
    c_funnel = {
        "chip": f"${funnel['sales_usd']:,.2f}",
        "level": "ok" if funnel["orders"] > 0 else "warn",
        "headline": f"{funnel['orders']} orders (${funnel['sales_usd']:,.2f}) from {funnel['atc']} Add-to-Cart & {funnel['lens_clicks']} Lens clicks.",
        "detail": f"AOV ${funnel['aov_usd']:.2f} · Click->ATC {funnel['click_to_atc_pct'] or '—'}% · ATC->Order {funnel['atc_to_order_pct'] or '—'}% · RPM ${funnel['rpm_usd']:.2f}/1K.",
    }
    c_ops = {
        "chip": f"{ops['dms_24h'] + ops['c2dms_24h']} sent 24h",
        "level": "ok",
        "headline": f"{ops['dms_24h']} DMs + {ops['c2dms_24h']} C2DMs + {ops['public_24h']} public replies sent in last 24h.",
        "detail": f"{ops['buyer_profiles']} buyers remembered in SQLite · Meta response rate: {meta.get('response_rate_pct', '—')}%.",
    }
    c_sync = {
        "chip": "Auto 3h ON" if cfg["auto_sync_enabled"] else "Manual",
        "level": "ok" if cfg["auto_sync_enabled"] else "warn",
        "headline": f"Last Meta sync: {meta.get('synced_at_human') or 'Not synced'} · {len(top_reels)} Reels tracked.",
        "detail": f"Auto-refreshes Meta Insights + LinkTw.in every {cfg['interval_sec'] // 3600}h cleanly without interrupting Blocks 3–4.",
    }

    if funnel["views"] > 0:
        level, badge = "ok", "Unified Funnel Live"
        verdict = f"{views_lbl} views -> {funnel['linktwin_clicks']} clicks -> {funnel['atc']} ATC -> {funnel['orders']} orders (${funnel['sales_usd']:,.2f})."
        explain = f"RPM ${funnel['rpm_usd']:.2f}/1K views · AOV ${funnel['aov_usd']:.2f} · {funnel['us_pct'] or '—'}% US buyer traffic · 100% on-phone telemetry."
    else:
        level, badge = "warn", "Sync Meta Insights"
        verdict = f"${funnel['sales_usd']:,.2f} ({funnel['orders']} orders) loaded — tap Sync All Telemetry for live Meta views."
        explain = "Reads Meta Business Suite Insights Overview directly inside Brave on your S20 FE."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"reach": c_reach, "funnel": c_funnel, "ops": c_ops, "sync": c_sync},
        "footer": f"Meta {meta.get('synced_at_human') or '—'} · Orders {funnel['orders']} (${funnel['sales_usd']:,.2f}) · Auto-Sync {'ON' if cfg['auto_sync_enabled'] else 'OFF'}",
    }


def _infer_page_key_from_name(raw_page: str) -> str:
    low = (raw_page or "").strip().lower()
    if "carlos" in low:
        return "carlos"
    if "lupita" in low or "dona" in low or "doña" in low:
        return "lupita"
    if "maya" in low:
        return "maya"
    if "mateo" in low:
        return "mateo"
    return "sofia"


def _diagnose_account(acc: dict[str, Any], us_pct: float | None = None) -> dict[str, str]:
    """Deterministic plain-English diagnosis & next action for each account's conversion chain."""
    views = int(acc.get("views") or 0)
    orders = int(acc.get("orders") or 0)
    atc = int(acc.get("atc") or 0)
    lt_clicks = int(acc.get("linktwin_clicks") or 0)
    lens_clicks = int(acc.get("lens_clicks") or 0)
    resp = acc.get("response_rate_pct")
    mode = acc.get("mode") or "exploit"
    v2c = acc.get("visit_to_click_pct")
    rpm = float(acc.get("rpm_usd") or 0.0)
    epc = float(acc.get("epc_usd") or 0.0)

    if views == 0:
        return {
            "status_chip": "Launch Phase" if mode == "crazy_lab" else "Warming Up",
            "level": "warn",
            "diagnosis": f"New page ({lt_clicks} LinkTw.in clicks tracked; Meta 28d Insights populate ~24h after debut Reel).",
            "next_action": "Publish 1–2 Lab Reels/day & keep isolated 150% Bio link active to gather first 3s-hold signal.",
        }
    if acc.get("views_source") == "lens_realtime" and orders == 0:
        vids = int(acc.get("lens_videos_30d") or 1)
        return {
            "status_chip": "Live Debut",
            "level": "ok",
            "diagnosis": f"Day-1 real-time reach: {acc['views_raw']} views via Amazon Lens ({vids} video · Meta 28d Overview rolls in tomorrow).",
            "next_action": "Keep posting 1–2 Crazy Lab Reels/day & watch first buyer comments + LinkTw.in clicks.",
        }
    if orders > 0:
        geo_note = f" Bottleneck: US Geo {us_pct}% (<75% target)." if (us_pct is not None and us_pct < 75.0) else ""
        return {
            "status_chip": "Cash Cow",
            "level": "ok",
            "diagnosis": f"Generating {acc['views_share_pct']}% of views · ${rpm:.2f} RPM · ${epc:.2f} EPC · {acc['atc_to_order_pct'] or '—'}% ATC->Order.{geo_note}",
            "next_action": "Scale winning US-store hooks (Costco/Walmart) & protect 80%+ DM response speed.",
        }
    if resp is not None and resp < 50.0 and int(acc.get("conversations") or 0) >= 5:
        return {
            "status_chip": "Inbox Bottleneck",
            "level": "warn",
            "diagnosis": f"Strong early reach ({acc['views_raw']} views · {acc['hold_3s_pct'] or '—'}% 3s hold · {lens_clicks} Lens clicks), but {resp}% Meta response rate.",
            "next_action": "Auto-Closer (min_score=65) is catching up waiting DMs — post 1 Reel/day to push first Amazon orders.",
        }
    if lens_clicks >= 15 and atc == 0:
        return {
            "status_chip": "Click->ATC Gap",
            "level": "warn",
            "diagnosis": f"{acc['views_raw']} views -> {lens_clicks} Amazon clicks ({v2c or '—'}% Visit->Click), 0 Add-to-Cart yet.",
            "next_action": "Show the real burgundy Rootation jar clearly in first 4s so buyers recognize the Amazon listing.",
        }
    return {
        "status_chip": "Growing",
        "level": "ok",
        "diagnosis": f"{acc['views_raw']} views ({acc['views_share_pct']}% share) · {acc['hold_3s_pct'] or '—'}% 3s hold · {lt_clicks} LinkTw.in clicks.",
        "next_action": "Keep consistent US prime-time posting and track Visit->Click & Click->ATC lift.",
    }


def build_per_account_attribution(
    *,
    pages: list[dict[str, Any]],
    meta: dict[str, Any],
    b5: dict[str, Any],
    lens_accounts: dict[str, Any] | None = None,
    db_path: Path | None = None,
    ready_reels: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build complete per-account attribution (Reach -> Engagement -> Clicks -> ATC -> Orders -> $ Sales + % Share)."""
    by_page_meta = meta.get("by_page") if isinstance(meta.get("by_page"), dict) else {}
    links_rows = b5.get("links") or []
    us_pct = (b5.get("geo") or {}).get("us_pct_external")
    ready_list = ready_reels if ready_reels is not None else []
    lens_acc_map = lens_accounts if isinstance(lens_accounts, dict) else {}

    raw_accounts: list[dict[str, Any]] = []
    for pg in pages:
        pk = str(pg.get("page_key") or "").strip().lower()
        aid = str(pg.get("asset_id") or "").strip()
        pm = by_page_meta.get(pk) or {}
        if not pm and pk == "sofia" and not by_page_meta and meta.get("views"):
            pm = meta
        la = lens_acc_map.get(pk) if isinstance(lens_acc_map.get(pk), dict) else {}

        pg_links = [r for r in links_rows if r.get("page_key") == pk]
        seen_slugs: set[str] = set()
        unique_lt_clicks = 0
        for r in pg_links:
            sl = str(r.get("slug") or "").strip().lower()
            if sl and sl in seen_slugs:
                continue
            if sl:
                seen_slugs.add(sl)
            unique_lt_clicks += int(r.get("linktwin_clicks") or 0)

        lens_clicks = sum(int(r.get("lens_clicks") or 0) for r in pg_links)
        amz_pvs = sum(int(r.get("page_views") or 0) for r in pg_links)
        atc = sum(int(r.get("added_to_cart") or 0) for r in pg_links)
        orders = sum(int(r.get("purchases") or 0) for r in pg_links)
        sales_usd = round(sum(float(r.get("sales_usd") or 0.0) for r in pg_links), 2)
        bio150_sales = sum(float(r.get("sales_usd") or 0.0) for r in pg_links if r.get("placement") in ("bio", "experiment"))
        bio150_share = round(100.0 * bio150_sales / sales_usd, 1) if sales_usd > 0 else 100.0

        meta_views = int(pm.get("views") or 0)
        lens_views_30d = int(la.get("views_30d") or 0)
        if meta_views == 0 and lens_views_30d > 0:
            views = lens_views_30d
            views_raw = format_compact_number(views)
            views_source = "lens_realtime"
        else:
            views = meta_views
            views_raw = pm.get("views_raw") or format_compact_number(views)
            views_source = "meta_28d"
        viewers = int(pm.get("viewers") or 0)
        views_3s = int(pm.get("views_3s") or 0)
        follows = int(pm.get("follows") or 0) or int(la.get("followers") or 0)
        net_follows = int(pm.get("net_follows") or 0)
        visits = int(pm.get("visits") or 0)
        interactions = int(pm.get("interactions") or 0)
        conversations = int(pm.get("conversations") or 0)

        hold_3s = round(100.0 * views_3s / views, 1) if views > 0 and views_3s > 0 else pm.get("hold_3s_pct")
        eng_rate = round(100.0 * interactions / views, 2) if views > 0 and interactions > 0 else None
        follow_rate = round(100.0 * net_follows / viewers, 2) if viewers > 0 and net_follows > 0 else None
        visit_rate = round(100.0 * visits / viewers, 2) if viewers > 0 and visits > 0 else None
        v2c_pct = round(100.0 * unique_lt_clicks / visits, 1) if visits > 0 and unique_lt_clicks > 0 else None
        view2click = round(100.0 * unique_lt_clicks / views, 3) if views > 0 and unique_lt_clicks > 0 else None
        click_to_atc = round(100.0 * atc / lens_clicks, 1) if lens_clicks > 0 else None
        atc_to_order = round(100.0 * orders / atc, 1) if atc > 0 else None
        click_to_order = round(100.0 * orders / lens_clicks, 2) if lens_clicks > 0 else None
        aov_usd = round(sales_usd / orders, 2) if orders > 0 else 0.0
        rpm_usd = round(sales_usd / (views / 1000.0), 2) if views > 0 else 0.0
        epc_usd = round(sales_usd / lens_clicks, 2) if lens_clicks > 0 else 0.0

        pg_dm = block3_closer.get_rate_stats("direct_dm", db_path=db_path, asset_id=aid) if aid else {"day_count": 0}
        pg_cm = block4_comments.get_comment_rates(db_path=db_path, asset_id=aid) if aid else {"c2dm": {"day_count": 0}, "public_comment": {"day_count": 0}}
        dms_24h = int(pg_dm.get("day_count") or 0)
        c2dms_24h = int((pg_cm.get("c2dm") or {}).get("day_count") or 0)
        pub_24h = int((pg_cm.get("public_comment") or {}).get("day_count") or 0)
        pg_ready_cnt = sum(
            1 for r in ready_list
            if pages_registry.infer_page_key_from_filename(str(r.get("name") or "")) == pk
        )

        raw_accounts.append({
            "page_key": pk,
            "page_name": pg.get("page_name") or pk,
            "enabled": bool(pg.get("enabled")),
            "mode": pg.get("mode") or "exploit",
            "audience": pg.get("audience") or "",
            "bio_link": pg.get("bio_link") or "",
            "views": views,
            "views_raw": views_raw,
            "views_source": views_source,
            "lens_views_30d": lens_views_30d,
            "lens_videos_30d": int(la.get("videos_30d") or 0),
            "lens_connected": bool(la.get("connected", False)),
            "viewers": viewers,
            "non_follower_pct": pm.get("non_follower_pct"),
            "views_3s": views_3s,
            "views_3s_raw": pm.get("views_3s_raw") or format_compact_number(views_3s),
            "hold_3s_pct": hold_3s,
            "watch_time": pm.get("watch_time") or "—",
            "follows": follows,
            "net_follows": net_follows,
            "follow_rate_pct": follow_rate,
            "visits": visits,
            "visits_raw": pm.get("visits_raw") or format_compact_number(visits),
            "visit_rate_pct": visit_rate,
            "interactions": interactions,
            "interactions_raw": pm.get("interactions_raw") or format_compact_number(interactions),
            "engagement_rate_pct": eng_rate,
            "conversations": conversations,
            "response_rate_pct": pm.get("response_rate_pct"),
            "linktwin_clicks": unique_lt_clicks,
            "lens_clicks": lens_clicks,
            "amazon_page_views": amz_pvs,
            "atc": atc,
            "orders": orders,
            "sales_usd": sales_usd,
            "bio150_share_pct": bio150_share,
            "view_to_click_pct": view2click,
            "visit_to_click_pct": v2c_pct,
            "click_to_atc_pct": click_to_atc,
            "atc_to_order_pct": atc_to_order,
            "click_to_order_pct": click_to_order,
            "aov_usd": aov_usd,
            "rpm_usd": rpm_usd,
            "epc_usd": epc_usd,
            "dms_24h": dms_24h,
            "c2dms_24h": c2dms_24h,
            "public_24h": pub_24h,
            "total_touches_24h": dms_24h + c2dms_24h + pub_24h,
            "ready_reels_count": pg_ready_cnt,
        })

    tot_views = sum(a["views"] for a in raw_accounts)
    tot_lt_clicks = sum(a["linktwin_clicks"] for a in raw_accounts)
    tot_lens_clicks = sum(a["lens_clicks"] for a in raw_accounts)
    tot_atc = sum(a["atc"] for a in raw_accounts)
    tot_orders = sum(a["orders"] for a in raw_accounts)
    tot_sales = round(sum(a["sales_usd"] for a in raw_accounts), 2)
    tot_touches = sum(a["total_touches_24h"] for a in raw_accounts)

    for a in raw_accounts:
        a["views_share_pct"] = round(100.0 * a["views"] / tot_views, 1) if tot_views > 0 else 0.0
        a["clicks_share_pct"] = round(100.0 * a["linktwin_clicks"] / tot_lt_clicks, 1) if tot_lt_clicks > 0 else 0.0
        a["sales_share_pct"] = round(100.0 * a["sales_usd"] / tot_sales, 1) if tot_sales > 0 else 0.0
        a["atc_share_pct"] = round(100.0 * a["atc"] / tot_atc, 1) if tot_atc > 0 else 0.0
        a.update(_diagnose_account(a, us_pct=us_pct))

    shares = {
        "totals": {
            "views": tot_views,
            "views_raw": format_compact_number(tot_views),
            "linktwin_clicks": tot_lt_clicks,
            "lens_clicks": tot_lens_clicks,
            "atc": tot_atc,
            "orders": tot_orders,
            "sales_usd": tot_sales,
            "touches_24h": tot_touches,
        },
        "views": [{"page_key": a["page_key"], "page_name": a["page_name"], "value": a["views"], "raw": a["views_raw"], "pct": a["views_share_pct"]} for a in raw_accounts],
        "clicks": [{"page_key": a["page_key"], "page_name": a["page_name"], "value": a["linktwin_clicks"], "raw": str(a["linktwin_clicks"]), "pct": a["clicks_share_pct"]} for a in raw_accounts],
        "sales": [{"page_key": a["page_key"], "page_name": a["page_name"], "value": a["sales_usd"], "raw": f"${a['sales_usd']:.2f}", "pct": a["sales_share_pct"]} for a in raw_accounts],
    }
    return raw_accounts, shares


def collect_block8_status(*, meta_cache_file: Path | None = None, sync_file: Path | None = None, db_path: Path | None = None) -> dict[str, Any]:
    use_cache = (meta_cache_file is None and sync_file is None and db_path is None)
    if use_cache:
        now_m = time.monotonic()
        with _B8_CACHE_LOCK:
            cached = _B8_CACHE.get("data")
            if cached is not None and (now_m - float(_B8_CACHE.get("ts") or 0.0)) < B8_CACHE_TTL_SEC:
                return dict(cached)

    meta = _read_json(meta_cache_file or META_CACHE_FILE, {})
    last_sync = _read_json(sync_file or LAST_SYNC_FILE, {})
    b5 = block5_links.build_link_registry(sync_file=sync_file)

    # Operations counts across ALL active pages (Sofía + Carlos + Doña Lupita)
    dm_rates = block3_closer.get_rate_stats("direct_dm", db_path=db_path, all_pages=True)
    c_rates = block4_comments.get_comment_rates(db_path=db_path, all_pages=True)
    p_rates = block7_publisher.get_publish_rates(db_path=db_path)
    dna = buyer_memory.build_clientele_dna(db_path=db_path)
    ready_reels = block6_factory.list_ready_reels()

    ops = {
        "dms_24h": int(dm_rates.get("day_count") or 0),
        "c2dms_24h": int((c_rates.get("c2dm") or {}).get("day_count") or 0),
        "public_24h": int((c_rates.get("public_comment") or {}).get("day_count") or 0),
        "buyer_profiles": int(dna.get("total_profiles") or 0),
        "published_total": int(p_rates.get("total_published") or 0),
        "ready_reels": len(ready_reels),
    }

    per_account, attribution_shares = build_per_account_attribution(
        pages=pages_registry.load_pages(),
        meta=meta,
        b5=b5,
        lens_accounts=last_sync.get("lens_accounts") if isinstance(last_sync.get("lens_accounts"), dict) else None,
        db_path=db_path,
        ready_reels=ready_reels,
    )
    funnel = compute_funnel_metrics(meta, b5, attribution_totals=attribution_shares.get("totals"))

    # Top Reels performance merged from last_sync.json meta_content_rows + live block8_meta_cache.json content_rows
    raw_rows = merge_content_reel_rows(last_sync.get("meta_content_rows"), meta.get("content_rows"))
    total_meta_views = max(1, int(meta.get("views") or 0))
    acc_by_pk = {str(a.get("page_key") or "").strip().lower(): a for a in per_account}
    page_reel_views: dict[str, int] = {}
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        r_pk = _infer_page_key_from_name(r.get("page") or "Sofía Bienestar")
        page_reel_views[r_pk] = page_reel_views.get(r_pk, 0) + max(0, int(r.get("views") or 0))
    page_reel_comments: dict[str, int] = {}
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        r_pk = str(r.get("page_key") or "").strip().lower() or _infer_page_key_from_name(r.get("page") or "")
        page_reel_comments[r_pk] = page_reel_comments.get(r_pk, 0) + max(0, int(r.get("comments") or 0))

    top_reels: list[dict[str, Any]] = []
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        pg_name = r.get("page") or "Sofía Bienestar"
        pk = str(r.get("page_key") or "").strip().lower() or _infer_page_key_from_name(pg_name)
        views_i = int(r.get("views") or 0)
        likes_i = int(r.get("likes") or 0)
        cmts_i = int(r.get("comments") or 0)
        shares_i = int(r.get("shares") or 0)
        saves_i = int(r.get("saves") or 0)
        eng_tot = likes_i + cmts_i + shares_i + saves_i
        cmt_rate_pct = round(100.0 * cmts_i / views_i, 3) if views_i > 0 else 0.0

        acc = acc_by_pk.get(pk) or {}
        pg_views_denom = max(int(acc.get("views") or 0), page_reel_views.get(pk, 0))
        pg_cmts_denom = page_reel_comments.get(pk, 0)
        pg_clicks = int(acc.get("linktwin_clicks") or 0) or int(acc.get("lens_clicks") or 0)
        pg_sales = float(acc.get("sales_usd") or 0.0)
        if views_i > 0 and pg_views_denom > 0:
            view_share = views_i / pg_views_denom
            if pg_cmts_denom > 0:
                cmt_share = cmts_i / pg_cmts_denom
                # Comment-intent drives DM/LinkTwin conversion (93.5% of Sofia comments came from 2 Comment Engines)
                pg_share = (0.70 * cmt_share) + (0.30 * view_share)
            else:
                pg_share = view_share
            est_clicks = round(pg_clicks * pg_share, 1) if pg_clicks > 0 else 0.0
            est_rev = round(pg_sales * pg_share, 2) if pg_sales > 0 else 0.0
        else:
            est_clicks = 0.0
            est_rev = 0.0

        top_reels.append({
            "page": pg_name,
            "page_key": pk,
            "caption": (r.get("caption") or "")[:95],
            "published": r.get("published") or r.get("published_label") or "",
            "views": views_i,
            "views_share_pct": round(100.0 * views_i / total_meta_views, 1) if views_i > 0 else 0.0,
            "viewers": int(r.get("viewers") or 0),
            "hold_3s_pct": r.get("hold_3s_pct"),
            "avg_watch_sec": r.get("avg_watch_sec"),
            "likes": likes_i,
            "comments": cmts_i,
            "comment_rate_pct": cmt_rate_pct,
            "shares": shares_i,
            "saves": saves_i,
            "engagement_rate_pct": round(100.0 * eng_tot / views_i, 2) if views_i > 0 else None,
            "est_clicks": est_clicks,
            "est_revenue_usd": est_rev,
            "is_estimated": True,
        })
    top_reels.sort(key=lambda x: -x["views"])
    top_reels = top_reels[:60]

    cfg = load_config()
    history = get_telemetry_history(12, db_path=db_path)
    trend_points = [
        {
            "ts": float(h.get("ts") or 0.0),
            "label": str(h.get("time") or ""),
            "views": int(h.get("meta_views") or 0),
            "clicks": int(h.get("lt_clicks") or 0),
            "atc": int(h.get("lens_atc") or 0),
            "orders": int(h.get("lens_orders") or 0),
            "sales_usd": round(float(h.get("lens_sales_usd") or 0.0), 2),
        }
        for h in reversed(history)
    ]

    eff_clicks = int(funnel.get("lens_clicks") or 0) or int(funnel.get("linktwin_clicks") or 0)
    tot_sales = float(funnel.get("sales_usd") or 0.0)
    tot_views = int(funnel.get("views") or 0)
    tot_orders = int(funnel.get("orders") or 0)
    eff_reels = len(top_reels) if top_reels else int(ops.get("published_total") or 0)
    unit_economics = {
        "usd_per_click": round(tot_sales / eff_clicks, 2) if eff_clicks > 0 else 0.0,
        "usd_per_1k_views": round(tot_sales / (tot_views / 1000.0), 2) if tot_views > 0 else 0.0,
        "usd_per_reel": round(tot_sales / eff_reels, 2) if eff_reels > 0 else 0.0,
        "aov_usd": round(tot_sales / tot_orders, 2) if tot_orders > 0 else 0.0,
        "click_to_order_pct": round(100.0 * tot_orders / eff_clicks, 2) if eff_clicks > 0 else 0.0,
    }

    humanized = build_block8_humanized(meta, funnel, ops, top_reels, cfg)
    try:
        hook_attribution = build_hook_revenue_attribution(
            meta_cache_file=meta_cache_file,
            sync_file=sync_file,
            db_path=db_path,
        )
    except Exception as exc:
        hook_attribution = {
            "ok": False,
            "error": str(exc)[:180],
            "summary": {},
            "genes": [],
            "by_page": {},
            "recommended_actions": {"clone_targets": [], "prune_cooldowns": []},
        }
    res = {
        "ok": True,
        "block": 8,
        "timestamp": time.time(),
        "config": cfg,
        "sync_state": dict(_SYNC_STATE),
        "meta": meta,
        "funnel": funnel,
        "ops": ops,
        "per_account": per_account,
        "attribution_shares": attribution_shares,
        "hook_attribution": hook_attribution,
        "top_reels": top_reels,
        "history": history,
        "trend_points": trend_points,
        "unit_economics": unit_economics,
        "humanized": humanized,
    }
    if use_cache:
        with _B8_CACHE_LOCK:
            _B8_CACHE["ts"] = time.monotonic()
            _B8_CACHE["data"] = res
    return dict(res)


_HOOK_KEYWORD_MAP: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("hook::costco_4in1", "Costco $100 4-in-1 Switch", ("costco", "cien", "100", "4-in-1", "4 in 1", "cuatro")),
    ("hook::bitter_drops", "Cápsulas/Gotas Amargas vs Gomitas", ("capsulas amargas", "pastillas amargas", "dolor de estomago", "estomago", "capsula", "pastillas", "gotas", "amarg", "bitter", "drops", "tragar")),
    ("hook::9pm_craving", "9 PM Antojo / Cena", ("9pm", "9 pm", "nueve", "antojo", "cena", "pan dulce", "fridge")),
    ("hook::age_45_reset", "Después de los 45", ("cuarenta", "45+", "45 años", "después de los")),
    ("hook::walmart_4in1", "Walmart / Amazon EE. UU.", ("walmart", "amazon estados unidos")),
    ("hook::sugar_free_berry", "0g Azúcar Sabor Mora", ("cero azúcar", "cero azucar", "0g azúcar", "sin azúcar", "sin azucar", "mora")),
    ("hook::abuela_kitchen_flex", "Rutina Abuela Cocina", ("abuela", "cocina", "pastillas gigantes", "courtroom", "telenovela")),
    ("hook::morning_cafe_pair", "Mañana con Café", ("café", "cafe", "mañana", "desayuno")),
)

GRADE_WEIGHTS: dict[str, float] = {
    "WINNER": 2.2,
    "SCALE": 1.4,
    "TEST": 1.0,
    "PRUNE": 0.25,
}


def _infer_gene_from_text(text: str) -> tuple[str, str]:
    low = _fold_gene_text(text)
    if low:
        for gid, lbl, kws in _HOOK_KEYWORD_MAP:
            if any(_fold_gene_text(kw) in low for kw in kws):
                return gid, lbl
    return "hook::legacy_untagged", "Legacy Untagged Reels"


def _allocate_integer_shares(total: int, weights: list[float]) -> list[int]:
    n = len(weights)
    if n == 0:
        return []
    if total <= 0:
        return [0] * n
    clean_w = [max(0.0, float(w)) for w in weights]
    w_sum = sum(clean_w)
    if w_sum <= 0:
        clean_w = [1.0] * n
        w_sum = float(n)
    exact = [total * w / w_sum for w in clean_w]
    floors = [int(math.floor(x)) for x in exact]
    rem = total - sum(floors)
    order = sorted(range(n), key=lambda i: (-(exact[i] - floors[i]), -clean_w[i], i))
    for i in order[:rem]:
        floors[i] += 1
    return floors


def _allocate_float_shares(total: float, weights: list[float]) -> list[float]:
    n = len(weights)
    if n == 0:
        return []
    if total <= 0:
        return [0.0] * n
    clean_w = [max(0.0, float(w)) for w in weights]
    w_sum = sum(clean_w)
    if w_sum <= 0:
        clean_w = [1.0] * n
        w_sum = float(n)
    out = [round(total * w / w_sum, 2) for w in clean_w]
    delta = round(total - sum(out), 2)
    if abs(delta) > 0:
        top_idx = max(range(n), key=lambda i: clean_w[i])
        out[top_idx] = round(out[top_idx] + delta, 2)
    return out


def _grade_hook_gene(
    *,
    reels_count: int,
    views: int,
    hold_3s_pct: float,
    clicks: int,
    rpm_per_1k_views: float,
    median_rpm: float,
    comments: int = 0,
    comment_rate_pct: float = 0.0,
) -> tuple[str, float, str]:
    # Comment-Engine override (breaks Goodhart's Law on passive views): >=0.40% comment rate with >=20 comments
    # (e.g., Sofia #5 0.93%/676c & #7 0.41%/279c) is a proven DM-conversion engine!
    if comments >= 20 and comment_rate_pct >= 0.40:
        return "WINNER", GRADE_WEIGHTS["WINNER"], (
            f"Comment Engine ({comments} cmts, {comment_rate_pct:.2f}% cmt rate >= 0.40%, {clicks} clicks)"
        )

    winner_rpm_floor = max(1.5, median_rpm * 1.25)
    if (reels_count >= 2 or clicks >= 10) and (
        rpm_per_1k_views >= winner_rpm_floor or (hold_3s_pct >= 35.0 and clicks >= 8)
    ):
        return "WINNER", GRADE_WEIGHTS["WINNER"], (
            f"RPM ${rpm_per_1k_views:.2f} >= ${winner_rpm_floor:.2f} or {hold_3s_pct:.1f}% hold & {clicks} clicks"
        )

    prune_rpm_ceil = max(0.35, median_rpm * 0.35)
    if (
        (reels_count >= 3 or views >= 5000)
        and (hold_3s_pct < 24.0 or clicks == 0)
        and comment_rate_pct < 0.15
        and rpm_per_1k_views < prune_rpm_ceil
    ):
        return "PRUNE", GRADE_WEIGHTS["PRUNE"], (
            f"Low retention ({hold_3s_pct:.1f}% hold, {clicks} clicks, {comment_rate_pct:.2f}% cmt rate) & RPM ${rpm_per_1k_views:.2f} < ${prune_rpm_ceil:.2f}"
        )

    if reels_count >= 1 and (
        comment_rate_pct >= 0.25
        or hold_3s_pct >= 30.0
        or clicks >= 3
        or (median_rpm > 0 and rpm_per_1k_views >= median_rpm * 0.85)
    ):
        return "SCALE", GRADE_WEIGHTS["SCALE"], (
            f"Positive signal ({hold_3s_pct:.1f}% hold, {comment_rate_pct:.2f}% cmt rate, {clicks} clicks, RPM ${rpm_per_1k_views:.2f})"
        )

    return "TEST", GRADE_WEIGHTS["TEST"], "Exploration sample — gather more Reels & clicks"


def build_hook_revenue_attribution(
    *,
    meta_cache_file: Path | None = None,
    linktwin_cache_file: Path | None = None,
    subslugs_file: Path | None = None,
    tournament_log_file: Path | None = None,
    schedule_file: Path | None = None,
    strategy_state_file: Path | None = None,
    sync_file: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Deterministically join Block 9 hook genes, Meta views/hold, LinkTw.in clicks, and Amazon Lens revenue."""
    meta = _read_json(meta_cache_file or META_CACHE_FILE, {})
    if not isinstance(meta, dict):
        meta = {}
    lt_cache = _read_json(linktwin_cache_file or block5_links.LINKTWIN_CACHE_FILE, {})
    if not isinstance(lt_cache, dict):
        lt_cache = {}
    last_sync = _read_json(sync_file or LAST_SYNC_FILE, {})
    if not isinstance(last_sync, dict):
        last_sync = {}

    hook_map = block5_links.get_hook_attribution_map(
        subslugs_file=subslugs_file,
        linktwin_cache_file=linktwin_cache_file,
    )
    by_gene_slug: dict[tuple[str, str], str] = hook_map.get("by_gene") or {}
    slug_clicks: dict[str, int] = dict(hook_map.get("slug_clicks") or {})
    if not slug_clicks and isinstance(last_sync.get("linktwin_clicks"), dict):
        meta_keys = {"_source", "plan", "period_total", "period_cap", "unlimited"}
        slug_clicks = {
            str(k).strip().lower(): int(v)
            for k, v in last_sync["linktwin_clicks"].items()
            if k not in meta_keys and isinstance(v, (int, float))
        }

    # Build gene label lookup from strategy state + known hook catalog
    gene_labels: dict[str, str] = {gid: lbl for gid, lbl, _ in _HOOK_KEYWORD_MAP}
    strat_raw = _read_json(strategy_state_file or (DATA_DIR / "block9_experiments.json"), None)
    if isinstance(strat_raw, dict):
        for g in strat_raw.get("gene_memory") or []:
            if isinstance(g, dict):
                gid = str(g.get("gene_id") or f"{g.get('gene_key', '')}::{g.get('gene_value', '')}").strip()
                if gid and gid != "::":
                    gene_labels.setdefault(gid, str(g.get("label") or g.get("gene_value") or gid))
        for e in strat_raw.get("experiments") or []:
            if isinstance(e, dict) and e.get("gene_id"):
                gene_labels.setdefault(str(e["gene_id"]), str(e.get("hook_label") or e.get("title") or e["gene_id"]))
    elif isinstance(strat_raw, list):
        for e in strat_raw:
            if isinstance(e, dict) and e.get("gene_id"):
                gene_labels.setdefault(str(e["gene_id"]), str(e.get("hook_label") or e.get("title") or e["gene_id"]))

    # Accumulate per (page_key, gene_id) buckets
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    seen_files: set[tuple[str, str]] = set()

    def _ensure_bucket(pk: str, gid: str, label_hint: str = "") -> dict[str, Any]:
        key = (pk, gid)
        if key not in buckets:
            buckets[key] = {
                "page_key": pk,
                "gene_id": gid,
                "hook_label": label_hint or gene_labels.get(gid) or gid,
                "reels_count": 0,
                "views": 0,
                "hold_weighted_sum": 0.0,
                "hold_weight_denom": 0.0,
                "explicit_clicks": 0,
            }
        elif label_hint and buckets[key]["hook_label"] == gid:
            buckets[key]["hook_label"] = label_hint
        return buckets[key]

    def _add_obs(
        pk: str,
        gid: str,
        label_hint: str,
        views_i: int,
        hold_val: Any,
        reels_inc: int,
        clicks_i: int = 0,
        fname: str = "",
    ) -> None:
        b = _ensure_bucket(pk, gid, label_hint)
        if fname:
            seen_files.add((pk, fname))
        b["reels_count"] += max(0, reels_inc)
        b["views"] += max(0, views_i)
        b["explicit_clicks"] += max(0, clicks_i)
        if hold_val is not None:
            try:
                hv = float(hold_val)
                w = float(max(1, views_i))
                b["hold_weighted_sum"] += hv * w
                b["hold_weight_denom"] += w
            except (TypeError, ValueError):
                pass

    # 1. Block 9 tournament log
    tlog_raw = _read_json(tournament_log_file or (DATA_DIR / "block9_tournament_log.json"), [])
    tlog_items = tlog_raw.get("items") if isinstance(tlog_raw, dict) else tlog_raw
    if isinstance(tlog_items, list):
        for entry in tlog_items:
            if not isinstance(entry, dict):
                continue
            pk = str(entry.get("page_key") or _infer_page_key_from_name(str(entry.get("page_name") or ""))).strip().lower()
            if not pk:
                pk = "sofia"
            title_txt = str(entry.get("title") or entry.get("hook_label") or entry.get("caption") or "").strip()
            gid = str(entry.get("gene_id") or "").strip()
            inferred_lbl = ""
            if not gid:
                gid, inferred_lbl = _infer_gene_from_text(f"{title_txt} {entry.get('arm_a_hook') or ''}")
            lbl = str(entry.get("hook_label") or inferred_lbl or title_txt or gene_labels.get(gid) or gid)
            fname = str(entry.get("output_file") or entry.get("filename") or entry.get("winner_file") or "").strip()
            views_i = int(entry.get("views") or 0)
            rc = int(entry.get("reels_count") if entry.get("reels_count") is not None else 1)
            clicks_i = int(entry.get("clicks") or 0)
            _add_obs(pk, gid, lbl, views_i, entry.get("hold_3s_pct"), rc, clicks_i, fname=fname)

    # 2. Block 7 schedule / published entries
    sched_raw = _read_json(schedule_file or block7_publisher.SCHEDULE_FILE, [])
    if isinstance(sched_raw, list):
        for item in sched_raw:
            if not isinstance(item, dict):
                continue
            status = str(item.get("status") or "").strip().lower()
            if status in ("cancelled", "failed", "deleted"):
                continue
            fname = str(item.get("filename") or item.get("output_file") or "").strip()
            pk = str(
                item.get("page_key")
                or (pages_registry.infer_page_key_from_filename(fname) if fname else "")
                or _infer_page_key_from_name(str(item.get("page_name") or ""))
            ).strip().lower() or "sofia"
            if fname and (pk, fname) in seen_files:
                # Merge views/hold if tournament entry lacked them, without double-counting reel
                gid = str(item.get("gene_id") or "").strip()
                if not gid:
                    gid, _ = _infer_gene_from_text(f"{item.get('title') or ''} {item.get('caption') or ''}")
                if (pk, gid) in buckets and int(item.get("views") or 0) > 0 and buckets[(pk, gid)]["views"] == 0:
                    _add_obs(pk, gid, "", int(item.get("views") or 0), item.get("hold_3s_pct"), 0, int(item.get("clicks") or 0))
                continue
            gid = str(item.get("gene_id") or "").strip()
            title_txt = str(item.get("hook_label") or item.get("title") or item.get("caption") or "").strip()
            inferred_lbl = ""
            if not gid:
                gid, inferred_lbl = _infer_gene_from_text(title_txt)
            lbl = str(item.get("hook_label") or inferred_lbl or title_txt or gene_labels.get(gid) or gid)
            _add_obs(
                pk,
                gid,
                lbl,
                int(item.get("views") or 0),
                item.get("hold_3s_pct"),
                int(item.get("reels_count") if item.get("reels_count") is not None else 1),
                int(item.get("clicks") or 0),
                fname=fname,
            )

    # 3. SQLite published_reels (only when db_path explicitly passed or no isolated test files passed)
    if db_path is not None or (tournament_log_file is None and schedule_file is None):
        try:
            conn = block3_closer.init_db(db_path)
            try:
                rows = conn.execute(
                    "SELECT page_name, filename, caption FROM published_reels WHERE mode='publish_now'"
                ).fetchall()
            finally:
                conn.close()
            for r in rows:
                fname = str(r[1] or "").strip()
                pk = (pages_registry.infer_page_key_from_filename(fname) if fname else "") or _infer_page_key_from_name(str(r[0] or ""))
                if fname and (pk, fname) in seen_files:
                    continue
                gid, lbl = _infer_gene_from_text(f"{r[2] or ''} {fname}")
                _add_obs(pk, gid, lbl, 0, None, 1, 0, fname=fname)
        except Exception:
            pass

    # 4. Live Meta content rows merged from last_sync.json + meta.content_rows
    pages_with_explicit_views = {bpk for (bpk, _), b in buckets.items() if b["views"] > 0}
    raw_content_rows = merge_content_reel_rows(last_sync.get("meta_content_rows"), meta.get("content_rows"))
    if isinstance(raw_content_rows, list):
        for r in raw_content_rows:
            if not isinstance(r, dict):
                continue
            pk = str(r.get("page_key") or "").strip().lower() or _infer_page_key_from_name(str(r.get("page") or "Sofía Bienestar"))
            cap = str(r.get("caption") or "")
            gid, lbl = _infer_gene_from_text(cap)
            # Only add if this page doesn't already have explicit tournament/schedule telemetry covering views
            if (tournament_log_file is None and schedule_file is None) or pk not in pages_with_explicit_views:
                _add_obs(pk, gid, lbl, int(r.get("views") or 0), r.get("hold_3s_pct"), 1, 0)

    # 5. Reconcile against Meta Insights cache per page (ensures live S20 FE displays real views even if tournament logs lack views)
    by_page_meta = meta.get("by_page") if isinstance(meta.get("by_page"), dict) else {}
    if not by_page_meta and int(meta.get("views") or 0) > 0:
        by_page_meta = {"sofia": meta}
    for pk_raw, pm in by_page_meta.items():
        if not isinstance(pm, dict):
            continue
        pk = str(pk_raw).strip().lower()
        meta_views = int(pm.get("views") or 0)
        meta_hold = pm.get("hold_3s_pct")
        pk_buckets = [b for (bpk, _), b in buckets.items() if bpk == pk]
        recorded_views = sum(b["views"] for b in pk_buckets)
        if meta_views > recorded_views:
            delta_views = meta_views - recorded_views
            zero_view_buckets = [b for b in pk_buckets if b["views"] == 0]
            if zero_view_buckets:
                shares = _allocate_integer_shares(
                    delta_views,
                    [float(max(1, b["reels_count"])) for b in zero_view_buckets],
                )
                for b, dv in zip(zero_view_buckets, shares):
                    b["views"] += dv
                    if b["hold_weight_denom"] == 0 and meta_hold is not None:
                        b["hold_weighted_sum"] += float(meta_hold) * max(1, dv)
                        b["hold_weight_denom"] += float(max(1, dv))
            else:
                _add_obs(pk, "hook::legacy_untagged", "Legacy Untagged Reels", delta_views, meta_hold, max(1, int(bool(delta_views))))

    # 6. Extract authoritative Amazon Lens / Creator Connections revenue & orders per page
    page_sales_usd: dict[str, float] = {}
    page_orders: dict[str, int] = {}

    raw_lens_links = _read_json(block5_links.LENS_LINKS_FILE, {})
    deeplinks = (raw_lens_links.get("deeplinks") or {}) if isinstance(raw_lens_links, dict) else {}
    own_doc = _read_json(block5_links.OWNERSHIP_FILE, {})
    own_links = (own_doc.get("links") or {}) if isinstance(own_doc, dict) else {}

    earnings_map = last_sync.get("lens_earnings") or {}
    if not earnings_map and isinstance(lt_cache.get("lens_earnings"), dict):
        earnings_map = lt_cache["lens_earnings"]
    if isinstance(earnings_map, dict):
        for link_name, earn in earnings_map.items():
            if not isinstance(earn, dict):
                continue
            pk = block5_links.infer_page_key(str(link_name), str(deeplinks.get(link_name) or ""), own_links)
            page_sales_usd[pk] = round(page_sales_usd.get(pk, 0.0) + float(earn.get("sales_usd") or 0.0), 2)
            page_orders[pk] = page_orders.get(pk, 0) + int(earn.get("purchases") or 0)

    # Optional explicit per-page revenue/orders overrides in lt_cache or meta (helpful for tests & custom caches)
    for src_doc in (lt_cache, meta):
        for rev_key in ("amazon_by_page", "sales_by_page", "revenue_by_page"):
            mp = src_doc.get(rev_key)
            if isinstance(mp, dict) and not page_sales_usd:
                for k_pk, val in mp.items():
                    pk = str(k_pk).strip().lower()
                    if isinstance(val, dict):
                        page_sales_usd[pk] = round(page_sales_usd.get(pk, 0.0) + float(val.get("sales_usd") or val.get("revenue_usd") or 0.0), 2)
                        page_orders[pk] = page_orders.get(pk, 0) + int(val.get("orders") or val.get("purchases") or 0)
                    elif isinstance(val, (int, float)):
                        page_sales_usd[pk] = round(page_sales_usd.get(pk, 0.0) + float(val), 2)
        if isinstance(src_doc.get("orders_by_page"), dict) and not any(page_orders.values()):
            for k_pk, val in src_doc["orders_by_page"].items():
                pk = str(k_pk).strip().lower()
                if isinstance(val, (int, float)):
                    page_orders[pk] = int(val)

    # Ensure every revenue-bearing page has at least one bucket so ZERO dollars are leaked
    for pk, rev in list(page_sales_usd.items()):
        if rev > 0 and not any(bpk == pk for (bpk, _) in buckets):
            _add_obs(pk, "hook::legacy_untagged", "Legacy Untagged Reels", 0, None, 1)

    # 7. Attribute LinkTw.in clicks + Amazon revenue & orders per page cleanly
    all_pages = sorted({bpk for (bpk, _) in buckets})
    by_page_out: dict[str, dict[str, Any]] = {}

    for pk in all_pages:
        pk_keys = sorted([k for k in buckets if k[0] == pk], key=lambda k: k[1])
        bio_slug = block5_links.CANONICAL_PAGE_BIO_SLUGS.get(pk, "")
        fallback_keys: list[tuple[str, str]] = []

        for k in pk_keys:
            b = buckets[k]
            subslug = by_gene_slug.get(k, "")
            if subslug and subslug != bio_slug and subslug in slug_clicks:
                b["clicks"] = int(slug_clicks[subslug])
                b["attribution_mode"] = "direct_subslug"
                b["slug"] = subslug
            elif subslug and subslug != bio_slug:
                # Subslug registered even if 0 clicks in cache
                b["clicks"] = int(slug_clicks.get(subslug) or b["explicit_clicks"])
                b["attribution_mode"] = "direct_subslug"
                b["slug"] = subslug
            else:
                b["attribution_mode"] = "page_bio_fallback"
                b["slug"] = bio_slug
                fallback_keys.append(k)

        if fallback_keys:
            bio_clicks = int(slug_clicks.get(bio_slug) or 0)
            if bio_clicks > 0:
                fb_views = [float(buckets[k]["views"]) for k in fallback_keys]
                if sum(fb_views) > 0:
                    weights_c = fb_views
                else:
                    weights_c = [float(max(1, buckets[k]["reels_count"])) for k in fallback_keys]
                alloc_clicks = _allocate_integer_shares(bio_clicks, weights_c)
                for k, c_val in zip(fallback_keys, alloc_clicks):
                    buckets[k]["clicks"] = c_val
            else:
                for k in fallback_keys:
                    buckets[k]["clicks"] = int(buckets[k]["explicit_clicks"])

        # Revenue & order allocation on page `pk` (strict cent-exact conservation!)
        rev_usd = round(float(page_sales_usd.get(pk, 0.0)), 2)
        ord_tot = int(page_orders.get(pk, 0))
        pk_clicks = [float(buckets[k]["clicks"]) for k in pk_keys]
        pk_views = [float(buckets[k]["views"]) for k in pk_keys]
        if sum(pk_clicks) > 0:
            rev_weights = pk_clicks
        elif sum(pk_views) > 0:
            rev_weights = pk_views
        else:
            rev_weights = [float(max(1, buckets[k]["reels_count"])) for k in pk_keys]

        rev_cents = _allocate_integer_shares(int(round(rev_usd * 100)), rev_weights)
        ord_shares = _allocate_float_shares(float(ord_tot), rev_weights)

        for k, cents_i, ord_f in zip(pk_keys, rev_cents, ord_shares):
            buckets[k]["est_revenue_usd"] = round(cents_i / 100.0, 2)
            buckets[k]["est_orders"] = ord_f

        by_page_out[pk] = {
            "page_key": pk,
            "reels_count": sum(buckets[k]["reels_count"] for k in pk_keys),
            "views": sum(buckets[k]["views"] for k in pk_keys),
            "clicks": sum(buckets[k]["clicks"] for k in pk_keys),
            "est_orders": round(sum(buckets[k]["est_orders"] for k in pk_keys), 2),
            "est_revenue_usd": round(sum(buckets[k]["est_revenue_usd"] for k in pk_keys), 2),
        }

    # 8. Aggregate across pages by gene_id
    by_gene_agg: dict[str, dict[str, Any]] = {}
    for (pk, gid), b in buckets.items():
        agg = by_gene_agg.setdefault(
            gid,
            {
                "gene_id": gid,
                "hook_label": b["hook_label"],
                "page_keys": [],
                "reels_count": 0,
                "views": 0,
                "hold_weighted_sum": 0.0,
                "hold_weight_denom": 0.0,
                "clicks": 0,
                "est_orders": 0.0,
                "est_revenue_usd": 0.0,
                "modes": set(),
            },
        )
        if pk not in agg["page_keys"]:
            agg["page_keys"].append(pk)
        agg["reels_count"] += int(b["reels_count"])
        agg["views"] += int(b["views"])
        agg["hold_weighted_sum"] += float(b["hold_weighted_sum"])
        agg["hold_weight_denom"] += float(b["hold_weight_denom"])
        agg["clicks"] += int(b["clicks"])
        agg["est_orders"] = round(agg["est_orders"] + float(b["est_orders"]), 2)
        agg["est_revenue_usd"] = round(agg["est_revenue_usd"] + float(b["est_revenue_usd"]), 2)
        agg["modes"].add(b["attribution_mode"])

    # Compute raw RPMs to establish median_rpm
    raw_rpms = [
        round(g["est_revenue_usd"] / (g["views"] / 1000.0), 4)
        for g in by_gene_agg.values()
        if g["views"] > 0 and g["gene_id"] != "hook::legacy_untagged"
    ]
    if not raw_rpms:
        raw_rpms = [
            round(g["est_revenue_usd"] / (g["views"] / 1000.0), 4)
            for g in by_gene_agg.values()
            if g["views"] > 0
        ]
    median_rpm = float(statistics.median(raw_rpms)) if raw_rpms else 0.0

    genes_out: list[dict[str, Any]] = []
    grade_counts = {"WINNER": 0, "SCALE": 0, "TEST": 0, "PRUNE": 0}
    for gid, g in by_gene_agg.items():
        views_i = int(g["views"])
        clicks_i = int(g["clicks"])
        rev_f = round(float(g["est_revenue_usd"]), 2)
        hold_f = round(g["hold_weighted_sum"] / g["hold_weight_denom"], 1) if g["hold_weight_denom"] > 0 else 0.0
        ctr_f = round(100.0 * clicks_i / views_i, 3) if views_i > 0 else 0.0
        rpm_f = round(rev_f / (views_i / 1000.0), 2) if views_i > 0 else 0.0
        epc_f = round(rev_f / clicks_i, 2) if clicks_i > 0 else 0.0

        modes = g["modes"]
        if modes == {"direct_subslug"}:
            attr_mode = "direct_subslug"
        elif "direct_subslug" in modes:
            attr_mode = "mixed"
        else:
            attr_mode = "page_bio_fallback"

        cmts_i = int(g.get("comments") or 0)
        cmt_rate_f = round(100.0 * cmts_i / views_i, 3) if views_i > 0 else 0.0

        grade, weight, grade_reason = _grade_hook_gene(
            reels_count=int(g["reels_count"]),
            views=views_i,
            hold_3s_pct=hold_f,
            clicks=clicks_i,
            rpm_per_1k_views=rpm_f,
            median_rpm=median_rpm,
            comments=cmts_i,
            comment_rate_pct=cmt_rate_f,
        )
        grade_counts[grade] = grade_counts.get(grade, 0) + 1

        genes_out.append({
            "gene_id": gid,
            "hook_label": g["hook_label"],
            "page_keys": sorted(g["page_keys"]),
            "reels_count": int(g["reels_count"]),
            "views": views_i,
            "comments": cmts_i,
            "comment_rate_pct": cmt_rate_f,
            "hold_3s_pct": hold_f,
            "clicks": clicks_i,
            "ctr_pct": ctr_f,
            "est_orders": round(float(g["est_orders"]), 2),
            "est_revenue_usd": rev_f,
            "rpm_per_1k_views": rpm_f,
            "epc_usd": epc_f,
            "attribution_mode": attr_mode,
            "grade": grade,
            "selection_weight": weight,
            "grade_reason": grade_reason,
        })

    genes_out.sort(key=lambda x: (-x["est_revenue_usd"], -x["rpm_per_1k_views"], -x["clicks"], -x["views"], x["gene_id"]))

    total_views = sum(g["views"] for g in genes_out)
    total_clicks = sum(g["clicks"] for g in genes_out)
    total_orders = round(sum(g["est_orders"] for g in genes_out), 2)
    total_revenue_usd = round(sum(page_sales_usd.values()), 2)
    attributed_revenue_usd = round(sum(g["est_revenue_usd"] for g in genes_out), 2)
    revenue_delta_usd = round(attributed_revenue_usd - total_revenue_usd, 2)

    clone_targets = [
        {"gene_id": g["gene_id"], "hook_label": g["hook_label"], "grade": g["grade"], "weight": g["selection_weight"], "rpm_per_1k_views": g["rpm_per_1k_views"]}
        for g in genes_out
        if g["grade"] in ("WINNER", "SCALE") and g["gene_id"] != "hook::legacy_untagged"
    ][:5]
    prune_cooldowns = [
        {"gene_id": g["gene_id"], "hook_label": g["hook_label"], "grade": g["grade"], "weight": g["selection_weight"], "reason": g["grade_reason"]}
        for g in genes_out
        if g["grade"] == "PRUNE" and g["gene_id"] != "hook::legacy_untagged"
    ]

    return {
        "ok": True,
        "generated_at": time.time(),
        "generated_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        "median_rpm_per_1k_views": round(median_rpm, 2),
        "summary": {
            "total_views": total_views,
            "total_clicks": total_clicks,
            "total_orders": total_orders,
            "total_revenue_usd": total_revenue_usd,
            "attributed_revenue_usd": attributed_revenue_usd,
            "revenue_delta_usd": revenue_delta_usd,
            "winners_count": grade_counts["WINNER"],
            "scale_count": grade_counts["SCALE"],
            "test_count": grade_counts["TEST"],
            "prune_count": grade_counts["PRUNE"],
        },
        "genes": genes_out,
        "by_page": by_page_out,
        "recommended_actions": {
            "clone_targets": clone_targets,
            "prune_cooldowns": prune_cooldowns,
        },
    }
