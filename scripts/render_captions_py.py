#!/usr/bin/env python3
"""Python + Pillow drop-in replacement for scripts/render_captions_v2.swift.

CLI contract:
  python3 scripts/render_captions_py.py <items.json>
where <items.json> is a JSON list of {"text": str, "highlight": str|None, "out_png": str}.

Renders 1080x1920 RGBA transparent PNGs:
  - Bold font (DejaVuSans-Bold / DroidSans-Bold / macOS Helvetica Neue Bold fallback)
  - font_size = 64, centered wrap within 940px
  - Thick black stroke (stroke_width = 8) + soft drop shadow behind white fill
  - #00F0FF cyan highlight on matching highlight substring (case-insensitive uppercase match)
  - Zero dark pill box
  - Positioned at Y_FROM_BOTTOM = 700 (y_top = 1920 - 700 - text_h) matching render_captions_v2.swift
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, List, Optional, Tuple

W = 1080
H = 1920
FONT_SIZE = 64
MAX_BOX_W = 940
STROKE_WIDTH = 8
LINE_SPACING = 6
Y_FROM_BOTTOM = 700

WHITE_RGBA = (255, 255, 255, 255)
CYAN_RGBA = (0, 240, 255, 255)  # #00F0FF
BLACK_RGBA = (0, 0, 0, 255)
SHADOW_RGBA = (0, 0, 0, 217)  # ~0.85 alpha

FONT_CANDIDATES: List[Tuple[str, int]] = [
    ("/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", 0),
    ("/system/fonts/DroidSans-Bold.ttf", 0),
    ("/system/fonts/Roboto-Bold.ttf", 0),
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),  # Bold face on macOS
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial Black.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 1),
    ("DejaVuSans-Bold.ttf", 0),
    ("DroidSans-Bold.ttf", 0),
]


def _maybe_reexec_with_pil() -> None:
    try:
        import PIL  # noqa: F401
        return
    except ImportError:
        pass
    for cand in (
        Path.home() / "video-ai" / "bin" / "python3",
        Path("/Users/rocket/video-ai/bin/python3"),
        Path("/opt/homebrew/bin/python3"),
    ):
        if cand.exists() and str(cand) != sys.executable:
            os.execv(str(cand), [str(cand), *sys.argv])


def load_bold_font(size: int = FONT_SIZE):
    from PIL import ImageFont

    for path_str, idx in FONT_CANDIDATES:
        p = Path(path_str)
        if p.is_absolute() and not p.exists():
            continue
        try:
            return ImageFont.truetype(str(p), size=size, index=idx)
        except Exception:
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_width(draw: Any, text: str, font: Any) -> float:
    if not text:
        return 0.0
    if hasattr(draw, "textlength"):
        return float(draw.textlength(text, font=font))
    bbox = draw.textbbox((0, 0), text, font=font)
    return float(bbox[2] - bbox[0])


def _wrap_lines_with_offsets(draw: Any, display_text: str, font: Any, max_w: int) -> List[Tuple[str, int, int]]:
    """Wrap display_text into lines within max_w, preserving exact character offsets into display_text."""
    lines: List[Tuple[str, int, int]] = []
    pos = 0
    for raw_para in display_text.split("\n"):
        para_start = pos
        words = raw_para.split(" ")
        cur_line = ""
        cur_start = para_start
        cursor = para_start
        for wi, word in enumerate(words):
            sep = " " if wi > 0 else ""
            cand = (cur_line + " " + word) if cur_line else word
            if cur_line and _text_width(draw, cand, font) > max_w:
                lines.append((cur_line, cur_start, cur_start + len(cur_line)))
                cur_line = word
                cur_start = cursor + len(sep)
            else:
                if not cur_line:
                    cur_start = cursor + len(sep)
                cur_line = cand
            cursor += len(sep) + len(word)
        lines.append((cur_line, cur_start, cur_start + len(cur_line)))
        pos += len(raw_para) + 1
    return lines


def _line_height(draw: Any, font: Any) -> int:
    bbox = draw.textbbox((0, 0), "ÁÉÍÓÚÑgy", font=font)
    return max(1, int(bbox[3] - bbox[1]))


def render_caption_png(text: str, highlight: Optional[str], out_png: str) -> Path:
    from PIL import Image, ImageDraw, ImageFilter

    display = (text or "").upper()
    hl = (highlight or "").upper().strip()
    hl_start = display.find(hl) if hl else -1
    hl_end = (hl_start + len(hl)) if hl_start >= 0 else -1

    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    stroke_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fill_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    probe_draw = ImageDraw.Draw(img)
    shadow_draw = ImageDraw.Draw(shadow_layer)
    stroke_draw = ImageDraw.Draw(stroke_layer)
    fill_draw = ImageDraw.Draw(fill_layer)
    font = load_bold_font(FONT_SIZE)

    lines = _wrap_lines_with_offsets(probe_draw, display, font, MAX_BOX_W)
    lh = _line_height(probe_draw, font)
    step_y = lh + LINE_SPACING
    text_h = len(lines) * lh + max(0, len(lines) - 1) * LINE_SPACING + 16
    y_top = H - Y_FROM_BOTTOM - text_h

    for li, (line_str, l_start, l_end) in enumerate(lines):
        if not line_str:
            continue
        lw = _text_width(probe_draw, line_str, font)
        x_start = (W - lw) / 2.0
        y = y_top + li * step_y

        # 1. Soft drop shadow behind stroke
        shadow_draw.text(
            (x_start, y + 4),
            line_str,
            font=font,
            fill=SHADOW_RGBA,
            stroke_width=STROKE_WIDTH,
            stroke_fill=SHADOW_RGBA,
        )

        # 2. Thick solid black outline behind fill
        stroke_draw.text(
            (x_start, y),
            line_str,
            font=font,
            fill=BLACK_RGBA,
            stroke_width=STROKE_WIDTH,
            stroke_fill=BLACK_RGBA,
        )

        # 3. Crisp fill with optional cyan highlight substring
        if hl_start >= 0 and hl_end > l_start and hl_start < l_end:
            s0 = max(0, hl_start - l_start)
            s1 = min(len(line_str), hl_end - l_start)
            pre = line_str[:s0]
            mid = line_str[s0:s1]
            post = line_str[s1:]
            cx = x_start
            if pre:
                fill_draw.text((cx, y), pre, font=font, fill=WHITE_RGBA)
                cx += _text_width(probe_draw, pre, font)
            if mid:
                fill_draw.text((cx, y), mid, font=font, fill=CYAN_RGBA)
                cx += _text_width(probe_draw, mid, font)
            if post:
                fill_draw.text((cx, y), post, font=font, fill=WHITE_RGBA)
        else:
            fill_draw.text((x_start, y), line_str, font=font, fill=WHITE_RGBA)

    shadow_blur = shadow_layer.filter(ImageFilter.GaussianBlur(radius=4))
    img = Image.alpha_composite(img, shadow_blur)
    img = Image.alpha_composite(img, stroke_layer)
    img = Image.alpha_composite(img, fill_layer)

    out_path = Path(out_png)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path), format="PNG")
    return out_path


def render_items(items: List[dict]) -> List[Path]:
    out_paths: List[Path] = []
    for item in items:
        out_paths.append(
            render_caption_png(
                str(item.get("text") or ""),
                item.get("highlight"),
                str(item["out_png"]),
            )
        )
    return out_paths


def main(argv: Optional[List[str]] = None) -> int:
    _maybe_reexec_with_pil()
    args = sys.argv[1:] if argv is None else argv
    if not args:
        sys.stderr.write("Usage: python3 scripts/render_captions_py.py <items.json>\n")
        return 1
    items = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    render_items(items)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
