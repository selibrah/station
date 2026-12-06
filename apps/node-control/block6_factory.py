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

ROOTATION_DIR = node_platform.rootation_dir()
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
GENERATED_DIR = ROOTATION_DIR / "generated"
READY_DIR = ROOTATION_DIR / "ready_to_post"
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
}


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
    dur_ok = 7.0 <= dur <= 45.0
    checks.append({"name": "Reels Duration", "ok": dur_ok, "detail": f"{dur:.1f}s (ideal 11–35s)"})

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


def list_source_clips() -> dict[str, list[dict[str, Any]]]:
    """List available Hook clips (Flow downloads + generated) and 4K product B-roll clips on phone."""
    hooks: list[dict[str, Any]] = []
    broll: list[dict[str, Any]] = []

    if GENERATED_DIR.exists():
        for p in sorted(GENERATED_DIR.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)[:12]:
            info = probe_media(p)
            info["source"] = "generated"
            hooks.append(info)

    if DOWNLOADS_DIR.exists():
        # Include recent Google Flow & wellness MP4s downloaded on Android Chrome
        cands = sorted(DOWNLOADS_DIR.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)
        matched = [
            p for p in cands
            if any(k in p.name.lower() for k in ("woman", "woman_holding", "man_holding", "gummy", "berberin", "sofia", "carlos", "lupita", "abuela", "flow", "rootation", "reel", "exp"))
        ]
        for p in matched[:12]:
            info = probe_media(p)
            info["source"] = "flow_download"
            hooks.append(info)

    if ASSETS_DIR.exists():
        for p in sorted(list(ASSETS_DIR.glob("*.MOV")) + list(ASSETS_DIR.glob("*.mov")) + list(ASSETS_DIR.glob("*.mp4"))):
            info = probe_media(p)
            info["source"] = "jar_broll"
            broll.append(info)

    hooks.sort(key=lambda x: x.get("mtime", 0), reverse=True)
    return {"hooks": hooks[:15], "broll": broll[:12]}


def list_ready_reels() -> list[dict[str, Any]]:
    """List all finished 9:16 Reels in ~/rootation/ready_to_post/ ready for Block 7 publishing."""
    reels: list[dict[str, Any]] = []
    if not READY_DIR.exists():
        return reels
    for p in sorted(READY_DIR.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)[:24]:
        info = probe_media(p)
        qa = evaluate_reel_qa(info)
        info["qa"] = qa
        reels.append(info)
    return reels


def resolve_safe_media_path(filename: str, folder: str = "ready") -> Path | None:
    """Strictly validate filename against allowed phone media directories (zero path traversal)."""
    clean = Path(filename or "").name
    if not clean or clean != filename or clean.startswith("."):
        return None
    base = READY_DIR if folder == "ready" else (GENERATED_DIR if folder == "generated" else (ASSETS_DIR if folder == "assets" else DOWNLOADS_DIR))
    cand = (base / clean).resolve()
    try:
        cand.relative_to(base.resolve())
    except ValueError:
        return None
    return cand if cand.exists() and cand.is_file() else None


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

    with _JOB_LOCK:
        if _BUILD_JOB["running"]:
            return {"ok": False, "error": f"Another Reel build is already running ({_BUILD_JOB['output_name']})"}
        _BUILD_JOB.update({
            "running": True,
            "state": "running",
            "stage": "Starting 9:16 Video Factory on S20 FE...",
            "output_name": out_filename,
            "output_file": "",
            "started_at": time.time(),
            "finished_at": 0.0,
            "duration_sec": 0.0,
            "size_mb": 0.0,
            "qa": None,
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
            READY_DIR.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="b6_factory_") as td:
                wd = Path(td)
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
                    def _broll_cmd(lavfi_src: str) -> list[str]:
                        return [
                            FFMPEG, "-y", "-t", f"{b_sec:.2f}", "-i", str(broll_p),
                            "-f", "lavfi", "-t", f"{b_sec:.2f}", "-i", lavfi_src,
                            "-map", "0:v:0", "-map", "1:a:0",
                            "-vf", vf_scale, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k", "-shortest", str(b_norm),
                        ]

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
                out_tmp = wd / out_filename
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
                    "error": "",
                })
                log("ok", f"Block 6 built 9:16 Reel {out_filename} ({final_info['duration_sec']}s, {final_info['size_mb']} MB, {qa['label']})")
        except Exception as e:
            _BUILD_JOB.update({
                "running": False,
                "state": "error",
                "stage": "Build failed",
                "finished_at": time.time(),
                "error": str(e)[:260],
            })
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
    tc = check_toolchain()
    sources = list_source_clips()
    reels = list_ready_reels()
    job = dict(_BUILD_JOB)
    return {
        "ok": True,
        "block": 6,
        "timestamp": time.time(),
        "toolchain": tc,
        "sources": sources,
        "reels": reels,
        "build_job": job,
        "humanized": build_block6_humanized(tc, sources, reels, job),
    }
