#!/usr/bin/env python3
"""
block13_profiles.py — Block 13: Character Profiles & Visual Assets Hub

Fast, non-blocking (<150ms) pure-stdlib aggregator for every managed character
page in `pages_registry` (Sofía, Carlos, Lupita, Maya), unifying:
  - Strict allowlist-validated visual asset resolution (avatar, persona, cover, jar, CTA master)
  - 5-point profile readiness & health scoring (FB ID, 150% Bio Link, Persona, CTA Master, Jar Lock)
  - Per-page DM / C2DM / Publish rate stats and LinkTw.in bio click counts
  - Ready-to-post 9:16 Reels, active Block 7 schedule entries, and recent publishes
"""
from __future__ import annotations

import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote

import block2_ai
import block3_closer
import block4_comments
import block5_links
import block6_factory
import block7_publisher
import block8_insights
import pages_registry
import peer_http

try:
    import engagement_ledger  # type: ignore[import-not-found]
except ImportError:
    engagement_ledger = None  # type: ignore[assignment]

ACCENT_MAP: dict[str, str] = {
    "sofia": "sofia",
    "carlos": "carlos",
    "lupita": "lupita",
    "maya": "maya",
    "elena": "sofia",
    "hector": "carlos",
    "marisol": "lupita",
}

ASSETS_DIR = Path(os.environ.get("ROOTATION_ASSETS_DIR", str(Path.home() / "rootation" / "assets")))
MASTERS_DIR = ASSETS_DIR / "masters"
FLOW_REF_DIR = block2_ai.FLOW_REF_DIR

