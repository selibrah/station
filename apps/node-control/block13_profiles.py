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
from pathlib import Path
from typing import Any
from urllib.parse import quote

import block2_ai
import block3_closer
import block4_comments
import block5_links
import block6_factory
import block7_publisher
import pages_registry

ACCENT_MAP: dict[str, str] = {
    "sofia": "sofia",
    "carlos": "carlos",
    "lupita": "lupita",
    "maya": "maya",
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
    return (
        filename.replace("02_", "")
        .replace("03_", "")
        .replace("04_", "")
        .replace("05_", "")
    )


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


def collect_profiles_overview(pages_file: Path | None = None) -> dict[str, Any]:
    """Aggregate all character profiles, assets, health checks, metrics, reels, and schedules."""
    now = time.time()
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

    return {
        "ok": True,
        "summary": {
            "total_profiles": len(profiles),
            "active_profiles": sum(1 for p in profiles if p["enabled"]),
            "total_ready_reels": len(ready_reels_raw),
            "total_scheduled": total_scheduled,
            "total_dms_today": total_dms_today,
            "total_c2dm_today": total_c2dm_today,
            "total_public_today": total_public_today,
            "total_pub_today": total_pub_today,
        },
        "profiles": profiles,
    }
