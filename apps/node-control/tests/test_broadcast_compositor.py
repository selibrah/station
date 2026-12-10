#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except ImportError:  # pragma: no cover - Termux / bare stdlib Python
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    HAS_PIL = False

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import broadcast_compositor as bc  # noqa: E402
import node_platform  # noqa: E402


def _make_synthetic_video(
    out_path: Path,
    *,
    duration: float = 3.0,
    with_audio: bool = True,
    with_skin_face: bool = False,
    audio_expr: str = "sine=f=440:r=48000",
) -> None:
    ffmpeg = node_platform.find_ffmpeg()
    if with_skin_face:
        bg_png = out_path.with_suffix(".bg.png")
        img = Image.new("RGB", (1080, 1920), (22, 30, 48))
        draw = ImageDraw.Draw(img)
        # Warm skin-tone oval in upper-center speaker zone (y=300..960 -> 135x240 y=37..120)
        draw.ellipse((320, 300, 760, 960), fill=(212, 162, 132))
        img.save(bg_png)
        cmd = [
            ffmpeg, "-y",
            "-loop", "1", "-t", f"{duration:.2f}", "-i", str(bg_png),
        ]
    else:
        cmd = [
            ffmpeg, "-y",
            "-f", "lavfi", "-i", f"color=c=0x162032:s=1080x1920:r=30:d={duration:.2f}",
        ]

    if with_audio:
        cmd += ["-f", "lavfi", "-t", f"{duration:.2f}", "-i", audio_expr]
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-ar", "48000", "-ac", "2"]

    cmd += [
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}", str(out_path),
    ]
    subprocess.run(cmd, capture_output=True, check=True)


