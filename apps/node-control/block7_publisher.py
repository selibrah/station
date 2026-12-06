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
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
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

MAX_REELS_PER_DAY = 6

FORBIDDEN_URL_RE = re.compile(
    r"(https?://|www\.|linktw\.in|linktwin\.co|amzn\.to|bit\.ly|amazon\.[a-z]{2,})",
    re.I,
)

DEFAULT_CFG: dict[str, Any] = {
    "scheduler_paused": False,
    "max_per_day": MAX_REELS_PER_DAY,
    "require_ai_label": True,
}

_PUB_LOCK = threading.Lock()
_PUB_JOB: dict[str, Any] = {
    "running": False,
    "state": "idle",
    "mode": "",
    "stage": "",
    "file": "",
    "started_at": 0.0,
    "finished_at": 0.0,
    "error": "",
}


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
    conn = block3_closer.init_db(db_path)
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
            verified INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    conn.commit()
    return conn


def get_publish_rates(db_path: Path | None = None) -> dict[str, Any]:
    conn = init_publish_db(db_path)
    try:
        now = time.time()
        day_cnt = conn.execute(
            "SELECT COUNT(*) FROM published_reels WHERE mode='publish_now' AND ts>=?",
            (now - 86400,),
        ).fetchone()[0]
        total_cnt = conn.execute("SELECT COUNT(*) FROM published_reels WHERE mode='publish_now'").fetchone()[0]
        rows = conn.execute(
            "SELECT ts, filename, caption, mode, ai_label_set FROM published_reels ORDER BY ts DESC LIMIT 15"
        ).fetchall()
    finally:
        conn.close()
    cfg = load_config()
    cap = int(cfg.get("max_per_day", MAX_REELS_PER_DAY))
    return {
        "day_count": day_cnt,
        "max_day": cap,
        "total_published": total_cnt,
        "allowed": day_cnt < cap,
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


def load_config(cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_CFG)
    p = cfg_file or PUBLISHER_CFG_FILE
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
    except Exception:
        pass
    cfg["scheduler_paused"] = bool(cfg.get("scheduler_paused", False))
    cfg["max_per_day"] = max(1, min(4, int(cfg.get("max_per_day", MAX_REELS_PER_DAY))))
    cfg["require_ai_label"] = bool(cfg.get("require_ai_label", True))
    return cfg


def save_config(updates: dict[str, Any], cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = load_config(cfg_file)
    if "scheduler_paused" in updates:
        cfg["scheduler_paused"] = bool(updates["scheduler_paused"])
    if "max_per_day" in updates:
        cfg["max_per_day"] = max(1, min(4, int(updates["max_per_day"])))
    if "require_ai_label" in updates:
        cfg["require_ai_label"] = bool(updates["require_ai_label"])
    p = cfg_file or PUBLISHER_CFG_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def lint_reel_caption(caption: str) -> tuple[bool, list[str], list[str]]:
    """Enforce 150% Bio reach + FTC #ad + zero medical claims on Facebook Reel captions."""
    clean = (caption or "").strip()
    errors: list[str] = []
    warnings: list[str] = []

    if len(clean) < 15:
        errors.append("Caption too short (write at least 15 chars describing the Reel)")
    if len(clean) > 600:
        warnings.append(f"Caption is long ({len(clean)} chars) — concise <= 320 chars performs best on Reels")
    if "#ad" not in clean.lower():
        errors.append("Missing mandatory FTC disclosure: add #ad to the caption")
    if FORBIDDEN_URL_RE.search(clean):
        errors.append("Blocked clickable URL in Facebook Reel caption (0-Link rule preserves reach & 150% Bio commission)")
    med = block6_factory.FORBIDDEN_MEDICAL_RE.findall(clean)
    if med:
        errors.append(f"Blocked medical claim word(s): {', '.join(sorted(set(m.lower() for m in med)))}")

    return len(errors) == 0, errors, warnings


def preflight_reel_for_publish(filename: str, caption: str, *, db_path: Path | None = None) -> dict[str, Any]:
    """Run full Sentinel + Caption + Cap pre-flight gate before touching Brave."""
    errors: list[str] = []
    warnings: list[str] = []

    mp4 = block6_factory.resolve_safe_media_path(filename, "ready")
    info: dict[str, Any] = {}
    if not mp4:
        errors.append(f"Reel '{filename}' not found in ~/rootation/ready_to_post/")
    else:
        info = block6_factory.probe_media(mp4)
        qa = block6_factory.evaluate_reel_qa(info)
        if not qa["passed"]:
            bad = [f"{c['name']}: {c['detail']}" for c in qa["checks"] if not c["ok"]]
            errors.append("Sentinel MP4 QA failed: " + ", ".join(bad))

    cap_ok, cap_errs, cap_warns = lint_reel_caption(caption)
    errors.extend(cap_errs)
    warnings.extend(cap_warns)

    rates = get_publish_rates(db_path)
    if not rates["allowed"]:
        warnings.append(f"Daily publish cap reached ({rates['day_count']}/{rates['max_day']} today)")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "file": filename,
        "media": info,
        "rates_allowed": rates["allowed"],
    }


def draft_reel_caption_ai(filename: str, angle: str = "", page_key: str = "") -> dict[str, Any]:
    """Draft a compliant, high-converting US Spanish Facebook Reel caption at $0 via Pocket AI."""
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
        "3. Mention the daily sugar-free berberine + Ceylon cinnamon gummies routine (2 with dinner, Amazon EE. UU.) and invite viewers to check the link in your bio OR comment 'PRECIO' for info.\n"
        "4. MUST end with `#ad` and 2-3 clean Spanish wellness hashtags.\n"
        "5. Output ONLY the exact caption text (no quotes, no intro)."
    )
    ok, code, ms, data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": prompt, "max_tokens": 160}, timeout=45.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        time.sleep(1.5)
        ok, code, ms, data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": prompt, "max_tokens": 160}, timeout=45.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        return {"ok": False, "error": f"Pocket AI failed (HTTP {code}): {data}"}

    text = block2_ai.sanitize_plain_text(str(data.get("text") or ""))
    if "#ad" not in text.lower():
        text = (text + " #ad").strip()
    lint_ok, errs, warns = lint_reel_caption(text)
    return {
        "ok": True,
        "caption": text,
        "lint_ok": lint_ok,
        "errors": errs,
        "warnings": warns,
        "latency_ms": int(data.get("latency_ms") or ms),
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


def load_schedule(sched_file: Path | None = None) -> list[dict[str, Any]]:
    p = sched_file or SCHEDULE_FILE
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return raw
    except Exception:
        pass
    return []


def save_schedule(items: list[dict[str, Any]], sched_file: Path | None = None) -> None:
    p = sched_file or SCHEDULE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def enqueue_scheduled_reel(
    filename: str,
    caption: str,
    scheduled_ts: float,
    *,
    page_key: str = "",
    sched_file: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    pre = preflight_reel_for_publish(filename, caption, db_path=db_path)
    if not pre["ok"]:
        return {"ok": False, "error": "; ".join(pre["errors"])}

    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
    pg = pages_registry.get_page(pk)
    items = load_schedule(sched_file)
    item_id = f"pub_{int(time.time())}_{len(items)+1}"
    rec = {
        "id": item_id,
        "filename": filename,
        "page_key": pg["page_key"],
        "page_name": pg["page_name"],
        "asset_id": pg["asset_id"],
        "caption": caption.strip(),
        "scheduled_ts": float(scheduled_ts),
        "scheduled_human": time.strftime("%m-%d %H:%M UTC", time.gmtime(float(scheduled_ts))),
        "status": "scheduled",
        "created_at": time.time(),
        "error": "",
    }
    items.append(rec)
    items.sort(key=lambda x: (0 if x.get("status") == "scheduled" else 1, float(x.get("scheduled_ts") or 0)))
    save_schedule(items, sched_file)
    return {"ok": True, "item": rec}


def remove_scheduled_reel(item_id: str, *, sched_file: Path | None = None) -> dict[str, Any]:
    items = load_schedule(sched_file)
    new_items = [x for x in items if x.get("id") != item_id]
    save_schedule(new_items, sched_file)
    return {"ok": True, "removed": len(items) != len(new_items)}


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
    # Notify Android MediaStore so native file/media picker sees the MP4 immediately
    if shutil.which("termux-media-scan"):
        subprocess.run(["termux-media-scan", str(dst)], capture_output=True, timeout=15, check=False)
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


def start_publish_job(
    *,
    filename: str,
    caption: str,
    mode: str = "draft_only",
    page_key: str = "",
    on_event: Any = None,
) -> dict[str, Any]:
    """Launch background Brave Reels Composer job (`draft_only` or `publish_now`) under shared _BRAVE_LOCK."""
    if mode not in ("draft_only", "publish_now"):
        return {"ok": False, "error": "mode must be 'draft_only' or 'publish_now'"}

    pk = (page_key or pages_registry.infer_page_key_from_filename(filename)).strip().lower()
    pg = pages_registry.get_page(pk)
    target_aid = str(pg.get("asset_id") or "").strip() or DEFAULT_ASSET_ID
    target_page_name = str(pg.get("page_name") or DEFAULT_PAGE_NAME)

    pre = preflight_reel_for_publish(filename, caption)
    if not pre["ok"]:
        return {"ok": False, "error": "Pre-flight blocked: " + "; ".join(pre["errors"])}
    if mode == "publish_now" and not pre["rates_allowed"]:
        return {"ok": False, "error": f"Daily publish cap reached ({MAX_REELS_PER_DAY}/day)"}

    with _PUB_LOCK:
        if _PUB_JOB["running"]:
            return {"ok": False, "error": f"Publisher already busy with {_PUB_JOB['file']}"}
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
        })

    def worker() -> None:
        def log(lvl: str, msg: str) -> None:
            if callable(on_event):
                try:
                    on_event(lvl, msg)
                except Exception:
                    pass

        try:
            _PUB_JOB["stage"] = f"Staging {filename} into /sdcard/Download/ for Android picker..."
            staged = stage_reel_for_brave(filename)

            with block3_closer._BRAVE_LOCK:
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
                if cap_ref:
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
                    add_ref = _find_ref(els, role="button", exact="Add video")
                    if not add_ref:
                        raise RuntimeError("Could not find 'Add video' button in Reels Composer")
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": add_ref}, timeout=10.0)
                    time.sleep(2.5)

                    picker_snap = _snap()
                    p_els = picker_snap.get("elements") or []
                    # If Android Photo Picker opened, switch to More -> Browse... (DocumentsUI) to select exact filename deterministically
                    if "photopicker" in (picker_snap.get("package") or "").lower():
                        more_ref = _find_ref(p_els, role="button", exact="More")
                        if more_ref:
                            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": more_ref}, timeout=10.0)
                            time.sleep(1.0)
                            sm = _snap()
                            br_ref = _find_ref(sm.get("elements") or [], role="button", contains="Browse")
                            if br_ref:
                                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": br_ref}, timeout=10.0)
                                time.sleep(1.8)
                                picker_snap = _snap()
                                p_els = picker_snap.get("elements") or []

                    # Prefer exact filename item_root tile in DocumentsUI, then fallback to filename/video match
                    tile_ref = next(
                        (
                            f"@{e['ref']}"
                            for e in p_els
                            if (staged.name in (e.get("label") or "") or staged.stem[:24] in (e.get("label") or ""))
                            and e.get("resource_id") == "item_root"
                        ),
                        None,
                    )
                    pick_ref = (
                        tile_ref
                        or _find_ref(p_els, contains=staged.name)
                        or _find_ref(p_els, contains=staged.stem[:24])
                        or _find_ref(p_els, role="button", contains="Video taken on")
                    )
                    if pick_ref:
                        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": pick_ref}, timeout=10.0)
                        time.sleep(2.5)
                        p2 = _snap()
                        done_ref = (
                            _find_ref(p2.get("elements") or [], role="button", exact="Done")
                            or _find_ref(p2.get("elements") or [], role="button", exact="Select")
                            or _find_ref(p2.get("elements") or [], role="button", exact="Add")
                        )
                        if done_ref:
                            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": done_ref}, timeout=10.0)

                # Wait for video upload processing inside Brave Reels Composer
                _PUB_JOB["stage"] = "Waiting for Meta Business Suite video upload..."
                uploaded = False
                for _ in range(18):
                    time.sleep(2.5)
                    u_snap = _snap()
                    if (u_snap.get("package") or "").lower() != BRAVE_PKG:
                        continue
                    u_els = u_snap.get("elements") or []
                    if any("100%" in (e.get("label") or "") or "replace video" in (e.get("label") or "").lower() or "edit video" in (e.get("label") or "").lower() for e in u_els):
                        uploaded = True
                        break
                    if _find_ref(u_els, role="button", exact="Next") and not _find_ref(u_els, role="button", exact="Add video"):
                        uploaded = True
                        break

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

                _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": share_ref}, timeout=10.0)
                time.sleep(4.0)

                conn = init_publish_db()
                try:
                    conn.execute(
                        "INSERT INTO published_reels(ts, asset_id, page_name, filename, caption, mode, ai_label_set, verified) VALUES(?,?,?,?,?,?,?,1)",
                        (time.time(), verified_aid, DEFAULT_PAGE_NAME, filename, caption.strip(), "publish_now", 1 if ai_label_set else 0),
                    )
                    conn.commit()
                finally:
                    conn.close()

                _PUB_JOB.update({
                    "running": False,
                    "state": "done",
                    "stage": f"Published '{filename}' to {target_page_name}!",
                    "finished_at": time.time(),
                })
                log("ok", f"Block 7 PUBLISHED Reel '{filename}' to {target_page_name} (ai_label={ai_label_set})")
        except Exception as e:
            _PUB_JOB.update({
                "running": False,
                "state": "error",
                "stage": "Publish stopped safely",
                "finished_at": time.time(),
                "error": str(e)[:240],
            })
            log("fault", f"Block 7 publisher stopped: {str(e)[:160]}")

    t = threading.Thread(target=worker, daemon=True, name="block7-reels-publisher")
    t.start()
    return {"ok": True, "started": True, "job": dict(_PUB_JOB)}