_ALLOWED_KINDS = frozenset({"jar", "persona", "avatar", "cover"})
_KEY_RE = re.compile(r"^[a-z0-9_-]{1,24}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_ID_RE = re.compile(r"^\d{8,24}$")
_VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v", ".mkv"})


def _safe_existing_file(candidate: Path, allowed_root: Path) -> Path | None:
    """Resolve candidate and ensure it strictly stays inside allowed_root."""
    try:
        root_res = allowed_root.resolve()
        cand_res = candidate.resolve()
        cand_res.relative_to(root_res)
    except (OSError, ValueError):
        return None
    return cand_res if cand_res.is_file() else None


def _known_page_keys(pages_file: Path | None = None) -> set[str]:
    keys = set(ACCENT_MAP.keys()) | set(block2_ai.PERSONA_FLOW_ASSETS.keys())
    try:
        for pg in pages_registry.load_pages(pages_file):
            pk = str(pg.get("page_key") or "").strip().lower()
            if _KEY_RE.fullmatch(pk):
                keys.add(pk)
    except Exception:
        pass
    return keys


def _persona_filename_for(pk: str, pg: dict[str, Any] | None = None) -> str:
    raw = str(block2_ai.PERSONA_FLOW_ASSETS.get(pk) or (pg or {}).get("persona_asset") or "").strip()
    if not raw:
        try:
            for item in pages_registry.load_pages():
                if str(item.get("page_key") or "").strip().lower() == pk:
                    raw = str(item.get("persona_asset") or "").strip()
                    break
        except Exception:
            raw = ""
    if not raw or ".." in raw or "/" in raw or "\\" in raw or not _SAFE_FILENAME_RE.fullmatch(raw):
        return ""
    return raw


def _strip_persona_prefix(filename: str) -> str:
    for pfx in ("02_", "03_", "04_", "05_", "06_", "07_", "08_"):
        filename = filename.replace(pfx, "")
    return filename


def _local_node_identity() -> tuple[str, str]:
    try:
        import block15_account_qa
        return block15_account_qa._node_identity()
    except Exception:
        nid = (os.environ.get("NODE_CONTROL_NODE_ID") or "s20fe").strip() or "s20fe"
        lbl = (os.environ.get("NODE_CONTROL_NODE_NAME") or nid).strip() or nid
        return nid, lbl


def _find_dedicated_avatar(pk: str) -> Path | None:
    for ext in (".png", ".jpg"):
        hit = _safe_existing_file(ASSETS_DIR / f"{pk}_avatar_1080x1080{ext}", ASSETS_DIR)
        if hit is not None:
            return hit
    return None


def resolve_profile_asset(page_key: str, kind: str) -> Path | None:
    """Resolve an allowlisted profile visual asset with zero path-traversal risk."""
    pk = (page_key or "").strip().lower()
    k = (kind or "").strip().lower()
    if k not in _ALLOWED_KINDS or not _KEY_RE.fullmatch(pk):
        return None

    if k == "jar":
        if pk != "jar" and pk not in _known_page_keys():
            return None
        candidates = (
            (FLOW_REF_DIR / "01_Rootation_Jar_Official.jpg", FLOW_REF_DIR),
            (ASSETS_DIR / "Rootation_Jar_Official.jpg", ASSETS_DIR),
            (ASSETS_DIR / "AMZ_MAIN_upload.jpg", ASSETS_DIR),
        )
        for path, root in candidates:
            hit = _safe_existing_file(path, root)
            if hit is not None:
                return hit
        return None

    if pk not in _known_page_keys():
        return None

    if k == "persona":
        persona_asset = _persona_filename_for(pk)
        if not persona_asset:
            return None
        stripped = _strip_persona_prefix(persona_asset)
        for path, root in (
            (FLOW_REF_DIR / persona_asset, FLOW_REF_DIR),
            (ASSETS_DIR / stripped, ASSETS_DIR),
        ):
            hit = _safe_existing_file(path, root)
            if hit is not None:
                return hit
        return None

    if k == "avatar":
        dedicated = _find_dedicated_avatar(pk)
        if dedicated is not None:
            return dedicated
        return resolve_profile_asset(pk, "persona")

    if k == "cover":
        for ext in (".png", ".jpg"):
            hit = _safe_existing_file(ASSETS_DIR / f"{pk}_fb_cover_1640x624{ext}", ASSETS_DIR)
            if hit is not None:
                return hit
        return None

    return None


def find_cta_master(page_key: str) -> Path | None:
    """Search MASTERS_DIR for a master video matching page_key."""
    pk = (page_key or "").strip().lower()
    if not _KEY_RE.fullmatch(pk):
        return None
    if not MASTERS_DIR.is_dir():
        return None
    try:
        masters_root = MASTERS_DIR.resolve()
        matches: list[Path] = []
        for entry in MASTERS_DIR.iterdir():
            name = entry.name
            if name.startswith(".") or name.endswith(".tmp"):
                continue
            if entry.suffix.lower() not in _VIDEO_EXTS:
                continue
            if pk not in name.lower():
                continue
            safe = _safe_existing_file(entry, masters_root)
            if safe is not None:
                matches.append(safe)
        if not matches:
            return None
        matches.sort(
            key=lambda p: (
                0 if "4k" in p.name.lower() else 1,
                0 if "bio150" in p.name.lower() else 1,
                p.name.lower(),
            )
        )
        return matches[0]
    except OSError:
        return None


def _load_bio_click_map() -> dict[str, int]:
    """Read local Block 5 LinkTw.in click caches without making any network calls."""
    clicks: dict[str, int] = {}
    try:
        last_sync = block5_links._read_json(block5_links.LAST_SYNC_FILE, {})
        raw_sync = last_sync.get("linktwin_clicks") if isinstance(last_sync, dict) else None
        if isinstance(raw_sync, dict):
            meta_keys = {"_source", "plan", "period_total", "period_cap", "unlimited"}
            for k, v in raw_sync.items():
                if k not in meta_keys and isinstance(v, (int, float)):
                    clicks[str(k).strip().lower()] = int(v)
    except Exception:
        pass
    try:
        lt_cache = block5_links._read_json(block5_links.LINKTWIN_CACHE_FILE, {})
        raw_slugs = lt_cache.get("slug_clicks") if isinstance(lt_cache, dict) else None
        if isinstance(raw_slugs, dict):
            for k, v in raw_slugs.items():
                if isinstance(v, (int, float)):
                    clicks[str(k).strip().lower()] = int(v)
    except Exception:
        pass
    return clicks


def _load_published_rows() -> list[dict[str, Any]]:
    """Read recent Block 7 published_reels rows from SQLite."""
    rows_out: list[dict[str, Any]] = []
    try:
        conn = block7_publisher.init_publish_db()
        try:
            rows = conn.execute(
                "SELECT ts, asset_id, page_name, filename, caption, mode, ai_label_set "
                "FROM published_reels ORDER BY ts DESC"
            ).fetchall()
        finally:
            conn.close()
        for r in rows:
            ts = float(r[0] or 0.0)
            rows_out.append({
                "ts": ts,
                "time": time.strftime("%m-%d %H:%M", time.localtime(ts)),
                "asset_id": str(r[1] or ""),
                "page_name": str(r[2] or ""),
                "filename": str(r[3] or ""),
                "caption": str(r[4] or ""),
                "mode": str(r[5] or ""),
                "ai_label_set": bool(r[6]),
            })
    except Exception:
        pass
    return rows_out


def _build_profile_health(
    *,
    asset_id: str,
    page_id: str,
    bio_link: str,
    bio_slug: str,
    bio_clicks: int,
    bio_health_ok: bool | None = None,
    bio_health_error: str = "",
    persona_path: Path | None,
    cta_master_path: Path | None,
    jar_path: Path | None,
) -> dict[str, Any]:
    id_ok = bool(_ID_RE.fullmatch(asset_id) or _ID_RE.fullmatch(page_id))
    id_display = page_id or asset_id
    bio_url_ok = bool(bio_link.startswith(("http://", "https://")) and bio_slug)
    bio_ok = bool(bio_url_ok and (bio_health_ok is not False))
    if not bio_url_ok:
        bio_detail = "150% Bio Link not set"
    elif bio_health_ok is False:
        bio_detail = f"{bio_link} FAILED live health ({bio_health_error or 'unreachable'})"
    elif bio_health_ok is True:
        bio_detail = f"{bio_link} · {bio_clicks} clicks · Live OK"
    else:
        bio_detail = f"{bio_link} · {bio_clicks} clicks"

    checks = [
        {
            "name": "FB Page ID",
            "ok": id_ok,
            "detail": f"ID {id_display}" if id_ok else "Missing valid 8-24 digit Meta Page/Asset ID",
        },
        {
            "name": "150% Bio Link",
            "ok": bio_ok,
            "detail": bio_detail,
        },
        {
            "name": "Persona Ref",
            "ok": persona_path is not None,
            "detail": persona_path.name if persona_path is not None else "Persona image missing",
        },
        {
            "name": "CTA Master",
            "ok": cta_master_path is not None,
            "detail": cta_master_path.name if cta_master_path is not None else "No CTA master in assets/masters/",
        },
        {
            "name": "Jar Lock",
            "ok": jar_path is not None,
            "detail": jar_path.name if jar_path is not None else "01_Rootation_Jar_Official.jpg missing",
        },
    ]
    passed = sum(1 for c in checks if c["ok"])
    score = int(round(100 * passed / len(checks)))
    if score == 100:
        level = "ok"
        label = "Ready (5/5)"
    elif score >= 60:
        level = "warn"
        label = f"{passed}/{len(checks)} ready"
    else:
        level = "fault"
        label = f"{passed}/{len(checks)} ready"
    return {
        "score": score,
        "level": level,
        "label": label,
        "checks": checks,
    }


def collect_local_profiles_overview(pages_file: Path | None = None) -> dict[str, Any]:
    """Aggregate local node character profiles, assets, health checks, metrics, reels, and schedules."""
    now = time.time()
    node_id, node_label = _local_node_identity()
    pages = pages_registry.load_pages(pages_file)
    bio_click_map = _load_bio_click_map()
    jar_path = resolve_profile_asset("jar", "jar")
    jar_url = "api/v1/profiles/asset?key=jar&kind=jar" if jar_path is not None else ""

    ready_reels_raw = block6_factory.list_ready_reels()
    schedule_raw = block7_publisher.load_schedule()
    active_schedule = [it for it in schedule_raw if isinstance(it, dict) and it.get("status") == "scheduled"]
    sched_by_file: dict[str, dict[str, Any]] = {}
    for it in active_schedule:
        fn = str(it.get("filename") or "")
        if fn and fn not in sched_by_file:
            sched_by_file[fn] = it

    published_rows = _load_published_rows()
    meta_cache = block5_links._read_json(block5_links.DATA_DIR / "block8_meta_cache.json", {})
    meta_by_page = meta_cache.get("by_page") if isinstance(meta_cache.get("by_page"), dict) else {}
    last_sync = block5_links._read_json(block5_links.LAST_SYNC_FILE, {})
    lens_earnings = last_sync.get("lens_earnings") if isinstance(last_sync.get("lens_earnings"), dict) else {}
    lens_accounts = last_sync.get("lens_accounts") if isinstance(last_sync.get("lens_accounts"), dict) else {}
    ownership_raw = block5_links._read_json(block5_links.OWNERSHIP_FILE, {})
    own_links = (ownership_raw.get("links") if isinstance(ownership_raw, dict) else None) or {}
    health_cache = block5_links._read_json(block5_links.HEALTH_CACHE_FILE, {})
    health_map = (health_cache.get("results") if isinstance(health_cache, dict) else None) or {}

    dm_cache: dict[str, dict[str, Any]] = {}
    c2dm_cache: dict[str, dict[str, Any]] = {}

    profiles: list[dict[str, Any]] = []
    total_dms_today = 0
    total_c2dm_today = 0
    total_public_today = 0
    total_pub_today = 0
    total_scheduled = 0

    for pg in pages:
        pk = str(pg.get("page_key") or "sofia").strip().lower()
        page_name = str(pg.get("page_name") or pk)
        asset_id = str(pg.get("asset_id") or "").strip()
        page_id = str(pg.get("page_id") or "").strip()
        bio_link = str(pg.get("bio_link") or "").strip()
        bio_slug = block5_links.extract_slug(bio_link)
        bio_clicks = int(bio_click_map.get(bio_slug, 0)) if bio_slug else 0

        persona_path = resolve_profile_asset(pk, "persona")
        dedicated_avatar = _find_dedicated_avatar(pk)
        avatar_path = dedicated_avatar or persona_path
        cover_path = resolve_profile_asset(pk, "cover")
        cta_master_path = find_cta_master(pk)

        # Per-page Meta 28d Insights (with Day-1 real-time Amazon Lens fallback) + Lens attribution
        pm = meta_by_page.get(pk) or ({} if meta_by_page else (meta_cache if pk == "sofia" else {}))
        la = lens_accounts.get(pk) if isinstance(lens_accounts.get(pk), dict) else {}
        p_meta_views = int(pm.get("views") or 0)
        p_lens_views = int(la.get("views_30d") or 0)
        if p_meta_views == 0 and p_lens_views > 0:
            p_views = p_lens_views
            p_views_raw = f"{p_views / 1000:.1f}K" if p_views >= 1000 else str(p_views)
            p_views_source = "lens_realtime"
        else:
            p_views = p_meta_views
            p_views_raw = str(pm.get("views_raw") or "0")
            p_views_source = "meta_28d"

        eff_lim = pages_registry.get_effective_page_limits(
            pk, views_total=p_views, now_ts=now, pages_file=pages_file
        )
        daily_reel_cap = int(eff_lim["daily_reel_cap"])

        if asset_id:
            if asset_id not in dm_cache:
                dm_cache[asset_id] = block3_closer.get_rate_stats("direct_dm", asset_id=asset_id)
            if asset_id not in c2dm_cache:
                c2dm_cache[asset_id] = block4_comments.get_comment_rates(asset_id=asset_id)
            dm_stats = dm_cache[asset_id]
            c2_stats = c2dm_cache[asset_id].get("c2dm") or {}
            pub_cm_stats = c2dm_cache[asset_id].get("public_comment") or {}
        else:
            dm_stats = {"hr_count": 0, "max_hr": eff_lim["dm_hr_cap"], "day_count": 0, "max_day": eff_lim["dm_day_cap"]}
            c2_stats = {"hr_count": 0, "max_hr": eff_lim["c2dm_hr_cap"], "day_count": 0, "max_day": eff_lim["c2dm_day_cap"]}
            pub_cm_stats = {"hr_count": 0, "max_hr": eff_lim["public_hr_cap"], "day_count": 0, "max_day": eff_lim["public_day_cap"]}
        lens_sales = 0.0
        lens_orders = 0
        lens_atc = 0
        lens_clicks = 0
        for lname, earn in lens_earnings.items():
            if not isinstance(earn, dict):
                continue
            if block5_links.infer_page_key(str(lname), ownership_links=own_links) == pk:
                lens_sales += float(earn.get("sales_usd") or 0.0)
                lens_orders += int(earn.get("purchases") or 0)
                lens_atc += int(earn.get("added_to_cart") or 0)
                lens_clicks += int(earn.get("clicks") or 0)

        page_name_low = page_name.strip().lower()
        matching_pub_all = [
            row for row in published_rows
            if row["mode"] == "publish_now"
            and ((asset_id and row["asset_id"] == asset_id) or row["page_name"].strip().lower() == page_name_low)
        ]
        matching_pub_recent = [
            row for row in published_rows
            if (asset_id and row["asset_id"] == asset_id) or row["page_name"].strip().lower() == page_name_low
        ][:5]
        pub_hr = sum(1 for row in matching_pub_all if row["ts"] >= now - 3600.0)
        pub_day = sum(1 for row in matching_pub_all if row["ts"] >= now - 86400.0)

        profile_reels: list[dict[str, Any]] = []
        for r in ready_reels_raw:
            r_name = str(r.get("name") or "")
            if pages_registry.infer_page_key_from_filename(r_name) != pk:
                continue
            sched_match = sched_by_file.get(r_name)
            profile_reels.append({
                "name": r_name,
                "page_key": pk,
                "size_mb": float(r.get("size_mb") or 0.0),
                "duration_sec": float(r.get("duration_sec") or 0.0),
                "mtime_human": str(r.get("mtime_human") or ""),
                "thumb_url": f"api/v1/block6/thumb?name={quote(r_name)}",
                "scheduled": sched_match is not None,
                "scheduled_human": str(sched_match.get("scheduled_human") or "") if sched_match else "",
            })

        profile_scheduled = [
            it for it in active_schedule
            if (
                str(it.get("page_key") or "").strip().lower()
                or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
            ) == pk
        ]

        dms_day = int(dm_stats.get("day_count") or 0)
        c2dm_day = int(c2_stats.get("day_count") or 0)
        public_day = int(pub_cm_stats.get("day_count") or 0)
        total_dms_today += dms_day
        total_c2dm_today += c2dm_day
        total_public_today += public_day
        total_pub_today += pub_day
        total_scheduled += len(profile_scheduled)

        h_bio = health_map.get(bio_link) if isinstance(health_map.get(bio_link), dict) else {}
        bio_health_ok = h_bio.get("ok") if h_bio else None
        bio_health_err = str(h_bio.get("error") or "")[:80] if h_bio else ""
        health = _build_profile_health(
            asset_id=asset_id,
            page_id=page_id,
            bio_link=bio_link,
            bio_slug=bio_slug,
            bio_clicks=bio_clicks,
            bio_health_ok=bio_health_ok,
            bio_health_error=bio_health_err,
            persona_path=persona_path,
            cta_master_path=cta_master_path,
            jar_path=jar_path,
        )

        profiles.append({
            "node_id": node_id,
            "node_label": node_label,
            "is_remote": False,
            "peer_endpoint": "",
            "public_url": "",
            "page_key": pk,
            "page_name": page_name,
            "mode": str(pg.get("mode") or "exploit"),
            "enabled": bool(pg.get("enabled", False)),
            "language": str(pg.get("language") or "es-US"),
            "audience": str(pg.get("audience") or ""),
            "voice_style": str(pg.get("voice_style") or ""),
            "asset_id": asset_id,
            "page_id": page_id,
            "bio_link": bio_link,
            "bio_slug": bio_slug,
            "daily_reel_cap": daily_reel_cap,
            "limits": {
                "daily_reel_cap": eff_lim["daily_reel_cap"],
                "takes_per_reel": eff_lim["takes_per_reel"],
                "dm_hr_cap": eff_lim["dm_hr_cap"],
                "dm_day_cap": eff_lim["dm_day_cap"],
                "c2dm_hr_cap": eff_lim["c2dm_hr_cap"],
                "c2dm_day_cap": eff_lim["c2dm_day_cap"],
                "public_hr_cap": eff_lim["public_hr_cap"],
                "public_day_cap": eff_lim["public_day_cap"],
                "daily_credit_cap": eff_lim["daily_credit_cap"],
                "auto_ramp_enabled": eff_lim["auto_ramp_enabled"],
                "ramp_stage": eff_lim["ramp_stage"],
                "ramp_label": eff_lim["ramp_label"],
            },
            "quotas": {
                "effective_limits": eff_lim,
                "ramp_stage": eff_lim["ramp_stage"],
                "ramp_label": eff_lim["ramp_label"],
                "reels_today": pub_day,
                "reels_cap": daily_reel_cap,
                "takes_per_reel": eff_lim["takes_per_reel"],
            },
            "accent": ACCENT_MAP.get(pk, "sofia"),
            "avatar_url": f"api/v1/profiles/asset?key={pk}&kind=avatar" if avatar_path is not None else "",
            "persona_url": f"api/v1/profiles/asset?key={pk}&kind=persona" if persona_path is not None else "",
            "cover_url": f"api/v1/profiles/asset?key={pk}&kind=cover" if cover_path is not None else "",
            "jar_url": jar_url,
            "health": health,
            "metrics": {
                "dms_hr": int(dm_stats.get("hr_count") or 0),
                "dms_max_hr": int(dm_stats.get("max_hr") or 12),
                "dms_day": dms_day,
                "dms_max_day": int(dm_stats.get("max_day") or 100),
                "c2dm_hr": int(c2_stats.get("hr_count") or 0),
                "c2dm_max_hr": int(c2_stats.get("max_hr") or 6),
                "c2dm_day": c2dm_day,
                "c2dm_max_day": int(c2_stats.get("max_day") or 60),
                "public_hr": int(pub_cm_stats.get("hr_count") or 0),
                "public_max_hr": int(pub_cm_stats.get("max_hr") or 15),
                "public_day": public_day,
                "public_max_day": int(pub_cm_stats.get("max_day") or 120),
                "pub_hr": pub_hr,
                "pub_max_hr": min(2, daily_reel_cap) if daily_reel_cap > 0 else 1,
                "pub_day": pub_day,
                "pub_max_day": daily_reel_cap,
                "bio_clicks": bio_clicks,
                "meta_views": p_views,
                "meta_views_raw": p_views_raw,
                "views_source": p_views_source,
                "lens_connected": bool(la.get("connected", False)),
                "meta_hold_3s_pct": pm.get("hold_3s_pct"),
                "meta_net_follows": int(pm.get("net_follows") or 0),
                "meta_conversations": int(pm.get("conversations") or 0),
                "meta_response_rate_pct": pm.get("response_rate_pct"),
                "meta_watch_time": str(pm.get("watch_time") or "—"),
                "lens_sales_usd": round(lens_sales, 2),
                "lens_orders": lens_orders,
                "lens_atc": lens_atc,
                "lens_clicks": lens_clicks,
                "ready_reels_count": len(profile_reels),
                "scheduled_count": len(profile_scheduled),
                "published_count": len(matching_pub_all),
            },
            "assets": {
                "persona_file": persona_path.name if persona_path is not None else "",
                "persona_ready": persona_path is not None,
                "avatar_file": dedicated_avatar.name if dedicated_avatar is not None else "",
                "avatar_ready": dedicated_avatar is not None,
                "cover_file": cover_path.name if cover_path is not None else "",
                "cover_ready": cover_path is not None,
                "cta_master_file": cta_master_path.name if cta_master_path is not None else "",
                "cta_master_ready": cta_master_path is not None,
                "jar_ready": jar_path is not None,
            },
            "reels": profile_reels,
            "scheduled_items": profile_scheduled,
            "recent_published": matching_pub_recent,
        })

    active_cnt = sum(1 for p in profiles if p["enabled"])
    return {
        "ok": True,
        "node_id": node_id,
        "node_label": node_label,
        "nodes": [
            {
                "node_id": node_id,
                "node_label": node_label,
                "endpoint": "",
                "is_local": True,
                "ok": True,
                "profiles_count": len(profiles),
                "active_count": active_cnt,
            }
        ],
        "summary": {
            "total_profiles": len(profiles),
            "active_profiles": active_cnt,
            "total_ready_reels": len(ready_reels_raw),
            "total_scheduled": total_scheduled,
            "total_dms_today": total_dms_today,
            "dms_today": total_dms_today,
            "total_c2dm_today": total_c2dm_today,
            "c2dms_today": total_c2dm_today,
            "total_public_today": total_public_today,
            "public_today": total_public_today,
            "total_pub_today": total_pub_today,
            "nodes_online": 1,
            "nodes_total": 1,
        },
        "profiles": profiles,
    }


def collect_profiles_overview(
    pages_file: Path | None = None,
    *,
    include_peers: bool | None = None,
) -> dict[str, Any]:
    """Aggregate local node + all registered peer phone nodes into a unified Block 13 Profiles Hub."""
    local = collect_local_profiles_overview(pages_file=pages_file)
    do_peers = (pages_file is None) if include_peers is None else bool(include_peers)
    if not do_peers:
        return local

    import concurrent.futures
    import json as _json
    import urllib.request
    try:
        import block15_account_qa
        peers = block15_account_qa._safe_peer_endpoints()
        peer_key = block15_account_qa.ensure_qa_peer_key()
    except Exception:
        return local

    if not peers:
        return local

    profiles: list[dict[str, Any]] = list(local.get("profiles") or [])
    nodes: list[dict[str, Any]] = list(local.get("nodes") or [])
    seen_pairs: set[tuple[str, str]] = {
        (str(p.get("node_id") or ""), str(p.get("page_key") or "").lower()) for p in profiles
    }

    def _fetch_peer_profiles(peer: dict[str, str]) -> tuple[dict[str, str], dict[str, Any] | None, str]:
        ep = str(peer.get("endpoint") or "").rstrip("/")
        if not ep:
            return peer, None, "empty endpoint"
        req = urllib.request.Request(
            f"{ep}/api/v1/profiles/peer-overview",
            headers={"X-QA-Peer-Key": peer_key, "Accept": "application/json"},
        )
        try:
            with peer_http.urlopen(req, timeout=6.5) as resp:
                raw = _json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(raw, dict) and raw.get("ok") and isinstance(raw.get("profiles"), list):
                    return peer, raw, ""
                return peer, None, "invalid peer payload"
        except Exception as exc:
            return peer, None, str(exc)[:120]

    sum_ready_reels = int((local.get("summary") or {}).get("total_ready_reels") or 0)
    sum_scheduled = int((local.get("summary") or {}).get("total_scheduled") or 0)
    sum_dms = int((local.get("summary") or {}).get("total_dms_today") or 0)
    sum_c2dm = int((local.get("summary") or {}).get("total_c2dm_today") or 0)
    sum_public = int((local.get("summary") or {}).get("total_public_today") or 0)
    sum_pub = int((local.get("summary") or {}).get("total_pub_today") or 0)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(peers))) as ex:
        for peer, pdata, perr in ex.map(_fetch_peer_profiles, peers):
            ep = str(peer.get("endpoint") or "").rstrip("/")
            if pdata and isinstance(pdata.get("profiles"), list):
                p_nid = str(pdata.get("node_id") or ep)
                p_lbl = str(peer.get("label") or pdata.get("node_label") or ep)
                p_list = pdata["profiles"]
                added = 0
                active_added = 0
                for raw_p in p_list:
                    if not isinstance(raw_p, dict):
                        continue
                    pk = str(raw_p.get("page_key") or "").strip().lower()
                    if not pk or (p_nid, pk) in seen_pairs:
                        continue
                    seen_pairs.add((p_nid, pk))
                    prof = dict(raw_p)
                    prof["node_id"] = p_nid
                    prof["node_label"] = p_lbl
                    prof["is_remote"] = True
                    prof["peer_endpoint"] = ep
                    prof["public_url"] = f"{ep}/#block-13"
                    if not prof.get("accent"):
                        prof["accent"] = ACCENT_MAP.get(pk, "sofia")
                    ep_q = quote(ep, safe="")
                    for field, kind in (
                        ("avatar_url", "avatar"),
                        ("persona_url", "persona"),
                        ("cover_url", "cover"),
                    ):
                        if str(prof.get(field) or "").strip():
                            prof[field] = f"api/v1/profiles/peer-asset?endpoint={ep_q}&key={quote(pk, safe='')}&kind={kind}"
                    if str(prof.get("jar_url") or "").strip():
                        prof["jar_url"] = f"api/v1/profiles/peer-asset?endpoint={ep_q}&key=jar&kind=jar"
                    rewritten_reels: list[dict[str, Any]] = []
                    for r in (prof.get("reels") or []):
                        if not isinstance(r, dict):
                            continue
                        rr = dict(r)
                        rn = str(rr.get("name") or "").strip()
                        if rn:
                            rr["thumb_url"] = f"api/v1/reels/peer-thumb?endpoint={ep_q}&file={quote(rn, safe='')}"
                        rewritten_reels.append(rr)
                    prof["reels"] = rewritten_reels
                    profiles.append(prof)
                    added += 1
                    if prof.get("enabled"):
                        active_added += 1
                ps = pdata.get("summary") or {}
                sum_ready_reels += int(ps.get("total_ready_reels") or 0)
                sum_scheduled += int(ps.get("total_scheduled") or 0)
                sum_dms += int(ps.get("total_dms_today") or ps.get("dms_today") or 0)
                sum_c2dm += int(ps.get("total_c2dm_today") or ps.get("c2dms_today") or 0)
                sum_public += int(ps.get("total_public_today") or ps.get("public_today") or 0)
                sum_pub += int(ps.get("total_pub_today") or 0)
                nodes.append({
                    "node_id": p_nid,
                    "node_label": p_lbl,
                    "endpoint": ep,
                    "public_url": f"{ep}/#block-13",
                    "is_local": False,
                    "ok": True,
                    "profiles_count": added,
                    "active_count": active_added,
                })
            else:
                nodes.append({
                    "node_id": ep,
                    "node_label": str(peer.get("label") or ep),
                    "endpoint": ep,
                    "public_url": f"{ep}/#block-13",
                    "is_local": False,
                    "ok": False,
                    "error": perr,
                    "profiles_count": 0,
                    "active_count": 0,
                })

    active_total = sum(1 for p in profiles if p.get("enabled"))
    nodes_online = sum(1 for n in nodes if n.get("ok"))
    return {
        "ok": True,
        "node_id": local.get("node_id"),
        "node_label": local.get("node_label"),
        "nodes": nodes,
        "summary": {
            "total_profiles": len(profiles),
            "active_profiles": active_total,
            "total_ready_reels": sum_ready_reels,
            "total_scheduled": sum_scheduled,
            "total_dms_today": sum_dms,
            "dms_today": sum_dms,
            "total_c2dm_today": sum_c2dm,
            "c2dms_today": sum_c2dm,
            "total_public_today": sum_public,
            "public_today": sum_public,
            "total_pub_today": sum_pub,
            "nodes_online": nodes_online,
            "nodes_total": len(nodes),
        },
        "profiles": profiles,
    }


