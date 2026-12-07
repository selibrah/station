import json
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = NODE_CONTROL_DIR.parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (str(NODE_CONTROL_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import block6_factory  # noqa: E402
import block7_publisher  # noqa: E402
import block9_strategist  # noqa: E402
import lipsync_cloner  # noqa: E402
import mac_lipsync_studio  # noqa: E402


class _FakeHTTPResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestLipsyncCloner(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.orig_attrs: list[tuple[object, str, object]] = []
        self._patch(lipsync_cloner, "ROOTATION_DIR", self.root / "rootation")
        self._patch(lipsync_cloner, "READY_DIR", self.root / "rootation" / "ready_to_post")
        self._patch(lipsync_cloner, "ARCHIVE_DIR", self.root / "rootation" / "archive_reels")
        self._patch(lipsync_cloner, "GENERATED_DIR", self.root / "rootation" / "generated")
        self._patch(lipsync_cloner, "ASSETS_DIR", self.root / "rootation" / "assets")
        self._patch(lipsync_cloner, "DOWNLOADS_DIR", self.root / "downloads")
        self._patch(block6_factory, "THUMB_DIR", self.root / "thumbs")
        for d in (
            lipsync_cloner.READY_DIR,
            lipsync_cloner.ARCHIVE_DIR,
            lipsync_cloner.GENERATED_DIR,
            lipsync_cloner.ASSETS_DIR,
            lipsync_cloner.DOWNLOADS_DIR,
        ):
            d.mkdir(parents=True, exist_ok=True)
        with lipsync_cloner._CLONE_LOCK:
            lipsync_cloner._CLONE_JOB.update({
                "running": False,
                "state": "idle",
                "stage": "",
                "outputs": [],
                "error": "",
            })

    def tearDown(self) -> None:
        for obj, attr, old in reversed(self.orig_attrs):
            setattr(obj, attr, old)
        self.tmp.cleanup()

    def _patch(self, obj: object, attr: str, value: object) -> None:
        self.orig_attrs.append((obj, attr, getattr(obj, attr)))
        setattr(obj, attr, value)

    def test_persona_voices_registry(self) -> None:
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["sofia"]["es-US"], "es-US-PalomaNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["sofia"]["es-US_fallback"], "es-MX-DaliaNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["sofia"]["en-US"], "en-US-JennyNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["sofia"]["rate"], "+4%")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["sofia"]["pitch"], "+0Hz")

        self.assertEqual(lipsync_cloner.PERSONA_VOICES["carlos"]["es-US"], "es-US-AlonsoNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["carlos"]["es-US_fallback"], "es-MX-JorgeNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["carlos"]["en-US"], "en-US-GuyNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["carlos"]["rate"], "+2%")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["carlos"]["pitch"], "-2Hz")

        self.assertEqual(lipsync_cloner.PERSONA_VOICES["lupita"]["es-US"], "es-MX-CarlotaNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["lupita"]["es-US_fallback"], "es-MX-BeatrizNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["lupita"]["en-US"], "en-US-AriaNeural")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["lupita"]["rate"], "+6%")
        self.assertEqual(lipsync_cloner.PERSONA_VOICES["lupita"]["pitch"], "-4Hz")

    def test_generate_clone_scripts_all_personas_and_langs_compliant(self) -> None:
        required_keys = {
            "variant_idx", "angle", "spoken_script", "comment_author",
            "comment_question", "callout_badge", "caption", "target_lang",
        }
        with mock.patch.object(
            block9_strategist,
            "mine_live_objections",
            return_value={"top_objections": [{"label": "Sugar Concern", "hook_angle": "0g Sugar"}]},
        ):
            for pk in ("sofia", "carlos", "lupita"):
                for lang in ("es-US", "en-US"):
                    variants = lipsync_cloner.generate_clone_scripts(
                        page_key=pk, count=10, target_lang=lang, source_angle="Costco Swap", use_ai=False
                    )
                    self.assertEqual(len(variants), 10, f"Expected 10 variants for {pk}/{lang}")
                    seen_spoken = set()
                    for idx, v in enumerate(variants, 1):
                        self.assertEqual(v["variant_idx"], idx)
                        self.assertEqual(v["target_lang"], lang)
                        self.assertTrue(required_keys.issubset(v.keys()))
                        wc = lipsync_cloner._count_words(v["spoken_script"])
                        self.assertTrue(14 <= wc <= 19, f"{pk}/{lang} #{idx} word count {wc}: {v['spoken_script']}")
                        ok, errs = lipsync_cloner._lint_variant(v, strict_word_range=True)
                        self.assertTrue(ok, f"{pk}/{lang} #{idx} failed lint: {errs}")
                        self.assertIn("#ad", v["caption"].lower())
                        self.assertNotIn("http", v["caption"].lower())
                        self.assertNotIn(v["spoken_script"], seen_spoken)
                        seen_spoken.add(v["spoken_script"])

    def test_generate_clone_scripts_filters_noncompliant_ai_and_backfills(self) -> None:
        ai_payload = {
            "ok": True,
            "text": json.dumps([
                {
                    "angle": "Bad Medical",
                    "spoken_script": "Amiga esto cura la diabetes rápido con dos gomitas al día sin azúcar link en mi bio.",
                    "comment_author": "Ana",
                    "comment_question": "¿Sirve para diabetes?",
                    "callout_badge": "BAD",
                    "caption": "Cura diabetes https://evil.test #ad",
                },
                {
                    "angle": "Bad DM Spam",
                    "spoken_script": "Amiga comenta precio para mandarte el enlace privado por mensaje hoy mismo sobre estas dos gomitas.",
                    "comment_author": "Luz",
                    "comment_question": "¿Precio?",
                    "callout_badge": "BAD",
                    "caption": "Comenta link #ad",
                },
                {
                    "angle": "AI Costco Smart Swap",
                    "spoken_script": "Amiga dejé de gastar cien dólares en cuatro frascos de Costco por estas dos gomitas sin azúcar en bio.",
                    "comment_author": "Eli M.",
                    "comment_question": "¿Reemplaza cuatro botes?",
                    "callout_badge": "AI COSTCO SWAP",
                    "caption": "Ahorra en tu despensa con dos gomitas diarias Rootation sin azúcar. Enlace en mi bio #ad",
                },
            ]),
        }
        with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResp(ai_payload)):
            out = lipsync_cloner.generate_clone_scripts(
                page_key="sofia", count=5, target_lang="es-US", use_ai=True
            )
        self.assertEqual(len(out), 5)
        angles = [x["angle"] for x in out]
        self.assertIn("AI Costco Smart Swap", angles)
        self.assertNotIn("Bad Medical", angles)
        self.assertNotIn("Bad DM Spam", angles)

    def test_synthesize_persona_tts_edge_and_passthrough(self) -> None:
        out_wav = self.root / "voice.wav"

        def _fake_subproc(cmd, **kwargs):
            # Detect edge-tts call vs ffmpeg call
            if "--write-media" in cmd:
                mp3 = Path(cmd[cmd.index("--write-media") + 1])
                mp3.write_bytes(b"ID3" + b"\x00" * 512)
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd and "-c:a" in cmd:
                Path(cmd[-1]).write_bytes(b"RIFF" + b"\x00" * 512)
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return subprocess.CompletedProcess(cmd, 0, "8.4\n", "")

        with mock.patch.object(lipsync_cloner, "_find_edge_tts_cli", return_value="/mock/edge-tts"), \
             mock.patch("subprocess.run", side_effect=_fake_subproc):
            res = lipsync_cloner.synthesize_persona_tts(
                "Hola amiga mira mi bio", out_wav, page_key="sofia", lang="es-US", backend="auto"
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["backend"], "edge-tts")
        self.assertEqual(res["voice"], "es-US-PalomaNeural")
        self.assertEqual(res["wav_path"], str(out_wav))
        self.assertAlmostEqual(res["duration_sec"], 8.4)

        # Passthrough fallback
        res_pt = lipsync_cloner.synthesize_persona_tts(
            "Hola", self.root / "unused.wav", page_key="carlos", lang="en-US", backend="passthrough"
        )
        self.assertTrue(res_pt["ok"])
        self.assertEqual(res_pt["backend"], "original_audio")
        self.assertEqual(res_pt["voice"], "en-US-GuyNeural")

        # Auto cascade falls back to original_audio when no TTS backends exist
        with mock.patch.object(lipsync_cloner, "_try_edge_tts", return_value=(False, "v", "no edge")), \
             mock.patch.object(lipsync_cloner, "_try_gemini_tts", return_value=(False, "v", "no gem")), \
             mock.patch.object(lipsync_cloner, "_try_mac_say", return_value=(False, "v", "no say")):
            res_auto_fb = lipsync_cloner.synthesize_persona_tts(
                "Hola", self.root / "missing.wav", page_key="lupita", lang="es-US", backend="auto"
            )
        self.assertTrue(res_auto_fb["ok"])
        self.assertEqual(res_auto_fb["backend"], "original_audio")

    def test_extract_persona_voice_ref(self) -> None:
        missing = lipsync_cloner.extract_persona_voice_ref(self.root / "nope.mp4", "sofia")
        self.assertIsNone(missing)

        src = self.root / "winner.mp4"
        src.write_bytes(b"fake_mp4")

        def _fake_ff(cmd, **kwargs):
            Path(cmd[-1]).write_bytes(b"RIFF" + b"\x00" * 1024)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch("subprocess.run", side_effect=_fake_ff):
            ref = lipsync_cloner.extract_persona_voice_ref(src, "lupita")
        self.assertIsNotNone(ref)
        self.assertEqual(ref, lipsync_cloner.ROOTATION_DIR / "voice_refs" / "lupita_ref.wav")
        self.assertTrue(ref.exists())

    def test_apply_lipsync_broll_remaster_real_or_mocked_ffmpeg(self) -> None:
        src = self.root / "src_hook.mp4"
        broll = lipsync_cloner.ASSETS_DIR / "IMG_6046.MOV"
        wav = self.root / "tts.wav"
        out = self.root / "out_synced.mp4"

        ff = lipsync_cloner._ffmpeg_bin()
        if ff and Path(ff).exists():
            # Real FFmpeg end-to-end verification on tiny synthetic 9:16 assets
            subprocess.run(
                [ff, "-y", "-f", "lavfi", "-i", "color=c=blue:s=540x960:d=2.5",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2.5",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)],
                check=True, capture_output=True,
            )
            subprocess.run(
                [ff, "-y", "-f", "lavfi", "-i", "color=c=darkred:s=540x960:d=2.5",
                 "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(broll)],
                check=True, capture_output=True,
            )
            subprocess.run(
                [ff, "-y", "-f", "lavfi", "-i", "sine=frequency=520:duration=7.5",
                 "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(wav)],
                check=True, capture_output=True,
            )
            res = lipsync_cloner.apply_lipsync(src, wav, out, mode="broll_remaster", broll_path=broll)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["mode"], "broll_voiceover_remaster")
            self.assertEqual(res["used_broll"], "IMG_6046.MOV")
            self.assertTrue(out.exists())
            info = block6_factory.probe_media(out)
            self.assertEqual(info["width"], 1080)
            self.assertEqual(info["height"], 1920)
            self.assertTrue(info["has_audio"])
            self.assertGreaterEqual(info["duration_sec"], 7.0)
        else:
            src.write_bytes(b"mp4")
            wav.write_bytes(b"RIFF" + b"\x00" * 512)

            def _fake_run(cmd, **kwargs):
                Path(cmd[-1]).write_bytes(b"mp4" * 400)
                return subprocess.CompletedProcess(cmd, 0, "8.0\n", "")

            with mock.patch("subprocess.run", side_effect=_fake_run):
                res = lipsync_cloner.apply_lipsync(src, wav, out, mode="broll_remaster")
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "broll_voiceover_remaster")

    def test_start_clone_winner_job_validation_and_pipeline(self) -> None:
        # Reject missing / path traversal
        bad1 = lipsync_cloner.start_clone_winner_job(source_file="../../etc/passwd", page_key="sofia")
        self.assertFalse(bad1["ok"])
        bad2 = lipsync_cloner.start_clone_winner_job(source_file="does_not_exist.mp4", page_key="sofia")
        self.assertFalse(bad2["ok"])

        # Valid source inside READY_DIR
        src = lipsync_cloner.READY_DIR / "Winner_Sofia_01.mp4"
        src.write_bytes(b"\x00" * 600_000)
        probe_ok = {
            "ok": True, "width": 1080, "height": 1920, "is_9_16": True,
            "duration_sec": 12.0, "has_audio": True, "size_mb": 1.2,
        }

        def _fake_compose(**kwargs):
            out_p = Path(kwargs["output_path"])
            out_p.write_bytes(b"\x00" * 600_000)
            return {"ok": True, "output_path": str(out_p)}

        fake_comp_mod = types.SimpleNamespace(compose_broadcast_reel=_fake_compose)
        self._patch(lipsync_cloner, "broadcast_compositor", fake_comp_mod)

        sched_calls: list[dict] = []

        def _fake_enqueue(filename, caption, scheduled_ts, **kwargs):
            sched_calls.append({"filename": filename, "caption": caption, "ts": scheduled_ts, **kwargs})
            return {"ok": True, "item": {"filename": filename, "scheduled_ts": scheduled_ts}}

        with mock.patch.object(block6_factory, "probe_media", return_value=probe_ok), \
             mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.0), \
             mock.patch.object(block6_factory, "ensure_thumbnail", return_value=None), \
             mock.patch.object(lipsync_cloner, "extract_persona_voice_ref", return_value=self.root / "ref.wav"), \
             mock.patch.object(lipsync_cloner, "synthesize_persona_tts", return_value={"ok": True, "backend": "edge-tts", "wav_path": "", "duration_sec": 8.0, "voice": "v", "error": ""}), \
             mock.patch.object(lipsync_cloner, "apply_lipsync", side_effect=lambda s, a, o, **kw: (Path(o).write_bytes(b"1" * 1000), {"ok": True, "mode": "broll_voiceover_remaster"})[1]), \
             mock.patch.object(block7_publisher, "next_staggered_prime_slot_for_page", return_value={"ts": time.time() + 3600, "label": "Slot"}), \
             mock.patch.object(block7_publisher, "enqueue_scheduled_reel", side_effect=_fake_enqueue):
            res = lipsync_cloner.start_clone_winner_job(
                source_file="Winner_Sofia_01.mp4",
                page_key="sofia",
                count=2,
                target_lang="en-US",
                auto_schedule=True,
            )
            self.assertTrue(res["ok"])
            for _ in range(50):
                job = lipsync_cloner.get_cloner_job()
                if not job["running"]:
                    break
                time.sleep(0.05)

        job = lipsync_cloner.get_cloner_job()
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["completed_count"], 2)
        self.assertEqual(len(job["outputs"]), 2)
        self.assertTrue(all(o["promoted"] for o in job["outputs"]))
        self.assertEqual(len(sched_calls), 2)
        self.assertTrue((lipsync_cloner.READY_DIR / job["outputs"][0]["filename"]).exists())

    def test_mac_lipsync_studio_dry_run(self) -> None:
        parser = mac_lipsync_studio.build_parser()
        args = parser.parse_args([
            "--source", "Winner_Carlos.mp4",
            "--page", "carlos",
            "--count", "3",
            "--lang", "en-US",
            "--no-ai",
            "--push-s20fe",
            "--dry-run",
        ])
        res = mac_lipsync_studio.run_studio(args)
        self.assertTrue(res["ok"])
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["page_key"], "carlos")
        self.assertEqual(res["target_lang"], "en-US")
        self.assertEqual(len(res["variants"]), 3)
        self.assertEqual(res["push_target"], "jazolino-s20fe:~/rootation/ready_to_post/")

    def test_colab_notebook_valid_nbformat(self) -> None:
        nb_path = REPO_ROOT / "notebooks" / "station_lipsync_colab.ipynb"
        self.assertTrue(nb_path.exists())
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb.get("nbformat"), 4)
        cells = nb.get("cells") or []
        self.assertEqual(len(cells), 5)
        joined = "\n".join("".join(c.get("source") or []) for c in cells)
        self.assertIn("MuseTalk", joined)
        self.assertIn("Wav2Lip", joined)
        self.assertIn("BOTTLE_SAFE_TOP_RATIO", joined)


if __name__ == "__main__":
    unittest.main()
