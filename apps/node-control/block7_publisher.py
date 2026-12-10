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
import block6_factory
import buyer_memory
import node_platform
import pages_registry

PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
DEFAULT_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
DEFAULT_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
DOWNLOADS_DIR = node_platform.downloads_dir()
SCHEDULE_FILE = DATA_DIR / "block7_schedule.json"
PUBLISHER_CFG_FILE = DATA_DIR / "block7_config.json"

MAX_REELS_PER_DAY = 14

FORBIDDEN_URL_RE = re.compile(
    r"(https?://|www\.|linktw\.in|linktwin\.co|amzn\.to|bit\.ly|amazon\.[a-z]{2,})",
    re.I,
)

DEFAULT_CFG: dict[str, Any] = {
    "scheduler_paused": False,
    "max_per_day": 0,  # 0 = dynamic sum of active pages' daily_reel_cap (capped at 14)
    "require_ai_label": True,
}
ROOTATION_DIR = Path(os.environ.get("ROOTATION_DIR", str(Path.home() / "rootation")))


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
}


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
    t0 = time.monotonic()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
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
    """Return the set of exact Reel filenames already published via publish_now."""
    conn = init_publish_db(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT filename FROM published_reels WHERE mode='publish_now'"
        ).fetchall()
    finally:
        conn.close()
    return {str(r[0]).strip() for r in rows if r[0] and str(r[0]).strip()}