def collect_federated_profile_videos(
    page_key: str,
    *,
    peer_endpoint: str = "",
    pages_file: Path | None = None,
) -> dict[str, Any]:
    """Return profile videos for a local page OR seamlessly proxy from its owning peer phone node."""
    pk = (page_key or "").strip().lower()
    ep_req = (peer_endpoint or "").strip().rstrip("/")
    local_keys = {
        str(p.get("page_key") or "").strip().lower()
        for p in pages_registry.load_pages(pages_file)
    }
    if not ep_req and pk in local_keys:
        return collect_profile_videos(pk, pages_file=pages_file)

    import json as _json
    import urllib.request
    try:
        import block15_account_qa
        peers = block15_account_qa._safe_peer_endpoints()
        peer_key = block15_account_qa.ensure_qa_peer_key()
    except Exception:
        return collect_profile_videos(pk, pages_file=pages_file)

    candidates: list[dict[str, str]] = []
    if ep_req:
        if block15_account_qa.is_registered_peer_endpoint(ep_req):
            match_lbl = next((p.get("label") or ep_req for p in peers if str(p.get("endpoint") or "").rstrip("/") == ep_req), ep_req)
            candidates = [{"endpoint": ep_req, "label": match_lbl}]
        else:
            return {"ok": False, "error": "Unregistered peer endpoint"}
    else:
        candidates = list(peers)

    for peer in candidates:
        ep = str(peer.get("endpoint") or "").rstrip("/")
        if not ep:
            continue
        req = urllib.request.Request(
            f"{ep}/api/v1/profiles/videos?page_key={quote(pk, safe='')}",
            headers={"X-QA-Peer-Key": peer_key, "Accept": "application/json"},
        )
        try:
            with peer_http.urlopen(req, timeout=8.0) as resp:
                raw = _json.loads(resp.read().decode("utf-8", errors="replace"))
            if not isinstance(raw, dict) or not raw.get("ok"):
                continue
            pg_key_name = "page" if isinstance(raw.get("page"), dict) else "profile"
            prof = raw.get(pg_key_name) if isinstance(raw.get(pg_key_name), dict) else {}
            if str(prof.get("page_key") or "").strip().lower() != pk:
                continue
            ep_q = quote(ep, safe="")
            for field, kind in (("avatar_url", "avatar"), ("persona_url", "persona")):
                if str(prof.get(field) or "").strip():
                    prof[field] = f"api/v1/profiles/peer-asset?endpoint={ep_q}&key={quote(pk, safe='')}&kind={kind}"
            prof["node_label"] = peer.get("label") or prof.get("node_label") or ep
            prof["peer_endpoint"] = ep
            prof["is_remote"] = True
            for v in (raw.get("videos") or []):
                if not isinstance(v, dict):
                    continue
                pf = str(v.get("playable_file") or "").strip()
                if pf:
                    folder = str(v.get("playable_folder") or "auto")
                    v["video_url"] = (
                        f"api/v1/reels/peer-video?endpoint={ep_q}"
                        f"&file={quote(pf, safe='')}&folder={quote(folder, safe='')}"
                    )
                    if v.get("thumb_url"):
                        v["thumb_url"] = f"api/v1/reels/peer-thumb?endpoint={ep_q}&file={quote(pf, safe='')}"
            raw[pg_key_name] = prof
            raw["peer_endpoint"] = ep
            raw["node_label"] = peer.get("label") or ep
            raw["is_remote"] = True
            return raw
        except Exception:
            continue

    return collect_profile_videos(pk, pages_file=pages_file)


