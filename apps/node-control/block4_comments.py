#!/usr/bin/env python3
"""
block4_comments.py — Block 4: Native Android Brave Facebook Comments & C2DM Engine

Runs 100% standalone on the phone (0 Meta API, 0 Mac). Shares _BRAVE_LOCK with Block 3
so DM Auto-Closer and Comments/C2DM never collide on Brave.

Hard Safety Invariants:
  1. Strict 0-URL rule in all public Facebook comment replies (enforced by linter).
  2. Strict C2DM ceilings persisted in SQLite (<= 6/hr, <= 60/day, kind='c2dm').
  3. Public comment reply ceilings persisted in SQLite (<= 15/hr, <= 120/day, kind='public_comment').
  4. C2DM Header-Lock inside Meta Business Suite's "Reply in Messenger" modal before pasting/sending.
  5. Strict asset_id=1538603465993151 + PageValidity checkpoint guard.
  6. Auto-ingests Hot commenters into buyer_memory.py (Personas + Clientele DNA).
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import block2_ai
import block3_closer
import buyer_memory
import pages_registry

PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
DEFAULT_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
DEFAULT_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
BIO_LINK = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")
_CUR_PAGE = threading.local()
_PAGE_ROTATE_IDX = 0


def _get_cur_page() -> dict[str, Any] | None:
    return getattr(_CUR_PAGE, "page", None)


def _set_cur_page(page: dict[str, Any] | None) -> None:
    _CUR_PAGE.page = page


def _cur_aid() -> str:
    return str((_get_cur_page() or {}).get("asset_id") or DEFAULT_ASSET_ID)


def _cur_page() -> str:
    return str((_get_cur_page() or {}).get("page_name") or DEFAULT_PAGE_NAME)


def _cur_bio() -> str:
    return str((_get_cur_page() or {}).get("bio_link") or BIO_LINK)


def _cur_voice() -> str:
    return str((_get_cur_page() or {}).get("voice_style") or "a warm US Hispanic wellness creator (45+)")

COMMENT_HOT_RE = re.compile(
    r"(precio|cu[aá]nto(\s+vale)?|cuestan|comprar|consigo|d[oó]nde\s+lo\s+consigo|"
    r"me\s+interesa|para\s+qu[eé]\s+sirve|sin\s+tarjeta|gotas|diabetes|env[ií]an|"
    r"necesito|quiero|d[oó]nde|amazon|amason|berberina|verberina|gomita|frasco|dosis|"
    r"una\s+y\s+t[uú]\s+dices|c[oó]mo\s+se\s+toman|az[uú]car|azucar|yes|s[ií]|info|"
    r"link|enlace|tarjeta|california|texas|florida)",
    re.I,
)
COMMENT_LOW_RE = re.compile(r"^(?:[\s,]*(?:gracias|am[eé]n|bendiciones|bonito|hermosa|saludos|ok|👍|❤️|🙏))+[\s!?.]*$", re.I)

_COMMENTS_CACHE: dict[str, Any] = {
    "last_scan_ts": 0.0,
    "posts": [],
    "active_post_title": "",
    "comments": [],
    "active_draft": None,
}

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
AUTO_CFG_FILE = DATA_DIR / "block4_auto.json"
DEFAULT_AUTO_CONFIG: dict[str, Any] = {
    "paused": False,
    "sweep_interval_sec": 360,   # 6 min rotating across 3 active pages -> ~18 min/page
    "max_per_sweep": 2,          # Up to 2 hot commenters per sweep (under 6/hr per-page C2DM cap)
    "min_score": 65,             # Hot + high-intent Spanish questions (aligned with Sprint A C2DM floor)
    "send_c2dm": True,           # Dual: 0-link public reply + Header-Locked C2DM
    "max_posts_check": 4,        # Inspect up to top 4 Reels per page
    "circadian_sleep_enabled": True,
}

_AUTO_SWEEP_LOCK = threading.Lock()
_AUTO_STATE: dict[str, Any] = {
    "running_sweep": False,
    "state": "idle",
    "current_author": "",
    "last_sweep_ts": 0.0,
    "next_sweep_ts": 0.0,
    "sweeps_total": 0,
    "auto_public_total": 0,
    "auto_c2dm_total": 0,
    "last_summary": "Ready (anti-ban 12m cadence · max 1/sweep)",
    "last_error": "",
    "recent_fail_authors": {},
}


def load_auto_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_AUTO_CONFIG)
    try:
        if AUTO_CFG_FILE.exists():
            raw = json.loads(AUTO_CFG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
    except Exception:
        pass
    cfg["paused"] = bool(cfg.get("paused", False))
    cfg["sweep_interval_sec"] = max(240, min(1800, int(cfg.get("sweep_interval_sec", 360))))
    cfg["max_per_sweep"] = max(1, min(3, int(cfg.get("max_per_sweep", 2))))
    cfg["min_score"] = max(60, min(95, int(cfg.get("min_score", 65))))
    cfg["send_c2dm"] = bool(cfg.get("send_c2dm", True))
    cfg["max_posts_check"] = max(1, min(5, int(cfg.get("max_posts_check", 4))))
    cfg["circadian_sleep_enabled"] = bool(cfg.get("circadian_sleep_enabled", True))
    return cfg


def save_auto_config(updates: dict[str, Any]) -> dict[str, Any]:
    cfg = load_auto_config()
    if "paused" in updates:
        cfg["paused"] = bool(updates["paused"])
    if "sweep_interval_sec" in updates:
        cfg["sweep_interval_sec"] = max(360, min(1800, int(updates["sweep_interval_sec"])))
    if "max_per_sweep" in updates:
        cfg["max_per_sweep"] = max(1, min(2, int(updates["max_per_sweep"])))
    if "min_score" in updates:
        cfg["min_score"] = max(70, min(95, int(updates["min_score"])))
    if "send_c2dm" in updates:
        cfg["send_c2dm"] = bool(updates["send_c2dm"])
    if "max_posts_check" in updates:
        cfg["max_posts_check"] = max(1, min(3, int(updates["max_posts_check"])))
    if "circadian_sleep_enabled" in updates:
        cfg["circadian_sleep_enabled"] = bool(updates["circadian_sleep_enabled"])
    AUTO_CFG_FILE.parent.mkdir(parents=True, exist_ok=True)
    AUTO_CFG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def is_comments_paused() -> bool:
    return bool(load_auto_config().get("paused", False))


def set_comments_paused(paused: bool) -> bool:
    return bool(save_auto_config({"paused": bool(paused)}).get("paused", False))


def select_auto_comment_candidates(
    comments: list[dict[str, Any]],
    *,
    min_score: int = 80,
    max_per_sweep: int = 1,
    send_c2dm: bool = True,
    recent_fail_authors: dict[str, float] | None = None,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Pure fail-closed candidate selector: hot only, zero duplicates, respects human mute & 30m fail cooldown."""
    t_now = time.time() if now is None else now
    fails = recent_fail_authors or {}
    eligible: list[dict[str, Any]] = []
    seen_authors: set[str] = set()
    for c in comments:
        if c.get("tier") in ("page", "handled"):
            continue
        if int(c.get("score") or 0) < min_score:
            continue
        wants_pub = bool(c.get("needs_reply"))
        wants_c2dm = bool(send_c2dm and c.get("c2dm_eligible") and c.get("has_c2dm"))
        if not (wants_pub or wants_c2dm):
            continue
        if c.get("human_muted") or c.get("vip_alert"):
            continue
        akey = (c.get("author") or "").strip().lower()
        if not akey or akey in seen_authors:
            continue
        if (t_now - float(fails.get(akey, 0.0))) < 1800.0:
            continue
        seen_authors.add(akey)
        eligible.append(c)
        if len(eligible) >= max_per_sweep:
            break
    return eligible