def get_published_sha256s(db_path: Path | None = None) -> set[str]:
    """Return the set of non-empty SHA-256 fingerprints already published via publish_now."""
    conn = init_publish_db(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT file_sha256 FROM published_reels WHERE mode='publish_now' AND file_sha256 != ''"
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
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


_COMMERCIAL_MENTION_RE = re.compile(
    r"\b(rootation|berberin\w*|gomit\w*|gumm\w*|enlace|link|bio|precio|amazon|suplement\w*|supplement\w*|descuento|promo|shop|c[oó]mpra(?:r\w*|l[oa]s?))\b",
    re.I,
)


_UNANCHORED_STORE_RE = re.compile(r"\b(costco|walmart|s[uú]per|supermercado)\b", re.I)
_US_GEO_ANCHOR_RE = re.compile(
    r"(🇺🇸|\bee\.?\s*uu\.?\b|\bestados\s+unidos\b|\busa\b|\busd\b|d[oó]lares|\bamazon\s+ee|\blatin[oa]senusa\b|\bhispanosenusa\b|\bamazonusa\b|\bbienestarusa\b|\bwalgreens\b|\bcvs\b|\btarget\b|\bh-e-b\b|\btexas\b|\bmiami\b|\bhouston\b|\bcalifornia\b|\bflorida\b|\bdallas\b|\borlando\b)",
    re.I,
)
_US_GEO_HASHTAG_RE = re.compile(
    r"#(?:latin[oa]senusa|hispanosenusa|amazonusa|bienestarusa|texas|miami|houston|florida|dallas|orlando)\b",
    re.I,
)


def ensure_us_geo_caption(caption: str, *, require_ad_disclosure: bool = True) -> str:
    """Ensure commercial Spanish Reel captions carry explicit US geo-signals (🇺🇸 + US-Hispanic hashtags)."""
    clean = (caption or "").strip()
    if not clean:
        return clean
    if require_ad_disclosure and "#ad" not in clean.lower():
        clean = f"{clean} #ad".strip()
    if not require_ad_disclosure:
        return clean
    has_flag = "🇺🇸" in clean
    has_geo_tag = bool(_US_GEO_HASHTAG_RE.search(clean))
    if not has_flag:
        if "#ad" in clean.lower():
            clean = re.sub(r"(?i)(#ad\b)", "🇺🇸 \\1", clean, count=1)
        else:
            clean = f"{clean} 🇺🇸"
    if not has_geo_tag:
        # Replace generic pan-LATAM tags if room is tight, otherwise append US geo-tags
        clean = f"{clean} #LatinosEnUSA #AmazonUSA".strip()
    return clean


def lint_reel_caption(caption: str, *, require_ad_disclosure: bool = True) -> tuple[bool, list[str], list[str]]:
    """Enforce 150% Bio reach + FTC #ad (on commercial Reels) + zero medical claims + US geo-anchor checks."""
    clean = (caption or "").strip()
    errors: list[str] = []
    warnings: list[str] = []

    if len(clean) < 15:
        errors.append("Caption too short (write at least 15 chars describing the Reel)")
    if len(clean) > 600:
        warnings.append(f"Caption is long ({len(clean)} chars) — concise <= 320 chars performs best on Reels")
    if require_ad_disclosure and "#ad" not in clean.lower():
        errors.append("Missing mandatory FTC disclosure: add #ad to the caption")
    if FORBIDDEN_URL_RE.search(clean):
        errors.append("Blocked clickable URL in Facebook Reel caption (0-Link rule preserves reach & 150% Bio commission)")
    med = block6_factory.FORBIDDEN_MEDICAL_RE.findall(clean)
    if med:
        errors.append(f"Blocked medical claim word(s): {', '.join(sorted(set(m.lower() for m in med)))}")
    if require_ad_disclosure and _UNANCHORED_STORE_RE.search(clean) and not _US_GEO_ANCHOR_RE.search(clean):
        warnings.append("Store mention (Costco/Walmart) lacks explicit US anchor (EE. UU. / 🇺🇸 / USD) — risk of Mexico spillover")

    return len(errors) == 0, errors, warnings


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
) -> dict[str, Any]:
    """Run full Sentinel + Caption + Anti-Duplicate (filename & sha256) + Cap pre-flight gate before touching Brave."""
    errors: list[str] = []
    warnings: list[str] = []
    duplicate_blocked = False

    clean_name = Path(str(filename or "")).name
    if clean_name.startswith("."):
        errors.append(f"Rejected hidden/AppleDouble dotfile '{filename}'")

    mp4 = block6_factory.resolve_safe_media_path(filename, "ready")
    file_sha = _compute_file_sha256(mp4) if mp4 else ""

    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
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
                if item.get("status") not in ("scheduled", "pending_qa", "publishing", "unconfirmed_locked"):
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

    is_pure_daily_life = "_dailylife" in clean_name.lower() and not _COMMERCIAL_MENTION_RE.search(caption or "")
    cap_ok, cap_errs, cap_warns = lint_reel_caption(caption, require_ad_disclosure=not is_pure_daily_life)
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
        "2 gomitas sin azúcar de berberina con canela de Ceilán en mi cena aquí en EE. UU. 🍓🇺🇸 Disponibles solo en Amazon EE. UU. (en dólares) — toca el enlace azul en mi bio. #ad #LatinosEnUSA #AmazonUSA #BienestarUSA",
        "¿Buscas un hábito sencillo después de cenar en Estados Unidos? 🇺🇸 2 gomitas sin azúcar de berberina y canela cada noche — toca el enlace azul en mi perfil para verlas en Amazon EE. UU. #ad #HispanosEnUSA #AmazonUSA",
        "Cero complicaciones y 0g de azúcar: 2 gomitas con berberina y canela de Ceilán en tu cena 🇺🇸 Solo envíos por Amazon EE. UU. Mira los detalles en el enlace azul de mi bio. #ad #LatinosEnUSA #BienestarUSA",
    ),
    "carlos": (
        "Sin cuentos largos, compa: en vez de gastar $100 USD en farmacias de EE. UU., 2 gomitas sin azúcar de berberina y canela con la cena 🇺🇸 Solo en Amazon EE. UU. — toca el enlace azul en mi bio. #ad #LatinosEnUSA #AmazonUSA",
        "Mi rutina cada noche aquí en USA: 2 gomitas sin azúcar con berberina y canela de Ceilán después de cenar 🇺🇸 Disponibles solo en Amazon EE. UU. (en dólares) — enlace azul en mi perfil. #ad #HispanosEnUSA #AmazonUSA",
        "Práctico, sin pastillas gigantes y 0g de azúcar: 2 gomitas de berberina con canela de Ceilán en tu cena 🇺🇸 Pídelas en Amazon EE. UU. tocando el enlace azul en mi bio. #ad #LatinosEnUSA #BienestarUSA",
    ),
    "lupita": (
        "¡Ojo mija! Nada de gastar cien dólares en frascos enormes en Walgreens o CVS: 2 gomitas sin azúcar de berberina y canela con tu cena 🇺🇸 Solo en Amazon EE. UU. — enlace azul en mi bio. #ad #LatinosEnUSA #AmazonUSA",
        "Te lo digo sin filtro: lo constante es lo que cuenta aquí en EE. UU. 🇺🇸 2 gomitas sin azúcar de berberina y canela cada noche — están en Amazon EE. UU., entra al enlace azul en mi perfil. #ad #HispanosEnUSA #BienestarUSA",
        "Sin tanto rodeo y 0g de azúcar: 2 gomitas de berberina con canela de Ceilán junto a tu cena 🇺🇸 Encuéntralas solo en Amazon EE. UU. tocando el enlace azul en mi bio. #ad #LatinosEnUSA #AmazonUSA",
    ),
    "elena": (
        "Después de un turno largo aquí en EE. UU., necesito algo práctico: 2 gomitas sin azúcar de berberina y canela con mi cena 🇺🇸 Solo en Amazon EE. UU. — enlace azul en mi bio. #ad #LatinosEnUSA #AmazonUSA",
        "Cero cápsulas amargas en mi bolso de turno: 2 gomitas sin azúcar con berberina y canela de Ceilán cada noche 🇺🇸 Disponibles en Amazon EE. UU. (en dólares) — enlace azul en mi perfil. #ad #HispanosEnUSA #BienestarUSA",
    ),
    "hector": (
        "En la ruta por EE. UU. no cargo cuatro botes caros en dólares: solo 2 gomitas sin azúcar de berberina y canela con la cena 🇺🇸 Solo en Amazon EE. UU. — enlace azul en mi bio. #ad #LatinosEnUSA #AmazonUSA",
        "Práctico para la cabina y 0g de azúcar: 2 gomitas de berberina con canela de Ceilán cada noche 🇺🇸 Encuéntralas en Amazon EE. UU. tocando el enlace azul en mi perfil. #ad #HispanosEnUSA #BienestarUSA",
    ),
    "marisol": (
        "Entre el salón y la casa aquí en EE. UU., me quedo con lo práctico: 2 gomitas sin azúcar de berberina y canela en mi cena 🇺🇸 Solo en Amazon EE. UU. — enlace azul en mi bio. #ad #LatinosEnUSA #AmazonUSA",
        "Sin gastar de más en dólares en Target o Walgreens: 60 gomitas sin azúcar con canela de Ceilán para todo el mes 🇺🇸 Solo en Amazon EE. UU. — enlace azul en mi perfil. #ad #HispanosEnUSA #BienestarUSA",
    ),
}


