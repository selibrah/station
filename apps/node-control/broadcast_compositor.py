#!/usr/bin/env python3
"""
broadcast_compositor.py — Cross-Platform Broadcast Reels Compositor (v3.0.0)

Standalone 9:16 video compositor engineered for BOTH:
  - Galaxy S20 FE Termux (Python 3.14 + Pillow + FFmpeg 9.1 — zero numpy/cv2/whisper)
  - Mac / Windows PC (auto-accelerates with cv2 Haar Cascade + whisper-cli word timestamps)

Public API:
  - detect_face_safe_y(...)
  - align_words_to_audio(...)
  - build_karaoke_frames(...)
  - render_comment_bubble_png(...)
  - render_callout_badge_png(...)
  - build_antidup_fingerprint(...)
  - compose_broadcast_reel(...)
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    HAS_PIL = True
except ImportError:  # pragma: no cover - bare stdlib / Termux phone runtime
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFilter = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]
    HAS_PIL = False

try:
    import node_platform
except ImportError:  # pragma: no cover - package-relative fallback
    from . import node_platform

try:
    import cv2 as _CV2  # type: ignore[import-not-found]
except Exception:
    _CV2 = None  # type: ignore[assignment]


CANVAS_W = 1080
CANVAS_H = 1920
SAFE_TEXT_W = 920
DEFAULT_Y_TOP = 1220
MIN_Y_TOP = 1160
MAX_Y_TOP = 1340
MAX_KARAOKE_FRAMES = 36
CTA_AUDIO_DIR = Path(__file__).resolve().parent / "assets" / "cta_audio"
BIO_CTA_SAFE_BOX = (80, 1320, 900, 1520)  # Strictly inside FB Reels safe zone (away from right icons & bottom profile bar)

GOLD_KEYWORDS = frozenset({
    "costco",
    "walmart",
    "amazon",
    "target",
    "cvs",
    "walgreens",
    "cero",
})

CYAN_KEYWORDS = frozenset({
    "gomitas",
    "gomita",
    "berberina",
    "canela",
    "azucar",
    "rootation",
    "cena",
    "bio",
    "perfil",
    "enlace",
    "capsulas",
    "pastillas",
    "antojos",
})

AVATAR_PALETTE = (
    (14, 165, 233, 255),   # Sky cyan
    (16, 185, 129, 255),   # Emerald
    (245, 158, 11, 255),   # Amber
    (236, 72, 153, 255),   # Rose
    (99, 102, 241, 255),   # Indigo
    (20, 184, 166, 255),   # Teal
)

PAGE_ACCENTS = {
    "sofia": (14, 165, 233, 255),
    "carlos": (217, 119, 6, 255),
    "lupita": (192, 38, 211, 255),
    "valeria": (236, 72, 153, 255),
    "camila": (16, 185, 129, 255),
    "mateo": (99, 102, 241, 255),
}


def _ffmpeg_bin() -> str:
    return node_platform.find_ffmpeg()


def _ffprobe_bin() -> str:
    return node_platform.find_ffprobe()


def _find_whisper_cli() -> str:
    found = shutil.which("whisper-cli")
    if found:
        return found
    for cand in (
        "/opt/homebrew/bin/whisper-cli",
        "/usr/local/bin/whisper-cli",
        "/data/data/com.termux/files/usr/bin/whisper-cli",
    ):
        if Path(cand).is_file():
            return cand
    return ""


def _resolve_whisper_model(whisper_model: str = "") -> Path | None:
    raw = (whisper_model or "").strip()
    if raw.lower() in ("none", "off", "disabled", "__none__"):
        return None
    if raw:
        p = Path(raw).expanduser()
        return p if p.is_file() else None

    env_model = os.environ.get("WHISPER_MODEL_PATH", "").strip()
    candidates: list[Path] = []
    if env_model:
        candidates.append(Path(env_model).expanduser())
    home = Path.home()
    candidates.extend([
        home / ".cache" / "whisper" / "ggml-base.bin",
        home / ".cache" / "whisper" / "ggml-tiny.bin",
        node_platform.rootation_dir() / "forensics" / "ggml-tiny.bin",
        home / "Projects" / "Rootation" / "forensics" / "ggml-tiny.bin",
    ])
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_path = node_platform.find_bold_font()
    if font_path:
        try:
            return ImageFont.truetype(font_path, size)
        except Exception:
            pass
    for fallback in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ):
        if Path(fallback).is_file():
            try:
                return ImageFont.truetype(fallback, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _probe_media(media_path: Path) -> dict[str, Any]:
    if not media_path or not Path(media_path).is_file():
        return {"ok": False, "duration_sec": 0.0, "width": 0, "height": 0, "has_audio": False, "size_mb": 0.0}
    p = Path(media_path)
    ffprobe = _ffprobe_bin()
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(p),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr[-200:])
        info = json.loads(proc.stdout or "{}")
        streams = info.get("streams") or []
        fmt = info.get("format") or {}
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        dur = float(fmt.get("duration") or (v_stream or {}).get("duration") or (a_stream or {}).get("duration") or 0.0)
        w = int((v_stream or {}).get("width") or 0)
        h = int((v_stream or {}).get("height") or 0)
        size_mb = round(p.stat().st_size / (1024 * 1024), 2)
        return {
            "ok": True,
            "duration_sec": round(dur, 3),
            "width": w,
            "height": h,
            "has_audio": a_stream is not None,
            "has_video": v_stream is not None,
            "size_mb": size_mb,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "duration_sec": 0.0,
            "width": 0,
            "height": 0,
            "has_audio": False,
            "has_video": False,
            "size_mb": 0.0,
        }


def _safe_placement_y(chin_y_1920: int) -> int:
    return max(MIN_Y_TOP, min(MAX_Y_TOP, int(chin_y_1920) + 85))


def _extract_keyframes_270x480(
    video_path: Path,
    workdir: Path,
    sample_fracs: tuple[float, ...],
) -> list[Path]:
    info = _probe_media(video_path)
    if not info.get("ok") or not info.get("has_video"):
        return []
    dur = max(0.2, float(info.get("duration_sec") or 1.0))
    ffmpeg = _ffmpeg_bin()
    frames: list[Path] = []
    for idx, frac in enumerate(sample_fracs[:3]):
        clamped = max(0.02, min(0.96, float(frac)))
        ts = max(0.0, min(dur - 0.05, dur * clamped)) if dur > 0.25 else 0.0
        out_jpg = workdir / f"kf_{idx}.jpg"
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            f"{ts:.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            "scale=270:480:force_original_aspect_ratio=increase,crop=270:480",
            "-q:v",
            "3",
            str(out_jpg),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if proc.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 200:
                frames.append(out_jpg)
        except Exception:
            continue
    return frames


def _detect_face_cv2(frame_paths: list[Path]) -> tuple[int, float] | None:
    if _CV2 is None or not frame_paths:
        return None
    try:
        cascade_file = _CV2.data.haarcascades + "haarcascade_frontalface_default.xml"
        clf = _CV2.CascadeClassifier(cascade_file)
        if clf.empty():
            return None
    except Exception:
        return None

    chins: list[int] = []
    for fp in frame_paths:
        try:
            img = _CV2.imread(str(fp))
            if img is None:
                continue
            gray = _CV2.cvtColor(img, _CV2.COLOR_BGR2GRAY)
            faces = clf.detectMultiScale(
                gray,
                scaleFactor=1.1,
                minNeighbors=4,
                minSize=(36, 36),
            )
            best_area = 0
            best_chin_480 = 0
            for (x, y, w, h) in faces:
                xi, yi, wi, hi = int(x), int(y), int(w), int(h)
                if (yi + hi * 0.5) > (480.0 * 0.75):
                    continue
                area = wi * hi
                if area > best_area:
                    best_area = area
                    best_chin_480 = yi + hi
            if best_area > 0:
                chins.append(int(best_chin_480 * (1920.0 / 480.0)))
        except Exception:
            continue

    if not chins:
        return None
    chins.sort()
    median_chin = chins[len(chins) // 2]
    conf = min(0.98, 0.68 + 0.09 * len(chins))
    return median_chin, round(conf, 2)


def _detect_face_pillow_skin(frame_paths: list[Path]) -> tuple[int, float] | None:
    if not frame_paths:
        return None
    w, h = 135, 240
    x_start = int(w * 0.20)
    x_end = int(w * 0.80)
    y_start = int(h * 0.06)
    y_end = int(h * 0.65)
    zone_w = max(1, x_end - x_start)

    chins: list[int] = []
    confs: list[float] = []
    for fp in frame_paths:
        try:
            with Image.open(fp) as im:
                ycbcr = im.resize((w, h), Image.Resampling.BILINEAR).convert("YCbCr")
                pixels = list(ycbcr.get_flattened_data() if hasattr(ycbcr, "get_flattened_data") else ycbcr.getdata())
        except Exception:
            continue

        row_counts: dict[int, int] = {}
        total_skin = 0
        for row_y in range(y_start, y_end):
            base = row_y * w
            cnt = 0
            for col_x in range(x_start, x_end):
                y_val, cb_val, cr_val = pixels[base + col_x]
                if 65 <= y_val <= 245 and 77 <= cb_val <= 127 and 133 <= cr_val <= 173:
                    cnt += 1
            row_counts[row_y] = cnt
            total_skin += cnt

        if total_skin < 110:
            continue

        smoothed: dict[int, float] = {}
        for row_y in range(y_start, y_end):
            acc = 0
            n = 0
            for dy in range(-2, 3):
                ry = row_y + dy
                if ry in row_counts:
                    acc += row_counts[ry]
                    n += 1
            smoothed[row_y] = acc / max(1, n)

        peak_y = max(smoothed, key=lambda r: smoothed[r])
        peak_density = smoothed[peak_y]
        if peak_density < max(6.0, zone_w * 0.12):
            continue

        threshold = max(3.5, peak_density * 0.35)
        chin_row = peak_y
        for row_y in range(peak_y, y_end):
            if smoothed[row_y] >= threshold:
                chin_row = row_y
            elif row_y - chin_row >= 6:
                break

        chin_y_1920 = int(chin_row * (1920.0 / float(h)))
        chins.append(chin_y_1920)
        zone_area = max(1, zone_w * (y_end - y_start))
        confs.append(min(0.86, 0.45 + (total_skin / zone_area) * 1.4))

    if not chins:
        return None
    chins.sort()
    median_chin = chins[len(chins) // 2]
    avg_conf = sum(confs) / len(confs)
    return median_chin, round(avg_conf, 2)


def detect_face_safe_y(
    video_path: Path,
    *,
    sample_fracs: tuple[float, ...] = (0.12, 0.42, 0.72),
) -> dict[str, Any]:
    """Detect speaker chin boundary and return safe subtitle Y anchor (1160..1340)."""
    vp = Path(video_path)
    if not vp.is_file():
        return {"y_top": DEFAULT_Y_TOP, "chin_y": 0, "method": "safe_default", "confidence": 0.0}

    with tempfile.TemporaryDirectory(prefix="bc_face_") as td:
        frames = _extract_keyframes_270x480(vp, Path(td), sample_fracs)
        if not frames:
            return {"y_top": DEFAULT_Y_TOP, "chin_y": 0, "method": "safe_default", "confidence": 0.0}

        cv_hit = _detect_face_cv2(frames)
        if cv_hit is not None:
            chin_y, conf = cv_hit
            return {
                "y_top": _safe_placement_y(chin_y),
                "chin_y": int(chin_y),
                "method": "cv2_haar",
                "confidence": conf,
            }

        skin_hit = _detect_face_pillow_skin(frames)
        if skin_hit is not None:
            chin_y, conf = skin_hit
            return {
                "y_top": _safe_placement_y(chin_y),
                "chin_y": int(chin_y),
                "method": "pillow_skin",
                "confidence": conf,
            }

    return {"y_top": DEFAULT_Y_TOP, "chin_y": 0, "method": "safe_default", "confidence": 0.0}


def _classify_highlight(word: str) -> str:
    raw = (word or "").strip()
    if not raw:
        return "none"
    if re.search(r"\$\s*\d|\d+\s*%|\b\d+(?:[.,]\d+)?\b", raw):
        return "gold"
    norm = _strip_accents(raw).lower()
    cleaned = re.sub(r"^[^\w$]+|[^\w%]+$", "", norm)
    if cleaned in GOLD_KEYWORDS:
        return "gold"
    if cleaned in CYAN_KEYWORDS:
        return "cyan"
    return "none"


def _count_spanish_syllables(word: str) -> float:
    norm = _strip_accents(word or "").lower()
    digits = re.findall(r"\d+", norm)
    alpha = re.sub(r"[^a-záéíóúüñ]", "", norm)
    syl = 0
    if alpha:
        syl += max(1, len(re.findall(r"[aeiouy]+", alpha)))
    if digits:
        syl += sum(max(1, len(d)) for d in digits)
    syl = max(1, syl)

    pause = 0.0
    if re.search(r"[.!?]+[\"'»”)]*$", word or ""):
        pause = 1.25
    elif re.search(r"[,;:]+[\"'»”)]*$", word or ""):
        pause = 0.65
    return float(syl) + pause


def _parse_whisper_json_words(json_path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    segments = payload.get("transcription") or []
    words: list[dict[str, Any]] = []
    cur_text = ""
    cur_start = 0.0
    cur_end = 0.0

    for seg in segments:
        tokens = seg.get("tokens") or [{"text": seg.get("text", ""), "offsets": seg.get("offsets") or {}}]
        for tok in tokens:
            t_raw = str(tok.get("text") or "")
            t_strip = t_raw.strip()
            if not t_strip:
                continue
            if t_strip.startswith("[") and t_strip.endswith("]"):
                continue
            offsets = tok.get("offsets") or seg.get("offsets") or {}
            s_sec = max(0.0, float(offsets.get("from") or 0) / 1000.0)
            e_sec = max(s_sec + 0.04, float(offsets.get("to") or 0) / 1000.0)

            starts_new = (not cur_text) or t_raw[0].isspace()
            if starts_new:
                if cur_text:
                    words.append({"word": cur_text, "start": round(cur_start, 3), "end": round(cur_end, 3)})
                cur_text = t_strip
                cur_start = s_sec
                cur_end = e_sec
            else:
                cur_text += t_strip
                cur_end = max(cur_end, e_sec)

    if cur_text:
        words.append({"word": cur_text, "start": round(cur_start, 3), "end": round(cur_end, 3)})
    return words


def _align_script_to_whisper(
    script_words: list[str],
    whisper_words: list[dict[str, Any]],
    total_duration: float,
) -> list[dict[str, Any]]:
    if not script_words:
        return [
            {
                "word": w["word"],
                "start": float(w["start"]),
                "end": float(w["end"]),
                "highlight_kind": _classify_highlight(w["word"]),
            }
            for w in whisper_words
        ]

    if len(script_words) == len(whisper_words):
        out: list[dict[str, Any]] = []
        for sw, ww in zip(script_words, whisper_words):
            out.append({
                "word": sw,
                "start": float(ww["start"]),
                "end": max(float(ww["start"]) + 0.05, float(ww["end"])),
                "highlight_kind": _classify_highlight(sw),
            })
        return _enforce_monotonic_words(out, total_duration)

    def _norm(tok: str) -> str:
        return re.sub(r"[^\w]+", "", _strip_accents(tok).lower())

    s_norm = [_norm(w) for w in script_words]
    w_norm = [_norm(w["word"]) for w in whisper_words]
    matcher = difflib.SequenceMatcher(None, s_norm, w_norm, autojunk=False)
    anchors: dict[int, tuple[float, float]] = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                ww = whisper_words[j1 + k]
                anchors[i1 + k] = (float(ww["start"]), float(ww["end"]))

    if len(anchors) < max(1, len(script_words) // 4):
        speech_start = float(whisper_words[0]["start"])
        speech_end = max(speech_start + 0.5, float(whisper_words[-1]["end"]))
        return _syllable_distribute_words(script_words, speech_start, speech_end)

    n = len(script_words)
    aligned: list[dict[str, Any] | None] = [None] * n
    for idx, (s_t, e_t) in anchors.items():
        aligned[idx] = {
            "word": script_words[idx],
            "start": s_t,
            "end": max(s_t + 0.05, e_t),
            "highlight_kind": _classify_highlight(script_words[idx]),
        }

    # Fill gaps by syllable weights between anchored timestamps
    i = 0
    while i < n:
        if aligned[i] is not None:
            i += 1
            continue
        gap_start_idx = i
        while i < n and aligned[i] is None:
            i += 1
        gap_end_idx = i
        t_left = aligned[gap_start_idx - 1]["end"] if gap_start_idx > 0 and aligned[gap_start_idx - 1] else max(0.0, float(whisper_words[0]["start"]) * 0.5)
        t_right = aligned[gap_end_idx]["start"] if gap_end_idx < n and aligned[gap_end_idx] else max(t_left + 0.4, float(whisper_words[-1]["end"]))
        if t_right <= t_left + 0.05:
            t_right = t_left + 0.12 * (gap_end_idx - gap_start_idx)
        sub = _syllable_distribute_words(script_words[gap_start_idx:gap_end_idx], t_left, t_right)
        for offset, item in enumerate(sub):
            aligned[gap_start_idx + offset] = item

    return _enforce_monotonic_words([item for item in aligned if item is not None], total_duration)


def _detect_speech_bounds(video_path: Path, duration_sec: float) -> tuple[float, float]:
    fallback_start = 0.15 if duration_sec > 0.6 else 0.0
    fallback_end = max(fallback_start + 0.4, duration_sec - 0.25)
    ffmpeg = _ffmpeg_bin()
    try:
        proc = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-i",
                str(video_path),
                "-af",
                "silencedetect=noise=-32dB:d=0.20",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=25,
        )
        stderr = proc.stderr or ""
    except Exception:
        return fallback_start, fallback_end

    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in stderr.splitlines():
        m_s = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_s:
            cur_start = float(m_s.group(1))
            continue
        m_e = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m_e:
            s_t = cur_start if cur_start is not None else 0.0
            e_t = float(m_e.group(1))
            silences.append((s_t, e_t))
            cur_start = None
    if cur_start is not None:
        silences.append((cur_start, duration_sec))

    if not silences:
        return fallback_start, fallback_end

    speech_start = fallback_start
    speech_end = fallback_end
    first_s, first_e = silences[0]
    if first_s <= 0.12:
        speech_start = min(duration_sec * 0.45, max(0.05, first_e))

    last_s, last_e = silences[-1]
    if last_e >= duration_sec - 0.18 and last_s > speech_start + 0.4:
        speech_end = min(duration_sec - 0.05, max(speech_start + 0.5, last_s))

    if speech_end - speech_start < 0.6:
        return fallback_start, fallback_end
    return round(speech_start, 3), round(speech_end, 3)


def _enforce_monotonic_words(items: list[dict[str, Any]], max_dur: float) -> list[dict[str, Any]]:
    if not items:
        return []
    out: list[dict[str, Any]] = []
    cursor = 0.0
    for item in items:
        s = max(cursor, float(item["start"]))
        e = max(s + 0.05, float(item["end"]))
        if max_dur > 0.2 and e > max_dur and s < max_dur - 0.04:
            e = max_dur
        out.append({
            "word": str(item["word"]),
            "start": round(s, 3),
            "end": round(e, 3),
            "highlight_kind": str(item.get("highlight_kind") or _classify_highlight(str(item["word"]))),
        })
        cursor = e
    return out


def _syllable_distribute_words(
    words: list[str],
    speech_start: float,
    speech_end: float,
) -> list[dict[str, Any]]:
    if not words:
        return []
    span = max(0.3, speech_end - speech_start)
    weights = [_count_spanish_syllables(w) for w in words]
    total_w = max(0.1, sum(weights))

    out: list[dict[str, Any]] = []
    cursor = speech_start
    for idx, (word, wt) in enumerate(zip(words, weights)):
        dur_w = span * (wt / total_w)
        end_t = speech_end if idx == len(words) - 1 else min(speech_end, cursor + dur_w)
        end_t = max(cursor + 0.04, end_t)
        out.append({
            "word": word,
            "start": round(cursor, 3),
            "end": round(end_t, 3),
            "highlight_kind": _classify_highlight(word),
        })
        cursor = end_t
    return out


def align_words_to_audio(
    script_text: str,
    video_path: Path | None = None,
    *,
    duration_sec: float = 8.0,
    whisper_model: str = "",
) -> list[dict[str, Any]]:
    """Align script words to audio via whisper-cli (Path A) or audio-envelope + Spanish syllable aligner (Path B)."""
    script_words = re.findall(r"\S+", (script_text or "").strip())
    vp = Path(video_path) if video_path is not None else None
    media_info = _probe_media(vp) if (vp is not None and vp.is_file()) else {"ok": False, "has_audio": False, "duration_sec": 0.0}
    actual_dur = float(media_info.get("duration_sec") or 0.0) if media_info.get("ok") else 0.0
    effective_dur = actual_dur if actual_dur > 0.2 else max(0.5, float(duration_sec or 8.0))

    # Path A: whisper-cli + ggml .bin model
    whisper_bin = _find_whisper_cli()
    model_path = _resolve_whisper_model(whisper_model)
    if whisper_bin and model_path is not None and vp is not None and vp.is_file() and media_info.get("has_audio"):
        try:
            with tempfile.TemporaryDirectory(prefix="bc_whisper_") as td:
                td_p = Path(td)
                wav_path = td_p / "audio_16k.wav"
                out_prefix = td_p / "whisper_out"
                ffmpeg = _ffmpeg_bin()
                p_wav = subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-i",
                        str(vp),
                        "-vn",
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-c:a",
                        "pcm_s16le",
                        str(wav_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if p_wav.returncode == 0 and wav_path.is_file() and wav_path.stat().st_size > 1000:
                    p_wh = subprocess.run(
                        [
                            whisper_bin,
                            "-m",
                            str(model_path),
                            "-l",
                            "auto",
                            "-ojf",
                            "-ml",
                            "1",
                            "-of",
                            str(out_prefix),
                            str(wav_path),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    json_out = td_p / "whisper_out.json"
                    if p_wh.returncode == 0 and json_out.is_file():
                        whisper_words = _parse_whisper_json_words(json_out)
                        if whisper_words:
                            return _align_script_to_whisper(script_words, whisper_words, effective_dur)
        except Exception:
            pass

    if not script_words:
        return []

    # Path B: Standalone S20 FE Audio-Envelope + Spanish Syllable Forced Aligner
    if vp is not None and vp.is_file() and media_info.get("has_audio"):
        speech_start, speech_end = _detect_speech_bounds(vp, effective_dur)
    else:
        speech_start = 0.15 if effective_dur > 0.6 else 0.0
        speech_end = max(1.0, effective_dur - 0.25) if effective_dur >= 1.25 else max(0.4, effective_dur - 0.05)

    return _syllable_distribute_words(script_words, speech_start, speech_end)


def _chunk_words(words: list[dict[str, Any]], max_words_per_chunk: int = 3) -> list[list[dict[str, Any]]]:
    max_w = max(1, min(4, int(max_words_per_chunk or 3)))
    chunks: list[list[dict[str, Any]]] = []
    buf: list[dict[str, Any]] = []

    for idx, w in enumerate(words):
        w_txt = str(w.get("word") or "").strip()
        if not w_txt:
            continue
        if buf:
            cand_len = len(" ".join(str(x["word"]) for x in buf) + " " + w_txt)
            if cand_len > 24 and len(buf) >= 1:
                chunks.append(buf)
                buf = []
        buf.append(w)
        cur_txt = " ".join(str(x["word"]) for x in buf)
        ends_clause = bool(re.search(r"[,.;:!?]$", w_txt))
        if len(buf) >= max_w or (len(buf) >= 2 and (ends_clause or len(cur_txt) >= 19)):
            chunks.append(buf)
            buf = []
    if buf:
        if len(buf) == 1 and chunks and len(chunks[-1]) < max_w:
            merged_txt = " ".join(str(x["word"]) for x in chunks[-1]) + " " + str(buf[0]["word"])
            if len(merged_txt) <= 24:
                chunks[-1].append(buf[0])
            else:
                chunks.append(buf)
        else:
            chunks.append(buf)
    return chunks


def _measure_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, stroke_width: int = 0) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    return max(1, int(bbox[2] - bbox[0])), max(1, int(bbox[3] - bbox[1]))


def _wrap_chunk_lines(
    chunk: list[dict[str, Any]],
    active_indices: set[int],
    font_normal: ImageFont.ImageFont,
    font_active: ImageFont.ImageFont,
    max_width: int = SAFE_TEXT_W,
) -> list[list[tuple[int, dict[str, Any]]]]:
    probe_img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe_img)
    space_w = max(16, _measure_text(probe_draw, " ", font_normal)[0] + 6)
    pill_pad = 22

    lines: list[list[tuple[int, dict[str, Any]]]] = [[]]
    line_w = 0
    for idx, w in enumerate(chunk):
        is_act = idx in active_indices
        fnt = font_active if is_act else font_normal
        ww, _ = _measure_text(probe_draw, str(w["word"]), fnt, stroke_width=10)
        item_w = ww + (pill_pad if is_act else 0)
        add_w = item_w if not lines[-1] else space_w + item_w
        if lines[-1] and (line_w + add_w) > max_width:
            lines.append([(idx, w)])
            line_w = item_w
        else:
            lines[-1].append((idx, w))
            line_w += add_w
    return lines


def _render_karaoke_png(
    chunk: list[dict[str, Any]],
    active_indices: set[int],
    y_top: int,
    out_png: Path,
) -> None:
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow_layer)
    draw = ImageDraw.Draw(canvas)

    font_normal = _load_bold_font(72)
    font_active = _load_bold_font(78)
    lines = _wrap_chunk_lines(chunk, active_indices, font_normal, font_active, SAFE_TEXT_W)

    # Fit check if an unusually long single word exceeds SAFE_TEXT_W
    space_w = max(16, _measure_text(draw, " ", font_normal)[0] + 4)
    line_height = 96
    anchor_y = max(120, min(CANVAS_H - 220, int(y_top)))

    for line_idx, line_items in enumerate(lines):
        # Measure items on this line
        measured: list[tuple[int, dict[str, Any], ImageFont.ImageFont, int, int, bool]] = []
        total_w = 0
        for pos, (w_idx, w_obj) in enumerate(line_items):
            is_act = w_idx in active_indices
            fnt = font_active if is_act else font_normal
            txt = str(w_obj["word"])
            ww, hh = _measure_text(draw, txt, fnt, stroke_width=10)
            measured.append((w_idx, w_obj, fnt, ww, hh, is_act))
            total_w += ww + (space_w if pos > 0 else 0)

        cur_x = max(80, (CANVAS_W - total_w) // 2)
        base_y = anchor_y + line_idx * line_height

        # Pass 1: active word translucent pill + drop shadows
        x_cursor = cur_x
        for pos, (w_idx, w_obj, fnt, ww, hh, is_act) in enumerate(measured):
            txt = str(w_obj["word"])
            y_offset = -4 if is_act else 0
            wy = base_y + y_offset
            bbox = draw.textbbox((x_cursor, wy), txt, font=fnt, stroke_width=10)
            if is_act:
                hi = str(w_obj.get("highlight_kind") or "cyan")
                pill_fill = (24, 20, 4, 196) if hi == "gold" else (4, 24, 34, 196)
                pill_box = (bbox[0] - 14, bbox[1] - 6, bbox[2] + 14, bbox[3] + 8)
                draw.rounded_rectangle(pill_box, radius=18, fill=pill_fill)
            s_draw.text(
                (x_cursor + 4, wy + 6),
                txt,
                font=fnt,
                fill=(0, 0, 0, 220),
                stroke_width=10,
                stroke_fill=(0, 0, 0, 220),
            )
            x_cursor += ww + space_w

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=2.5))
    canvas = Image.alpha_composite(canvas, shadow_layer)
    draw = ImageDraw.Draw(canvas)

    # Pass 2: crisp foreground text with 10px black stroke
    for line_idx, line_items in enumerate(lines):
        measured = []
        total_w = 0
        for pos, (w_idx, w_obj) in enumerate(line_items):
            is_act = w_idx in active_indices
            fnt = font_active if is_act else font_normal
            txt = str(w_obj["word"])
            ww, hh = _measure_text(draw, txt, fnt, stroke_width=10)
            measured.append((w_idx, w_obj, fnt, ww, hh, is_act))
            total_w += ww + (space_w if pos > 0 else 0)

        cur_x = max(80, (CANVAS_W - total_w) // 2)
        base_y = anchor_y + line_idx * line_height
        x_cursor = cur_x
        for w_idx, w_obj, fnt, ww, hh, is_act in measured:
            txt = str(w_obj["word"])
            wy = base_y + (-4 if is_act else 0)
            if is_act:
                hi = str(w_obj.get("highlight_kind") or "cyan")
                color = (255, 230, 0, 255) if hi == "gold" else (0, 240, 255, 255)
            else:
                color = (255, 255, 255, 255)
            draw.text(
                (x_cursor, wy),
                txt,
                font=fnt,
                fill=color,
                stroke_width=10,
                stroke_fill=(0, 0, 0, 255),
            )
            x_cursor += ww + space_w

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, format="PNG", compress_level=1)


def build_karaoke_frames(
    words: list[dict[str, Any]],
    *,
    y_top: int = DEFAULT_Y_TOP,
    workdir: Path,
    max_words_per_chunk: int = 3,
) -> list[dict[str, Any]]:
    """Build 1080x1920 transparent karaoke overlay PNGs anchored at y_top."""
    if not words:
        return []
    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)

    chunks = _chunk_words(words, max_words_per_chunk=max_words_per_chunk)
    if not chunks:
        return []

    # Build step plan per chunk; if > MAX_KARAOKE_FRAMES, pair adjacent steps within chunks
    step_plan: list[tuple[list[dict[str, Any]], set[int], float, float]] = []
    for ch in chunks:
        for i, w in enumerate(ch):
            s = float(w["start"])
            e = float(ch[i + 1]["start"]) if i + 1 < len(ch) else float(w["end"])
            e = max(s + 0.04, e)
            step_plan.append((ch, {i}, s, e))

    while len(step_plan) > MAX_KARAOKE_FRAMES:
        merged_plan: list[tuple[list[dict[str, Any]], set[int], float, float]] = []
        idx = 0
        while idx < len(step_plan):
            cur = step_plan[idx]
            if (
                idx + 1 < len(step_plan)
                and step_plan[idx + 1][0] is cur[0]
                and (len(merged_plan) + (len(step_plan) - idx - 1)) >= MAX_KARAOKE_FRAMES
            ):
                nxt = step_plan[idx + 1]
                merged_plan.append((cur[0], cur[1] | nxt[1], cur[2], max(cur[3], nxt[3])))
                idx += 2
            else:
                merged_plan.append(cur)
                idx += 1
        if len(merged_plan) == len(step_plan):
            # Collapse pairs greedily inside any chunk with multiple remaining steps
            merged_plan = []
            idx = 0
            while idx < len(step_plan):
                cur = step_plan[idx]
                if idx + 1 < len(step_plan) and step_plan[idx + 1][0] is cur[0]:
                    nxt = step_plan[idx + 1]
                    merged_plan.append((cur[0], cur[1] | nxt[1], cur[2], max(cur[3], nxt[3])))
                    idx += 2
                else:
                    merged_plan.append(cur)
                    idx += 1
            if len(merged_plan) == len(step_plan):
                step_plan = merged_plan[:MAX_KARAOKE_FRAMES]
                break
        step_plan = merged_plan

    # Ensure contiguous non-overlapping timestamps
    frames: list[dict[str, Any]] = []
    prev_end = 0.0
    for f_idx, (ch, active_set, s_raw, e_raw) in enumerate(step_plan):
        s_t = max(prev_end, s_raw)
        if f_idx + 1 < len(step_plan):
            nxt_s = step_plan[f_idx + 1][2]
            e_t = max(s_t + 0.04, min(e_raw, max(s_t + 0.04, nxt_s)))
        else:
            e_t = max(s_t + 0.05, e_raw)
        prev_end = e_t

        png_path = wd / f"karaoke_{f_idx:03d}.png"
        _render_karaoke_png(ch, active_set, y_top=y_top, out_png=png_path)
        chunk_text = " ".join(str(w["word"]) for w in ch)
        active_word = " ".join(str(ch[i]["word"]) for i in sorted(active_set))
        frames.append({
            "out_png": str(png_path),
            "start": round(s_t, 3),
            "end": round(e_t, 3),
            "text": chunk_text,
            "active_word": active_word,
        })
    return frames


def _wrap_text_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 2,
) -> list[str]:
    words = re.findall(r"\S+", (text or "").strip())
    if not words:
        return [""]
    lines: list[str] = []
    cur = ""
    for idx, w in enumerate(words):
        cand = f"{cur} {w}".strip() if cur else w
        cw, _ = _measure_text(draw, cand, font)
        if cw <= max_width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if len(lines) < max_lines and cur:
        lines.append(cur)
    elif len(lines) == max_lines and cur:
        # Truncate last line cleanly with ellipsis if extra words remain
        last = lines[-1]
        if not last.endswith("..."):
            while len(last) > 4:
                test = last + "..."
                tw, _ = _measure_text(draw, test, font)
                if tw <= max_width:
                    lines[-1] = test
                    break
                last = last[:-1].rstrip()
    return lines[:max_lines]


def render_comment_bubble_png(
    author: str,
    question: str,
    out_png: Path,
    *,
    page_key: str = "sofia",
) -> Path:
    """Render a native Facebook/Reels Comment Reply Sticker Card at top-safe zone (y=220..420)."""
    out_p = Path(out_png)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    clean_author = re.sub(r"\s+", " ", (author or "Seguidora").strip())[:28] or "Seguidora"
    clean_q = re.sub(r"\s+", " ", (question or "").strip()) or "¿Cómo funciona?"

    card_w = 840
    card_x = (CANVAS_W - card_w) // 2
    card_y = 172
    radius = 28

    header_font = _load_bold_font(26)
    body_font = _load_bold_font(34)
    avatar_font = _load_bold_font(34)

    probe = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    p_draw = ImageDraw.Draw(probe)
    text_max_w = card_w - 144  # avatar + margins
    lines = _wrap_text_lines(p_draw, clean_q, body_font, text_max_w, max_lines=2)
    card_h = 152 if len(lines) == 1 else 192
    if card_y + card_h > 420:
        card_h = 420 - card_y

    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow)

    # Shadow for card + speech pointer tail
    s_draw.rounded_rectangle(
        (card_x, card_y + 10, card_x + card_w, card_y + card_h + 10),
        radius=radius,
        fill=(0, 0, 0, 105),
    )
    tail_pts_shadow = [
        (card_x + 76, card_y + card_h + 8),
        (card_x + 114, card_y + card_h + 8),
        (card_x + 84, card_y + card_h + 34),
    ]
    s_draw.polygon(tail_pts_shadow, fill=(0, 0, 0, 105))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=12))
    canvas = Image.alpha_composite(canvas, shadow)

    draw = ImageDraw.Draw(canvas)
    # White sticker card
    draw.rounded_rectangle(
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=radius,
        fill=(255, 255, 255, 250),
        outline=(229, 231, 235, 255),
        width=2,
    )
    # Speech pointer tail
    tail_pts = [
        (card_x + 76, card_y + card_h - 2),
        (card_x + 116, card_y + card_h - 2),
        (card_x + 84, card_y + card_h + 24),
    ]
    draw.polygon(tail_pts, fill=(255, 255, 255, 250))

    # Avatar badge
    av_size = 68
    av_x = card_x + 28
    av_y = card_y + (card_h - av_size) // 2
    initial = clean_author[0].upper()
    digest = hashlib.sha256(f"{page_key}:{clean_author}".encode("utf-8")).digest()
    av_color = PAGE_ACCENTS.get((page_key or "").lower()) if digest[0] % 3 == 0 else AVATAR_PALETTE[digest[0] % len(AVATAR_PALETTE)]
    draw.ellipse((av_x, av_y, av_x + av_size, av_y + av_size), fill=av_color)
    iw, ih = _measure_text(draw, initial, avatar_font)
    draw.text(
        (av_x + (av_size - iw) // 2, av_y + (av_size - ih) // 2 - 4),
        initial,
        font=avatar_font,
        fill=(255, 255, 255, 255),
    )

    # Header + Question
    tx = av_x + av_size + 22
    ty = card_y + 28
    draw.text((tx, ty), f"Respondiendo a {clean_author}", font=header_font, fill=(107, 114, 128, 255))
    q_y = ty + 38
    for idx, line in enumerate(lines):
        draw.text((tx, q_y + idx * 44), line, font=body_font, fill=(17, 24, 39, 255))

    canvas.save(out_p, format="PNG", compress_level=1)
    return out_p


def render_callout_badge_png(
    badge_text: str,
    out_png: Path,
    *,
    accent: str = "cyan",
) -> Path:
    """Render a high-contrast floating comparison/trust pill at y=250."""
    out_p = Path(out_png)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    clean = re.sub(r"\s+", " ", (badge_text or "FÓRMULA LIMPIA · SIN AZÚCAR").strip()).upper()
    is_gold = (accent or "cyan").strip().lower() == "gold"
    border_col = (255, 230, 0, 255) if is_gold else (0, 240, 255, 255)
    text_col = (255, 248, 214, 255) if is_gold else (240, 253, 255, 255)

    font = _load_bold_font(36)
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow)
    probe_draw = ImageDraw.Draw(canvas)

    lines = _wrap_text_lines(probe_draw, clean, font, 820, max_lines=2)
    line_widths = [_measure_text(probe_draw, ln, font)[0] for ln in lines]
    max_lw = max(line_widths) if line_widths else 300
    pill_w = min(920, max(360, max_lw + 84))
    pill_h = 84 if len(lines) == 1 else 132
    pill_x = (CANVAS_W - pill_w) // 2
    pill_y = 250
    radius = 28

    s_draw.rounded_rectangle(
        (pill_x, pill_y + 8, pill_x + pill_w, pill_y + pill_h + 8),
        radius=radius,
        fill=(0, 0, 0, 150),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=10))
    canvas = Image.alpha_composite(canvas, shadow)
    draw = ImageDraw.Draw(canvas)

    draw.rounded_rectangle(
        (pill_x, pill_y, pill_x + pill_w, pill_y + pill_h),
        radius=radius,
        fill=(11, 17, 32, 235),  # #0B1120 at ~92% alpha
        outline=border_col,
        width=4,
    )

    total_text_h = len(lines) * 44
    start_y = pill_y + (pill_h - total_text_h) // 2 - 2
    for idx, ln in enumerate(lines):
        lw, _ = _measure_text(draw, ln, font)
        draw.text(
            (pill_x + (pill_w - lw) // 2, start_y + idx * 44),
            ln,
            font=font,
            fill=text_col,
        )

    canvas.save(out_p, format="PNG", compress_level=1)
    return out_p


def select_broll_cta_audio(
    page_key: str = "sofia",
    *,
    seed: str = "",
    cta_dir: Path | str | None = None,
) -> Path | None:
    """Deterministically pick a persona-matched spoken Spanish CTA MP3/WAV/M4A for the B-roll end-card."""
    base = Path(cta_dir) if cta_dir is not None else CTA_AUDIO_DIR
    if not base.exists() or not base.is_dir():
        return None
    pk = (page_key or "sofia").strip().lower()
    if pk not in ("sofia", "carlos", "lupita"):
        pk = "sofia"

    def _find_for(prefix: str) -> list[Path]:
        found: list[Path] = []
        for ext in ("mp3", "m4a", "wav"):
            found.extend(sorted(base.glob(f"{prefix}_cta_*.{ext}")))
        return [p for p in found if p.is_file() and p.stat().st_size > 1024]

    cands = _find_for(pk)
    if not cands and pk != "sofia":
        cands = _find_for("sofia")
    if not cands:
        return None
    digest = hashlib.sha256(f"{pk}:{seed or 'default'}".encode("utf-8")).hexdigest()
    idx = int(digest[:8], 16) % len(cands)
    return cands[idx]


def render_bio_cta_card_png(
    out_png: Path,
    *,
    page_key: str = "sofia",
    headline: str = "ENLACE DIRECTO EN MI BIO",
    subtext: str = "0g AZÚCAR · AMAZON EE. UU. (EN INGLÉS)",
) -> Path:
    """Render a broadcast-grade high-contrast Bio-Pointer CTA card strictly inside Meta Reels safe zones.

    Uses a crisp geometric downward pointer arrow (no emoji font dependency on Termux/Linux) on the
    left side aiming directly toward the bottom-left Facebook Reels profile/bio button.
    """
    out_p = Path(out_png)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    pk = (page_key or "sofia").strip().lower()
    if pk == "carlos":
        accent_col = (0, 229, 255, 255)      # Electric Cyan for Carlos
        sub_col = (186, 246, 255, 255)
    else:
        accent_col = (255, 208, 0, 255)      # Amazon / Broadcast Gold for Sofía & Lupita
        sub_col = (255, 240, 170, 255)

    x1, y1, x2, y2 = BIO_CTA_SAFE_BOX
    card_w = x2 - x1
    card_h = y2 - y1
    radius = 30

    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow)
    s_draw.rounded_rectangle((x1 + 6, y1 + 10, x2 + 6, y2 + 10), radius=radius, fill=(0, 0, 0, 185))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=12))
    canvas = Image.alpha_composite(canvas, shadow)
    draw = ImageDraw.Draw(canvas)

    # Hard Neo-Brutalist Obsidian card with high-contrast border
    draw.rounded_rectangle(
        (x1, y1, x2, y2),
        radius=radius,
        fill=(10, 15, 28, 242),
        outline=accent_col,
        width=5,
    )

    # Left circular badge with bold geometric downward arrow pointing directly toward bottom-left Profile/Bio
    circ_r = 46
    cx = x1 + 78
    cy = y1 + card_h // 2
    draw.ellipse((cx - circ_r, cy - circ_r, cx + circ_r, cy + circ_r), fill=accent_col)
    # Drawn arrow shaft + chevron head in deep obsidian
    ink = (10, 15, 28, 255)
    draw.rectangle((cx - 9, cy - 26, cx + 9, cy + 4), fill=ink)
    draw.polygon([(cx - 24, cy + 2), (cx + 24, cy + 2), (cx, cy + 29)], fill=ink)

    # Headline & subtext cleanly aligned right of the arrow badge
    tx = x1 + 148
    max_tw = x2 - tx - 28
    head_txt = re.sub(r"\s+", " ", (headline or "ENLACE DIRECTO EN MI BIO").strip()).upper()
    sub_txt = re.sub(r"\s+", " ", (subtext or "AMAZON EE. UU. · ROOTATION BERBERINE").strip()).upper()

    h_font = _load_bold_font(42)
    while _measure_text(draw, head_txt, h_font)[0] > max_tw and getattr(h_font, "size", 42) > 26:
        h_font = _load_bold_font(int(getattr(h_font, "size", 42)) - 2)
    s_font = _load_bold_font(26)
    while _measure_text(draw, sub_txt, s_font)[0] > max_tw and getattr(s_font, "size", 26) > 18:
        s_font = _load_bold_font(int(getattr(s_font, "size", 26)) - 2)

    draw.text((tx, y1 + 42), head_txt, font=h_font, fill=(255, 255, 255, 255))
    draw.text((tx, y1 + 112), sub_txt, font=s_font, fill=sub_col)

    # Subtle bottom-left pointer notch on the outside edge reinforcing eye movement toward the Bio link
    draw.polygon([(cx - 16, y2 - 2), (cx + 16, y2 - 2), (cx, y2 + 20)], fill=accent_col)

    canvas.save(out_p, format="PNG", compress_level=1)
    return out_p


def build_antidup_fingerprint(seed_key: str) -> dict[str, Any]:
    """Deterministically generate subtle anti-duplicate grade, crop, tempo, and noise seed."""
    seed_hash = hashlib.sha256((seed_key or "rootation").encode("utf-8")).hexdigest()

    def _unit(offset: int) -> float:
        val = int(seed_hash[offset : offset + 8], 16)
        return val / 0xFFFFFFFF

    brightness = round(-0.014 + _unit(0) * 0.028, 4)
    contrast = round(0.985 + _unit(8) * 0.033, 4)
    saturation = round(0.990 + _unit(16) * 0.045, 4)
    crop_dx = int(round(-4 + _unit(24) * 8))
    crop_dy = int(round(-4 + _unit(32) * 8))
    atempo = round(0.993 + _unit(40) * 0.015, 4)
    noise_seed = 1 + (int(seed_hash[48:56], 16) % 99999)

    vf_grade = (
        f"eq=brightness={brightness:+.4f}:contrast={contrast:.4f}:saturation={saturation:.4f},"
        "unsharp=3:3:0.35:3:3:0.0"
    )
    crop_vf = (
        f"scale=1092:1940:force_original_aspect_ratio=increase,"
        f"crop=1080:1920:{6 + crop_dx}:{10 + crop_dy}"
    )
    return {
        "seed_hash": seed_hash,
        "brightness": brightness,
        "contrast": contrast,
        "saturation": saturation,
        "crop_dx": crop_dx,
        "crop_dy": crop_dy,
        "crop_vf": crop_vf,
        "atempo": atempo,
        "noise_seed": noise_seed,
        "vf_grade": vf_grade,
    }


def _render_caption_beat_png(text: str, highlight: str, y_top: int, out_png: Path) -> None:
    words_raw = re.findall(r"\S+", (text or "").strip())
    hi_norm = _strip_accents(highlight or "").lower().strip()
    words: list[dict[str, Any]] = []
    active_set: set[int] = set()
    for idx, w in enumerate(words_raw):
        hk = _classify_highlight(w)
        if hi_norm and hi_norm in _strip_accents(w).lower():
            active_set.add(idx)
            if hk == "none":
                hk = "cyan"
        elif hk != "none":
            active_set.add(idx)
        words.append({"word": w, "highlight_kind": hk})
    _render_karaoke_png(words, active_set, y_top=y_top, out_png=out_png)


def _run_ffmpeg(cmd: list[str], timeout: int = 240, label: str = "ffmpeg") -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed (rc={proc.returncode}): {proc.stderr[-380:]}")


def _notify(cb: Any, stage: str) -> None:
    if callable(cb):
        try:
            cb(stage)
        except Exception:
            pass


def compose_broadcast_reel(
    *,
    hook_path: Path,
    output_path: Path,
    script_text: str = "",
    captions: list[dict[str, Any]] | None = None,
    broll_path: Path | None = None,
    broll_sec: float = 3.5,
    page_key: str = "sofia",
    comment_bubble: dict[str, Any] | None = None,
    callout_badge: str = "",
    enable_karaoke: bool = True,
    enable_face_safe: bool = True,
    enable_dynamic_zoom: bool = True,
    enable_antidup: bool = True,
    normalize_audio: bool = True,
    audio_override_path: Path | None = None,
    enable_broll_cta: bool = True,
    broll_cta_audio_path: Path | None = None,
    cta_dir: Path | None = None,
    progress_cb: Any = None,
) -> dict[str, Any]:
    """Assemble a full broadcast-grade 1080x1920 9:16 Reel with face-safe karaoke, stickers, zoom & mastering."""
    hook_p = Path(hook_path)
    out_p = Path(output_path)
    hook_info = _probe_media(hook_p)
    if not hook_info.get("ok") or not hook_info.get("has_video"):
        return {"ok": False, "error": f"Invalid or unreadable hook video: {hook_p}"}

    ffmpeg = _ffmpeg_bin()
    hook_dur = max(0.3, float(hook_info.get("duration_sec") or 3.0))

    audio_ovr_p: Path | None = None
    audio_ovr_dur = 0.0
    if audio_override_path is not None:
        cand_a = Path(audio_override_path)
        a_info = _probe_media(cand_a)
        if a_info.get("ok") and a_info.get("has_audio"):
            audio_ovr_p = cand_a
            audio_ovr_dur = max(0.3, float(a_info.get("duration_sec") or hook_dur))

    _notify(progress_cb, "Detecting speaker face-safe zone...")
    if enable_face_safe:
        face_info = detect_face_safe_y(hook_p)
    else:
        face_info = {"y_top": DEFAULT_Y_TOP, "chin_y": 0, "method": "safe_default", "confidence": 0.0}
    y_top = int(face_info["y_top"])

    fp = build_antidup_fingerprint(f"{out_p.stem}:{time.time():.3f}") if enable_antidup else None

    out_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bc_compose_") as td:
        wd = Path(td)

        # 1. Encode Hook Segment (with optional audio override + zoom + anti-dup)
        _notify(progress_cb, "Encoding 1080x1920 hook segment...")
        hook_norm = wd / "hook_norm.mp4"
        target_hook_dur = audio_ovr_dur if audio_ovr_p is not None else hook_dur

        v_parts: list[str] = []
        if audio_ovr_p is not None and abs(audio_ovr_dur - hook_dur) > 0.08:
            if audio_ovr_dur > hook_dur:
                ratio = min(1.25, audio_ovr_dur / hook_dur)
                if ratio > 1.02:
                    v_parts.append(f"setpts=PTS*{ratio:.5f}")
                pad_d = max(0.0, audio_ovr_dur - hook_dur * ratio) + 0.1
                v_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_d:.3f}")
        v_parts.append(fp["crop_vf"] if fp else "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920")
        v_parts.append("fps=30,setsar=1")
        if enable_dynamic_zoom:
            z_dur = max(0.5, target_hook_dur)
            v_parts.append(
                f"scale='trunc(iw*(1+0.05*min(1,t/{z_dur:.3f}))/2)*2':"
                f"'trunc(ih*(1+0.05*min(1,t/{z_dur:.3f}))/2)*2':eval=frame:flags=bicubic,"
                "crop=1080:1920:(iw-1080)/2:(ih-1920)/2"
            )
        if fp:
            v_parts.append(fp["vf_grade"])

        h_cmd = [ffmpeg, "-y", "-i", str(hook_p)]
        if audio_ovr_p is not None:
            h_cmd += ["-i", str(audio_ovr_p)]
            a_map = "1:a:0"
        elif hook_info.get("has_audio"):
            a_map = "0:a:0"
        else:
            h_cmd += ["-f", "lavfi", "-t", f"{target_hook_dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            a_map = "1:a:0"

        h_cmd += [
            "-map",
            "0:v:0",
            "-map",
            a_map,
            "-vf",
            ",".join(v_parts),
        ]
        if fp and (audio_ovr_p is not None or hook_info.get("has_audio")):
            h_cmd += ["-af", f"atempo={fp['atempo']:.4f}"]
        h_cmd += [
            "-t",
            f"{target_hook_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "128k",
            str(hook_norm),
        ]
        _run_ffmpeg(h_cmd, timeout=180, label="Hook encode")

        hook_norm_info = _probe_media(hook_norm)
        hook_actual_dur = max(0.3, float(hook_norm_info.get("duration_sec") or target_hook_dur))

        # 2. Optional B-Roll Segment + Spoken Neural Spanish CTA + xfade/concat
        broll_p = Path(broll_path) if broll_path is not None else None
        broll_info = _probe_media(broll_p) if (broll_p is not None and broll_p.is_file()) else {"ok": False}
        base_mp4 = hook_norm
        b_sec = 0.0
        broll_cta_audio_used = ""
        broll_cta_visual_used = False
        if broll_p is not None and broll_info.get("ok") and broll_info.get("has_video"):
            b_sec = max(1.5, min(8.0, float(broll_sec or 3.5)))
            b_v_parts: list[str] = [
                fp["crop_vf"] if fp else "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                "fps=30,setsar=1",
            ]
            if enable_dynamic_zoom:
                b_v_parts.append(
                    f"scale='trunc(iw*(1.05-0.05*min(1,t/{b_sec:.3f}))/2)*2':"
                    f"'trunc(ih*(1.05-0.05*min(1,t/{b_sec:.3f}))/2)*2':eval=frame:flags=bicubic,"
                    "crop=1080:1920:(iw-1080)/2:(ih-1920)/2"
                )
            if fp:
                b_v_parts.append(fp["vf_grade"])
            b_vf = ",".join(b_v_parts)

            broll_norm = wd / "broll_norm.mp4"
            pink_src = f"anoisesrc=color=pink:amplitude=0.0125:sample_rate=48000:duration={b_sec:.3f},aformat=channel_layouts=stereo"
            cta_audio_p: Path | None = None
            if enable_broll_cta:
                if broll_cta_audio_path is not None and Path(broll_cta_audio_path).is_file():
                    cta_audio_p = Path(broll_cta_audio_path)
                else:
                    cta_audio_p = select_broll_cta_audio(page_key=page_key, seed=out_p.stem, cta_dir=cta_dir)

            broll_encoded = False
            if cta_audio_p is not None:
                _notify(progress_cb, f"Splicing {b_sec:.1f}s B-roll with spoken Spanish CTA ({cta_audio_p.name})...")
                cta_info = _probe_media(cta_audio_p)
                cta_dur = float(cta_info.get("duration_sec") or 2.6) if cta_info.get("ok") else 2.6
                delay_ms = min(220, int(max(0.0, (b_sec - cta_dur) * 350.0)))
                fade_st = max(0.2, b_sec - 0.12)
                mix_fc = (
                    f"[1:a]aresample=48000,aformat=channel_layouts=stereo,"
                    f"adelay={delay_ms}|{delay_ms},apad=whole_dur={b_sec:.3f},"
                    f"atrim=0:{b_sec:.3f},afade=t=out:st={fade_st:.3f}:d=0.12[cta];"
                    f"[2:a]atrim=0:{b_sec:.3f}[bed];"
                    f"[cta][bed]amix=inputs=2:duration=first:normalize=0[ba]"
                )
                try:
                    _run_ffmpeg(
                        [
                            ffmpeg, "-y",
                            "-t", f"{b_sec:.3f}", "-i", str(broll_p),
                            "-i", str(cta_audio_p),
                            "-f", "lavfi", "-t", f"{b_sec:.3f}", "-i", pink_src,
                            "-filter_complex", mix_fc,
                            "-map", "0:v:0", "-map", "[ba]",
                            "-vf", b_vf,
                            "-t", f"{b_sec:.3f}",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                            str(broll_norm),
                        ],
                        timeout=180,
                        label="B-roll spoken CTA encode",
                    )
                    broll_encoded = True
                    broll_cta_audio_used = cta_audio_p.name
                except Exception:
                    broll_encoded = False

            if not broll_encoded:
                _notify(progress_cb, f"Splicing {b_sec:.1f}s B-roll with pull-out & room tone...")
                try:
                    _run_ffmpeg(
                        [
                            ffmpeg, "-y",
                            "-t", f"{b_sec:.3f}", "-i", str(broll_p),
                            "-f", "lavfi", "-t", f"{b_sec:.3f}", "-i", pink_src,
                            "-map", "0:v:0", "-map", "1:a:0",
                            "-vf", b_vf,
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                            "-shortest", str(broll_norm),
                        ],
                        timeout=180,
                        label="B-roll pink encode",
                    )
                except Exception:
                    _run_ffmpeg(
                        [
                            ffmpeg, "-y",
                            "-t", f"{b_sec:.3f}", "-i", str(broll_p),
                            "-f", "lavfi", "-t", f"{b_sec:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                            "-map", "0:v:0", "-map", "1:a:0",
                            "-vf", b_vf,
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                            "-shortest", str(broll_norm),
                        ],
                        timeout=180,
                        label="B-roll fallback encode",
                    )

            joined_mp4 = wd / "joined_base.mp4"
            joined_ok = False
            if hook_actual_dur > 0.7 and b_sec > 0.7:
                offset = max(0.1, hook_actual_dur - 0.25)
                try:
                    _run_ffmpeg(
                        [
                            ffmpeg, "-y",
                            "-i", str(hook_norm),
                            "-i", str(broll_norm),
                            "-filter_complex",
                            f"[0:v][1:v]xfade=transition=fade:duration=0.25:offset={offset:.3f}[vx];"
                            "[0:a][1:a]acrossfade=d=0.25[ax]",
                            "-map", "[vx]", "-map", "[ax]",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                            str(joined_mp4),
                        ],
                        timeout=180,
                        label="Hook+Broll xfade",
                    )
                    joined_ok = True
                except Exception:
                    joined_ok = False
            if not joined_ok:
                concat_txt = wd / "concat.txt"
                concat_txt.write_text(f"file '{hook_norm}'\nfile '{broll_norm}'\n", encoding="utf-8")
                _run_ffmpeg(
                    [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(joined_mp4)],
                    timeout=90,
                    label="Hook+Broll concat",
                )
            base_mp4 = joined_mp4

        base_info = _probe_media(base_mp4)
        base_dur = max(0.3, float(base_info.get("duration_sec") or hook_actual_dur))

        # 3. Build Overlays (Karaoke / Captions + Comment Bubble + Callout Badge)
        overlays: list[dict[str, Any]] = []
        words: list[dict[str, Any]] = []
        karaoke_frames: list[dict[str, Any]] = []

        if enable_karaoke and (script_text or "").strip():
            _notify(progress_cb, "Aligning words & rendering face-safe karaoke PNGs...")
            align_src = audio_ovr_p if audio_ovr_p is not None else hook_norm
            words = align_words_to_audio(script_text, align_src, duration_sec=hook_actual_dur)
            karaoke_frames = build_karaoke_frames(words, y_top=y_top, workdir=wd / "karaoke")
            overlays.extend(karaoke_frames)
        elif captions:
            _notify(progress_cb, "Rendering caption beat PNGs...")
            cap_dir = wd / "captions"
            cap_dir.mkdir(parents=True, exist_ok=True)
            for idx, cap in enumerate(captions[:MAX_KARAOKE_FRAMES]):
                txt = str(cap.get("text") or "").strip()
                if not txt:
                    continue
                s_t = max(0.0, float(cap.get("start") or 0.0))
                e_t = max(s_t + 0.1, float(cap.get("end") or (s_t + 1.5)))
                png_p = cap_dir / f"cap_{idx:03d}.png"
                _render_caption_beat_png(txt, str(cap.get("highlight") or ""), y_top=y_top, out_png=png_p)
                overlays.append({"out_png": str(png_p), "start": s_t, "end": e_t})

        has_comment_bubble = False
        if isinstance(comment_bubble, dict):
            q_txt = str(comment_bubble.get("question") or comment_bubble.get("text") or "").strip()
            a_txt = str(comment_bubble.get("author") or "Seguidora").strip()
            if q_txt:
                cb_png = wd / "comment_bubble.png"
                render_comment_bubble_png(a_txt, q_txt, cb_png, page_key=page_key)
                cb_end = min(2.75, base_dur)
                if cb_end > 0.16:
                    overlays.append({"out_png": str(cb_png), "start": 0.15, "end": round(cb_end, 3)})
                    has_comment_bubble = True

        clean_badge = (callout_badge or "").strip()
        if clean_badge:
            badge_png = wd / "callout_badge.png"
            render_callout_badge_png(clean_badge, badge_png)
            badge_span = min(3.5, b_sec if b_sec > 0 else 3.5)
            badge_start = max(0.0, base_dur - badge_span)
            overlays.append({"out_png": str(badge_png), "start": round(badge_start, 3), "end": round(base_dur, 3)})

        if enable_broll_cta and b_sec > 0.0:
            cta_png = wd / "bio_cta_card.png"
            render_bio_cta_card_png(cta_png, page_key=page_key)
            cta_start = max(0.0, base_dur - b_sec + 0.15)
            if base_dur > cta_start + 0.1:
                overlays.append({"out_png": str(cta_png), "start": round(cta_start, 3), "end": round(base_dur, 3)})
                broll_cta_visual_used = True

        # 4. Single-pass FFmpeg composite + EBU R128 -14 LUFS loudness mastering
        _notify(progress_cb, "Compositing overlays & mastering -14 LUFS audio...")
        cmd = [ffmpeg, "-y", "-i", str(base_mp4)]
        for ov in overlays:
            cmd += ["-i", ov["out_png"]]

        fg_parts: list[str] = []
        v_map = "0:v"
        if overlays:
            prev = "[0:v]"
            for idx, ov in enumerate(overlays, 1):
                nxt = f"[v{idx}]" if idx < len(overlays) else "[vout]"
                fg_parts.append(
                    f"{prev}[{idx}:v]overlay=0:0:enable='between(t,{ov['start']:.3f},{ov['end']:.3f})'{nxt}"
                )
                prev = nxt
            v_map = "[vout]"

        a_map = "0:a?"
        if normalize_audio and base_info.get("has_audio"):
            if fg_parts:
                fg_parts.append("[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
                a_map = "[aout]"
            else:
                cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]

        if fg_parts:
            cmd += ["-filter_complex", ";".join(fg_parts)]

        cmd += [
            "-map", v_map,
            "-map", a_map,
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "21",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-ar", "48000",
            "-ac", "2",
            "-b:a", "128k",
            "-map_metadata", "-1",
            "-movflags", "+faststart",
            str(out_p),
        ]
        _run_ffmpeg(cmd, timeout=240, label="Final composite")

    out_info = _probe_media(out_p)
    return {
        "ok": bool(out_info.get("ok")),
        "output_path": str(out_p),
        "face_safe": face_info,
        "word_count": len(words),
        "karaoke_frames": len(karaoke_frames),
        "comment_bubble": has_comment_bubble,
        "callout_badge": clean_badge,
        "broll_cta_audio": broll_cta_audio_used,
        "broll_cta_visual": broll_cta_visual_used,
        "fingerprint": fp,
        "duration_sec": out_info.get("duration_sec", 0.0),
        "size_mb": out_info.get("size_mb", 0.0),
    }
