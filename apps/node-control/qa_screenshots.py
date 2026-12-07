"""Context-Aware Visual QA Screenshot Recorder for Station Node Control.

Captures real Android screenshots from Phone Station (:19827/screenshot) ONLY with
explicit execution context (who was open, which page/channel, inbound/outbound text,
lifecycle stage, outcome, and error code) — never blind mystery screenshots.

Hard reliability invariants:
- Strictly fail-safe: capture failures/timeouts NEVER raise or block DM/Comment/Publish sends.
- Bounded disk ring buffer (MAX_EVIDENCE_ITEMS=60, ~1.5-2.5 MB total) with atomic index updates.
- Secret scrubbing on all metadata fields before writing JSON sidecars.
- Strict filename allowlist for serving evidence JPEGs (immune to path traversal).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
DEFAULT_EVIDENCE_DIR = DATA_DIR / "qa_evidence"
PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")

MAX_EVIDENCE_ITEMS = 60
DEFAULT_TIMEOUT_SEC = 2.5
DEFAULT_MIN_INTERVAL_OK_SEC = 2.0

_SAFE_FILENAME_RE = re.compile(r"^qa_[0-9]+_[a-z0-9_.-]+\.jpg$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_SECRET_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.I),
    re.compile(r"((?:c_user|xs|datr|sb|fr|sessionid|cookie|passphrase|api[_-]?key|token)\s*[=:]\s*)([^\s;,&\"']{4,})", re.I),
)

_LOCK = threading.Lock()
_LAST_CAPTURE_TS_BY_KEY: dict[str, float] = {}


def _scrub_text(value: Any, max_len: int = 420) -> str:
    txt = str(value or "").strip()
    if not txt:
        return ""
    for pat in _SECRET_PATTERNS:
        txt = pat.sub(r"\1[REDACTED]", txt)
    if len(txt) > max_len:
        txt = txt[: max_len - 1].rstrip() + "…"
    return txt


def _slug(value: str, max_len: int = 28) -> str:
    s = _SLUG_RE.sub("_", (value or "").strip().lower()).strip("_")
    return (s or "unknown")[:max_len]


def _resolve_evidence_dir(evidence_dir: Path | str | None = None, db_path: Path | str | None = None) -> Path:
    if evidence_dir is not None:
        return Path(evidence_dir)
    if db_path is not None:
        return Path(db_path).resolve().parent / "qa_evidence"
    return DEFAULT_EVIDENCE_DIR


def _fetch_phone_screenshot(timeout_sec: float = DEFAULT_TIMEOUT_SEC) -> dict[str, Any]:
    t0 = time.monotonic()
    req = urllib.request.Request(f"{PHONE_STATION_URL}/screenshot", method="GET")
    with urllib.request.urlopen(req, timeout=float(timeout_sec)) as resp:
        raw = resp.read()
    latency_ms = round((time.monotonic() - t0) * 1000, 1)
    obj = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(obj, dict) or not obj.get("ok"):
        raise RuntimeError(f"Screenshot endpoint error: {str(obj)[:140]}")
    b64 = str(obj.get("base64") or obj.get("image") or obj.get("data") or "").strip()
    if "," in b64[:80]:
        b64 = b64.split(",", 1)[1]
    if not b64:
        raise RuntimeError("Screenshot endpoint returned empty base64 payload")
    img_bytes = base64.b64decode(b64)
    if len(img_bytes) < 64:
        raise RuntimeError(f"Screenshot image too small ({len(img_bytes)} bytes)")
    return {
        "bytes": img_bytes,
        "width": int(obj.get("width") or 0),
        "height": int(obj.get("height") or 0),
        "mime": str(obj.get("mime") or "image/jpeg"),
        "latency_ms": float(obj.get("latency_ms") or latency_ms),
    }


def _load_index(index_path: Path) -> list[dict[str, Any]]:
    if not index_path.exists():
        return []
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
    except Exception:
        pass
    return []


def _atomic_write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _prune_ring_buffer(edir: Path, items: list[dict[str, Any]], max_items: int = MAX_EVIDENCE_ITEMS) -> list[dict[str, Any]]:
    if len(items) <= max_items:
        return items
    keep = items[-max_items:]
    drop = items[:-max_items]
    keep_files = set()
    for it in keep:
        if it.get("image_file"):
            keep_files.add(str(it["image_file"]))
        if it.get("meta_file"):
            keep_files.add(str(it["meta_file"]))
    for it in drop:
        for fk in ("image_file", "meta_file"):
            fn = str(it.get(fk) or "")
            if fn and fn not in keep_files:
                try:
                    p = edir / fn
                    if p.exists() and p.is_file():
                        p.unlink()
                except Exception:
                    pass
    return keep


def _lookup_page_meta(page_key: str, asset_id: str = "") -> tuple[str, str, str]:
    pk = (page_key or "").strip().lower()
    aid = (asset_id or "").strip()
    pname = ""
    try:
        import pages_registry
        pages = pages_registry.load_pages() or []
        for pg in pages:
            if pk and str(pg.get("page_key") or "").strip().lower() == pk:
                return (
                    pk,
                    str(pg.get("page_name") or pg.get("name") or pk),
                    aid or str(pg.get("asset_id") or ""),
                )
            if aid and str(pg.get("asset_id") or "").strip() == aid:
                return (
                    str(pg.get("page_key") or pk),
                    str(pg.get("page_name") or pg.get("name") or ""),
                    aid,
                )
    except Exception:
        pass
    return pk, pname, aid


def capture_qa_evidence(
    *,
    channel: str,
    page_key: str = "",
    asset_id: str = "",
    page_name: str = "",
    actor_name: str = "",
    stage: str = "post_send",
    outcome: str = "ok",
    inbound_text: str = "",
    outbound_text: str = "",
    draft_source: str = "",
    allow_no_link: bool = False,
    is_non_us_latam: bool = False,
    error_code: str = "",
    reason: str = "",
    url_hint: str = "",
    captured_while_locked: bool = True,
    extra: dict[str, Any] | None = None,
    evidence_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    min_interval_sec: float | None = None,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    max_items: int = MAX_EVIDENCE_ITEMS,
    screenshot_fetcher: Callable[[float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Capture a context-bound screenshot + JSON sidecar safely (NEVER raises)."""
    try:
        if os.environ.get("QA_SCREENSHOTS_DISABLE") == "1" and screenshot_fetcher is None:
            return {"ok": False, "skipped": True, "reason": "disabled_by_env"}

        edir = _resolve_evidence_dir(evidence_dir=evidence_dir, db_path=db_path)
        now = time.time()
        ts_ms = int(now * 1000)
        ch = _slug(channel, 24)
        out_clean = _slug(outcome, 16)
        pk_norm, resolved_pname, resolved_aid = _lookup_page_meta(page_key, asset_id)
        pk_clean = _slug(pk_norm or "unknown", 16)
        pname_clean = page_name or resolved_pname or pk_norm
        actor_clean = _scrub_text(actor_name, 100)
        stage_clean = _slug(stage, 28)

        # Always capture failures/aborts/audits immediately; gently rate-limit rapid OK bursts per channel
        eff_interval = (
            float(min_interval_sec)
            if min_interval_sec is not None
            else (0.0 if out_clean in ("fail", "abort", "error", "audit") else DEFAULT_MIN_INTERVAL_OK_SEC)
        )
        rate_key = f"{ch}:{pk_clean}:{out_clean}"
        with _LOCK:
            last_ts = _LAST_CAPTURE_TS_BY_KEY.get(rate_key, 0.0)
            if eff_interval > 0.0 and (now - last_ts) < eff_interval:
                return {"ok": True, "skipped": True, "reason": "min_interval_throttled", "channel": ch}
            _LAST_CAPTURE_TS_BY_KEY[rate_key] = now

        edir.mkdir(parents=True, exist_ok=True)
        actor_slug = _slug(actor_clean or stage_clean, 24)
        base_name = f"qa_{ts_ms}_{ch}_{pk_clean}_{out_clean}_{actor_slug}"
        image_file = f"{base_name}.jpg"
        meta_file = f"{base_name}.json"

        fetcher = screenshot_fetcher or _fetch_phone_screenshot
        screenshot_ok = False
        screenshot_error = ""
        width = 0
        height = 0
        image_bytes_len = 0
        image_sha256 = ""
        latency_ms = 0.0

        try:
            shot = fetcher(timeout_sec)
            raw_bytes = bytes(shot.get("bytes") or b"")
            if raw_bytes:
                img_path = edir / image_file
                tmp_img = img_path.with_suffix(f".{os.getpid()}.tmp")
                tmp_img.write_bytes(raw_bytes)
                os.replace(tmp_img, img_path)
                screenshot_ok = True
                image_bytes_len = len(raw_bytes)
                image_sha256 = hashlib.sha256(raw_bytes).hexdigest()[:16]
                width = int(shot.get("width") or 0)
                height = int(shot.get("height") or 0)
                latency_ms = float(shot.get("latency_ms") or 0.0)
        except Exception as exc:
            screenshot_error = _scrub_text(exc, 180)
            image_file = ""

        clean_extra: dict[str, Any] = {}
        if isinstance(extra, dict):
            for k, v in list(extra.items())[:16]:
                clean_extra[str(k)[:48]] = _scrub_text(v, 220) if isinstance(v, str) else v

        record: dict[str, Any] = {
            "ok": True,
            "capture_id": base_name,
            "ts": round(now, 3),
            "ts_human": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)),
            "channel": ch,
            "page_key": pk_norm or pk_clean,
            "page_name": _scrub_text(pname_clean, 80),
            "asset_id": _scrub_text(resolved_aid, 40),
            "actor_name": actor_clean,
            "stage": stage_clean,
            "outcome": out_clean,
            "inbound_text": _scrub_text(inbound_text, 360),
            "outbound_text": _scrub_text(outbound_text, 440),
            "draft_source": _scrub_text(draft_source, 64),
            "allow_no_link": bool(allow_no_link),
            "is_non_us_latam": bool(is_non_us_latam),
            "error_code": _scrub_text(error_code, 64),
            "reason": _scrub_text(reason, 240),
            "url_hint": _scrub_text(url_hint, 200),
            "captured_while_locked": bool(captured_while_locked),
            "screenshot_ok": screenshot_ok,
            "screenshot_error": screenshot_error,
            "image_file": image_file,
            "meta_file": meta_file,
            "image_url": f"/api/v1/qa/evidence/{image_file}" if image_file else "",
            "width": width,
            "height": height,
            "image_bytes": image_bytes_len,
            "image_sha256": image_sha256,
            "latency_ms": latency_ms,
            "extra": clean_extra,
        }

        with _LOCK:
            _atomic_write_json(edir / meta_file, record)
            index_path = edir / "index.json"
            items = _load_index(index_path)
            items.append(record)
            items = _prune_ring_buffer(edir, items, max_items=max(1, int(max_items)))
            _atomic_write_json(index_path, items)

        return record
    except Exception as exc:
        return {"ok": False, "screenshot_ok": False, "error": _scrub_text(exc, 180)}


