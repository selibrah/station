"""Unit & real-FFmpeg tests for Step 0 / Brick #13: Spoken Spanish CTA + Visual Bio-Pointer on 3.5s Jar B-roll."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:  # pragma: no cover - Termux / bare stdlib Python
    Image = None  # type: ignore[assignment]
    HAS_PIL = False

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import broadcast_compositor as bc


def _ffmpeg_bin() -> str:
    return bc._ffmpeg_bin()


def _make_synthetic_clip(out_p: Path, *, duration: float, color: str = "navy", with_audio: bool = True) -> None:
    cmd = [_ffmpeg_bin(), "-y", "-f", "lavfi", "-i", f"color=c={color}:s=540x960:r=30:d={duration:.2f}"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={duration:.2f}"]
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-ac", "2", "-ar", "48000"]
    else:
        cmd += ["-map", "0:v:0"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out_p)]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-200:]


def _mean_volume_db(media_path: Path, *, ss: float, dur: float) -> float:
    res = subprocess.run(
        [
            _ffmpeg_bin(), "-ss", f"{ss:.2f}", "-t", f"{dur:.2f}", "-i", str(media_path),
            "-af", "volumedetect", "-f", "null", "-",
        ],
        capture_output=True, text=True, timeout=30,
    )
    m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", res.stderr)
    return float(m.group(1)) if m else -91.0


@unittest.skipUnless(HAS_PIL, "Pillow (PIL) not installed in this Python runtime")
class TestBrick13SpokenCtaBroll(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.wd = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_all_9_persona_cta_clips_present_and_select_deterministically(self) -> None:
        for pk in ("sofia", "carlos", "lupita"):
            picks = {
                bc.select_broll_cta_audio(page_key=pk, seed=f"reel_{i}")
                for i in range(12)
            }
            self.assertGreaterEqual(len(picks), 2, f"Expected multiple rotating CTA clips for {pk}")
            for p in picks:
                self.assertIsNotNone(p)
                self.assertTrue(p.name.startswith(f"{pk}_cta_"))
                info = bc._probe_media(p)
                self.assertTrue(info["ok"] and info["has_audio"])
                self.assertLessEqual(float(info["duration_sec"]), 3.25)

    def test_02_visual_bio_cta_card_strictly_inside_safe_zones(self) -> None:
        for pk in ("sofia", "carlos", "lupita"):
            out_png = self.wd / f"cta_{pk}.png"
            bc.render_bio_cta_card_png(out_png, page_key=pk)
            with Image.open(out_png) as _raw_im:
                im = _raw_im.convert("RGBA")
            self.assertEqual(im.size, (1080, 1920))
            bbox = im.getbbox()
            self.assertIsNotNone(bbox)
            x1, y1, x2, y2 = bbox
            # Strictly clear of top callout badge (y <= 400), right FB icon column (x >= 960), and bottom bar (y >= 1600)
            self.assertGreaterEqual(y1, 1280)
            self.assertLessEqual(y2, 1590)
            self.assertLessEqual(x2, 955)

    def test_03_broll_spoken_cta_raises_audio_energy_dramatically_over_pink_noise(self) -> None:
        hook_vid = self.wd / "hook.mp4"
        broll_vid = self.wd / "broll_jar.mp4"
        _make_synthetic_clip(hook_vid, duration=2.5, color="darkblue", with_audio=True)
        _make_synthetic_clip(broll_vid, duration=3.5, color="darkred", with_audio=False)

        out_cta = self.wd / "with_cta.mp4"
        res_cta = bc.compose_broadcast_reel(
            hook_path=hook_vid,
            output_path=out_cta,
            script_text="En Costco cuesta cien dólares.",
            broll_path=broll_vid,
            broll_sec=3.5,
            page_key="sofia",
            callout_badge="0% AZÚCAR · AMAZON EE. UU.",
            enable_face_safe=False,
            enable_dynamic_zoom=False,
            enable_broll_cta=True,
        )
        self.assertTrue(res_cta["ok"], res_cta)
        self.assertTrue(res_cta["broll_cta_visual"])
        self.assertTrue(res_cta["broll_cta_audio"].startswith("sofia_cta_"))

        out_silent = self.wd / "without_cta.mp4"
        res_silent = bc.compose_broadcast_reel(
            hook_path=hook_vid,
            output_path=out_silent,
            script_text="En Costco cuesta cien dólares.",
            broll_path=broll_vid,
            broll_sec=3.5,
            page_key="sofia",
            enable_face_safe=False,
            enable_dynamic_zoom=False,
            enable_broll_cta=False,
        )
        self.assertTrue(res_silent["ok"], res_silent)
        self.assertEqual(res_silent["broll_cta_audio"], "")
        self.assertFalse(res_silent["broll_cta_visual"])

        # Measure real audio volume during the final 3.0s B-roll tail
        vol_cta = _mean_volume_db(out_cta, ss=2.7, dur=2.6)
        vol_silent = _mean_volume_db(out_silent, ss=2.7, dur=2.6)
        self.assertGreater(vol_cta, -28.0, f"Expected crisp spoken CTA audio, got {vol_cta} dB")
        self.assertGreater(vol_cta - vol_silent, 10.0, f"Spoken CTA ({vol_cta} dB) did not beat pink noise ({vol_silent} dB)")

    def test_04_missing_cta_dir_falls_back_cleanly_without_crash(self) -> None:
        empty_dir = self.wd / "does_not_exist"
        self.assertIsNone(bc.select_broll_cta_audio(page_key="carlos", cta_dir=empty_dir))

        hook_vid = self.wd / "hook2.mp4"
        broll_vid = self.wd / "broll2.mp4"
        _make_synthetic_clip(hook_vid, duration=1.8, color="black", with_audio=True)
        _make_synthetic_clip(broll_vid, duration=2.0, color="darkgreen", with_audio=False)
        out_fb = self.wd / "fallback_ok.mp4"
        res = bc.compose_broadcast_reel(
            hook_path=hook_vid,
            output_path=out_fb,
            broll_path=broll_vid,
            broll_sec=2.0,
            page_key="carlos",
            enable_face_safe=False,
            enable_dynamic_zoom=False,
            enable_broll_cta=True,
            cta_dir=empty_dir,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["broll_cta_audio"], "")
        self.assertTrue(res["broll_cta_visual"])


if __name__ == "__main__":
    unittest.main()