_STOPWORDS = frozenset({
    "para", "con", "los", "las", "una", "uno", "unos", "unas", "por", "que", "del",
    "como", "pero", "este", "esta", "esto", "ese", "esa", "muy", "mas", "sin",
    "the", "and", "for", "with", "this", "that", "from", "mp4", "reel", "video",
    "sofia", "carlos", "lupita", "rootation", "ad",
})

_OBJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("precio/cuesta", re.compile(r"\b(precio|cuesta|cuanto|cuánto|vale|caro|barato|cost|price)\b", re.I)),
    ("azúcar/sugar", re.compile(r"\b(az[uú]car|sugar|dulce|keto|carb|carbohidratos|glucosa|diab)\b", re.I)),
    ("dónde/amazon/link", re.compile(r"\b(d[oó]nde|donde|amazon|link|enlace|compro|comprar|consigo|tienda|walmart|target)\b", re.I)),
    ("funciona/sirve", re.compile(r"\b(funciona|sirve|bueno|buena|resultado|efectivo|ayuda|beneficio|como se toma|dosis)\b", re.I)),
    ("envío/costco", re.compile(r"\b(env[ií]o|envian|shipping|costco|sam|sams|delivery|llega)\b", re.I)),
)


def _fold_text(text: str) -> str:
    raw = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in raw if not unicodedata.combining(ch)).lower()


def _tokenize_match(text: str) -> set[str]:
    folded = _fold_text(text)
    folded = re.sub(r"\.(mp4|mov|m4v|mkv)$", "", folded)
    tokens = re.findall(r"[a-z0-9]{3,}", folded)
    return {t for t in tokens if t not in _STOPWORDS}


def _norm_key_str(text: str) -> str:
    folded = _fold_text(text)
    folded = re.sub(r"\.(mp4|mov|m4v|mkv)$", "", folded)
    return re.sub(r"[^a-z0-9]+", " ", folded).strip()