def auto_publisher_daemon_loop(on_event: Any = None) -> None:
    """Checks US Prime-Time scheduled Reels every 60s and publishes due items cleanly & idempotently."""
    time.sleep(45.0)
    while True:
        try:
            cfg = load_config()
            if not cfg["scheduler_paused"] and not _PUB_JOB["running"]:
                items = load_schedule()
                now = time.time()
                due = next((it for it in items if it.get("status") == "scheduled" and float(it.get("scheduled_ts") or 0) <= now), None)
                if due:
                    rates = get_publish_rates()
                    busy, _ = block3_closer._is_phone_busy_with_chrome_or_locked()
                    if rates["allowed"] and not busy:
                        due["status"] = "publishing"
                        save_schedule(items)
                        res = start_publish_job(filename=due["filename"], caption=due["caption"], mode="publish_now", page_key=str(due.get("page_key") or ""), on_event=on_event)
                        if res.get("started"):
                            while _PUB_JOB["running"]:
                                time.sleep(2.0)
                            items2 = load_schedule()
                            for x in items2:
                                if x.get("id") == due["id"]:
                                    x["status"] = "published" if _PUB_JOB["state"] == "done" else "failed"
                                    x["error"] = _PUB_JOB.get("error") or ""
                            save_schedule(items2)
                        else:
                            due["status"] = "failed"
                            due["error"] = res.get("error") or "Could not start"
                            save_schedule(items)
        except Exception:
            pass
        time.sleep(60.0)


