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
import os
import re
import sqlite3
import threading
import time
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
_SYNC_STATE: dict[str, Any] = {
    "running": False,
    "last_sync_ts": 0.0,
    "last_error": "",
    "syncs_total": 0,
}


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


def sync_meta_insights_in_brave(*, cache_file: Path | None = None, pages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Pull live Meta Business Suite Insights Overview across ALL active pages (Sofía, Carlos, Doña Lupita)."""
    target_pages = pages if pages is not None else pages_registry.get_active_pages()
    if not target_pages:
        target_pages = [{"page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": DEFAULT_ASSET_ID}]

    by_page: dict[str, dict[str, Any]] = {}
    with block3_closer._BRAVE_LOCK:
        for pg in target_pages:
            aid = str(pg.get("asset_id") or "").strip()
            pk = str(pg.get("page_key") or "sofia").strip().lower()
            pname = str(pg.get("page_name") or pk).strip()
            if not aid:
                continue
            by_page[pk] = _sync_single_page_insights(aid, pk, pname)

    agg = aggregate_meta_insights_by_page(by_page)
    if not agg.get("ok"):
        return {"ok": False, "error": "Could not parse Meta Insights metrics from Brave screen", "by_page": by_page}

    _write_json(cache_file or META_CACHE_FILE, agg)
    return agg


def push_lens_earnings_update(lens_window: str, lens_earnings: dict[str, Any], *, sync_file: Path | None = None) -> dict[str, Any]:
    """Accept a fresh Amazon Lens earnings push and persist cleanly into ~/rootation/monitor/last_sync.json."""
    if not isinstance(lens_earnings, dict) or not lens_earnings:
        return {"ok": False, "error": "lens_earnings dictionary is required"}
    p = sync_file or LAST_SYNC_FILE
    d = _read_json(p, {})
    d["synced_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    d["status"] = "ok"
    if lens_window:
        d["lens_window"] = lens_window
    cur = dict(d.get("lens_earnings") or {})
    cur.update(lens_earnings)
    d["lens_earnings"] = cur
    _write_json(p, d)
    summary = collect_block8_status()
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

        summary = collect_block8_status()
        record_telemetry_snapshot(summary)
        _SYNC_STATE["last_sync_ts"] = time.time()
        _SYNC_STATE["syncs_total"] += 1
        ms = round((time.monotonic() - t0) * 1000, 1)

        if callable(on_event):
            try:
                f = summary["funnel"]
                m = summary["meta"]
                on_event("ok", f"Block 8 telemetry synced ({ms}ms): {m.get('views_raw', '0')} views, {f['linktwin_clicks']} clicks, ${f['sales_usd']:.2f} ({f['orders']} orders)")
            except Exception:
                pass

        return {"ok": True, "latency_ms": ms, "meta": meta_res, "linktwin": lt_res}
    except Exception as e:
        _SYNC_STATE["last_error"] = str(e)[:180]
        return {"ok": False, "error": str(e)[:180]}
    finally:
        _SYNC_STATE["running"] = False
        _SYNC_LOCK.release()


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
        except Exception as e:
            if callable(on_event):
                try:
                    on_event("fault", f"Block 8 telemetry daemon fault: {str(e)[:160]}")
                except Exception:
                    pass
            sleep_sec = min(sleep_sec, 300.0)
        time.sleep(max(60.0, sleep_sec))


def compute_funnel_metrics(meta: dict[str, Any], b5: dict[str, Any]) -> dict[str, Any]:
    tot = b5.get("totals") or {}
    geo = b5.get("geo") or {}
    views = int(meta.get("views") or 0)
    viewers = int(meta.get("viewers") or 0)
    views_3s = int(meta.get("views_3s") or 0)
    visits = int(meta.get("visits") or 0)
    lt_clicks = int(tot.get("linktwin_period_clicks") or 0)
    lens_clicks = int(tot.get("lens_clicks") or 0)
    atc = int(tot.get("added_to_cart") or 0)
    orders = int(tot.get("purchases") or 0)
    sales = round(float(tot.get("sales_usd") or 0.0), 2)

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


def collect_block8_status(*, meta_cache_file: Path | None = None, sync_file: Path | None = None, db_path: Path | None = None) -> dict[str, Any]:
    meta = _read_json(meta_cache_file or META_CACHE_FILE, {})
    last_sync = _read_json(sync_file or LAST_SYNC_FILE, {})
    b5 = block5_links.build_link_registry(sync_file=sync_file)
    funnel = compute_funnel_metrics(meta, b5)

    # Operations counts across ALL active pages (Sofía + Carlos + Doña Lupita)
    dm_rates = block3_closer.get_rate_stats("direct_dm", db_path=db_path, all_pages=True)
    c_rates = block4_comments.get_comment_rates(db_path=db_path, all_pages=True)
    p_rates = block7_publisher.get_publish_rates(db_path=db_path)
    dna = buyer_memory.build_clientele_dna(db_path=db_path)

    ops = {
        "dms_24h": int(dm_rates.get("day_count") or 0),
        "c2dms_24h": int((c_rates.get("c2dm") or {}).get("day_count") or 0),
        "public_24h": int((c_rates.get("public_comment") or {}).get("day_count") or 0),
        "buyer_profiles": int(dna.get("total_profiles") or 0),
        "published_total": int(p_rates.get("total_published") or 0),
        "ready_reels": len(block6_factory.list_ready_reels()),
    }

    # Per-account unified scorecard (Meta 28d + LinkTw.in + Amazon Lens + 24h bot ops + Strategy)
    by_page_meta = meta.get("by_page") if isinstance(meta.get("by_page"), dict) else {}
    links_rows = b5.get("links") or []
    per_account: list[dict[str, Any]] = []
    for pg in pages_registry.load_pages():
        pk = str(pg.get("page_key") or "").strip().lower()
        aid = str(pg.get("asset_id") or "").strip()
        pm = by_page_meta.get(pk) or {}
        if not pm and pk == "sofia" and not by_page_meta and meta.get("views"):
            pm = meta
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
        pg_dm = block3_closer.get_rate_stats("direct_dm", db_path=db_path, asset_id=aid) if aid else {"day_count": 0}
        pg_cm = block4_comments.get_comment_rates(db_path=db_path, asset_id=aid) if aid else {"c2dm": {"day_count": 0}, "public_comment": {"day_count": 0}}
        per_account.append({
            "page_key": pk,
            "page_name": pg.get("page_name") or pk,
            "enabled": bool(pg.get("enabled")),
            "mode": pg.get("mode") or "exploit",
            "audience": pg.get("audience") or "",
            "bio_link": pg.get("bio_link") or "",
            "views": int(pm.get("views") or 0),
            "views_raw": pm.get("views_raw") or format_compact_number(int(pm.get("views") or 0)),
            "viewers": int(pm.get("viewers") or 0),
            "hold_3s_pct": pm.get("hold_3s_pct"),
            "watch_time": pm.get("watch_time") or "—",
            "net_follows": int(pm.get("net_follows") or 0),
            "visits": int(pm.get("visits") or 0),
            "conversations": int(pm.get("conversations") or 0),
            "response_rate_pct": pm.get("response_rate_pct"),
            "linktwin_clicks": unique_lt_clicks,
            "lens_clicks": sum(int(r.get("lens_clicks") or 0) for r in pg_links),
            "atc": sum(int(r.get("added_to_cart") or 0) for r in pg_links),
            "orders": sum(int(r.get("purchases") or 0) for r in pg_links),
            "sales_usd": round(sum(float(r.get("sales_usd") or 0.0) for r in pg_links), 2),
            "dms_24h": int(pg_dm.get("day_count") or 0),
            "c2dms_24h": int((pg_cm.get("c2dm") or {}).get("day_count") or 0),
            "public_24h": int((pg_cm.get("public_comment") or {}).get("day_count") or 0),
        })

    # Top Reels performance from last_sync.json meta_content_rows
    raw_rows = last_sync.get("meta_content_rows") or []
    top_reels = sorted(
        [
            {
                "page": r.get("page") or "Sofía Bienestar",
                "caption": (r.get("caption") or "")[:95],
                "published": r.get("published_label") or "",
                "views": int(r.get("views") or 0),
                "viewers": int(r.get("viewers") or 0),
                "hold_3s_pct": r.get("hold_3s_pct"),
                "avg_watch_sec": r.get("avg_watch_sec"),
                "likes": int(r.get("likes") or 0),
                "comments": int(r.get("comments") or 0),
                "shares": int(r.get("shares") or 0),
                "saves": int(r.get("saves") or 0),
            }
            for r in raw_rows
            if isinstance(r, dict)
        ],
        key=lambda x: -x["views"],
    )[:12]

    cfg = load_config()
    history = get_telemetry_history(12, db_path=db_path)
    humanized = build_block8_humanized(meta, funnel, ops, top_reels, cfg)
    return {
        "ok": True,
        "block": 8,
        "timestamp": time.time(),
        "config": cfg,
        "sync_state": dict(_SYNC_STATE),
        "meta": meta,
        "funnel": funnel,
        "ops": ops,
        "per_account": per_account,
        "top_reels": top_reels,
        "history": history,
        "humanized": humanized,
    }
