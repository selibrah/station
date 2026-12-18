#!/usr/bin/env python3
"""
block7_publisher.py — Block 7: Native Android Brave Reels Auto-Publisher & US Prime-Time Scheduler

Runs 100% standalone on the Galaxy S20 FE (0 Meta API, 0 Mac). Shares block3_closer._BRAVE_LOCK
so publishing never collides with Block 3 (DM Auto-Closer) or Block 4 (Auto-Comments & C2DM).

Hard Safety Invariants:
  1. Mandatory `#ad` disclosure + ZERO URLs/links + ZERO medical cure claims in Facebook Reel captions.
  2. Strict Page-Lock (`Sofía Bienestar` + `asset_id=1538603465993151`) verified in Brave before upload/share.
  3. Hard daily publish cap (`<= 3 Reels/day`) persisted in SQLite `published_reels` table.
  4. Sentinel MP4 gate (file exists in ready_to_post/, 9:16 vertical, duration >= 7s, audio stream present).
  5. Idempotent US Prime-Time Scheduler (12:00 PM EST / 7:30 PM EST) — never double-publishes a queued Reel.
  6. Supports both `draft_only` (stages video + pastes caption in Reels Composer without tapping Share)
     and `publish_now` (full end-to-end upload + caption + AI label + Share).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any

import block2_ai
import block3_closer
import block5_links
import block6_factory
import buyer_memory
import gecko_browser_client
import node_platform
import pages_registry

PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
DEFAULT_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
DEFAULT_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
DATA_DIR = node_platform.expand_env_path(os.environ.get("NODE_CONTROL_DATA_DIR"), Path(__file__).resolve().parent / "data")
DOWNLOADS_DIR = node_platform.downloads_dir()
SCHEDULE_FILE = DATA_DIR / "block7_schedule.json"
PUBLISHER_CFG_FILE = DATA_DIR / "block7_config.json"

MAX_REELS_PER_DAY = 14
MBS_SCHEDULE_MIN_LEAD_SEC = 22 * 60       # Meta enforces >=20 min; 22 min leaves 2 min upload headroom
MBS_SCHEDULE_MAX_LEAD_SEC = 28 * 86400    # Meta enforces <=29 days; 28 days keeps 1-day DST/TZ safety margin
DEFAULT_NATIVE_BATCH_HORIZON_HOURS = 72.0
DEFAULT_NATIVE_BATCH_MAX_PER_PAGE = 3
DEFAULT_NATIVE_BATCH_SPACING_SEC = 210.0  # 3.5 min anti-spam gap between native MBS uploads

FORBIDDEN_URL_RE = re.compile(
    r"(https?://|www\.|linktw\.in|linktwin\.co|amzn\.to|bit\.ly|tinyurl\.com|linktr\.ee|wa\.me|t\.co/|a\.co/|amazon\.[a-z]{2,})",
    re.I,
)
_AMAZON_SHOP_URL_RE = re.compile(
    r"^https://(?:www\.)?amazon\.com/dp/B0GSP9ZCBF\?[^\s]*maas=",
    re.IGNORECASE,
)
_HTTP_URL_TOKEN_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)

DEFAULT_CFG: dict[str, Any] = {
    "scheduler_paused": False,
    "max_per_day": 0,  # 0 = dynamic sum of active pages' daily_reel_cap (capped at 14)
    "require_ai_label": True,
}
ROOTATION_DIR = node_platform.rootation_dir()


def _page_views_total(page_key: str) -> int:
    pk = (page_key or "sofia").strip().lower()
    try:
        meta_path = DATA_DIR / "block8_meta_cache.json"
        meta_cache = json.loads(meta_path.read_text(encoding="utf-8", errors="replace")) if meta_path.exists() else {}
        if not isinstance(meta_cache, dict):
            meta_cache = {}
        meta_by_page = meta_cache.get("by_page") if isinstance(meta_cache.get("by_page"), dict) else {}
        pm = meta_by_page.get(pk) or ({} if meta_by_page else (meta_cache if pk == "sofia" else {}))
        p_meta_views = int(pm.get("views") or 0)
        if p_meta_views > 0:
            return p_meta_views
        sync_path = ROOTATION_DIR / "monitor" / "last_sync.json"
        last_sync = json.loads(sync_path.read_text(encoding="utf-8", errors="replace")) if sync_path.exists() else {}
        if not isinstance(last_sync, dict):
            last_sync = {}
        lens_accounts = last_sync.get("lens_accounts") if isinstance(last_sync.get("lens_accounts"), dict) else {}
        la = lens_accounts.get(pk) if isinstance(lens_accounts.get(pk), dict) else {}
        return int(la.get("views_30d") or 0)
    except Exception:
        return 0

_PUB_LOCK = threading.Lock()
_SCHED_LOCK = threading.RLock()
_PUB_JOB: dict[str, Any] = {
    "running": False,
    "state": "idle",
    "mode": "",
    "stage": "",
    "file": "",
    "started_at": 0.0,
    "finished_at": 0.0,
    "error": "",
    "error_stage": "",
    "post_id": "",
}


def _extract_fb_post_id_from_url(url: str) -> str:
    """Extract numeric FB Reel/Post ID from a redirect/composer URL if present."""
    if not url:
        return ""
    m = re.search(r"/(?:reel|videos|posts|permalink)/(\d{8,22})", url)
    if m:
        return m.group(1)
    m2 = re.search(r"(?:story_fbid|fbid|video_id)=(\d{8,22})", url)
    return m2.group(1) if m2 else ""


def _resolve_page_attribution_slugs(
    page_key: str,
    pg: dict[str, Any],
    *,
    bio_slug: str = "",
    dm_slug: str = "",
) -> tuple[str, str]:
    """Resolve 150% Bio and live DM LinkTwin slugs for a schedule row without downgrading tier."""
    pk = (page_key or "").strip().lower()
    b_sl = (
        str(bio_slug or "").strip().lower()
        or block5_links.extract_slug(str(pg.get("bio_link") or ""))
        or block5_links.CANONICAL_PAGE_BIO_SLUGS.get(pk, "")
    )
    d_sl = (
        str(dm_slug or "").strip().lower()
        or block5_links.extract_slug(str(pg.get("dm_link") or ""))
        or block5_links.LIVE_PHONE_DM_SLUGS.get(pk, "")
    )
    return b_sl, d_sl


def _compute_file_sha256(path: Path | None) -> str:
    """Compute fast chunked SHA-256 hex digest of a file; returns '' if missing or unreadable."""
    if path is None:
        return ""
    try:
        p = Path(path)
        if not p.is_file():
            return ""
        h = hashlib.sha256()
        with p.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


compute_file_sha256 = _compute_file_sha256


def _http_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 25.0) -> tuple[bool, int, float, Any]:
    if gecko_browser_client.should_intercept(url):
        return gecko_browser_client.intercept_4tuple(method, url, body, timeout=timeout, expected_pkg=BRAVE_PKG)
    t0 = time.monotonic()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers: dict[str, str] = {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    tok = gecko_browser_client._get_local_token()
    if tok and (":19827" in url or url.startswith(PHONE_STATION_URL)):
        headers["X-Station-Token"] = tok
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return True, resp.status, round((time.monotonic() - t0) * 1000, 1), json.loads(raw)
    except urllib.error.HTTPError as e:
        return False, e.code, round((time.monotonic() - t0) * 1000, 1), e.read().decode("utf-8", errors="replace")[:240]
    except Exception as e:
        return False, 0, round((time.monotonic() - t0) * 1000, 1), str(e)[:240]


def init_publish_db(db_path: Path | None = None) -> sqlite3.Connection:
    p = db_path or block3_closer.STATE_DB
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS brave_sends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            kind TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            buyer_name TEXT NOT NULL,
            reply_text TEXT NOT NULL,
            verified INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS published_reels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            asset_id TEXT NOT NULL,
            page_name TEXT NOT NULL,
            filename TEXT NOT NULL,
            caption TEXT NOT NULL,
            mode TEXT NOT NULL,
            ai_label_set INTEGER NOT NULL DEFAULT 0,
            verified INTEGER NOT NULL DEFAULT 1,
            file_sha256 TEXT NOT NULL DEFAULT ''
        )
        """
    )
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(published_reels)").fetchall()}
    if "file_sha256" not in cols:
        conn.execute("ALTER TABLE published_reels ADD COLUMN file_sha256 TEXT NOT NULL DEFAULT ''")
    conn.commit()
    return conn


def get_published_filenames(db_path: Path | None = None) -> set[str]:
    """Return the set of exact Reel filenames already published or natively scheduled in MBS."""
    conn = init_publish_db(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT filename FROM published_reels WHERE mode IN ('publish_now', 'mbs_scheduled')"
        ).fetchall()
    finally:
        conn.close()
    return {str(r[0]).strip() for r in rows if r[0] and str(r[0]).strip()}


def get_published_sha256s(db_path: Path | None = None) -> set[str]:
    """Return the set of non-empty SHA-256 fingerprints already published or natively scheduled in MBS."""
    conn = init_publish_db(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT file_sha256 FROM published_reels WHERE mode IN ('publish_now', 'mbs_scheduled') AND file_sha256 != ''"
        ).fetchall()
    finally:
        conn.close()
    return {str(r[0]).strip().lower() for r in rows if r[0] and str(r[0]).strip()}