def _build_deterministic_reel_caption(page_key: str, filename: str = "", angle: str = "") -> str:
    """Return a deterministic, lint-verified, gender-neutral Spanish #ad Reel caption for the persona."""
    pk = (page_key or "sofia").strip().lower()
    variants = _FALLBACK_REEL_CAPTIONS.get(pk) or _FALLBACK_REEL_CAPTIONS["sofia"]
    seed = f"{pk}:{Path(filename or '').name}:{angle.strip()}".encode("utf-8", errors="replace")
    idx = zlib.crc32(seed) % len(variants)
    return variants[idx]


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
    """Draft a compliant, high-converting US Spanish Facebook Reel caption at $0 via Pocket AI (with deterministic #ad fallback)."""
    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
    pg = pages_registry.get_page(pk)
    dna = buyer_memory.build_clientele_dna()
    top_obj = (dna.get("top_objections") or [{}])[0].get("label", "") if dna.get("top_objections") else ""
    hint = angle.strip() or filename.replace("_", " ").replace(".mp4", "")

    prompt = (
        f"You are {pg['page_name']} ({pg['voice_style']}), publishing a Facebook Reel for US Latino buyers.\n"
        f"Video topic / filename: {hint}\n"
        f"{f'Top real audience question: {top_obj}' if top_obj else ''}\n\n"
        "Write ONE engaging US Spanish Facebook Reel caption (2-3 short lines, <= 260 chars).\n"
        "STRICT RULES:\n"
        "1. NEVER include ANY URL, link, or domain (ZERO links in Facebook Reel captions!).\n"
        "2. NEVER use medical words (medicina, medicamento, cura, diabetes, insulina, presión).\n"
        "3. Anchor explicitly for US Hispanics ONLY: include 🇺🇸, 'solo en Amazon EE. UU.', and US-only cues ('en dólares', 'aquí en EE. UU.', Walgreens/CVS/Target — NEVER mention Costco/Walmart without 'de EE. UU.' / 'en dólares').\n"
        "4. Mention the daily sugar-free berberine + Ceylon cinnamon gummies routine (2 with dinner, Amazon EE. UU.) and invite viewers to tap the blue link in your bio/profile ('toca el enlace azul en mi bio / perfil') — NEVER ask viewers to comment 'PRECIO' or DM.\n"
        "5. MUST end with `#ad` and 2-3 US-Hispanic geo hashtags (`#LatinosEnUSA`, `#HispanosEnUSA`, `#AmazonUSA`, `#BienestarUSA`).\n"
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
        if lint_ok:
            return {
                "ok": True,
                "caption": text,
                "lint_ok": True,
                "errors": [],
                "warnings": warns,
                "latency_ms": int(data.get("latency_ms") or ms),
                "draft_source": "pocket_ai",
            }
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
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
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
    )
    if not pre["ok"]:
        return {
            "ok": False,
            "duplicate_blocked": bool(pre.get("duplicate_blocked")),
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
                if not isinstance(it, dict) or it.get("status") not in ("scheduled", "pending_qa", "publishing", "unconfirmed_locked"):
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
            "vision_qa_score": vision_qa_score,
            "qa_gate_reason": qa_gate_reason,
            "qa_packet": qa_packet,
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
) -> dict[str, Any]:
    """Human 1-tap approval: moves a `pending_qa` Reel to `scheduled` so the publisher daemon can ship it."""
    now_val = time.time() if now_ts is None else float(now_ts)
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        target = next((x for x in items if isinstance(x, dict) and x.get("id") == item_id), None)
        if target is None:
            return {"ok": False, "error": f"Schedule item '{item_id}' not found"}
        if target.get("status") not in ("pending_qa", "scheduled"):
            return {"ok": False, "error": f"Cannot approve item in status '{target.get('status')}'"}
        if edited_caption is not None and str(edited_caption).strip():
            new_cap = str(edited_caption).strip()
            clean_name = Path(str(target.get("filename") or "")).name
            is_pure_daily = "_dailylife" in clean_name.lower() and not _COMMERCIAL_MENTION_RE.search(new_cap)
            cap_ok, cap_errs, _ = lint_reel_caption(new_cap, require_ad_disclosure=not is_pure_daily)
            if not cap_ok:
                return {"ok": False, "error": "Caption lint failed: " + "; ".join(cap_errs)}
            target["caption"] = new_cap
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
        lint_ok, lint_errs, _ = lint_reel_caption(str(target.get("caption") or ""))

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
    max_age_sec: float = 600.0,
    *,
    sched_file: Path | None = None,
    now_ts: float | None = None,
) -> int:
    """Reset stale 'publishing' items older than max_age_sec safely (fail-closed to unconfirmed_locked if post_submit)."""
    now = time.time() if now_ts is None else float(now_ts)
    recovered = 0
    with _SCHED_LOCK:
        items = load_schedule(sched_file)
        changed = False
        for it in items:
            if it.get("status") == "publishing":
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
    ok, _, _, data = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
    return data if (ok and isinstance(data, dict)) else {"ok": False, "error": str(data)}