def get_auto_status() -> dict[str, Any]:
    cfg = load_auto_config()
    now = time.time()
    next_in = max(0, int(_AUTO_STATE["next_sweep_ts"] - now)) if (_AUTO_STATE["next_sweep_ts"] > now and not cfg["paused"]) else 0
    return {
        "paused": cfg["paused"],
        "running_sweep": bool(_AUTO_STATE["running_sweep"]),
        "state": "paused" if cfg["paused"] and not _AUTO_STATE["running_sweep"] else _AUTO_STATE["state"],
        "current_author": _AUTO_STATE["current_author"],
        "last_sweep_ts": _AUTO_STATE["last_sweep_ts"],
        "next_sweep_in_sec": next_in,
        "sweeps_total": _AUTO_STATE["sweeps_total"],
        "auto_public_total": _AUTO_STATE["auto_public_total"],
        "auto_c2dm_total": _AUTO_STATE["auto_c2dm_total"],
        "last_summary": _AUTO_STATE["last_summary"],
        "last_error": _AUTO_STATE["last_error"],
        "config": cfg,
    }


def run_auto_comments_sweep(on_event: Any = None, *, force: bool = False, page: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run one safe, anti-ban autonomous Comments + C2DM sweep (supports Multi-Page rotation)."""
    def log(lvl: str, msg: str) -> None:
        if callable(on_event):
            try:
                on_event(lvl, msg)
            except Exception:
                pass

    cfg = load_auto_config()
    if cfg["paused"] and not force:
        _AUTO_STATE["state"] = "paused"
        return {"ok": True, "skipped": True, "reason": "Auto-Comments paused"}
    if not force and cfg.get("circadian_sleep_enabled", True) and block3_closer.is_us_sleep_window():
        _AUTO_STATE["state"] = "sleeping_circadian"
        _AUTO_STATE["last_summary"] = "Sleeping (01:00–07:00 EST anti-ban window)"
        return {"ok": True, "skipped": True, "reason": "Sleeping (01:00–07:00 EST anti-ban window)"}

    busy, busy_reason = block3_closer._is_phone_busy_with_chrome_or_locked()
    if busy:
        _AUTO_STATE["last_summary"] = f"Deferred: {busy_reason}"
        return {"ok": True, "skipped": True, "reason": busy_reason}

    if block3_closer.get_auto_status().get("running_sweep"):
        _AUTO_STATE["last_summary"] = "Deferred: Block 3 DM sweep active"
        return {"ok": True, "skipped": True, "reason": "Block 3 DM sweep active"}

    if not _AUTO_SWEEP_LOCK.acquire(blocking=False):
        return {"ok": True, "skipped": True, "reason": "Auto-Comments sweep already running"}

    pub_sent: list[str] = []
    c2dm_sent: list[str] = []
    _set_cur_page(page)
    try:
        _AUTO_STATE["running_sweep"] = True
        _AUTO_STATE["state"] = "scanning"
        _AUTO_STATE["current_author"] = ""
        _AUTO_STATE["active_page_name"] = _cur_page()
        _AUTO_STATE["last_error"] = ""
        _AUTO_STATE["sweeps_total"] += 1

        rates = get_comment_rates()
        if not rates["public_comment"]["allowed"] and not rates["c2dm"]["allowed"]:
            _AUTO_STATE["last_summary"] = "Resting: Hourly/daily comment & C2DM caps reached"
            return {"ok": True, "skipped": True, "reason": "Caps reached"}

        scan = scan_facebook_comments()
        comments = scan.get("comments") or []
        posts = scan.get("posts") or []

        def enrich_flags(clist: list[dict[str, Any]]) -> list[dict[str, Any]]:
            out = []
            for cm in clist:
                prof = buyer_memory.get_buyer_profile(cm["author"]) if cm.get("author") else None
                item = dict(cm)
                if prof:
                    item["human_muted"] = bool(prof.get("human_muted"))
                    item["vip_alert"] = prof.get("vip_alert") or ""
                out.append(item)
            return out

        candidates = select_auto_comment_candidates(
            enrich_flags(comments),
            min_score=cfg["min_score"],
            max_per_sweep=cfg["max_per_sweep"],
            send_c2dm=cfg["send_c2dm"] and rates["c2dm"]["allowed"],
            recent_fail_authors=_AUTO_STATE["recent_fail_authors"],
        )

        # If current Reel has 0 unhandled hot commenters, inspect next top Reels (up to max_posts_check)
        # Do NOT skip top posts solely because has_new==False (viral Reels often have remaining unhandled commenters)
        if not candidates and len(posts) > 1 and cfg["max_posts_check"] > 1:
            active_t = (scan.get("active_post_title") or "").strip().lower()
            ordered_posts = sorted(posts, key=lambda p: 0 if p.get("has_new") else 1)
            checked = 1
            for p in ordered_posts:
                if checked >= cfg["max_posts_check"]:
                    break
                if active_t and active_t[:25] in (p.get("title") or "").lower():
                    continue
                checked += 1
                scan2 = scan_facebook_comments(post_ref=p["ref"])
                candidates = select_auto_comment_candidates(
                    enrich_flags(scan2.get("comments") or []),
                    min_score=cfg["min_score"],
                    max_per_sweep=cfg["max_per_sweep"],
                    send_c2dm=cfg["send_c2dm"] and rates["c2dm"]["allowed"],
                    recent_fail_authors=_AUTO_STATE["recent_fail_authors"],
                )
                if candidates:
                    break

        if not candidates:
            _AUTO_STATE["last_summary"] = f"Checked Reels ({len(posts)} posts) — 0 new hot commenters >= {cfg['min_score']}"
            return {"ok": True, "public_sent": [], "c2dm_sent": []}

        for idx, cand in enumerate(candidates):
            author = cand["author"]
            _AUTO_STATE["state"] = "drafting"
            _AUTO_STATE["current_author"] = author
            if idx > 0:
                time.sleep(random.uniform(14.0, 24.0))

            draft = draft_comment_and_c2dm(author, cand["text"])
            if not draft.get("ok"):
                _AUTO_STATE["recent_fail_authors"][author.lower()] = time.time()
                log("warn", f"Auto-Comments draft failed for {author}: {draft.get('error')}")
                continue

            did_pub = False
            did_c2dm = False
            rates_now = get_comment_rates()

            # 1. Public 0-Link Reply
            if cand.get("needs_reply") and rates_now["public_comment"]["allowed"] and draft.get("public_lint_ok"):
                _AUTO_STATE["state"] = "posting_public"
                p_res = send_public_comment_reply(author, draft["public_reply"])
                if p_res.get("sent"):
                    did_pub = True
                    pub_sent.append(author)
                    _AUTO_STATE["auto_public_total"] += 1
                    log("ok", f"Auto-Comments POSTED 0-link reply to {author} ({p_res.get('latency_ms')}ms)")
                else:
                    log("warn", f"Auto-Comments public reply skipped for {author}: {p_res.get('error')}")

            # 2. Human anti-ban pause (10-18s) before opening Header-Locked C2DM modal
            wants_c2 = bool(cfg["send_c2dm"] and cand.get("c2dm_eligible") and cand.get("has_c2dm") and rates_now["c2dm"]["allowed"] and draft.get("c2dm_lint_ok"))
            if wants_c2:
                if did_pub:
                    _AUTO_STATE["state"] = "anti_ban_pause"
                    time.sleep(random.uniform(10.0, 18.0))
                _AUTO_STATE["state"] = "sending_c2dm"
                c_res = send_c2dm_private_reply(author, draft["c2dm_reply"])
                if c_res.get("sent"):
                    did_c2dm = True
                    c2dm_sent.append(author)
                    _AUTO_STATE["auto_c2dm_total"] += 1
                    log("ok", f"Auto-Comments SENT Header-Locked C2DM to {author} ({c_res.get('latency_ms')}ms)")
                else:
                    err_s = str(c_res.get("error") or "")
                    if "no 'send message' button" in err_s.lower():
                        # Self-healing skip cache: stop retrying commenters who lack C2DM button for 12h
                        _AUTO_STATE["recent_fail_authors"][author.lower()] = time.time() + 43200.0
                    log("warn", f"Auto-Comments C2DM skipped for {author}: {err_s}")

            if not did_pub and not did_c2dm:
                _AUTO_STATE["recent_fail_authors"][author.lower()] = time.time()

        _AUTO_STATE["last_summary"] = (
            f"Handled {', '.join(dict.fromkeys(pub_sent + c2dm_sent))} (pub:{len(pub_sent)} · c2dm:{len(c2dm_sent)})"
            if (pub_sent or c2dm_sent)
            else "Checked comments — 0 delivered this cycle"
        )
        return {"ok": True, "public_sent": pub_sent, "c2dm_sent": c2dm_sent}
    except block3_closer.CloserSafetyAbort as e:
        msg = str(e)
        _AUTO_STATE["last_error"] = msg
        if any(k in msg.lower() for k in ("checkpoint", "captcha", "login", "asset_id")):
            set_comments_paused(True)
            _AUTO_STATE["last_summary"] = f"AUTO-PAUSED (Safety): {msg}"
            log("fault", f"Auto-Comments AUTO-PAUSED on safety guard: {msg}")
        else:
            _AUTO_STATE["last_summary"] = f"Deferred: {msg}"
            log("warn", f"Auto-Comments deferred: {msg}")
        return {"ok": False, "error": msg}
    except Exception as e:
        _AUTO_STATE["last_error"] = str(e)[:180]
        _AUTO_STATE["last_summary"] = f"Sweep error: {str(e)[:100]}"
        log("warn", f"Auto-Comments error: {str(e)[:140]}")
        return {"ok": False, "error": str(e)[:180]}
    finally:
        _set_cur_page(None)
        _AUTO_STATE["running_sweep"] = False
        _AUTO_STATE["current_author"] = ""
        _AUTO_STATE["last_sweep_ts"] = time.time()
        _AUTO_STATE["state"] = "paused" if is_comments_paused() else "idle"
        _AUTO_SWEEP_LOCK.release()


def auto_comments_daemon_loop(on_event: Any = None) -> None:
    """Staggered 24/7 anti-ban background loop for Facebook Comments & C2DM (rotates across all active pages)."""
    global _PAGE_ROTATE_IDX
    # Staggered boot delay (75s) so Block 3 runs first and loops stay out-of-phase
    for _ in range(37):
        time.sleep(2.0)
    while True:
        try:
            cfg = load_auto_config()
            interval = cfg["sweep_interval_sec"] + random.randint(0, 45)
            if not cfg["paused"]:
                if cfg.get("circadian_sleep_enabled", True) and block3_closer.is_us_sleep_window():
                    _AUTO_STATE["state"] = "sleeping_circadian"
                    _AUTO_STATE["last_summary"] = "Sleeping (01:00–07:00 EST anti-ban window)"
                    _AUTO_STATE["next_sweep_ts"] = 0.0
                    time.sleep(30.0)
                    continue
                active_pages = pages_registry.get_active_pages()
                if active_pages:
                    pg = active_pages[_PAGE_ROTATE_IDX % len(active_pages)]
                    _PAGE_ROTATE_IDX += 1
                    run_auto_comments_sweep(on_event=on_event, force=False, page=pg)
            _AUTO_STATE["next_sweep_ts"] = time.time() + interval
            waited = 0
            while waited < interval:
                time.sleep(2.0)
                waited += 2
                if is_comments_paused():
                    _AUTO_STATE["next_sweep_ts"] = 0.0
                    break
            while is_comments_paused():
                time.sleep(3.0)
        except Exception as e:
            _AUTO_STATE["last_error"] = str(e)[:180]
            if callable(on_event):
                try:
                    on_event("fault", f"Auto-Comments daemon fault: {str(e)[:140]}")
                except Exception:
                    pass
            time.sleep(15.0)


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


def get_comment_rates(
    db_path: Path | None = None,
    asset_id: str | None = None,
    all_pages: bool = False,
) -> dict[str, Any]:
    conn = block3_closer.init_db(db_path)
    aid = str(asset_id or _cur_aid())
    try:
        now = time.time()
        fleet_c2dm_hr = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='c2dm' AND ts>=?", (now - 3600,)).fetchone()[0]
        fleet_pub_hr = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='public_comment' AND ts>=?", (now - 3600,)).fetchone()[0]
        if all_pages:
            c2dm_hr = fleet_c2dm_hr
            c2dm_day = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='c2dm' AND ts>=?", (now - 86400,)).fetchone()[0]
            pub_hr = fleet_pub_hr
            pub_day = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='public_comment' AND ts>=?", (now - 86400,)).fetchone()[0]
            dedup_rows = conn.execute(
                "SELECT kind, buyer_name FROM brave_sends WHERE kind IN ('c2dm', 'public_comment') AND ts>=?",
                (now - 86400,),
            ).fetchall()
            rows = conn.execute(
                "SELECT ts, kind, buyer_name, reply_text, asset_id FROM brave_sends WHERE kind IN ('c2dm', 'public_comment') ORDER BY ts DESC LIMIT 18",
            ).fetchall()
        else:
            c2dm_hr = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='c2dm' AND asset_id=? AND ts>=?", (aid, now - 3600)).fetchone()[0]
            c2dm_day = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='c2dm' AND asset_id=? AND ts>=?", (aid, now - 86400)).fetchone()[0]
            pub_hr = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='public_comment' AND asset_id=? AND ts>=?", (aid, now - 3600)).fetchone()[0]
            pub_day = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='public_comment' AND asset_id=? AND ts>=?", (aid, now - 86400)).fetchone()[0]
            dedup_rows = conn.execute(
                "SELECT kind, buyer_name FROM brave_sends WHERE kind IN ('c2dm', 'public_comment') AND asset_id=? AND ts>=?",
                (aid, now - 86400),
            ).fetchall()
            rows = conn.execute(
                "SELECT ts, kind, buyer_name, reply_text, asset_id FROM brave_sends WHERE kind IN ('c2dm', 'public_comment') AND asset_id=? ORDER BY ts DESC LIMIT 12",
                (aid,),
            ).fetchall()
        recent_c2dm = {r[1].strip().lower() for r in dedup_rows if r[0] == "c2dm" and r[1]}
        recent_pub = {r[1].strip().lower() for r in dedup_rows if r[0] == "public_comment" and r[1]}
    finally:
        conn.close()

    sim_limits = pages_registry.get_fleet_sim_limits()
    fleet_max_c2dm_hr = int(sim_limits["max_c2dm_hr"])
    fleet_max_pub_hr = int(sim_limits["max_public_hr"])
    if all_pages:
        c2dm_max_hr = fleet_max_c2dm_hr
        pub_max_hr = fleet_max_pub_hr
        per_page = sim_limits.get("per_page") or {}
        c2dm_max_day = sum(int(p.get("c2dm_day_cap") or 0) for p in per_page.values()) or 120
        pub_max_day = sum(int(p.get("public_day_cap") or 0) for p in per_page.values()) or 250
        ramp_label = f"Fleet ({sim_limits.get('active_page_count', 1)} pages)"
    else:
        page_lim = pages_registry.get_effective_page_limits_by_asset(aid)
        c2dm_max_hr = int(page_lim["c2dm_hr_cap"])
        c2dm_max_day = int(page_lim["c2dm_day_cap"])
        pub_max_hr = int(page_lim["public_hr_cap"])
        pub_max_day = int(page_lim["public_day_cap"])
        ramp_label = str(page_lim.get("ramp_label") or "Mature")

    return {
        "c2dm": {
            "hr_count": c2dm_hr,
            "max_hr": c2dm_max_hr,
            "day_count": c2dm_day,
            "max_day": c2dm_max_day,
            "fleet_hr_count": fleet_c2dm_hr,
            "fleet_max_hr": fleet_max_c2dm_hr,
            "ramp_label": ramp_label,
            "allowed": (c2dm_hr < c2dm_max_hr) and (c2dm_day < c2dm_max_day) and (fleet_c2dm_hr < fleet_max_c2dm_hr),
        },
        "public_comment": {
            "hr_count": pub_hr,
            "max_hr": pub_max_hr,
            "day_count": pub_day,
            "max_day": pub_max_day,
            "fleet_hr_count": fleet_pub_hr,
            "fleet_max_hr": fleet_max_pub_hr,
            "ramp_label": ramp_label,
            "allowed": (pub_hr < pub_max_hr) and (pub_day < pub_max_day) and (fleet_pub_hr < fleet_max_pub_hr),
        },
        "recent_actions": [
            {
                "ts": float(r[0]),
                "time": time.strftime("%m-%d %H:%M", time.localtime(float(r[0]))),
                "kind": r[1],
                "author": r[2],
                "text": r[3],
                "asset_id": str(r[4] or ""),
            }
            for r in rows
        ],
        "recent_c2dm_24h": recent_c2dm,
        "recent_pub_24h": recent_pub,
    }


UI_CHROME_AUTHOR_DENYLIST = (
    "view information about",
    "identity badge",
    "top fan",
    "most relevant",
    "all comments",
    "hide or report",
    "write a comment",
    "write a public comment",
    "see more",
    "meta symbol",
    "message settings",
)


def score_comment(author: str, text: str, *, already_c2dm: bool = False, already_replied: bool = False) -> dict[str, Any]:
    t = (text or "").strip()
    a_low = (author or "").strip().lower()
    if not a_low or any(bad in a_low for bad in UI_CHROME_AUTHOR_DENYLIST):
        return {"score": 0, "tier": "page", "c2dm_eligible": False, "needs_reply": False, "reason": "Meta UI chrome ignored"}
    if a_low == _cur_page().lower():
        return {"score": 0, "tier": "page", "c2dm_eligible": False, "needs_reply": False, "reason": f"{_cur_page()}'s own comment"}
    if already_c2dm and already_replied:
        return {"score": 10, "tier": "handled", "c2dm_eligible": False, "needs_reply": False, "reason": "Public + C2DM already sent"}
    if COMMENT_LOW_RE.match(t):
        return {"score": 45, "tier": "warm", "c2dm_eligible": False, "needs_reply": not already_replied, "reason": "Friendly reaction (public reply only, skip C2DM)"}

    hits = COMMENT_HOT_RE.findall(t)
    if hits:
        score = min(98, 82 + len(hits) * 6)
        return {
            "score": score,
            "tier": "hot",
            "c2dm_eligible": not already_c2dm,
            "needs_reply": not already_replied,
            "reason": f"Buying/product intent ({hits[0]})",
        }
    if len(t) >= 6:
        return {
            "score": 68,
            "tier": "warm",
            "c2dm_eligible": not already_c2dm,
            "needs_reply": not already_replied,
            "reason": "Comment inquiry (public reply + C2DM eligible)",
        }
    return {"score": 40, "tier": "low", "c2dm_eligible": False, "needs_reply": False, "reason": "Short / low signal"}


def lint_public_comment_reply(text: str) -> tuple[bool, list[str]]:
    """Enforce strict 0-URL & short public comment compliance (Meta anti-spam + 150% Bio rule)."""
    clean = block2_ai.sanitize_plain_text(text)
    ok, issues = block2_ai.lint_sofia_text(clean, require_amazon=False, forbid_urls=True)
    if re.search(
        r"(https?://|www\.|linktw\.in|amzn\.to|bit\.ly|tinyurl\.com|amazon\.[a-z]{2,}|\b[a-z0-9-]+\.(com|net|org|co|in|io|ly|to|me|shop|store)(?:/|\b))",
        clean,
        re.I,
    ):
        issues.append("Domain/link pattern blocked in public comments (0 links rule)")
    if len(clean) > 160:
        issues.append(f"Public comment too long ({len(clean)} chars > 160)")
    return len(issues) == 0, issues


def parse_comment_posts(snap: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse left-column Reel/Post list from business.facebook.com/latest/inbox/facebook."""
    els = snap.get("elements") or []
    posts: list[dict[str, Any]] = []
    i = 0
    while i < len(els):
        el = els[i]
        if el.get("role") == "image" and el.get("label") == "Facebook":
            title, snippet, day, ref = "", "", "", ""
            for j in range(i + 1, min(i + 6, len(els))):
                sub = els[j]
                if sub.get("role") == "text":
                    lbl = (sub.get("label") or "").strip()
                    if not title:
                        title = lbl
                        ref = f"@{sub.get('ref')}"
                    elif not snippet:
                        snippet = lbl
                    elif not day:
                        day = lbl
            if title and ref:
                posts.append({
                    "ref": ref,
                    "title": title[:110],
                    "snippet": snippet[:120],
                    "day": day,
                    "has_new": not snippet.startswith(_cur_page()),
                })
        i += 1
    return posts


def parse_post_comments(
    snap: dict[str, Any],
    recent_c2dm_24h: set[str] | None = None,
    recent_pub_24h: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Parse individual buyer comments + exact Reply & Send message refs in the right comment pane."""
    els = snap.get("elements") or []
    c2dm_set = recent_c2dm_24h or set()
    pub_set = recent_pub_24h or set()

    # Locate each comment block anchored around its "Reply" + "Send message" action buttons (x >= 440)
    comments: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for i, el in enumerate(els):
        b = el.get("bounds") or [0, 0, 0, 0]
        if el.get("role") == "button" and el.get("label") == "Reply" and b[0] >= 440:
            # Find sibling Send message button right after Reply
            send_msg_ref = ""
            for k in range(i + 1, min(i + 4, len(els))):
                if els[k].get("role") == "button" and els[k].get("label") == "Send message":
                    send_msg_ref = f"@{els[k]['ref']}"
                    break

            # Walk backward 1..7 elements to find author button, age button, and comment text
            author, age, text = "", "", ""
            for k in range(i - 1, max(-1, i - 8), -1):
                prev = els[k]
                pb = prev.get("bounds") or [0, 0, 0, 0]
                plbl = (prev.get("label") or "").strip()
                if pb[0] < 440 or not plbl:
                    continue
                if plbl in ("Like", "React", "Reply", "Send message", "Hide", "See translation"):
                    continue
                if prev.get("role") == "text" and not text:
                    text = plbl
                elif prev.get("role") == "button":
                    if re.match(r"^\d+[smhdw]$", plbl) and not age:
                        age = plbl
                    elif (
                        not author
                        and plbl not in ("Newest\ufeff", "View more comments", "Play", "Settings", "Captions")
                        and not any(bad in plbl.lower() for bad in ("view information about", "identity badge", "top fan", "most relevant", "all comments", "hide or report"))
                    ):
                        author = plbl
                        break

            if author and text:
                dedupe = f"{author.lower()}|{text.lower()[:40]}"
                if dedupe in seen_keys:
                    continue
                seen_keys.add(dedupe)
                scored = score_comment(
                    author,
                    text,
                    already_c2dm=(author.lower() in c2dm_set),
                    already_replied=(author.lower() in pub_set),
                )
                comments.append({
                    "author": author,
                    "age": age,
                    "text": text,
                    "reply_ref": f"@{el['ref']}",
                    "c2dm_ref": send_msg_ref,
                    "has_c2dm": bool(send_msg_ref),
                    **scored,
                })

    comments.sort(key=lambda c: (0 if c["c2dm_eligible"] else (1 if c["needs_reply"] else 2), -c["score"]))
    return comments


def _snap_comments_page(navigate: bool = False) -> dict[str, Any]:
    if navigate:
        aid = _cur_aid()
        url = f"https://business.facebook.com/latest/inbox/facebook?asset_id={aid}"
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG, "url": url}, timeout=10.0)
        block3_closer.note_navigated_asset_id(aid)
        time.sleep(3.5)
    ok, _, _, data = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
    return data if (ok and isinstance(data, dict)) else {"ok": False, "error": str(data)}


def scan_facebook_comments(post_ref: str = "") -> dict[str, Any]:
    """Scan Facebook Reels posts & comments directly in Brave (read-only, acquires _BRAVE_LOCK)."""
    aid = _cur_aid()
    with block3_closer._BRAVE_LOCK:
        snap = _snap_comments_page(navigate=False)
        url = block3_closer.extract_url_bar(snap) if snap.get("ok") else ""
        m_open = any("Reply in Messenger" in (e.get("label") or "") for e in (snap.get("elements") or []))
        on_fb_comments = (
            snap.get("ok")
            and not m_open
            and (snap.get("package") or "").lower() == BRAVE_PKG
            and "inbox/facebook" in url
            and block3_closer.url_matches_asset_id(url, aid)
        )
        if not on_fb_comments:
            snap = _snap_comments_page(navigate=True)
            for _ in range(5):
                if parse_comment_posts(snap):
                    time.sleep(1.5)
                    snap = _snap_comments_page(navigate=False)
                    break
                time.sleep(1.5)
                snap = _snap_comments_page(navigate=False)

        block3_closer.assert_brave_valid(snap)
        verified_aid = block3_closer.verify_asset_id(snap, aid)

        posts = parse_comment_posts(snap)
        rates = get_comment_rates()

        # Open target post (or first post with new comments) if comments pane isn't showing comments yet
        comments = parse_post_comments(snap, rates["recent_c2dm_24h"], rates["recent_pub_24h"])
        chosen_post_title = _COMMENTS_CACHE.get("active_post_title") or ""
        tap_ref = post_ref
        if not tap_ref and not comments and posts:
            first_new = next((p for p in posts if p["has_new"]), posts[0])
            tap_ref = first_new["ref"]
            chosen_post_title = first_new["title"]
        elif tap_ref:
            m = next((p for p in posts if p["ref"] == tap_ref), None)
            if m:
                chosen_post_title = m["title"]

        if tap_ref:
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": tap_ref}, timeout=8.0)
            time.sleep(2.4)
            snap = _snap_comments_page(navigate=False)
            block3_closer.assert_brave_valid(snap)
            comments = parse_post_comments(snap, rates["recent_c2dm_24h"], rates["recent_pub_24h"])
            if not posts:
                posts = parse_comment_posts(snap)

        # Ingest commenters into shared Buyer Memory & Clientele DNA (0 LLM tokens!)
        for c in comments:
            if c["tier"] != "page":
                prof = buyer_memory.ingest_buyer_touchpoint(c["author"], inbound_messages=[c["text"]])
                c["persona_badge"] = prof.get("persona_badge", "Curious")
                c["city_state"] = prof.get("city_state", "")

        _COMMENTS_CACHE["last_scan_ts"] = time.time()
        _COMMENTS_CACHE["posts"] = posts
        _COMMENTS_CACHE["active_post_title"] = chosen_post_title
        _COMMENTS_CACHE["comments"] = comments

        hot_cnt = sum(1 for c in comments if c["tier"] == "hot")
        c2dm_ready = sum(1 for c in comments if c["c2dm_eligible"] and c["has_c2dm"])
        return {
            "ok": True,
            "asset_id_verified": verified_aid,
            "posts_count": len(posts),
            "active_post_title": chosen_post_title,
            "comments_count": len(comments),
            "hot_count": hot_cnt,
            "c2dm_eligible_count": c2dm_ready,
            "posts": posts,
            "comments": comments,
        }


def _lint_c2dm_with_bio(text: str) -> tuple[bool, list[str]]:
    ok, issues = block2_ai.lint_sofia_text(text, require_amazon=True, forbid_urls=False)
    bio = _cur_bio()
    bio_slug = bio.lower().split("://", 1)[-1].rstrip("/")
    if bio_slug and bio_slug not in (text or "").lower():
        issues = list(issues) + [f"Missing required bio link ({bio})"]
        ok = False
    return ok, issues


def parse_dual_draft_output(raw_text: str) -> tuple[str, str]:
    """Parse combined single-call Pocket AI output ('PUBLIC: ...' / 'C2DM: ...') into (public_reply, c2dm_reply)."""
    txt = (raw_text or "").strip()
    m_pub = re.search(r"PUBLIC\s*:\s*(.+?)(?=\n\s*C2DM\s*:|\Z)", txt, re.I | re.S)
    m_c2 = re.search(r"C2DM\s*:\s*(.+)$", txt, re.I | re.S)
    pub = block2_ai.sanitize_plain_text(m_pub.group(1)) if m_pub else ""
    c2 = block2_ai.sanitize_plain_text(m_c2.group(1)) if m_c2 else ""
    return pub, c2


def draft_comment_and_c2dm(author: str, comment_text: str) -> dict[str, Any]:
    """Generate BOTH a 0-link public comment reply AND a compliant C2DM private reply in ONE $0 Pocket AI call (sent=False)."""
    author = author.strip()
    comment_text = comment_text.strip()
    if not author or not comment_text:
        return {"ok": False, "error": "author and comment_text are required"}

    prof = buyer_memory.ingest_buyer_touchpoint(author, inbound_messages=[comment_text])
    mem_block = buyer_memory.format_memory_and_persona_for_prompt(author)

    dual_prompt = (
        f"You are {_cur_page()} ({_cur_voice()}).\n"
        f"{mem_block}\n"
        f"Commenter: {author}\n"
        f"Their Facebook Reel comment: \"{comment_text}\"\n\n"
        "Generate TWO coordinated Spanish replies in this EXACT two-line format:\n"
        "PUBLIC: <ONE warm short sentence <= 115 chars replying publicly on the Reel. ZERO URLs, ZERO links, ZERO domains! Answer briefly (2 sugar-free berberine + Ceylon cinnamon gummies with dinner, Amazon EE. UU.) and invite them to check Messenger or bio link.>\n"
        f"C2DM: <2-3 warm friendly US Spanish sentences <= 320 chars for private Messenger. Mention daily sugar-free berberine + Ceylon cinnamon wellness supplement (2 gummies with dinner), sold ONLY on Amazon EE. UU. (~$32-$40 for 60 gummies / 1 month, English listing 'Rootation Berberine Gummies', no phone sales). Include raw URL cleanly (no Markdown): {_cur_bio()}>\n\n"
        "STRICT SAFETY RULES FOR BOTH: NEVER use medical words (medicina, medicamento, cura, curan, sana, diabetes, insulina). Output ONLY the PUBLIC: and C2DM: lines."
    )

    ok, code, ms, data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": dual_prompt, "max_tokens": 240}, timeout=45.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        time.sleep(1.5)
        ok, code, ms, data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": dual_prompt, "max_tokens": 240}, timeout=45.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        return {"ok": False, "error": f"Pocket AI failed on dual draft (HTTP {code}): {data}"}

    pub_text, dm_text = parse_dual_draft_output(str(data.get("text") or ""))
    if not pub_text or not dm_text:
        return {"ok": False, "error": "Pocket AI did not return both PUBLIC: and C2DM: lines"}

    pub_lint_ok, pub_issues = lint_public_comment_reply(pub_text)
    dm_lint_ok, dm_issues = _lint_c2dm_with_bio(dm_text)

    packet = {
        "ok": True,
        "author": author,
        "comment_text": comment_text,
        "persona_badge": prof.get("persona_badge", "Curious"),
        "public_reply": pub_text,
        "public_lint_ok": pub_lint_ok,
        "public_lint_issues": pub_issues,
        "c2dm_reply": dm_text,
        "c2dm_lint_ok": dm_lint_ok,
        "c2dm_lint_issues": dm_issues,
        "ai_latency_ms": int(data.get("latency_ms") or ms),
        "public_sent": False,
        "c2dm_sent": False,
    }
    _COMMENTS_CACHE["active_draft"] = packet
    return packet


def _ensure_commenter_visible(author: str) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
    """Ensure Brave is on Facebook Comments with `author` visible (recovers cleanly if Block 3 Auto-Closer ran during draft)."""
    aid = _cur_aid()
    snap = _snap_comments_page(navigate=False)
    url = block3_closer.extract_url_bar(snap) if snap.get("ok") else ""
    m_open = any("Reply in Messenger" in (e.get("label") or "") for e in (snap.get("elements") or []))
    on_fb = (
        snap.get("ok")
        and not m_open
        and (snap.get("package") or "").lower() == BRAVE_PKG
        and "inbox/facebook" in url
        and block3_closer.url_matches_asset_id(url, aid)
    )
    if on_fb:
        block3_closer.assert_brave_valid(snap)
        verified_aid = block3_closer.verify_asset_id(snap, aid)
        comments = parse_post_comments(snap)
        target = next((c for c in comments if c["author"].lower() == author.strip().lower()), None)
        if target:
            return snap, verified_aid, target

    # Re-open Facebook Comments cleanly and select the Reel containing `author`
    snap = _snap_comments_page(navigate=True)
    for _ in range(5):
        if parse_comment_posts(snap):
            time.sleep(1.5)
            snap = _snap_comments_page(navigate=False)
            break
        time.sleep(1.5)
        snap = _snap_comments_page(navigate=False)

    block3_closer.assert_brave_valid(snap)
    verified_aid = block3_closer.verify_asset_id(snap, aid)
    comments = parse_post_comments(snap)
    target = next((c for c in comments if c["author"].lower() == author.strip().lower()), None)
    if target:
        return snap, verified_aid, target

    posts = parse_comment_posts(snap)
    active_title = (_COMMENTS_CACHE.get("active_post_title") or "").strip().lower()
    first_tok = author.strip().lower().split()[0] if author.strip() else ""
    cand_post = (
        next((p for p in posts if first_tok and first_tok in (p.get("snippet") or "").lower()), None)
        or next((p for p in posts if active_title and active_title[:30] in (p.get("title") or "").lower()), None)
        or (posts[0] if posts else None)
    )
    if cand_post:
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": cand_post["ref"]}, timeout=8.0)
        time.sleep(2.4)
        snap = _snap_comments_page(navigate=False)
        block3_closer.assert_brave_valid(snap)
        comments = parse_post_comments(snap)
        target = next((c for c in comments if c["author"].lower() == author.strip().lower()), None)
    return snap, verified_aid, target


def find_inline_reply_input(snap: dict[str, Any], author: str, reply_bounds: list[int] | None = None) -> str | None:
    """Locate the inline reply box opened by Meta Business Suite after tapping Reply (label switches to author's @mention)."""
    els = snap.get("elements") or []
    a_low = author.strip().lower()
    a_first = a_low.split()[0] if a_low else ""
    ry = (reply_bounds or [0, 0, 0, 0])[1]

    # 1. Exact match: indented input (x >= 520) whose label contains author name or 'Reply as'
    for e in els:
        if e.get("role") != "input" or e.get("resource_id") == "url_bar":
            continue
        b = e.get("bounds") or [0, 0, 0, 0]
        lbl = (e.get("label") or "").strip().lower()
        if b[0] >= 520 and (a_low in lbl or (a_first and a_first in lbl) or "reply as" in lbl):
            return f"@{e['ref']}"

    # 2. Geometric fallback: indented input directly below the tapped Reply button
    if ry > 0:
        for e in els:
            if e.get("role") != "input" or e.get("resource_id") == "url_bar":
                continue
            b = e.get("bounds") or [0, 0, 0, 0]
            if b[0] >= 520 and 0 <= (b[1] - ry) <= 180:
                return f"@{e['ref']}"
    return None


def send_public_comment_reply(author: str, reply_text: str) -> dict[str, Any]:
    """Post a zero-URL verified public reply to the target commenter inside Brave."""
    clean = block2_ai.sanitize_plain_text(reply_text)
    lint_ok, issues = lint_public_comment_reply(clean)
    if not lint_ok:
        return {"ok": False, "sent": False, "error": "0-Link Public Comment Linter blocked: " + "; ".join(issues)}

    rates = get_comment_rates()
    if not rates["public_comment"]["allowed"]:
        return {"ok": False, "sent": False, "error": "Public comment hourly/daily cap reached"}

    with block3_closer._BRAVE_LOCK:
        snap, verified_aid, target = _ensure_commenter_visible(author)
        if not target:
            return {"ok": False, "sent": False, "error": f"Commenter '{author}' not visible on active Reel — re-scan post first"}

        reply_el = next((e for e in (snap.get("elements") or []) if f"@{e.get('ref')}" == target["reply_ref"]), None)
        reply_bounds = (reply_el or {}).get("bounds")

        # Tap commenter's Reply button to open/focus their inline reply box
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": target["reply_ref"]}, timeout=8.0)
        time.sleep(1.2)
        snap2 = _snap_comments_page(navigate=False)
        reply_input = find_inline_reply_input(snap2, author, reply_bounds)
        if not reply_input:
            return {"ok": False, "sent": False, "error": f"Could not locate inline reply input for '{author}'"}

        t0 = time.monotonic()
        ok, code, _, data = _http_json(
            "POST",
            f"{PHONE_STATION_URL}/act",
            {"action": "type", "target": reply_input, "value": " " + clean, "submit": True, "include_snapshot": False},
            timeout=12.0,
        )
        posted = False
        probe = clean[:18].lower()
        for attempt in range(3):
            time.sleep(1.5)
            post_snap = _snap_comments_page(navigate=False)
            els_after = post_snap.get("elements") or []
            if any(probe in (e.get("label") or "").lower() for e in els_after if e.get("role") != "input"):
                posted = True
                break
            # If text is still sitting in the reply box on attempt 0, tap an explicit Comment/Send button near the input
            if attempt == 0:
                submit_btn = next(
                    (
                        f"@{e['ref']}"
                        for e in els_after
                        if e.get("role") == "button"
                        and (e.get("bounds") or [0])[0] >= 520
                        and (e.get("label") or "").strip().lower() in ("comment", "send", "post")
                        and (not reply_bounds or 0 <= ((e.get("bounds") or [0, 0])[1] - reply_bounds[1]) <= 200)
                    ),
                    None,
                )
                if submit_btn:
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": submit_btn, "include_snapshot": False}, timeout=8.0)

        sent_ok = bool(ok and isinstance(data, dict) and data.get("ok") and posted)
        ms = round((time.monotonic() - t0) * 1000, 1)

        if sent_ok:
            conn = block3_closer.init_db()
            try:
                conn.execute(
                    "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                    (time.time(), "public_comment", verified_aid, author.strip(), clean),
                )
                conn.commit()
            finally:
                conn.close()
            if _COMMENTS_CACHE.get("active_draft") and _COMMENTS_CACHE["active_draft"].get("author", "").lower() == author.strip().lower():
                _COMMENTS_CACHE["active_draft"]["public_sent"] = True

        return {"ok": sent_ok, "sent": sent_ok, "author": author, "latency_ms": ms, "error": "" if sent_ok else "Could not confirm public comment posted"}


def send_c2dm_private_reply(author: str, dm_text: str) -> dict[str, Any]:
    """Send a Header-Locked C2DM private reply via Meta Business Suite's 'Reply in Messenger' modal (<=6/hr)."""
    clean = block2_ai.sanitize_plain_text(dm_text)
    lint_ok, issues = _lint_c2dm_with_bio(clean)
    if not lint_ok:
        return {"ok": False, "sent": False, "error": "C2DM Compliance Linter blocked: " + "; ".join(issues)}

    rates = get_comment_rates()
    if not rates["c2dm"]["allowed"]:
        return {"ok": False, "sent": False, "error": f"C2DM cap reached ({rates['c2dm']['hr_count']}/6 hr, {rates['c2dm']['day_count']}/60 day)"}

    with block3_closer._BRAVE_LOCK:
        snap, verified_aid, target = _ensure_commenter_visible(author)
        if not target or not target.get("c2dm_ref"):
            return {"ok": False, "sent": False, "error": f"No 'Send message' button found for '{author}' on current post"}

        t0 = time.monotonic()
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": target["c2dm_ref"]}, timeout=8.0)
        time.sleep(1.5)
        modal_snap = _snap_comments_page(navigate=False)
        block3_closer.assert_brave_valid(modal_snap)
        m_els = modal_snap.get("elements") or []

        # C2DM HEADER-LOCK: Verify modal explicitly says "Reply in Messenger" AND displays target author's name
        # scoped inside the modal header/top-half bounds rather than matching anywhere on the background page.
        modal_hdr = next((e for e in m_els if "Reply in Messenger" in (e.get("label") or "")), None)
        has_modal = modal_hdr is not None
        input_el = next((e for e in m_els if e.get("role") == "input" and e.get("resource_id") != "url_bar"), None)
        send_el = next(
            (e for e in m_els if e.get("role") == "button" and (e.get("label") or "").strip() == "Send Message"),
            None,
        ) or next(
            (e for e in m_els if e.get("role") == "button" and (e.get("label") or "").strip().lower() == "send message"),
            None,
        )
        input_ref = f"@{input_el['ref']}" if input_el else None
        send_ref = f"@{send_el['ref']}" if send_el else None

        author_low = author.strip().lower()
        hdr_b = (modal_hdr or {}).get("bounds") or []
        bot_b = ((send_el or input_el) or {}).get("bounds") or []

        def _in_modal_header(el: dict[str, Any]) -> bool:
            if el.get("role") != "text":
                return False
            if author_low not in (el.get("label") or "").lower():
                return False
            eb = el.get("bounds") or []
            if len(hdr_b) >= 4 and len(eb) >= 4:
                y_top = max(0, hdr_b[1] - 40)
                if len(bot_b) >= 4 and bot_b[3] > hdr_b[1]:
                    y_mid = y_top + (bot_b[3] + 40 - y_top) * 0.6
                    y_max = max(y_mid, (input_el or send_el or {}).get("bounds", [0, y_mid])[1])
                else:
                    y_max = hdr_b[3] + 320
                if not (y_top <= eb[1] <= y_max):
                    return False
                x_left = min(hdr_b[0], bot_b[0] if len(bot_b) >= 4 else hdr_b[0]) - 80
                x_right = max(hdr_b[2], bot_b[2] if len(bot_b) >= 4 else hdr_b[2]) + 160
                if eb[2] < x_left or eb[0] > x_right:
                    return False
            return True

        name_match = any(_in_modal_header(e) for e in m_els)
        if not has_modal or not name_match:
            return {"ok": False, "sent": False, "error": f"C2DM HEADER-LOCK ABORT: Modal did not confirm recipient '{author}'"}

        if not input_ref or not send_ref:
            return {"ok": False, "sent": False, "error": "C2DM modal input or 'Send Message' button not found"}

        # Paste via v0.5.6-brave-paste, then tap 'Send Message'
        p_ok, _, _, p_data = _http_json(
            "POST",
            f"{PHONE_STATION_URL}/act",
            {"action": "type", "target": input_ref, "value": clean, "submit": False, "include_snapshot": False},
            timeout=12.0,
        )
        if not (p_ok and isinstance(p_data, dict) and p_data.get("ok")):
            return {"ok": False, "sent": False, "error": "Failed pasting C2DM into modal"}

        time.sleep(0.6)
        s_ok, _, _, s_data = _http_json(
            "POST",
            f"{PHONE_STATION_URL}/act",
            {"action": "tap", "target": send_ref, "include_snapshot": False},
            timeout=10.0,
        )
        modal_closed = False
        for _ in range(5):
            time.sleep(1.5)
            after_snap = _snap_comments_page(navigate=False)
            if not after_snap.get("ok"):
                continue
            block3_closer.assert_brave_valid(after_snap)
            els_after = after_snap.get("elements") or []
            if not els_after:
                continue
            has_modal_after = any(
                "Reply in Messenger" in (e.get("label") or "")
                or (e.get("role") == "button" and (e.get("label") or "").strip() == "Send Message")
                for e in els_after
            )
            if not has_modal_after:
                modal_closed = True
                break
        sent_ok = bool(s_ok and isinstance(s_data, dict) and s_data.get("ok") and modal_closed)
        ms = round((time.monotonic() - t0) * 1000, 1)

        if sent_ok:
            conn = block3_closer.init_db()
            try:
                conn.execute(
                    "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                    (time.time(), "c2dm", verified_aid, author.strip(), clean),
                )
                conn.commit()
            finally:
                conn.close()
            buyer_memory.ingest_buyer_touchpoint(author.strip(), outbound_messages=[clean])
            if _COMMENTS_CACHE.get("active_draft") and _COMMENTS_CACHE["active_draft"].get("author", "").lower() == author.strip().lower():
                _COMMENTS_CACHE["active_draft"]["c2dm_sent"] = True

        return {"ok": sent_ok, "sent": sent_ok, "author": author, "latency_ms": ms, "error": "" if sent_ok else "Could not confirm C2DM modal closed / sent"}


def build_block4_humanized(rates: dict[str, Any], posts: list[dict[str, Any]], comments: list[dict[str, Any]], last_scan_ts: float, auto: dict[str, Any]) -> dict[str, Any]:
    hot = [c for c in comments if c.get("tier") == "hot"]
    c2dm_ready = [c for c in comments if c.get("c2dm_eligible") and c.get("has_c2dm")]
    c2 = rates["c2dm"]
    pb = rates["public_comment"]
    paused = bool(auto.get("paused"))
    cfg = auto.get("config") or DEFAULT_AUTO_CONFIG

    if not last_scan_ts:
        c_comm = {"chip": "Auto-scanning" if not paused else "Not scanned", "level": "ok" if not paused else "warn", "headline": "Auto-Comments checks Reels every " + f"{cfg['sweep_interval_sec']//60}m." if not paused else "Tap Scan Facebook Comments to load fresh Reel commenters.", "detail": "Reads your Reels comments in Brave with 0 Meta API risk."}
    elif hot:
        names = ", ".join(h["author"].split()[0] for h in hot[:3])
        c_comm = {"chip": f"{len(hot)} hot", "level": "warn", "headline": f"{len(hot)} hot commenters asking about product/price ({len(c2dm_ready)} ready for C2DM).", "detail": f"Active commenters: {names}."}
    else:
        c_comm = {"chip": "Checked", "level": "ok", "headline": f"Scanned {len(posts)} Reel posts ({len(comments)} comments shown).", "detail": "Tap any post in Full Control to inspect older comments."}

    c_c2dm = {
        "chip": "Safe cap" if c2["allowed"] else "Cap hit",
        "level": "ok" if c2["allowed"] else "warn",
        "headline": f"Sent {c2['hr_count']} / {c2['max_hr']} C2DMs this hour ({c2['day_count']} / {c2['max_day']} today).",
        "detail": "Strict 6/hr ceiling + 10-18s human jitter keeps Comment-to-DM outreach 100% anti-ban safe.",
    }
    c_pub = {
        "chip": "0-Link Guard ON",
        "level": "ok" if pb["allowed"] else "warn",
        "headline": f"Posted {pb['hr_count']} / {pb['max_hr']} public replies this hour ({pb['day_count']} / {pb['max_day']} today).",
        "detail": "Hard linter blocks ALL URLs in public comments so Reels reach stays maxed and commission stays 150%.",
    }
    if auto.get("running_sweep"):
        c_sync = {"chip": "Working now", "level": "ok", "headline": f"Auto-Comments active on {auto.get('current_author') or 'Reels'}...", "detail": "Sharing Brave cleanly with Block 3 and using 10-18s anti-ban pacing."}
    elif not paused:
        mins = max(1, round((auto.get("next_sweep_in_sec") or cfg["sweep_interval_sec"]) / 60))
        c_sync = {"chip": "24/7 Active", "level": "ok", "headline": f"Anti-ban Auto-Comments ON (up to {cfg['max_per_sweep']} commenters every {cfg['sweep_interval_sec']//60}m · next ~{mins}m).", "detail": auto.get("last_summary") or "Never collides with Block 3 DM Closer."}
    else:
        c_sync = {"chip": "Manual mode", "level": "warn", "headline": "Auto-Comments paused — safe manual approval mode.", "detail": "Tap Start 24/7 Auto-Comments to let your phone answer hot commenters automatically."}

    if auto.get("last_error") and paused:
        level, badge = "fault", "Auto-paused for safety"
        verdict = "Auto-Comments paused automatically on a safety guard."
        explain = auto["last_error"]
    elif not c2["allowed"]:
        level, badge = "warn", "C2DM hourly cap reached"
        verdict = "C2DM limit reached (6/hr) — resting cleanly until next hour."
        explain = "Holding private Comment-to-DM replies to protect Sofía's account health."
    elif not paused:
        level, badge = "ok", "24/7 Anti-Ban Auto ON"
        verdict = f"Auto-Comments is running safely (max {cfg['max_per_sweep']} hot commenter / {cfg['sweep_interval_sec']//60}m)."
        explain = f"{auto.get('last_summary') or 'Watching Reels for buying questions'} · 0-Link Public + Header-Locked C2DM."
    elif hot:
        level, badge = "warn", f"{len(hot)} hot commenters ready"
        verdict = f"{len(hot)} people commented with buying questions on your Reels."
        explain = "Start 24/7 Auto-Comments or draft a 0-link public reply + C2DM manually at $0."
    else:
        level, badge = "ok", "Comments engine ready"
        verdict = "Facebook Comments & C2DM guard is ready on your S20 FE."
        explain = "Tap Start 24/7 Auto-Comments or Scan Facebook Comments to pull the latest Reels."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"comments": c_comm, "c2dm": c_c2dm, "public": c_pub, "sync": c_sync},
        "footer": f"Auto {'ON' if not paused else 'PAUSED'} · C2DM {c2['hr_count']}/6 hr · Public {pb['hr_count']}/15 hr · 0-Link Guard",
    }


def collect_block4_status() -> dict[str, Any]:
    rates = get_comment_rates()
    fleet_rates = get_comment_rates(all_pages=True)
    rates["c2dm"]["fleet_day_count"] = fleet_rates["c2dm"]["day_count"]
    rates["public_comment"]["fleet_day_count"] = fleet_rates["public_comment"]["day_count"]
    rates["recent_actions"] = fleet_rates["recent_actions"]
    posts = list(_COMMENTS_CACHE.get("posts") or [])
    comments = list(_COMMENTS_CACHE.get("comments") or [])
    last_scan_ts = float(_COMMENTS_CACHE.get("last_scan_ts") or 0.0)
    auto = get_auto_status()
    humanized = build_block4_humanized(rates, posts, comments, last_scan_ts, auto)
    return {
        "ok": True,
        "block": 4,
        "timestamp": time.time(),
        "paused": auto["paused"],
        "auto_comments": auto,
        "rates": {k: v for k, v in rates.items() if not k.endswith("_24h")},
        "last_scan_ts": last_scan_ts,
        "active_post_title": _COMMENTS_CACHE.get("active_post_title") or "",
        "posts": posts,
        "comments": comments,
        "active_draft": _COMMENTS_CACHE.get("active_draft"),
        "humanized": humanized,
    }