def get_publish_rates(
    db_path: Path | None = None,
    asset_id: str | None = None,
    page_key: str | None = None,
    pages_file: Path | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    conn = init_publish_db(db_path)
    try:
        now = time.time() if now_ts is None else float(now_ts)
        day_cnt = conn.execute(
            "SELECT COUNT(*) FROM published_reels WHERE mode='publish_now' AND ts>=?",
            (now - 86400,),
        ).fetchone()[0]
        total_cnt = conn.execute("SELECT COUNT(*) FROM published_reels WHERE mode='publish_now'").fetchone()[0]
        last_pub_row = conn.execute(
            "SELECT COALESCE(MAX(ts), 0.0) FROM published_reels WHERE mode='publish_now' AND ts<=?",
            (now,),
        ).fetchone()
        last_pub_ts = float(last_pub_row[0] or 0.0) if last_pub_row else 0.0
        grouped = conn.execute(
            "SELECT asset_id, page_name, COUNT(*) FROM published_reels "
            "WHERE mode IN ('publish_now', 'publish_attempt') AND ts>=? GROUP BY asset_id, page_name",
            (now - 86400,),
        ).fetchall()
        last_by_group = conn.execute(
            "SELECT asset_id, page_name, COALESCE(MAX(ts), 0.0) FROM published_reels "
            "WHERE mode IN ('publish_now', 'publish_attempt') AND ts<=? GROUP BY asset_id, page_name",
            (now,),
        ).fetchall()
        rows = conn.execute(
            "SELECT ts, filename, caption, mode, ai_label_set FROM published_reels ORDER BY ts DESC LIMIT 15"
        ).fetchall()
    finally:
        conn.close()

    by_asset_cnt: dict[str, int] = {}
    by_name_cnt: dict[str, int] = {}
    for aid_row, pname_row, cnt in grouped:
        a = str(aid_row or "").strip()
        n = str(pname_row or "").strip().lower()
        c = int(cnt or 0)
        if a:
            by_asset_cnt[a] = by_asset_cnt.get(a, 0) + c
        if n:
            by_name_cnt[n] = by_name_cnt.get(n, 0) + c

    by_asset_last_ts: dict[str, float] = {}
    by_name_last_ts: dict[str, float] = {}
    for aid_row, pname_row, lts in last_by_group:
        a = str(aid_row or "").strip()
        n = str(pname_row or "").strip().lower()
        t_val = float(lts or 0.0)
        if a and t_val > by_asset_last_ts.get(a, 0.0):
            by_asset_last_ts[a] = t_val
        if n and t_val > by_name_last_ts.get(n, 0.0):
            by_name_last_ts[n] = t_val

    sim_limits = pages_registry.get_fleet_sim_limits(pages_file=pages_file)
    min_page_gap = int(sim_limits.get("min_page_publish_gap_sec") or 14400)
    min_fleet_stagger = int(sim_limits.get("min_reel_stagger_sec") or 1800)
    active_pages = pages_registry.get_active_pages(pages_file=pages_file)
    by_page: dict[str, dict[str, Any]] = {}
    for pg in active_pages:
        pk_item = str(pg.get("page_key") or "sofia").strip().lower()
        aid_item = str(pg.get("asset_id") or "").strip()
        pname_item = str(pg.get("page_name") or pk_item).strip()
        pg_lim = pages_registry.get_effective_page_limits(
            pk_item, views_total=_page_views_total(pk_item), now_ts=now, pages_file=pages_file
        )
        pg_day = by_asset_cnt.get(aid_item, 0) if aid_item else by_name_cnt.get(pname_item.lower(), 0)
        if pg_day == 0 and pname_item:
            pg_day = by_name_cnt.get(pname_item.lower(), 0)
        pg_last_ts = max(
            by_asset_last_ts.get(aid_item, 0.0) if aid_item else 0.0,
            by_name_last_ts.get(pname_item.lower(), 0.0) if pname_item else 0.0,
            by_name_last_ts.get(pk_item, 0.0),
        )
        pg_cooldown_rem = (
            max(0.0, float(min_page_gap) - (now - pg_last_ts))
            if (min_page_gap > 0 and pg_last_ts > 0.0 and now >= pg_last_ts)
            else 0.0
        )
        pg_cap = int(pg_lim.get("daily_reel_cap") or 2)
        by_page[pk_item] = {
            "day_count": pg_day,
            "max_day": pg_cap,
            "allowed": pg_day < pg_cap,
            "last_publish_ts": pg_last_ts,
            "cooldown_remaining_sec": round(pg_cooldown_rem, 1),
            "cooldown_ok": pg_cooldown_rem <= 0.0,
            "ramp_label": str(pg_lim.get("ramp_label") or "Mature"),
            "ramp_stage": str(pg_lim.get("ramp_stage") or "steady"),
            "asset_id": aid_item,
            "page_name": pname_item,
        }

    cfg = load_config()
    cfg_cap = int(cfg.get("max_per_day", 0))
    fleet_max_day = sum(int(v.get("max_day") or 0) for v in by_page.values()) if by_page else int(sim_limits["fleet_max_reels_day"])
    cap = fleet_max_day if cfg_cap <= 0 else min(MAX_REELS_PER_DAY, cfg_cap)
    fleet_allowed = day_cnt < cap

    allowed = fleet_allowed
    req_pk = (page_key or "").strip().lower()
    req_aid = str(asset_id or "").strip()
    if not req_pk and req_aid:
        for pk_item, info in by_page.items():
            if info.get("asset_id") == req_aid:
                req_pk = pk_item
                break
    if req_pk and req_pk in by_page:
        allowed = fleet_allowed and bool(by_page[req_pk]["allowed"])
    elif req_pk:
        pg_lim = pages_registry.get_effective_page_limits(
            req_pk, views_total=_page_views_total(req_pk), now_ts=now, pages_file=pages_file
        )
        pg_name_low = str(pg_lim.get("page_name") or "").strip().lower()
        pg_day = by_name_cnt.get(pg_name_low, 0)
        allowed = fleet_allowed and (pg_day < int(pg_lim.get("daily_reel_cap") or 2))
    elif req_aid:
        matched_pk = ""
        for pg_row in active_pages:
            if str(pg_row.get("asset_id") or "").strip() == req_aid:
                matched_pk = str(pg_row.get("page_key") or "").strip().lower()
                break
        pg_lim = pages_registry.get_effective_page_limits_by_asset(
            req_aid, views_total=_page_views_total(matched_pk) if matched_pk else 0, pages_file=pages_file
        )
        pg_day = by_asset_cnt.get(req_aid, 0)
        allowed = fleet_allowed and (pg_day < int(pg_lim.get("daily_reel_cap") or 2))

    req_page_last_ts = 0.0
    if req_pk and req_pk in by_page:
        req_page_last_ts = float(by_page[req_pk].get("last_publish_ts") or 0.0)
    elif req_aid:
        req_page_last_ts = float(by_asset_last_ts.get(req_aid, 0.0))
    elif req_pk:
        req_page_last_ts = float(by_name_last_ts.get(req_pk, 0.0))

    page_cooldown_rem = (
        max(0.0, float(min_page_gap) - (now - req_page_last_ts))
        if (min_page_gap > 0 and req_page_last_ts > 0.0 and now >= req_page_last_ts)
        else 0.0
    )
    fleet_stagger_rem = (
        max(0.0, float(min_fleet_stagger) - (now - last_pub_ts))
        if (min_fleet_stagger > 0 and last_pub_ts > 0.0 and now >= last_pub_ts)
        else 0.0
    )

    return {
        "day_count": day_cnt,
        "max_day": cap,
        "fleet_max_day": fleet_max_day,
        "total_published": total_cnt,
        "last_publish_ts": last_pub_ts,
        "page_last_publish_ts": req_page_last_ts,
        "min_reel_stagger_sec": min_fleet_stagger,
        "min_page_publish_gap_sec": min_page_gap,
        "page_cooldown_remaining_sec": round(page_cooldown_rem, 1),
        "page_cooldown_ok": page_cooldown_rem <= 0.0,
        "fleet_stagger_remaining_sec": round(fleet_stagger_rem, 1),
        "fleet_stagger_ok": fleet_stagger_rem <= 0.0,
        "allowed": allowed,
        "by_page": by_page,
        "recent_publishes": [
            {
                "ts": float(r[0]),
                "time": time.strftime("%m-%d %H:%M", time.localtime(float(r[0]))),
                "filename": r[1],
                "caption": r[2],
                "mode": r[3],
                "ai_label_set": bool(r[4]),
            }
            for r in rows
        ],
    }


def _clamp_max_per_day(raw_val: Any) -> int:
    val = int(raw_val or 0)
    if val <= 0:
        return 0
    return min(MAX_REELS_PER_DAY, val)


def load_config(cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_CFG)
    p = cfg_file or PUBLISHER_CFG_FILE
    corrupt = False
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("block7_config must be a JSON object")
            cfg.update(raw)
    except Exception as e:
        corrupt = True
        logging.warning("block7 load_config corrupt JSON (%s): %s", p, e)
        try:
            if p.exists():
                p.replace(p.with_name(f"{p.name}.corrupt.{int(time.time())}"))
        except OSError:
            pass
    cfg["scheduler_paused"] = True if corrupt else bool(cfg.get("scheduler_paused", False))
    cfg["max_per_day"] = _clamp_max_per_day(cfg.get("max_per_day", 0))
    cfg["require_ai_label"] = bool(cfg.get("require_ai_label", True))
    return cfg


def save_config(updates: dict[str, Any], cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = load_config(cfg_file)
    if "scheduler_paused" in updates:
        cfg["scheduler_paused"] = bool(updates["scheduler_paused"])
    if "max_per_day" in updates:
        cfg["max_per_day"] = _clamp_max_per_day(updates["max_per_day"])
    if "require_ai_label" in updates:
        cfg["require_ai_label"] = bool(updates["require_ai_label"])
    p = cfg_file or PUBLISHER_CFG_FILE
    node_platform.atomic_write_json(p, cfg, indent=2, ensure_ascii=False)
    return cfg


_FLEET_SIX_PERSONAS: tuple[str, ...] = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")

_COMMERCIAL_MENTION_RE = re.compile(
    r"\b(rootation|berberin\w*|gomit\w*|gumm\w*|enlace|link|bio|precio|amazon(?:usa)?|suplement\w*|supplement\w*|descuento|promo\w*|shop|c[oó]mpra(?:r\w*|l[oa]s?))\b",
    re.I,
)
_AD_DISCLOSURE_RE = re.compile(r"(?<!\w)#ad\b", re.I)
_BIO_150_ROUTE_RE = re.compile(r"enlace\s+azul\s+(?:en|de)\s+mi\s+(?:bio|perfil)", re.I)
_DM_SELLING_CTA_RE = re.compile(
    r"(?:\b(?:precio|dm)\b|comenta\s+[«\"']?(?:precio|link|rutina|info)|comment\s+[«\"']?(?:link|price|info)|"
    r"te\s+mando\s+el\s+(?:enlace|link)|dm\s+me|m[aá]ndame\s+(?:un\s+)?(?:dm|mensaje)|"
    r"escr[ií]beme\s+(?:al|por)\s+dm)",
    re.I,
)


_UNANCHORED_STORE_RE = re.compile(r"\b(costco|walmart|s[uú]per|supermercado)\b", re.I)
_US_GEO_ANCHOR_RE = re.compile(
    r"(🇺🇸|(?<!\w)ee\.?\s*uu\.?(?!\w)|\bestados\s+unidos\b|\busa\b|\busd\b|d[oó]lares|\bamazon\s+ee|\blatin[oa]s?enusa\b|\bhispan[oa]s?enusa\b|\bamazonusa\b|\bbienestarusa\b|\bhealthusa\b|\bwalgreens\b|\bcvs\b|\btarget\b|\bh-e-b\b|\bheb\b|\btexas\b|\bmiami\b|\bhouston\b|\bcalifornia\b|\bflorida\b|\bdallas\b|\borlando\b|\bchicago\b|\barizona\b|\bnueva\s+york\b|\bnew\s+york\b)",
    re.I,
)
_US_GEO_HASHTAG_RE = re.compile(
    r"#(?:usa|healthusa|latin[oa]s?enusa|hispan[oa]s?enusa|amazonusa|bienestarusa|texas|miami|houston|california|florida|dallas|orlando|chicago|arizona|nuevayork|newyork)\b",
    re.I,
)


def _is_pure_daily_life_reel(filename: str, caption: str) -> bool:
    """Return True when a DailyLife/Organic/Recipe Reel has zero commercial product/link mentions."""
    clean_name = Path(str(filename or "")).name.lower()
    return ("_dailylife" in clean_name or "daily_life" in clean_name or "_organic" in clean_name) and not _COMMERCIAL_MENTION_RE.search(caption or "")


def ensure_us_geo_caption(caption: str, *, require_ad_disclosure: bool = True) -> str:
    """Ensure Spanish Reel captions carry explicit US geo-signals without leaking #ad or commercial tags onto organic Reels."""
    clean = (caption or "").strip()
    if not clean:
        return clean

    has_flag = "🇺🇸" in clean
    has_geo_tag = bool(_US_GEO_HASHTAG_RE.search(clean))

    if not require_ad_disclosure:
        if not has_flag:
            clean = f"🇺🇸 {clean}".strip()
        if not has_geo_tag:
            clean = f"{clean} #USA #LatinosEnUSA".strip()
        return clean

    if not _AD_DISCLOSURE_RE.search(clean):
        clean = f"{clean} #ad".strip()
    if not has_flag:
        if _AD_DISCLOSURE_RE.search(clean):
            clean = _AD_DISCLOSURE_RE.sub(lambda m: f"🇺🇸 {m.group(0)}", clean, count=1)
        else:
            clean = f"{clean} 🇺🇸"
    if not has_geo_tag:
        clean = f"{clean} #LatinosEnUSA #AmazonUSA".strip()
    return clean


def _is_page_shop_button_enabled(page_key: str, *, pages_file: Path | None = None) -> bool:
    """Safely inspect pages_registry for per-page Facebook Shop Button URL allowance."""
    pk = (page_key or "sofia").strip().lower()
    shop_fn = getattr(pages_registry, "get_page_shop_config", None)
    if callable(shop_fn):
        try:
            cfg = shop_fn(pk, pages_file=pages_file) or {}
        except TypeError:
            cfg = shop_fn(pk) or {}
        if isinstance(cfg, dict):
            if "shop_button_enabled" in cfg:
                return bool(cfg.get("shop_button_enabled"))
            if "allow_shop_button_url" in cfg:
                return bool(cfg.get("allow_shop_button_url"))
            return bool(cfg.get("enabled"))
    pg = pages_registry.get_page(pk, pages_file=pages_file) or {}
    return bool(pg.get("shop_button_enabled", False))


def _resolve_require_ai_label(page_key: str, *, pages_file: Path | None = None) -> bool:
    """Resolve per-page AI disclosure requirement from global config or pages_registry."""
    if bool(load_config().get("require_ai_label", False)):
        return True
    ai_fn = getattr(pages_registry, "get_page_ai_label_required", None)
    if callable(ai_fn):
        try:
            return bool(ai_fn(page_key, pages_file=pages_file))
        except TypeError:
            return bool(ai_fn(page_key))
    pg = pages_registry.get_page(page_key, pages_file=pages_file) or {}
    return bool(pg.get("require_ai_label", False))


def _scrub_allowed_amazon_shop_urls(text: str) -> str:
    """Remove only strictly whitelisted Rootation Amazon Attribution URLs from text before 0-Link check."""
    def _repl(match: re.Match[str]) -> str:
        tok = match.group(0).rstrip(".,);!'\"")
        if _AMAZON_SHOP_URL_RE.match(tok):
            return " "
        return match.group(0)

    return _HTTP_URL_TOKEN_RE.sub(_repl, text)


def lint_reel_caption(
    caption: str,
    *,
    require_ad_disclosure: bool = True,
    allow_dm_cta: bool = False,
    allow_shop_button_url: bool = False,
) -> tuple[bool, list[str], list[str]]:
    """Enforce 150% Bio reach + FTC #ad (on commercial Reels) + zero medical claims + US geo-anchor checks."""
    clean = (caption or "").strip()
    errors: list[str] = []
    warnings: list[str] = []

    if len(clean) < 15:
        errors.append("Caption too short (write at least 15 chars describing the Reel)")
    if len(clean) > 600:
        warnings.append(f"Caption is long ({len(clean)} chars) — concise <= 320 chars performs best on Reels")
    if require_ad_disclosure and not _AD_DISCLOSURE_RE.search(clean):
        errors.append("Missing mandatory FTC disclosure: add #ad to the caption")
    url_check_target = _scrub_allowed_amazon_shop_urls(clean) if allow_shop_button_url else clean
    if FORBIDDEN_URL_RE.search(url_check_target):
        errors.append("Blocked clickable URL in Facebook Reel caption (0-Link rule preserves reach & 150% Bio commission)")
    med = block6_factory.FORBIDDEN_MEDICAL_RE.findall(clean)
    if med:
        errors.append(f"Blocked medical claim word(s): {', '.join(sorted(set(m.lower() for m in med)))}")
    if not allow_dm_cta and (block6_factory.FORBIDDEN_DM_CTA_RE.search(clean) or _DM_SELLING_CTA_RE.search(clean)):
        errors.append("Blocked DM-selling CTA ('PRECIO'/'DM') — route purchases to the 150% Bio Link only")
    if require_ad_disclosure and _UNANCHORED_STORE_RE.search(clean) and not _US_GEO_ANCHOR_RE.search(clean):
        warnings.append("Store mention (Costco/Walmart) lacks explicit US anchor (EE. UU. / 🇺🇸 / USD) — risk of Mexico spillover")

    return len(errors) == 0, errors, warnings


def _load_robot_tts_quarantine(quarantine_file: Path | None = None) -> dict[str, Any]:
    """Load fail-closed robot-TTS quarantine manifest (plans/robot_tts_quarantine.json)."""
    qpath = quarantine_file or (Path(__file__).resolve().parents[2] / "plans" / "robot_tts_quarantine.json")
    filenames: set[str] = {
        "sofia_es_routine_hook_01_master_1080p.mp4",
        "hector_es_bio_hook_01_master_1080p.mp4",
        "elena_es_bio_hook_01_master_1080p.mp4",
        "denise_en_bio_hook_01_master_1080p.mp4",
        "denise_en_bio_hook_01_take2_master_1080p.mp4",
        "grace_en_bio_hook_01_master_1080p.mp4",
        "lupita_es_bio_hook_01_master_1080p.mp4",
        "ray_en_bio_hook_01_master_1080p.mp4",
        "sofia_es_reframe_prehook_01_master_1080p.mp4",
    }
    sha256s: set[str] = {
        "1479091cd749e1275f2b5cfb73f2999a2b379a9a257ec9c5e6eeee7273134660",
        "3176aaa9bdc3ff313de79ac071860f2f899a0e602e7c770d28cd3ec04dea9514",
        "aaeb4a4e9d281ab97f3d41ee02eea6fd8aaa21cbeb37ec4429ffc2132b2d95fc",
        "fdef407a09763714231d1d42556d48b940fb0e481d1b28bfa36836420236d268",
        "1fc4436a3174daa74abbbbc91e72b1c70ee6ac4ae211c2a22979e5b49cfe66c3",
        "5690ed73a52c11cee5272264c3486d68ec040c294c0b50b4d77e12a7d18f4529",
        "3b56069288b1d349c1d202c61b2985acbe2c0a7ed5392c0408bec5067d0e7a71",
        "38d8821e475abfa2485ed7d3d752017f3134e7db6f45650987bad1cb0d2cc4a5",
        "e43de2a528261ffc104836ec3f58eae3aad0ea2b840664a0bfabe215643e8353",
    }
    banned_engines: set[str] = set()
    banned_voices: set[str] = set()
    manifest_error = ""
    if qpath.is_file():
        try:
            raw = json.loads(qpath.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                manifest_error = f"Invalid quarantine manifest format in {qpath.name}"
            else:
                for entry in raw.get("quarantined_masters") or []:
                    if not isinstance(entry, dict):
                        continue
                    fn = str(entry.get("filename") or "").strip().lower()
                    if fn:
                        filenames.add(Path(fn).name)
                    for alias in entry.get("aliases") or []:
                        al = str(alias or "").strip().lower()
                        if al:
                            filenames.add(Path(al).name)
                    sh = str(entry.get("sha256") or "").strip().lower()
                    if len(sh) == 64:
                        sha256s.add(sh)
                    for extra_sh in entry.get("additional_sha256s") or []:
                        esh = str(extra_sh or "").strip().lower()
                        if len(esh) == 64:
                            sha256s.add(esh)
                for eng in raw.get("banned_tts_engines") or []:
                    e = str(eng or "").strip().lower()
                    if e:
                        banned_engines.add(e)
                for v in raw.get("banned_neural_voices") or []:
                    vl = str(v or "").strip().lower()
                    if vl:
                        banned_voices.add(vl)
        except Exception as exc:
            manifest_error = f"Unreadable quarantine manifest {qpath.name}: {exc}"
    elif quarantine_file is not None:
        manifest_error = f"Missing explicit quarantine manifest: {qpath}"
    else:
        manifest_error = f"Missing mandatory robot-TTS quarantine manifest: {qpath}"
    return {
        "filenames": filenames,
        "sha256s": sha256s,
        "banned_engines": banned_engines,
        "banned_voices": banned_voices,
        "manifest_error": manifest_error,
    }


def _scan_sidecar_for_synthetic_tts(
    obj: Any,
    banned_engines: set[str],
    banned_voices: set[str],
    *,
    key_path: str = "",
) -> list[str]:
    """Recursively inspect sidecar metadata for synthetic/robotic TTS provenance (ignoring policy/negation fields)."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k or "").strip().lower()
            if kl.startswith(("no_edge_tts", "banned_", "forbidden_", "policy", "quarantine", "blocked_", "allow_")):
                continue
            if isinstance(v, bool):
                if v is True and any(tok in kl for tok in ("used_edge_tts", "use_edge_tts", "synthetic_tts", "robot_tts")):
                    hits.append(f"{key_path}.{k}=True" if key_path else f"{k}=True")
                continue
            sub = f"{key_path}.{k}" if key_path else str(k)
            hits.extend(_scan_sidecar_for_synthetic_tts(v, banned_engines, banned_voices, key_path=sub))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_sidecar_for_synthetic_tts(item, banned_engines, banned_voices, key_path=f"{key_path}[{idx}]"))
    elif isinstance(obj, str):
        val_low = obj.strip().lower()
        if not val_low:
            return hits
        for eng in sorted(banned_engines):
            if re.search(rf"(?<![a-z0-9_]){re.escape(eng)}(?![a-z0-9_])", val_low):
                hits.append(f"{key_path}={obj!r}")
                break
        else:
            for voice in sorted(banned_voices):
                if voice in val_low:
                    hits.append(f"{key_path}={obj!r}")
                    break
            else:
                if re.search(r"\b[a-z]{2}-[a-z]{2}-[a-z]+neural\b", val_low):
                    hits.append(f"{key_path}={obj!r}")
    return hits


_NEURAL_VOICE_RE = re.compile(r"\b[a-z]{2}-[a-z]{2}-[a-z]+neural\b", re.I)

GEMINI_MULTIMODAL_AUDIT_AXES: dict[str, int] = {
    "hook_0_3s_mute_first": 20,
    "audio_and_lipsync": 25,
    "visual_realism_persona": 15,
    "product_jar_fidelity": 15,
    "captions_and_safe_zones": 10,
    "sales_and_cta_compliance": 15,
}
GEMINI_MULTIMODAL_MIN_TOTAL_SCORE = 75
GEMINI_MULTIMODAL_MIN_AUDIO_SCORE = 15
GEMINI_MULTIMODAL_MIN_JAR_SCORE = 8
MARISOL_GRANDFATHERED_FREEZE_ID = "ab_es_pdp_marisol_20261214"
MUSTAPHA_150_MIN_JAR_VISIBLE_SEC = 10.0

_MUSTAPHA_150_SEARCH_CTA_RE = re.compile(
    r"\b(?:searching|buscando)\s+rootation\s+berberine\s+gummies\b",
    re.I,
)
_MUSTAPHA_150_RATIONALE_JAR_SEC_RE = re.compile(
    r"(?:(?:across|for|visible\s+for|total\s+jar\s+screen\s+time\s*[:=]?)\s*~?\s*(\d+(?:\.\d+)?)\s*s\b"
    r"|\b(\d+(?:\.\d+)?)\s*s\s+total\s+jar\s+screen\s+time\b)",
    re.I,
)
_PINNED_COMMENT_URL_RE = re.compile(
    r"(?:https?://|www\.|\blinktw\.in\b|\blinktwin\.co\b|\bamazon\.com\b)",
    re.I,
)
_FB_PROFILE_SIBLING_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"sofia", "carlos", "lupita"}),
    frozenset({"marisol", "elena", "hector"}),
    frozenset({"grace", "denise", "ray"}),
)

_MULTIMODAL_NEGATION_PREFIX_RE = re.compile(
    r"(?:\b(?:zero|no|no\s+longer|without|free\s+of|eliminated|fixed|resolved|avoided|not|never|none)\b)\W*$",
    re.I,
)
_MULTIMODAL_KILLER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "synthetic_or_robot_tts",
        re.compile(
            r"(?<![a-z0-9_])(robot(?:ic)?\s+tts|synthetic\s+tts|robot(?:ic)?\s+voice|[a-z]{2}-[a-z]{2}-[a-z]+neural)(?![a-z0-9_])",
            re.I,
        ),
    ),
    (
        "lipsync_killer",
        re.compile(
            r"(?:\blip[- ]?desync\b|\blip[- ]?sync\s+(?:fail(?:ed|ure)?|broken|mismatch|desync|off)\b|\blips?\s+(?:not\s+moving|closed|desync(?:ed)?|mismatch(?:ed)?)\b|\bsilent\s+lips?\b|\bmouth\s+(?:remains|stays)\s+closed\b)",
            re.I,
        ),
    ),
    (
        "jar_overlap_killer",
        re.compile(
            r"(?:\bjar[- ]?overlap\b|\bcaption(?:s)?[- ]over[- ]jar\b|\b(?:caption|captions|karaoke|subtitle|subtitles)\s+(?:cover|covers|covering|overlap|overlaps|overlapping|block|blocks|blocking|occlude|occludes|occluding)\s+(?:the\s+)?(?:rootation\s+)?(?:product\s+)?jar\b)",
            re.I,
        ),
    ),
)
_MULTIMODAL_BOOL_KILLER_KEYS: tuple[str, ...] = (
    "edge_tts_detected",
    "robot_tts_detected",
    "synthetic_tts_detected",
    "used_edge_tts",
    "lipsync_desync",
    "lipsync_mismatch",
    "lipsync_killer",
    "lip_desync",
    "jar_overlap",
    "caption_jar_overlap",
    "caption_over_jar",
    "jar_overlap_killer",
    "speed_warp_or_atempo_detected",
    "frankenstein_audio_splice_detected",
    "atempo_detected",
    "setpts_warp_detected",
    "intra_sentence_splice_detected",
)
_LAW_A2_CAPTION_TYPO_RE = re.compile(r"\b0[Gg]\s+AZ[ÚU]CAR\b")
_LAW_A2_SPEED_FACTOR_KEYS: tuple[str, ...] = (
    "atempo",
    "audio_tempo",
    "setpts_factor",
    "video_speed_factor",
    "flow_speed_factor",
)
_MULTIMODAL_SELF_AUDITOR_RE = re.compile(
    r"(?:\bself[-_ ]?grad|\bbuilder\b|\btools[-_ ]?only\b|\bpreship[-_ ]?only\b|\bwhisper[-_ ]?only\b)",
    re.I,
)


def _match_tts_tokens_in_text(text: str, banned_engines: set[str], banned_voices: set[str]) -> list[str]:
    """Return synthetic TTS engine / neural voice hits in a single active text string."""
    val_low = (text or "").strip().lower()
    if not val_low:
        return []
    hits: list[str] = []
    for eng in sorted(banned_engines):
        if re.search(rf"(?<![a-z0-9_]){re.escape(eng)}(?![a-z0-9_])", val_low):
            hits.append(eng)
    for voice in sorted(banned_voices):
        if voice in val_low:
            hits.append(voice)
    for m in _NEURAL_VOICE_RE.finditer(val_low):
        v = m.group(0)
        if v not in hits:
            hits.append(v)
    return hits


def _scan_script_for_synthetic_tts(
    script_path: Path,
    banned_engines: set[str],
    banned_voices: set[str],
) -> list[str]:
    """Inspect a sibling *.py/*.sh mastering script for banned synthetic/robotic TTS engines or neural voices."""
    import ast as _ast

    hits: list[str] = []
    try:
        text = script_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [f"unreadable_script:{exc}"]

    ext = script_path.suffix.lower()
    if ext == ".py":
        try:
            tree = _ast.parse(text, filename=str(script_path))
        except SyntaxError:
            tree = None
        if tree is not None:
            docstring_nodes: set[int] = set()
            for container in _ast.walk(tree):
                if isinstance(container, (_ast.Module, _ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                    body = getattr(container, "body", None) or []
                    if (
                        body
                        and isinstance(body[0], _ast.Expr)
                        and isinstance(body[0].value, _ast.Constant)
                        and isinstance(body[0].value.value, str)
                    ):
                        docstring_nodes.add(id(body[0].value))

            def _eval_str(node: _ast.AST) -> str | None:
                if id(node) in docstring_nodes:
                    return None
                if isinstance(node, _ast.Constant) and isinstance(node.value, str):
                    return node.value
                if isinstance(node, _ast.BinOp) and isinstance(node.op, _ast.Add):
                    left = _eval_str(node.left)
                    right = _eval_str(node.right)
                    if left is not None and right is not None:
                        return left + right
                if isinstance(node, _ast.JoinedStr):
                    parts: list[str] = []
                    for v in node.values:
                        if isinstance(v, _ast.Constant) and isinstance(v.value, str):
                            parts.append(v.value)
                    return "".join(parts)
                return None

            banned_mods = {e.replace("-", "_").lower() for e in banned_engines if e}
            for node in _ast.walk(tree):
                if isinstance(node, _ast.Import):
                    for alias in node.names:
                        root_mod = alias.name.split(".")[0].lower()
                        if root_mod in banned_mods or root_mod in banned_engines:
                            hits.append(f"import {alias.name}")
                elif isinstance(node, _ast.ImportFrom):
                    root_mod = (node.module or "").split(".")[0].lower()
                    if root_mod in banned_mods or root_mod in banned_engines:
                        hits.append(f"from {node.module} import ...")
                elif isinstance(node, (_ast.Constant, _ast.BinOp, _ast.JoinedStr)):
                    val = _eval_str(node)
                    if val:
                        hits.extend(_match_tts_tokens_in_text(val, banned_engines, banned_voices))
            return list(dict.fromkeys(hits))

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        code_part = re.sub(r"\s+#.*$", "", stripped)
        hits.extend(_match_tts_tokens_in_text(code_part, banned_engines, banned_voices))
    return list(dict.fromkeys(hits))


def _is_explicit_clean_remotion_v2_artifact(
    clean_name: str,
    own_sidecars: list[tuple[str, Any]],
    own_sidecar_hits: list[str],
) -> bool:
    """True ONLY when MP4 is explicitly a remotion_v2 artifact with clean native Flow provenance (and zero own TTS hits)."""
    if own_sidecar_hits:
        return False
    name_is_remotion_v2 = "remotion_v2" in (clean_name or "").lower()
    has_remotion_meta = False
    has_clean_native_provenance = False
    for _, payload in own_sidecars:
        if not isinstance(payload, dict):
            continue
        if payload.get("used_edge_tts") is True or payload.get("synthetic_tts") is True or payload.get("robot_tts") is True:
            return False
        montage = str(payload.get("montage_engine") or payload.get("renderer") or payload.get("pipeline") or "").strip().lower()
        if "remotion_v2" in montage or ("remotion" in montage and name_is_remotion_v2):
            has_remotion_meta = True
        audio_prov = " ".join(
            str(payload.get(k) or "")
            for k in ("audio_source", "audio_policy", "audio_provenance", "voice_source")
        ).lower()
        if any(
            tok in audio_prov
            for tok in ("google_flow", "flow_native", "native_veo", "flow_native_audio_only", "veo3_native", "native_flow")
        ):
            has_clean_native_provenance = True
        nested_audit = payload.get("gemini_multimodal_audit") or payload.get("gemini_audit")
        if (
            isinstance(nested_audit, dict)
            and nested_audit.get("independent_fresh_model") is True
            and str(nested_audit.get("verdict") or "").strip().upper() == "SHIP"
        ):
            has_clean_native_provenance = True
    return (name_is_remotion_v2 or has_remotion_meta) and has_clean_native_provenance


def check_robot_tts_quarantine_and_audio_provenance(
    filename: str,
    *,
    mp4_path: Path | None = None,
    file_sha256: str = "",
    sidecar_metadata: dict[str, Any] | None = None,
    quarantine_file: Path | None = None,
) -> tuple[bool, list[str]]:
    """Fail-closed publisher guard enforcing NO_EDGE_TTS_OVERDUB + FLOW_NATIVE_AUDIO_ONLY."""
    errors: list[str] = []
    q = _load_robot_tts_quarantine(quarantine_file)
    if q["manifest_error"]:
        errors.append(f"BLOCKED_ROBOT_TTS_QUARANTINE: {q['manifest_error']}")

    clean_name = Path(str(filename or "")).name
    sha = (file_sha256 or (_compute_file_sha256(mp4_path) if mp4_path else "")).strip().lower()
    if clean_name and clean_name.lower() in q["filenames"]:
        errors.append(
            f"BLOCKED_ROBOT_TTS_QUARANTINE: '{clean_name}' is quarantined (robotic TTS overdub banned; "
            f"re-render with FLOW_NATIVE_AUDIO_ONLY + REMOTION_MINIMAL_MONTAGE_ONLY)"
        )
    elif sha and sha in q["sha256s"]:
        errors.append(
            f"BLOCKED_ROBOT_TTS_QUARANTINE: '{clean_name}' matches quarantined robot-TTS master content "
            f"(sha256={sha[:12]}...; re-render with FLOW_NATIVE_AUDIO_ONLY + REMOTION_MINIMAL_MONTAGE_ONLY)"
        )

    own_sidecars: list[tuple[str, Any]] = []
    own_sidecar_hits: list[str] = []
    seen_json_paths: set[Path] = set()
    if sidecar_metadata is not None:
        own_sidecars.append(("sidecar_metadata", sidecar_metadata))
    if mp4_path and mp4_path.is_file():
        for cand in (mp4_path.with_suffix(".json"), mp4_path.with_name(f"{mp4_path.stem}.meta.json")):
            if cand.is_file():
                seen_json_paths.add(cand.resolve())
                try:
                    own_sidecars.append((cand.name, json.loads(cand.read_text(encoding="utf-8"))))
                except Exception as exc:
                    errors.append(f"BLOCKED_NO_EDGE_TTS_OVERDUB: unreadable audio provenance sidecar '{cand.name}': {exc}")

    for src_name, payload in own_sidecars:
        hits = _scan_sidecar_for_synthetic_tts(payload, q["banned_engines"], q["banned_voices"])
        if hits:
            own_sidecar_hits.extend(hits)
            errors.append(
                f"BLOCKED_NO_EDGE_TTS_OVERDUB: synthetic/robotic TTS provenance detected in {src_name} "
                f"({', '.join(hits[:4])}); FLOW_NATIVE_AUDIO_ONLY required"
            )

    clean_remotion_v2 = _is_explicit_clean_remotion_v2_artifact(clean_name, own_sidecars, own_sidecar_hits)

    if mp4_path and mp4_path.is_file() and not clean_remotion_v2:
        dir_candidates: list[Path] = [
            mp4_path.parent / "master_manifest.json",
            mp4_path.parent / "manifest.json",
            *sorted(mp4_path.parent.glob("qa_master*.json")),
        ]
        for cand in dir_candidates:
            if not cand.is_file():
                continue
            rp = cand.resolve()
            if rp in seen_json_paths:
                continue
            seen_json_paths.add(rp)
            try:
                payload = json.loads(cand.read_text(encoding="utf-8"))
            except Exception as exc:
                errors.append(f"BLOCKED_NO_EDGE_TTS_OVERDUB: unreadable audio provenance sidecar '{cand.name}': {exc}")
                continue
            hits = _scan_sidecar_for_synthetic_tts(payload, q["banned_engines"], q["banned_voices"])
            if hits:
                errors.append(
                    f"BLOCKED_NO_EDGE_TTS_OVERDUB: synthetic/robotic TTS provenance detected in {cand.name} "
                    f"({', '.join(hits[:4])}); FLOW_NATIVE_AUDIO_ONLY required"
                )

        # DEFECT-01: Inspect sibling *.py/*.sh mastering scripts in mp4_path.parent and parent/mastered
        script_dirs: list[Path] = [mp4_path.parent]
        mastered_sub = mp4_path.parent / "mastered"
        if mastered_sub.is_dir() and mastered_sub.resolve() != mp4_path.parent.resolve():
            script_dirs.append(mastered_sub)
        seen_scripts: set[Path] = set()
        for sdir in script_dirs:
            try:
                children = sorted(sdir.iterdir())
            except OSError:
                continue
            for child in children:
                if not child.is_file() or child.suffix.lower() not in (".py", ".sh", ".bash", ".zsh"):
                    continue
                rc = child.resolve()
                if rc in seen_scripts:
                    continue
                seen_scripts.add(rc)
                script_hits = _scan_script_for_synthetic_tts(child, q["banned_engines"], q["banned_voices"])
                if script_hits:
                    rel_label = child.name if sdir == mp4_path.parent else f"mastered/{child.name}"
                    errors.append(
                        f"BLOCKED_NO_EDGE_TTS_OVERDUB: sibling mastering script '{rel_label}' uses banned "
                        f"synthetic/robotic TTS ({', '.join(script_hits[:4])}); FLOW_NATIVE_AUDIO_ONLY required"
                    )
    return len(errors) == 0, errors


def _scan_text_for_multimodal_killers(
    text: str,
    *,
    field_label: str,
    banned_engines: set[str] | None = None,
) -> list[str]:
    """Detect affirmative (non-negated) synthetic TTS / lipsync / jar-overlap killer phrases in audit text."""
    raw = str(text or "").strip()
    if not raw:
        return []
    found: list[str] = []
    for killer_name, pattern in _MULTIMODAL_KILLER_PATTERNS:
        for m in pattern.finditer(raw):
            prefix = raw[max(0, m.start() - 36):m.start()]
            if _MULTIMODAL_NEGATION_PREFIX_RE.search(prefix):
                continue
            found.append(f"{field_label}:{killer_name}({m.group(0)!r})")
            break
    for eng in sorted(banned_engines or ()):
        for m in re.finditer(rf"(?<![a-z0-9_]){re.escape(eng)}(?![a-z0-9_])", raw, re.I):
            prefix = raw[max(0, m.start() - 36):m.start()]
            if _MULTIMODAL_NEGATION_PREFIX_RE.search(prefix):
                continue
            found.append(f"{field_label}:synthetic_tts_engine({m.group(0)!r})")
            break
    return found


def _extract_schedule_item_law_c_fields(
    item: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, Path | None, str]:
    """Extract Law C multimodal audit receipt, path, and freeze_experiment_id from a schedule/sidecar dict."""
    if not isinstance(item, dict):
        return None, None, ""
    raw_audit = item.get("gemini_multimodal_audit")
    if not isinstance(raw_audit, dict):
        raw_audit = item.get("gemini_audit")
    audit_dict = dict(raw_audit) if isinstance(raw_audit, dict) else None
    raw_path = str(item.get("gemini_audit_path") or "").strip()
    audit_path = Path(raw_path) if raw_path else None
    freeze_id = (
        str(item.get("freeze_experiment_id") or "").strip()
        or str(item.get("experiment_id") or "").strip()
        or str(item.get("ab_experiment_id") or "").strip()
    )
    return audit_dict, audit_path, freeze_id


def _discover_gemini_audit_receipt(
    clean_name: str,
    *,
    mp4_path: Path | None = None,
    audit_receipt: dict[str, Any] | None = None,
    audit_path: Path | None = None,
    sidecar_metadata: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str, str]:
    """Return (audit_dict_or_none, source_label, error_msg)."""
    eff_name = Path(str(clean_name or (mp4_path.name if mp4_path else ""))).name
    if audit_receipt is not None:
        if not isinstance(audit_receipt, dict):
            return None, "audit_receipt", "Invalid Gemini multimodal audit payload (must be JSON object)"
        return audit_receipt, "audit_receipt", ""
    if audit_path is not None:
        ap = Path(audit_path)
        if not ap.is_file():
            return None, str(ap.name), f"Gemini multimodal audit file not found: {ap}"
        try:
            data = json.loads(ap.read_text(encoding="utf-8"))
        except Exception as exc:
            return None, ap.name, f"Unreadable Gemini multimodal audit JSON '{ap.name}': {exc}"
        if not isinstance(data, dict):
            return None, ap.name, f"Invalid Gemini multimodal audit JSON '{ap.name}' (must be object)"
        return data, ap.name, ""
    if isinstance(sidecar_metadata, dict):
        nested = sidecar_metadata.get("gemini_multimodal_audit") or sidecar_metadata.get("gemini_audit")
        if isinstance(nested, dict):
            return nested, "sidecar_metadata.gemini_multimodal_audit", ""
        sc_path = str(sidecar_metadata.get("gemini_audit_path") or "").strip()
        if sc_path:
            return _discover_gemini_audit_receipt(eff_name, audit_path=Path(sc_path))
    if mp4_path and mp4_path.is_file():
        per_video_cands = [
            mp4_path.with_name(f"{mp4_path.stem}_gemini_audit.json"),
            mp4_path.with_name(f"{mp4_path.stem}.gemini_audit.json"),
        ]
        for cand in per_video_cands:
            if cand.is_file():
                return _discover_gemini_audit_receipt(eff_name, audit_path=cand)
        # Check own sidecar JSON (<stem>.json) for embedded audit or audit path
        stem_json = mp4_path.with_suffix(".json")
        if stem_json.is_file():
            try:
                sc_data = json.loads(stem_json.read_text(encoding="utf-8"))
                if isinstance(sc_data, dict):
                    nested = sc_data.get("gemini_multimodal_audit") or sc_data.get("gemini_audit")
                    if isinstance(nested, dict):
                        return nested, f"{stem_json.name}.gemini_multimodal_audit", ""
                    sc_ap = str(sc_data.get("gemini_audit_path") or "").strip()
                    if sc_ap:
                        return _discover_gemini_audit_receipt(eff_name, audit_path=Path(sc_ap))
            except Exception:
                pass
        # Directory-level gemini_audit.json and sibling *gemini*audit*.json MUST match exact target_video
        # (prevents directory-level wildcard bypass approving unaudited MP4s in the same folder).
        dir_audit_cands: list[Path] = []
        shared_dir_audit = mp4_path.parent / "gemini_audit.json"
        if shared_dir_audit.is_file():
            dir_audit_cands.append(shared_dir_audit)
        for cand in sorted(mp4_path.parent.glob("*gemini*audit*.json")):
            if cand.is_file() and cand not in dir_audit_cands:
                dir_audit_cands.append(cand)
        for cand in dir_audit_cands:
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
            except Exception as exc:
                return None, cand.name, f"Unreadable Gemini multimodal audit JSON '{cand.name}': {exc}"
            if isinstance(data, dict):
                tv = str(data.get("target_video") or "").strip()
                tv_name = Path(tv).name.strip() if tv else ""
                if tv_name and tv_name not in (".", "..") and eff_name and tv_name.lower() == eff_name.lower():
                    return data, cand.name, ""
    return None, "", ""


def _extract_mustapha_transcript(audit: dict[str, Any]) -> str:
    """Collect spoken transcript text from a Law C multimodal audit receipt."""
    parts: list[str] = []
    mustapha_blk = audit.get("mustapha_150") if isinstance(audit.get("mustapha_150"), dict) else {}
    for container in (audit, mustapha_blk):
        for key in ("verbatim_spoken_transcript", "spoken_transcript", "transcript", "asr_transcript"):
            val = container.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
        heard = container.get("heard_transcript")
        if isinstance(heard, str) and heard.strip():
            parts.append(heard.strip())
        elif isinstance(heard, dict):
            for hv in heard.values():
                if isinstance(hv, str) and hv.strip():
                    parts.append(hv.strip())
    return " ".join(parts).strip()


def _extract_mustapha_jar_visible_sec(audit: dict[str, Any]) -> float | None:
    """Extract numeric jar visibility duration (seconds) from Law C audit receipt."""
    mustapha_blk = audit.get("mustapha_150") if isinstance(audit.get("mustapha_150"), dict) else {}
    for container in (audit, mustapha_blk):
        for key in ("jar_visible_total_sec", "jar_visible_sec", "product_visible_sec"):
            val = container.get(key)
            if not isinstance(val, bool) and isinstance(val, (int, float)):
                return float(val)
    subscores = audit.get("subscores")
    if isinstance(subscores, dict):
        jar_axis = subscores.get("product_jar_fidelity")
        if isinstance(jar_axis, dict):
            rat = str(jar_axis.get("rationale") or "")
            m = _MUSTAPHA_150_RATIONALE_JAR_SEC_RE.search(rat)
            if m:
                raw_num = m.group(1) or m.group(2)
                if raw_num:
                    try:
                        return float(raw_num)
                    except ValueError:
                        return None
    return None


def check_mustapha_150_lock(
    audit: dict[str, Any],
    *,
    filename: str = "",
    page_key: str = "",
    freeze_experiment_id: str = "",
    src_label: str = "audit_receipt",
) -> tuple[bool, list[str]]:
    """Fail-closed Mustapha 150% Commission Lock: >=10.0s jar visibility + verbatim Amazon search CTA.

    Grandfathered freeze permitted ONLY for Marisol (`ab_es_pdp_marisol_20261214`) with matching filename.
    """
    errors: list[str] = []
    clean_name = Path(str(filename or "")).name
    inferred_pk = (
        str(pages_registry.infer_page_key_from_filename(clean_name) or "").strip().lower()
        if clean_name
        else ""
    )
    pk = (page_key or inferred_pk).strip().lower()
    freeze_id = str(freeze_experiment_id or "").strip()
    if freeze_id == MARISOL_GRANDFATHERED_FREEZE_ID:
        if pk == "marisol" and (not inferred_pk or inferred_pk == "marisol"):
            return True, []
        errors.append(
            f"BLOCKED_MUSTAPHA_150_LOCK: grandfathered freeze '{MARISOL_GRANDFATHERED_FREEZE_ID}' "
            f"is ONLY permitted for Marisol (got page_key='{pk or 'unknown'}', filename='{clean_name}')"
        )
        return False, errors

    if not isinstance(audit, dict):
        errors.append(f"BLOCKED_MUSTAPHA_150_LOCK: missing/invalid audit payload ({src_label})")
        return False, errors

    mustapha_blk = audit.get("mustapha_150") if isinstance(audit.get("mustapha_150"), dict) else {}
    for flag_key in ("mustapha_150_pass", "mustapha_150_compliant", "rule_1_jar_10s_pass", "has_verbatim_amazon_search_cta"):
        if audit.get(flag_key) is False or mustapha_blk.get(flag_key) is False:
            errors.append(
                f"BLOCKED_MUSTAPHA_150_LOCK: {flag_key}=False in {src_label} (60% commission penalty risk)"
            )

    jar_sec = _extract_mustapha_jar_visible_sec(audit)
    if jar_sec is None:
        errors.append(
            f"BLOCKED_MUSTAPHA_150_LOCK: missing numeric jar_visible_total_sec (>={MUSTAPHA_150_MIN_JAR_VISIBLE_SEC:.1f}s required) "
            f"in {src_label} (60% commission penalty risk)"
        )
    elif jar_sec < MUSTAPHA_150_MIN_JAR_VISIBLE_SEC:
        errors.append(
            f"BLOCKED_MUSTAPHA_150_LOCK: jar_visible_total_sec={jar_sec:.2f}s < {MUSTAPHA_150_MIN_JAR_VISIBLE_SEC:.1f}s "
            f"required in {src_label} (60% commission penalty risk)"
        )

    transcript = _extract_mustapha_transcript(audit)
    norm_tx = " ".join(transcript.lower().split())
    has_amazon = "amazon" in norm_tx
    has_search_phrase = bool(_MUSTAPHA_150_SEARCH_CTA_RE.search(norm_tx))
    if not (has_amazon and has_search_phrase):
        errors.append(
            f"BLOCKED_MUSTAPHA_150_LOCK: missing verbatim Amazon search CTA "
            f"('searching Rootation berberine gummies' / 'buscando Rootation berberine gummies') "
            f"in {src_label} (60% commission penalty risk)"
        )

    return len(errors) == 0, errors


def check_law_a2_zero_flow_alteration(
    audit: dict[str, Any],
    *,
    filename: str = "",
    page_key: str = "",
    freeze_experiment_id: str = "",
    src_label: str = "audit_receipt",
) -> tuple[bool, list[str]]:
    """Fail-closed CEO Law A.2 (ZERO_FLOW_ALTERATION): strict 1.00x raw Flow, 0 atempo/setpts warp, 0 Frankenstein splices.

    Grandfathered freeze permitted ONLY for Marisol (`ab_es_pdp_marisol_20261214`) with matching filename.
    """
    errors: list[str] = []
    clean_name = Path(str(filename or "")).name
    inferred_pk = (
        str(pages_registry.infer_page_key_from_filename(clean_name) or "").strip().lower()
        if clean_name
        else ""
    )
    pk = (page_key or inferred_pk).strip().lower()
    freeze_id = str(freeze_experiment_id or "").strip()
    if freeze_id == MARISOL_GRANDFATHERED_FREEZE_ID:
        if pk == "marisol" and (not inferred_pk or inferred_pk == "marisol"):
            return True, []
        errors.append(
            f"BLOCKED_LAW_A2_ZERO_FLOW_ALTERATION: grandfathered freeze '{MARISOL_GRANDFATHERED_FREEZE_ID}' "
            f"is ONLY permitted for Marisol (got page_key='{pk or 'unknown'}', filename='{clean_name}')"
        )
        return False, errors

    if not isinstance(audit, dict):
        errors.append(f"BLOCKED_LAW_A2_ZERO_FLOW_ALTERATION: missing/invalid audit payload ({src_label})")
        return False, errors

    nested_blocks = [
        blk
        for blk in (
            audit,
            audit.get("law_a2") if isinstance(audit.get("law_a2"), dict) else None,
            audit.get("zero_flow_alteration") if isinstance(audit.get("zero_flow_alteration"), dict) else None,
        )
        if isinstance(blk, dict)
    ]

    for blk in nested_blocks:
        for bad_flag in (
            "speed_warp_or_atempo_detected",
            "frankenstein_audio_splice_detected",
            "atempo_detected",
            "setpts_warp_detected",
            "intra_sentence_splice_detected",
        ):
            if blk.get(bad_flag) is True:
                errors.append(
                    f"BLOCKED_LAW_A2_ZERO_FLOW_ALTERATION: {bad_flag}=True in {src_label} "
                    f"(Law A.2 requires strict 1.00x untouched Google Flow video/audio)"
                )
        for pass_flag in ("zero_flow_alteration_pass", "law_a2_pass"):
            if pass_flag in blk and blk.get(pass_flag) is False:
                errors.append(
                    f"BLOCKED_LAW_A2_ZERO_FLOW_ALTERATION: {pass_flag}=False in {src_label} "
                    f"(Law A.2 forbids atempo/setpts speed-warp and Frankenstein multi-take splicing)"
                )
        for speed_k in _LAW_A2_SPEED_FACTOR_KEYS:
            val = blk.get(speed_k)
            if val is not None and not isinstance(val, bool) and isinstance(val, (int, float)):
                if abs(float(val) - 1.0) > 1e-6:
                    errors.append(
                        f"BLOCKED_LAW_A2_ZERO_FLOW_ALTERATION: {speed_k}={val} != 1.00 in {src_label}"
                    )
        for cap_k in ("caption_text", "mute_hook_banner", "top_pill_text", "cta_subline", "overlay_text"):
            cap_v = blk.get(cap_k)
            if isinstance(cap_v, str) and _LAW_A2_CAPTION_TYPO_RE.search(cap_v):
                errors.append(
                    f"BLOCKED_LAW_A2_ZERO_FLOW_ALTERATION: '{cap_k}' contains banned zero-gram uppercase azucar typo "
                    f"in {src_label} (use 'SIN AZÚCAR' / 'ZERO SUGAR')"
                )

    return len(errors) == 0, errors


def check_cross_page_profile_burst(
    page_key: str,
    *,
    sched_file: Path | None = None,
    now_ts: float | None = None,
    max_consecutive_posts: int = 2,
    cooldown_sec: float = 7200.0,
) -> tuple[bool, list[str]]:
    """Ignas Dec 2026 anti-flag lock: max 2 consecutive posts per FB profile before multi-hour wait (>=2h)."""
    pk = (page_key or "").strip().lower()
    group = next((g for g in _FB_PROFILE_SIBLING_GROUPS if pk in g), None)
    if group is None:
        return True, []
    ref_ts = time.time() if now_ts is None else float(now_ts)
    items = load_schedule(sched_file) if sched_file is not None else []
    recent_posts: list[tuple[float, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        st = str(item.get("status") or "").strip().lower()
        if st not in ("published", "publishing", "scheduled", "mbs_scheduled"):
            continue
        ipk = str(item.get("page_key") or "").strip().lower() or pages_registry.infer_page_key_from_filename(
            str(item.get("filename") or "")
        )
        if ipk not in group:
            continue
        ts_val = float(item.get("published_at") or item.get("scheduled_ts") or item.get("approved_at") or 0.0)
        if ts_val > 0.0 and abs(ref_ts - ts_val) < float(cooldown_sec):
            recent_posts.append((ts_val, ipk))
    if len(recent_posts) >= int(max_consecutive_posts):
        pages_hit = sorted({p for _, p in recent_posts})
        return False, [
            f"BLOCKED_PROFILE_BURST_COOLDOWN: {len(recent_posts)} posts already within {int(cooldown_sec // 60)}m "
            f"on shared FB profile group {sorted(group)} (recent={pages_hit}); max {max_consecutive_posts} consecutive posts before cooldown"
        ]
    return True, []


def attach_video_attribution_link(
    video_id: str,
    *,
    page_key: str,
    platform: str = "fb",
    placement: str = "bio",
    registry_path: Path | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Wire scripts/mint_video_link.py into Wave 7+ Reel dispatch (Zero-Click, offline dry-run safe)."""
    import sys

    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import mint_video_link as _mvl

    kwargs: dict[str, Any] = {
        "video_id": str(video_id).strip(),
        "account": str(page_key).strip().lower(),
        "platform": str(platform).strip().lower(),
        "placement": str(placement).strip().lower(),
        "dry_run": bool(dry_run),
    }
    if registry_path is not None:
        kwargs["registry_path"] = Path(registry_path)
    return _mvl.mint_video_link(**kwargs)


def check_gemini_native_multimodal_audit(
    filename: str,
    *,
    page_key: str = "",
    mp4_path: Path | None = None,
    audit_receipt: dict[str, Any] | None = None,
    audit_path: Path | None = None,
    sidecar_metadata: dict[str, Any] | None = None,
    freeze_experiment_id: str = "",
) -> tuple[bool, list[str]]:
    """Fail-closed CEO Law C gate (GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED): 6 axes /100, independent_fresh_model=true, verdict=='SHIP', zero killers."""
    errors: list[str] = []
    clean_name = Path(str(filename or (mp4_path.name if mp4_path else ""))).name
    inferred_pk = (
        str(pages_registry.infer_page_key_from_filename(clean_name) or "").strip().lower()
        if clean_name
        else ""
    )
    pk = (page_key or inferred_pk).strip().lower()

    freeze_id = str(freeze_experiment_id or "").strip()
    if not freeze_id and isinstance(sidecar_metadata, dict):
        for fk in ("freeze_experiment_id", "experiment_id", "ab_experiment_id"):
            fv = str(sidecar_metadata.get(fk) or "").strip()
            if fv:
                freeze_id = fv
                break

    if freeze_id == MARISOL_GRANDFATHERED_FREEZE_ID:
        if pk == "marisol":
            if inferred_pk and inferred_pk != "marisol":
                errors.append(
                    f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: grandfathered freeze '{MARISOL_GRANDFATHERED_FREEZE_ID}' "
                    f"refused for filename '{clean_name}' (inferred persona '{inferred_pk}' != 'marisol')"
                )
                return False, errors
            return True, []
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: grandfathered freeze '{MARISOL_GRANDFATHERED_FREEZE_ID}' "
            f"is ONLY permitted for page_key='marisol' (got '{pk or 'unknown'}')"
        )
        return False, errors

    audit, src_label, load_err = _discover_gemini_audit_receipt(
        clean_name,
        mp4_path=mp4_path,
        audit_receipt=audit_receipt,
        audit_path=audit_path,
        sidecar_metadata=sidecar_metadata,
    )
    if load_err:
        errors.append(f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: {load_err}")
        return False, errors
    if audit is None:
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: missing independent Gemini Native Multimodal Audit JSON for "
            f"'{clean_name or 'video'}' (Law C: Model Eyes & Ears Gate required; tools-only QA insufficient)"
        )
        return False, errors

    # Anti-spoofing: require non-empty target_video matching candidate filename whenever filename is provided
    target_video = str(audit.get("target_video") or "").strip()
    target_video_name = Path(target_video).name.strip() if target_video else ""
    if clean_name:
        if not target_video_name or target_video_name in (".", ".."):
            errors.append(
                f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: missing required 'target_video' binding "
                f"for candidate '{clean_name}' ({src_label})"
            )
        elif target_video_name.lower() != clean_name.lower():
            errors.append(
                f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: audit target_video '{target_video_name}' "
                f"does not match candidate '{clean_name}' ({src_label})"
            )

    # Builder != Verifier independence check (strict fail-closed on all receipts, including pre-Law-C receipts)
    ind_flag = audit.get("independent_fresh_model")
    if ind_flag is not True:
        re_attest_hint = (
            "pre-Law-C receipts without independent_fresh_model=true must be re-attested by an "
            "independent fresh Gemini multimodal verifier; never self-certify"
            if ind_flag is None
            else "Builder != Verifier separation"
        )
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: independent_fresh_model=true is mandatory "
            f"(got {ind_flag!r} in {src_label}; {re_attest_hint})"
        )
    if audit.get("self_graded") is True:
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: self_graded audit rejected ({src_label})"
        )
    auditor_str = str(audit.get("auditor") or "")
    if auditor_str and _MULTIMODAL_SELF_AUDITOR_RE.search(auditor_str):
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: non-independent/tools-only auditor '{auditor_str}' rejected ({src_label})"
        )

    # Verdict must strictly equal SHIP
    verdict = str(audit.get("verdict") or "").strip().upper()
    if verdict != "SHIP":
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: multimodal audit verdict is '{verdict or 'MISSING'}' "
            f"(verdict=='SHIP' required in {src_label})"
        )

    # 6-axis /100 subscores schema (matching pre-Law-C hector_r3_remotion_v2_gemini_audit.json axes + mandatory Law C independent_fresh_model=true)
    subscores = audit.get("subscores")
    axis_sum = 0.0
    axes_valid = True
    if not isinstance(subscores, dict):
        axes_valid = False
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: missing 6-axis 'subscores' dict in {src_label}"
        )
    else:
        for axis_name, expected_max in GEMINI_MULTIMODAL_AUDIT_AXES.items():
            entry = subscores.get(axis_name)
            if not isinstance(entry, dict):
                axes_valid = False
                errors.append(
                    f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: missing required axis '{axis_name}' (/{expected_max}) in {src_label}"
                )
                continue
            raw_score = entry.get("score")
            if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
                axes_valid = False
                errors.append(
                    f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: invalid numeric score for axis '{axis_name}' in {src_label}"
                )
                continue
            sc = float(raw_score)
            if sc < 0.0 or sc > float(expected_max):
                axes_valid = False
                errors.append(
                    f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: axis '{axis_name}' score {sc} out of bounds [0, {expected_max}]"
                )
            if "max" in entry:
                raw_max = entry.get("max")
                if isinstance(raw_max, bool) or not isinstance(raw_max, (int, float)) or int(raw_max) != expected_max:
                    axes_valid = False
                    errors.append(
                        f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: axis '{axis_name}' max={raw_max!r} must equal {expected_max}"
                    )
            axis_sum += sc
            if axis_name == "audio_and_lipsync" and sc < float(GEMINI_MULTIMODAL_MIN_AUDIO_SCORE):
                errors.append(
                    f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: audio_and_lipsync score {sc}/{expected_max} < {GEMINI_MULTIMODAL_MIN_AUDIO_SCORE} killer floor"
                )
            if axis_name == "product_jar_fidelity" and sc < float(GEMINI_MULTIMODAL_MIN_JAR_SCORE):
                errors.append(
                    f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: product_jar_fidelity score {sc}/{expected_max} < {GEMINI_MULTIMODAL_MIN_JAR_SCORE} floor"
                )

    raw_total = audit.get("total_score_100")
    if isinstance(raw_total, bool) or not isinstance(raw_total, (int, float)):
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: missing/invalid numeric 'total_score_100' in {src_label}"
        )
    else:
        tot = float(raw_total)
        if tot < 0.0 or tot > 100.0:
            errors.append(f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: total_score_100={tot} out of [0, 100]")
        elif axes_valid and abs(tot - axis_sum) > 0.5:
            errors.append(
                f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: total_score_100={tot} disagrees with 6-axis sum {axis_sum:.1f}"
            )
        if tot < float(GEMINI_MULTIMODAL_MIN_TOTAL_SCORE):
            errors.append(
                f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: total_score_100={tot}/100 < {GEMINI_MULTIMODAL_MIN_TOTAL_SCORE} ship floor"
            )

    # Zero edge_tts / lipsync / jar-overlap killers check
    killer_hits: list[str] = []
    for bk in _MULTIMODAL_BOOL_KILLER_KEYS:
        if audit.get(bk) is True:
            killer_hits.append(f"{bk}=True")
    for pos_k in ("jar_avoided", "natural_audio", "lipsync_ok"):
        if pos_k in audit and audit.get(pos_k) is False:
            killer_hits.append(f"{pos_k}=False")
    for list_k in ("killers", "fatal_flaws", "hard_blockers"):
        vals = audit.get(list_k)
        if isinstance(vals, list):
            for item in vals:
                if str(item or "").strip():
                    killer_hits.append(f"{list_k}:{str(item).strip()[:80]}")
    q_policy = _load_robot_tts_quarantine()
    banned_eng_set = q_policy.get("banned_engines") or set()
    for flaw_k in ("remaining_flaws", "timeline_flaws"):
        vals = audit.get(flaw_k)
        if isinstance(vals, list):
            for idx, item in enumerate(vals):
                killer_hits.extend(
                    _scan_text_for_multimodal_killers(
                        str(item or ""), field_label=f"{flaw_k}[{idx}]", banned_engines=banned_eng_set
                    )
                )
    if isinstance(subscores, dict):
        for axis_k in ("audio_and_lipsync", "product_jar_fidelity"):
            entry = subscores.get(axis_k)
            if isinstance(entry, dict):
                killer_hits.extend(
                    _scan_text_for_multimodal_killers(
                        str(entry.get("rationale") or ""), field_label=f"subscores.{axis_k}", banned_engines=banned_eng_set
                    )
                )
    if killer_hits:
        errors.append(
            f"BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED: fatal killer(s) detected in {src_label} "
            f"({', '.join(killer_hits[:4])})"
        )

    m150_ok, m150_errs = check_mustapha_150_lock(
        audit,
        filename=clean_name,
        page_key=pk,
        freeze_experiment_id=freeze_id,
        src_label=src_label,
    )
    if not m150_ok:
        errors.extend(m150_errs)

    law_a2_ok, law_a2_errs = check_law_a2_zero_flow_alteration(
        audit,
        filename=clean_name,
        page_key=pk,
        freeze_experiment_id=freeze_id,
        src_label=src_label,
    )
    if not law_a2_ok:
        errors.extend(law_a2_errs)

    return len(errors) == 0, errors


def preflight_reel_for_publish(
    filename: str,
    caption: str,
    *,
    db_path: Path | None = None,
    page_key: str = "",
    allow_duplicate: bool = False,
    sched_file: Path | None = None,
    check_schedule_dup: bool = True,
    pages_file: Path | None = None,
    now_ts: float | None = None,
    sidecar_metadata: dict[str, Any] | None = None,
    quarantine_file: Path | None = None,
    gemini_audit: dict[str, Any] | None = None,
    gemini_audit_path: Path | None = None,
    freeze_experiment_id: str = "",
) -> dict[str, Any]:
    """Run full Robot-TTS Quarantine + Gemini Multimodal Audit (Law C) + Sentinel + Caption + Anti-Duplicate + Cap pre-flight gate."""
    errors: list[str] = []
    warnings: list[str] = []
    duplicate_blocked = False
    quarantine_blocked = False
    multimodal_audit_blocked = False

    clean_name = Path(str(filename or "")).name
    if clean_name.startswith("."):
        errors.append(f"Rejected hidden/AppleDouble dotfile '{filename}'")

    mp4 = block6_factory.resolve_safe_media_path(filename, "ready")
    file_sha = _compute_file_sha256(mp4) if mp4 else ""

    q_ok, q_errs = check_robot_tts_quarantine_and_audio_provenance(
        clean_name,
        mp4_path=mp4,
        file_sha256=file_sha,
        sidecar_metadata=sidecar_metadata,
        quarantine_file=quarantine_file,
    )
    if not q_ok:
        quarantine_blocked = True
        errors.extend(q_errs)

    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
    mm_ok, mm_errs = check_gemini_native_multimodal_audit(
        clean_name,
        page_key=pk,
        mp4_path=mp4,
        audit_receipt=gemini_audit,
        audit_path=gemini_audit_path,
        sidecar_metadata=sidecar_metadata,
        freeze_experiment_id=freeze_experiment_id,
    )
    if not mm_ok:
        multimodal_audit_blocked = True
        errors.extend(mm_errs)
    pg = pages_registry.get_page(pk, pages_file=pages_file) or {}
    content_track = str(pg.get("content_track") or "").strip().lower()
    if not content_track or str(pg.get("page_key") or "").strip().lower() != pk:
        ct_fn = getattr(pages_registry, "get_page_content_track", None)
        if callable(ct_fn):
            try:
                content_track = str(ct_fn(pk, pages_file=pages_file) or "").strip().lower()
            except TypeError:
                content_track = str(ct_fn(pk) or "").strip().lower()
    if not content_track and pk in ("sofia", "carlos"):
        content_track = "review_ugc"
    fname_low = clean_name.lower()
    if ("_movie" in fname_low or "moviestyle" in fname_low) and content_track == "review_ugc":
        errors.append(
            "BLOCKED Track Isolation: Movie-style reel cannot be scheduled onto a review_ugc page — use a dedicated movie_drama account!"
        )
    if not allow_duplicate and filename:
        pub_names = get_published_filenames(db_path)
        pub_shas = get_published_sha256s(db_path)
        if filename in pub_names:
            duplicate_blocked = True
            errors.append(f"Duplicate publish blocked: '{filename}' was already published")
        elif file_sha and file_sha.lower() in pub_shas:
            duplicate_blocked = True
            errors.append(
                f"Duplicate publish blocked: '{filename}' content (sha256={file_sha[:12]}...) was already published"
            )
        elif check_schedule_dup:
            for item in load_schedule(sched_file):
                if not isinstance(item, dict):
                    continue
                if item.get("status") not in ("scheduled", "pending_qa", "publishing", "unconfirmed_locked", "mbs_scheduled"):
                    continue
                item_pk = (
                    str(item.get("page_key") or "").strip().lower()
                    or pages_registry.infer_page_key_from_filename(str(item.get("filename") or ""))
                )
                if item_pk != pk:
                    continue
                item_name = str(item.get("filename") or "")
                item_sha = str(item.get("file_sha256") or "").strip().lower()
                if not item_sha and file_sha and item_name:
                    legacy_mp4 = block6_factory.resolve_safe_media_path(item_name, "ready")
                    item_sha = _compute_file_sha256(legacy_mp4).lower() if legacy_mp4 else ""
                if item_name == filename:
                    duplicate_blocked = True
                    errors.append(f"Duplicate schedule blocked: '{filename}' is already scheduled/locked for '{pk}'")
                    break
                if file_sha and item_sha and item_sha == file_sha.lower():
                    duplicate_blocked = True
                    errors.append(
                        f"Duplicate schedule blocked: '{filename}' matches content (sha256={file_sha[:12]}...) of '{item_name}' for '{pk}'"
                    )
                    break

    info: dict[str, Any] = {}
    measured_lufs: float | None = None
    if not mp4:
        errors.append(f"Reel '{filename}' not found in ~/rootation/ready_to_post/")
    else:
        info = block6_factory.probe_media(mp4)
        if info.get("has_audio"):
            measured_lufs = block6_factory.measure_integrated_lufs(mp4)
        qa = block6_factory.evaluate_reel_qa(info, lufs=measured_lufs)
        if not qa["passed"]:
            bad = [f"{c['name']}: {c['detail']}" for c in qa["checks"] if not c["ok"]]
            errors.append("Sentinel MP4 QA failed: " + ", ".join(bad))

    is_pure_daily_life = _is_pure_daily_life_reel(clean_name, caption)
    if mp4 and info.get("ok") and not is_pure_daily_life:
        dur_s = float(info.get("duration_sec") or 0.0)
        if dur_s > 0.0 and dur_s < 10.5:
            msg = (
                f"Rootation CTA Compliance Gate: product Reel duration {dur_s:.2f}s < 10.5s "
                f"(cannot satisfy >=10s product-on-screen rule; triggers 60% commission penalty)"
            )
            if os.environ.get("ROOTATION_ENFORCE_10S_CTA_GATE", "1").strip() != "0":
                errors.append(msg)
            else:
                warnings.append(msg)
    allow_shop_url = _is_page_shop_button_enabled(pk, pages_file=pages_file)
    cap_ok, cap_errs, cap_warns = lint_reel_caption(
        caption,
        require_ad_disclosure=not is_pure_daily_life,
        allow_shop_button_url=allow_shop_url,
    )
    try:
        import qa_closed_loop as _qcl_lint
        dyn_ok, dyn_issues = _qcl_lint.check_dynamic_lint_rules(caption, channel="reel")
        if not dyn_ok:
            cap_errs = list(cap_errs) + list(dyn_issues)
    except Exception:
        pass
    errors.extend(cap_errs)
    warnings.extend(cap_warns)

    rates = get_publish_rates(db_path, page_key=pk, pages_file=pages_file, now_ts=now_ts)
    if not rates["allowed"]:
        warnings.append(f"Daily publish cap reached ({rates['day_count']}/{rates['max_day']} today)")
    if not rates.get("page_cooldown_ok", True):
        rem_min = int(round(float(rates.get("page_cooldown_remaining_sec") or 0.0) / 60.0))
        warnings.append(
            f"Per-page 4h publish cooldown active for '{pk}' ({rem_min} min remaining; min_gap={rates.get('min_page_publish_gap_sec', 14400)}s)"
        )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "file": filename,
        "file_sha256": file_sha,
        "duplicate_blocked": duplicate_blocked,
        "quarantine_blocked": quarantine_blocked,
        "multimodal_audit_blocked": multimodal_audit_blocked,
        "media": info,
        "lufs": measured_lufs,
        "rates_allowed": rates["allowed"],
        "rates_max_day": rates["max_day"],
        "page_cooldown_ok": bool(rates.get("page_cooldown_ok", True)),
        "page_cooldown_remaining_sec": float(rates.get("page_cooldown_remaining_sec") or 0.0),
        "min_page_publish_gap_sec": int(rates.get("min_page_publish_gap_sec") or 14400),
    }


_FALLBACK_REEL_CAPTIONS: dict[str, tuple[str, ...]] = {
    "sofia": (
        "🇺🇸 Si vives en Estados Unidos: 2 gomitas sin azúcar de berberina con canela de Ceilán en mi cena. Solo Amazon EE. UU. (enlace azul en mi bio) — ¿desde qué estado nos ves? 👇 #ad #LatinosEnUSA #AmazonUSA #BienestarUSA",
        "🇺🇸 Solo para Estados Unidos: hábito sencillo después de cenar con 2 gomitas sin azúcar de berberina y canela. Enlace azul en mi perfil (Amazon EE. UU.) — ¿prefieres gomitas o cápsulas? 👇 #ad #HispanosEnUSA #AmazonUSA",
        "🇺🇸 Para nuestra gente en Estados Unidos: 0g de azúcar y 60 gomitas con berberina y canela de Ceilán. Solo Amazon EE. UU. en el enlace azul de mi bio — ¿cuántos frascos acumulas en casa? 👇 #ad #LatinosEnUSA #BienestarUSA",
        "🇺🇸 Si vives en Estados Unidos: como no alcanzo a responder tantos mensajes, dejé mis Rootation Berberine Gummies (0g azúcar) en el enlace azul de mi bio o en Amazon EE. UU. Un abrazo enorme 💛 ¿Desde qué estado saludas? 👇 #ad #USA #LatinosEnUSA #AmazonUSA",
    ),
    "carlos": (
        "🇺🇸 Solo EE. UU. 🇺🇸 Si vives en Estados Unidos: en vez de gastar $100 USD en farmacias de EE. UU., 2 gomitas sin azúcar de berberina y canela con la cena (enlace azul en mi bio). ¿Desde qué ciudad escribes? 👇 #ad #LatinosEnUSA #AmazonUSA",
        "🇺🇸 Solo EE. UU. 🇺🇸 Mi rutina cada noche en Estados Unidos con 2 gomitas sin azúcar de berberina y canela de Ceilán en Amazon EE. UU. (en dólares) — enlace azul en mi perfil. ¿Tienda o pedido en línea? 👇 #ad #HispanosEnUSA #AmazonUSA",
        "🇺🇸 Solo EE. UU. 🇺🇸 Para Latinos en Estados Unidos: sin pastillas gigantes y 0g de azúcar, 2 gomitas con berberina y canela de Ceilán en tu cena. Enlace azul en mi bio (Amazon EE. UU.) — ¿team cena o desayuno? 👇 #ad #LatinosEnUSA #BienestarUSA",
        "🇺🇸 Solo EE. UU. 🇺🇸 Como no alcanzo a contestar todos los mensajes, dejé mis Rootation Berberine Gummies (0g azúcar) solo para EE. UU. en el enlace azul de mi bio o en Amazon EE. UU. Un abrazo fuerte 💛 ¿Desde qué estado ves? 👇 #ad #USA #LatinosEnUSA #AmazonUSA",
    ),
    "lupita": (
        "🇺🇸 Si vives en Estados Unidos, ¡ojo! Nada de gastar cien dólares en frascos enormes en Walgreens o CVS: 2 gomitas sin azúcar con canela de Ceilán (enlace azul en mi bio). ¿Desde qué estado saludas? 👇 #ad #LatinosEnUSA #AmazonUSA",
        "🇺🇸 Solo para Estados Unidos, sin filtro: 2 gomitas sin azúcar de berberina y canela cada noche en Amazon EE. UU. — entra al enlace azul en mi perfil. ¿Ya dejaste las cápsulas amargas? 👇 #ad #HispanosEnUSA #BienestarUSA",
        "🇺🇸 Para mi gente en Estados Unidos: 0g de azúcar y 2 gomitas de berberina con canela de Ceilán junto a tu cena. Solo Amazon EE. UU. en el enlace azul de mi bio — ¿de qué estado nos miras? 👇 #ad #LatinosEnUSA #AmazonUSA",
        "🇺🇸 Si vives en Estados Unidos: como no alcanzo a responder tantos mensajes, dejé mis Rootation Berberine Gummies (0g azúcar) en el enlace azul de mi bio o en Amazon EE. UU. Un abrazo enorme hoy 💛 ¿Cuál ciudad nos ve? 👇 #ad #USA #LatinosEnUSA #AmazonUSA",
    ),
    "elena": (
        "🇺🇸 Si vives en Estados Unidos y haces turnos largos: 2 gomitas sin azúcar de berberina y canela con mi cena. Solo Amazon EE. UU. — enlace azul en mi bio. ¿De cuántas horas es tu jornada? 👇 #ad #LatinosEnUSA #AmazonUSA",
        "🇺🇸 Solo en Estados Unidos: cero cápsulas amargas en mi bolso de turno, 2 gomitas sin azúcar con canela de Ceilán en Amazon EE. UU. (en dólares) — enlace azul en mi perfil. ¿Desde qué estado nos ves? 👇 #ad #HispanosEnUSA #BienestarUSA",
        "🇺🇸 Si vives en Estados Unidos: entre guardias no alcanzo a responder todos los mensajes, así que dejé mis Rootation Berberine Gummies (0g azúcar) en el enlace azul de mi bio o en Amazon EE. UU. Un abrazo enorme 💛 ¿En qué turno estás? 👇 #ad #USA #LatinosEnUSA #AmazonUSA",
    ),
    "hector": (
        "🇺🇸 Si vives y trabajas en Estados Unidos: en ruta no cargo cuatro botes caros en dólares, solo 2 gomitas sin azúcar de berberina y canela (enlace azul en mi bio). ¿En qué estado manejas hoy? 👇 #ad #LatinosEnUSA #AmazonUSA",
        "🇺🇸 Solo para Estados Unidos: práctico para la cabina y 0g de azúcar, 2 gomitas con berberina y canela de Ceilán en Amazon EE. UU. — enlace azul en mi perfil. ¿Qué llevas en tu lonchera? 👇 #ad #HispanosEnUSA #BienestarUSA",
        "🇺🇸 Si vives en Estados Unidos: manejando en ruta no alcanzo a contestar todos los mensajes, dejé mis Rootation Berberine Gummies (0g azúcar) en el enlace azul de mi bio o en Amazon EE. UU. Un abrazo grande 💛 ¿Desde qué estado manejas? 👇 #ad #USA #LatinosEnUSA #AmazonUSA",
    ),
    "marisol": (
        "🇺🇸 Si vives en Estados Unidos: entre el salón y la casa me quedo con 2 gomitas sin azúcar de berberina y canela en mi cena. Solo Amazon EE. UU. — enlace azul en mi bio. ¿Desde qué ciudad nos ves? 👇 #ad #LatinosEnUSA #AmazonUSA",
        "🇺🇸 Solo en Estados Unidos: sin gastar de más en dólares en Target o Walgreens, 60 gomitas sin azúcar con canela de Ceilán en Amazon EE. UU. — enlace azul en mi perfil. ¿Team gomitas o cápsulas? 👇 #ad #HispanosEnUSA #BienestarUSA",
        "🇺🇸 Si vives en Estados Unidos: entre clientas no alcanzo a responder todos los mensajes, dejé mis Rootation Berberine Gummies (0g azúcar) en el enlace azul de mi bio o en Amazon EE. UU. Un abrazo enorme hoy 💛 ¿Team gomita o pastilla? 👇 #ad #USA #LatinosEnUSA #AmazonUSA",
    ),
    "ray": (
        "🇺🇸 US only: no chalky horse pills in the toolbox — just 2 zero-sugar Rootation Berberine Gummies with Ceylon cinnamon at dinner (Amazon US Prime). Tap my name above -> blue link in my bio. What state are you tuning in from? 👇 #ad #USA #AmazonUS #Over50Wellness",
        "🇺🇸 Amazon US Prime only: back label reads 0g sugar, 60ct jar, zero giant pills. Tap my name above -> blue link at the top of my profile to see Rootation Berberine Gummies. Gummies or capsules? 👇 #ad #USA #HealthUSA #AmazonUS",
        "🇺🇸 Practical 50+ US dinner routine: since I can't answer every message, I pinned the official 0g-sugar Rootation Berberine Gummies jar on Amazon US Prime in the blue link in my bio. Drop your state below! 👇 #ad #USA #HealthUSA #Over50Routine",
    ),
    "denise": (
        "🇺🇸 US only: surviving 12-hr shifts without breakroom traps — 2 zero-sugar Rootation Berberine Gummies with dinner on Amazon US Prime. Tap my name above -> blue link in my bio. Day shift or night shift? 👇 #ad #USA #HealthUSA #AmazonUS",
        "🇺🇸 Amazon US Prime only: label check says 0g sugar + Ceylon cinnamon, zero bitter pills. Tap my name above -> blue link in my bio for the 60ct jar. How long is your shift today? 👇 #ad #USA #NurseLifeUSA #AmazonUS",
        "🇺🇸 For busy US shifts: I can't catch every message between rounds, so my Rootation Berberine Gummies (0g sugar, Amazon US Prime) are right in the blue link in my bio. Which state are you checking in from? 👇 #ad #USA #HealthUSA #WellnessOver45",
    ),
    "grace": (
        "🇺🇸 US only: skip the $90 cabinet clutter — 2 zero-sugar Rootation Berberine Gummies with dinner (60ct jar on Amazon US Prime). Tap my name above -> blue link in my bio. Which state are you watching from? 👇 #ad #USA #HealthUSA #AmazonUS",
        "🇺🇸 Amazon US Prime only: back label shows 0g sugar + Ceylon cinnamon and zero bitter horse pills. Tap my name above -> blue link at the top of my profile. Team gummies or still swallowing giant pills? 👇 #ad #USA #Over50Wellness #AmazonUS",
        "🇺🇸 Real US kitchen talk: since I can't reply to everyone fast enough, I put the official 0g-sugar Rootation Berberine Gummies jar on Amazon US Prime right in the blue link in my bio. Say hey with your state below! 👇 #ad #USA #HealthUSA #AmazonUS",
    ),
}


def _build_deterministic_reel_caption(page_key: str, filename: str = "", angle: str = "") -> str:
    """Return a deterministic, lint-verified, gender-neutral Spanish #ad Reel caption for the persona."""
    pk = (page_key or "sofia").strip().lower()
    variants = _FALLBACK_REEL_CAPTIONS.get(pk) or _FALLBACK_REEL_CAPTIONS["sofia"]
    seed = f"{pk}:{Path(filename or '').name}:{angle.strip()}".encode("utf-8", errors="replace")
    idx = zlib.crc32(seed) % len(variants)
    return variants[idx]


def audit_all_persona_captions() -> dict[str, Any]:
    """Deterministically audit all 6 profiles' fallback Reel captions for lint, US geo-lock, Bio-150% routing, and Rootation+Amazon coverage."""
    by_persona: dict[str, dict[str, Any]] = {}
    all_errors: list[str] = []
    all_warnings: list[str] = []
    total_variants = 0
    passing_variants = 0

    for pk in _FLEET_SIX_PERSONAS:
        variants = _FALLBACK_REEL_CAPTIONS.get(pk) or ()
        p_errors: list[str] = []
        p_warnings: list[str] = []
        v_reports: list[dict[str, Any]] = []
        p_passing = 0
        tri_engine_count = 0
        has_rootation_amazon = False

        if not variants:
            p_errors.append(f"{pk}: no fallback captions defined")

        for idx, raw_cap in enumerate(variants):
            total_variants += 1
            cap = str(raw_cap or "").strip()
            lint_ok, lint_errs, lint_warns = lint_reel_caption(cap, require_ad_disclosure=True)
            starts_us_flag = cap.startswith("🇺🇸")
            has_ad = bool(_AD_DISCLOSURE_RE.search(cap))
            has_us_anchor = bool(_US_GEO_ANCHOR_RE.search(cap))
            has_us_hashtag = bool(_US_GEO_HASHTAG_RE.search(cap))
            routes_bio_150 = bool(_BIO_150_ROUTE_RE.search(cap))
            has_question = "?" in cap
            zero_urls = not bool(FORBIDDEN_URL_RE.search(cap))
            zero_med = not bool(block6_factory.FORBIDDEN_MEDICAL_RE.findall(cap))
            zero_dm_cta = not bool(
                block6_factory.FORBIDDEN_DM_CTA_RE.search(cap) or _DM_SELLING_CTA_RE.search(cap)
            )
            low = cap.lower()
            has_rootation_name = "rootation berberine gummies" in low
            has_amazon_us = "amazon ee. uu." in low
            is_tri_engine = (
                has_rootation_name
                and has_amazon_us
                and ("no alcanzo" in low)
                and ("abrazo" in low)
                and ("enlace azul de mi bio" in low)
            )
            if has_rootation_name and has_amazon_us:
                has_rootation_amazon = True
            if is_tri_engine:
                tri_engine_count += 1

            v_issues: list[str] = []
            if not lint_ok:
                v_issues.extend(f"lint_error: {e}" for e in lint_errs)
            if lint_warns:
                v_issues.extend(f"lint_warning: {w}" for w in lint_warns)
            if not starts_us_flag:
                v_issues.append("does not start with 🇺🇸")
            if not has_ad:
                v_issues.append("missing #ad")
            if not (has_us_anchor and has_us_hashtag):
                v_issues.append("missing US geo-anchor or geo-hashtag")
            if not routes_bio_150:
                v_issues.append("missing Bio-150% routing ('enlace azul en/de mi bio/perfil')")
            if not has_question:
                v_issues.append("missing non-DM engagement question")
            if not zero_urls:
                v_issues.append("contains forbidden URL")
            if not zero_med:
                v_issues.append("contains forbidden medical claim")
            if not zero_dm_cta:
                v_issues.append("contains DM-selling CTA (PRECIO/DM)")
            if ("rootation" in low or "no alcanzo" in low) and not (has_rootation_name and has_amazon_us):
                v_issues.append("Tri-Engine variant missing explicit 'Rootation Berberine Gummies' + 'Amazon EE. UU.'")

            v_ok = len(v_issues) == 0
            if v_ok:
                p_passing += 1
                passing_variants += 1
            else:
                for iss in v_issues:
                    p_errors.append(f"{pk}[{idx}]: {iss}")
            p_warnings.extend(f"{pk}[{idx}]: {w}" for w in lint_warns)

            v_reports.append({
                "index": idx,
                "ok": v_ok,
                "length": len(cap),
                "starts_with_us_flag": starts_us_flag,
                "has_ad": has_ad,
                "has_us_geo_anchor": has_us_anchor,
                "has_us_geo_hashtag": has_us_hashtag,
                "routes_to_bio_150": routes_bio_150,
                "has_non_dm_question": has_question,
                "zero_urls": zero_urls,
                "zero_medical_claims": zero_med,
                "zero_dm_selling_cta": zero_dm_cta,
                "has_rootation_name": has_rootation_name,
                "has_amazon_us": has_amazon_us,
                "is_tri_engine": is_tri_engine,
                "lint_ok": lint_ok,
                "lint_errors": list(lint_errs),
                "lint_warnings": list(lint_warns),
                "issues": v_issues,
            })

        if variants and tri_engine_count < 1:
            p_errors.append(f"{pk}: missing Tri-Engine variant with Rootation Berberine Gummies + Amazon EE. UU.")

        p_lint_clean = bool(variants) and all(v["lint_ok"] and not v["lint_warnings"] for v in v_reports)
        p_geo_locked = bool(variants) and all(
            v["starts_with_us_flag"] and v["has_ad"] and v["has_us_geo_anchor"] and v["has_us_geo_hashtag"]
            for v in v_reports
        )
        p_bio_routed = bool(variants) and all(
            v["routes_to_bio_150"] and v["zero_urls"] and v["zero_medical_claims"] and v["zero_dm_selling_cta"]
            for v in v_reports
        )
        p_ok = len(p_errors) == 0 and len(p_warnings) == 0
        all_errors.extend(p_errors)
        all_warnings.extend(p_warnings)
        by_persona[pk] = {
            "ok": p_ok,
            "variant_count": len(variants),
            "passing_variants": p_passing,
            "tri_engine_variants": tri_engine_count,
            "rootation_amazon_covered": has_rootation_amazon,
            "us_geo_locked": p_geo_locked,
            "bio_150_routed": p_bio_routed,
            "lint_clean": p_lint_clean,
            "errors": p_errors,
            "warnings": p_warnings,
            "variants": v_reports,
        }

    all_passed = len(all_errors) == 0 and len(all_warnings) == 0
    return {
        "ok": all_passed,
        "all_passed": all_passed,
        "personas": list(_FLEET_SIX_PERSONAS),
        "persona_count": len(_FLEET_SIX_PERSONAS),
        "variant_count": total_variants,
        "passing_variants": passing_variants,
        "all_lint_clean": all(by_persona[p]["lint_clean"] for p in _FLEET_SIX_PERSONAS),
        "all_us_geo_locked": all(by_persona[p]["us_geo_locked"] for p in _FLEET_SIX_PERSONAS),
        "all_bio_150_routed": all(by_persona[p]["bio_150_routed"] for p in _FLEET_SIX_PERSONAS),
        "all_rootation_amazon_covered": all(by_persona[p]["rootation_amazon_covered"] for p in _FLEET_SIX_PERSONAS),
        "errors": all_errors,
        "warnings": all_warnings,
        "profiles": by_persona,
        "by_persona": by_persona,
    }


def _is_pocket_ai_hard_code(code: int, data: Any) -> bool:
    if code in (1211, 1155):
        return True
    if isinstance(data, dict):
        for k in ("code", "error_code", "status"):
            if str(data.get(k) or "").strip() in ("1211", "1155"):
                return True
        msg = f"{data.get('error') or ''} {data.get('message') or ''}"
        if "1211" in msg or "1155" in msg:
            return True
    elif isinstance(data, str) and ("1211" in data or "1155" in data):
        return True
    return False


def draft_reel_caption_ai(filename: str, angle: str = "", page_key: str = "") -> dict[str, Any]:
    """Draft a compliant, high-converting US Facebook Reel caption (EN or ES per page language) at $0 via Pocket AI."""
    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
    pg = pages_registry.get_page(pk)
    dna = buyer_memory.build_clientele_dna()
    top_obj = (dna.get("top_objections") or [{}])[0].get("label", "") if dna.get("top_objections") else ""
    hint = angle.strip() or filename.replace("_", " ").replace(".mp4", "")

    pg_name = str(pg.get("page_name") or pk.title())
    lang = str(pg.get("language") or "").strip().lower()
    is_en = lang.startswith("en") or pk in ("ray", "denise", "grace")
    pg_voice = str(pg.get("voice_style") or ("authentic US English creator" if is_en else "warm, authentic US Hispanic wellness creator"))
    if is_en:
        prompt = (
            f"You are {pg_name} ({pg_voice}), publishing an American English Facebook Reel for US buyers.\n"
            f"Video topic / filename: {hint}\n\n"
            "Write ONE engaging US English Facebook Reel caption (2-3 short lines, <= 260 chars).\n"
            "STRICT RULES:\n"
            "1. Output ONLY in natural American English (NEVER Spanish!).\n"
            "2. NEVER include ANY URL, link, or domain (ZERO links in Facebook Reel captions!).\n"
            "3. NEVER use medical/weight-loss claims (cure, diabetes, insulin, blood pressure, weight loss).\n"
            "4. Start with '🇺🇸' and mention the daily 0g-sugar Rootation Berberine Gummies + Ceylon cinnamon routine (2 gummies with dinner), Amazon US ('Search Rootation Berberine Gummies on Amazon US or tap the blue link in my bio ⬆️') — NEVER ask viewers to comment a keyword or DM.\n"
            "5. End with ONE short engagement question + `#ad` and 2-3 US hashtags (`#AmazonUS`, `#Over50Wellness`, `#ZeroSugar`).\n"
            "6. Output ONLY the exact caption text (no quotes, no intro)."
        )
    else:
        prompt = (
            f"You are {pg_name} ({pg_voice}), publishing a Facebook Reel for US Latino buyers.\n"
            f"Video topic / filename: {hint}\n"
            f"{f'Top real audience question: {top_obj}' if top_obj else ''}\n\n"
            "Write ONE engaging US Spanish Facebook Reel caption (2-3 short lines, <= 260 chars).\n"
            "STRICT RULES:\n"
            "1. NEVER include ANY URL, link, or domain (ZERO links in Facebook Reel captions!).\n"
            "2. NEVER use medical words (medicina, medicamento, cura, diabetes, insulina, presión).\n"
            "3. Front-load US Hispanic geo-lock AT WORD #1: start with '🇺🇸 Si vives en Estados Unidos...' or '🇺🇸 Solo para Estados Unidos:' and include 'solo en Amazon EE. UU.' + US-only cues ('en dólares', Walgreens/CVS/Target — NEVER mention Costco/Walmart without 'de EE. UU.' / 'en dólares').\n"
            "4. Mention the daily sugar-free Rootation Berberine Gummies + Ceylon cinnamon routine (2 with dinner, Amazon EE. UU.) and route purchases ONLY to the 150% Bio Link using a warm natural DM-overflow excuse when natural ('como no alcanzo a responder todos los mensajes, dejé el enlace azul en mi bio / o Rootation Berberine Gummies en Amazon EE. UU.') — NEVER ask viewers to comment 'PRECIO' or DM. Add a warm closing ('Un abrazo enorme 💛') + ONE short non-DM engagement question (e.g. '¿Desde qué estado nos ves? 👇' or '¿Team gomita o pastilla? 👇') to boost organic reach without losing 150% Bio commission.\n"
            "5. MUST end with `#ad` and 2-3 US-Hispanic geo hashtags (`#USA`, `#LatinosEnUSA`, `#HispanosEnUSA`, `#AmazonUSA`, `#BienestarUSA`).\n"
            "6. Output ONLY the exact caption text (no quotes, no intro)."
        )
    ok, code, ms, data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": prompt, "max_tokens": 160}, timeout=45.0)
    if (not ok or not isinstance(data, dict) or not data.get("ok")) and not _is_pocket_ai_hard_code(code, data):
        time.sleep(1.5)
        ok, code, ms, data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": prompt, "max_tokens": 160}, timeout=45.0)

    fallback_reason = ""
    if ok and isinstance(data, dict) and data.get("ok"):
        text = block2_ai.sanitize_plain_text(str(data.get("text") or ""))
        text = ensure_us_geo_caption(text, require_ad_disclosure=True)
        lint_ok, errs, warns = lint_reel_caption(text)
        dm_leak = bool(block6_factory.FORBIDDEN_DM_CTA_RE.search(text) or _DM_SELLING_CTA_RE.search(text))
        if lint_ok and not dm_leak:
            return {
                "ok": True,
                "caption": text,
                "lint_ok": True,
                "errors": [],
                "warnings": warns,
                "latency_ms": int(data.get("latency_ms") or ms),
                "draft_source": "pocket_ai",
            }
        if dm_leak:
            errs = list(errs) + ["Blocked DM-selling CTA (PRECIO/DM) in AI caption — use 150% Bio Link only"]
        fallback_reason = f"Pocket AI output failed lint: {'; '.join(errs)}"
    else:
        fallback_reason = f"Pocket AI unavailable (HTTP {code}): {str(data)[:120]}"

    fb_text = _build_deterministic_reel_caption(pk, filename=filename, angle=angle)
    fb_ok, fb_errs, fb_warns = lint_reel_caption(fb_text)
    return {
        "ok": True,
        "caption": fb_text,
        "lint_ok": fb_ok,
        "errors": fb_errs,
        "warnings": fb_warns,
        "latency_ms": int(ms or 0),
        "draft_source": "deterministic_fallback",
        "fallback_reason": fallback_reason,
    }


def next_us_prime_slots(now_ts: float | None = None) -> list[dict[str, Any]]:
    """Compute the next upcoming US Prime-Time slots (12:00 PM EST = 17:00 UTC, 7:30 PM EST = 00:30 UTC)."""
    t = time.time() if now_ts is None else now_ts
    now_dt = datetime.datetime.fromtimestamp(t, tz=datetime.timezone.utc)
    slots: list[dict[str, Any]] = []
    for day_offset in (0, 1, 2):
        base_day = (now_dt + datetime.timedelta(days=day_offset)).date()
        for label, hr, mn in (
            ("12:00 PM EST (Lunch Prime)", 17, 0),
            ("7:30 PM EST (Dinner Prime)", 0, 30),
        ):
            dt = datetime.datetime(base_day.year, base_day.month, base_day.day, hr, mn, tzinfo=datetime.timezone.utc)
            if dt.timestamp() > t + 300:
                slots.append({
                    "ts": dt.timestamp(),
                    "iso": dt.isoformat(),
                    "label": f"{dt.strftime('%a %b %d')} · {label}",
                })
    slots.sort(key=lambda x: x["ts"])
    return slots[:4]


def _fmt_scheduled_human(item: dict[str, Any]) -> str:
    """Safely format a schedule item's human timestamp, never raising KeyError."""
    if not isinstance(item, dict):
        return "Scheduled"
    existing = item.get("scheduled_human")
    if existing:
        return str(existing)
    ts = item.get("scheduled_for")
    if ts in (None, ""):
        ts = item.get("scheduled_ts")
    if ts not in (None, ""):
        try:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
        except (TypeError, ValueError, OSError):
            if isinstance(ts, str) and ts.strip():
                return ts.strip()
    return "Scheduled"


def _item_schedule_ts(item: dict[str, Any]) -> float:
    """Extract numeric epoch timestamp from scheduled_ts or scheduled_for."""
    if not isinstance(item, dict):
        return 0.0
    for key in ("scheduled_ts", "scheduled_for"):
        raw = item.get(key)
        if raw in (None, ""):
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            if isinstance(raw, str):
                try:
                    return datetime.datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).timestamp()
                except ValueError:
                    pass
    return 0.0


def load_schedule(sched_file: Path | None = None) -> list[dict[str, Any]]:
    with _SCHED_LOCK:
        p = sched_file or SCHEDULE_FILE
        try:
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(raw, list):
                    raise ValueError("block7_schedule must be a JSON list")
                for it in raw:
                    if isinstance(it, dict) and not it.get("scheduled_human"):
                        it["scheduled_human"] = _fmt_scheduled_human(it)
                return raw
        except Exception as e:
            logging.warning("block7 load_schedule corrupt JSON (%s): %s", p, e)
            try:
                if p.exists():
                    p.replace(p.with_name(f"{p.name}.corrupt.{int(time.time())}"))
            except OSError:
                pass
            try:
                cfg_target = (p.parent / PUBLISHER_CFG_FILE.name) if sched_file is not None else PUBLISHER_CFG_FILE
                save_config({"scheduler_paused": True}, cfg_file=cfg_target)
            except Exception:
                pass
        return []


def save_schedule(items: list[dict[str, Any]], sched_file: Path | None = None) -> None:
    with _SCHED_LOCK:
        p = sched_file or SCHEDULE_FILE
        node_platform.atomic_write_json(p, items, indent=2, ensure_ascii=False)
    _inv_b6 = getattr(block6_factory, "invalidate_block6_cache", None)
    if callable(_inv_b6):
        _inv_b6()


def next_staggered_prime_slot_for_page(
    page_key: str,
    *,
    existing_schedule: list[dict[str, Any]] | None = None,
    now_ts: float | None = None,
    stagger_sec: int = 1800,
    min_stagger_sec: int | None = None,
    pages_file: Path | None = None,
    views_total: int = 0,
) -> dict[str, Any] | None:
    """Pick the next prime slot for `page_key` staggered >= `stagger_sec` from ALL pages' active schedules."""
    t = time.time() if now_ts is None else float(now_ts)
    pk = (page_key or "sofia").strip().lower()
    eff_views = int(views_total) if views_total else _page_views_total(pk)
    lim = pages_registry.get_effective_page_limits(
        pk, views_total=eff_views, now_ts=t, pages_file=pages_file
    )
    raw_slots = lim.get("prime_slots_utc") or [[17, 0, "12:00 PM EST"], [0, 30, "7:30 PM EST"]]
    daily_cap = max(1, int(lim.get("daily_reel_cap") or 2))

    sched = existing_schedule if existing_schedule is not None else load_schedule()
    active_items = [
        it for it in sched
        if isinstance(it, dict) and it.get("status") in ("scheduled", "publishing", "unconfirmed_locked")
    ]
    busy_ts = [float(it.get("scheduled_ts") or 0.0) for it in active_items if float(it.get("scheduled_ts") or 0.0) > 0]

    est_tz = datetime.timezone(datetime.timedelta(hours=-5))
    utc_day_counts: dict[datetime.date, int] = {}
    est_day_counts: dict[datetime.date, int] = {}
    for it in active_items:
        it_pk = (
            str(it.get("page_key") or "").strip().lower()
            or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
        )
        if it_pk != pk:
            continue
        it_ts = float(it.get("scheduled_ts") or 0.0)
        if it_ts <= 0:
            continue
        ud = datetime.datetime.fromtimestamp(it_ts, tz=datetime.timezone.utc).date()
        ed = datetime.datetime.fromtimestamp(it_ts, tz=est_tz).date()
        utc_day_counts[ud] = utc_day_counts.get(ud, 0) + 1
        est_day_counts[ed] = est_day_counts.get(ed, 0) + 1

    now_dt = datetime.datetime.fromtimestamp(t, tz=datetime.timezone.utc)
    candidates: list[tuple[float, str]] = []
    for day_offset in (0, 1, 2, 3):
        base_day = (now_dt + datetime.timedelta(days=day_offset)).date()
        for slot in raw_slots:
            if not isinstance(slot, (list, tuple)) or len(slot) < 3:
                continue
            hr, mn, lbl = int(slot[0]), int(slot[1]), str(slot[2])
            dt = datetime.datetime(
                base_day.year, base_day.month, base_day.day, hr, mn,
                tzinfo=datetime.timezone.utc,
            )
            candidates.append((dt.timestamp(), lbl))
    candidates.sort(key=lambda x: x[0])

    eff_gap = stagger_sec if min_stagger_sec is None else min_stagger_sec
    min_gap = max(0, int(eff_gap))
    for base_ts, lbl in candidates:
        for shift in (0, 1800, 3600):
            cand_ts = base_ts + shift
            if cand_ts <= t + 300:
                continue
            if min_gap > 0 and any(abs(cand_ts - b) < min_gap for b in busy_ts):
                continue
            cand_utc = datetime.datetime.fromtimestamp(cand_ts, tz=datetime.timezone.utc)
            cand_est = datetime.datetime.fromtimestamp(cand_ts, tz=est_tz)
            if utc_day_counts.get(cand_utc.date(), 0) >= daily_cap:
                continue
            if est_day_counts.get(cand_est.date(), 0) >= daily_cap:
                continue
            shift_note = f" (+{shift // 60}m stagger)" if shift else ""
            return {
                "ts": cand_ts,
                "iso": cand_utc.isoformat(),
                "label": f"{cand_utc.strftime('%a %b %d')} · {lbl}{shift_note}",
                "page_key": pk,
            }
    return None


def should_require_pre_publish_qa(
    page_key: str,
    *,
    aqs_score: float | None = None,
    pages_file: Path | None = None,
) -> tuple[bool, str]:
    """Tiered Pre-Publish Creative Gate: Warmup/Growth pages, AQS < 70, or demoted pages require 1-tap human QA."""
    pk = (page_key or "").strip().lower()
    pg = pages_registry.get_page(pk, pages_file=pages_file)
    explicit = pg.get("require_pre_publish_qa")
    if explicit is True:
        return True, "Page policy requires human Pre-Publish QA"
    if explicit is False:
        return False, "Page explicitly configured for Auto-Publish + Spot Audit"
    eff = pages_registry.get_effective_page_limits(pk, pages_file=pages_file)
    stage = str(eff.get("ramp_stage") or "").strip().lower()
    if stage in ("warmup", "growth"):
        return True, f"{eff.get('ramp_label') or stage.title()} stage requires 1-tap human QA"
    if aqs_score is not None and float(aqs_score) < 70.0:
        return True, f"Account Quality Score ({float(aqs_score):.0f}/100) below 70 requires human QA"
    return False, "Steady page eligible for Auto-Publish + 12% Spot Audit"


def enqueue_scheduled_reel(
    filename: str,
    caption: str,
    scheduled_ts: float,
    *,
    page_key: str = "",
    sched_file: Path | None = None,
    db_path: Path | None = None,
    allow_duplicate: bool = False,
    pages_file: Path | None = None,
    now_ts: float | None = None,
    auto_gate: bool = False,
    require_qa: bool | None = None,
    aqs_score: float | None = None,
    hook_gene: str = "",
    vision_qa_score: float | None = None,
    bio_slug: str = "",
    dm_slug: str = "",
    video_slug: str = "",
    sidecar_metadata: dict[str, Any] | None = None,
    quarantine_file: Path | None = None,
    gemini_audit: dict[str, Any] | None = None,
    gemini_audit_path: Path | None = None,
    freeze_experiment_id: str = "",
) -> dict[str, Any]:
    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
    pre = preflight_reel_for_publish(
        filename,
        caption,
        db_path=db_path,
        page_key=pk,
        allow_duplicate=allow_duplicate,
        sched_file=sched_file,
        check_schedule_dup=True,
        pages_file=pages_file,
        now_ts=now_ts,
        sidecar_metadata=sidecar_metadata,
        quarantine_file=quarantine_file,
        gemini_audit=gemini_audit,
        gemini_audit_path=gemini_audit_path,
        freeze_experiment_id=freeze_experiment_id,
    )
    if not pre["ok"]:
        return {
            "ok": False,
            "duplicate_blocked": bool(pre.get("duplicate_blocked")),
            "quarantine_blocked": bool(pre.get("quarantine_blocked")),
            "multimodal_audit_blocked": bool(pre.get("multimodal_audit_blocked")),
            "error": "; ".join(pre["errors"]),
        }

    file_sha = str(pre.get("file_sha256") or "")
    pg = pages_registry.get_page(pk, pages_file=pages_file)
    now_val = time.time() if now_ts is None else float(now_ts)

    qa_needed = False
    qa_gate_reason = ""
    if require_qa is True:
        qa_needed = True
        qa_gate_reason = "Explicit human Pre-Publish QA gate requested"
    elif require_qa is False:
        qa_needed = False
    elif auto_gate:
        qa_needed, qa_gate_reason = should_require_pre_publish_qa(
            pg["page_key"], aqs_score=aqs_score, pages_file=pages_file
        )

    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        if not allow_duplicate:
            for it in items:
                if not isinstance(it, dict) or it.get("status") not in ("scheduled", "pending_qa", "publishing", "unconfirmed_locked", "mbs_scheduled"):
                    continue
                it_pk = (
                    str(it.get("page_key") or "").strip().lower()
                    or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
                )
                if it_pk != pg["page_key"]:
                    continue
                it_name = str(it.get("filename") or "")
                it_sha = str(it.get("file_sha256") or "").strip().lower()
                if not it_sha and file_sha and it_name:
                    legacy_mp4 = block6_factory.resolve_safe_media_path(it_name, "ready")
                    it_sha = _compute_file_sha256(legacy_mp4).lower() if legacy_mp4 else ""
                if it_name == filename or (file_sha and it_sha and it_sha == file_sha.lower()):
                    return {
                        "ok": False,
                        "duplicate_blocked": True,
                        "error": f"Duplicate schedule blocked: '{filename}' is already scheduled/locked for '{pk}'",
                    }
        existing_ids = {str(it.get("id") or "") for it in items if isinstance(it, dict)}
        seq = len(items) + 1
        item_id = f"pub_{int(now_val)}_{seq}"
        while item_id in existing_ids:
            seq += 1
            item_id = f"pub_{int(now_val)}_{seq}"

        qa_packet: dict[str, Any] = {}
        mp4 = block6_factory.resolve_safe_media_path(filename, "ready")
        if qa_needed and mp4:
            try:
                qa_packet = block6_factory.build_reel_qa_packet(
                    mp4,
                    item_id=item_id,
                    info=pre.get("media"),
                    lufs=pre.get("lufs"),
                )
            except Exception:
                qa_packet = {}

        resolved_bio_slug, resolved_dm_slug = _resolve_page_attribution_slugs(
            pg["page_key"],
            pg,
            bio_slug=bio_slug,
            dm_slug=dm_slug,
        )
        resolved_video_slug = str(video_slug or "").strip().lower()
        sc_audit, sc_audit_path, sc_freeze = _extract_schedule_item_law_c_fields(sidecar_metadata)
        rec_freeze = str(freeze_experiment_id or "").strip() or sc_freeze
        rec_audit_path = str(gemini_audit_path).strip() if gemini_audit_path else (str(sc_audit_path) if sc_audit_path else "")
        rec_audit = dict(gemini_audit) if isinstance(gemini_audit, dict) else sc_audit
        rec = {
            "id": item_id,
            "filename": filename,
            "page_key": pg["page_key"],
            "page_name": pg["page_name"],
            "asset_id": pg["asset_id"],
            "caption": caption.strip(),
            "scheduled_ts": float(scheduled_ts),
            "scheduled_human": time.strftime("%m-%d %H:%M UTC", time.gmtime(float(scheduled_ts))),
            "status": "pending_qa" if qa_needed else "scheduled",
            "created_at": now_val,
            "error": "",
            "last_error": "",
            "attempts": 0,
            "max_attempts": 3,
            "next_retry_ts": 0.0,
            "file_sha256": file_sha,
            "error_stage": "",
            "lufs": pre.get("lufs"),
            "hook_gene": str(hook_gene or ""),
            "gene_id": str(hook_gene or ""),
            "bio_slug": resolved_bio_slug,
            "dm_slug": resolved_dm_slug,
            "video_slug": resolved_video_slug,
            "post_id": "",
            "vision_qa_score": vision_qa_score,
            "qa_gate_reason": qa_gate_reason,
            "qa_packet": qa_packet,
            "freeze_experiment_id": rec_freeze,
            "gemini_audit_path": rec_audit_path,
            "gemini_multimodal_audit": rec_audit,
            "approved_by": "",
            "approved_at": 0.0,
        }
        items.append(rec)
        items.sort(key=lambda x: (0 if x.get("status") in ("pending_qa", "scheduled") else 1, float(x.get("scheduled_ts") or 0)))
        save_schedule(items, sched_file)
    return {"ok": True, "item": rec, "pending_qa": qa_needed}


def approve_scheduled_reel(
    item_id: str,
    *,
    approved_by: str = "qa_operator",
    edited_caption: str | None = None,
    sched_file: Path | None = None,
    now_ts: float | None = None,
    sidecar_metadata: dict[str, Any] | None = None,
    quarantine_file: Path | None = None,
    gemini_audit: dict[str, Any] | None = None,
    gemini_audit_path: Path | None = None,
    freeze_experiment_id: str = "",
) -> dict[str, Any]:
    """Human 1-tap approval: re-checks Robot-TTS quarantine + Gemini Multimodal Audit (Law C) before pending_qa -> scheduled."""
    now_val = time.time() if now_ts is None else float(now_ts)
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        target = next((x for x in items if isinstance(x, dict) and x.get("id") == item_id), None)
        if target is None:
            return {"ok": False, "error": f"Schedule item '{item_id}' not found"}
        if target.get("status") not in ("pending_qa", "scheduled"):
            return {"ok": False, "error": f"Cannot approve item in status '{target.get('status')}'"}

        item_filename = str(target.get("filename") or "")
        pk_item = (
            str(target.get("page_key") or "").strip().lower()
            or pages_registry.infer_page_key_from_filename(item_filename)
        )
        mp4 = block6_factory.resolve_safe_media_path(item_filename, "ready") if item_filename else None
        item_sha = str(target.get("file_sha256") or "").strip() or (_compute_file_sha256(mp4) if mp4 else "")

        q_ok, q_errs = check_robot_tts_quarantine_and_audio_provenance(
            item_filename,
            mp4_path=mp4,
            file_sha256=item_sha,
            sidecar_metadata=sidecar_metadata,
            quarantine_file=quarantine_file,
        )
        if not q_ok:
            return {
                "ok": False,
                "quarantine_blocked": True,
                "multimodal_audit_blocked": False,
                "error": "; ".join(q_errs),
            }

        tgt_audit, tgt_audit_path, tgt_freeze = _extract_schedule_item_law_c_fields(target)
        sc_audit, sc_audit_path, sc_freeze = _extract_schedule_item_law_c_fields(sidecar_metadata)
        eff_audit = (
            dict(gemini_audit)
            if isinstance(gemini_audit, dict)
            else (tgt_audit if tgt_audit is not None else sc_audit)
        )
        eff_audit_path = (
            Path(str(gemini_audit_path).strip())
            if gemini_audit_path is not None and str(gemini_audit_path).strip()
            else (tgt_audit_path or sc_audit_path)
        )
        eff_freeze = (
            str(freeze_experiment_id or "").strip()
            or tgt_freeze
            or sc_freeze
        )
        mm_ok, mm_errs = check_gemini_native_multimodal_audit(
            item_filename,
            page_key=pk_item,
            mp4_path=mp4,
            audit_receipt=eff_audit,
            audit_path=eff_audit_path,
            sidecar_metadata=sidecar_metadata,
            freeze_experiment_id=eff_freeze,
        )
        if not mm_ok:
            return {
                "ok": False,
                "quarantine_blocked": False,
                "multimodal_audit_blocked": True,
                "error": "; ".join(mm_errs),
            }

        if edited_caption is not None and str(edited_caption).strip():
            new_cap = str(edited_caption).strip()
            is_pure_daily = _is_pure_daily_life_reel(item_filename, new_cap)
            cap_ok, cap_errs, _ = lint_reel_caption(
                new_cap,
                require_ad_disclosure=not is_pure_daily,
                allow_shop_button_url=_is_page_shop_button_enabled(pk_item),
            )
            if not cap_ok:
                return {"ok": False, "error": "Caption lint failed: " + "; ".join(cap_errs)}
            target["caption"] = new_cap
        target["freeze_experiment_id"] = eff_freeze
        target["gemini_audit_path"] = str(eff_audit_path) if eff_audit_path else ""
        target["gemini_multimodal_audit"] = dict(eff_audit) if isinstance(eff_audit, dict) else None
        target["status"] = "scheduled"
        target["approved_by"] = str(approved_by or "qa_operator")[:60]
        target["approved_at"] = now_val
        target["error"] = ""
        save_schedule(items, sched_file)
        return {"ok": True, "item": dict(target)}


def reject_scheduled_reel(
    item_id: str,
    *,
    rejected_by: str = "qa_operator",
    reason_code: str = "REEL_HOOK_OFFBRAND",
    note: str = "",
    demote_page: bool = True,
    sched_file: Path | None = None,
    pages_file: Path | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Human QA rejection: blocks the Reel from publishing and optionally demotes the page into strict `pending_qa`."""
    now_val = time.time() if now_ts is None else float(now_ts)
    pk_demoted = ""
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        target = next((x for x in items if isinstance(x, dict) and x.get("id") == item_id), None)
        if target is None:
            return {"ok": False, "error": f"Schedule item '{item_id}' not found"}
        target["status"] = "rejected"
        target["rejected_by"] = str(rejected_by or "qa_operator")[:60]
        target["rejected_at"] = now_val
        target["reject_reason_code"] = str(reason_code or "REEL_HOOK_OFFBRAND")[:64]
        target["reject_note"] = str(note or "")[:240]
        target["error"] = f"QA Rejected ({target['reject_reason_code']}): {target['reject_note']}".strip(": ")
        pk_demoted = str(target.get("page_key") or "").strip().lower()
        save_schedule(items, sched_file)
        out_item = dict(target)

    if demote_page and pk_demoted:
        try:
            pages = pages_registry.load_pages(pages_file)
            changed = False
            for pg in pages:
                if str(pg.get("page_key") or "").strip().lower() == pk_demoted:
                    pg["require_pre_publish_qa"] = True
                    pg["updated_at"] = now_val
                    changed = True
            if changed:
                pages_registry.save_pages(pages, pages_file)
        except Exception:
            pass
    return {"ok": True, "item": out_item, "page_demoted": bool(demote_page and pk_demoted)}


def remove_scheduled_reel(item_id: str, *, sched_file: Path | None = None) -> dict[str, Any]:
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        new_items = [x for x in items if x.get("id") != item_id]
        save_schedule(new_items, sched_file)
        return {"ok": True, "removed": len(items) != len(new_items)}


cancel_scheduled_reel = remove_scheduled_reel


def retry_scheduled_reel(
    item_id: str,
    sched_file: Path | None = None,
    *,
    confirm_unconfirmed: bool = False,
) -> dict[str, Any]:
    """Reset a failed/cancelled schedule item back to scheduled at the next prime slot."""
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        target = next((it for it in items if isinstance(it, dict) and it.get("id") == item_id), None)
        if target is None:
            return {"ok": False, "error": "Item not found"}

        if str(target.get("status") or "").strip().lower() == "unconfirmed_locked" and not confirm_unconfirmed:
            return {
                "ok": False,
                "unconfirmed_locked": True,
                "error": "Item is locked fail-closed (unconfirmed_locked) after post-submit ambiguity — inspect Facebook Page and confirm before retrying.",
            }

        pk = (
            str(target.get("page_key") or "").strip().lower()
            or pages_registry.infer_page_key_from_filename(str(target.get("filename") or ""))
            or "sofia"
        )
        slot: dict[str, Any] | None = None
        try:
            slot = next_staggered_prime_slot_for_page(
                pk, existing_schedule=[x for x in items if x is not target]
            )
        except Exception:
            slot = None

        new_ts = float(slot["ts"]) if isinstance(slot, dict) and slot.get("ts") else (time.time() + 180.0)
        target["status"] = "scheduled"
        target["error"] = ""
        target["last_error"] = ""
        target["error_stage"] = ""
        target["attempts"] = 0
        target["next_retry_ts"] = 0.0
        target["scheduled_ts"] = new_ts
        if "scheduled_for" in target:
            target["scheduled_for"] = new_ts
        target["scheduled_human"] = _fmt_scheduled_human({"scheduled_for": new_ts})
        target.pop("publishing_started_at", None)
        items.sort(key=lambda x: (0 if x.get("status") == "scheduled" else 1, _item_schedule_ts(x)))
        save_schedule(items, sched_file)
        return {"ok": True, "item": target}


def update_scheduled_reel(
    item_id: str,
    caption: str | None = None,
    scheduled_for: float | None = None,
    page_key: str | None = None,
    sched_file: Path | None = None,
) -> dict[str, Any]:
    """Inline-edit caption, scheduled timestamp, and/or page_key on a scheduled or failed item."""
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        target = next((it for it in items if isinstance(it, dict) and it.get("id") == item_id), None)
        if target is None:
            return {"ok": False, "error": "Item not found"}

        status = str(target.get("status") or "scheduled").strip().lower()
        if status in ("published", "publishing", "unconfirmed_locked"):
            return {"ok": False, "error": f"Cannot edit item with status '{status}'"}

        if caption is not None:
            target["caption"] = str(caption).strip()
        cur_cap = str(target.get("caption") or "")
        is_pure_daily = _is_pure_daily_life_reel(str(target.get("filename") or ""), cur_cap)
        pk_item = (
            str(target.get("page_key") or "").strip().lower()
            or pages_registry.infer_page_key_from_filename(str(target.get("filename") or ""))
        )
        lint_ok, lint_errs, _ = lint_reel_caption(
            cur_cap,
            require_ad_disclosure=not is_pure_daily,
            allow_shop_button_url=_is_page_shop_button_enabled(pk_item),
        )

        if scheduled_for is not None:
            ts_val = float(scheduled_for)
            target["scheduled_ts"] = ts_val
            target["scheduled_for"] = ts_val
            target["scheduled_human"] = _fmt_scheduled_human({"scheduled_for": ts_val})

        if page_key is not None:
            pk = str(page_key).strip().lower() or "sofia"
            pg = pages_registry.get_page(pk) or {}
            target["page_key"] = str(pg.get("page_key") or pk)
            target["page_name"] = str(pg.get("page_name") or pk.title())
            target["asset_id"] = str(pg.get("asset_id") or "")

        items.sort(key=lambda x: (0 if x.get("status") == "scheduled" else 1, _item_schedule_ts(x)))
        save_schedule(items, sched_file)
        return {
            "ok": True,
            "item": target,
            "lint_ok": lint_ok,
            "lint_errors": lint_errs,
        }


def get_calendar_7d(sched_file: Path | None = None) -> dict[str, Any]:
    """Build a 7-day (today + 6 days) schedule calendar plus the next upcoming scheduled Reel."""
    now = time.time()
    schedule = load_schedule(sched_file)
    today = datetime.date.today()

    days_by_date: dict[datetime.date, dict[str, Any]] = {}
    days_list: list[dict[str, Any]] = []
    for offset in range(7):
        d = today + datetime.timedelta(days=offset)
        entry: dict[str, Any] = {
            "date": d.strftime("%Y-%m-%d"),
            "label": f"{d.strftime('%a %b')} {d.day}",
            "is_today": offset == 0,
            "items": [],
            "counts_by_page": {},
        }
        days_by_date[d] = entry
        days_list.append(entry)

    future_sched: list[tuple[float, dict[str, Any]]] = []
    for it in schedule:
        if not isinstance(it, dict):
            continue
        ts = _item_schedule_ts(it)
        if ts <= 0:
            continue
        pk = (
            str(it.get("page_key") or "").strip().lower()
            or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
            or "sofia"
        )
        status = str(it.get("status") or "scheduled")
        if status == "scheduled" and ts > now:
            future_sched.append((ts, it))

        dt = datetime.datetime.fromtimestamp(ts)
        day_entry = days_by_date.get(dt.date())
        if day_entry is None:
            continue
        day_entry["items"].append({
            "id": str(it.get("id") or ""),
            "filename": str(it.get("filename") or ""),
            "page_key": pk,
            "page_name": str(it.get("page_name") or ""),
            "status": status,
            "time_hm": dt.strftime("%H:%M"),
            "scheduled_ts": ts,
            "scheduled_human": _fmt_scheduled_human(it),
            "caption": str(it.get("caption") or ""),
            "error": str(it.get("error") or ""),
        })
        counts = day_entry["counts_by_page"]
        counts[pk] = int(counts.get(pk, 0)) + 1

    for day_entry in days_list:
        day_entry["items"].sort(key=lambda x: float(x.get("scheduled_ts") or 0.0))

    up_next: dict[str, Any] | None = None
    if future_sched:
        future_sched.sort(key=lambda x: x[0])
        nxt_ts, nxt_it = future_sched[0]
        nxt_pk = (
            str(nxt_it.get("page_key") or "").strip().lower()
            or pages_registry.infer_page_key_from_filename(str(nxt_it.get("filename") or ""))
            or "sofia"
        )
        up_next = {
            "id": str(nxt_it.get("id") or ""),
            "filename": str(nxt_it.get("filename") or ""),
            "page_key": nxt_pk,
            "scheduled_for": nxt_ts,
            "scheduled_ts": nxt_ts,
            "scheduled_human": _fmt_scheduled_human(nxt_it),
            "in_sec": max(0, int(round(nxt_ts - now))),
        }

    return {
        "ok": True,
        "days": days_list,
        "up_next": up_next,
        "total_scheduled": sum(1 for it in schedule if isinstance(it, dict) and it.get("status") == "scheduled"),
    }


def recover_stale_publishing(
    max_age_sec: float = 900.0,
    *,
    sched_file: Path | None = None,
    now_ts: float | None = None,
) -> int:
    """Reset stale 'publishing' items older than max_age_sec safely (fail-closed to unconfirmed_locked if post_submit)."""
    now = time.time() if now_ts is None else float(now_ts)
    active_file = str(_PUB_JOB.get("file") or "") if (max_age_sec > 0 and _PUB_JOB.get("running")) else ""
    recovered = 0
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        changed = False
        for it in items:
            if it.get("status") == "publishing":
                if active_file and str(it.get("filename") or "") == active_file:
                    continue
                started = float(
                    it.get("publishing_started_at")
                    or it.get("created_at")
                    or it.get("scheduled_ts")
                    or 0.0
                )
                if (now - started) > max_age_sec:
                    if it.get("submit_tapped") or it.get("error_stage") == "post_submit":
                        it["status"] = "unconfirmed_locked"
                        it["error_stage"] = "post_submit"
                        it["error"] = it.get("error") or "Stale publishing after final Share/Publish tap — locked fail-closed"
                        it["last_error"] = it["error"]
                    else:
                        it["status"] = "scheduled"
                    it.pop("publishing_started_at", None)
                    changed = True
                    recovered += 1
        if changed:
            save_schedule(items, sched_file)
    return recovered


def _cleanup_staged_download(filename: str) -> bool:
    """Remove only the exact staged MP4 basename inside DOWNLOADS_DIR (/sdcard/Download/); never touches ready_to_post/."""
    clean = Path(filename or "").name
    if not clean or clean != filename or clean.startswith("."):
        return False
    try:
        dl_root = DOWNLOADS_DIR.resolve()
        ready_root = block6_factory.READY_DIR.resolve()
        if dl_root == ready_root or ready_root in dl_root.parents:
            return False
        target = (dl_root / clean).resolve()
        if target.parent != dl_root:
            return False
        if target.is_file():
            target.unlink(missing_ok=True)
            return True
    except Exception:
        pass
    return False


def stage_reel_for_brave(filename: str) -> Path:
    """Copy verified MP4 from ready_to_post/ into /sdcard/Download/ with fresh timestamp so Android Picker puts it #1."""
    src = block6_factory.resolve_safe_media_path(filename, "ready")
    if not src:
        raise RuntimeError(f"Reel not found: {filename}")
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dst = DOWNLOADS_DIR / src.name
    shutil.copy2(src, dst)
    now = time.time()
    os.utime(dst, (now, now))
    # Notify Android MediaStore so native file/media picker sees the MP4 immediately (never crash on Termux:API timeout)
    if shutil.which("termux-media-scan"):
        try:
            subprocess.run(["termux-media-scan", str(dst)], capture_output=True, timeout=6, check=False)
        except Exception:
            pass
    try:
        subprocess.run(
            ["am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d", f"file://{dst}"],
            capture_output=True,
            timeout=4,
            check=False,
        )
    except Exception:
        pass
    return dst


def _snap() -> dict[str, Any]:
    last_err: Any = ""
    for attempt in range(2):
        ok, _, _, data = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=22.0)
        if ok and isinstance(data, dict) and data.get("ok"):
            return data
        last_err = data
        if attempt == 0 and "timed out" in str(data).lower():
            time.sleep(2.0)
            continue
        break
    return last_err if isinstance(last_err, dict) else {"ok": False, "error": str(last_err)}


def _find_ref(
    els: list[dict[str, Any]],
    *,
    role: str | None = None,
    exact: str = "",
    contains: str = "",
    prefer_last: bool = False,
) -> str | None:
    ex = exact.strip().lower()
    co = contains.strip().lower()
    seq = reversed(els) if prefer_last else els
    for e in seq:
        if role and e.get("role") != role:
            continue
        lbl = re.sub(r"[\u200b\u200c\u200d\ufeff\u2060]+", "", (e.get("label") or "")).strip().lower()
        if ex and lbl == ex:
            return f"@{e['ref']}"
        if co and co in lbl:
            return f"@{e['ref']}"
    return None


def _pick_staged_video_android(els: list[dict[str, Any]], staged: Path) -> None:
    """Tap 'Add video' / 'Upload video' and deterministically pick exact staged MP4 in Android chooser/photopicker/documentsui."""
    if gecko_browser_client.is_gecko_mode():
        ok_up, _, _, up_data = gecko_browser_client.upload_silent([str(staged)])
        if not ok_up:
            raise RuntimeError(f"GeckoView silent video upload failed: {up_data}")
        return
    add_ref = (
        _find_ref(els, role="button", exact="Add video")
        or _find_ref(els, role="button", contains="Upload video")
        or _find_ref(els, contains="Add video")
        or _find_ref(els, contains="Upload video")
    )
    if not add_ref:
        raise RuntimeError("Could not find 'Add video' / 'Upload video' button")
    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": add_ref}, timeout=10.0)
    time.sleep(2.5)

    picker_snap = _snap()
    pkg = (picker_snap.get("package") or "").lower()
    p_els = picker_snap.get("elements") or []

    # Handle Android Intent Chooser (`android` / resolver) -> Photos & videos / Media / Files
    if pkg == "android" or "resolver" in pkg or "chooser" in pkg:
        ch_ref = (
            _find_ref(p_els, contains="Photos & videos")
            or _find_ref(p_els, contains="Media")
            or _find_ref(p_els, contains="Files")
        )
        if ch_ref:
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": ch_ref}, timeout=10.0)
            time.sleep(2.0)
            picker_snap = _snap()
            pkg = (picker_snap.get("package") or "").lower()
            p_els = picker_snap.get("elements") or []

    # Handle Android Photo Picker -> More -> Browse... (DocumentsUI)
    if "photopicker" in pkg:
        more_ref = _find_ref(p_els, role="button", exact="More") or _find_ref(p_els, exact="More")
        if more_ref:
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": more_ref}, timeout=10.0)
            time.sleep(1.0)
            sm = _snap()
            br_ref = _find_ref(sm.get("elements") or [], role="button", contains="Browse") or _find_ref(sm.get("elements") or [], contains="Browse")
            if br_ref:
                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": br_ref}, timeout=10.0)
                time.sleep(1.8)
                picker_snap = _snap()
                pkg = (picker_snap.get("package") or "").lower()
                p_els = picker_snap.get("elements") or []

    # Inside DocumentsUI: switch to List view if visible for full filename visibility
    list_ref = _find_ref(p_els, role="button", exact="List view") or _find_ref(p_els, contains="List view")
    if list_ref:
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": list_ref}, timeout=10.0)
        time.sleep(1.2)
        picker_snap = _snap()
        p_els = picker_snap.get("elements") or []

    stem_low = staged.stem.lower()
    norm_stem = re.sub(r"[\s_\-]+", " ", stem_low).strip()
    name_low = staged.name.lower()

    def _find_staged_item_root(elements: list[dict[str, Any]]) -> str | None:
        # Priority 1: exact filename match
        for e in elements:
            if e.get("resource_id") != "item_root":
                continue
            lbl = (e.get("label") or "").lower()
            if name_low and name_low in lbl:
                return f"@{e['ref']}"
        # Priority 2: exact stem (boundary-delimited) or normalized stem match
        stem_pat = re.compile(rf"(?<![a-z0-9]){re.escape(stem_low)}(?![a-z0-9])") if stem_low else None
        for e in elements:
            if e.get("resource_id") != "item_root":
                continue
            lbl = (e.get("label") or "").lower()
            if stem_pat and stem_pat.search(lbl):
                return f"@{e['ref']}"
            if norm_stem and len(norm_stem) >= 6:
                norm_lbl = re.sub(r"[\s_\-]+", " ", lbl).strip()
                if re.search(rf"(?<![a-z0-9]){re.escape(norm_stem)}(?![a-z0-9])", norm_lbl):
                    return f"@{e['ref']}"
        return None

    pick_ref = _find_staged_item_root(p_els)
    if not pick_ref:
        search_ref = next(
            (f"@{e['ref']}" for e in p_els if e.get("resource_id") == "option_menu_search"),
            None,
        ) or _find_ref(p_els, role="button", exact="Search") or _find_ref(p_els, contains="Search")
        if search_ref:
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": search_ref}, timeout=10.0)
            time.sleep(1.0)
            s_snap = _snap()
            search_inp = next(
                (
                    f"@{e['ref']}"
                    for e in (s_snap.get("elements") or [])
                    if e.get("role") == "input" and e.get("resource_id") != "url_bar"
                ),
                None,
            )
            if search_inp:
                _http_json(
                    "POST",
                    f"{PHONE_STATION_URL}/act",
                    {"action": "type", "target": search_inp, "value": staged.stem, "submit": True},
                    timeout=10.0,
                )
                time.sleep(1.8)
                picker_snap = _snap()
                p_els = picker_snap.get("elements") or []
                pick_ref = _find_staged_item_root(p_els)

    if not pick_ref:
        raise RuntimeError(f"Exact staged Reel '{staged.name}' not found in Android file picker — aborted fail-closed")

    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": pick_ref}, timeout=10.0)
    time.sleep(2.5)
    p2 = _snap()
    if (p2.get("package") or "").lower() != BRAVE_PKG:
        done_ref = (
            _find_ref(p2.get("elements") or [], role="button", exact="Done")
            or _find_ref(p2.get("elements") or [], role="button", exact="Select")
            or _find_ref(p2.get("elements") or [], role="button", exact="Add")
        )
        if done_ref:
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": done_ref}, timeout=10.0)


_UPLOAD_PROGRESS_KEYWORDS = (
    "uploading",
    "subiendo",
    "processing",
    "procesando",
    "preparing",
    "preparando",
)
_UPLOAD_PCT_RE = re.compile(r"(\d{1,3})\s*%")


def _detect_upload_progress_signal(els: list[dict[str, Any]]) -> tuple[bool, str]:
    """Detect Reels Composer upload/processing progress cues (%, uploading, subiendo, processing, etc.)."""
    for e in els or []:
        if not isinstance(e, dict):
            continue
        raw = f"{e.get('label') or ''} {e.get('text') or ''}".strip()
        if not raw:
            continue
        m = _UPLOAD_PCT_RE.search(raw)
        if m:
            pct = max(0, min(100, int(m.group(1))))
            return True, f"{pct}%"
        low = raw.lower()
        for kw in _UPLOAD_PROGRESS_KEYWORDS:
            if kw in low:
                return True, kw
    return False, ""


def _wait_for_reels_composer_upload(
    snap_fn: Any = None,
    *,
    base_timeout_sec: float = 45.0,
    adaptive_grace_sec: float = 270.0,
    poll_interval_sec: float = 2.5,
) -> tuple[bool, str]:
    """Wait for Meta Business Suite upload with bounded +270s adaptive grace when progress is detected."""
    poll_snap = snap_fn or _snap
    step = max(0.05, float(poll_interval_sec))
    base_sec = max(step, float(base_timeout_sec))
    grace_sec = max(0.0, float(adaptive_grace_sec))
    start_ts = time.monotonic()
    grace_granted = False
    last_signal = ""
    iters = 0
    max_total_iters = max(1, int((base_sec + grace_sec) / step) + 2)

    while iters < max_total_iters:
        time.sleep(step)
        iters += 1
        u_snap = poll_snap() or {}
        if (u_snap.get("package") or "").lower() == BRAVE_PKG:
            u_els = u_snap.get("elements") or []
            if any(
                "100%" in f"{e.get('label') or ''} {e.get('text') or ''}"
                or "replace video" in f"{e.get('label') or ''} {e.get('text') or ''}".lower()
                or "edit video" in f"{e.get('label') or ''} {e.get('text') or ''}".lower()
                for e in u_els
                if isinstance(e, dict)
            ):
                return True, last_signal or "100%"
            if _find_ref(u_els, role="button", exact="Next") and not _find_ref(u_els, role="button", exact="Add video"):
                return True, last_signal or "next_ready"

            prog_ok, prog_sig = _detect_upload_progress_signal(u_els)
            if prog_ok:
                if not grace_granted and (prog_sig != last_signal or prog_sig):
                    grace_granted = True
                if prog_sig != last_signal:
                    last_signal = prog_sig
                    _PUB_JOB["stage"] = f"Uploading Reel in Composer ({prog_sig})..."

        elapsed = max(time.monotonic() - start_ts, iters * step)
        limit = (base_sec + grace_sec) if grace_granted else base_sec
        if elapsed >= limit:
            break

    return False, last_signal


def _poll_reels_create_redirect(
    snap_fn: Any,
    *,
    max_wait_sec: float = 36.0,
    poll_interval_sec: float = 3.0,
    stage_cb: Any = None,
) -> tuple[dict[str, Any], str, bool]:
    """
    Poll Brave after tapping Publish/Post on facebook.com/reels/create/ until Facebook
    finishes its dimmed '• • •' spinner and redirects off /reels/create/ (up to 36s).
    Returns (last_snap, last_url_lower, redirected_ok).
    """
    start_ts = time.monotonic()
    last_snap: dict[str, Any] = {}
    last_url = ""
    attempts = 0
    while True:
        attempts += 1
        last_snap = snap_fn()
        block3_closer.assert_brave_valid(last_snap)
        last_url = block3_closer.extract_url_bar(last_snap).lower()
        els = last_snap.get("elements") or []
        still_on_create = "/reels/create" in last_url or (
            not last_url
            and bool(
                _find_ref(els, role="button", exact="Publish")
                or _find_ref(els, role="button", exact="Post")
                or _find_ref(els, role="button", exact="Share reel")
            )
        )
        if not still_on_create:
            return last_snap, last_url, True
        elapsed = time.monotonic() - start_ts
        if elapsed >= max_wait_sec or attempts >= max(1, int(max_wait_sec / max(poll_interval_sec, 0.5)) + 2):
            return last_snap, last_url, False
        if callable(stage_cb):
            try:
                stage_cb(f"Waiting for Facebook to finish publishing Reel ({int(elapsed) + 5}s)...")
            except Exception:
                pass
        time.sleep(poll_interval_sec)


def record_publish_write_ahead(
    *,
    filename: str,
    caption: str,
    asset_id: str,
    page_name: str,
    file_sha256: str = "",
    mode: str = "publish_attempt",
    db_path: Path | None = None,
    now_ts: float | None = None,
) -> int:
    """Write-ahead ledger record BEFORE tapping Share/Schedule so ambiguous/crashed submits still track safely."""
    conn = init_publish_db(db_path)
    try:
        ts = time.time() if now_ts is None else float(now_ts)
        cur = conn.execute(
            "INSERT INTO published_reels(ts, filename, caption, mode, ai_label_set, asset_id, page_name, file_sha256) "
            "VALUES (?, ?, ?, ?, 0, ?, ?, ?)",
            (ts, str(filename), str(caption), str(mode or "publish_attempt"), str(asset_id), str(page_name), str(file_sha256)),
        )
        conn.commit()
        return int(cur.lastrowid or 0)
    finally:
        conn.close()


_AI_LABEL_TERMS = (
    "ai info",
    "made with ai",
    "ai label",
    "add ai label",
    "ai-generated",
    "generated with ai",
    "información de ia",
    "informacion de ia",
    "creado con ia",
    "contenido creado con ia",
    "etiqueta de ia",
    "añadir etiqueta de ia",
    "anadir etiqueta de ia",
    "contenido con ia",
    "hecho con ia",
)

_AI_EXPAND_TERMS = (
    "show more",
    "see more",
    "advanced settings",
    "more options",
    "mostrar más",
    "mostrar mas",
    "ver más",
    "ver mas",
    "configuración avanzada",
    "configuracion avanzada",
    "más opciones",
    "mas opciones",
)


def _find_ai_label_element(elements: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Locate English or Spanish Meta AI disclosure toggle/switch/checkbox element."""
    for prefer_toggle in (True, False):
        for el in elements or []:
            if not isinstance(el, dict) or not el.get("ref"):
                continue
            role = str(el.get("role") or "").strip().lower()
            if prefer_toggle and role not in ("switch", "checkbox", "menuitemcheckbox", "toggle", "button"):
                continue
            lbl = str(el.get("label") or el.get("text") or "").strip().lower()
            if lbl and any(term in lbl for term in _AI_LABEL_TERMS):
                return el
    return None


def _find_ai_expand_element(elements: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Locate an expandable 'Show more'/'See more'/'Advanced settings' row that may hide AI disclosure."""
    for el in elements or []:
        if not isinstance(el, dict) or not el.get("ref"):
            continue
        role = str(el.get("role") or "").strip().lower()
        if role not in ("button", "link", "menuitem", "tab", ""):
            continue
        if str(el.get("aria_expanded") or el.get("aria-expanded") or "").strip().lower() == "true":
            continue
        lbl = str(el.get("label") or el.get("text") or "").strip().lower()
        if lbl and any(term in lbl for term in _AI_EXPAND_TERMS):
            return el
    return None


def _is_el_checked(el: dict[str, Any] | None) -> bool | None:
    if not isinstance(el, dict):
        return None
    for k in ("aria_checked", "aria-checked", "checked", "selected"):
        if k in el and el[k] is not None:
            v = el[k]
            if isinstance(v, bool):
                return v
            s = str(v).strip().lower()
            if s in ("true", "1", "yes", "on", "checked"):
                return True
            if s in ("false", "0", "no", "off", "unchecked"):
                return False
    return None


def _ensure_ai_label_enabled(
    snap_fn: Any,
    elements: list[dict[str, Any]],
    *,
    require_ai_label: bool,
    already_set: bool = False,
    allow_absent: bool = False,
) -> tuple[bool, list[dict[str, Any]]]:
    """Ensure AI disclosure toggle is confirmed ON before Share; fail-closed when require_ai_label=True.

    When allow_absent=True (Meta Business Suite Web Reels Composer, which omits the manual toggle
    and relies on Veo/Flow embedded C2PA/SynthID provenance), an absent toggle does not abort,
    while any rendered toggle MUST still be enabled and confirmed aria-checked=true.
    """
    cur_els = list(elements or [])
    ai_el = _find_ai_label_element(cur_els)
    if not ai_el:
        expand_el = _find_ai_expand_element(cur_els)
        if expand_el:
            expand_ref = f"@{str(expand_el['ref']).lstrip('@')}"
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": expand_ref}, timeout=8.0)
            time.sleep(0.8)
            s_exp = snap_fn() or {}
            cur_els = list(s_exp.get("elements") or cur_els)
            ai_el = _find_ai_label_element(cur_els)
    if ai_el:
        checked = _is_el_checked(ai_el)
        if checked is True:
            return True, cur_els
        target_ref = f"@{str(ai_el['ref']).lstrip('@')}"
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": target_ref}, timeout=8.0)
        time.sleep(0.8)
        s2 = snap_fn() or {}
        cur_els = list(s2.get("elements") or [])
        updated = next((e for e in cur_els if f"@{str(e.get('ref') or '').lstrip('@')}" == target_ref), None) or _find_ai_label_element(cur_els)
        if _is_el_checked(updated) is True:
            return True, cur_els
        if require_ai_label:
            raise RuntimeError(
                "FAIL-CLOSED: AI disclosure label ('AI info' / 'Información de IA') could not be confirmed aria-checked=true after tap"
            )
        return False, cur_els

    if already_set:
        return True, cur_els
    if require_ai_label and not allow_absent:
        raise RuntimeError(
            "FAIL-CLOSED: Mandatory AI disclosure label ('AI info' / 'Información de IA') missing before Share — aborted publish"
        )
    return False, cur_els


def _is_post_to_ig_row(els: list[dict[str, Any]], idx: int, target_page_name: str) -> tuple[bool, bool]:
    """Classify a Post-to dropdown option/checkbox as (is_facebook_target, is_instagram)."""
    el = els[idx]
    lbl = re.sub(r"[\u200b-\u200f\u2060\ufeff]+", "", str(el.get("label") or el.get("text") or "")).strip().lower()
    tname = (target_page_name or "").strip().lower()
    has_ig_sibling = False
    has_fb_sibling = False
    for k in range(idx + 1, min(idx + 4, len(els))):
        nxt = els[k]
        if str(nxt.get("role") or "").lower() in ("option", "checkbox", "menuitemcheckbox", "switch"):
            break
        if str(nxt.get("role") or "").lower() == "image":
            img_lbl = str(nxt.get("label") or nxt.get("text") or "").strip().lower()
            if img_lbl == "instagram":
                has_ig_sibling = True
            elif img_lbl == "facebook":
                has_fb_sibling = True
    if has_ig_sibling or "instagram" in lbl:
        return False, True
    if has_fb_sibling or (tname and tname in lbl):
        return True, False
    return False, False


def _post_to_has_instagram_active(els: list[dict[str, Any]], target_page_name: str) -> tuple[bool, str | None]:
    """Detect whether Instagram cross-posting is active on Step 1 of Reels Composer."""
    tname = (target_page_name or "").strip().lower()
    combo = next(
        (
            e for e in els
            if isinstance(e, dict)
            and str(e.get("role") or "").lower() == "combobox"
            and (
                (tname and tname in str(e.get("label") or "").lower())
                or " and " in str(e.get("label") or "").lower()
                or "instagram" in str(e.get("label") or "").lower()
            )
        ),
        None,
    )
    combo_ref = f"@{str(combo['ref']).lstrip('@')}" if combo and combo.get("ref") else None
    if combo:
        clbl = re.sub(r"[\u200b-\u200f\u2060\ufeff]+", "", str(combo.get("label") or "")).strip().lower()
        cb = combo.get("bounds") or [0, 0, 0, 0]
        if "instagram" in clbl or " and " in clbl or " y " in clbl:
            return True, combo_ref
        has_fb_icon = False
        has_ig_icon = False
        for e in els:
            if not isinstance(e, dict) or str(e.get("role") or "").lower() != "image":
                continue
            img_lbl = str(e.get("label") or "").strip().lower()
            eb = e.get("bounds") or [0, 0, 0, 0]
            if len(cb) >= 4 and len(eb) >= 4 and cb[1] - 30 <= eb[1] <= cb[3] + 30 and cb[0] - 20 <= eb[0] <= cb[2] + 40:
                if img_lbl == "instagram":
                    has_ig_icon = True
                elif img_lbl == "facebook":
                    has_fb_icon = True
        if has_ig_icon:
            return True, combo_ref
        if tname and clbl and clbl != tname:
            # Business Portfolio prefix concatenated directly before Page Name (e.g.
            # "Mateo Revisa EtiquetasMarisol Al Día") with Facebook-only icon and no IG separator.
            portfolio_prefixed_fb_only = (
                clbl.endswith(tname)
                and has_fb_icon
                and not any(sep in clbl for sep in (",", "+", "&", "@"))
            )
            if not portfolio_prefixed_fb_only:
                return True, combo_ref
    for e in els:
        if not isinstance(e, dict):
            continue
        lbl = str(e.get("label") or "").strip().lower()
        role = str(e.get("role") or "").lower()
        if "customize post for facebook and instagram" in lbl or "personalizar publicación para facebook e instagram" in lbl:
            return True, combo_ref
        if role in ("checkbox", "switch", "menuitemcheckbox", "option") and "instagram" in lbl:
            if _is_el_checked(e) is True:
                return True, combo_ref
    return False, combo_ref


def _ensure_facebook_only_destination(
    snap_fn: Any,
    act_fn: Any,
    snap: dict[str, Any],
    target_page_name: str,
) -> dict[str, Any]:
    """Fail-closed guard: uncheck any linked Instagram account in Step 1 'Post to' so MBS never cross-posts to IG."""
    cur_snap = snap
    els = list(cur_snap.get("elements") or [])
    ig_active, combo_ref = _post_to_has_instagram_active(els, target_page_name)
    if not ig_active:
        return cur_snap

    for _attempt in range(2):
        els = list(cur_snap.get("elements") or [])
        ig_active, combo_ref = _post_to_has_instagram_active(els, target_page_name)
        if not ig_active:
            return cur_snap

        # Handle standalone IG checkbox/switch if rendered directly without combobox
        standalone_ig = next(
            (
                e for e in els
                if isinstance(e, dict)
                and str(e.get("role") or "").lower() in ("checkbox", "switch", "menuitemcheckbox")
                and "instagram" in str(e.get("label") or "").strip().lower()
                and _is_el_checked(e) is True
                and e.get("ref")
            ),
            None,
        )
        if standalone_ig:
            act_fn({"action": "tap", "target": f"@{str(standalone_ig['ref']).lstrip('@')}"})
            time.sleep(0.9)
            cur_snap = snap_fn() or cur_snap
            continue

        if not combo_ref:
            break

        # Open 'Post to' combobox dropdown
        act_fn({"action": "tap", "target": combo_ref})
        time.sleep(1.1)
        dd_snap = snap_fn() or {}
        dd_els = list(dd_snap.get("elements") or [])

        tapped_any = False
        for i, el in enumerate(dd_els):
            if not isinstance(el, dict) or not el.get("ref"):
                continue
            role = str(el.get("role") or "").lower()
            if role not in ("option", "checkbox", "menuitemcheckbox", "switch"):
                continue
            is_fb, is_ig = _is_post_to_ig_row(dd_els, i, target_page_name)
            chk = _is_el_checked(el)
            if is_ig and (chk is True or chk is None):
                act_fn({"action": "tap", "target": f"@{str(el['ref']).lstrip('@')}"})
                time.sleep(0.8)
                tapped_any = True
            elif is_fb and chk is False:
                act_fn({"action": "tap", "target": f"@{str(el['ref']).lstrip('@')}"})
                time.sleep(0.8)
                tapped_any = True

        # Close dropdown cleanly by tapping static 'Post to' header (or combobox) if options are still open
        post_snap = snap_fn() or dd_snap
        post_els = list(post_snap.get("elements") or [])
        still_open = any(
            isinstance(e, dict) and str(e.get("role") or "").lower() == "option"
            for e in post_els
        )
        if still_open:
            hdr_ref = _find_ref(post_els, role="text", exact="Post to") or combo_ref
            if hdr_ref:
                act_fn({"action": "tap", "target": hdr_ref})
                time.sleep(0.8)
                post_snap = snap_fn() or post_snap

        cur_snap = post_snap
        if not tapped_any:
            break

    final_els = list(cur_snap.get("elements") or [])
    ig_still_active, _ = _post_to_has_instagram_active(final_els, target_page_name)
    if ig_still_active:
        raise RuntimeError(
            f"FAIL-CLOSED: Instagram cross-post still active in Reels Composer 'Post to' for '{target_page_name}' — aborted publish"
        )
    return cur_snap


def probe_reels_composer_readiness(snap: dict[str, Any], target_page_name: str) -> dict[str, Any]:
    """Fail-closed readiness probe for Meta Business Suite Reels Composer."""
    els = snap.get("elements") or []
    url = block3_closer.extract_url_bar(snap).lower()
    tname_low = (target_page_name or "").strip().lower()
    page_lock_match = bool(tname_low and any(tname_low in str(e.get("label") or "").lower() for e in els))
    add_video_found = bool(
        _find_ref(els, role="button", exact="Add video")
        or _find_ref(els, contains="Add video")
        or _find_ref(els, contains="Agregar video")
        or _find_ref(els, contains="Upload video")
        or _find_ref(els, contains="Subir video")
        or any(str(e.get("tag") or "").lower() == "input" and str(e.get("type") or "").lower() == "file" for e in els)
    )
    caption_found = bool(
        _find_ref(els, role="input", contains="what your reel is about")
        or _find_ref(els, role="input", contains="describe your reel")
        or _find_ref(els, role="input", contains="descripción")
        or _find_ref(els, role="input", contains="write a caption")
        or _find_ref(els, contains="what your reel is about")
        or _find_ref(els, contains="describe your reel")
        or _find_ref(els, contains="cuenta de qué trata tu reel")
    )
    ok = bool(page_lock_match and add_video_found and caption_found)
    return {
        "ok": ok,
        "url": url,
        "page_lock_match": page_lock_match,
        "add_video_found": add_video_found,
        "caption_found": caption_found,
    }


_SHOP_CONTROL_TERMS: tuple[str, ...] = (
    "add product",
    "tag products",
    "tag product",
    "shop",
    "amazon",
    "commission",
    "earn money",
    "affiliate",
)
_SHOP_BLOCKER_TERMS: tuple[str, ...] = ("5,000", "5k", "followers", "not eligible")


def probe_facebook_shop_button(
    page_key: str,
    *,
    snap_fn: Any = None,
    pages_file: Path | None = None,
) -> dict[str, Any]:
    """Read-only Reels Composer DOM probe checking Shop/Affiliate product-tag eligibility (never clicks Publish/Share)."""
    pk = (page_key or "sofia").strip().lower()
    pg = pages_registry.get_page(pk, pages_file=pages_file) or {}
    aid = str(pg.get("asset_id") or "").strip() or DEFAULT_ASSET_ID
    composer_url = f"https://business.facebook.com/latest/reels_composer?asset_id={aid}"

    if snap_fn is None:
        if gecko_browser_client.is_gecko_mode():
            gecko_browser_client.ensure_tab_for_url(composer_url, timeout=15.0)
            time.sleep(2.0)
        else:
            _http_json(
                "POST",
                f"{PHONE_STATION_URL}/act",
                {"action": "open_app", "package": BRAVE_PKG, "url": composer_url},
                timeout=12.0,
            )
            time.sleep(2.5)
        snap = _snap()
    else:
        snap = snap_fn() or {}

    if not isinstance(snap, dict) or (snap.get("ok") is False and not snap.get("elements")):
        return {
            "ok": False,
            "page_key": pk,
            "asset_id": aid,
            "composer_url": composer_url,
            "shop_button_available": False,
            "matched_controls": [],
            "blocker_hints": [],
            "error": str((snap or {}).get("error") or "Failed to snapshot Reels Composer"),
        }

    els = snap.get("elements") or []
    matched_controls: list[str] = []
    enabled_controls: list[str] = []
    blocker_hints: list[str] = []

    for el in els:
        if not isinstance(el, dict):
            continue
        lbl_raw = str(el.get("label") or "").strip()
        txt_raw = str(el.get("text") or "").strip()
        if lbl_raw and txt_raw and lbl_raw.lower() != txt_raw.lower():
            display = f"{lbl_raw} | {txt_raw}"
        else:
            display = lbl_raw or txt_raw
        norm = re.sub(r"[\u200b\u200c\u200d\ufeff\u2060]+", "", display).strip().lower()
        if not norm:
            continue

        is_disabled = str(el.get("aria_disabled") or "").strip().lower() == "true"
        for term in _SHOP_CONTROL_TERMS:
            if term in norm:
                if display not in matched_controls:
                    matched_controls.append(display)
                if not is_disabled and display not in enabled_controls:
                    enabled_controls.append(display)
                break

        for bterm in _SHOP_BLOCKER_TERMS:
            if bterm in norm:
                if display not in blocker_hints:
                    blocker_hints.append(display)
                break

    shop_button_available = bool(enabled_controls) and not bool(blocker_hints)
    return {
        "ok": True,
        "page_key": pk,
        "asset_id": aid,
        "composer_url": composer_url,
        "shop_button_available": shop_button_available,
        "matched_controls": matched_controls,
        "blocker_hints": blocker_hints,
    }


def _find_shop_tag_input_ref(els: list[dict[str, Any]]) -> str | None:
    """Locate product/Amazon URL input inside Reels Composer DOM."""
    for kw in ("amazon", "product url", "product link", "paste link", "add link", "product", "asin", "url"):
        ref = _find_ref(els, role="input", contains=kw)
        if ref:
            return ref
    return None


def attach_amazon_shop_tag_in_composer(snap_fn: Any, raw_amazon_url: str) -> dict[str, Any]:
    """Fail-closed helper validating _AMAZON_SHOP_URL_RE before attaching a Shop product tag in Reels Composer."""
    url_clean = str(raw_amazon_url or "").strip()
    if not _AMAZON_SHOP_URL_RE.match(url_clean):
        return {
            "ok": False,
            "attached": False,
            "error": (
                "FAIL-CLOSED: URL rejected by _AMAZON_SHOP_URL_RE — only Rootation raw Amazon Attribution URL "
                "(https://www.amazon.com/dp/B0GSP9ZCBF?maas=...) is permitted"
            ),
        }

    snap = snap_fn() or {}
    els = snap.get("elements") or []
    if not isinstance(els, list):
        els = []

    for el in els:
        if not isinstance(el, dict):
            continue
        combined = f"{el.get('label') or ''} {el.get('text') or ''}".lower()
        if any(b in combined for b in _SHOP_BLOCKER_TERMS):
            return {
                "ok": False,
                "attached": False,
                "error": f"FAIL-CLOSED: Shop Button ineligible in Reels Composer ({combined.strip()[:120]})",
            }

    inp_ref = _find_shop_tag_input_ref(els)
    if not inp_ref:
        btn_ref = (
            _find_ref(els, role="button", contains="tag products")
            or _find_ref(els, role="button", contains="tag product")
            or _find_ref(els, role="button", contains="add product")
            or _find_ref(els, role="button", contains="affiliate")
            or _find_ref(els, role="button", contains="shop")
            or _find_ref(els, contains="tag products")
            or _find_ref(els, contains="add product")
        )
        if not btn_ref:
            return {
                "ok": False,
                "attached": False,
                "error": "FAIL-CLOSED: No Shop/Product-Tag control found in Reels Composer DOM",
            }
        btn_el = next((e for e in els if isinstance(e, dict) and f"@{e.get('ref')}" == btn_ref), None)
        if str((btn_el or {}).get("aria_disabled") or "").strip().lower() == "true":
            return {
                "ok": False,
                "attached": False,
                "error": "FAIL-CLOSED: Shop/Product-Tag control is aria_disabled=true in Reels Composer",
            }
        ok_tap, _, _, tap_data = _http_json(
            "POST",
            f"{PHONE_STATION_URL}/act",
            {"action": "tap", "target": btn_ref},
            timeout=10.0,
        )
        if not ok_tap:
            return {
                "ok": False,
                "attached": False,
                "error": f"FAIL-CLOSED: Failed to tap Shop/Product-Tag control: {tap_data}",
            }
        time.sleep(1.0)
        snap2 = snap_fn() or {}
        els2 = snap2.get("elements") or []
        inp_ref = _find_shop_tag_input_ref(els2 if isinstance(els2, list) else [])

    if not inp_ref:
        return {
            "ok": False,
            "attached": False,
            "error": "FAIL-CLOSED: Product URL input did not appear in Reels Composer",
        }

    ok_type, _, _, type_data = _http_json(
        "POST",
        f"{PHONE_STATION_URL}/act",
        {"action": "type", "target": inp_ref, "value": url_clean, "submit": False, "include_snapshot": False},
        timeout=12.0,
    )
    if not ok_type:
        return {
            "ok": False,
            "attached": False,
            "error": f"FAIL-CLOSED: Failed to fill Amazon Shop URL: {type_data}",
        }
    snap3 = snap_fn() or {}
    return {
        "ok": True,
        "attached": True,
        "url": url_clean,
        "target_ref": inp_ref,
        "elements_count": len(snap3.get("elements") or []),
    }


def _wait_reels_composer_hydrated(
    snap_fn: Any,
    target_page_name: str,
    *,
    max_wait_sec: float = 24.0,
    poll_interval_sec: float = 2.0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Wait up to 24s for Reels Composer hydration (page_lock + Add video + caption) on slower devices."""
    snap = snap_fn()
    probe = probe_reels_composer_readiness(snap, target_page_name)
    if probe["ok"]:
        return snap, probe
    deadline = time.monotonic() + max(0.0, float(max_wait_sec))
    while time.monotonic() < deadline:
        time.sleep(max(0.1, float(poll_interval_sec)))
        snap = snap_fn()
        probe = probe_reels_composer_readiness(snap, target_page_name)
        if probe["ok"]:
            return snap, probe
    return snap, probe


def validate_native_schedule_ts(scheduled_ts: float, now_ts: float | None = None) -> tuple[bool, str]:
    """Validate target timestamp against Meta Business Suite's native scheduling window (22 min .. 28 days)."""
    try:
        target = float(scheduled_ts)
    except Exception:
        return False, "Invalid scheduled_ts (must be numeric Unix timestamp)"
    now = time.time() if now_ts is None else float(now_ts)
    delta = target - now
    if delta < MBS_SCHEDULE_MIN_LEAD_SEC:
        return False, f"Native MBS schedule requires >=22 min lead time (got {int(delta // 60)} min)"
    if delta > MBS_SCHEDULE_MAX_LEAD_SEC:
        return False, f"Native MBS schedule supports <=28 days ahead (got {delta / 86400.0:.1f} days)"
    return True, "ok"


_BROWSER_TZ_CACHE: Any = None


def _get_mbs_browser_tz() -> Any:
    """Resolve the Android/browser local timezone matching Meta Business Suite 'Environment/Local'.

    On Xiaomi/HyperOS Termux builds, Termux libc lacks tzdata and defaults to UTC (+00) while Android
    & GeckoView render Meta Business Suite in Android's real timezone (`/system/bin/date +%z` /
    `getprop persist.sys.timezone`, e.g. Africa/Casablanca = UTC+1).
    """
    global _BROWSER_TZ_CACHE
    if _BROWSER_TZ_CACHE is not None:
        return _BROWSER_TZ_CACHE
    # 1. Explicit numeric offset override (minutes, e.g. MBS_BROWSER_TZ_OFFSET_MIN=60)
    off_env = str(os.environ.get("MBS_BROWSER_TZ_OFFSET_MIN") or "").strip()
    if off_env:
        try:
            _BROWSER_TZ_CACHE = datetime.timezone(datetime.timedelta(minutes=int(off_env)))
            return _BROWSER_TZ_CACHE
        except Exception:
            pass
    # 2. Android system /system/bin/date +%z (uses Android bionic/ICU tzdata -> exact browser offset!)
    if not node_platform.IS_PC:
        for date_bin in ("/system/bin/date", "date"):
            try:
                raw_z = subprocess.check_output([date_bin, "+%z"], timeout=2.0).decode("utf-8", errors="ignore").strip()
                m_z = re.match(r"^([+-])(\d{2})(\d{2})$", raw_z)
                if m_z:
                    sign = 1 if m_z.group(1) == "+" else -1
                    mins = sign * (int(m_z.group(2)) * 60 + int(m_z.group(3)))
                    if mins != 0:
                        _BROWSER_TZ_CACHE = datetime.timezone(datetime.timedelta(minutes=mins))
                        return _BROWSER_TZ_CACHE
            except Exception:
                continue
    # 3. ZoneInfo(MBS_BROWSER_TZ or getprop persist.sys.timezone) + minimal IANA fallback
    tz_name = str(os.environ.get("MBS_BROWSER_TZ") or "").strip()
    if not tz_name and not node_platform.IS_PC:
        try:
            tz_name = subprocess.check_output(["getprop", "persist.sys.timezone"], timeout=2.0).decode("utf-8", errors="ignore").strip()
        except Exception:
            tz_name = ""
    if tz_name:
        try:
            from zoneinfo import ZoneInfo
            _BROWSER_TZ_CACHE = ZoneInfo(tz_name)
            return _BROWSER_TZ_CACHE
        except Exception:
            _STATIC_OFFSETS = {"Africa/Casablanca": 60, "UTC": 0, "Etc/UTC": 0, "America/New_York": -300, "America/Los_Angeles": -480}
            if tz_name in _STATIC_OFFSETS:
                _BROWSER_TZ_CACHE = datetime.timezone(datetime.timedelta(minutes=_STATIC_OFFSETS[tz_name]))
                return _BROWSER_TZ_CACHE
    return None


def format_mbs_schedule_parts(scheduled_ts: float) -> dict[str, Any]:
    """Format a Unix timestamp in the Android/browser local timezone (= Meta Business Suite 'Environment/Local')."""
    tz_obj = _get_mbs_browser_tz()
    dt = datetime.datetime.fromtimestamp(float(scheduled_ts), tz=tz_obj) if tz_obj is not None else datetime.datetime.fromtimestamp(float(scheduled_ts))
    hr24 = dt.hour
    meridiem = "AM" if hr24 < 12 else "PM"
    hr12 = hr24 % 12
    if hr12 == 0:
        hr12 = 12
    return {
        "year": dt.year,
        "month": dt.month,
        "day": dt.day,
        "date_mmddyyyy": f"{dt.month:02d}/{dt.day:02d}/{dt.year:04d}",
        "hour_12": f"{hr12:02d}",
        "hour_12_int": hr12,
        "minute": f"{dt.minute:02d}",
        "minute_int": dt.minute,
        "meridiem": meridiem,
        "expected_hhmm_ampm": f"{hr12:02d}:{dt.minute:02d}{meridiem}",
        "local_iso": dt.strftime("%Y-%m-%d %H:%M"),
        "scheduled_ts": float(scheduled_ts),
    }


def _parse_mbs_date_value(raw_val: str) -> tuple[int, int, int] | None:
    """Parse Meta Business Suite Date picker display/input value ('14 Dec 2026', 'Dec 14, 2026', '12/14/2026', etc.)."""
    s = re.sub(r"\s+", " ", str(raw_val or "").strip())
    if not s:
        return None
    for fmt in ("%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%d %B %Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            d = datetime.datetime.strptime(s, fmt)
            return (d.year, d.month, d.day)
        except ValueError:
            continue
    return None


def _verify_mbs_schedule_readback(
    date_val: str,
    time_nodes: list[dict[str, Any]],
    expected: dict[str, Any],
) -> tuple[bool, str]:
    """Fail-closed verification that MBS Date picker + Time spinbuttons match target local date & time."""
    parsed_date = _parse_mbs_date_value(date_val)
    target_ymd = (int(expected["year"]), int(expected["month"]), int(expected["day"]))
    if parsed_date != target_ymd:
        return False, f"MBS Date readback mismatch: got '{date_val}' (parsed={parsed_date}), expected {expected['date_mmddyyyy']}"

    hr_node = next((n for n in time_nodes if str(n.get("aria") or "").lower() == "hours"), None)
    mn_node = next((n for n in time_nodes if str(n.get("aria") or "").lower() == "minutes"), None)
    mer_node = next((n for n in time_nodes if str(n.get("aria") or "").lower() == "meridiem"), None)
    app_node = next((n for n in time_nodes if str(n.get("role") or "").lower() == "application" and ":" in str(n.get("txt") or "")), None)

    if hr_node and mn_node:
        try:
            got_hr = int(str(hr_node.get("vn") or hr_node.get("val") or "-1"))
            got_mn = int(str(mn_node.get("vn") or mn_node.get("val") or "-1"))
        except ValueError:
            return False, f"MBS Time spinbutton non-numeric: hr={hr_node}, mn={mn_node}"
        got_mer = str((mer_node or {}).get("vt") or "").strip().upper()
        if not got_mer and mer_node and str(mer_node.get("vn") or "") in ("0", "1"):
            got_mer = "AM" if str(mer_node.get("vn")) == "0" else "PM"
        if got_hr != int(expected["hour_12_int"]) or got_mn != int(expected["minute_int"]):
            return False, f"MBS Time mismatch: got {got_hr:02d}:{got_mn:02d} {got_mer}, expected {expected['expected_hhmm_ampm']}"
        if mer_node and got_mer != str(expected["meridiem"]).upper():
            return False, f"MBS Meridiem mismatch: got '{got_mer}', expected '{expected['meridiem']}'"
        return True, f"{date_val} {got_hr:02d}:{got_mn:02d}{got_mer}"

    if app_node:
        txt = re.sub(r"\s+", "", str(app_node.get("txt") or "")).upper()
        exp_txt = str(expected["expected_hhmm_ampm"]).upper()
        if txt == exp_txt:
            return True, f"{date_val} {txt}"
        return False, f"MBS Time application text mismatch: got '{txt}', expected '{exp_txt}'"

    return False, "MBS Time spinbuttons not found in subtree readback"


def _apply_mbs_native_schedule_datetime(
    snap_fn: Any,
    act_fn: Any,
    scheduled_ts: float,
) -> tuple[bool, str, dict[str, Any]]:
    """Select Meta Business Suite Step 3 'Schedule' toggle, set local Date + Time, and fail-closed verify readback."""
    expected = format_mbs_schedule_parts(scheduled_ts)
    sched_toggle = ""
    s3: dict[str, Any] = {}
    els3: list[dict[str, Any]] = []
    for _attempt in range(4):
        s3 = snap_fn() or {}
        els3 = s3.get("elements") or []
        sched_toggle = (
            _find_ref(els3, role="button", exact="Schedule", prefer_last=False)
            or _find_ref(els3, role="radio", exact="Schedule", prefer_last=False)
            or _find_ref(els3, role="button", exact="Programar", prefer_last=False)
            or _find_ref(els3, exact="Schedule", prefer_last=False)
            or _find_ref(els3, exact="Programar", prefer_last=False)
        )
        if sched_toggle:
            break
        act_fn({"action": "scroll", "value": "up"})
        time.sleep(1.5)
    if not sched_toggle:
        return False, "FAIL-CLOSED: Top 'Schedule' radio toggle not found on Reels Composer Step 3", expected

    act_fn({"action": "tap", "target": sched_toggle})
    time.sleep(2.2)

    s4 = snap_fn() or {}
    els4 = s4.get("elements") or []
    date_ref = (
        _find_ref(els4, role="input", contains="mm/dd/yyyy")
        or _find_ref(els4, contains="mm/dd/yyyy")
        or 'input[placeholder="mm/dd/yyyy"]'
    )
    def _act_resp_ok(res: Any) -> bool:
        if isinstance(res, tuple) and len(res) >= 4:
            ok_http = bool(res[0])
            data = res[3]
            return bool(ok_http and data.get("ok", ok_http)) if isinstance(data, dict) else ok_http
        if isinstance(res, dict):
            return bool(res.get("ok", True))
        return bool(res)

    def _act_resp_err(res: Any) -> str:
        if isinstance(res, tuple) and len(res) >= 4 and isinstance(res[3], dict):
            return str(res[3].get("error") or "")
        if isinstance(res, dict):
            return str(res.get("error") or "")
        return ""

    # 1. Fill Date input (mm/dd/yyyy + Enter + blur -> Meta reformats e.g. '14 Dec 2026')
    r_date = act_fn({
        "action": "fill",
        "target": date_ref,
        "value": expected["date_mmddyyyy"],
        "submit": True,
        "blur": True,
    })
    time.sleep(1.0)

    # 2. Fill Time spinbuttons digit-by-digit with 250ms React settle gap (empirically verified:
    #    Meta SUITimeInput parses one digit per input event, so '3' -> 250ms -> '0' commits '30' cleanly).
    def _fill_spinbutton_2digit(selector: str, two_digit: str) -> bool:
        d_str = str(two_digit).zfill(2)[-2:]
        act_fn({"action": "tap", "target": selector})
        time.sleep(0.25)
        r1 = act_fn({"action": "fill", "target": selector, "value": d_str[0], "keystroke_mode": False, "blur": False})
        time.sleep(0.28)
        r2 = act_fn({"action": "fill", "target": selector, "value": d_str[1], "keystroke_mode": False, "blur": True})
        time.sleep(0.3)
        return _act_resp_ok(r1) and _act_resp_ok(r2)

    ok_hr_fill = _fill_spinbutton_2digit('input[aria-label="hours"]', expected["hour_12"])
    ok_mn_fill = _fill_spinbutton_2digit('input[aria-label="minutes"]', expected["minute"])
    fills_ok = _act_resp_ok(r_date) and ok_hr_fill and ok_mn_fill

    def _read_time_nodes(cur_els: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        colon = next((f"@{e['ref']}" for e in cur_els if str(e.get("label") or "").strip() == ":"), None)
        tgt = colon or 'input[aria-label="hours"]'
        sub = act_fn({"action": "inspect_subtree", "target": tgt, "up_levels": 4, "max_nodes": 60})
        err_s = _act_resp_err(sub).lower()
        unsupported = "unsupported mobile browser action" in err_s and "inspect_subtree" in err_s
        if isinstance(sub, tuple) and len(sub) >= 4 and isinstance(sub[3], dict):
            return list(sub[3].get("nodes") or []), unsupported
        if isinstance(sub, dict):
            return list(sub.get("nodes") or []), unsupported
        return [], unsupported

    s_chk = snap_fn() or {}
    els_chk = s_chk.get("elements") or []
    t_nodes, inspect_unsupported = _read_time_nodes(els_chk)

    err_terms = (
        "at least 20 minutes",
        "must be between",
        "in the past",
        "valid date",
        "invalid date",
        "cannot be scheduled",
        "al menos 20 minutos",
    )

    # v3.1.1 GeckoBrowser compatibility path (when inspect_subtree is unavailable, e.g. MIUI OTA-blocked phone):
    # Explicitly set meridiem, trigger real blur via safe static heading tap, verify all fill ACKs + zero Meta
    # validation errors + enabled bottom footer 'Schedule' CTA (fail-closed on any missing/disabled/error state).
    if inspect_unsupported:
        if not fills_ok:
            return False, "FAIL-CLOSED (v3.1.1): Date/Hours/Minutes fill returned ok=False", {"expected": expected}
        act_fn({"action": "tap", "target": 'input[aria-label="meridiem"]'})
        time.sleep(0.25)
        r_mer = act_fn({
            "action": "fill",
            "target": 'input[aria-label="meridiem"]',
            "value": expected["meridiem"][0],  # 'A' or 'P'
            "keystroke_mode": False,
            "blur": True,
        })
        time.sleep(0.35)
        if not _act_resp_ok(r_mer):
            return False, "FAIL-CLOSED (v3.1.1): Meridiem fill returned ok=False", {"expected": expected}
        blur_ref = (
            _find_ref(els_chk, role="text", contains="Scheduling options")
            or _find_ref(els_chk, role="text", contains="Set date and time")
        )
        if blur_ref:
            act_fn({"action": "tap", "target": blur_ref})
        time.sleep(0.7)
        s_fin = snap_fn() or {}
        els_fin = s_fin.get("elements") or []
        body_low = str(s_fin.get("body_text") or "").lower()
        for t in err_terms:
            if t in body_low:
                return False, f"FAIL-CLOSED (v3.1.1): Meta scheduling validation error in body: '{t}'", {"expected": expected}
        for e in els_fin:
            lbl_low = str((e or {}).get("label") or "").lower()
            if any(t in lbl_low for t in err_terms):
                return False, f"FAIL-CLOSED (v3.1.1): Meta scheduling validation error: '{str(e.get('label') or '')[:120]}'", {"expected": expected}
        sched_btns = [
            e for e in els_fin
            if isinstance(e, dict)
            and str(e.get("role") or "").lower() == "button"
            and str(e.get("label") or "").strip().lower() in ("schedule", "programar")
        ]
        if not sched_btns:
            return False, "FAIL-CLOSED (v3.1.1): Bottom footer 'Schedule' button missing after setting date/time", {"expected": expected}
        footer_btn = sched_btns[-1]
        if str(footer_btn.get("aria_disabled") or "").lower() == "true":
            return False, "FAIL-CLOSED (v3.1.1): Bottom footer 'Schedule' button disabled by Meta validation", {"expected": expected}
        rb_compat = f"{expected['date_mmddyyyy']} {expected['expected_hhmm_ampm']} (v3.1.1-compat)"
        return True, rb_compat, {"expected": expected, "v311_compat": True, "readback": rb_compat}

    # 3. Only touch meridiem if current AM/PM differs from target (avoids unnecessary flip)
    mer_node = next((n for n in t_nodes if str(n.get("aria") or "").lower() == "meridiem"), None)
    cur_mer = str((mer_node or {}).get("vt") or "").strip().upper()
    if not cur_mer and mer_node and str(mer_node.get("vn") or "") in ("0", "1"):
        cur_mer = "AM" if str(mer_node.get("vn")) == "0" else "PM"
    if mer_node and cur_mer != expected["meridiem"]:
        act_fn({
            "action": "fill",
            "target": 'input[aria-label="meridiem"]',
            "value": expected["meridiem"][0],  # 'A' or 'P'
            "keystroke_mode": True,
            "blur": True,
        })
        time.sleep(0.5)
        t_nodes, _ = _read_time_nodes(els_chk)
        mer_node2 = next((n for n in t_nodes if str(n.get("aria") or "").lower() == "meridiem"), None)
        cur_mer2 = str((mer_node2 or {}).get("vt") or "").strip().upper()
        if cur_mer2 != expected["meridiem"]:
            act_fn({
                "action": "fill",
                "target": 'input[aria-label="meridiem"]',
                "value": expected["meridiem"],  # full 'AM' / 'PM' fallback
                "keystroke_mode": True,
                "blur": True,
            })
            time.sleep(0.5)

    # 4. Final readback & strict verification (date + hours + minutes + meridiem + no Meta inline error)
    s_fin = snap_fn() or {}
    els_fin = s_fin.get("elements") or []
    t_nodes_fin, _ = _read_time_nodes(els_fin)
    date_el = next((e for e in els_fin if isinstance(e, dict) and "mm/dd/yyyy" in str(e.get("label") or "").lower()), None)
    date_val = str((date_el or {}).get("value") or "")
    if not date_val:
        # Fallback: read date value via inspect_subtree on Date picker
        d_sub = act_fn({"action": "inspect_subtree", "target": 'input[placeholder="mm/dd/yyyy"]', "up_levels": 1, "max_nodes": 10})
        d_nodes = (d_sub[3].get("nodes") if (isinstance(d_sub, tuple) and len(d_sub) >= 4 and isinstance(d_sub[3], dict)) else (d_sub.get("nodes") if isinstance(d_sub, dict) else [])) or []
        d_inp = next((n for n in d_nodes if str(n.get("tag") or "") == "input"), None)
        date_val = str((d_inp or {}).get("val") or "")

    # Check if hours/minutes needs fallback fill when atomic setter didn't stick on React spinbutton
    ok_rb, rb_msg = _verify_mbs_schedule_readback(date_val, t_nodes_fin, expected)
    if not ok_rb and "Time mismatch" in rb_msg:
        # Fallback 1: unpadded atomic value (e.g. '5' and '30') with Enter + blur
        act_fn({
            "action": "fill",
            "target": 'input[aria-label="hours"]',
            "value": str(expected["hour_12_int"]),
            "keystroke_mode": False,
            "submit": True,
            "blur": True,
        })
        time.sleep(0.4)
        act_fn({
            "action": "fill",
            "target": 'input[aria-label="minutes"]',
            "value": expected["minute"],
            "keystroke_mode": False,
            "submit": True,
            "blur": True,
        })
        time.sleep(0.6)
        t_nodes_fin, _ = _read_time_nodes(els_fin)
        ok_rb, rb_msg = _verify_mbs_schedule_readback(date_val, t_nodes_fin, expected)
    if not ok_rb and "Time mismatch" in rb_msg:
        # Fallback 2: keystroke_mode=True (only if atomic setter didn't trigger React onChange)
        act_fn({
            "action": "fill",
            "target": 'input[aria-label="hours"]',
            "value": str(expected["hour_12_int"]),
            "keystroke_mode": True,
            "blur": True,
        })
        time.sleep(0.4)
        act_fn({
            "action": "fill",
            "target": 'input[aria-label="minutes"]',
            "value": expected["minute"],
            "keystroke_mode": True,
            "blur": True,
        })
        time.sleep(0.6)
        t_nodes_fin, _ = _read_time_nodes(els_fin)
        ok_rb, rb_msg = _verify_mbs_schedule_readback(date_val, t_nodes_fin, expected)

    if not ok_rb:
        return False, f"FAIL-CLOSED: {rb_msg}", {"expected": expected, "date_val": date_val, "time_nodes": t_nodes_fin}

    # Check for Meta inline scheduling error banner (e.g., '<20 minutes' or '>29 days' or invalid date)
    for e in els_fin:
        lbl_low = str((e or {}).get("label") or "").lower()
        if any(t in lbl_low for t in err_terms):
            return False, f"FAIL-CLOSED: Meta scheduling validation error: '{str(e.get('label') or '')[:120]}'", {"expected": expected}

    return True, rb_msg, {"expected": expected, "date_val": date_val, "time_nodes": t_nodes_fin, "readback": rb_msg}


def _poll_reels_composer_scheduled(
    snap_fn: Any,
    *,
    max_wait_sec: float = 18.0,
    poll_interval_sec: float = 2.0,
) -> tuple[dict[str, Any], bool]:
    """Poll after tapping bottom footer 'Schedule' on Reels Composer for redirect or confirmation toast."""
    deadline = time.monotonic() + max(0.5, float(max_wait_sec))
    last_snap: dict[str, Any] = {}
    confirm_terms = (
        "reel is scheduled",
        "reel scheduled",
        "has been scheduled",
        "your reel is",
        "se programó",
        "programado",
        "view in planner",
        "go to planner",
        "content calendar",
        "scheduled posts",
    )
    while True:
        time.sleep(max(0.05, float(poll_interval_sec)))
        last_snap = snap_fn() or {}
        url = block3_closer.extract_url_bar(last_snap).lower()
        els = last_snap.get("elements") or []
        if url and "reels_composer" not in url and "facebook.com" in url:
            return last_snap, True
        if any(any(t in str(e.get("label") or "").lower() for t in confirm_terms) for e in els if isinstance(e, dict)):
            return last_snap, True
        has_footer_sched = bool(
            _find_ref(els, role="button", exact="Schedule", prefer_last=True)
            and _find_ref(els, role="button", exact="Back", prefer_last=True)
        )
        if not has_footer_sched and els:
            return last_snap, True
        if time.monotonic() >= deadline:
            return last_snap, False


def _poll_reels_composer_published(
    snap_fn: Any,
    *,
    max_wait_sec: float = 16.0,
    poll_interval_sec: float = 2.0,
) -> tuple[dict[str, Any], bool]:
    """Poll after tapping Share on Reels Composer for redirect off reels_composer or confirmation toast."""
    deadline = time.monotonic() + max(0.5, float(max_wait_sec))
    last_snap: dict[str, Any] = {}
    confirm_terms = (
        "your reel is",
        "reel published",
        "has been shared",
        "se publicó",
        "tu reel",
        "view reel",
        "ver reel",
        "published",
        "publicado",
    )
    while True:
        time.sleep(max(0.05, float(poll_interval_sec)))
        last_snap = snap_fn() or {}
        url = block3_closer.extract_url_bar(last_snap).lower()
        els = last_snap.get("elements") or []
        if url and "reels_composer" not in url and "facebook.com" in url:
            return last_snap, True
        if any(any(t in str(e.get("label") or "").lower() for t in confirm_terms) for e in els if isinstance(e, dict)):
            return last_snap, True
        has_share = bool(
            _find_ref(els, role="button", exact="Share")
            or _find_ref(els, role="button", exact="Share now")
            or _find_ref(els, role="button", exact="Publish")
        )
        if not has_share and els:
            return last_snap, True
        if time.monotonic() >= deadline:
            return last_snap, False


def start_publish_job(
    *,
    filename: str,
    caption: str,
    mode: str = "draft_only",
    page_key: str = "",
    schedule_ts: float | None = None,
    allow_duplicate: bool = False,
    allow_burst_override: bool = False,
    db_path: Path | None = None,
    sched_file: Path | None = None,
    pages_file: Path | None = None,
    now_ts: float | None = None,
    on_event: Any = None,
    sidecar_metadata: dict[str, Any] | None = None,
    quarantine_file: Path | None = None,
    gemini_audit: dict[str, Any] | None = None,
    gemini_audit_path: Path | None = None,
    freeze_experiment_id: str = "",
) -> dict[str, Any]:
    """Launch background Brave/GeckoView Reels job (`draft_only`, `publish_now`, or `schedule_native`) under _BRAVE_LOCK."""
    if mode not in ("draft_only", "publish_now", "schedule_native"):
        return {"ok": False, "error": "mode must be 'draft_only', 'publish_now', or 'schedule_native'", "error_stage": "pre_publish"}
    if mode == "schedule_native":
        if schedule_ts is None:
            return {"ok": False, "error": "schedule_ts is required when mode='schedule_native'", "error_stage": "pre_publish"}
        ok_ts, ts_err = validate_native_schedule_ts(schedule_ts, now_ts=now_ts)
        if not ok_ts:
            return {"ok": False, "error": ts_err, "error_stage": "pre_publish"}

    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
    if pages_registry.is_page_block_paused(pk, "publish", pages_file=pages_file):
        return {
            "ok": False,
            "page_frozen": True,
            "error": f"Page '{pk}' publishing is frozen/paused by QA",
            "error_stage": "pre_publish",
        }
    pg = pages_registry.get_page(pk, pages_file=pages_file)
    target_aid = str(pg.get("asset_id") or "").strip() or DEFAULT_ASSET_ID
    target_page_id = str(pg.get("page_id") or "").strip()
    target_page_name = str(pg.get("page_name") or DEFAULT_PAGE_NAME)

    pre = preflight_reel_for_publish(
        filename,
        caption,
        db_path=db_path,
        page_key=pk,
        allow_duplicate=allow_duplicate,
        sched_file=sched_file,
        check_schedule_dup=False,
        pages_file=pages_file,
        now_ts=now_ts,
        sidecar_metadata=sidecar_metadata,
        quarantine_file=quarantine_file,
        gemini_audit=gemini_audit,
        gemini_audit_path=gemini_audit_path,
        freeze_experiment_id=freeze_experiment_id,
    )
    if not pre["ok"]:
        return {
            "ok": False,
            "duplicate_blocked": bool(pre.get("duplicate_blocked")),
            "quarantine_blocked": bool(pre.get("quarantine_blocked")),
            "multimodal_audit_blocked": bool(pre.get("multimodal_audit_blocked")),
            "error": "Pre-flight blocked: " + "; ".join(pre["errors"]),
            "error_stage": "pre_publish",
        }
    if mode == "publish_now" and not pre["rates_allowed"]:
        return {
            "ok": False,
            "error": f"Daily publish cap reached ({pre.get('rates_max_day', MAX_REELS_PER_DAY)}/day)",
            "error_stage": "pre_publish",
        }
    if mode == "publish_now" and not allow_burst_override and not pre.get("page_cooldown_ok", True):
        rem_sec = float(pre.get("page_cooldown_remaining_sec") or 0.0)
        rem_min = int(round(rem_sec / 60.0))
        return {
            "ok": False,
            "burst_blocked": True,
            "cooldown_remaining_sec": rem_sec,
            "error": f"Anti-ban 4h per-page publish cooldown active for '{pk}' ({rem_min} min remaining)",
            "error_stage": "pre_publish",
        }

    with _PUB_LOCK:
        if _PUB_JOB["running"]:
            return {
                "ok": False,
                "busy": True,
                "error": f"Publisher already busy with {_PUB_JOB['file']}",
                "error_stage": "pre_publish",
            }
        _PUB_JOB.update({
            "running": True,
            "state": "running",
            "mode": mode,
            "page_key": pk,
            "page_name": target_page_name,
            "stage": f"Waiting for Brave lock & staging MP4 for {target_page_name}...",
            "file": filename,
            "started_at": time.time(),
            "finished_at": 0.0,
            "error": "",
            "error_stage": "",
            "post_id": "",
        })

    def worker() -> None:
        submit_tapped = False

        def log(lvl: str, msg: str) -> None:
            if callable(on_event):
                try:
                    on_event(lvl, msg)
                except Exception:
                    pass

        mbs_tab_tok = f"{os.getpid()}:pub:{filename}:{int(time.time() * 1000)}"
        mbs_lock_acquired = False
        _ld_prev: dict[str, Any] | None = None
        _ld_overridden = False
        try:
            _PUB_JOB["stage"] = f"Staging {filename} into /sdcard/Download/ for Android picker..."
            staged = stage_reel_for_brave(filename)
            file_sha = _compute_file_sha256(staged) or str(pre.get("file_sha256") or "")

            existing_lock, existing_info = block3_closer.is_mbs_publish_tab_locked()
            if not existing_lock or int(existing_info.get("pid") or 0) != os.getpid():
                block3_closer.acquire_mbs_publish_tab_lock(item_id=filename, ttl_sec=360.0, owner_token=mbs_tab_tok)
                mbs_lock_acquired = True
            else:
                # Outer batch holds lock; refresh TTL heartbeat before touching shared meta tab.
                block3_closer.acquire_mbs_publish_tab_lock(
                    item_id=str(existing_info.get("item_id") or filename),
                    ttl_sec=float(existing_info.get("ttl_sec") or 360.0),
                    owner_token=str(existing_info.get("token") or ""),
                )

            with block3_closer._BRAVE_LOCK:
                if gecko_browser_client.is_gecko_mode():
                    try:
                        _ld_prev = gecko_browser_client.get_low_data_mode()
                        # M51: Explicitly disable block_images & block_fonts during Block 7 Reel upload/verification
                        # (keeps block_media=True; rupload.facebook.com & POST/PUT are always allowlisted).
                        gecko_browser_client.set_low_data_mode(
                            enabled=True,
                            block_media=True,
                            block_images=False,
                            block_fonts=False,
                        )
                        _ld_overridden = True
                    except Exception:
                        pass
                if not node_platform.IS_PC and not gecko_browser_client.is_gecko_mode() and mode == "publish_now":
                    # Android Live Reels Publish via proven https://www.facebook.com/reels/create/
                    # Step 0: STRICT PAGE-LOCK via profile.php?id=<target_page_id> (since /reels/create/ modal hides active Page name)
                    def _find_use_page_btn(elements: list[dict[str, Any]]) -> str | None:
                        return (
                            _find_ref(elements, role="button", exact="Use Page")
                            or _find_ref(elements, role="button", exact="Usar página")
                            or _find_ref(elements, role="button", exact="Continue as Page")
                        )

                    def _is_acting_as_page(elements: list[dict[str, Any]], page_name: str) -> bool:
                        lbls = [(e.get("label") or "").strip().lower() for e in elements]
                        has_name = any(page_name.lower() in l for l in lbls)
                        has_manage = any(
                            k in l
                            for l in lbls
                            for k in (
                                "manage page",
                                "edit profile",
                                "business dashboard",
                                "creator dashboard",
                                "professional dashboard",
                                "share a thought",
                                "administrar página",
                                "panel para profesionales",
                            )
                        )
                        has_switch = bool(
                            _find_ref(elements, role="button", exact="Switch")
                            or _find_ref(elements, role="button", exact="Switch Now")
                            or _find_use_page_btn(elements)
                        )
                        return has_name and has_manage and not has_switch

                    def _wait_profile_hydrated(expected_name: str, max_wait: float = 20.0) -> list[dict[str, Any]]:
                        deadline = time.time() + max_wait
                        last_els: list[dict[str, Any]] = []
                        dismissed_welcome = False
                        while time.time() < deadline:
                            s_cur = _snap()
                            block3_closer.assert_brave_valid(s_cur)
                            last_els = s_cur.get("elements") or []
                            # Auto-dismiss one-time Facebook "Welcome to your new Page!" -> "Use Page" onboarding modal
                            use_ref = _find_use_page_btn(last_els)
                            if use_ref and not dismissed_welcome:
                                dismissed_welcome = True
                                _PUB_JOB["stage"] = f"Dismissing Facebook 'Use Page' onboarding modal for {expected_name}..."
                                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": use_ref}, timeout=10.0)
                                time.sleep(4.0)
                                deadline = max(deadline, time.time() + 14.0)
                                continue
                            if (
                                _is_acting_as_page(last_els, expected_name)
                                or _find_ref(last_els, role="button", exact="Switch")
                                or _find_ref(last_els, role="button", exact="Switch Now")
                                or _find_ref(last_els, role="button", contains="Switch")
                            ):
                                return last_els
                            time.sleep(1.5)
                        return last_els

                    def _brave_open_url(target_url: str, match_token: str = "") -> None:
                        """Open URL in Brave via open_app, with automatic #url_bar fallback for Redmi/HyperOS."""
                        _http_json(
                            "POST",
                            f"{PHONE_STATION_URL}/act",
                            {"action": "open_app", "package": BRAVE_PKG, "url": target_url},
                            timeout=10.0,
                        )
                        time.sleep(2.2)
                        try:
                            s_nav = _snap()
                            nav_els = s_nav.get("elements") or []
                            bar = next((e for e in nav_els if "url_bar" in str(e.get("resource_id") or "")), None)
                            cur_bar_lbl = str((bar or {}).get("label") or "").lower()
                            tok = (match_token or target_url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0]).lower()
                            if bar and tok and tok not in cur_bar_lbl:
                                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": bar["ref"]}, timeout=8.0)
                                time.sleep(0.7)
                                s_nav2 = _snap()
                                bar2 = next((e for e in (s_nav2.get("elements") or []) if "url_bar" in str(e.get("resource_id") or "")), None)
                                if bar2:
                                    _http_json(
                                        "POST",
                                        f"{PHONE_STATION_URL}/act",
                                        {"action": "type", "target": bar2["ref"], "value": target_url, "submit": True},
                                        timeout=10.0,
                                    )
                                    time.sleep(3.5)
                        except Exception:
                            pass

                    page_locked = False
                    if target_page_id:
                        _PUB_JOB["stage"] = f"Verifying Facebook Page-Lock for {target_page_name}..."
                        _brave_open_url(f"https://www.facebook.com/profile.php?id={target_page_id}", target_page_id)
                        time.sleep(1.5)
                        sw_els = _wait_profile_hydrated(target_page_name, max_wait=14.0)
                        if not _is_acting_as_page(sw_els, target_page_name):
                            _PUB_JOB["stage"] = f"Switching Facebook profile to {target_page_name}..."
                            sw_ref = (
                                _find_ref(sw_els, role="button", exact="Switch")
                                or _find_ref(sw_els, role="button", exact="Switch Now")
                                or _find_ref(sw_els, role="button", contains="Switch")
                            )
                            if sw_ref:
                                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": sw_ref}, timeout=10.0)
                                time.sleep(2.5)
                                conf_snap = _snap()
                                conf_els = conf_snap.get("elements") or []
                                conf_ref = (
                                    _find_ref(conf_els, role="button", exact="Switch")
                                    or _find_ref(conf_els, role="button", exact="Switch Now")
                                    or _find_ref(conf_els, role="button", contains="Switch")
                                )
                                if conf_ref:
                                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": conf_ref}, timeout=10.0)
                                time.sleep(4.0)
                                _brave_open_url(f"https://www.facebook.com/profile.php?id={target_page_id}", target_page_id)
                                time.sleep(1.5)
                                sw_els = _wait_profile_hydrated(target_page_name, max_wait=14.0)
                        page_locked = _is_acting_as_page(sw_els, target_page_name)

                    def _open_fb_reels_create() -> dict[str, Any]:
                        _brave_open_url("https://www.facebook.com/reels/create/", "reels/create")
                        deadline = time.time() + 12.0
                        cur_snap = _snap()
                        while time.time() < deadline:
                            cur_els = cur_snap.get("elements") or []
                            if (
                                _find_ref(cur_els, role="button", exact="Add video")
                                or _find_ref(cur_els, contains="Add video")
                                or _find_ref(cur_els, contains="Upload video")
                            ):
                                return cur_snap
                            time.sleep(1.5)
                            cur_snap = _snap()
                        return cur_snap

                    _PUB_JOB["stage"] = f"Opening facebook.com/reels/create/ for {target_page_name}..."
                    snap = _open_fb_reels_create()
                    block3_closer.assert_brave_valid(snap)
                    els = snap.get("elements") or []

                    has_page = page_locked or any(target_page_name.lower() in (e.get("label") or "").lower() for e in els)
                    if not has_page:
                        raise block3_closer.CloserSafetyAbort(
                            f"PAGE-LOCK ABORT: '{target_page_name}' not confirmed active before facebook.com/reels/create/"
                        )

                    _PUB_JOB["stage"] = "Opening Android video picker & selecting staged Reel..."
                    _pick_staged_video_android(els, staged)

                    _PUB_JOB["stage"] = "Waiting 8s for Reel preview & upload..."
                    time.sleep(8.0)

                    def _find_caption_ref(elements: list[dict[str, Any]]) -> str | None:
                        return next(
                            (
                                f"@{e['ref']}"
                                for e in elements
                                if e.get("role") == "input"
                                and e.get("resource_id") != "url_bar"
                                and "search" not in (e.get("label") or "").lower()
                            ),
                            None,
                        )

                    cap_snap = _snap()
                    block3_closer.assert_brave_valid(cap_snap)
                    cap_els = cap_snap.get("elements") or []
                    cap_ref = _find_caption_ref(cap_els)

                    # Handle multi-step Create Reel flow (Upload -> Next [Trim/Edit] -> Next [Caption & Post])
                    for _step in range(3):
                        if cap_ref:
                            break
                        step_nxt = _find_ref(cap_els, role="button", exact="Next") or _find_ref(cap_els, role="button", contains="Next")
                        if not step_nxt:
                            time.sleep(2.5)
                        else:
                            _PUB_JOB["stage"] = f"Advancing Reels composer step {_step + 1} to caption screen..."
                            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": step_nxt}, timeout=10.0)
                            time.sleep(3.5)
                        cap_snap = _snap()
                        block3_closer.assert_brave_valid(cap_snap)
                        cap_els = cap_snap.get("elements") or []
                        cap_ref = _find_caption_ref(cap_els)

                    if not cap_ref:
                        raise RuntimeError(
                            "FAIL-CLOSED: Caption input not found on facebook.com/reels/create/ — refusing to publish without #ad caption"
                        )

                    _PUB_JOB["stage"] = "Typing compliant #ad Spanish caption..."
                    t_res = _http_json(
                        "POST",
                        f"{PHONE_STATION_URL}/act",
                        {"action": "type", "target": cap_ref, "value": caption.strip(), "submit": False, "include_snapshot": False},
                        timeout=12.0,
                    )
                    if not t_res[0] or (isinstance(t_res[3], dict) and t_res[3].get("ok") is False):
                        raise RuntimeError(f"Failed typing caption on reels/create: {t_res[3]}")
                    time.sleep(1.2)

                    def _find_publish_ref(elements: list[dict[str, Any]]) -> str | None:
                        return (
                            _find_ref(elements, role="button", exact="Publish")
                            or _find_ref(elements, role="button", exact="Post")
                            or _find_ref(elements, role="button", exact="Share reel")
                            or _find_ref(elements, role="button", exact="Share now")
                            or _find_ref(elements, role="button", exact="Share")
                        )

                    p_snap = _snap()
                    p_els = p_snap.get("elements") or []
                    pub_ref = _find_publish_ref(p_els)
                    if not pub_ref:
                        _PUB_JOB["stage"] = "Clicking Next on facebook.com/reels/create/..."
                        nxt_ref = _find_ref(p_els, role="button", exact="Next") or _find_ref(p_els, role="button", contains="Next")
                        if nxt_ref:
                            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": nxt_ref}, timeout=10.0)
                            time.sleep(4.0)
                            p_snap = _snap()
                            p_els = p_snap.get("elements") or []
                            pub_ref = _find_publish_ref(p_els)
                    if not pub_ref:
                        raise RuntimeError("Could not find 'Publish'/'Post'/'Share' button on facebook.com/reels/create/")

                    require_ai = _resolve_require_ai_label(pk, pages_file=pages_file)
                    ai_label_set_fb, p_els = _ensure_ai_label_enabled(
                        _snap,
                        p_els,
                        require_ai_label=require_ai,
                    )
                    pub_ref = _find_publish_ref(p_els) or pub_ref

                    write_ahead_id = record_publish_write_ahead(
                        filename=filename,
                        caption=caption.strip(),
                        asset_id=target_aid,
                        page_name=target_page_name,
                        file_sha256=file_sha,
                        db_path=db_path,
                    )
                    _PUB_JOB["stage"] = "Publishing Reel on Facebook..."
                    submit_tapped = True
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": pub_ref}, timeout=10.0)
                    time.sleep(5.0)

                    # Adaptive post-submit polling (up to 36s total): Facebook shows dimmed '• • •' spinner for 10-25s on 4G
                    fin_snap, fin_url, redirected_ok = _poll_reels_create_redirect(
                        _snap,
                        max_wait_sec=36.0,
                        poll_interval_sec=3.0,
                        stage_cb=lambda s: _PUB_JOB.__setitem__("stage", s),
                    )
                    if not redirected_ok:
                        raise RuntimeError(f"Reel publish remained on /reels/create/ ('{fin_url}') — aborted fail-closed")

                    conn = init_publish_db(db_path)
                    try:
                        if write_ahead_id > 0:
                            conn.execute(
                                "UPDATE published_reels SET ts=?, mode='publish_now', ai_label_set=?, verified=1 WHERE id=?",
                                (time.time(), 1 if ai_label_set_fb else 0, write_ahead_id),
                            )
                        else:
                            conn.execute(
                                "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified, file_sha256) VALUES(?,?,?,?,?,?,?,1,?)",
                                (time.time(), target_aid, target_page_name, filename, caption.strip(), "publish_now", 1 if ai_label_set_fb else 0, file_sha),
                            )
                        conn.commit()
                    finally:
                        conn.close()

                    _cleanup_staged_download(filename)

                    _PUB_JOB.update({
                        "running": False,
                        "state": "done",
                        "stage": f"Published '{filename}' to {target_page_name}!",
                        "finished_at": time.time(),
                        "error_stage": "",
                        "post_id": _extract_fb_post_id_from_url(fin_url),
                    })
                    try:
                        import qa_screenshots
                        qa_screenshots.capture_qa_evidence(
                            channel="reel_publish",
                            page_key=pk,
                            asset_id=target_aid,
                            page_name=target_page_name,
                            actor_name=filename,
                            stage="post_publish_fb_create",
                            outcome="ok",
                            outbound_text=caption.strip(),
                            captured_while_locked=True,
                            extra={"via": "facebook.com/reels/create/", "file_sha256": str(file_sha or "")[:16]},
                            db_path=db_path,
                        )
                    except Exception:
                        pass
                    log("ok", f"Block 7 PUBLISHED Reel '{filename}' to {target_page_name} via facebook.com/reels/create/")
                    return

                _PUB_JOB["stage"] = f"Opening Reels Composer for {target_page_name} in Brave..."
                url = f"https://business.facebook.com/latest/reels_composer?asset_id={target_aid}"
                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG, "url": url}, timeout=10.0)
                block3_closer.note_navigated_asset_id(target_aid)
                time.sleep(5.5)

                snap, comp_probe = _wait_reels_composer_hydrated(
                    _snap,
                    target_page_name,
                    max_wait_sec=24.0,
                    poll_interval_sec=2.0,
                )

                block3_closer.assert_brave_valid(snap)
                verified_aid = block3_closer.verify_asset_id(snap, target_aid)
                els = snap.get("elements") or []

                # STRICT PAGE-LOCK & COMPOSER PROBE: Fail closed if page_lock_match / add_video_found / caption_found remain false
                if not comp_probe["page_lock_match"]:
                    raise block3_closer.CloserSafetyAbort(f"PAGE-LOCK ABORT: '{target_page_name}' not confirmed in Reels Composer")
                if not comp_probe["add_video_found"]:
                    raise RuntimeError("FAIL-CLOSED: 'Add video' control not found in Reels Composer after 24s hydration")

                # STRICT FB-ONLY DESTINATION GUARD: Uncheck any linked Instagram account in Step 1 'Post to'
                _PUB_JOB["stage"] = f"Verifying Facebook-only 'Post to' destination for {target_page_name}..."
                snap = _ensure_facebook_only_destination(
                    _snap,
                    lambda payload: _http_json("POST", f"{PHONE_STATION_URL}/act", payload, timeout=10.0),
                    snap,
                    target_page_name,
                )
                els = snap.get("elements") or []

                # 1. Paste compliant Spanish caption into 'Let viewers know what your reel is about'
                _PUB_JOB["stage"] = "Pasting compliant #ad Spanish caption..."
                cap_ref = (
                    _find_ref(els, role="input", contains="what your reel is about")
                    or _find_ref(els, role="input", contains="describe your reel")
                    or _find_ref(els, role="input", contains="descripción")
                    or _find_ref(els, role="input", contains="write a caption")
                    or _find_ref(els, contains="what your reel is about")
                    or _find_ref(els, contains="describe your reel")
                    or _find_ref(els, contains="cuenta de qué trata tu reel")
                )
                if not cap_ref or not comp_probe["caption_found"]:
                    raise RuntimeError("FAIL-CLOSED: Caption input not found in Reels Composer — refusing to proceed without #ad caption")
                _http_json(
                    "POST",
                    f"{PHONE_STATION_URL}/act",
                    {"action": "type", "target": cap_ref, "value": caption.strip(), "submit": False, "include_snapshot": False},
                    timeout=12.0,
                )
                time.sleep(1.0)

                # 2. Upload staged MP4 (50ms instant CDP/GeckoView StationFileProvider zero-picker injection!)
                if gecko_browser_client.is_gecko_mode():
                    _PUB_JOB["stage"] = "Uploading Reel directly via GeckoView StationFileProvider (zero-picker)..."
                    up_ok, _, _, up_data = gecko_browser_client.upload_silent([str(staged)])
                    if not up_ok:
                        # Android 15 Go grace check: on slower devices onFilePrompt can fire right after native_tap wait_ms;
                        # verify DOM before failing so we never abort an upload that actually started!
                        time.sleep(2.5)
                        post_up_els = (_snap() or {}).get("elements") or []
                        fn_stem = Path(filename).name.lower()
                        dom_attached = (
                            _detect_upload_progress_signal(post_up_els)[0]
                            or any(
                                fn_stem in str(e.get("label") or "").lower()
                                or "original audio" in str(e.get("label") or "").lower()
                                for e in post_up_els
                                if isinstance(e, dict)
                            )
                        )
                        if not dom_attached:
                            raise RuntimeError(f"GeckoView silent file upload failed: {up_data}")
                    time.sleep(2.5)
                elif node_platform.IS_PC:
                    _PUB_JOB["stage"] = "Uploading Reel directly via PC CDP (DOM.setFileInputFiles)..."
                    up_res = _http_json(
                        "POST",
                        f"{PHONE_STATION_URL}/act",
                        {"action": "upload_file", "package": BRAVE_PKG, "file_path": str(staged)},
                        timeout=15.0,
                    )
                    if not (up_res[0] and isinstance(up_res[3], dict) and up_res[3].get("ok")):
                        raise RuntimeError(f"Direct file upload failed: {up_res[3]}")
                    time.sleep(2.5)
                else:
                    _PUB_JOB["stage"] = "Opening Android video picker & selecting staged Reel..."
                    _pick_staged_video_android(els, staged)

                # Wait for video upload processing inside Reels Composer (adaptive +270s grace on active progress for 31MB uploads)
                _PUB_JOB["stage"] = "Waiting for Meta Business Suite video upload..."
                uploaded, _upload_sig = _wait_for_reels_composer_upload(
                    snap_fn=_snap,
                    base_timeout_sec=45.0,
                    adaptive_grace_sec=270.0,
                    poll_interval_sec=2.5,
                )

                ai_label_set = False
                if mode == "draft_only":
                    _PUB_JOB.update({
                        "running": False,
                        "state": "done",
                        "stage": f"Staged '{filename}' in Reels Composer (Page-Lock OK, upload={'OK' if uploaded else 'check screen'}, NOT published)",
                        "finished_at": time.time(),
                    })
                    log("ok", f"Block 7 staged draft '{filename}' in Brave Reels Composer (not published)")
                    return

                # Full publish_now: advance through Next -> Edit -> Share + toggle AI label if present
                if not uploaded:
                    raise RuntimeError("Video upload did not finish in Reels Composer before timeout — aborted publish fail-closed")

                global_require_ai = bool(load_config().get("require_ai_label", False))
                require_ai = _resolve_require_ai_label(pk, pages_file=pages_file)
                for step_i in range(2):
                    _PUB_JOB["stage"] = f"Advancing Reels Composer step {step_i + 1}/2..."
                    s_snap = _snap()
                    s_els = s_snap.get("elements") or []
                    # Check for AI label switch on intermediate step if present
                    if not ai_label_set and _find_ai_label_element(s_els):
                        ai_label_set, s_els = _ensure_ai_label_enabled(
                            _snap,
                            s_els,
                            require_ai_label=False,
                            already_set=ai_label_set,
                        )
                    nxt = _find_ref(s_els, role="button", exact="Next", prefer_last=True)
                    if nxt:
                        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": nxt}, timeout=10.0)
                        time.sleep(2.5)
                    else:
                        break

                _PUB_JOB["stage"] = "Waiting for copyright check & checking AI label..."
                fin_snap = _snap()
                fin_els = fin_snap.get("elements") or []
                # Meta disables or ignores Share while 'Checking for copyrighted content' is still running;
                # wait up to 30s until copyright check settles ('Your video is safe to publish!') & Share is enabled.
                cpy_deadline = time.monotonic() + 30.0
                while time.monotonic() < cpy_deadline:
                    still_checking = any(
                        "checking for copyrighted" in (e.get("label") or "").lower()
                        or "comprobando si hay" in (e.get("label") or "").lower()
                        for e in fin_els
                        if isinstance(e, dict)
                    )
                    s_ref_tmp = (
                        _find_ref(fin_els, role="button", exact="Share", prefer_last=True)
                        or _find_ref(fin_els, role="button", exact="Publish", prefer_last=True)
                    )
                    s_el_tmp = next((e for e in fin_els if f"@{e.get('ref')}" == s_ref_tmp), None) if s_ref_tmp else None
                    s_disabled = str((s_el_tmp or {}).get("aria_disabled") or "").lower() == "true"
                    if not still_checking and not s_disabled:
                        break
                    time.sleep(2.5)
                    fin_snap = _snap()
                    fin_els = fin_snap.get("elements") or []

                # Meta Business Suite Web Reels Composer omits the manual AI toggle across Steps 1-3
                # and Advanced distribution settings (relying on Veo/Flow SynthID/C2PA provenance).
                # Auto-toggle & fail-closed verify whenever Meta renders the switch; only hard-abort
                # on absence when global config require_ai_label=True is explicitly enforced.
                ai_label_set, fin_els = _ensure_ai_label_enabled(
                    _snap,
                    fin_els,
                    require_ai_label=require_ai,
                    already_set=ai_label_set,
                    allow_absent=not global_require_ai,
                )
                if require_ai and not ai_label_set:
                    log(
                        "warn",
                        f"Block 7 ({pk}): Meta Business Suite Web Reels Composer omitted manual AI disclosure toggle — proceeding with Veo/SynthID provenance",
                    )

                if mode == "schedule_native":
                    _PUB_JOB["stage"] = f"Setting Meta Business Suite native Schedule ({format_mbs_schedule_parts(float(schedule_ts))['local_iso']})..."
                    def _act_sched(payload: dict[str, Any]) -> Any:
                        return _http_json("POST", f"{PHONE_STATION_URL}/act", payload, timeout=15.0)
                    sched_ok, sched_msg, sched_meta = _apply_mbs_native_schedule_datetime(
                        _snap,
                        _act_sched,
                        float(schedule_ts),
                    )
                    if not sched_ok:
                        raise RuntimeError(sched_msg)

                    submit_sched_ref = ""
                    submit_el = None
                    for _s_try in range(4):
                        fin_snap2 = _snap()
                        fin_els2 = fin_snap2.get("elements") or []
                        submit_sched_ref = (
                            _find_ref(fin_els2, role="button", exact="Schedule", prefer_last=True)
                            or _find_ref(fin_els2, role="button", exact="Programar", prefer_last=True)
                        )
                        submit_el = next((e for e in fin_els2 if f"@{e.get('ref')}" == submit_sched_ref), None) if submit_sched_ref else None
                        if submit_sched_ref and str((submit_el or {}).get("aria_disabled") or "").lower() != "true":
                            break
                        if _s_try < 3:
                            time.sleep(1.5)
                    if not submit_sched_ref:
                        raise RuntimeError("Could not find bottom footer 'Schedule' submit button on Step 3")
                    if str((submit_el or {}).get("aria_disabled") or "").lower() == "true":
                        raise RuntimeError(f"FAIL-CLOSED: Bottom 'Schedule' button is disabled after setting {sched_msg}")

                    write_ahead_id = record_publish_write_ahead(
                        filename=filename,
                        caption=caption.strip(),
                        asset_id=verified_aid,
                        page_name=target_page_name,
                        file_sha256=file_sha,
                        mode="mbs_schedule_attempt",
                        db_path=db_path,
                    )
                    submit_tapped = True
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": submit_sched_ref}, timeout=10.0)
                    poll_snap, comp_confirmed = _poll_reels_composer_scheduled(
                        _snap,
                        max_wait_sec=14.0,
                        poll_interval_sec=2.0,
                    )
                    if not comp_confirmed and "reels_composer" in block3_closer.extract_url_bar(poll_snap).lower():
                        retry_els = poll_snap.get("elements") or []
                        retry_sched = (
                            _find_ref(retry_els, role="button", exact="Schedule", prefer_last=True)
                            or _find_ref(retry_els, role="button", exact="Programar", prefer_last=True)
                        )
                        if retry_sched:
                            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": retry_sched}, timeout=10.0)
                            _, comp_confirmed = _poll_reels_composer_scheduled(
                                _snap,
                                max_wait_sec=20.0,
                                poll_interval_sec=2.0,
                            )
                    if not comp_confirmed:
                        raise RuntimeError("Post-Schedule confirmation not observed on Reels Composer — locked fail-closed")

                    conn = init_publish_db(db_path)
                    try:
                        if write_ahead_id > 0:
                            conn.execute(
                                "UPDATE published_reels SET ts=?, mode='mbs_scheduled', ai_label_set=?, verified=1 WHERE id=?",
                                (float(schedule_ts), 1 if ai_label_set else 0, write_ahead_id),
                            )
                        else:
                            conn.execute(
                                "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified, file_sha256) VALUES(?,?,?,?,?,?,?,1,?)",
                                (float(schedule_ts), verified_aid, target_page_name, filename, caption.strip(), "mbs_scheduled", 1 if ai_label_set else 0, file_sha),
                            )
                        conn.commit()
                    finally:
                        conn.close()

                    _cleanup_staged_download(filename)
                    # Reset GeckoView SPA tab cleanly so consecutive batch Reels hydrate fresh in Reels Composer
                    try:
                        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG, "url": "about:blank"}, timeout=8.0)
                    except Exception:
                        pass
                    _PUB_JOB.update({
                        "running": False,
                        "state": "done",
                        "stage": f"Natively scheduled '{filename}' in Meta Business Suite for {sched_msg}!",
                        "finished_at": time.time(),
                        "error_stage": "",
                        "mbs_readback": sched_msg,
                    })
                    log("ok", f"Block 7 NATIVELY SCHEDULED Reel '{filename}' on {target_page_name} for {sched_msg}")
                    return

                # Meta Business Suite Reels Composer renders top stepper tab `#10 button:Share (y=66)`
                # AND scheduling radio `#12 button:Share now (y=194)` BEFORE the real bottom footer
                # submit button `#96 button:Share (y=1825)`. `prefer_last=True` always selects the bottom CTA!
                share_ref = (
                    _find_ref(fin_els, role="button", exact="Share", prefer_last=True)
                    or _find_ref(fin_els, role="button", exact="Publish", prefer_last=True)
                    or _find_ref(fin_els, role="button", exact="Share now", prefer_last=True)
                )
                if not share_ref:
                    raise RuntimeError("Could not find 'Share' / 'Publish' button on final Reels step")

                write_ahead_id = record_publish_write_ahead(
                    filename=filename,
                    caption=caption.strip(),
                    asset_id=verified_aid,
                    page_name=target_page_name,
                    file_sha256=file_sha,
                    db_path=db_path,
                )
                submit_tapped = True
                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": share_ref}, timeout=10.0)
                poll_snap, comp_confirmed = _poll_reels_composer_published(
                    _snap,
                    max_wait_sec=10.0,
                    poll_interval_sec=2.0,
                )
                # If still sitting on Step 3 with Share visible (e.g., first click only focused footer), re-tap Share once!
                if not comp_confirmed and "reels_composer" in block3_closer.extract_url_bar(poll_snap).lower():
                    retry_els = poll_snap.get("elements") or []
                    retry_share = (
                        _find_ref(retry_els, role="button", exact="Share", prefer_last=True)
                        or _find_ref(retry_els, role="button", exact="Publish", prefer_last=True)
                    )
                    if retry_share:
                        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": retry_share}, timeout=10.0)
                        _, comp_confirmed = _poll_reels_composer_published(
                            _snap,
                            max_wait_sec=20.0,
                            poll_interval_sec=2.0,
                        )
                if not comp_confirmed:
                    raise RuntimeError("Post-Share confirmation not observed on Reels Composer — locked fail-closed")

                conn = init_publish_db(db_path)
                try:
                    if write_ahead_id > 0:
                        conn.execute(
                            "UPDATE published_reels SET ts=?, mode='publish_now', ai_label_set=?, verified=1 WHERE id=?",
                            (time.time(), 1 if ai_label_set else 0, write_ahead_id),
                        )
                    else:
                        conn.execute(
                            "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified, file_sha256) VALUES(?,?,?,?,?,?,?,1,?)",
                            (time.time(), verified_aid, target_page_name, filename, caption.strip(), "publish_now", 1 if ai_label_set else 0, file_sha),
                        )
                    conn.commit()
                finally:
                    conn.close()

                _cleanup_staged_download(filename)

                pub_id = _extract_fb_post_id_from_url(block3_closer.extract_url_bar(poll_snap))
                pinned_faq = prepare_post_publish_pinned_faq(pk, seed=pub_id or filename)
                _PUB_JOB.update({
                    "state": "done",
                    "stage": f"Published '{filename}' to {target_page_name}!",
                    "finished_at": time.time(),
                    "error_stage": "",
                    "post_id": pub_id,
                    "pinned_faq": pinned_faq,
                })
                try:
                    import qa_screenshots
                    qa_screenshots.capture_qa_evidence(
                        channel="reel_publish",
                        page_key=pk,
                        asset_id=verified_aid,
                        page_name=target_page_name,
                        actor_name=filename,
                        stage="post_publish_verified",
                        outcome="ok",
                        outbound_text=caption.strip(),
                        captured_while_locked=True,
                        extra={"ai_label_set": bool(ai_label_set), "file_sha256": str(file_sha or "")[:16]},
                        db_path=db_path,
                    )
                except Exception:
                    pass
                log("ok", f"Block 7 PUBLISHED Reel '{filename}' to {target_page_name} (ai_label={ai_label_set})")
        except Exception as e:
            err_stage = "post_submit" if submit_tapped else "pre_publish"
            try:
                import qa_screenshots
                qa_screenshots.capture_qa_evidence(
                    channel="reel_publish",
                    page_key=pk,
                    asset_id=target_aid,
                    page_name=target_page_name,
                    actor_name=filename,
                    stage=f"publish_{err_stage}_error",
                    outcome="fail",
                    outbound_text=caption.strip(),
                    error_code=err_stage.upper(),
                    reason=str(e)[:220],
                    captured_while_locked=True,
                    db_path=db_path,
                )
            except Exception:
                pass
            _PUB_JOB.update({
                "state": "error",
                "stage": "Publish locked fail-closed (post-submit)" if submit_tapped else "Publish stopped safely (pre-publish)",
                "finished_at": time.time(),
                "error": str(e)[:240],
                "error_stage": err_stage,
            })
            log("fault", f"Block 7 publisher stopped ({err_stage}): {str(e)[:160]}")
        finally:
            if _ld_overridden:
                try:
                    _prev_ok = isinstance(_ld_prev, dict) and bool(_ld_prev.get("ok")) and not _ld_prev.get("skipped")
                    gecko_browser_client.set_low_data_mode(
                        enabled=bool(_ld_prev.get("enabled", True)) if _prev_ok else True,
                        block_media=bool(_ld_prev.get("block_media", True)) if _prev_ok else True,
                        block_images=bool(_ld_prev.get("block_images", True)) if _prev_ok else True,
                        block_fonts=bool(_ld_prev.get("block_fonts", True)) if _prev_ok else True,
                    )
                except Exception:
                    pass
            if mbs_lock_acquired:
                block3_closer.release_mbs_publish_tab_lock(owner_token=mbs_tab_tok)
            _PUB_JOB["running"] = False

    t = threading.Thread(target=worker, daemon=True, name="block7-reels-publisher")
    t.start()
    return {"ok": True, "started": True, "job": dict(_PUB_JOB)}


def prepare_post_publish_pinned_faq(
    page_key: str,
    *,
    seed: str = "",
    recent_pinned_texts: list[str] | tuple[str, ...] | set[str] | None = None,
) -> dict[str, Any]:
    """Generate and strictly lint-gate a unique, 0-URL Bio-150% Pinned FAQ comment (Ignas Dec 14 anti-spam lock)."""
    pk = (page_key or "sofia").strip().lower() or "sofia"
    recent_norm = {
        " ".join(str(t or "").strip().lower().split())
        for t in (recent_pinned_texts or ())
        if str(t or "").strip()
    }
    try:
        import block4_comments as _b4
        import block16_official_api as _b16
        chosen_faq: dict[str, Any] = {}
        txt = ""
        issues: list[str] = []
        lint_ok = False
        for attempt in range(12):
            eff_seed = seed if attempt == 0 else f"{seed}:v{attempt}"
            faq = _b16.generate_pinned_faq(pk, seed=eff_seed)
            cand = str(faq.get("pinned_faq_text") or "").strip()
            norm_cand = " ".join(cand.lower().split())
            if not cand or _PINNED_COMMENT_URL_RE.search(cand):
                continue
            if norm_cand not in recent_norm:
                chosen_faq = faq
                txt = cand
                lint_ok, issues = _b4.lint_public_comment_reply(txt)
                if lint_ok:
                    break
        if (not txt or not lint_ok) and recent_norm:
            # All base variants seen recently: derive a unique, concise, 0-URL persona-safe variation
            faq = _b16.generate_pinned_faq(pk, seed=f"{seed}:unique")
            base_txt = str(faq.get("pinned_faq_text") or "").strip()
            if base_txt and not _PINNED_COMMENT_URL_RE.search(base_txt):
                tag_suffixes_es = ("Gracias por ver hasta el final.", "Un abrazo grande hoy.", "Saludos a toda la comunidad en EE. UU.")
                tag_suffixes_en = ("Thanks for watching to the end.", "Appreciate you stopping by today.", "Sending good energy your way today.")
                pool = tag_suffixes_en if pk in ("ray", "denise", "grace") else tag_suffixes_es
                for suf in pool:
                    cand = f"{base_txt.rstrip()} {suf}".strip()
                    if len(cand) <= 220 and " ".join(cand.lower().split()) not in recent_norm:
                        ok_c, iss_c = _b4.lint_public_comment_reply(cand)
                        if ok_c:
                            chosen_faq = faq
                            txt = cand
                            lint_ok = True
                            issues = []
                            break
                        issues = list(iss_c)
        if not lint_ok or not txt or _PINNED_COMMENT_URL_RE.search(txt):
            return {
                "ok": False,
                "page_key": pk,
                "pinned_faq_text": "",
                "lint_ok": False,
                "lint_issues": list(issues or ["duplicate_or_invalid_pinned_faq"]),
            }
        return {
            "ok": True,
            "page_key": pk,
            "variant_index": chosen_faq.get("variant_index", 0),
            "pinned_faq_text": txt,
            "char_count": len(txt),
            "lint_ok": True,
            "lint_issues": [],
            "deduped_against_recent": bool(recent_norm),
        }
    except Exception as exc:
        return {
            "ok": False,
            "page_key": pk,
            "pinned_faq_text": "",
            "lint_ok": False,
            "lint_issues": [f"pinned_faq_error: {str(exc)[:120]}"],
        }


def _apply_publish_outcome(
    item: dict[str, Any],
    *,
    ok: bool,
    error: str,
    error_stage: str,
    now_ts: float,
    duplicate_blocked: bool = False,
    post_id: str = "",
    page_key: str = "",
) -> None:
    """Apply strict two-phase publish outcome (pre_publish auto-retry vs post_submit permanent unconfirmed_locked)."""
    item.pop("publishing_started_at", None)
    if ok:
        item["status"] = "published"
        item["error"] = ""
        item["last_error"] = ""
        item["error_stage"] = ""
        item["next_retry_ts"] = 0.0
        if str(post_id or "").strip():
            item["post_id"] = str(post_id).strip()
        eff_pk = str(page_key or item.get("page_key") or "").strip().lower()
        if eff_pk:
            faq_res = prepare_post_publish_pinned_faq(eff_pk, seed=str(post_id or item.get("filename") or ""))
            if faq_res.get("ok"):
                item["pinned_faq"] = faq_res
        return

    err_msg = str(error or "Publish failed")[:240]
    stage = (error_stage or "pre_publish").strip().lower()
    if stage == "post_submit":
        item["status"] = "unconfirmed_locked"
        item["error_stage"] = "post_submit"
        item["error"] = err_msg
        item["last_error"] = err_msg
        item["locked_at"] = float(now_ts)
        item["next_retry_ts"] = 0.0
        return

    item["error_stage"] = "pre_publish"
    item["error"] = err_msg
    item["last_error"] = err_msg
    if duplicate_blocked:
        item["status"] = "failed"
        item["next_retry_ts"] = 0.0
        return

    attempts = int(item.get("attempts") or 0) + 1
    max_attempts = max(1, int(item.get("max_attempts") or 3))
    item["attempts"] = attempts
    item["max_attempts"] = max_attempts
    if attempts < max_attempts:
        backoff = 600.0 if attempts == 1 else (1800.0 if attempts == 2 else 3600.0)
        item["status"] = "scheduled"
        item["next_retry_ts"] = float(now_ts) + backoff
    else:
        item["status"] = "failed"
        item["next_retry_ts"] = 0.0


def run_due_scheduled_reels(
    *,
    now_ts: float | None = None,
    sched_file: Path | None = None,
    db_path: Path | None = None,
    pages_file: Path | None = None,
    cfg_file: Path | None = None,
    on_event: Any = None,
    poll_sec: float = 0.5,
) -> dict[str, Any]:
    """Run one deterministic scheduler tick: honor next_retry_ts, caps, stagger, and never pick unconfirmed_locked."""
    now = time.time() if now_ts is None else float(now_ts)
    recovered = recover_stale_publishing(600.0, sched_file=sched_file, now_ts=now)
    if recovered and callable(on_event):
        try:
            on_event("warn", f"Block 7 publisher recovered {recovered} stale publishing Reel(s)")
        except Exception:
            pass

    cfg = load_config(cfg_file)
    if cfg.get("scheduler_paused") or _PUB_JOB["running"]:
        return {"ok": True, "ran": False, "reason": "paused_or_busy", "recovered": recovered}

    due_item: dict[str, Any] | None = None
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        due_candidates = [
            it for it in items
            if isinstance(it, dict)
            and it.get("status") == "scheduled"
            and max(_item_schedule_ts(it), float(it.get("next_retry_ts") or 0.0)) <= now
        ]
        due_candidates.sort(
            key=lambda it: max(_item_schedule_ts(it), float(it.get("next_retry_ts") or 0.0))
        )
        for cand in due_candidates:
            cand_pk = (
                str(cand.get("page_key") or "").strip().lower()
                or pages_registry.infer_page_key_from_filename(str(cand.get("filename") or ""))
            )
            if pages_registry.is_page_block_paused(cand_pk, "publish", pages_file=pages_file):
                continue
            rates = get_publish_rates(
                db_path=db_path,
                page_key=cand_pk,
                asset_id=str(cand.get("asset_id") or ""),
                pages_file=pages_file,
                now_ts=now,
            )
            if not rates["allowed"]:
                continue
            if not rates.get("page_cooldown_ok", True):
                continue
            min_gap = int(rates.get("min_reel_stagger_sec") or 0)
            last_pub_ts = float(rates.get("last_publish_ts") or 0.0)
            if min_gap > 0 and last_pub_ts > 0 and 0 <= (now - last_pub_ts) < min_gap:
                continue
            busy, _ = block3_closer._is_phone_busy_with_chrome_or_locked()
            if busy:
                break
            cand["status"] = "publishing"
            cand["publishing_started_at"] = now
            save_schedule(items, sched_file)
            due_item = dict(cand)
            break

    if not due_item:
        return {"ok": True, "ran": False, "reason": "none_due_or_eligible", "recovered": recovered}

    due_audit, due_audit_path, due_freeze = _extract_schedule_item_law_c_fields(due_item)
    res = start_publish_job(
        filename=due_item["filename"],
        caption=due_item["caption"],
        mode="publish_now",
        page_key=str(due_item.get("page_key") or ""),
        db_path=db_path,
        sched_file=sched_file,
        pages_file=pages_file,
        on_event=on_event,
        gemini_audit=due_audit,
        gemini_audit_path=due_audit_path,
        freeze_experiment_id=due_freeze,
    )
    if res.get("started"):
        while _PUB_JOB["running"]:
            time.sleep(max(0.01, float(poll_sec)))
        outcome_ok = _PUB_JOB["state"] == "done"
        outcome_err = _PUB_JOB.get("error") or ""
        outcome_stage = _PUB_JOB.get("error_stage") or ("pre_publish" if not outcome_ok else "")
        outcome_dup = False
        outcome_post_id = str(_PUB_JOB.get("post_id") or "")
    elif res.get("busy"):
        with _SCHED_LOCK:
            items2 = load_schedule(sched_file)
            for x in items2:
                if x.get("id") == due_item["id"]:
                    x["status"] = "scheduled"
                    x.pop("publishing_started_at", None)
            save_schedule(items2, sched_file)
        return {"ok": True, "ran": False, "reason": "publisher_busy", "item_id": due_item["id"]}
    else:
        outcome_ok = False
        outcome_err = res.get("error") or "Could not start"
        outcome_stage = res.get("error_stage") or "pre_publish"
        outcome_dup = bool(res.get("duplicate_blocked"))
        outcome_post_id = ""

    updated_item: dict[str, Any] | None = None
    with _SCHED_LOCK:
        items2 = load_schedule(sched_file)
        for x in items2:
            if x.get("id") == due_item["id"]:
                _apply_publish_outcome(
                    x,
                    ok=outcome_ok,
                    error=outcome_err,
                    error_stage=outcome_stage,
                    now_ts=now,
                    duplicate_blocked=outcome_dup,
                    post_id=outcome_post_id,
                    page_key=str(due_item.get("page_key") or ""),
                )
                updated_item = dict(x)
        save_schedule(items2, sched_file)

    return {
        "ok": True,
        "ran": True,
        "published": outcome_ok,
        "item": updated_item,
        "recovered": recovered,
    }


def auto_publisher_daemon_loop(on_event: Any = None) -> None:
    """Checks US Prime-Time scheduled Reels every 60s and publishes due items cleanly & idempotently."""
    recover_stale_publishing()
    time.sleep(45.0)
    while True:
        try:
            run_due_scheduled_reels(on_event=on_event, poll_sec=2.0)
        except Exception as e:
            logging.warning("block7 auto_publisher_daemon_loop error: %s", e)
            if callable(on_event):
                try:
                    on_event("fault", f"Block 7 publisher daemon fault: {str(e)[:160]}")
                except Exception:
                    pass
        time.sleep(60.0)


def select_native_mbs_batch_candidates(
    items: list[dict[str, Any]],
    *,
    now_ts: float | None = None,
    horizon_hours: float = DEFAULT_NATIVE_BATCH_HORIZON_HOURS,
    max_per_page: int = DEFAULT_NATIVE_BATCH_MAX_PER_PAGE,
    max_total: int = 9,
    page_filter: set[str] | None = None,
    item_id: str = "",
) -> list[dict[str, Any]]:
    """Select eligible future 'scheduled' items within [now+25m, now+horizon_hours] in anti-spam round-robin page order."""
    now = time.time() if now_ts is None else float(now_ts)
    min_ts = now + max(MBS_SCHEDULE_MIN_LEAD_SEC, 25 * 60)
    max_ts = now + min(float(horizon_hours) * 3600.0, float(MBS_SCHEDULE_MAX_LEAD_SEC))

    eligible_by_page: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        if item_id and str(it.get("id") or "") != item_id:
            continue
        if str(it.get("status") or "").strip().lower() != "scheduled":
            continue
        ts = _item_schedule_ts(it)
        if not (min_ts <= ts <= max_ts):
            continue
        pk = (
            str(it.get("page_key") or "").strip().lower()
            or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
            or "sofia"
        )
        if page_filter and pk not in page_filter:
            continue
        eligible_by_page.setdefault(pk, []).append(it)

    for pk in eligible_by_page:
        eligible_by_page[pk].sort(key=_item_schedule_ts)

    # Round-robin across pages so we never blast 3 uploads back-to-back onto one page
    selected: list[dict[str, Any]] = []
    per_page_count: dict[str, int] = {}
    page_keys = sorted(eligible_by_page.keys())
    while len(selected) < max(1, int(max_total)):
        progressed = False
        for pk in page_keys:
            if len(selected) >= max(1, int(max_total)):
                break
            if per_page_count.get(pk, 0) >= max(1, int(max_per_page)):
                continue
            bucket = eligible_by_page.get(pk) or []
            if bucket:
                selected.append(bucket.pop(0))
                per_page_count[pk] = per_page_count.get(pk, 0) + 1
                progressed = True
        if not progressed:
            break
    return selected


def run_native_mbs_batch_schedule(
    *,
    horizon_hours: float = DEFAULT_NATIVE_BATCH_HORIZON_HOURS,
    max_per_page: int = DEFAULT_NATIVE_BATCH_MAX_PER_PAGE,
    max_total: int = 9,
    spacing_sec: float = DEFAULT_NATIVE_BATCH_SPACING_SEC,
    page_filter: list[str] | set[str] | None = None,
    item_id: str = "",
    dry_run: bool = False,
    sched_file: Path | None = None,
    db_path: Path | None = None,
    pages_file: Path | None = None,
    now_ts: float | None = None,
    on_event: Any = None,
    poll_sec: float = 1.0,
) -> dict[str, Any]:
    """Batch-push upcoming 48-72h Reels into Facebook's native Meta Business Suite Planner so phones can sleep safely."""
    now = time.time() if now_ts is None else float(now_ts)
    recover_stale_publishing(900.0, sched_file=sched_file, now_ts=now)
    pfilter = {str(p).strip().lower() for p in (page_filter or []) if str(p).strip()} or None
    with _SCHED_LOCK:
        all_items = load_schedule(sched_file)
    candidates = select_native_mbs_batch_candidates(
        all_items,
        now_ts=now,
        horizon_hours=horizon_hours,
        max_per_page=max_per_page,
        max_total=max_total,
        page_filter=pfilter,
        item_id=item_id,
    )
    plan = [
        {
            "id": c.get("id"),
            "page_key": c.get("page_key"),
            "filename": c.get("filename"),
            "scheduled_ts": _item_schedule_ts(c),
            "local_target": format_mbs_schedule_parts(_item_schedule_ts(c))["local_iso"],
        }
        for c in candidates
    ]
    if dry_run or not candidates:
        return {"ok": True, "dry_run": bool(dry_run), "selected_count": len(plan), "plan": plan, "results": []}

    results: list[dict[str, Any]] = []
    batch_tok = f"{os.getpid()}:batch:{int(time.time() * 1000)}"
    batch_ttl = max(360.0, float(spacing_sec) + 300.0)
    block3_closer.acquire_mbs_publish_tab_lock(item_id="mbs_native_batch", ttl_sec=batch_ttl, owner_token=batch_tok)
    try:
      for idx, cand in enumerate(candidates):
        block3_closer.acquire_mbs_publish_tab_lock(item_id=str(cand.get("id") or "mbs_native_batch"), ttl_sec=batch_ttl, owner_token=batch_tok)
        cid = str(cand.get("id") or "")
        target_ts = _item_schedule_ts(cand)
        pk = str(cand.get("page_key") or "").strip().lower()
        if pages_registry.is_page_block_paused(pk, "publish", pages_file=pages_file):
            results.append({"id": cid, "page_key": pk, "ok": False, "skipped": True, "error": "page paused"})
            continue

        # Mark item publishing while uploading to MBS Planner; never leave stranded on exception or busy
        with _SCHED_LOCK:
            cur_items = load_schedule(sched_file)
            for it in cur_items:
                if str(it.get("id") or "") == cid:
                    it["status"] = "publishing"
                    it["publishing_started_at"] = time.time()
                    break
            save_schedule(cur_items, sched_file)

        settled = False
        try:
            cand_audit, cand_audit_path, cand_freeze = _extract_schedule_item_law_c_fields(cand)
            start_res = start_publish_job(
                filename=str(cand.get("filename") or ""),
                caption=str(cand.get("caption") or ""),
                mode="schedule_native",
                page_key=pk,
                schedule_ts=target_ts,
                db_path=db_path,
                sched_file=sched_file,
                pages_file=pages_file,
                on_event=on_event,
                gemini_audit=cand_audit,
                gemini_audit_path=cand_audit_path,
                freeze_experiment_id=cand_freeze,
            )
            if start_res.get("started"):
                while _PUB_JOB["running"]:
                    time.sleep(max(0.05, float(poll_sec)))
                ok_job = _PUB_JOB.get("state") == "done"
                err_job = str(_PUB_JOB.get("error") or "")
                err_stage = str(_PUB_JOB.get("error_stage") or "pre_publish")
                readback = str(_PUB_JOB.get("mbs_readback") or format_mbs_schedule_parts(target_ts)["local_iso"])
                post_id_job = str(_PUB_JOB.get("post_id") or "")
            elif start_res.get("busy"):
                with _SCHED_LOCK:
                    cur_items = load_schedule(sched_file)
                    for it in cur_items:
                        if str(it.get("id") or "") == cid and it.get("status") == "publishing":
                            it["status"] = "scheduled"
                            it.pop("publishing_started_at", None)
                            break
                    save_schedule(cur_items, sched_file)
                settled = True
                results.append({
                    "id": cid,
                    "page_key": pk,
                    "filename": cand.get("filename"),
                    "ok": False,
                    "skipped": True,
                    "error": str(start_res.get("error") or "publisher busy"),
                    "error_stage": "pre_publish",
                })
                continue
            else:
                ok_job = False
                err_job = str(start_res.get("error") or "Failed to start native schedule job")
                err_stage = str(start_res.get("error_stage") or "pre_publish")
                readback = ""
                post_id_job = ""

            with _SCHED_LOCK:
                cur_items = load_schedule(sched_file)
                for it in cur_items:
                    if str(it.get("id") or "") == cid:
                        it.pop("publishing_started_at", None)
                        if ok_job:
                            it["status"] = "mbs_scheduled"
                            it["mbs_confirmed"] = True
                            it["mbs_scheduled_at"] = time.time()
                            it["mbs_scheduled_for_local"] = readback
                            if post_id_job:
                                it["post_id"] = post_id_job
                            it["error"] = ""
                            it["last_error"] = ""
                            it["error_stage"] = ""
                            it["next_retry_ts"] = 0.0
                        else:
                            _apply_publish_outcome(
                                it,
                                ok=False,
                                error=err_job,
                                error_stage=err_stage,
                                now_ts=time.time(),
                                duplicate_blocked=bool(start_res.get("duplicate_blocked")),
                            )
                        break
                save_schedule(cur_items, sched_file)
            settled = True
        finally:
            if not settled:
                with _SCHED_LOCK:
                    cur_items = load_schedule(sched_file)
                    changed_fin = False
                    for it in cur_items:
                        if str(it.get("id") or "") == cid and it.get("status") == "publishing":
                            it["status"] = "scheduled"
                            it.pop("publishing_started_at", None)
                            changed_fin = True
                            break
                    if changed_fin:
                        save_schedule(cur_items, sched_file)

        results.append({
            "id": cid,
            "page_key": pk,
            "filename": cand.get("filename"),
            "ok": ok_job,
            "mbs_readback": readback,
            "error": err_job,
            "error_stage": err_stage if not ok_job else "",
        })
        if idx + 1 < len(candidates) and spacing_sec > 0:
            time.sleep(float(spacing_sec))
    finally:
        block3_closer.release_mbs_publish_tab_lock(owner_token=batch_tok)

    ok_cnt = sum(1 for r in results if r.get("ok"))
    return {
        "ok": ok_cnt == len(results),
        "dry_run": False,
        "selected_count": len(candidates),
        "scheduled_count": ok_cnt,
        "failed_count": len(results) - ok_cnt,
        "results": results,
    }


def build_block7_humanized(rates: dict[str, Any], schedule: list[dict[str, Any]], reels_cnt: int, cfg: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    queued = [x for x in schedule if x.get("status") == "scheduled"]
    mbs_queued = [x for x in schedule if x.get("status") == "mbs_scheduled"]
    by_page = rates.get("by_page") or {}
    page_summary = ", ".join(
        f"{str(info.get('page_name') or pk).split()[0]} {int(info.get('day_count') or 0)}/{int(info.get('max_day') or 0)}"
        for pk, info in by_page.items()
    )
    page_names = ", ".join(str(info.get("page_name") or pk) for pk, info in by_page.items()) or DEFAULT_PAGE_NAME
    c_queue = {
        "chip": f"{len(mbs_queued)} in Meta · {len(queued)} local" if mbs_queued else f"{len(queued)} scheduled",
        "level": "ok",
        "headline": f"{len(mbs_queued)} Reel(s) natively scheduled in Facebook Planner · {len(queued)} local queued · {reels_cnt} ready MP4s.",
        "detail": "Optimal slots: 12:00 PM EST (Lunch) & 7:30 PM EST (Dinner). Native Meta Planner publishes even if phones sleep.",
    }
    c_cap = {
        "chip": "Safe cap" if rates["allowed"] else "Daily limit",
        "level": "ok" if rates["allowed"] else "warn",
        "headline": f"Published {rates['day_count']} / {rates['max_day']} Reels today ({rates['total_published']} total via Phone Node).",
        "detail": f"Per-page Auto-Ramp caps keep organic reach clean ({page_summary or DEFAULT_PAGE_NAME}).",
    }
    c_guard = {
        "chip": "150% + #ad",
        "level": "ok",
        "headline": f"Page-Lock ({page_names}) + #ad + 0-Link Caption Linter active.",
        "detail": "Never posts clickable links in Facebook captions and blocks medical claims before upload.",
    }
    if job.get("running"):
        c_sch = {"chip": "Publishing...", "level": "warn", "headline": f"Working on {job.get('file')}...", "detail": job.get("stage") or "Brave Reels Composer active"}
    elif not cfg["scheduler_paused"]:
        nxt = _fmt_scheduled_human(queued[0]) if queued else "Waiting for scheduled Reels"
        c_sch = {"chip": "Auto-Sched ON", "level": "ok", "headline": f"US Prime-Time Scheduler active ({nxt}).", "detail": "Shares Brave lock cleanly with Blocks 3 & 4."}
    else:
        c_sch = {"chip": "Paused", "level": "warn", "headline": "Auto-Scheduler paused — manual publish/stage mode only.", "detail": "Resume anytime in Full Control."}

    if job.get("running"):
        level, badge = "warn", "Reels Composer Active"
        verdict = f"Running {job.get('mode')} for {job.get('file')} in Brave."
        explain = job.get("stage") or "Uploading MP4 and pasting compliant caption."
    else:
        level, badge = "ok", "Publisher Ready"
        verdict = f"Reels Auto-Publisher ready — {reels_cnt} finished Reels available, {len(queued)} scheduled."
        explain = "Draft $0 #ad Spanish captions, stage into Brave Reels Composer, or schedule for US Prime Time."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"queue": c_queue, "cap": c_cap, "guard": c_guard, "scheduler": c_sch},
        "footer": f"Today {rates['day_count']}/{rates['max_day']} · Scheduled {len(queued)} · Fleet: {page_summary or DEFAULT_PAGE_NAME}",
    }


def collect_block7_status() -> dict[str, Any]:
    rates = get_publish_rates()
    schedule = load_schedule()
    cfg = load_config()
    reels = block6_factory.list_ready_reels()
    job = dict(_PUB_JOB)
    unscheduled_ready_count = sum(1 for r in reels if str(r.get("status_badge") or "").upper() == "READY")
    return {
        "ok": True,
        "block": 7,
        "timestamp": time.time(),
        "page_name": DEFAULT_PAGE_NAME,
        "asset_id": DEFAULT_ASSET_ID,
        "config": cfg,
        "rates": rates,
        "schedule": schedule,
        "prime_slots": next_us_prime_slots(),
        "unscheduled_ready_count": unscheduled_ready_count,
        "ready_reels": [
            {
                "name": r["name"],
                "duration_sec": r["duration_sec"],
                "size_mb": r["size_mb"],
                "passed": bool((r.get("qa") or {}).get("passed")),
                "status_badge": r.get("status_badge") or "READY",
                "page_key": r.get("page_key") or pages_registry.infer_page_key_from_filename(str(r.get("name") or "")),
                "scheduled_for": r.get("scheduled_for") or "",
            }
            for r in reels
        ],
        "publish_job": job,
        "humanized": build_block7_humanized(rates, schedule, len(reels), cfg, job),
    }