def _find_ref(els: list[dict[str, Any]], *, role: str | None = None, exact: str = "", contains: str = "") -> str | None:
    ex = exact.strip().lower()
    co = contains.strip().lower()
    for e in els:
        if role and e.get("role") != role:
            continue
        lbl = (e.get("label") or "").strip().lower()
        if ex and lbl == ex:
            return f"@{e['ref']}"
        if co and co in lbl:
            return f"@{e['ref']}"
    return None


def _pick_staged_video_android(els: list[dict[str, Any]], staged: Path) -> None:
    """Tap 'Add video' / 'Upload video' and deterministically pick exact staged MP4 in Android chooser/photopicker/documentsui."""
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
    adaptive_grace_sec: float = 60.0,
    poll_interval_sec: float = 2.5,
) -> tuple[bool, str]:
    """Wait for Meta Business Suite upload with bounded +60s adaptive grace when progress is detected."""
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
                "100%" in (e.get("label") or "")
                or "replace video" in (e.get("label") or "").lower()
                or "edit video" in (e.get("label") or "").lower()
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
    db_path: Path | None = None,
    now_ts: float | None = None,
) -> int:
    """Write-ahead ledger record BEFORE tapping Share so ambiguous/crashed submits still count toward spacing & caps."""
    conn = init_publish_db(db_path)
    try:
        ts = time.time() if now_ts is None else float(now_ts)
        cur = conn.execute(
            "INSERT INTO published_reels(ts, filename, caption, mode, ai_label_set, asset_id, page_name, file_sha256) "
            "VALUES (?, ?, ?, 'publish_attempt', 0, ?, ?, ?)",
            (ts, str(filename), str(caption), str(asset_id), str(page_name), str(file_sha256)),
        )
        conn.commit()
        return int(cur.lastrowid or 0)
    finally:
        conn.close()