def list_qa_evidence(
    *,
    limit: int = 20,
    channel: str = "",
    page_key: str = "",
    outcome: str = "",
    actor_query: str = "",
    evidence_dir: Path | str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return newest-first context-bound QA screenshot records with filter support."""
    edir = _resolve_evidence_dir(evidence_dir=evidence_dir, db_path=db_path)
    items = _load_index(edir / "index.json")
    ch_f = _slug(channel, 24) if channel and channel.lower() != "all" else ""
    pk_f = page_key.strip().lower() if page_key and page_key.lower() != "all" else ""
    out_f = _slug(outcome, 16) if outcome and outcome.lower() != "all" else ""
    act_f = (actor_query or "").strip().lower()

    by_channel: dict[str, int] = {}
    by_outcome: dict[str, int] = {}
    filtered: list[dict[str, Any]] = []
    for it in reversed(items):
        c = str(it.get("channel") or "unknown")
        o = str(it.get("outcome") or "unknown")
        by_channel[c] = by_channel.get(c, 0) + 1
        by_outcome[o] = by_outcome.get(o, 0) + 1
        if ch_f and c != ch_f:
            continue
        if pk_f and str(it.get("page_key") or "").strip().lower() != pk_f:
            continue
        if out_f and o != out_f:
            continue
        if act_f and act_f not in str(it.get("actor_name") or "").lower():
            continue
        filtered.append(it)

    lim = max(1, min(int(limit or 20), MAX_EVIDENCE_ITEMS))
    return {
        "ok": True,
        "total_stored": len(items),
        "matched": len(filtered),
        "max_items": MAX_EVIDENCE_ITEMS,
        "by_channel": by_channel,
        "by_outcome": by_outcome,
        "items": filtered[:lim],
    }


def resolve_qa_image_path(
    filename: str,
    *,
    evidence_dir: Path | str | None = None,
    db_path: Path | str | None = None,
) -> Path | None:
    """Safely resolve a QA JPEG filename with strict allowlist (zero path traversal)."""
    fn = (filename or "").strip()
    if not fn or "/" in fn or "\\" in fn or ".." in fn or not _SAFE_FILENAME_RE.match(fn):
        return None
    edir = _resolve_evidence_dir(evidence_dir=evidence_dir, db_path=db_path).resolve()
    cand = (edir / fn).resolve()
    if cand.parent != edir or not cand.exists() or not cand.is_file():
        return None
    return cand


def capture_live_context_snapshot(
    *,
    note: str = "",
    evidence_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    snapshot_fetcher: Callable[[], dict[str, Any]] | None = None,
    screenshot_fetcher: Callable[[float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Take an on-demand QA screenshot ONLY AFTER reading live screen context (page, URL, open buyer, messages).

    Never disrupts an active send: checks _BRAVE_LOCK non-blocking first!
    """
    brave_busy = False
    locked_by_us = False
    brave_lock = None
    try:
        import block3_closer
        brave_lock = getattr(block3_closer, "_BRAVE_LOCK", None)
        if brave_lock is not None:
            locked_by_us = brave_lock.acquire(blocking=False)
            brave_busy = not locked_by_us
    except Exception:
        pass

    try:
        url_hint = ""
        asset_id = ""
        page_key = ""
        actor_name = ""
        inbound_text = ""
        outbound_text = ""
        screen_mode = "unknown"
        extra: dict[str, Any] = {"brave_busy": brave_busy}
        if note:
            extra["note"] = _scrub_text(note, 180)

        snap: dict[str, Any] = {}
        try:
            if snapshot_fetcher is not None:
                snap = snapshot_fetcher() or {}
            else:
                req = urllib.request.Request(f"{PHONE_STATION_URL}/snapshot", method="GET")
                with urllib.request.urlopen(req, timeout=3.5) as resp:
                    snap = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            extra["snapshot_error"] = _scrub_text(exc, 140)

        elements = snap.get("elements") if isinstance(snap, dict) else []
        if isinstance(elements, list):
            extra["elements_count"] = len(elements)
            all_labels: list[str] = []
            for el in elements:
                lbl = str(el.get("label") or "")
                res_id = str(el.get("resource_id") or "")
                if lbl:
                    all_labels.append(lbl)
                if not url_hint and ("url_bar" in res_id or "business.facebook.com" in lbl.lower() or "labs.google" in lbl.lower()):
                    url_hint = lbl
            m_aid = re.search(r"asset_id=([0-9]{8,22})", url_hint)
            if m_aid:
                asset_id = m_aid.group(1)

            labels_join = " | ".join(all_labels).lower()
            low_url = url_hint.lower()
            if "/inbox/facebook" in low_url or ("reply to comment" in labels_join) or ("no comments" in labels_join):
                screen_mode = "block4_facebook_comments"
            elif (
                "/inbox/" in low_url
                or "reply in messenger" in labels_join
                or ("all messages" in labels_join and "messenger" in labels_join)
            ):
                screen_mode = "block3_messenger_inbox"
            elif "/reels" in low_url or "create reel" in labels_join or "reel composer" in labels_join:
                screen_mode = "block7_reels_composer"
            elif "insights" in low_url:
                screen_mode = "block8_insights"
            elif "labs.google" in low_url or "flow" in low_url:
                screen_mode = "block9_google_flow"
            elif url_hint:
                screen_mode = "brave_other"

            extra["unread_empty_visible"] = "no messages" in labels_join
            extra["no_comments_visible"] = "no comments" in labels_join

            # Infer page_key from canonical LinkTw.in slug or page name visible on screen when URL omits asset_id
            if not page_key and not asset_id:
                if "lpsneg" in labels_join or "sofía bienestar" in labels_join or "sofia bienestar" in labels_join:
                    page_key = "sofia"
                elif "slgfhg" in labels_join or "carlos rutina" in labels_join:
                    page_key = "carlos"
                elif "zrpgtq" in labels_join or "dfmzia" in labels_join or "lupita" in labels_join:
                    page_key = "lupita"

            # Inspect open Messenger thread if we're in inbox
            if screen_mode == "block3_messenger_inbox":
                try:
                    import block3_closer
                    active = block3_closer.parse_active_thread(snap, "")
                    actor_name = str(active.get("seen_buyer") or "")
                    b_msgs = active.get("buyer_messages") or []
                    p_msgs = active.get("page_messages") or []
                    if b_msgs:
                        inbound_text = str(b_msgs[-1])
                    if p_msgs:
                        outbound_text = str(p_msgs[-1])
                    extra["visible_buyer_msgs"] = len(b_msgs)
                    extra["visible_page_msgs"] = len(p_msgs)
                    sidebar_bio = block3_closer.extract_profile_sidebar_bio(snap, actor_name) if actor_name else ""
                    if sidebar_bio:
                        extra["sidebar_bio"] = _scrub_text(sidebar_bio, 160)
                except Exception as exc:
                    extra["thread_parse_error"] = _scrub_text(exc, 120)

        # Fallback to active cached context if URL lacked asset_id (e.g. Brave address bar truncated)
        if not page_key and not asset_id:
            try:
                import block3_closer
                for pk_cand in ("sofia", "carlos", "lupita"):
                    c = block3_closer._get_closer_cache(pk_cand)
                    ad = c.get("active_draft")
                    if isinstance(ad, dict) and ad.get("header_lock_buyer"):
                        page_key = pk_cand
                        asset_id = str(ad.get("asset_id_verified") or "")
                        if not actor_name:
                            actor_name = str(ad.get("header_lock_buyer") or "")
                        break
            except Exception:
                pass

        extra["screen_mode"] = screen_mode
        extra["meta_wall_detected"] = _detect_meta_danger_wall(url_hint, labels_join if isinstance(elements, list) else "")
        return capture_qa_evidence(
            channel="live_audit",
            page_key=page_key,
            asset_id=asset_id,
            actor_name=actor_name or screen_mode,
            stage=f"live_audit_{screen_mode}",
            outcome="audit",
            inbound_text=inbound_text,
            outbound_text=outbound_text,
            url_hint=url_hint,
            captured_while_locked=locked_by_us,
            extra=extra,
            evidence_dir=evidence_dir,
            db_path=db_path,
            min_interval_sec=0.0,
            timeout_sec=timeout_sec,
            screenshot_fetcher=screenshot_fetcher,
        )
    finally:
        if locked_by_us and brave_lock is not None:
            try:
                brave_lock.release()
            except Exception:
                pass


_QA_URL_RE = re.compile(r"https?://|linktw\.in/|linktwin\.co/|amzn\.to/", re.I)
_META_DANGER_URL_TERMS = (
    "/checkpoint",
    "facebook.com/login",
    "business.facebook.com/login",
    "account_quality",
)
_META_DANGER_WALL_TERMS = (
    "account restricted",
    "temporarily blocked",
    "confirm your identity",
    "session expired",
    "log in to facebook",
    "your account has been disabled",
    "we suspended your account",
    "your account has been locked",
    "help us confirm it's you",
    "checkpoint",
)


def _detect_meta_danger_wall(url_hint: str, labels_join: str) -> str:
    low_url = (url_hint or "").lower()
    for ut in _META_DANGER_URL_TERMS:
        if ut in low_url:
            return f"url:{ut}"
    low_dom = (labels_join or "").lower()
    # Prevent false positives when an active Messenger thread is open and a buyer mentions these words
    if "reply in messenger" in low_dom:
        return ""
    for term in _META_DANGER_WALL_TERMS:
        if term in low_dom:
            return term
    return ""


def load_last_visual_qa_audit(
    *,
    evidence_dir: Path | str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    edir = _resolve_evidence_dir(evidence_dir=evidence_dir, db_path=db_path)
    p = edir / "last_visual_qa_audit.json"
    if not p.exists():
        return None
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def run_visual_qa_audit(
    *,
    capture_live: bool = True,
    limit: int = 20,
    evidence_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    snapshot_fetcher: Callable[[], dict[str, Any]] | None = None,
    screenshot_fetcher: Callable[[float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run automated Visual QA quality audit over recent context captures + optional live screen check.

    Detects: Meta login/checkpoint walls, blank screenshots, LatAm link leaks, polite-closing
    link-card spam, public-comment URL leaks, medical-claim compliance violations, failure spikes,
    and missing visual/context integrity. Persists last_visual_qa_audit.json atomically.
    """
    t0 = time.monotonic()
    edir = _resolve_evidence_dir(evidence_dir=evidence_dir, db_path=db_path)
    findings: list[dict[str, Any]] = []
    score = 100
    live_rec: dict[str, Any] | None = None

    def _add_finding(
        severity: str,
        code: str,
        detail: str,
        *,
        penalty: int,
        rec: dict[str, Any] | None = None,
    ) -> None:
        nonlocal score
        score -= int(penalty)
        findings.append({
            "severity": severity,
            "code": code,
            "detail": _scrub_text(detail, 240),
            "capture_id": str((rec or {}).get("capture_id") or ""),
            "channel": str((rec or {}).get("channel") or ""),
            "page_key": str((rec or {}).get("page_key") or ""),
            "actor_name": str((rec or {}).get("actor_name") or ""),
            "image_url": str((rec or {}).get("image_url") or ""),
        })

    # 1. Optional live context-aware screenshot & Meta checkpoint/wall check
    if capture_live:
        live_rec = capture_live_context_snapshot(
            note="Automated Visual QA Audit",
            evidence_dir=edir,
            snapshot_fetcher=snapshot_fetcher,
            screenshot_fetcher=screenshot_fetcher,
        )
        if not live_rec.get("screenshot_ok"):
            _add_finding(
                "warn",
                "SCREENSHOT_UNAVAILABLE",
                f"Live screenshot capture failed: {live_rec.get('screenshot_error') or 'unavailable'}",
                penalty=15,
                rec=live_rec,
            )
        else:
            img_b = int(live_rec.get("image_bytes") or 0)
            if img_b < 5000 and screenshot_fetcher is None:
                _add_finding(
                    "warn",
                    "SUSPICIOUS_BLANK_SCREENSHOT",
                    f"Live screenshot unusually small ({img_b} bytes) — screen may be blank/off",
                    penalty=15,
                    rec=live_rec,
                )
        wall = str(((live_rec.get("extra") or {}).get("meta_wall_detected")) or "")
        if wall:
            _add_finding(
                "critical",
                "META_WALL_OR_CHECKPOINT",
                f"Meta danger wall detected on live screen: '{wall}'",
                penalty=45,
                rec=live_rec,
            )

    # 2. Audit recent context-bound send captures
    listed = list_qa_evidence(limit=max(1, int(limit or 20)), evidence_dir=edir)
    all_recent = listed.get("items") or []
    send_channels = {"direct_dm", "direct_dm_nudge", "public_comment", "c2dm", "reel_publish"}
    send_items = [it for it in all_recent if str(it.get("channel") or "") in send_channels]

    try:
        import block2_ai
    except Exception:
        block2_ai = None  # type: ignore
    try:
        import block3_closer
    except Exception:
        block3_closer = None  # type: ignore

    consec_fails = 0
    max_consec_fails = 0
    total_fails = 0
    missing_ctx_count = 0

    for it in send_items:
        ch = str(it.get("channel") or "")
        outcome = str(it.get("outcome") or "")
        inbound = str(it.get("inbound_text") or "")
        outbound = str(it.get("outbound_text") or "")
        actor = str(it.get("actor_name") or "")
        pk = str(it.get("page_key") or "")

        if outcome in ("fail", "error"):
            total_fails += 1
            consec_fails += 1
            max_consec_fails = max(max_consec_fails, consec_fails)
        else:
            consec_fails = 0

        if not actor or pk in ("", "unknown") or not it.get("screenshot_ok"):
            missing_ctx_count += 1

        if outcome != "ok" or not outbound:
            continue

        has_url = bool(_QA_URL_RE.search(outbound))

        # Invariant A: Zero LatAm link leaks (DM + C2DM)
        if ch in ("direct_dm", "c2dm") and has_url:
            latam_hit = bool(it.get("is_non_us_latam"))
            if not latam_hit and block3_closer is not None and inbound:
                try:
                    latam_hit = bool(block3_closer.detect_non_us_latam(inbound))
                except Exception:
                    latam_hit = False
            if latam_hit:
                _add_finding(
                    "critical",
                    "LATAM_LINK_LEAK",
                    f"Sent US link to Non-US LatAm buyer '{actor}' ({pk}): inbound='{inbound[:60]}'",
                    penalty=35,
                    rec=it,
                )

        # Invariant B: Zero link-card / price-pitch spam on polite closing acks ('Okey grasias')
        if ch == "direct_dm" and block3_closer is not None and inbound:
            try:
                is_close = bool(block3_closer.is_polite_closing_message(inbound))
            except Exception:
                is_close = False
            if is_close and (has_url or "$32" in outbound or "$40" in outbound):
                _add_finding(
                    "warn",
                    "CLOSING_LINK_SPAM",
                    f"Spammed link/price pitch on polite closing '{inbound[:40]}' for '{actor}' ({pk})",
                    penalty=15,
                    rec=it,
                )

        # Invariant C: Zero URLs in public comments
        if ch == "public_comment" and has_url:
            _add_finding(
                "critical",
                "PUBLIC_COMMENT_URL_LEAK",
                f"Public comment to '{actor}' ({pk}) contained a URL (Meta reach killer)",
                penalty=35,
                rec=it,
            )

        # Invariant D: Zero medical claim / forbidden compliance words
        if ch in ("direct_dm", "direct_dm_nudge", "public_comment", "c2dm") and block2_ai is not None:
            try:
                ok_med, med_issues = block2_ai.lint_sofia_text(outbound, require_amazon=False, forbid_urls=False)
                med_only = [m for m in (med_issues or []) if "medical" in str(m).lower() or "forbidden" in str(m).lower() or "prohib" in str(m).lower()]
                if not ok_med and med_only:
                    _add_finding(
                        "critical",
                        "MEDICAL_CLAIM_LEAK",
                        f"Compliance violation on {ch} to '{actor}': {'; '.join(med_only[:2])}",
                        penalty=40,
                        rec=it,
                    )
            except Exception:
                pass

    if max_consec_fails >= 2 or total_fails >= 3:
        _add_finding(
            "critical" if max_consec_fails >= 3 else "warn",
            "FAILURE_SPIKE",
            f"Recent failure cluster detected ({total_fails} fails, max {max_consec_fails} consecutive in last {len(send_items)} captures)",
            penalty=25 if max_consec_fails >= 3 else 15,
        )

    if missing_ctx_count >= 2:
        _add_finding(
            "warn",
            "MISSING_VISUAL_OR_CONTEXT",
            f"{missing_ctx_count} recent send capture(s) lacked screenshot or complete actor/page context",
            penalty=10,
        )

    score = max(0, min(100, score))
    has_critical = any(f["severity"] == "critical" for f in findings)
    verdict = "CRITICAL" if (has_critical or score < 60) else ("WARN" if (findings or score < 85) else "PASS")
    now = time.time()
    report: dict[str, Any] = {
        "ok": verdict == "PASS",
        "verdict": verdict,
        "score": score,
        "ts": round(now, 3),
        "ts_human": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)),
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        "audited_captures": len(send_items),
        "total_stored": int(listed.get("total_stored") or 0),
        "findings_count": len(findings),
        "critical_count": sum(1 for f in findings if f["severity"] == "critical"),
        "warn_count": sum(1 for f in findings if f["severity"] == "warn"),
        "findings": findings,
        "live_capture": (
            {
                "capture_id": live_rec.get("capture_id", ""),
                "screenshot_ok": bool(live_rec.get("screenshot_ok")),
                "page_key": live_rec.get("page_key", ""),
                "page_name": live_rec.get("page_name", ""),
                "screen_mode": (live_rec.get("extra") or {}).get("screen_mode", ""),
                "actor_name": live_rec.get("actor_name", ""),
                "image_url": live_rec.get("image_url", ""),
                "latency_ms": live_rec.get("latency_ms", 0.0),
                "meta_wall_detected": (live_rec.get("extra") or {}).get("meta_wall_detected", ""),
            }
            if isinstance(live_rec, dict)
            else None
        ),
        "summary": (
            f"Visual QA {verdict} ({score}/100 · {len(send_items)} captures · {len(findings)} finding(s))"
            if findings
            else f"Visual QA PASS ({score}/100 · {len(send_items)} send captures audited · 0 issues)"
        ),
    }

    try:
        edir.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            _atomic_write_json(edir / "last_visual_qa_audit.json", report)
    except Exception:
        pass

    return report