@unittest.skipUnless(HAS_PIL, "Pillow (PIL) not installed in this Python runtime")
class TestBroadcastCompositor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="test_bc_")
        self.wd = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_detect_face_safe_default_and_pillow_and_cv2(self) -> None:
        # 1. Blank background -> safe_default
        blank_vid = self.wd / "blank.mp4"
        _make_synthetic_video(blank_vid, duration=1.5, with_audio=False, with_skin_face=False)
        with mock.patch.object(bc, "_CV2", None):
            res_blank = bc.detect_face_safe_y(blank_vid)
        self.assertEqual(res_blank["method"], "safe_default")
        self.assertEqual(res_blank["y_top"], 1220)
        self.assertGreaterEqual(res_blank["y_top"], 1160)
        self.assertLessEqual(res_blank["y_top"], 1340)

        # 2. Pure Pillow skin fallback (no numpy/cv2)
        face_vid = self.wd / "face.mp4"
        _make_synthetic_video(face_vid, duration=1.5, with_audio=False, with_skin_face=True)
        with mock.patch.object(bc, "_CV2", None):
            res_skin = bc.detect_face_safe_y(face_vid)
        self.assertEqual(res_skin["method"], "pillow_skin")
        self.assertGreater(res_skin["chin_y"], 500)
        self.assertGreater(res_skin["confidence"], 0.4)
        self.assertGreaterEqual(res_skin["y_top"], 1160)
        self.assertLessEqual(res_skin["y_top"], 1340)

        # 3. cv2 Haar Cascade path (simulated bbox on 270x480 frame -> chin at y+h=310 -> 1240 -> 1325)
        fake_cv2 = mock.MagicMock()
        fake_cv2.data.haarcascades = ""
        fake_clf = mock.MagicMock()
        fake_clf.empty.return_value = False
        fake_clf.detectMultiScale.return_value = [(70, 180, 100, 130)]
        fake_cv2.CascadeClassifier.return_value = fake_clf
        fake_cv2.imread.return_value = object()
        fake_cv2.cvtColor.return_value = object()
        with mock.patch.object(bc, "_CV2", fake_cv2):
            res_cv = bc.detect_face_safe_y(face_vid)
        self.assertEqual(res_cv["method"], "cv2_haar")
        self.assertEqual(res_cv["chin_y"], 1240)
        self.assertEqual(res_cv["y_top"], 1325)
        self.assertGreaterEqual(res_cv["y_top"], 1160)
        self.assertLessEqual(res_cv["y_top"], 1340)

    def test_align_words_highlights_and_monotonic(self) -> None:
        script = (
            "En Costco pagas $100 por 2 frascos de berberina con canela, "
            "0% azúcar y sin pastillas para tu cena."
        )
        with mock.patch.object(bc, "_find_whisper_cli", return_value=""):
            words = bc.align_words_to_audio(script, None, duration_sec=6.0)

        self.assertGreater(len(words), 10)
        by_word = {w["word"].strip(",."): w["highlight_kind"] for w in words}
        self.assertEqual(by_word["Costco"], "gold")
        self.assertEqual(by_word["$100"], "gold")
        self.assertEqual(by_word["2"], "gold")
        self.assertEqual(by_word["0%"], "gold")
        self.assertEqual(by_word["berberina"], "cyan")
        self.assertEqual(by_word["canela"], "cyan")
        self.assertEqual(by_word["azúcar"], "cyan")
        self.assertEqual(by_word["pastillas"], "cyan")
        self.assertEqual(by_word["cena"], "cyan")
        self.assertEqual(by_word["por"], "none")

        prev_end = 0.0
        for w in words:
            self.assertGreater(w["end"], w["start"])
            self.assertGreaterEqual(w["start"], prev_end)
            prev_end = w["end"]

    def test_align_words_audio_envelope_and_whisper_parser(self) -> None:
        # Audio envelope with 0.5s leading silence + 1.5s tone + 0.5s trailing silence
        env_vid = self.wd / "envelope.mp4"
        ffmpeg = node_platform.find_ffmpeg()
        subprocess.run(
            [
                ffmpeg, "-y",
                "-f", "lavfi", "-i", "color=c=black:s=360x640:r=30:d=2.5",
                "-f", "lavfi", "-i", "aevalsrc=0:s=48000:d=0.5[s1];sine=f=440:r=48000:d=1.5[t1];aevalsrc=0:s=48000:d=0.5[s2];[s1][t1][s2]concat=n=3:v=0:a=1",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(env_vid),
            ],
            capture_output=True,
            check=True,
        )
        with mock.patch.object(bc, "_find_whisper_cli", return_value=""):
            words = bc.align_words_to_audio("Gomitas sin antojos hoy.", env_vid)
        self.assertEqual(len(words), 4)
        self.assertGreaterEqual(words[0]["start"], 0.35)
        self.assertLessEqual(words[-1]["end"], 2.15)

        # Whisper JSON subword token parser check
        wh_json = self.wd / "wh.json"
        wh_json.write_text(
            json.dumps({
                "transcription": [
                    {"tokens": [{"text": "[_BEG_]", "offsets": {"from": 0, "to": 0}}]},
                    {"tokens": [{"text": " Ho", "offsets": {"from": 150, "to": 260}}]},
                    {"tokens": [{"text": "la", "offsets": {"from": 260, "to": 420}}]},
                    {"tokens": [{"text": " mundo", "offsets": {"from": 460, "to": 890}}]},
                ]
            }),
            encoding="utf-8",
        )
        parsed = bc._parse_whisper_json_words(wh_json)
        self.assertEqual([p["word"] for p in parsed], ["Hola", "mundo"])
        self.assertAlmostEqual(parsed[0]["start"], 0.15, places=2)
        self.assertAlmostEqual(parsed[0]["end"], 0.42, places=2)

    def test_build_karaoke_frames_and_cap_36(self) -> None:
        with mock.patch.object(bc, "_find_whisper_cli", return_value=""):
            words = bc.align_words_to_audio("En Walmart $120 cuesta, nuestras gomitas de berberina.", None, duration_sec=4.0)
        frames = bc.build_karaoke_frames(words, y_top=1240, workdir=self.wd / "kf")
        self.assertEqual(len(frames), len(words))

        prev_end = 0.0
        for f in frames:
            p = Path(f["out_png"])
            self.assertTrue(p.is_file())
            with Image.open(p) as im:
                self.assertEqual(im.size, (1080, 1920))
                self.assertEqual(im.mode, "RGBA")
                alpha_max = im.getchannel("A").getextrema()[1]
                self.assertGreater(alpha_max, 200)
            self.assertGreater(f["end"], f["start"])
            self.assertGreaterEqual(f["start"], prev_end)
            prev_end = f["end"]

        # Verify <= 36 frame cap on long 50-word scripts
        long_script = " ".join(f"palabra{i}" for i in range(50))
        with mock.patch.object(bc, "_find_whisper_cli", return_value=""):
            long_words = bc.align_words_to_audio(long_script, None, duration_sec=16.0)
        long_frames = bc.build_karaoke_frames(long_words, y_top=1220, workdir=self.wd / "kf_long")
        self.assertLessEqual(len(long_frames), 36)
        self.assertGreater(len(long_frames), 10)

    def test_render_comment_bubble_and_callout_badge(self) -> None:
        cb_png = self.wd / "bubble.png"
        out_cb = bc.render_comment_bubble_png(
            "María López",
            "¿Estas gomitas de berberina ayudan con los antojos después de la cena?",
            cb_png,
            page_key="sofia",
        )
        self.assertTrue(out_cb.is_file())
        with Image.open(out_cb) as im:
            self.assertEqual(im.size, (1080, 1920))
            self.assertEqual(im.mode, "RGBA")
            top_alpha = im.crop((100, 200, 980, 460)).getchannel("A").getextrema()[1]
            bot_alpha = im.crop((0, 1100, 1080, 1920)).getchannel("A").getextrema()[1]
            self.assertGreater(top_alpha, 200)
            self.assertEqual(bot_alpha, 0)

        badge_png = self.wd / "badge.png"
        out_badge = bc.render_callout_badge_png("Rootation · 0% Azúcar · Enlace en Bio", badge_png, accent="gold")
        self.assertTrue(out_badge.is_file())
        with Image.open(out_badge) as im:
            self.assertEqual(im.size, (1080, 1920))
            self.assertEqual(im.mode, "RGBA")
            top_alpha = im.crop((50, 220, 1030, 420)).getchannel("A").getextrema()[1]
            self.assertGreater(top_alpha, 200)

    def test_antidup_fingerprint_determinism_and_ranges(self) -> None:
        fp1 = bc.build_antidup_fingerprint("reel_alpha_1")
        fp1_repeat = bc.build_antidup_fingerprint("reel_alpha_1")
        fp2 = bc.build_antidup_fingerprint("reel_beta_2")

        self.assertEqual(fp1, fp1_repeat)
        self.assertNotEqual(fp1["seed_hash"], fp2["seed_hash"])
        self.assertNotEqual(fp1["vf_grade"], fp2["vf_grade"])
        for fp in (fp1, fp2):
            self.assertTrue(-0.014 <= fp["brightness"] <= 0.014)
            self.assertTrue(0.985 <= fp["contrast"] <= 1.018)
            self.assertTrue(0.990 <= fp["saturation"] <= 1.035)
            self.assertTrue(-4 <= fp["crop_dx"] <= 4)
            self.assertTrue(-4 <= fp["crop_dy"] <= 4)
            self.assertTrue(0.993 <= fp["atempo"] <= 1.008)
            self.assertTrue(1 <= fp["noise_seed"] <= 99999)
            self.assertIn("eq=brightness=", fp["vf_grade"])

    def test_compose_broadcast_reel_end_to_end(self) -> None:
        hook_vid = self.wd / "hook.mp4"
        broll_vid = self.wd / "broll.mp4"
        out_mp4 = self.wd / "final_reel.mp4"
        _make_synthetic_video(hook_vid, duration=3.0, with_audio=True, with_skin_face=True)
        _make_synthetic_video(broll_vid, duration=2.0, with_audio=False, with_skin_face=False)

        stages: list[str] = []
        with mock.patch.object(bc, "_CV2", None), mock.patch.object(bc, "_find_whisper_cli", return_value=""):
            res = bc.compose_broadcast_reel(
                hook_path=hook_vid,
                broll_path=broll_vid,
                broll_sec=2.0,
                output_path=out_mp4,
                script_text="En Costco cuesta $100, pero nuestras gomitas tienen 0% azúcar.",
                page_key="sofia",
                comment_bubble={"author": "Ana", "question": "¿Sirven para los antojos después de la cena?"},
                callout_badge="ENLACE EN PERFIL · 100% NATURAL",
                enable_karaoke=True,
                enable_face_safe=True,
                enable_dynamic_zoom=True,
                enable_antidup=True,
                normalize_audio=True,
                progress_cb=stages.append,
            )

        self.assertTrue(res["ok"])
        self.assertTrue(out_mp4.is_file())
        self.assertGreater(res["karaoke_frames"], 3)
        self.assertTrue(res["comment_bubble"])
        self.assertEqual(res["callout_badge"], "ENLACE EN PERFIL · 100% NATURAL")
        self.assertIsNotNone(res["fingerprint"])
        self.assertGreaterEqual(res["face_safe"]["y_top"], 1160)
        self.assertLessEqual(res["face_safe"]["y_top"], 1340)
        self.assertGreater(len(stages), 2)

        probe = bc._probe_media(out_mp4)
        self.assertTrue(probe["ok"])
        self.assertEqual(probe["width"], 1080)
        self.assertEqual(probe["height"], 1920)
        self.assertTrue(probe["has_audio"])
        self.assertGreater(probe["duration_sec"], 4.0)

    def test_compose_broadcast_reel_audio_override(self) -> None:
        hook_vid = self.wd / "hook_short.mp4"
        audio_wav = self.wd / "override.wav"
        out_mp4 = self.wd / "override_reel.mp4"
        _make_synthetic_video(hook_vid, duration=1.5, with_audio=False, with_skin_face=False)
        ffmpeg = node_platform.find_ffmpeg()
        subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=f=523:r=48000:d=2.2", "-c:a", "pcm_s16le", str(audio_wav)],
            capture_output=True,
            check=True,
        )
        with mock.patch.object(bc, "_find_whisper_cli", return_value=""):
            res = bc.compose_broadcast_reel(
                hook_path=hook_vid,
                output_path=out_mp4,
                audio_override_path=audio_wav,
                script_text="Gomitas de berberina sin azúcar.",
                enable_face_safe=False,
                enable_dynamic_zoom=False,
                enable_antidup=False,
            )
        self.assertTrue(res["ok"])
        probe = bc._probe_media(out_mp4)
        self.assertEqual(probe["width"], 1080)
        self.assertEqual(probe["height"], 1920)
        self.assertTrue(probe["has_audio"])
        self.assertGreaterEqual(probe["duration_sec"], 1.9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