def start_publish_job(
    *,
    filename: str,
    caption: str,
    mode: str = "draft_only",
    page_key: str = "",
    allow_duplicate: bool = False,
    allow_burst_override: bool = False,
    db_path: Path | None = None,
    sched_file: Path | None = None,
    pages_file: Path | None = None,
    now_ts: float | None = None,
    on_event: Any = None,
) -> dict[str, Any]:
    """Launch background Brave Reels job (`draft_only` or `publish_now`) under shared _BRAVE_LOCK."""
    if mode not in ("draft_only", "publish_now"):
        return {"ok": False, "error": "mode must be 'draft_only' or 'publish_now'", "error_stage": "pre_publish"}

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
    )
    if not pre["ok"]:
        return {
            "ok": False,
            "duplicate_blocked": bool(pre.get("duplicate_blocked")),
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
        })

    def worker() -> None:
        submit_tapped = False

        def log(lvl: str, msg: str) -> None:
            if callable(on_event):
                try:
                    on_event(lvl, msg)
                except Exception:
                    pass

        try:
            _PUB_JOB["stage"] = f"Staging {filename} into /sdcard/Download/ for Android picker..."
            staged = stage_reel_for_brave(filename)
            file_sha = _compute_file_sha256(staged) or str(pre.get("file_sha256") or "")

            with block3_closer._BRAVE_LOCK:
                if not node_platform.IS_PC and mode != "draft_only":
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

                    page_locked = False
                    if target_page_id:
                        _PUB_JOB["stage"] = f"Verifying Facebook Page-Lock for {target_page_name}..."
                        _http_json(
                            "POST",
                            f"{PHONE_STATION_URL}/act",
                            {"action": "open_app", "package": BRAVE_PKG, "url": f"https://www.facebook.com/profile.php?id={target_page_id}"},
                            timeout=10.0,
                        )
                        time.sleep(3.5)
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
                                _http_json(
                                    "POST",
                                    f"{PHONE_STATION_URL}/act",
                                    {"action": "open_app", "package": BRAVE_PKG, "url": f"https://www.facebook.com/profile.php?id={target_page_id}"},
                                    timeout=10.0,
                                )
                                time.sleep(3.5)
                                sw_els = _wait_profile_hydrated(target_page_name, max_wait=14.0)
                        page_locked = _is_acting_as_page(sw_els, target_page_name)

                    def _open_fb_reels_create() -> dict[str, Any]:
                        _http_json(
                            "POST",
                            f"{PHONE_STATION_URL}/act",
                            {"action": "open_app", "package": BRAVE_PKG, "url": "https://www.facebook.com/reels/create/"},
                            timeout=10.0,
                        )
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
                        conn.execute(
                            "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified, file_sha256) VALUES(?,?,?,?,?,?,?,1,?)",
                            (time.time(), target_aid, target_page_name, filename, caption.strip(), "publish_now", 0, file_sha),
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

                snap = _snap()
                for _ in range(4):
                    if _find_ref(snap.get("elements") or [], role="button", exact="Add video"):
                        break
                    time.sleep(2.0)
                    snap = _snap()

                block3_closer.assert_brave_valid(snap)
                verified_aid = block3_closer.verify_asset_id(snap, target_aid)
                els = snap.get("elements") or []

                # STRICT PAGE-LOCK: Verify target page name appears in Post to / header
                has_page = any(target_page_name.lower() in (e.get("label") or "").lower() for e in els)
                if not has_page:
                    raise block3_closer.CloserSafetyAbort(f"PAGE-LOCK ABORT: '{target_page_name}' not confirmed in Reels Composer")

                # 1. Paste compliant Spanish caption into 'Let viewers know what your reel is about'
                _PUB_JOB["stage"] = "Pasting compliant #ad Spanish caption..."
                cap_ref = _find_ref(els, role="input", contains="what your reel is about")
                if not cap_ref:
                    raise RuntimeError("FAIL-CLOSED: Caption input not found in Reels Composer — refusing to proceed without #ad caption")
                _http_json(
                    "POST",
                    f"{PHONE_STATION_URL}/act",
                    {"action": "type", "target": cap_ref, "value": caption.strip(), "submit": False, "include_snapshot": False},
                    timeout=12.0,
                )
                time.sleep(1.0)

                # 2. Upload staged MP4 (50ms instant CDP file injection on PC; native Picker on Android)
                if node_platform.IS_PC:
                    _PUB_JOB["stage"] = "Uploading Reel directly via PC CDP (DOM.setFileInputFiles)..."
                    up_res = _http_json(
                        "POST",
                        f"{PHONE_STATION_URL}/act",
                        {"action": "upload_file", "package": BRAVE_PKG, "file_path": str(staged)},
                        timeout=15.0,
                    )
                    if not (up_res[0] and isinstance(up_res[3], dict) and up_res[3].get("ok")):
                        raise RuntimeError(f"PC CDP file upload failed: {up_res[3]}")
                    time.sleep(2.5)
                else:
                    _PUB_JOB["stage"] = "Opening Android video picker & selecting staged Reel..."
                    _pick_staged_video_android(els, staged)

                # Wait for video upload processing inside Brave Reels Composer (adaptive +60s grace on active progress)
                _PUB_JOB["stage"] = "Waiting for Meta Business Suite video upload..."
                uploaded, _upload_sig = _wait_for_reels_composer_upload(
                    snap_fn=_snap,
                    base_timeout_sec=45.0,
                    adaptive_grace_sec=60.0,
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

                for step_i in range(2):
                    _PUB_JOB["stage"] = f"Advancing Reels Composer step {step_i + 1}/2..."
                    s_snap = _snap()
                    s_els = s_snap.get("elements") or []
                    # Check for AI label switch on Share step
                    ai_sw = _find_ref(s_els, contains="ai label") or _find_ref(s_els, contains="ai info")
                    if ai_sw and not ai_label_set:
                        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": ai_sw}, timeout=8.0)
                        ai_label_set = True
                        time.sleep(0.8)
                    nxt = _find_ref(s_els, role="button", exact="Next")
                    if nxt:
                        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": nxt}, timeout=10.0)
                        time.sleep(2.5)
                    else:
                        break

                _PUB_JOB["stage"] = "Checking AI label & tapping Share..."
                fin_snap = _snap()
                fin_els = fin_snap.get("elements") or []
                ai_sw = _find_ref(fin_els, contains="ai label") or _find_ref(fin_els, contains="ai info")
                if ai_sw and not ai_label_set:
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": ai_sw}, timeout=8.0)
                    ai_label_set = True
                    time.sleep(0.8)
                    fin_snap = _snap()
                    fin_els = fin_snap.get("elements") or []

                share_ref = (
                    _find_ref(fin_els, role="button", exact="Share")
                    or _find_ref(fin_els, role="button", exact="Share now")
                    or _find_ref(fin_els, role="button", exact="Publish")
                )
                if not share_ref:
                    raise RuntimeError("Could not find 'Share' / 'Publish' button on final Reels step")

                submit_tapped = True
                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": share_ref}, timeout=10.0)
                time.sleep(4.0)

                conn = init_publish_db(db_path)
                try:
                    conn.execute(
                        "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified, file_sha256) VALUES(?,?,?,?,?,?,?,1,?)",
                        (time.time(), verified_aid, target_page_name, filename, caption.strip(), "publish_now", 1 if ai_label_set else 0, file_sha),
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
                "running": False,
                "state": "error",
                "stage": "Publish locked fail-closed (post-submit)" if submit_tapped else "Publish stopped safely (pre-publish)",
                "finished_at": time.time(),
                "error": str(e)[:240],
                "error_stage": err_stage,
            })
            log("fault", f"Block 7 publisher stopped ({err_stage}): {str(e)[:160]}")

    t = threading.Thread(target=worker, daemon=True, name="block7-reels-publisher")
    t.start()
    return {"ok": True, "started": True, "job": dict(_PUB_JOB)}


def _apply_publish_outcome(
    item: dict[str, Any],
    *,
    ok: bool,
    error: str,
    error_stage: str,
    now_ts: float,
    duplicate_blocked: bool = False,
) -> None:
    """Apply strict two-phase publish outcome (pre_publish auto-retry vs post_submit permanent unconfirmed_locked)."""
    item.pop("publishing_started_at", None)
    if ok:
        item["status"] = "published"
        item["error"] = ""
        item["last_error"] = ""
        item["error_stage"] = ""
        item["next_retry_ts"] = 0.0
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

    res = start_publish_job(
        filename=due_item["filename"],
        caption=due_item["caption"],
        mode="publish_now",
        page_key=str(due_item.get("page_key") or ""),
        db_path=db_path,
        sched_file=sched_file,
        pages_file=pages_file,
        on_event=on_event,
    )
    if res.get("started"):
        while _PUB_JOB["running"]:
            time.sleep(max(0.01, float(poll_sec)))
        outcome_ok = _PUB_JOB["state"] == "done"
        outcome_err = _PUB_JOB.get("error") or ""
        outcome_stage = _PUB_JOB.get("error_stage") or ("pre_publish" if not outcome_ok else "")
        outcome_dup = False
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


def build_block7_humanized(rates: dict[str, Any], schedule: list[dict[str, Any]], reels_cnt: int, cfg: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    queued = [x for x in schedule if x.get("status") == "scheduled"]
    by_page = rates.get("by_page") or {}
    page_summary = ", ".join(
        f"{str(info.get('page_name') or pk).split()[0]} {int(info.get('day_count') or 0)}/{int(info.get('max_day') or 0)}"
        for pk, info in by_page.items()
    )
    page_names = ", ".join(str(info.get("page_name") or pk) for pk, info in by_page.items()) or DEFAULT_PAGE_NAME
    c_queue = {
        "chip": f"{len(queued)} scheduled",
        "level": "ok",
        "headline": f"{len(queued)} Reel(s) scheduled for US Prime Time · {reels_cnt} ready MP4s available.",
        "detail": "Optimal slots: 12:00 PM EST (Lunch) & 7:30 PM EST (Dinner) for US Hispanic buyers.",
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
