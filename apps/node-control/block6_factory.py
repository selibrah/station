#!/usr/bin/env python3
"""
block6_factory.py — Block 6: On-Phone 9:16 Reels Video Factory, Captions & Sentinel QA

Runs 100% standalone on the Galaxy S20 FE using Termux FFmpeg 9.1 + Pillow 13 +
~/rootation/scripts/render_captions_py.py (zero Mac dependency, zero cloud video fees).

Capabilities:
  1. Toolchain health check (ffmpeg, ffprobe, Pillow, DejaVuSans-Bold, render_captions_py.py).
  2. Source clip inventory: Flow downloads (/sdcard/Download/*.mp4), ~/rootation/generated/*.mp4,
     and 4K physical product B-roll (~/rootation/assets/IMG_*.MOV).
  3. Ready-to-Post Reels Queue (~/rootation/ready_to_post/*.mp4) with cached ffprobe metadata,
     Sentinel QA checks (1080x1920, duration, audio, -14 LUFS), JPEG preview thumbs, & MP4 playback.
  4. Timed Caption Beat Builder + Sentinel 150% Compliance Linter (blocks medical claims & DM-spam CTAs).
  5. Background 9:16 Reel Assembler:
     - Scales/crops Hook + optional 4K physical jar B-roll to crisp 1080x1920 @ 30fps
     - Renders transparent 1080x1920 RGBA caption PNGs (white + #00F0FF cyan highlight, 8px outline, y=700 safe zone)
     - Composites timed captions + normalizes audio to EBU R128 -14 LUFS
     - Audits rendered MP4 and promotes verified Reels directly into ~/rootation/ready_to_post/ (feeding Block 7!).
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import node_platform

broadcast_compositor: Any = None
lipsync_cloner: Any = None
_STUDIO_IMPORTS_TRIED = False


def _load_studio_modules() -> None:
    """Lazily import sibling broadcast modules after block6_factory finishes initializing."""
    global broadcast_compositor, lipsync_cloner, _STUDIO_IMPORTS_TRIED
    if _STUDIO_IMPORTS_TRIED:
        return
    _STUDIO_IMPORTS_TRIED = True
    if broadcast_compositor is None:
        try:
            import broadcast_compositor as _bc  # type: ignore[import-not-found]
            broadcast_compositor = _bc
        except ImportError:
            pass
    if lipsync_cloner is None:
        try:
            import lipsync_cloner as _lc  # type: ignore[import-not-found]
            lipsync_cloner = _lc
        except ImportError:
            pass

ROOTATION_DIR = node_platform.rootation_dir()
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
GENERATED_DIR = ROOTATION_DIR / "generated"
READY_DIR = ROOTATION_DIR / "ready_to_post"
ARCHIVE_DIR = ROOTATION_DIR / "archive_reels"
DISCARDED_TAKES_DIR = ROOTATION_DIR / "discarded_takes"
ASSETS_DIR = ROOTATION_DIR / "assets"
DOWNLOADS_DIR = node_platform.downloads_dir()
CAP_PY = ROOTATION_DIR / "scripts" / "render_captions_py.py"
THUMB_DIR = DATA_DIR / "b6_thumbs"

FFMPEG = node_platform.find_ffmpeg()
FFPROBE = node_platform.find_ffprobe()

FORBIDDEN_MEDICAL_RE = re.compile(
    r"\b(medicina|medicamento|cura|curan|curar|sana|sanar|trata|tratamiento|diabetes|diab[eé]tic[oa]s?|"
    r"insulina|metformina|ozempic|enfermedad|presi[oó]n\s+arterial|colesterol\s+alto)\b",
    re.I,
)
FORBIDDEN_DM_CTA_RE = re.compile(
    r"(comenta\s+[«\"']?(?:precio|link|rutina|info)|comment\s+[«\"']?(?:link|price|info)|"
    r"te\s+mando\s+el\s+(?:enlace|link)|dm\s+me\s+for|m[aá]ndame\s+mensaje)",
    re.I,
)

# High-value Spanish wellness keywords automatically highlighted in #00F0FF cyan when no highlight specified
AUTO_HIGHLIGHT_RE = re.compile(
    r"\b(dos\s+gomitas|2\s+gomitas|sin\s+az[uú]car|cero\s+az[uú]car|berberina|canela|amazon|"
    r"enlace\s+en\s+mi\s+bio|bio|cena|antojos|c[aá]psulas|costco|walmart|rootation)\b",
    re.I,
)

_PROBE_CACHE: dict[str, dict[str, Any]] = {}
_B6_CACHE_LOCK = threading.Lock()
_B6_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
B6_CACHE_TTL_SEC = 5.0
_JOB_LOCK = threading.Lock()
_BUILD_JOB: dict[str, Any] = {
    "running": False,
    "state": "idle",
    "stage": "",
    "output_name": "",
    "output_file": "",
    "started_at": 0.0,
    "finished_at": 0.0,
    "duration_sec": 0.0,
    "size_mb": 0.0,
    "qa": None,
    "error": "",
    "broadcast_mode": False,
    "face_safe_y": None,
    "karaoke_frames": 0,
    "antidup_seed": "",
    "comment_bubble": None,
}


def invalidate_block6_cache() -> None:
    with _B6_CACHE_LOCK:
        _B6_CACHE["ts"] = 0.0
        _B6_CACHE["data"] = None


def check_toolchain() -> dict[str, Any]:
    ff_ok = bool(FFMPEG and Path(FFMPEG).exists())
    fp_ok = bool(FFPROBE and Path(FFPROBE).exists())
    try:
        import PIL  # noqa: F401
        pil_ok = True
        pil_ver = getattr(PIL, "__version__", "ok")
    except Exception:
        pil_ok = False
        pil_ver = ""
    cap_ok = CAP_PY.exists()
    font_path = node_platform.find_bold_font()
    ready = ff_ok and fp_ok and pil_ok and bool(font_path)
    return {
        "ready": ready,
        "ffmpeg": ff_ok,
        "ffprobe": fp_ok,
        "pillow": pil_ok,
        "pillow_version": pil_ver,
        "caption_script": cap_ok,
        "font_path": font_path,
    }


def probe_media(path: Path) -> dict[str, Any]:
    """Fast cached ffprobe inspector for MP4/MOV clips."""
    try:
        st = path.stat()
    except OSError:
        return {"ok": False, "error": "File not found"}
    cache_key = f"{path}:{st.st_mtime_ns}:{st.st_size}"
    if cache_key in _PROBE_CACHE:
        return dict(_PROBE_CACHE[cache_key])

    info: dict[str, Any] = {
        "ok": False,
        "name": path.name,
        "path": str(path),
        "size_mb": round(st.st_size / (1024 * 1024), 2),
        "mtime": st.st_mtime,
        "mtime_human": time.strftime("%m-%d %H:%M", time.localtime(st.st_mtime)),
        "width": 0,
        "height": 0,
        "duration_sec": 0.0,
        "fps": 0.0,
        "has_audio": False,
        "is_9_16": False,
    }
    if not (FFPROBE and Path(FFPROBE).exists()):
        return info
    try:
        p = subprocess.run(
            [FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if p.returncode != 0:
            return info
        data = json.loads(p.stdout)
        fmt = data.get("format") or {}
        info["duration_sec"] = round(float(fmt.get("duration") or 0.0), 2)
        for s in data.get("streams") or []:
            if s.get("codec_type") == "video" and not info["width"]:
                w = int(s.get("width") or 0)
                h = int(s.get("height") or 0)
                # Account for rotation tag on iPhone MOV files
                rot = 0
                for sd in s.get("side_data_list") or []:
                    if "rotation" in sd:
                        rot = abs(int(sd["rotation"]))
                if rot in (90, 270):
                    w, h = h, w
                info["width"] = w
                info["height"] = h
                info["is_9_16"] = bool(w > 0 and h > w and abs((w / h) - (9 / 16)) < 0.08)
                rfr = str(s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1")
                if "/" in rfr:
                    num, den = rfr.split("/", 1)
                    if float(den or 0) > 0:
                        info["fps"] = round(float(num) / float(den), 1)
            elif s.get("codec_type") == "audio":
                info["has_audio"] = True
        info["ok"] = info["width"] > 0 and info["duration_sec"] > 0
        _PROBE_CACHE[cache_key] = dict(info)
        return info
    except Exception:
        return info


def lint_caption_beats(beats: list[dict[str, Any]]) -> tuple[bool, list[str], list[str]]:
    """Sentinel Pre-Build Compliance Linter for Reels captions (zero medical claims, 150% bio protection)."""
    errors: list[str] = []
    warnings: list[str] = []
    if not beats:
        return False, ["Add at least 1 caption beat before building."], []

    full_text = " ".join(str(b.get("text") or "") for b in beats)
    med_hits = FORBIDDEN_MEDICAL_RE.findall(full_text)
    if med_hits:
        errors.append(f"Blocked medical claim word(s): {', '.join(sorted(set(m.lower() for m in med_hits)))}")

    dm_hits = FORBIDDEN_DM_CTA_RE.findall(full_text)
    if dm_hits:
        errors.append("Blocked 50%-cannibalization DM phrase ('comenta precio/link' — direct viewers to bio link instead for 150%!)")

    for i, b in enumerate(beats, 1):
        txt = str(b.get("text") or "").strip()
        st = float(b.get("start") or 0.0)
        en = float(b.get("end") or 0.0)
        if not txt:
            errors.append(f"Beat #{i} is empty")
        if en <= st:
            errors.append(f"Beat #{i} end ({en}s) must be greater than start ({st}s)")
        if len(txt) > 52:
            warnings.append(f"Beat #{i} is long ({len(txt)} chars) — keep <= 44 chars for big readable Reels text")
        if re.search(r"https?://|linktw\.in|amazon\.com", txt, re.I):
            warnings.append(f"Beat #{i} has a raw URL — say 'enlace en mi bio' on-screen instead")

    return len(errors) == 0, errors, warnings


def build_caption_beats_from_script(script_text: str, total_duration: float = 8.0) -> list[dict[str, Any]]:
    """Deterministically chunk a Spanish voiceover script into punchy 3-5 word Reels caption beats with cyan keywords."""
    clean = re.sub(r"\s+", " ", (script_text or "").strip())
    if not clean:
        return []
    words = clean.split(" ")
    chunks: list[str] = []
    buf: list[str] = []
    for w in words:
        buf.append(w)
        ends_clause = bool(re.search(r"[,.;:!?]$", w))
        if len(buf) >= 5 or (len(buf) >= 3 and ends_clause):
            chunks.append(" ".join(buf))
            buf = []
    if buf:
        if chunks and len(buf) == 1 and len(chunks[-1].split()) <= 5:
            chunks[-1] = chunks[-1] + " " + buf[0]
        else:
            chunks.append(" ".join(buf))

    dur = max(2.0, float(total_duration or 8.0))
    total_words = max(1, sum(len(c.split()) for c in chunks))
    beats: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, ch in enumerate(chunks):
        frac = len(ch.split()) / total_words
        seg = max(0.8, round(dur * frac, 2))
        end_t = round(dur if idx == len(chunks) - 1 else min(dur, cursor + seg), 2)
        m_hi = AUTO_HIGHLIGHT_RE.search(ch)
        beats.append({
            "start": round(cursor, 2),
            "end": end_t,
            "text": ch,
            "highlight": m_hi.group(0).upper() if m_hi else "",
        })
        cursor = end_t
    return beats


def evaluate_reel_qa(info: dict[str, Any], lufs: float | None = None) -> dict[str, Any]:
    """Sentinel QA checklist for a finished 9:16 Reel."""
    checks: list[dict[str, Any]] = []
    res_ok = info.get("width") == 1080 and info.get("height") == 1920
    ratio_ok = bool(info.get("is_9_16"))
    checks.append({"name": "9:16 Vertical", "ok": res_ok or ratio_ok, "detail": f"{info.get('width', 0)}x{info.get('height', 0)}"})

    dur = float(info.get("duration_sec") or 0.0)
    dur_ok = 3.8 <= dur <= 45.0
    checks.append({"name": "Reels Duration", "ok": dur_ok, "detail": f"{dur:.1f}s (ideal 4–35s)"})

    aud_ok = bool(info.get("has_audio"))
    checks.append({"name": "Audio Stream", "ok": aud_ok, "detail": "AAC present" if aud_ok else "Silent video"})

    if lufs is not None:
        lufs_ok = -17.5 <= lufs <= -11.0
        checks.append({"name": "Loudness (-14 LUFS)", "ok": lufs_ok, "detail": f"{lufs:.1f} LUFS"})

    passed = all(c["ok"] for c in checks)
    return {"passed": passed, "label": "Sentinel PASS" if passed else "Review", "checks": checks}


def measure_integrated_lufs(video_path: Path) -> float | None:
    """Measure EBU R128 integrated loudness via ffmpeg loudnorm analysis."""
    if not (FFMPEG and Path(FFMPEG).exists()) or not video_path.exists():
        return None
    try:
        p = subprocess.run(
            [FFMPEG, "-hide_banner", "-i", str(video_path), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=40,
        )
        m = re.search(r'"input_i"\s*:\s*"(-?\d+(?:\.\d+)?)"', p.stderr or "")
        if m:
            return round(float(m.group(1)), 1)
    except Exception:
        pass
    return None


def ensure_thumbnail(video_path: Path) -> Path | None:
    """Generate a lightweight 270x480 JPEG preview frame for mobile Reel inspection."""
    if not video_path.exists() or not (FFMPEG and Path(FFMPEG).exists()):
        return None
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", video_path.stem)
    out_jpg = THUMB_DIR / f"{safe}_{video_path.stat().st_size}.jpg"
    if out_jpg.exists() and out_jpg.stat().st_size > 1000:
        return out_jpg
    try:
        subprocess.run(
            [FFMPEG, "-y", "-ss", "1.0", "-i", str(video_path), "-vframes", "1", "-vf", "scale=270:-2", "-q:v", "6", str(out_jpg)],
            capture_output=True,
            timeout=15,
            check=True,
        )
        return out_jpg if out_jpg.exists() else None
    except Exception:
        return None


QA_PACKETS_DIR = DATA_DIR / "qa_packets"


def resolve_qa_packet_asset(filename: str) -> Path | None:
    """Safely resolve a cached QA packet JPEG contact sheet or MP3 audio preview."""
    clean = Path(str(filename or "")).name
    if not clean or clean != str(filename or "").strip():
        return None
    if not clean.lower().endswith((".jpg", ".jpeg", ".mp3")):
        return None
    p = (QA_PACKETS_DIR / clean).resolve()
    try:
        p.relative_to(QA_PACKETS_DIR.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def build_reel_qa_packet(
    video_path: Path,
    *,
    item_id: str = "",
    info: dict[str, Any] | None = None,
    lufs: float | None = None,
    packets_dir: Path | None = None,
) -> dict[str, Any]:
    """Generate a lightweight Pre-Publish QA Packet: 3-frame JPEG contact sheet + 5s audio preview + Sentinel checks."""
    pdir = Path(packets_dir) if packets_dir is not None else QA_PACKETS_DIR
    pdir.mkdir(parents=True, exist_ok=True)

    probe = dict(info) if isinstance(info, dict) and info else (probe_media(video_path) if video_path.exists() else {})
    dur = float(probe.get("duration_sec") or 0.0)
    if lufs is None and probe.get("has_audio") and video_path.exists():
        lufs = measure_integrated_lufs(video_path)
    qa = evaluate_reel_qa(probe, lufs=lufs)

    safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", (item_id or video_path.stem))[:56]
    size_tag = video_path.stat().st_size if video_path.exists() else 0
    sheet_name = f"{safe_stem}_{size_tag}_3f.jpg"
    audio_name = f"{safe_stem}_{size_tag}_5s.mp3"
    sheet_path = pdir / sheet_name
    audio_path = pdir / audio_name

    sheet_ok = sheet_path.is_file() and sheet_path.stat().st_size > 1000
    audio_ok = audio_path.is_file() and audio_path.stat().st_size > 1000

    if not sheet_ok and video_path.exists() and FFMPEG and Path(FFMPEG).exists():
        try:
            t1 = round(min(0.6, max(0.05, dur * 0.12)), 2) if dur > 0 else 0.5
            t2 = round(max(0.1, dur * 0.50), 2) if dur > 0 else 2.0
            t3 = round(max(0.15, dur * 0.85), 2) if dur > 0 else 3.5
            tmp_frames: list[Path] = []
            for idx, ts_mark in enumerate((t1, t2, t3)):
                fp = pdir / f".tmp_{safe_stem}_{idx}.jpg"
                r = subprocess.run(
                    [FFMPEG, "-y", "-ss", str(ts_mark), "-i", str(video_path), "-vframes", "1", "-vf", "scale=240:-2", "-q:v", "6", str(fp)],
                    capture_output=True,
                    timeout=12,
                )
                if r.returncode == 0 and fp.is_file() and fp.stat().st_size > 500:
                    tmp_frames.append(fp)
            if tmp_frames:
                if len(tmp_frames) == 1:
                    tmp_frames[0].replace(sheet_path)
                else:
                    try:
                        from PIL import Image  # type: ignore

                        imgs = [Image.open(fp).convert("RGB") for fp in tmp_frames]
                        h = max(im.height for im in imgs)
                        resized = [
                            im.resize((max(1, int(im.width * (h / max(1, im.height)))), h))
                            for im in imgs
                        ]
                        total_w = sum(im.width for im in resized)
                        canvas = Image.new("RGB", (total_w, h), (12, 16, 22))
                        x_off = 0
                        for im in resized:
                            canvas.paste(im, (x_off, 0))
                            x_off += im.width
                        canvas.save(sheet_path, format="JPEG", quality=80)
                    except Exception:
                        # Fallback to middle frame if Pillow is unavailable
                        tmp_frames[len(tmp_frames) // 2].replace(sheet_path)
            for fp in tmp_frames:
                try:
                    if fp.exists():
                        fp.unlink()
                except Exception:
                    pass
            sheet_ok = sheet_path.is_file() and sheet_path.stat().st_size > 1000
        except Exception:
            sheet_ok = False

    if not audio_ok and probe.get("has_audio") and video_path.exists() and FFMPEG and Path(FFMPEG).exists():
        try:
            r = subprocess.run(
                [FFMPEG, "-y", "-ss", "0", "-t", "5", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "22050", "-b:a", "64k", str(audio_path)],
                capture_output=True,
                timeout=15,
            )
            audio_ok = r.returncode == 0 and audio_path.is_file() and audio_path.stat().st_size > 500
        except Exception:
            audio_ok = False

    return {
        "filename": video_path.name,
        "duration_sec": round(dur, 1),
        "width": int(probe.get("width") or 0),
        "height": int(probe.get("height") or 0),
        "has_audio": bool(probe.get("has_audio")),
        "lufs": lufs,
        "sentinel_passed": bool(qa.get("passed")),
        "sentinel_label": str(qa.get("label") or ""),
        "sentinel_checks": qa.get("checks") or [],
        "contact_sheet_file": sheet_name if sheet_ok else "",
        "contact_sheet_url": f"/api/v1/qa/packet/{sheet_name}" if sheet_ok else "",
        "audio_preview_file": audio_name if audio_ok else "",
        "audio_preview_url": f"/api/v1/qa/packet/{audio_name}" if audio_ok else "",
        "generated_at": time.time(),
    }


def _is_hidden_or_appledouble(name: str) -> bool:
    return not name or name.startswith(".") or name.startswith("._")


def list_source_clips() -> dict[str, list[dict[str, Any]]]:
    """List available Hook clips (Flow downloads + generated) and 4K product B-roll clips on phone."""
    hooks: list[dict[str, Any]] = []
    broll: list[dict[str, Any]] = []

    if GENERATED_DIR.exists():
        gen_files = [p for p in GENERATED_DIR.glob("*.mp4") if not _is_hidden_or_appledouble(p.name)]
        for p in sorted(gen_files, key=lambda x: x.stat().st_mtime, reverse=True)[:12]:
            info = probe_media(p)
            info["source"] = "generated"
            hooks.append(info)

    if DOWNLOADS_DIR.exists():
        # Include recent Google Flow & wellness MP4s downloaded on Android Chrome
        cands = sorted(
            [p for p in DOWNLOADS_DIR.glob("*.mp4") if not _is_hidden_or_appledouble(p.name)],
            key=lambda x: x.stat().st_mtime,
            reverse=True,
        )
        matched = [
            p for p in cands
            if any(k in p.name.lower() for k in ("woman", "woman_holding", "man_holding", "gummy", "berberin", "sofia", "carlos", "lupita", "abuela", "flow", "rootation", "reel", "exp"))
        ]
        for p in matched[:12]:
            info = probe_media(p)
            info["source"] = "flow_download"
            hooks.append(info)

    if ASSETS_DIR.exists():
        asset_files = [
            p for p in (list(ASSETS_DIR.glob("*.MOV")) + list(ASSETS_DIR.glob("*.mov")) + list(ASSETS_DIR.glob("*.mp4")))
            if not _is_hidden_or_appledouble(p.name)
        ]
        for p in sorted(asset_files):
            info = probe_media(p)
            info["source"] = "jar_broll"
            broll.append(info)

    hooks.sort(key=lambda x: x.get("mtime", 0), reverse=True)
    return {"hooks": hooks[:15], "broll": broll[:12]}


def _load_ready_status_maps() -> tuple[set[str], dict[str, str]]:
    """Return (published_filenames, active_scheduled_filename -> human_time) safely without hard circular deps."""
    published: set[str] = set()
    scheduled: dict[str, str] = {}
    try:
        import block7_publisher  # lazy import to avoid circular import on module load
        get_pub_fn = getattr(block7_publisher, "get_published_filenames", None)
        if callable(get_pub_fn):
            published = {str(x) for x in (get_pub_fn() or set()) if x}
        else:
            conn = block7_publisher.init_publish_db()
            try:
                rows = conn.execute("SELECT DISTINCT filename FROM published_reels WHERE verified=1").fetchall()
                published = {str(r[0]) for r in rows if r and r[0]}
            finally:
                conn.close()
        for it in block7_publisher.load_schedule() or []:
            if isinstance(it, dict) and it.get("status") == "scheduled":
                fn = str(it.get("filename") or "").strip()
                if fn and fn not in scheduled:
                    scheduled[fn] = str(it.get("scheduled_human") or "")
    except Exception:
        pass
    return published, scheduled


def list_ready_reels() -> list[dict[str, Any]]:
    """List all finished 9:16 Reels in ~/rootation/ready_to_post/ ready for Block 7 publishing."""
    reels: list[dict[str, Any]] = []
    if not READY_DIR.exists():
        return reels
    import pages_registry
    published, scheduled = _load_ready_status_maps()
    cands = [p for p in READY_DIR.glob("*.mp4") if not _is_hidden_or_appledouble(p.name)]
    for p in sorted(cands, key=lambda x: x.stat().st_mtime, reverse=True)[:36]:
        info = probe_media(p)
        qa = evaluate_reel_qa(info)
        info["qa"] = qa
        info["page_key"] = pages_registry.infer_page_key_from_filename(p.name)
        if p.name in published:
            info["status_badge"] = "LIVE"
            info["scheduled_human"] = ""
            info["scheduled_for"] = ""
        elif p.name in scheduled:
            info["status_badge"] = "SCHEDULED"
            info["scheduled_human"] = scheduled[p.name]
            info["scheduled_for"] = scheduled[p.name]
        else:
            info["status_badge"] = "READY"
            info["scheduled_human"] = ""
            info["scheduled_for"] = ""
        reels.append(info)
    return reels


def resolve_safe_media_path(filename: str, folder: str = "ready") -> Path | None:
    """Strictly validate filename against allowed phone media directories (zero path traversal)."""
    raw_name = str(filename or "")
    if not raw_name or ".." in raw_name or "/" in raw_name or "\\" in raw_name:
        return None
    clean = Path(raw_name).name
    if not clean or clean != raw_name or _is_hidden_or_appledouble(clean):
        return None
    folder_map = {
        "ready": READY_DIR,
        "archive": ARCHIVE_DIR,
        "downloads": DOWNLOADS_DIR,
        "generated": GENERATED_DIR,
        "assets": ASSETS_DIR,
    }
    f_key = str(folder or "ready").strip().lower()
    if f_key == "auto":
        roots = (READY_DIR, ARCHIVE_DIR, DOWNLOADS_DIR, GENERATED_DIR, ASSETS_DIR)
    elif f_key in folder_map:
        roots = (folder_map[f_key],)
    else:
        roots = (DOWNLOADS_DIR,)
    for base in roots:
        try:
            base_res = base.resolve()
            cand = (base / clean).resolve()
            cand.relative_to(base_res)
        except (ValueError, OSError):
            continue
        if cand.exists() and cand.is_file():
            return cand
    return None


def save_uploaded_video(filename: str, raw_bytes: bytes, target: str = "downloads") -> dict[str, Any]:
    """Validate, sanitize, and atomically write an uploaded MP4/MOV/WEBM (<= 150 MB)."""
    if not raw_bytes:
        return {"ok": False, "error": "Empty upload"}
    max_bytes = 150 * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        return {"ok": False, "error": f"File too large ({round(len(raw_bytes) / (1024 * 1024), 1)} MB > 150 MB limit)"}

    base_name = Path(str(filename or "").replace("\\", "/")).name
    ext = Path(base_name).suffix.lower()
    if ext not in (".mp4", ".mov", ".webm"):
        return {"ok": False, "error": f"Unsupported format '{ext or '(none)'}'; allowed: .mp4, .mov, .webm"}

    safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(base_name).stem).strip("._-")
    if not safe_stem:
        safe_stem = f"upload_{int(time.time())}"
    safe_name = f"{safe_stem}{ext}"

    tgt = "ready" if str(target or "").strip().lower() == "ready" else "downloads"
    dest_dir = READY_DIR if tgt == "ready" else DOWNLOADS_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (dest_dir / safe_name).resolve()
    try:
        dest_path.relative_to(dest_dir.resolve())
    except ValueError:
        return {"ok": False, "error": "Invalid target path"}

    tmp_path = dest_dir / f".{safe_name}.{os.getpid()}.{int(time.time() * 1000)}.tmp"
    try:
        tmp_path.write_bytes(raw_bytes)
        tmp_path.replace(dest_path)
    except Exception as e:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": f"Write failed: {e}"}

    invalidate_block6_cache()
    size_mb = round(len(raw_bytes) / (1024 * 1024), 2)
    return {
        "ok": True,
        "filename": safe_name,
        "folder": tgt,
        "size_mb": size_mb,
        "path": str(dest_path),
    }


def preview_clones(
    page_key: str = "sofia",
    count: int = 5,
    target_lang: str = "es-US",
    source_angle: str = "",
    use_ai: bool = True,
) -> dict[str, Any]:
    """Safely delegate clone script previews to lipsync_cloner if available."""
    _load_studio_modules()
    fn = getattr(lipsync_cloner, "generate_clone_scripts", None) if lipsync_cloner is not None else None
    if not callable(fn):
        return {"ok": False, "clones": [], "error": "lipsync_cloner unavailable"}
    try:
        clones = fn(
            page_key=page_key,
            count=count,
            target_lang=target_lang,
            source_angle=source_angle,
            use_ai=use_ai,
        )
        return {"ok": True, "clones": clones if isinstance(clones, list) else []}
    except Exception as e:
        return {"ok": False, "clones": [], "error": str(e)[:180]}


def archive_ready_reel(filename: str, reason: str = "") -> dict[str, Any]:
    """Safely move a finished Reel from ready_to_post/ to archive_reels/ and log the reason."""
    src = resolve_safe_media_path(filename, "ready")
    if not src:
        return {
            "ok": False,
            "archived": False,
            "filename": str(filename or ""),
            "reason": (reason or "").strip()[:200],
            "error": f"Reel file '{filename}' not found in ready_to_post/",
        }
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    dest = ARCHIVE_DIR / src.name
    if dest.exists():
        dest = ARCHIVE_DIR / f"{src.stem}_{int(time.time())}{src.suffix}"
    shutil.move(str(src), str(dest))

    log_path = DATA_DIR / "block6_archive_log.json"
    entries: list[dict[str, Any]] = []
    try:
        if log_path.exists():
            raw = json.loads(log_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, list):
                entries = raw
    except Exception:
        entries = []
    rec = {
        "ts": time.time(),
        "time": time.strftime("%m-%d %H:%M", time.localtime()),
        "filename": src.name,
        "file": src.name,
        "archived_name": dest.name,
        "reason": (reason or "Archived from dashboard").strip()[:200],
        "archived_path": str(dest),
    }
    entries.insert(0, rec)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = log_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries[:200], indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(log_path)
    invalidate_block6_cache()
    return {
        "ok": True,
        "archived": True,
        "filename": src.name,
        "file": src.name,
        "archived_to": str(dest),
        "reason": rec["reason"],
        "entry": rec,
    }


def _build_qa_contact_sheet_b64(video_path: Path, dur: float) -> str:
    """Build a compact 3-frame horizontal JPEG strip (810x480) and return base64."""
    vp = Path(video_path)
    if not vp.exists() or dur <= 0 or not (FFMPEG and Path(FFMPEG).exists()):
        return ""
    max_t = max(0.05, dur - 0.1)
    stamps = [
        round(min(0.8, max_t), 2),
        round(min(max(0.05, dur * 0.5), max_t), 2),
        round(min(max(1.0, dur - 1.0), max_t), 2),
    ]
    fd, tmp_name = tempfile.mkstemp(prefix="b6_qa_strip_", suffix=".jpg")
    os.close(fd)
    tmp_jpg = Path(tmp_name)
    try:
        cmd = [
            FFMPEG, "-y",
            "-ss", f"{stamps[0]:.2f}", "-i", str(vp),
            "-ss", f"{stamps[1]:.2f}", "-i", str(vp),
            "-ss", f"{stamps[2]:.2f}", "-i", str(vp),
            "-filter_complex",
            (
                "[0:v]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,setsar=1[v0];"
                "[1:v]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,setsar=1[v1];"
                "[2:v]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,setsar=1[v2];"
                "[v0][v1][v2]hstack=inputs=3[out]"
            ),
            "-map", "[out]",
            "-frames:v", "1",
            "-q:v", "6",
            str(tmp_jpg),
        ]
        p = subprocess.run(cmd, capture_output=True, timeout=18)
        if p.returncode == 0 and tmp_jpg.exists() and tmp_jpg.stat().st_size > 200:
            return base64.b64encode(tmp_jpg.read_bytes()).decode("ascii")
    except Exception:
        return ""
    finally:
        try:
            tmp_jpg.unlink(missing_ok=True)
        except OSError:
            pass
    return ""


def prune_storage_hygiene(
    *,
    force: bool = False,
    target_free_gb: float = 15.0,
    discard_age_hours: float = 48.0,
    archive_age_days: float = 7.0,
    download_age_days: float = 7.0,
    thumb_age_hours: float = 48.0,
    sched_file: Path | None = None,
) -> dict[str, Any]:
    """Prune stale discarded takes, archives, thumbs, and unscheduled Flow downloads while preserving ready_to_post/ and assets/."""
    probe_dir = ROOTATION_DIR if ROOTATION_DIR.exists() else DATA_DIR
    if not probe_dir.exists():
        probe_dir.mkdir(parents=True, exist_ok=True)
    free_gb_before = round(shutil.disk_usage(probe_dir).free / (1024 ** 3), 2)
    if not force and free_gb_before >= target_free_gb:
        return {
            "ok": True,
            "skipped": True,
            "deleted_count": 0,
            "freed_mb": 0.0,
            "free_gb_before": free_gb_before,
            "free_gb_after": free_gb_before,
            "reason": f"Storage healthy ({free_gb_before:.1f} GB >= {target_free_gb:.0f} GB)",
        }

    protected_names: set[str] = set()
    try:
        import block7_publisher
        for item in block7_publisher.load_schedule(sched_file):
            if not isinstance(item, dict):
                continue
            if item.get("status") in ("scheduled", "publishing"):
                fn = str(item.get("filename") or "").strip()
                if fn:
                    protected_names.add(Path(fn).name)
    except Exception:
        pass

    ready_names: set[str] = set()
    if READY_DIR.exists():
        for p in READY_DIR.iterdir():
            if p.is_file():
                ready_names.add(p.name)

    protected_roots: list[Path] = []
    for d in (READY_DIR, ASSETS_DIR):
        if d.exists():
            try:
                protected_roots.append(d.resolve())
            except OSError:
                pass

    def _in_protected_root(path: Path) -> bool:
        try:
            rp = path.resolve()
        except OSError:
            return True
        return any(rp == root or root in rp.parents for root in protected_roots)

    now = time.time()
    deleted_files: list[str] = []
    deleted_count = 0
    freed_bytes = 0

    def _prune_file(path: Path, max_age_sec: float, *, check_ready: bool = False) -> None:
        nonlocal deleted_count, freed_bytes
        if not path.is_file() or _is_hidden_or_appledouble(path.name):
            return
        if _in_protected_root(path):
            return
        if path.name in protected_names:
            return
        if check_ready and path.name in ready_names:
            return
        try:
            st = path.stat()
        except OSError:
            return
        if (now - st.st_mtime) <= max_age_sec:
            return
        try:
            sz = st.st_size
            path.unlink()
            deleted_count += 1
            freed_bytes += sz
            if len(deleted_files) < 20:
                deleted_files.append(path.name)
        except OSError:
            pass

    if DISCARDED_TAKES_DIR.exists():
        for p in DISCARDED_TAKES_DIR.rglob("*"):
            _prune_file(p, discard_age_hours * 3600.0)

    if ARCHIVE_DIR.exists():
        for p in ARCHIVE_DIR.rglob("*"):
            _prune_file(p, archive_age_days * 86400.0)

    for tdir in (THUMB_DIR, DATA_DIR / "video_audit_thumbs"):
        if tdir.exists():
            for p in tdir.rglob("*"):
                _prune_file(p, thumb_age_hours * 3600.0)

    if DOWNLOADS_DIR.exists():
        for p in DOWNLOADS_DIR.glob("*.mp4"):
            _prune_file(p, download_age_days * 86400.0, check_ready=True)

    free_gb_after = round(shutil.disk_usage(probe_dir).free / (1024 ** 3), 2)
    invalidate_block6_cache()
    return {
        "ok": True,
        "skipped": False,
        "deleted_count": deleted_count,
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        "free_gb_before": free_gb_before,
        "free_gb_after": free_gb_after,
        "deleted_files": deleted_files[:20],
    }


def score_video_candidate_qa(
    video_path: Path,
    *,
    page_key: str = "",
    hook_text: str = "",
    use_ai: bool = True,
    strict_vision: bool = False,
) -> dict[str, Any]:
    """
    Score a candidate Flow/Factory MP4 on 0..100 for Best-of-N Tournament selection:
      - Technical + Keyframe Vision score (0..55): 9:16 vertical, duration >= 5.0s, audio stream,
        size > 400KB, and up to 3 ffmpeg keyframes checked via Pillow ImageStat for blank/black/frozen frames.
      - Compliance & $0 Pocket AI gate (0..45): zero medical/DM violations + optional :19830 critique
        (8s timeout, graceful 35/45 fallback when offline or in unit tests).
    """
    vp = Path(video_path)
    info = probe_media(vp)
    reasons: list[str] = []

    w = int(info.get("width") or 0)
    h = int(info.get("height") or 0)
    dur = float(info.get("duration_sec") or 0.0)
    has_audio = bool(info.get("has_audio"))
    is_9_16 = bool(info.get("is_9_16")) or (w > 0 and h > w and abs((w / max(1, h)) - (9 / 16)) < 0.08)
    try:
        size_bytes = vp.stat().st_size if vp.exists() else 0
    except OSError:
        size_bytes = 0
    if size_bytes == 0 and float(info.get("size_mb") or 0.0) > 0:
        size_bytes = int(float(info["size_mb"]) * 1024 * 1024)
    size_ok = size_bytes > 400 * 1024

    struct_score = 0
    if is_9_16:
        struct_score += 12 if (w >= 720 and h >= 1280) else 10
    else:
        reasons.append(f"Not 9:16 vertical ({w}x{h})")

    if 7.0 <= dur <= 45.0:
        struct_score += 12
    elif 5.0 <= dur < 7.0:
        struct_score += 9
        reasons.append(f"Short duration ({dur:.1f}s)")
    else:
        reasons.append(f"Duration invalid ({dur:.1f}s < 5.0s)" if dur < 5.0 else f"Duration too long ({dur:.1f}s)")

    if has_audio:
        struct_score += 6
    else:
        reasons.append("Missing audio stream")

    if size_ok:
        struct_score += 5
    else:
        reasons.append(f"File size <= 400KB ({round(size_bytes / 1024, 1)} KB)")

    # Keyframe luminance / contrast / non-frozen variance (0..20)
    visual_score = 0
    extracted_frames = 0
    blank_or_frozen = False
    frame_metrics: list[dict[str, float]] = []
    if vp.exists() and dur > 0 and FFMPEG and Path(FFMPEG).exists():
        try:
            with tempfile.TemporaryDirectory(prefix="b6_qa_") as td:
                stamps = [
                    min(0.8, max(0.1, dur * 0.2)),
                    round(dur * 0.5, 2),
                    round(max(1.0, dur - 1.0), 2),
                ]
                # Keep timestamps strictly inside video duration and deduplicated
                clean_stamps: list[float] = []
                for ts_sec in stamps:
                    clamped = round(max(0.05, min(max(0.05, dur - 0.1), ts_sec)), 2)
                    if not clean_stamps or abs(clamped - clean_stamps[-1]) >= 0.25:
                        clean_stamps.append(clamped)

                grays: list[Any] = []
                variances: list[float] = []
                bad_frames = 0
                for idx, ts_sec in enumerate(clean_stamps[:3]):
                    jpg = Path(td) / f"kf_{idx}.jpg"
                    p_kf = subprocess.run(
                        [FFMPEG, "-y", "-ss", f"{ts_sec:.2f}", "-i", str(vp), "-vframes", "1", "-q:v", "4", str(jpg)],
                        capture_output=True, timeout=10,
                    )
                    if p_kf.returncode == 0 and jpg.exists() and jpg.stat().st_size > 400:
                        extracted_frames += 1
                        try:
                            from PIL import Image, ImageChops, ImageStat
                            with Image.open(jpg) as im:
                                gray = im.convert("L")
                                st = ImageStat.Stat(gray)
                                mean_luma = round(float(st.mean[0]), 2)
                                std_luma = round(float(st.stddev[0]), 2)
                                frame_metrics.append({"t": ts_sec, "mean": mean_luma, "std": std_luma})
                                if mean_luma < 12.0 or mean_luma > 248.0 or std_luma < 10.0:
                                    bad_frames += 1
                                variances.append(std_luma)
                                grays.append(gray.resize((90, 160)))
                        except Exception:
                            variances.append(30.0)

                frozen = False
                if len(grays) >= 2:
                    diffs: list[float] = []
                    try:
                        from PIL import ImageStat
                        for i in range(len(grays) - 1):
                            d_stat = ImageStat.Stat(ImageChops.difference(grays[i], grays[i + 1]))
                            diffs.append(float(d_stat.mean[0]))
                        if diffs and max(diffs) < 1.5:
                            frozen = True
                    except Exception:
                        pass

                if extracted_frames > 0:
                    if bad_frames >= extracted_frames or frozen:
                        blank_or_frozen = True
                        visual_score = 3
                        reasons.append("Frozen keyframes detected" if frozen else "Blank/black keyframes detected")
                    else:
                        avg_std = sum(variances) / max(1, len(variances))
                        visual_score = min(20, max(10, int(round(min(avg_std, 60.0) / 3.0))))
        except Exception:
            pass

    if extracted_frames == 0:
        # Fallback when ffmpeg/Pillow is unavailable (e.g. unit tests)
        visual_score = 14 if (info.get("ok") and size_ok) else (8 if info.get("ok") else 0)

    technical_score = max(0, min(55, struct_score + visual_score))
    tech_ok = bool(info.get("ok") and is_9_16 and dur >= 5.0 and has_audio and size_ok and not blank_or_frozen)

    # Compliance & $0 Multimodal Pocket AI Vision QA gate (0..45, graceful heuristic fallback 35/45)
    ai_score = 0
    ai_used = False
    b64_strip = ""
    bottle_ok: bool | None = None
    face_ok: bool | None = None
    hook_clean = (hook_text or "").strip()
    med_hit = bool(FORBIDDEN_MEDICAL_RE.search(hook_clean)) if hook_clean else False
    dm_hit = bool(FORBIDDEN_DM_CTA_RE.search(hook_clean)) if hook_clean else False
    if med_hit:
        reasons.append("Blocked medical claim in hook")
    elif dm_hit:
        reasons.append("Blocked DM CTA in hook")
    else:
        ai_score = 35 if tech_ok else 22
        if use_ai and os.environ.get("NODE_CONTROL_DISABLE_POCKET_AI", "") != "1":
            try:
                import urllib.request
                ai_url = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
                b64_strip = _build_qa_contact_sheet_b64(vp, dur)
                prompt = (
                    f"Inspect the attached 3-frame horizontal strip from a 9:16 Rootation Berberine Gummies Reel "
                    f"({page_key or 'sofia'}, {w}x{h}, {dur:.1f}s, hook='{hook_clean[:120]}').\n"
                    "Evaluate strictly for:\n"
                    "1) Real burgundy/dark-red Rootation Berberine Gummies bottle (NOT a generic white/blue/hallucinated bottle).\n"
                    "2) Natural realistic human face & hands (no AI distortion).\n"
                    "3) Strong scroll-stop framing & visual clarity.\n"
                    "Reply with EXACTLY 4 lines:\n"
                    "SCORE: <0-45>\n"
                    "BOTTLE_OK: YES|NO\n"
                    "FACE_OK: YES|NO\n"
                    "REASON: <one concise line>"
                )
                payload: dict[str, Any] = {
                    "prompt": prompt,
                    "max_tokens": 180,
                }
                if b64_strip:
                    payload["images"] = [{"mime_type": "image/jpeg", "data": b64_strip, "filename": "qa_strip.jpg"}]
                req = urllib.request.Request(
                    f"{ai_url}/generate",
                    data=json.dumps(payload).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=18.0) as resp:
                    adata = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(adata, dict) and adata.get("ok"):
                    ai_used = True
                    txt = str(adata.get("text") or "")
                    m_sc = re.search(r"SCORE\s*:\s*(\d{1,2})", txt, re.I)
                    if m_sc:
                        ai_score = max(0, min(45, int(m_sc.group(1))))
                    m_bt = re.search(r"BOTTLE_OK\s*:\s*(YES|NO)", txt, re.I)
                    if m_bt:
                        bottle_ok = m_bt.group(1).upper() == "YES"
                    m_fc = re.search(r"FACE_OK\s*:\s*(YES|NO)", txt, re.I)
                    if m_fc:
                        face_ok = m_fc.group(1).upper() == "YES"
                    m_rs = re.search(r"REASON\s*:\s*(.+)", txt, re.I)
                    if m_rs:
                        reasons.append(m_rs.group(1).strip()[:120])
            except Exception:
                pass

    total_score = max(0, min(100, technical_score + ai_score))
    vision_rejected = False
    if bottle_ok is False:
        vision_rejected = True
        total_score = min(total_score, 50)
        reasons.insert(0, "Vision QA rejected: hallucinated/wrong bottle")
    if face_ok is False:
        vision_rejected = True
        total_score = min(total_score, 50)
        reasons.insert(0, "Vision QA rejected: distorted face")

    vision_multimodal = bool(b64_strip and ai_used)
    if strict_vision and not vision_multimodal:
        vision_rejected = True
        total_score = min(total_score, 55)
        reasons.insert(0, "Strict Vision QA failed closed: Pocket AI Vision did not verify keyframes")

    passed = bool(total_score >= 60 and tech_ok and not med_hit and not dm_hit and not vision_rejected)
    if passed and not reasons:
        reasons.append(f"QA PASS ({total_score}/100)")
    return {
        "ok": bool(info.get("ok")),
        "file": vp.name,
        "score": total_score,
        "passed": passed,
        "vision_multimodal": vision_multimodal,
        "bottle_ok": bottle_ok,
        "face_ok": face_ok,
        "reasons": reasons,
        "technical": {
            "score": technical_score,
            "struct_score": struct_score,
            "visual_score": visual_score,
            "ai_score": ai_score,
            "tech_ok": tech_ok,
            "technical_ok": tech_ok,
            "is_9_16": is_9_16,
            "width": w,
            "height": h,
            "duration_sec": dur,
            "has_audio": has_audio,
            "size_bytes": size_bytes,
            "size_ok": size_ok,
            "blank_or_frozen": blank_or_frozen,
            "keyframes_checked": extracted_frames,
            "keyframes": frame_metrics,
        },
    }


def run_post_composite_qa(
    video_path: Path,
    *,
    info: dict[str, Any] | None = None,
    lufs: float | None = None,
) -> dict[str, Any]:
    """Phase 3 Post-Composite QA: verify finished 9:16 MP4 for blank/frozen frames & safe-zone occlusion margins."""
    probe = dict(info) if isinstance(info, dict) and info else probe_media(video_path)
    sentinel = evaluate_reel_qa(probe, lufs=lufs)
    dur = float(probe.get("duration_sec") or 0.0)
    safe_zone_ok = True
    blank_or_frozen = False
    issues: list[str] = []
    frames_checked = 0

    if video_path.is_file() and FFMPEG and Path(FFMPEG).exists():
        try:
            with tempfile.TemporaryDirectory(prefix="post_qa_") as td:
                stamps = [round(max(0.1, dur * frac), 2) for frac in (0.15, 0.50, 0.85)] if dur > 0 else [0.5, 2.0, 3.5]
                grays: list[Any] = []
                bad_frames = 0
                for idx, ts_mark in enumerate(stamps):
                    jpg = Path(td) / f"pc_{idx}.jpg"
                    r = subprocess.run(
                        [FFMPEG, "-y", "-ss", str(ts_mark), "-i", str(video_path), "-vframes", "1", "-q:v", "5", str(jpg)],
                        capture_output=True,
                        timeout=10,
                    )
                    if r.returncode == 0 and jpg.is_file() and jpg.stat().st_size > 400:
                        frames_checked += 1
                        try:
                            from PIL import Image, ImageChops, ImageStat  # type: ignore

                            with Image.open(jpg) as im:
                                gray = im.convert("L")
                                st = ImageStat.Stat(gray)
                                mean_l = float(st.mean[0])
                                std_l = float(st.stddev[0])
                                if mean_l < 10.0 or mean_l > 248.0 or std_l < 8.0:
                                    bad_frames += 1
                                w, h = gray.size
                                center_band = gray.crop((0, int(h * 0.15), w, int(h * 0.76)))
                                c_std = float(ImageStat.Stat(center_band).stddev[0])
                                if c_std < 8.0:
                                    safe_zone_ok = False
                                grays.append(gray.resize((90, 160)))
                        except Exception:
                            pass
                if frames_checked > 0 and bad_frames >= frames_checked:
                    blank_or_frozen = True
                    issues.append("Blank/black post-composite frames detected")
                if len(grays) >= 2:
                    try:
                        from PIL import ImageChops, ImageStat  # type: ignore

                        diffs = [float(ImageStat.Stat(ImageChops.difference(grays[i], grays[i + 1])).mean[0]) for i in range(len(grays) - 1)]
                        if diffs and max(diffs) < 1.2:
                            blank_or_frozen = True
                            issues.append("Frozen post-composite frames detected")
                    except Exception:
                        pass
                if not safe_zone_ok:
                    issues.append("Safe-zone visual contrast too low (possible caption/HUD occlusion)")
        except Exception:
            pass

    if not sentinel.get("passed"):
        for c in sentinel.get("checks") or []:
            if not c.get("ok"):
                issues.append(f"{c['name']}: {c['detail']}")

    passed = bool(sentinel.get("passed") and safe_zone_ok and not blank_or_frozen)
    return {
        "ok": True,
        "passed": passed,
        "sentinel_passed": bool(sentinel.get("passed")),
        "safe_zone_ok": safe_zone_ok,
        "blank_or_frozen": blank_or_frozen,
        "frames_checked": frames_checked,
        "lufs": lufs,
        "issues": issues,
    }


def inspect_ready_reel(filename: str) -> dict[str, Any]:
    path = resolve_safe_media_path(filename, "ready")
    if not path:
        return {"ok": False, "error": "Reel file not found in ready_to_post/"}
    info = probe_media(path)
    lufs = measure_integrated_lufs(path)
    qa = evaluate_reel_qa(info, lufs=lufs)
    thumb = ensure_thumbnail(path)
    return {
        "ok": True,
        "file": path.name,
        "info": info,
        "lufs": lufs,
        "qa": qa,
        "has_thumb": bool(thumb),
    }


def _render_caption_pngs(beats: list[dict[str, Any]], workdir: Path) -> list[dict[str, Any]]:
    """Render 1080x1920 transparent caption PNGs using ~/rootation/scripts/render_captions_py.py."""
    items: list[dict[str, Any]] = []
    for idx, b in enumerate(beats):
        out_png = workdir / f"cap_{idx:02d}.png"
        items.append({
            "text": str(b.get("text") or "").strip(),
            "highlight": str(b.get("highlight") or "").strip() or None,
            "out_png": str(out_png),
            "start": float(b.get("start") or 0.0),
            "end": float(b.get("end") or 0.0),
        })
    items_json = workdir / "captions.json"
    items_json.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    if CAP_PY.exists():
        p = subprocess.run([sys.executable, str(CAP_PY), str(items_json)], capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise RuntimeError(f"Caption renderer failed: {(p.stderr or p.stdout)[-300:]}")
    else:
        raise RuntimeError(f"Missing caption renderer script: {CAP_PY}")

    for it in items:
        if not Path(it["out_png"]).exists():
            raise RuntimeError(f"Caption PNG not created: {it['out_png']}")
    return items


def _resolve_source_path(raw_path: str) -> Path | None:
    if not raw_path:
        return None
    p = Path(raw_path).resolve()
    if _is_hidden_or_appledouble(p.name):
        return None
    allowed_roots = [d.resolve() for d in (GENERATED_DIR, READY_DIR, ASSETS_DIR, DOWNLOADS_DIR) if d.exists()]
    for root in allowed_roots:
        try:
            p.relative_to(root)
            if p.exists() and p.is_file():
                return p
        except ValueError:
            continue
    return None


def broll_ambient_audio_source() -> str:
    """Return subtle -38 dB pink-noise room-tone lavfi source for silent B-roll segments."""
    return "anoisesrc=color=pink:amplitude=0.012:sample_rate=48000,aformat=channel_layouts=stereo"


def list_archived_reels(limit: int = 15) -> list[str]:
    """Return up to `limit` archived MP4 filenames from ARCHIVE_DIR sorted newest first."""
    if not ARCHIVE_DIR.exists():
        return []
    files = [
        p for p in ARCHIVE_DIR.iterdir()
        if p.is_file() and p.suffix.lower() == ".mp4" and not _is_hidden_or_appledouble(p.name)
    ]
    files.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    return [p.name for p in files[: max(1, int(limit or 15))]]


def start_build_reel_job(
    *,
    hook_path: str,
    broll_path: str = "",
    broll_sec: float = 3.5,
    captions: list[dict[str, Any]] | None = None,
    script_text: str = "",
    output_name: str = "",
    page_key: str = "",
    normalize_audio: bool = True,
    broadcast_mode: bool = True,
    comment_author: str = "",
    comment_question: str = "",
    callout_badge: str = "",
    enable_karaoke: bool = True,
    enable_face_safe: bool = True,
    enable_dynamic_zoom: bool = True,
    enable_antidup: bool = True,
    on_event: Any = None,
) -> dict[str, Any]:
    """Validate inputs fail-closed and launch background 9:16 FFmpeg + Captions assembly on the phone."""
    tc = check_toolchain()
    if not tc["ready"]:
        return {"ok": False, "error": "On-phone video toolchain incomplete (requires ffmpeg, ffprobe, Pillow, font)"}

    hook_p = _resolve_source_path(hook_path)
    if not hook_p:
        return {"ok": False, "error": "Invalid or missing hook clip path"}
    broll_p = _resolve_source_path(broll_path) if broll_path else None

    hook_info = probe_media(hook_p)
    if not hook_info.get("ok"):
        return {"ok": False, "error": f"Could not probe hook clip: {hook_p.name}"}

    beats = list(captions or [])
    if not beats and script_text.strip():
        beats = build_caption_beats_from_script(script_text, total_duration=hook_info["duration_sec"])

    if beats:
        lint_ok, errs, _ = lint_caption_beats(beats)
        if not lint_ok:
            return {"ok": False, "error": "Sentinel Caption Linter blocked: " + "; ".join(errs)}

    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or "sofia").strip().lower()) or "sofia"
    default_stem = f"{pk.upper()}_Reel_{time.strftime('%m%d_%H%M')}"
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", (output_name or default_stem).strip()).strip("_")[:60]
    if not stem:
        stem = default_stem
    out_filename = f"{stem}.mp4"

    c_author = str(comment_author or "").strip()
    c_question = str(comment_question or "").strip()
    comment_bubble = (
        {"author": c_author or "Seguidora", "question": c_question}
        if (c_author or c_question)
        else None
    )
    c_badge = str(callout_badge or "").strip()
    _load_studio_modules()
    comp_fn = (
        getattr(broadcast_compositor, "compose_broadcast_reel", None)
        if (broadcast_mode and broadcast_compositor is not None)
        else None
    )
    use_broadcast = bool(broadcast_mode and callable(comp_fn))

    with _JOB_LOCK:
        if _BUILD_JOB["running"]:
            return {"ok": False, "error": f"Another Reel build is already running ({_BUILD_JOB['output_name']})"}
        _BUILD_JOB.update({
            "running": True,
            "state": "running",
            "stage": "Starting Broadcast Studio 9:16 render..." if use_broadcast else "Starting 9:16 Video Factory on S20 FE...",
            "output_name": out_filename,
            "output_file": "",
            "started_at": time.time(),
            "finished_at": 0.0,
            "duration_sec": 0.0,
            "size_mb": 0.0,
            "qa": None,
            "error": "",
            "broadcast_mode": use_broadcast,
            "face_safe_y": None,
            "karaoke_frames": 0,
            "antidup_seed": "",
            "comment_bubble": comment_bubble,
        })
    invalidate_block6_cache()

    def worker() -> None:
        def log(lvl: str, msg: str) -> None:
            if callable(on_event):
                try:
                    on_event(lvl, msg)
                except Exception:
                    pass

        try:
            READY_DIR.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="b6_factory_") as td:
                wd = Path(td)
                out_tmp = wd / out_filename
                face_safe_y: Any = None
                karaoke_frames = 0
                antidup_seed = ""
                cb_meta = comment_bubble

                if use_broadcast and callable(comp_fn):
                    _BUILD_JOB["stage"] = "Compositing Broadcast Studio 9:16 Reel..."

                    def _progress_cb(*args: Any, **kwargs: Any) -> None:
                        msg = str(kwargs.get("stage") or (args[0] if args else "") or "").strip()
                        if msg:
                            _BUILD_JOB["stage"] = msg[:160]

                    comp_res = comp_fn(
                        hook_path=str(hook_p),
                        output_path=str(out_tmp),
                        script_text=script_text,
                        captions=beats if beats else None,
                        broll_path=str(broll_p) if broll_p else None,
                        broll_sec=max(2.0, min(6.0, float(broll_sec or 3.5))),
                        page_key=pk,
                        comment_bubble=comment_bubble,
                        callout_badge=c_badge,
                        enable_karaoke=bool(enable_karaoke),
                        enable_face_safe=bool(enable_face_safe),
                        enable_dynamic_zoom=bool(enable_dynamic_zoom),
                        enable_antidup=bool(enable_antidup),
                        normalize_audio=bool(normalize_audio),
                        enable_broll_cta=True,
                        progress_cb=_progress_cb,
                    )
                    if isinstance(comp_res, dict):
                        if comp_res.get("ok") is False:
                            raise RuntimeError(str(comp_res.get("error") or "Broadcast compositor failed"))
                        alt_out = comp_res.get("output_path")
                        if not out_tmp.exists() and alt_out and Path(str(alt_out)).exists():
                            shutil.copy2(str(alt_out), out_tmp)
                        face_safe_y = comp_res.get("face_safe_y")
                        karaoke_frames = int(comp_res.get("karaoke_frames") or 0)
                        antidup_seed = str(comp_res.get("antidup_seed") or "")
                        if "comment_bubble" in comp_res:
                            cb_meta = comp_res.get("comment_bubble")
                    if not out_tmp.exists():
                        raise RuntimeError("Broadcast compositor did not produce output MP4")
                else:
                    rendered_caps: list[dict[str, Any]] = []
                    if beats:
                        _BUILD_JOB["stage"] = f"Rendering {len(beats)} 1080x1920 Cyan caption PNGs..."
                        rendered_caps = _render_caption_pngs(beats, wd)

                    # Step 1: Normalize Hook (and optional 4K jar B-roll) to clean 1080x1920 30fps base MP4
                    _BUILD_JOB["stage"] = "Encoding 1080x1920 9:16 base video..."
                    base_mp4 = wd / "base_1080x1920.mp4"
                    vf_scale = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1"

                    if broll_p:
                        b_sec = max(2.0, min(6.0, float(broll_sec or 3.5)))
                        h_norm = wd / "hook_norm.mp4"
                        b_norm = wd / "broll_norm.mp4"
                        # Encode Hook to 1080x1920 30fps with stereo 48kHz audio
                        h_cmd = [FFMPEG, "-y", "-i", str(hook_p)]
                        if not hook_info.get("has_audio"):
                            h_cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-shortest"]
                        h_cmd += ["-vf", vf_scale, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k", str(h_norm)]
                        p1 = subprocess.run(h_cmd, capture_output=True, text=True, timeout=180)
                        if p1.returncode != 0:
                            raise RuntimeError(f"Hook encode failed: {p1.stderr[-300:]}")

                        _BUILD_JOB["stage"] = f"Splicing {b_sec:.1f}s 4K physical jar B-roll ({broll_p.name})..."
                        cta_aud = (
                            broadcast_compositor.select_broll_cta_audio(page_key=pk, seed=out_filename)
                            if (broadcast_compositor is not None and hasattr(broadcast_compositor, "select_broll_cta_audio"))
                            else None
                        )
                        p2 = None
                        if cta_aud is not None and cta_aud.is_file():
                            p2 = subprocess.run(
                                [
                                    FFMPEG, "-y", "-t", f"{b_sec:.2f}", "-i", str(broll_p),
                                    "-i", str(cta_aud),
                                    "-map", "0:v:0", "-map", "1:a:0",
                                    "-vf", vf_scale,
                                    "-af", f"aresample=48000,aformat=channel_layouts=stereo,adelay=180|180,apad=whole_dur={b_sec:.2f},atrim=0:{b_sec:.2f}",
                                    "-t", f"{b_sec:.2f}",
                                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k", str(b_norm),
                                ],
                                capture_output=True, text=True, timeout=180,
                            )
                        def _broll_cmd(lavfi_src: str) -> list[str]:
                            return [
                                FFMPEG, "-y", "-t", f"{b_sec:.2f}", "-i", str(broll_p),
                                "-f", "lavfi", "-t", f"{b_sec:.2f}", "-i", lavfi_src,
                                "-map", "0:v:0", "-map", "1:a:0",
                                "-vf", vf_scale, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k", "-shortest", str(b_norm),
                            ]

                        if p2 is None or p2.returncode != 0:
                            p2 = subprocess.run(_broll_cmd(broll_ambient_audio_source()), capture_output=True, text=True, timeout=180)
                        if p2.returncode != 0:
                            p2 = subprocess.run(
                                _broll_cmd("anullsrc=channel_layout=stereo:sample_rate=48000"),
                                capture_output=True, text=True, timeout=180,
                            )
                        if p2.returncode != 0:
                            raise RuntimeError(f"B-roll encode failed: {p2.stderr[-300:]}")

                        concat_txt = wd / "concat.txt"
                        concat_txt.write_text(f"file '{h_norm}'\nfile '{b_norm}'\n", encoding="utf-8")
                        p3 = subprocess.run(
                            [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(base_mp4)],
                            capture_output=True, text=True, timeout=90,
                        )
                        if p3.returncode != 0:
                            raise RuntimeError(f"Concat failed: {p3.stderr[-300:]}")
                    else:
                        h_cmd = [FFMPEG, "-y", "-i", str(hook_p)]
                        if not hook_info.get("has_audio"):
                            h_cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-shortest"]
                        h_cmd += ["-vf", vf_scale, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k", str(base_mp4)]
                        p1 = subprocess.run(h_cmd, capture_output=True, text=True, timeout=180)
                        if p1.returncode != 0:
                            raise RuntimeError(f"Base encode failed: {p1.stderr[-300:]}")

                    # Step 2: Overlay timed 1080x1920 RGBA caption PNGs + EBU R128 -14 LUFS loudness normalization
                    _BUILD_JOB["stage"] = "Compositing captions + -14 LUFS audio mastering..."
                    cmd = [FFMPEG, "-y", "-i", str(base_mp4)]
                    for cap in rendered_caps:
                        cmd += ["-i", cap["out_png"]]

                    if rendered_caps:
                        fg_parts: list[str] = []
                        prev = "[0:v]"
                        for idx, cap in enumerate(rendered_caps, 1):
                            nxt = f"[v{idx}]" if idx < len(rendered_caps) else "[vout]"
                            fg_parts.append(f"{prev}[{idx}:v]overlay=0:0:enable='between(t,{cap['start']:.2f},{cap['end']:.2f})'{nxt}")
                            prev = nxt
                        cmd += ["-filter_complex", ";".join(fg_parts), "-map", "[vout]", "-map", "0:a?"]
                    else:
                        cmd += ["-map", "0:v", "-map", "0:a?"]

                    if normalize_audio:
                        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]

                    cmd += [
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                        "-movflags", "+faststart", str(out_tmp),
                    ]
                    pf = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
                    if pf.returncode != 0:
                        raise RuntimeError(f"Final Reel composite failed: {pf.stderr[-350:]}")

                # Step 3: Promote into ready_to_post/ and run Sentinel QA
                _BUILD_JOB["stage"] = "Running Sentinel QA audit & generating thumbnail..."
                final_path = READY_DIR / out_filename
                shutil.copy2(out_tmp, final_path)
                final_info = probe_media(final_path)
                lufs = measure_integrated_lufs(final_path)
                qa = evaluate_reel_qa(final_info, lufs=lufs)
                post_qa = run_post_composite_qa(final_path, info=final_info, lufs=lufs)
                ensure_thumbnail(final_path)

                _BUILD_JOB.update({
                    "running": False,
                    "state": "done",
                    "stage": f"Built {out_filename} ({final_info['width']}x{final_info['height']} · {final_info['duration_sec']}s · {final_info['size_mb']} MB · {lufs if lufs is not None else '?'} LUFS)",
                    "output_file": out_filename,
                    "finished_at": time.time(),
                    "duration_sec": final_info["duration_sec"],
                    "size_mb": final_info["size_mb"],
                    "qa": qa,
                    "post_composite_qa": post_qa,
                    "error": "",
                    "face_safe_y": face_safe_y,
                    "karaoke_frames": karaoke_frames,
                    "antidup_seed": antidup_seed,
                    "comment_bubble": cb_meta,
                })
                log("ok", f"Block 6 built 9:16 Reel {out_filename} ({final_info['duration_sec']}s, {final_info['size_mb']} MB, {qa['label']})")
                invalidate_block6_cache()
        except Exception as e:
            _BUILD_JOB.update({
                "running": False,
                "state": "error",
                "stage": "Build failed",
                "finished_at": time.time(),
                "error": str(e)[:260],
            })
            invalidate_block6_cache()
            log("fault", f"Block 6 build failed: {str(e)[:160]}")

    t = threading.Thread(target=worker, daemon=True, name="block6-video-factory")
    t.start()
    return {"ok": True, "started": True, "output_name": out_filename, "job": dict(_BUILD_JOB)}


def build_block6_humanized(tc: dict[str, Any], sources: dict[str, Any], reels: list[dict[str, Any]], job: dict[str, Any]) -> dict[str, Any]:
    hooks_cnt = len(sources.get("hooks") or [])
    broll_cnt = len(sources.get("broll") or [])
    reels_cnt = len(reels)
    pass_cnt = sum(1 for r in reels if (r.get("qa") or {}).get("passed"))

    c_tool = {
        "chip": "FFmpeg 9.1 + PIL" if tc["ready"] else "Missing tool",
        "level": "ok" if tc["ready"] else "fault",
        "headline": "On-phone 9:16 FFmpeg + Cyan Captions engine is ready." if tc["ready"] else "Missing FFmpeg or Pillow on phone.",
        "detail": f"Pillow {tc.get('pillow_version') or 'n/a'} · render_captions_py={'OK' if tc['caption_script'] else 'MISSING'} · -14 LUFS mastering.",
    }
    c_queue = {
        "chip": f"{reels_cnt} ready",
        "level": "ok" if reels_cnt > 0 else "warn",
        "headline": f"{reels_cnt} finished 9:16 Reels waiting in ready_to_post/ ({pass_cnt} Sentinel PASS).",
        "detail": "Tap any Reel in Full Control to preview inline, audit LUFS, or send to Block 7.",
    }
    c_src = {
        "chip": f"{hooks_cnt} hooks · {broll_cnt} B-roll",
        "level": "ok" if hooks_cnt > 0 else "warn",
        "headline": f"{hooks_cnt} Hook clips (Flow + generated) & {broll_cnt} real 4K jar B-roll clips on phone.",
        "detail": "Combine any 8s Flow hook with 3.5s real physical Rootation bottle footage in 1 tap.",
    }
    if job.get("running"):
        c_job = {"chip": "Rendering...", "level": "warn", "headline": f"Building {job.get('output_name')} on S20 FE...", "detail": job.get("stage") or "FFmpeg working"}
    elif job.get("state") == "done":
        c_job = {"chip": "Last PASS", "level": "ok", "headline": f"Built {job.get('output_file')} ({job.get('duration_sec')}s · {job.get('size_mb')} MB).", "detail": job.get("stage") or "Ready to publish"}
    else:
        c_job = {"chip": "Idle", "level": "ok", "headline": "Zero-credit on-phone assembly ready whenever you pick a clip.", "detail": "Safe-zone captions at y=700, 0% Mac required."}

    if job.get("running"):
        level, badge = "warn", "Rendering 9:16 Reel..."
        verdict = f"Assembling {job.get('output_name')} directly on your Galaxy S20 FE."
        explain = job.get("stage") or "Running FFmpeg + Cyan captions + -14 LUFS mastering."
    elif not tc["ready"]:
        level, badge = "fault", "Toolchain missing"
        verdict = "On-phone video toolchain needs FFmpeg/Pillow."
        explain = "Install ffmpeg and python-pillow in Termux to assemble Reels locally."
    else:
        level, badge = "ok", f"{reels_cnt} Reels Ready"
        verdict = f"Video Factory ready — {reels_cnt} finished Reels queued + {hooks_cnt} Hooks & {broll_cnt} 4K Jar B-roll clips."
        explain = "Assemble 1080x1920 Spanish Reels with Cyan safe-zone captions & -14 LUFS audio directly on the phone."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"toolchain": c_tool, "queue": c_queue, "sources": c_src, "job": c_job},
        "footer": f"Queue: {reels_cnt} MP4s · Hooks: {hooks_cnt} · 4K Jar B-roll: {broll_cnt} · 100% On-Phone FFmpeg",
    }


def collect_block6_status() -> dict[str, Any]:
    job = dict(_BUILD_JOB)
    if not job.get("running"):
        now_m = time.monotonic()
        with _B6_CACHE_LOCK:
            cached = _B6_CACHE.get("data")
            if cached is not None and (now_m - float(_B6_CACHE.get("ts") or 0.0)) < B6_CACHE_TTL_SEC:
                return dict(cached)
    else:
        invalidate_block6_cache()

    _load_studio_modules()
    tc = check_toolchain()
    sources = list_source_clips()
    reels = list_ready_reels()
    job = dict(_BUILD_JOB)
    ready_by_page: dict[str, int] = {"sofia": 0, "carlos": 0, "lupita": 0}
    unscheduled_ready_count = 0
    for r in reels:
        if str(r.get("status_badge") or "").upper() == "READY":
            unscheduled_ready_count += 1
            rpk = str(r.get("page_key") or "sofia").strip().lower()
            ready_by_page[rpk] = ready_by_page.get(rpk, 0) + 1
    cloner_job = None
    get_cloner_fn = getattr(lipsync_cloner, "get_cloner_job", None) if lipsync_cloner is not None else None
    if callable(get_cloner_fn):
        try:
            cloner_job = get_cloner_fn()
        except Exception:
            cloner_job = None
    res = {
        "ok": True,
        "block": 6,
        "timestamp": time.time(),
        "toolchain": tc,
        "sources": sources,
        "reels": reels,
        "unscheduled_ready_count": unscheduled_ready_count,
        "ready_by_page": ready_by_page,
        "archived_reels": list_archived_reels(15),
        "build_job": job,
        "broadcast_ready": bool(
            broadcast_compositor is not None
            and callable(getattr(broadcast_compositor, "compose_broadcast_reel", None))
        ),
        "cloner_job": cloner_job,
        "humanized": build_block6_humanized(tc, sources, reels, job),
    }
    if not job.get("running"):
        with _B6_CACHE_LOCK:
            _B6_CACHE["ts"] = time.monotonic()
            _B6_CACHE["data"] = res
    return dict(res)