def _text_similarity_score(a: str, b: str) -> float:
    na = _norm_key_str(a)
    nb = _norm_key_str(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if (len(na) >= 12 and na in nb) or (len(nb) >= 12 and nb in na):
        return 0.85
    ta = _tokenize_match(a)
    tb = _tokenize_match(b)
    if not ta or not tb:
        return 0.0
    inter = ta & tb
    if not inter:
        return 0.0
    union = ta | tb
    jaccard = len(inter) / len(union)
    # Boost when at least 2 meaningful tokens overlap
    if len(inter) >= 2:
        return max(jaccard, 0.45 + 0.1 * min(4, len(inter)))
    # Single distinct long token (>=6 chars) gives weak match
    if any(len(t) >= 6 for t in inter):
        return max(jaccard, 0.30)
    return jaccard


def _scan_playable_media_index() -> list[dict[str, Any]]:
    """Index MP4/video files across block6_factory READY_DIR, ARCHIVE_DIR, and DOWNLOADS_DIR."""
    folders: list[tuple[str, Path | None]] = [
        ("ready", getattr(block6_factory, "READY_DIR", None)),
        ("archive", getattr(block6_factory, "ARCHIVE_DIR", None)),
        ("downloads", getattr(block6_factory, "DOWNLOADS_DIR", None)),
    ]
    found: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for folder_name, root in folders:
        if not isinstance(root, Path) or not root.is_dir():
            continue
        try:
            root_res = root.resolve()
            entries = sorted(root.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.startswith(".") or name.startswith("._") or name.endswith(".tmp"):
                continue
            if entry.suffix.lower() not in _VIDEO_EXTS:
                continue
            safe = _safe_existing_file(entry, root_res)
            if safe is None or name in seen_names:
                continue
            seen_names.add(name)
            found.append({
                "name": name,
                "folder": folder_name,
                "path": safe,
                "tokens": _tokenize_match(name),
                "norm": _norm_key_str(name),
            })
    return found


def _match_playable_file(
    video: dict[str, Any],
    media_index: list[dict[str, Any]],
    pk: str,
) -> dict[str, Any] | None:
    fn = str(video.get("filename") or "").strip()
    cap = str(video.get("caption") or "").strip()
    if fn:
        fn_low = fn.lower()
        for m in media_index:
            if m["name"].lower() == fn_low:
                return m
        fn_norm = _norm_key_str(fn)
        if fn_norm:
            for m in media_index:
                if m["norm"] == fn_norm:
                    return m
    # Fallback: match by caption tokens against files belonging to this page_key (or general)
    query_str = cap or fn
    if not query_str:
        return None
    best: dict[str, Any] | None = None
    best_score = 0.0
    for m in media_index:
        inferred = pages_registry.infer_page_key_from_filename(m["name"])
        if inferred != pk and pk not in m["name"].lower():
            continue
        sc = _text_similarity_score(query_str, m["name"])
        if sc > best_score:
            best_score = sc
            best = m
    return best if best_score >= 0.40 else None


def _count_objections(comments_list: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for cm in comments_list:
        txt = _fold_text(str(cm.get("inbound_text") or ""))
        if not txt:
            continue
        for label, pat in _OBJECTION_PATTERNS:
            if pat.search(txt):
                counts[label] = counts.get(label, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


_NOISE_CAPTION_RE = re.compile(
    r"^(?:"
    r"billing\s*&\s*payments|"
    r"edit\s+sidebar\s+navigation|"
    r"creator\s+marketing|"
    r"meta\s+business\s+suite|"
    r"insights|planner|monetisation|monetization|notifications|ads\s+manager"
    r")$",
    re.I,
)
_PROFILE_PHOTO_UPDATE_RE = re.compile(
    r"updated\s+(?:their|his|her)\s+(?:profile\s+picture|cover\s+photo)",
    re.I,
)
_DATE_ONLY_CAPTION_RE = re.compile(
    r"^\d{1,2}\s+(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}:\d{2}$",
    re.I,
)


def _clean_meta_caption(raw: str) -> str:
    s = re.sub(r"^(?:loading\.\.\.\s*facebook\s*)+", "", str(raw or "").strip(), flags=re.I).strip()
    return s


def _is_noise_meta_row(caption: str) -> bool:
    c = _clean_meta_caption(caption)
    if not c:
        return True
    if _NOISE_CAPTION_RE.fullmatch(c):
        return True
    if _PROFILE_PHOTO_UPDATE_RE.search(c):
        return True
    return False


def _infer_hook_gene_label(caption: str, filename: str = "") -> str:
    txt = f"{caption or ''} {filename or ''}".strip()
    if not txt:
        return ""
    if "dailylife" in txt.lower() or "daily_life" in txt.lower():
        return "daily_life"
    fn = getattr(block8_insights, "_infer_gene_from_text", None)
    if callable(fn):
        try:
            g = str(fn(txt) or "").strip()
            if g:
                return g
        except Exception:
            pass
    return ""


def collect_profile_videos(page_key: str, pages_file: Path | None = None) -> dict[str, Any]:
    """Per-Profile Video-by-Video Deep-Dive uniting Meta Insights, Block 7 schedule/publishes, Block 6 MP4s, and Ledger comments."""
    pk_req = (page_key or "sofia").strip().lower() or "sofia"
    pg = pages_registry.get_page(pk_req, pages_file)
    pk = str(pg.get("page_key") or pk_req).strip().lower()
    page_name = str(pg.get("page_name") or pk)
    asset_id = str(pg.get("asset_id") or "").strip()
    page_name_low = page_name.strip().lower()

    # a) Meta Reel performance rows from Block 8
    try:
        b8 = block8_insights.collect_block8_status()
    except Exception:
        b8 = {}
    top_reels = b8.get("top_reels") if isinstance(b8.get("top_reels"), list) else []
    per_acc = b8.get("per_account") if isinstance(b8.get("per_account"), list) else []
    acc_row = next((a for a in per_acc if isinstance(a, dict) and str(a.get("page_key") or "").lower() == pk), {})
    page_lens_clicks = int(acc_row.get("lens_clicks") or 0)
    page_sales_usd = float(acc_row.get("sales_usd") or 0.0)

    videos: list[dict[str, Any]] = []
    seen_meta_keys: dict[str, int] = {}
    for r in top_reels:
        if not isinstance(r, dict):
            continue
        r_pk = str(r.get("page_key") or "").strip().lower()
        r_pg_low = str(r.get("page") or "").strip().lower()
        if r_pk != pk and r_pg_low != page_name_low:
            continue
        raw_cap = str(r.get("caption") or "").strip()
        clean_cap = _clean_meta_caption(raw_cap)
        r_views = int(r.get("views") or 0)
        # Keep high-view top Reel even if MBS sidebar text leaked into caption (e.g. Carlos 33.6K viral Reel),
        # otherwise filter out MBS UI chrome & profile/cover photo updates.
        if _is_noise_meta_row(clean_cap):
            if _PROFILE_PHOTO_UPDATE_RE.search(clean_cap) or r_views < 5000:
                continue
            # Suppress synthetic mirror rows when a real captioned Reel for this page already matches views within +-10%
            has_real_twin = any(
                isinstance(other, dict)
                and (
                    str(other.get("page_key") or "").strip().lower() == pk
                    or str(other.get("page") or "").strip().lower() == page_name_low
                )
                and not _is_noise_meta_row(_clean_meta_caption(str(other.get("caption") or "").strip()))
                and int(other.get("views") or 0) > 0
                and abs(int(other.get("views") or 0) - r_views) <= max(500, int(r_views * 0.10))
                for other in top_reels
            )
            if has_real_twin:
                continue
            clean_cap = f"{page_name} Top Viral Reel"
        dedupe_key = _fold_text(clean_cap)[:64]
        if dedupe_key and dedupe_key in seen_meta_keys:
            existing = videos[seen_meta_keys[dedupe_key]]
            if r_views > int(existing.get("views") or 0):
                existing["views"] = r_views
            if int(r.get("comments") or 0) > int(existing.get("comments") or 0):
                existing["comments"] = int(r.get("comments") or 0)
            if int(r.get("likes") or 0) > int(existing.get("likes") or 0):
                existing["likes"] = int(r.get("likes") or 0)
            continue
        if dedupe_key:
            seen_meta_keys[dedupe_key] = len(videos)
        videos.append({
            "video_id": str(r.get("video_id") or r.get("id") or ""),
            "page_key": pk,
            "caption": clean_cap,
            "filename": str(r.get("filename") or "").strip(),
            "published": str(r.get("published") or "").strip(),
            "status": str(r.get("status") or "published"),
            "source": "meta_insights",
            "views": r_views,
            "viewers": int(r.get("viewers") or 0),
            "hold_3s_pct": r.get("hold_3s_pct"),
            "avg_watch_sec": r.get("avg_watch_sec"),
            "likes": int(r.get("likes") or 0),
            "comments": int(r.get("comments") or 0),
            "shares": int(r.get("shares") or 0),
            "saves": int(r.get("saves") or 0),
            "engagement_rate_pct": r.get("engagement_rate_pct"),
            "est_clicks": r.get("est_clicks"),
            "est_revenue_usd": r.get("est_revenue_usd"),
            "scheduled_human": "",
            "scheduled_ts": None,
            "error": "",
            "playable_file": "",
            "playable_folder": "",
            "video_url": "",
            "thumb_url": "",
        })

    # b) Merge published_reels and Block 7 schedule items for this page_key
    def _find_matching_video(caption: str, filename: str) -> dict[str, Any] | None:
        best_v: dict[str, Any] | None = None
        best_sc = 0.0
        for v in videos:
            if filename and v.get("filename") and str(v["filename"]).lower() == filename.lower():
                return v
            sc = max(
                _text_similarity_score(caption, v.get("caption") or ""),
                _text_similarity_score(filename, v.get("caption") or ""),
                _text_similarity_score(caption, v.get("filename") or ""),
                _text_similarity_score(filename, v.get("filename") or ""),
            )
            if sc > best_sc:
                best_sc = sc
                best_v = v
        return best_v if best_sc >= 0.45 else None

    for row in _load_published_rows():
        row_aid = str(row.get("asset_id") or "").strip()
        row_pname = str(row.get("page_name") or "").strip().lower()
        row_fn = str(row.get("filename") or "").strip()
        row_cap = str(row.get("caption") or "").strip()
        inferred_pk = pages_registry.infer_page_key_from_filename(row_fn) if row_fn else ""
        if not (
            (asset_id and row_aid == asset_id)
            or (row_pname and row_pname == page_name_low)
            or (inferred_pk == pk)
        ):
            continue
        match = _find_matching_video(row_cap, row_fn)
        if match is not None:
            if not match["filename"] and row_fn:
                match["filename"] = row_fn
            if not match["caption"] and row_cap:
                match["caption"] = row_cap
            if not match["published"] and row.get("time"):
                match["published"] = str(row["time"])
        else:
            videos.append({
                "video_id": "",
                "page_key": pk,
                "caption": row_cap or row_fn,
                "filename": row_fn,
                "published": str(row.get("time") or ""),
                "status": "published" if row.get("mode") == "publish_now" else str(row.get("mode") or "draft"),
                "source": "published_reels",
                "views": 0,
                "viewers": 0,
                "hold_3s_pct": None,
                "avg_watch_sec": None,
                "likes": 0,
                "comments": 0,
                "shares": 0,
                "saves": 0,
                "engagement_rate_pct": None,
                "est_clicks": 0,
                "est_revenue_usd": 0.0,
                "scheduled_human": "",
                "scheduled_ts": None,
                "error": "",
                "playable_file": "",
                "playable_folder": "",
                "video_url": "",
                "thumb_url": "",
            })

    try:
        schedule_items = block7_publisher.load_schedule()
    except Exception:
        schedule_items = []
    for it in schedule_items:
        if not isinstance(it, dict):
            continue
        it_fn = str(it.get("filename") or "").strip()
        it_pk = str(it.get("page_key") or "").strip().lower() or (
            pages_registry.infer_page_key_from_filename(it_fn) if it_fn else ""
        )
        if it_pk != pk:
            continue
        it_cap = str(it.get("caption") or "").strip()
        it_status = str(it.get("status") or "scheduled").strip().lower()
        match = _find_matching_video(it_cap, it_fn)
        if match is not None:
            if not match["filename"] and it_fn:
                match["filename"] = it_fn
            if it_status in ("scheduled", "failed", "publishing"):
                match["status"] = it_status
            if it.get("scheduled_human"):
                match["scheduled_human"] = str(it.get("scheduled_human") or "")
            if it.get("scheduled_ts") is not None:
                match["scheduled_ts"] = it.get("scheduled_ts")
            if it.get("error"):
                match["error"] = str(it.get("error") or "")
        else:
            videos.append({
                "video_id": str(it.get("id") or ""),
                "page_key": pk,
                "caption": it_cap or it_fn,
                "filename": it_fn,
                "published": str(it.get("scheduled_human") or ""),
                "status": it_status,
                "source": "block7_schedule",
                "views": 0,
                "viewers": 0,
                "hold_3s_pct": None,
                "avg_watch_sec": None,
                "likes": 0,
                "comments": 0,
                "shares": 0,
                "saves": 0,
                "engagement_rate_pct": None,
                "est_clicks": 0,
                "est_revenue_usd": 0.0,
                "scheduled_human": str(it.get("scheduled_human") or ""),
                "scheduled_ts": it.get("scheduled_ts"),
                "error": str(it.get("error") or ""),
                "playable_file": "",
                "playable_folder": "",
                "video_url": "",
                "thumb_url": "",
            })

    # c) Playable MP4 file matching via block6_factory directories
    media_index = _scan_playable_media_index()
    for v in videos:
        hit = _match_playable_file(v, media_index, pk)
        if hit is not None:
            v["playable_file"] = hit["name"]
            v["playable_folder"] = hit["folder"]
            v["video_url"] = f"/api/v1/block6/video?file={quote(hit['name'])}&folder=auto"
            if hit["folder"] == "ready":
                v["thumb_url"] = f"/api/v1/block6/thumb?file={quote(hit['name'])}"

    # d) Per-video comments & replies from engagement_ledger.db
    comment_rows: list[dict[str, Any]] = []
    dm_count = 0
    dm_replied_count = 0
    dm_nudge_count = 0
    dm_nudge_replied_count = 0
    dm_waiting_count = 0
    dm_skipped_count = 0
    replied_24h = 0
    dm_replied_24h = 0
    cutoff_24h = time.time() - 86400.0
    init_db_fn = getattr(engagement_ledger, "init_ledger_db", None) if engagement_ledger is not None else None
    if callable(init_db_fn):
        try:
            conn = init_db_fn()
            try:
                rows = conn.execute(
                    """
                    SELECT id, actor_name, channel, status, inbound_text, outbound_text,
                           post_title, first_seen_ts, updated_ts, score, tier, reason
                    FROM engagement_items
                    WHERE LOWER(page_key) = ? OR (? != '' AND asset_id = ?)
                    ORDER BY updated_ts DESC, id DESC
                    """,
                    (pk, asset_id, asset_id),
                ).fetchall()
            finally:
                conn.close()
            explain_fn = getattr(engagement_ledger, "explain_skip_reason", None)
            for r in rows:
                ch = str(r["channel"] or "").strip().lower()
                st_val = str(r["status"] or "").strip().lower()
                upd_ts = float(r["updated_ts"] or r["first_seen_ts"] or 0.0)
                if ch in ("direct_dm", "dm"):
                    dm_count += 1
                    if st_val == "replied":
                        dm_replied_count += 1
                        if upd_ts >= cutoff_24h:
                            replied_24h += 1
                            dm_replied_24h += 1
                    elif st_val == "waiting":
                        dm_waiting_count += 1
                    elif st_val == "skipped":
                        dm_skipped_count += 1
                    continue
                if ch == "direct_dm_nudge":
                    dm_nudge_count += 1
                    if st_val == "replied":
                        dm_nudge_replied_count += 1
                        if upd_ts >= cutoff_24h:
                            replied_24h += 1
                            dm_replied_24h += 1
                    continue
                if ch in ("public_comment", "c2dm", "comment"):
                    raw_reason = str(r["reason"] or "")
                    if st_val == "replied" and upd_ts >= cutoff_24h:
                        replied_24h += 1
                    skip_info = (
                        explain_fn(reason=raw_reason, status=st_val, channel=ch)
                        if callable(explain_fn) and st_val in ("skipped", "unconfirmed_locked", "locked_never", "failed_before_send")
                        else {}
                    )
                    comment_rows.append({
                        "id": int(r["id"]),
                        "actor_name": str(r["actor_name"] or ""),
                        "channel": ch,
                        "status": st_val,
                        "inbound_text": str(r["inbound_text"] or ""),
                        "outbound_text": str(r["outbound_text"] or ""),
                        "post_title": str(r["post_title"] or ""),
                        "created_at": float(r["first_seen_ts"] or r["updated_ts"] or 0.0),
                        "score": int(r["score"] or 0),
                        "tier": str(r["tier"] or ""),
                        "reason": raw_reason,
                        "skip_summary": str(skip_info.get("headline") or skip_info.get("label") or raw_reason or ""),
                    })
        except Exception:
            pass

    for v in videos:
        v["_matched_comments"] = []

    unmatched_comments: list[dict[str, Any]] = []
    for cm in comment_rows:
        pt = str(cm.get("post_title") or "").strip()
        best_idx = -1
        best_sc = 0.0
        if pt and videos:
            for idx, v in enumerate(videos):
                sc = max(
                    _text_similarity_score(pt, v.get("caption") or ""),
                    _text_similarity_score(pt, v.get("filename") or ""),
                )
                if sc > best_sc:
                    best_sc = sc
                    best_idx = idx
        if best_idx >= 0 and best_sc >= 0.30:
            videos[best_idx]["_matched_comments"].append(cm)
        else:
            unmatched_comments.append(cm)

    # Apportion clicks & revenue if Meta row didn't supply them directly, and compute views_vs_avg + comment rollups
    total_views = sum(int(v.get("views") or 0) for v in videos)
    avg_views = round(total_views / len(videos), 1) if videos and total_views > 0 else 0.0

    for v in videos:
        matched = v.pop("_matched_comments", [])
        v["ledger_comments_count"] = len(matched)
        v["comments_replied"] = sum(1 for c in matched if c["status"] == "replied")
        v["comments_waiting"] = sum(1 for c in matched if c["status"] == "waiting")
        v["comments_locked"] = sum(
            1 for c in matched if c["status"] in ("unconfirmed_locked", "locked_never", "sending")
        )
        v["comments_failed"] = sum(1 for c in matched if c["status"] == "failed_before_send")
        v["comments_list"] = [
            {
                "id": c["id"],
                "actor_name": c["actor_name"],
                "channel": c["channel"],
                "status": c["status"],
                "inbound_text": c["inbound_text"],
                "outbound_text": c["outbound_text"],
                "created_at": c["created_at"],
                "score": c["score"],
                "tier": c["tier"],
                "reason": c.get("reason", ""),
                "skip_summary": c.get("skip_summary", ""),
            }
            for c in matched[:50]
        ]
        v["top_objections"] = _count_objections(matched)
        v["hook_gene"] = _infer_hook_gene_label(v.get("caption") or "", v.get("filename") or "")

        v_views = int(v.get("views") or 0)
        v_cm_eff = max(int(v.get("comments") or 0), len(matched))
        v["comment_rate_pct"] = round((v_cm_eff / v_views) * 100.0, 2) if (v_views > 0 and v_cm_eff > 0) else 0.0
        v["views_vs_avg"] = round(v_views / avg_views, 2) if (v_views > 0 and avg_views > 0) else 0.0

        if v.get("est_clicks") is None:
            v["est_clicks"] = (
                int(round(page_lens_clicks * (v_views / total_views)))
                if (total_views > 0 and page_lens_clicks > 0 and v_views > 0)
                else 0
            )
        else:
            v["est_clicks"] = int(v["est_clicks"] or 0)

        if v.get("est_revenue_usd") is None:
            v["est_revenue_usd"] = (
                round(page_sales_usd * (v_views / total_views), 2)
                if (total_views > 0 and page_sales_usd > 0 and v_views > 0)
                else 0.0
            )
        else:
            v["est_revenue_usd"] = round(float(v["est_revenue_usd"] or 0.0), 2)

    replied_count = sum(1 for c in comment_rows if c["status"] == "replied")
    public_replied_count = sum(
        1 for c in comment_rows if c["status"] == "replied" and c["channel"] in ("public_comment", "comment")
    )
    c2dm_replied_count = sum(
        1 for c in comment_rows if c["status"] == "replied" and c["channel"] == "c2dm"
    )
    waiting_count = sum(1 for c in comment_rows if c["status"] == "waiting")
    skipped_count = sum(1 for c in comment_rows if c["status"] == "skipped")
    locked_count = sum(
        1 for c in comment_rows if c["status"] in ("unconfirmed_locked", "locked_never", "sending")
    )
    total_replies_sent = replied_count + dm_replied_count + dm_nudge_replied_count

    est_clicks_sum = sum(int(v.get("est_clicks") or 0) for v in videos)
    est_rev_sum = round(sum(float(v.get("est_revenue_usd") or 0.0) for v in videos), 2)
    summary = {
        "total_videos": len(videos),
        "total_views": total_views,
        "avg_views_per_video": avg_views,
        "total_comments_meta": sum(int(v.get("comments") or 0) for v in videos),
        "total_comments_ledger": len(comment_rows),
        "dm_count": dm_count,
        "dm_replied_count": dm_replied_count,
        "dm_nudge_count": dm_nudge_count,
        "dm_nudge_replied_count": dm_nudge_replied_count,
        "dm_waiting_count": dm_waiting_count,
        "dm_skipped_count": dm_skipped_count,
        "public_replied_count": public_replied_count,
        "c2dm_replied_count": c2dm_replied_count,
        "replied_count": replied_count,
        "total_replies_sent": total_replies_sent,
        "waiting_count": waiting_count + dm_waiting_count,
        "skipped_count": skipped_count + dm_skipped_count,
        "locked_count": locked_count,
        "replied_24h": replied_24h,
        "dm_replied_24h": dm_replied_24h,
        "est_clicks": est_clicks_sum if est_clicks_sum > 0 else page_lens_clicks,
        "est_revenue_usd": est_rev_sum if est_rev_sum > 0 else round(page_sales_usd, 2),
    }
    return {
        "ok": True,
        "page": pg,
        "summary": summary,
        "videos": videos,
        "unmatched_comments": unmatched_comments,
    }


def _collect_node_runtime_telemetry() -> dict[str, Any]:
    """Read-only 24h flight-recorder + buyer-inbox health telemetry (zero side effects)."""
    import sqlite3

    out: dict[str, Any] = {
        "p2_401_24h": 0,
        "p2_ok_24h": 0,
        "brave_sends_24h": 0,
        "turn_blocks_24h": 0,
        "buyer_profiles_total": 0,
        "inbound_msgs_total": 0,
        "outbound_msgs_total": 0,
        "inbound_msgs_24h": 0,
        "outbound_msgs_24h": 0,
        "recent_warnings": [],
    }
    cutoff = time.time() - 86400.0

    try:
        import block12_chronicle

        chron_db = getattr(block12_chronicle, "CHRONICLE_DB", None)
        if chron_db and Path(chron_db).is_file():
            conn = sqlite3.connect(f"file:{chron_db}?mode=ro", uri=True, timeout=1.5)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    """
                    SELECT event_code, severity, title, summary, occurrences, COALESCE(last_seen_ts, ts) AS ev_ts
                    FROM chronicle_events
                    WHERE COALESCE(last_seen_ts, ts) >= ?
                    ORDER BY ev_ts DESC
                    LIMIT 400
                    """,
                    (cutoff,),
                ).fetchall()
                for r in rows:
                    code = str(r["event_code"] or "").upper()
                    sev = str(r["severity"] or "").lower()
                    occ = max(1, int(r["occurrences"] or 1))
                    txt = f"{r['title'] or ''} {r['summary'] or ''}".strip()
                    low = txt.lower()
                    if code == "BRAVE_SEND":
                        out["brave_sends_24h"] += occ
                    if ("phase2" in low or "manychat" in low):
                        if "401" in low or sev in ("error", "critical"):
                            out["p2_401_24h"] += occ
                        elif sev == "ok":
                            out["p2_ok_24h"] += occ
                    if ("turn ownership" in low or "header-lock" in low or "already replied" in low or "duplicate" in low) and sev == "warn":
                        out["turn_blocks_24h"] += occ
                    elif sev in ("warn", "error", "critical") and len(out["recent_warnings"]) < 4:
                        short_txt = txt[:140]
                        if short_txt and short_txt not in out["recent_warnings"]:
                            out["recent_warnings"].append(short_txt)
            finally:
                conn.close()

        brave_db = getattr(block12_chronicle, "BRAVE_DB", None)
        if brave_db and Path(brave_db).is_file():
            conn = sqlite3.connect(f"file:{brave_db}?mode=ro", uri=True, timeout=1.5)
            try:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "buyer_profiles" in tables:
                    row = conn.execute("SELECT COUNT(*) FROM buyer_profiles").fetchone()
                    out["buyer_profiles_total"] = int(row[0] or 0) if row else 0
                if "buyer_messages" in tables:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(buyer_messages)").fetchall()}
                    ts_col = "created_at" if "created_at" in cols else ("ts" if "ts" in cols else "")
                    dir_col = "direction" if "direction" in cols else ""
                    if dir_col:
                        for d_val, cnt in conn.execute(f"SELECT LOWER({dir_col}), COUNT(*) FROM buyer_messages GROUP BY LOWER({dir_col})").fetchall():
                            if d_val in ("in", "inbound"):
                                out["inbound_msgs_total"] += int(cnt or 0)
                            elif d_val in ("out", "outbound"):
                                out["outbound_msgs_total"] += int(cnt or 0)
                        if ts_col:
                            for d_val, cnt in conn.execute(
                                f"SELECT LOWER({dir_col}), COUNT(*) FROM buyer_messages WHERE CAST({ts_col} AS REAL) >= ? GROUP BY LOWER({dir_col})",
                                (cutoff,),
                            ).fetchall():
                                if d_val in ("in", "inbound"):
                                    out["inbound_msgs_24h"] += int(cnt or 0)
                                elif d_val in ("out", "outbound"):
                                    out["outbound_msgs_24h"] += int(cnt or 0)
            finally:
                conn.close()
    except Exception:
        pass
    return out


def collect_local_reels_bundle(pages_file: Path | None = None) -> dict[str, Any]:
    """Return every enabled page on this node with its full deduplicated video-by-video inspector data."""
    import block15_account_qa

    pages = pages_registry.load_pages(pages_file)
    node_id, node_label = block15_account_qa._node_identity()
    try:
        b8 = block8_insights.collect_block8_status()
    except Exception:
        b8 = {}
    try:
        b5 = block5_links.collect_block5_status()
    except Exception:
        b5 = {}
    slug_clicks: dict[str, int] = {}
    if isinstance(b5, dict):
        if isinstance(b5.get("slug_clicks"), dict):
            for sk, sv in b5["slug_clicks"].items():
                slug_clicks[str(sk)] = int(sv or 0)
        for row in (b5.get("links") or []):
            if isinstance(row, dict) and row.get("slug"):
                sk = str(row["slug"]).strip()
                sc = int(row.get("linktwin_clicks") or 0)
                if sc > slug_clicks.get(sk, 0):
                    slug_clicks[sk] = sc
    b5_geo = (b5.get("geo") or {}) if isinstance(b5, dict) and isinstance(b5.get("geo"), dict) else {}
    b5_totals = (b5.get("totals") or {}) if isinstance(b5, dict) and isinstance(b5.get("totals"), dict) else {}
    per_acc_map = {
        str(a.get("page_key") or "").strip().lower(): a
        for a in (b8.get("per_account") or [])
        if isinstance(a, dict)
    }

    accounts: list[dict[str, Any]] = []
    for pg in pages:
        if not isinstance(pg, dict) or not pg.get("enabled", True):
            continue
        pk = str(pg.get("page_key") or "").strip().lower()
        if not pk:
            continue
        pv = collect_profile_videos(pk, pages_file=pages_file)
        acc_b8 = per_acc_map.get(pk) or {}
        bio_url = str(pg.get("bio_link") or pg.get("dm_link") or "").strip()
        bio_slug = bio_url.rstrip("/").rsplit("/", 1)[-1] if "/" in bio_url else ""
        lt_clicks = int(slug_clicks.get(bio_slug) or acc_b8.get("linktwin_clicks") or 0)
        summary = dict(pv.get("summary") or {})
        summary["linktwin_clicks"] = lt_clicks
        summary["bio_slug"] = bio_slug
        summary["bio_link"] = bio_url
        summary["hold_3s_pct"] = acc_b8.get("hold_3s_pct")
        summary["page_views_30d"] = int(acc_b8.get("views") or summary.get("total_views") or 0)
        summary["visits_30d"] = int(acc_b8.get("visits") or 0)
        summary["follows_30d"] = int(acc_b8.get("follows") or 0)
        summary["orders_30d"] = int(acc_b8.get("orders") or 0)
        summary["sales_usd_30d"] = round(float(acc_b8.get("sales_usd") or summary.get("est_revenue_usd") or 0.0), 2)
        summary["us_pct"] = b5_geo.get("us_pct_external") if b5_geo.get("us_pct_external") is not None else (
            b8.get("totals", {}).get("us_pct") if isinstance(b8.get("totals"), dict) else None
        )

        vids = pv.get("videos") or []
        vids.sort(key=lambda x: (-int(x.get("views") or 0), -(1 if x.get("video_url") else 0), str(x.get("filename") or "")))
        accounts.append({
            "node_id": node_id,
            "node_label": node_label,
            "peer_endpoint": "",
            "page_key": pk,
            "page_name": str(pg.get("page_name") or pk),
            "bio_link": bio_url,
            "bio_slug": bio_slug,
            "summary": summary,
            "videos": vids,
            "unmatched_comments": pv.get("unmatched_comments") or [],
        })

    linktwin_telemetry = {
        "synced_at": str(b5.get("linktwin_synced_at") or "") if isinstance(b5, dict) else "",
        "period_total": int(b5_totals.get("linktwin_period_clicks") or b5_geo.get("total_parsed") or 0),
        "external_total": int(b5_geo.get("external_total") or 0),
        "us_clicks": int(b5_geo.get("us_clicks") or 0),
        "us_pct_external": b5_geo.get("us_pct_external"),
        "morocco_dev_clicks": int(b5_geo.get("morocco_dev_clicks") or 0),
        "countries": b5_geo.get("countries") if isinstance(b5_geo.get("countries"), dict) else {},
        "purchases": int(b5_totals.get("purchases") or 0),
        "added_to_cart": int(b5_totals.get("added_to_cart") or 0),
        "sales_usd": round(float(b5_totals.get("sales_usd") or 0.0), 2),
    }

    return {
        "ok": True,
        "ts": time.time(),
        "node_id": node_id,
        "node_label": node_label,
        "meta_synced_at": str((b8.get("meta") or {}).get("synced_at_human") or b8.get("meta_synced_at") or ""),
        "telemetry": {
            "linktwin": linktwin_telemetry,
            "runtime": _collect_node_runtime_telemetry(),
        },
        "accounts": accounts,
    }


def collect_fleet_reels_bundle(pages_file: Path | None = None) -> dict[str, Any]:
    """Aggregate local node + all registered peer nodes (Phone #1 + Phone #2) into one unified Reels Inspector feed."""
    import concurrent.futures
    import json as _json
    import urllib.request
    import block15_account_qa

    local = collect_local_reels_bundle(pages_file=pages_file)
    accounts: list[dict[str, Any]] = list(local.get("accounts") or [])
    local_node_id = str(local.get("node_id") or "").strip().lower()
    seen_node_ids: set[str] = {local_node_id} if local_node_id else set()
    seen_page_keys: set[str] = {
        str(a.get("page_key") or "").strip().lower()
        for a in accounts
        if isinstance(a, dict) and str(a.get("page_key") or "").strip()
    }
    nodes: list[dict[str, Any]] = [
        {
            "node_id": local.get("node_id"),
            "node_label": local.get("node_label"),
            "ok": True,
            "accounts_count": len(accounts),
        }
    ]
    local_tel = local.get("telemetry") if isinstance(local.get("telemetry"), dict) else {}
    merged_lt = dict(local_tel.get("linktwin") or {})
    merged_rt = dict(local_tel.get("runtime") or {})
    merged_warnings: list[str] = list(merged_rt.get("recent_warnings") or [])

    peers = block15_account_qa._safe_peer_endpoints()
    peer_key = block15_account_qa.ensure_qa_peer_key()

    def _fetch_peer(peer: dict[str, str]) -> tuple[dict[str, str], dict[str, Any] | None, str]:
        ep = str(peer.get("endpoint") or "").rstrip("/")
        if not ep:
            return peer, None, "empty endpoint"
        req = urllib.request.Request(
            f"{ep}/api/v1/reels/peer-bundle",
            headers={"X-QA-Peer-Key": peer_key, "Accept": "application/json"},
        )
        try:
            with peer_http.urlopen(req, timeout=8.0) as resp:
                raw = _json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(raw, dict) and raw.get("ok"):
                    return peer, raw, ""
                return peer, None, "invalid peer payload"
        except Exception as exc:
            return peer, None, str(exc)[:120]

    if peers:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(peers))) as ex:
            for peer, pdata, perr in ex.map(_fetch_peer, peers):
                ep = str(peer.get("endpoint") or "").rstrip("/")
                if pdata and isinstance(pdata.get("accounts"), list):
                    peer_nid = str(pdata.get("node_id") or "").strip().lower()
                    if peer_nid and peer_nid in seen_node_ids:
                        continue
                    raw_accs = [a for a in pdata["accounts"] if isinstance(a, dict)]
                    dedup_accs = [
                        a for a in raw_accs
                        if str(a.get("page_key") or "").strip().lower() not in seen_page_keys
                    ]
                    # Self-federation echo guard (e.g., Phone #2 calling itself under alias node_id)
                    if raw_accs and not dedup_accs:
                        continue
                    if peer_nid:
                        seen_node_ids.add(peer_nid)
                    for acc in dedup_accs:
                        pk_norm = str(acc.get("page_key") or "").strip().lower()
                        if pk_norm:
                            seen_page_keys.add(pk_norm)
                        acc["peer_endpoint"] = ep
                        if peer.get("label"):
                            acc["node_label"] = peer["label"]
                        for v in (acc.get("videos") or []):
                            pf = str(v.get("playable_file") or "").strip()
                            if pf:
                                folder = str(v.get("playable_folder") or "auto")
                                v["video_url"] = (
                                    f"/api/v1/reels/peer-video?endpoint={quote(ep, safe='')}"
                                    f"&file={quote(pf, safe='')}&folder={quote(folder, safe='')}"
                                )
                                if v.get("thumb_url"):
                                    v["thumb_url"] = (
                                        f"/api/v1/reels/peer-thumb?endpoint={quote(ep, safe='')}"
                                        f"&file={quote(pf, safe='')}"
                                    )
                    accounts.extend(dedup_accs)
                    nodes.append({
                        "node_id": pdata.get("node_id") or ep,
                        "node_label": peer.get("label") or pdata.get("node_label") or ep,
                        "ok": True,
                        "accounts_count": len(dedup_accs),
                    })
                    ptel = pdata.get("telemetry") if isinstance(pdata.get("telemetry"), dict) else {}
                    plt = ptel.get("linktwin") if isinstance(ptel.get("linktwin"), dict) else {}
                    if int(plt.get("period_total") or 0) > int(merged_lt.get("period_total") or 0):
                        merged_lt = dict(plt)
                    prt = ptel.get("runtime") if isinstance(ptel.get("runtime"), dict) else {}
                    for rk in (
                        "p2_401_24h", "p2_ok_24h", "brave_sends_24h", "turn_blocks_24h",
                        "buyer_profiles_total", "inbound_msgs_total", "outbound_msgs_total",
                        "inbound_msgs_24h", "outbound_msgs_24h",
                    ):
                        merged_rt[rk] = int(merged_rt.get(rk) or 0) + int(prt.get(rk) or 0)
                    for w in (prt.get("recent_warnings") or []):
                        ws = str(w or "").strip()
                        if ws and ws not in merged_warnings and len(merged_warnings) < 6:
                            merged_warnings.append(ws)
                else:
                    nodes.append({
                        "node_id": ep,
                        "node_label": peer.get("label") or ep,
                        "ok": False,
                        "error": perr,
                        "accounts_count": 0,
                    })

    merged_rt["recent_warnings"] = merged_warnings
    sum_views_dedup = sum(int((a.get("summary") or {}).get("total_views") or 0) for a in accounts)
    meta_comments_sum = sum(int((a.get("summary") or {}).get("total_comments_meta") or 0) for a in accounts)
    dm_total = sum(int((a.get("summary") or {}).get("dm_count") or 0) for a in accounts)
    dm_replied = sum(int((a.get("summary") or {}).get("dm_replied_count") or 0) for a in accounts)
    dm_nudges = sum(int((a.get("summary") or {}).get("dm_nudge_count") or 0) for a in accounts)
    public_replied = sum(int((a.get("summary") or {}).get("public_replied_count") or 0) for a in accounts)
    c2dm_replied = sum(int((a.get("summary") or {}).get("c2dm_replied_count") or 0) for a in accounts)
    waiting_sum = sum(int((a.get("summary") or {}).get("waiting_count") or 0) for a in accounts)
    skipped_sum = sum(int((a.get("summary") or {}).get("skipped_count") or 0) for a in accounts)
    locked_sum = sum(int((a.get("summary") or {}).get("locked_count") or 0) for a in accounts)
    total_replies_sent = sum(
        int((a.get("summary") or {}).get("total_replies_sent") or (a.get("summary") or {}).get("replied_count") or 0)
        for a in accounts
    )
    replied_24h_sum = sum(int((a.get("summary") or {}).get("replied_24h") or 0) for a in accounts)
    dm_replied_24h_sum = sum(int((a.get("summary") or {}).get("dm_replied_24h") or 0) for a in accounts)

    fleet_totals = {
        "accounts": len(accounts),
        "videos": sum(int((a.get("summary") or {}).get("total_videos") or 0) for a in accounts),
        "playable_videos": sum(
            1 for a in accounts for v in (a.get("videos") or []) if str(v.get("video_url") or "").strip()
        ),
        "views": sum(int((a.get("summary") or {}).get("page_views_30d") or (a.get("summary") or {}).get("total_views") or 0) for a in accounts),
        "video_views_sum": sum_views_dedup,
        "clicks": sum(int((a.get("summary") or {}).get("linktwin_clicks") or 0) for a in accounts),
        "comments_ledger": sum(int((a.get("summary") or {}).get("total_comments_ledger") or 0) for a in accounts),
        "meta_comments": meta_comments_sum,
        "dm_total": dm_total,
        "dm_replied": dm_replied,
        "dm_nudges": dm_nudges,
        "public_replied": public_replied,
        "c2dm_replied": c2dm_replied,
        "waiting": waiting_sum,
        "skipped": skipped_sum,
        "locked": locked_sum,
        "total_replies_sent": total_replies_sent,
        "replied_24h": replied_24h_sum,
        "dm_replied_24h": dm_replied_24h_sum,
        "sales_usd": round(sum(float((a.get("summary") or {}).get("sales_usd_30d") or 0.0) for a in accounts), 2),
        "us_pct_external": merged_lt.get("us_pct_external"),
        "external_clicks": int(merged_lt.get("external_total") or 0),
        "morocco_dev_clicks": int(merged_lt.get("morocco_dev_clicks") or 0),
        "purchases": int(merged_lt.get("purchases") or 0),
        "added_to_cart": int(merged_lt.get("added_to_cart") or 0),
    }
    return {
        "ok": True,
        "ts": time.time(),
        "meta_synced_at": local.get("meta_synced_at") or "",
        "nodes": nodes,
        "totals": fleet_totals,
        "telemetry": {
            "linktwin": merged_lt,
            "runtime": merged_rt,
        },
        "accounts": accounts,
    }