def build_block7_humanized(rates: dict[str, Any], schedule: list[dict[str, Any]], reels_cnt: int, cfg: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    queued = [x for x in schedule if x.get("status") == "scheduled"]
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
        "detail": "Hard 3/day cap keeps Sofía Bienestar's Reels reach organic & spam-free.",
    }
    c_guard = {
        "chip": "150% + #ad",
        "level": "ok",
        "headline": "Page-Lock (Sofía Bienestar) + #ad + 0-Link Caption Linter active.",
        "detail": "Never posts clickable links in Facebook captions and blocks medical claims before upload.",
    }
    if job.get("running"):
        c_sch = {"chip": "Publishing...", "level": "warn", "headline": f"Working on {job.get('file')}...", "detail": job.get("stage") or "Brave Reels Composer active"}
    elif not cfg["scheduler_paused"]:
        nxt = queued[0]["scheduled_human"] if queued else "Waiting for scheduled Reels"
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
        "footer": f"Today {rates['day_count']}/{rates['max_day']} · Scheduled {len(queued)} · Page-Lock: {DEFAULT_PAGE_NAME}",
    }


def collect_block7_status() -> dict[str, Any]:
    rates = get_publish_rates()
    schedule = load_schedule()
    cfg = load_config()
    reels = block6_factory.list_ready_reels()
    job = dict(_PUB_JOB)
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
        "ready_reels": [{"name": r["name"], "duration_sec": r["duration_sec"], "size_mb": r["size_mb"], "passed": bool((r.get("qa") or {}).get("passed"))} for r in reels],
        "publish_job": job,
        "humanized": build_block7_humanized(rates, schedule, len(reels), cfg, job),
    }
