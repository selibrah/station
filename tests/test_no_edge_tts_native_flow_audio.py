#!/usr/bin/env python3
"""TDD regression suite for NO_EDGE_TTS_OVERDUB + FLOW_NATIVE_AUDIO_ONLY + REMOTION_MINIMAL_MONTAGE_ONLY."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
NODE_CONTROL_DIR = REPO_ROOT / "apps" / "node-control"
LINTER = REPO_ROOT / "scripts" / "station_arch_linter.py"
QUARANTINE_FILE = REPO_ROOT / "plans" / "robot_tts_quarantine.json"

if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _run_linter(*args: str, cwd: Path | None = None) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(LINTER), "--json", *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    return proc.returncode, json.loads(proc.stdout)


GOOD_MEDIA_PROBE = {
    "ok": True,
    "width": 1080,
    "height": 1920,
    "is_9_16": True,
    "duration_sec": 12.4,
    "has_audio": True,
}


def _make_valid_gemini_audit(target_video: str = "SOFIA_NativeFlow_Remotion_V1.mp4", persona: str = "sofia") -> dict:
    return {
        "audit_id": f"test_audit_{persona}_01",
        "audited_at_utc": "2026-12-17T17:20:00Z",
        "auditor": "independent-zero-trust-gemini-multimodal-verifier",
        "independent_fresh_model": True,
        "target_video": target_video,
        "persona": persona,
        "total_score_100": 85,
        "verdict": "SHIP",
        "jar_visible_total_sec": 11.2,
        "verbatim_spoken_transcript": "You can find it on Amazon by searching Rootation berberine gummies, link in my bio.",
        "subscores": {
            "hook_0_3s_mute_first": {"score": 16, "max": 20, "rationale": "Crisp mute-first hook and Frame-1 motion."},
            "audio_and_lipsync": {"score": 22, "max": 25, "rationale": "100% natural Google Flow Veo voice (zero robot TTS), tight lip-sync."},
            "visual_realism_persona": {"score": 12, "max": 15, "rationale": "Consistent handheld lighting, zero loop jump-cut."},
            "product_jar_fidelity": {"score": 13, "max": 15, "rationale": "Karaoke no longer covers the Rootation jar across 11s."},
            "captions_and_safe_zones": {"score": 8, "max": 10, "rationale": "BIO_CTA inside y<=0.76 and x<=0.82."},
            "sales_and_cta_compliance": {"score": 14, "max": 15, "rationale": "L21 pain-first, Amazon + Bio-150%, zero DM-bait."},
        },
        "remaining_flaws": ["Minor ambient transition shift at 8.0s."],
    }


class TestNoEdgeTtsNativeFlowAudio(unittest.TestCase):
    def test_01_linter_blocks_edge_tts_and_robot_tts_and_passes_clean_native_flow(self) -> None:
        bad_cases = [
            ("bad_import.py", "import edge_tts\ncomm = edge_tts.Communicate('hola', 'es-US-PalomaNeural')\n"),
            ("bad_cli.py", "import subprocess\nsubprocess.run(['/Users/rocket/video-ai/bin/edge-tts', '--text', 'hi'])\n"),
            ("bad_concat.py", "engine = 'edge' + '_tts'\nprint(engine)\n"),
            ("bad_gtts.py", "from gtts import gTTS\ngTTS('hello').save('out.mp3')\n"),
            ("bad_pyttsx3.py", "import pyttsx3\neng = pyttsx3.init()\n"),
            ("bad_eleven.py", "import elevenlabs\nclient = elevenlabs.ElevenLabs()\n"),
            ("bad_shell.sh", "#!/usr/bin/env bash\nedge-tts --voice es-US-PalomaNeural --text 'Hola'\n"),
        ]
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            for fname, code in bad_cases:
                fp = td_p / fname
                fp.write_text(code, encoding="utf-8")
                rc, res = _run_linter("--paths", str(fp))
                rules = {v["rule_id"] for v in res["violations"]}
                self.assertNotEqual(rc, 0, msg=f"Expected NO_EDGE_TTS_OVERDUB block on {fname}: {res}")
                self.assertIn("NO_EDGE_TTS_OVERDUB", rules, msg=f"Missing NO_EDGE_TTS_OVERDUB on {fname}: {res}")
                self.assertTrue(all(v.get("remediation") for v in res["violations"]))

            good_py = td_p / "clean_remotion_native_flow.py"
            good_py.write_text(
                '"""Policy: NO_EDGE_TTS_OVERDUB + FLOW_NATIVE_AUDIO_ONLY + REMOTION_MINIMAL_MONTAGE_ONLY."""\n'
                "POLICY = 'NO_EDGE_TTS_OVERDUB'\n"
                "AUDIO_MODE = 'FLOW_NATIVE_AUDIO_ONLY'\n"
                "MONTAGE = 'REMOTION_MINIMAL_MONTAGE_ONLY'\n"
                "FILTER = '[0:v]trim=start=0.18:duration=8.0,setpts=PTS-STARTPTS[v0]'\n",
                encoding="utf-8",
            )
            rc_ok, res_ok = _run_linter("--paths", str(good_py))
            self.assertEqual(rc_ok, 0, msg=f"Clean native Flow + Remotion script unexpectedly failed: {res_ok}")
            self.assertEqual(res_ok["violations"], [])

    def test_02_linter_blocks_l20_hook_trim_clip_and_allows_small_l13_silence_trim(self) -> None:
        bad_trims = [
            ("master_bad1.py", "vf = '[0:v]trim=start=1.5:duration=6.5,setpts=PTS-STARTPTS[v0]'\n"),
            ("master_bad2.py", "vf = '[0:v]trim=start=2.15:duration=5.8,setpts=PTS-STARTPTS[v0]'\n"),
            ("master_bad3.py", "vf = '[0:v]trim=start=0.50:duration=7.0,setpts=PTS-STARTPTS[v0]'\n"),
            ("master_bad4.py", "t0 = '1.20'\nvf = f'[0:v]trim=start={t0}:duration=6.0'\n"),
            ("master_bad5.sh", "#!/usr/bin/env bash\nffmpeg -i raw.mp4 -vf 'trim=start=1.50,setpts=PTS-STARTPTS' out.mp4\n"),
        ]
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            for fname, code in bad_trims:
                fp = td_p / fname
                fp.write_text(code, encoding="utf-8")
                rc, res = _run_linter("--paths", str(fp))
                rules = {v["rule_id"] for v in res["violations"]}
                self.assertNotEqual(rc, 0, msg=f"Expected NO_L20_HOOK_TRIM_CLIP block on {fname}: {res}")
                self.assertIn("NO_L20_HOOK_TRIM_CLIP", rules, msg=f"Missing NO_L20_HOOK_TRIM_CLIP on {fname}: {res}")

            good_trim = td_p / "master_l13_clean.py"
            good_trim.write_text(
                "vf = '[0:v]trim=start=0.00:duration=8.0,setpts=PTS-STARTPTS[v0]'\n"
                "vf2 = '[0:v]trim=start=0.25:duration=7.75,setpts=PTS-STARTPTS[v0]'\n",
                encoding="utf-8",
            )
            rc_ok, res_ok = _run_linter("--paths", str(good_trim))
            self.assertEqual(rc_ok, 0, msg=f"L13 small silence trim (<0.5s) should pass: {res_ok}")

    def test_03_quarantine_manifest_lists_all_7_infected_vault_masters_and_valid_hashes(self) -> None:
        self.assertTrue(QUARANTINE_FILE.is_file(), f"Missing {QUARANTINE_FILE}")
        manifest = json.loads(QUARANTINE_FILE.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("policy"), "NO_EDGE_TTS_OVERDUB")
        self.assertEqual(manifest.get("enforcement"), "FAIL_CLOSED")

        masters = manifest.get("quarantined_masters") or []
        self.assertGreaterEqual(len(masters), 7)

        all_blocked_names: set[str] = set()
        for entry in masters:
            self.assertTrue(entry.get("filename"))
            self.assertEqual(len(str(entry.get("sha256") or "")), 64)
            all_blocked_names.add(str(entry["filename"]))
            for alias in entry.get("aliases") or []:
                all_blocked_names.add(str(alias))
            rel = entry.get("rel_path")
            if rel and (REPO_ROOT / rel).is_file():
                actual_sha = hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest()
                known_shas = {entry["sha256"]} | set(entry.get("additional_sha256s") or [])
                self.assertIn(actual_sha, known_shas, msg=f"SHA256 drift for {rel}: actual={actual_sha}")

        required_7 = {
            "SOFIA_ES_ROUTINE_HOOK_01_MASTER_1080p.mp4",
            "HECTOR_ES_BIO_HOOK_01_MASTER_1080p.mp4",
            "ELENA_ES_BIO_HOOK_01_MASTER_1080p.mp4",
            "DENISE_EN_BIO_HOOK_01_MASTER_1080p.mp4",
            "DENISE_EN_BIO_HOOK_01_TAKE2_MASTER_1080p.mp4",
            "GRACE_EN_BIO_HOOK_01_MASTER_1080p.mp4",
            "LUPITA_ES_BIO_HOOK_01_MASTER_1080p.mp4",
            "RAY_EN_BIO_HOOK_01_MASTER_1080p.mp4",
        }
        self.assertTrue(required_7.issubset(all_blocked_names), msg=f"Missing names: {required_7 - all_blocked_names}")

    def test_04_block7_preflight_blocks_all_7_quarantined_masters_by_name_and_sha256(self) -> None:
        import block6_factory
        import block7_publisher
        import pages_registry

        required_filenames = [
            ("sofia", "SOFIA_ES_ROUTINE_HOOK_01_MASTER_1080p.mp4"),
            ("hector", "HECTOR_ES_BIO_HOOK_01_MASTER_1080p.mp4"),
            ("elena", "ELENA_ES_BIO_HOOK_01_MASTER_1080p.mp4"),
            ("denise", "DENISE_EN_BIO_HOOK_01_MASTER_1080p.mp4"),
            ("denise", "DENISE_EN_BIO_HOOK_01_TAKE2_MASTER_1080p.mp4"),
            ("grace", "GRACE_EN_BIO_HOOK_01_MASTER_1080p.mp4"),
            ("lupita", "LUPITA_ES_BIO_HOOK_01_MASTER_1080p.mp4"),
            ("ray", "RAY_EN_BIO_HOOK_01_MASTER_1080p.mp4"),
        ]
        caption = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ready_dir = root / "ready_to_post"
            ready_dir.mkdir(parents=True, exist_ok=True)
            db_path = root / "state.db"
            sched_file = root / "block7_schedule.json"
            pages_file = root / "pages_registry.json"
            pages_registry.load_pages(pages_file)

            with mock.patch.object(block6_factory, "READY_DIR", ready_dir), \
                 mock.patch.object(block6_factory, "probe_media", return_value=GOOD_MEDIA_PROBE), \
                 mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.0):
                for pk, fname in required_filenames:
                    (ready_dir / fname).write_bytes(b"DUMMY_MP4_PAYLOAD_" + fname.encode("utf-8"))
                    res = block7_publisher.preflight_reel_for_publish(
                        fname,
                        caption,
                        db_path=db_path,
                        page_key=pk,
                        sched_file=sched_file,
                        pages_file=pages_file,
                    )
                    self.assertFalse(res["ok"], msg=f"Quarantined file {fname} MUST fail preflight: {res}")
                    self.assertTrue(res.get("quarantine_blocked"), msg=f"Expected quarantine_blocked=True for {fname}: {res}")
                    joined = "\n".join(res["errors"])
                    self.assertIn("BLOCKED_ROBOT_TTS_QUARANTINE", joined, msg=f"Missing BLOCKED_ROBOT_TTS_QUARANTINE for {fname}: {res}")

                # Adversarial bypass: rename an infected master MP4 to a fresh clean filename -> SHA256 MUST still block!
                manifest = json.loads(QUARANTINE_FILE.read_text(encoding="utf-8"))
                first_entry = manifest["quarantined_masters"][0]
                real_mp4 = REPO_ROOT / first_entry["rel_path"]
                if real_mp4.is_file():
                    renamed = ready_dir / "SOFIA_CleanLookingRename_Bio150.mp4"
                    renamed.write_bytes(real_mp4.read_bytes())
                    res_sha = block7_publisher.preflight_reel_for_publish(
                        renamed.name,
                        caption,
                        db_path=db_path,
                        page_key="sofia",
                        sched_file=sched_file,
                        pages_file=pages_file,
                    )
                    self.assertFalse(res_sha["ok"], msg=f"Renamed quarantined SHA256 MUST fail closed: {res_sha}")
                    self.assertIn("BLOCKED_ROBOT_TTS_QUARANTINE", "\n".join(res_sha["errors"]))

    def test_05_block7_preflight_blocks_synthetic_tts_sidecar_and_allows_native_flow(self) -> None:
        import block6_factory
        import block7_publisher
        import pages_registry

        caption = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ready_dir = root / "ready_to_post"
            ready_dir.mkdir(parents=True, exist_ok=True)
            db_path = root / "state.db"
            sched_file = root / "block7_schedule.json"
            pages_file = root / "pages_registry.json"
            pages_registry.load_pages(pages_file)

            clean_mp4 = ready_dir / "SOFIA_NativeFlow_Remotion_V1.mp4"
            clean_mp4.write_bytes(b"NATIVE_GOOGLE_FLOW_VEO3_VIDEO_BYTES_1234567890")

            with mock.patch.object(block6_factory, "READY_DIR", ready_dir), \
                 mock.patch.object(block6_factory, "probe_media", return_value=GOOD_MEDIA_PROBE), \
                 mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.0):
                # Explicit synthetic TTS sidecar metadata -> BLOCKED_NO_EDGE_TTS_OVERDUB
                for meta in (
                    {"audio_source": "edge-tts", "voice": "es-US-PalomaNeural"},
                    {"tts_engine": "gtts"},
                    {"audio_backend": "elevenlabs"},
                    {"synthesizer": "pyttsx3"},
                ):
                    res_bad = block7_publisher.preflight_reel_for_publish(
                        clean_mp4.name,
                        caption,
                        db_path=db_path,
                        page_key="sofia",
                        sched_file=sched_file,
                        pages_file=pages_file,
                        sidecar_metadata=meta,
                    )
                    self.assertFalse(res_bad["ok"], msg=f"Synthetic TTS metadata {meta} MUST fail closed: {res_bad}")
                    self.assertIn("BLOCKED_NO_EDGE_TTS_OVERDUB", "\n".join(res_bad["errors"]))

                # Adjacent disk sidecar JSON (<stem>.json) with edge-tts -> BLOCKED_NO_EDGE_TTS_OVERDUB
                sidecar_path = ready_dir / "SOFIA_NativeFlow_Remotion_V1.json"
                sidecar_path.write_text(json.dumps({"tts_engine": "edge-tts", "voice": "es-US-PalomaNeural"}), encoding="utf-8")
                res_disk_bad = block7_publisher.preflight_reel_for_publish(
                    clean_mp4.name,
                    caption,
                    db_path=db_path,
                    page_key="sofia",
                    sched_file=sched_file,
                    pages_file=pages_file,
                )
                self.assertFalse(res_disk_bad["ok"], msg=f"Disk sidecar edge-tts MUST fail closed: {res_disk_bad}")
                self.assertIn("BLOCKED_NO_EDGE_TTS_OVERDUB", "\n".join(res_disk_bad["errors"]))

                # Replace sidecar with clean native Flow + Remotion metadata + valid Law C Gemini audit -> MUST PASS!
                sidecar_path.write_text(
                    json.dumps(
                        {
                            "policy": "NO_EDGE_TTS_OVERDUB",
                            "audio_source": "google_flow_native_veo3",
                            "montage_engine": "remotion",
                            "used_edge_tts": False,
                        }
                    ),
                    encoding="utf-8",
                )
                # Without Law C Gemini multimodal audit -> MUST FAIL CLOSED!
                res_no_audit = block7_publisher.preflight_reel_for_publish(
                    clean_mp4.name,
                    caption,
                    db_path=db_path,
                    page_key="sofia",
                    sched_file=sched_file,
                    pages_file=pages_file,
                )
                self.assertFalse(res_no_audit["ok"], msg=f"Missing Gemini multimodal audit MUST fail closed: {res_no_audit}")
                self.assertTrue(res_no_audit.get("multimodal_audit_blocked"))
                self.assertIn("BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED", "\n".join(res_no_audit["errors"]))

                res_ok = block7_publisher.preflight_reel_for_publish(
                    clean_mp4.name,
                    caption,
                    db_path=db_path,
                    page_key="sofia",
                    sched_file=sched_file,
                    pages_file=pages_file,
                    gemini_audit=_make_valid_gemini_audit(clean_mp4.name, "sofia"),
                )
                self.assertTrue(res_ok["ok"], msg=f"Clean native Flow + Remotion + Law C reel MUST pass: {res_ok}")
                self.assertFalse(res_ok.get("quarantine_blocked"))
                self.assertFalse(res_ok.get("multimodal_audit_blocked"))

    def test_06_constitutional_kernel_enforces_native_flow_and_remotion_laws(self) -> None:
        worker_lines = (REPO_ROOT / "ops" / "worker.md").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(worker_lines), 45, msg=f"ops/worker.md must stay <= 45 lines, got {len(worker_lines)}")
        worker_body = "\n".join(worker_lines)
        agents_body = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        brief_body = (REPO_ROOT / "scratch" / "wave5_slot3_sofia_brief.md").read_text(encoding="utf-8")

        for label, body in (("ops/worker.md", worker_body), ("AGENTS.md", agents_body)):
            for token in (
                "NO_EDGE_TTS_OVERDUB",
                "FLOW_NATIVE_AUDIO_ONLY",
                "REMOTION_MINIMAL_MONTAGE_ONLY",
                "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
            ):
                self.assertIn(token, body, msg=f"{label} missing mandatory law token '{token}'")
        for token in ("NO_EDGE_TTS_OVERDUB", "FLOW_NATIVE_AUDIO_ONLY", "REMOTION_MINIMAL_MONTAGE_ONLY"):
            self.assertIn(token, brief_body, msg=f"wave5_slot3_sofia_brief.md missing mandatory law token '{token}'")

    def test_07_block2_essentialism_native_flow_prompt_enforces_l20_l24_rootation_amazon_bio(self) -> None:
        import block2_ai

        res = block2_ai.build_essentialism_native_flow_prompt(
            page_key="sofia",
            frame1_action="sliding aside a late-night snack plate and rotating the matte burgundy Rootation jar front-facing at chest-high eye-level",
            pain_hook="Oye, escúchame: a las nueve de la noche el antojo no es falta de voluntad, es tu rutina.",
            cta_line="Yo uso Rootation Berberine Gummies sin azúcar, las encuentras en Amazon y dejé el enlace en mi bio.",
        )
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["audio_policy"], "FLOW_NATIVE_AUDIO_ONLY")
        self.assertEqual(res["montage_policy"], "REMOTION_MINIMAL_MONTAGE_ONLY")
        prompt_low = res["flow_prompt"].lower()
        self.assertIn("rootation", prompt_low)
        self.assertIn("amazon", prompt_low)
        self.assertIn("bio", prompt_low)
        self.assertIn("native", prompt_low)

        with self.assertRaises(ValueError):
            block2_ai.build_essentialism_native_flow_prompt(
                page_key="sofia",
                frame1_action="holding jar at chest-high eye-level",
                pain_hook="Oye, mira esto",
                cta_line="En Amazon y en mi bio con edge-tts",
            )

    def test_08_gold_jsonl_freezes_no_edge_tts_invariant_and_default_linter_passes(self) -> None:
        gold_lines = [
            json.loads(line)
            for line in (REPO_ROOT / "evals" / "gold.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        ids = {row["id"] for row in gold_lines}
        self.assertIn("gold_019_no_edge_tts_native_flow_audio_and_remotion_montage", ids)
        self.assertIn("gold_020_gemini_native_multimodal_audit_law_c", ids)

        rc, res = _run_linter()
        self.assertEqual(rc, 0, msg=f"Default station_arch_linter.py failed: {res}")
        self.assertTrue(res["ok"])

    def test_09_defect01_sibling_mastering_scripts_blocked_unless_clean_remotion_v2(self) -> None:
        import block7_publisher

        engine_scripts = [
            ("master_edge_cli.py", "import subprocess\nsubprocess.run(['edge-tts', '--text', 'hola'])\n"),
            ("master_edge_py.py", "import edge_tts\ncomm = edge_tts.Communicate('hola', 'es-US-PalomaNeural')\n"),
            ("master_gtts.py", "from gtts import gTTS\ngTTS('hola').save('a.mp3')\n"),
            ("master_pyttsx3.py", "import pyttsx3\neng = pyttsx3.init()\n"),
            ("master_eleven.py", "import elevenlabs\nclient = elevenlabs.ElevenLabs()\n"),
            ("render_dub.sh", "#!/usr/bin/env bash\nedge-tts --voice en-US-AriaNeural --text 'Hi'\n"),
        ]
        for script_name, script_body in engine_scripts:
            with tempfile.TemporaryDirectory() as td:
                slot = Path(td)
                mp4 = slot / "SOFIA_NEW_SLOT_MASTER_1080p.mp4"
                mp4.write_bytes(b"FRESH_UNQUARANTINED_MP4_BYTES")
                (slot / script_name).write_text(script_body, encoding="utf-8")
                ok, errs = block7_publisher.check_robot_tts_quarantine_and_audio_provenance(mp4.name, mp4_path=mp4)
                self.assertFalse(ok, msg=f"Sibling {script_name} in parent MUST block: {errs}")
                self.assertIn("BLOCKED_NO_EDGE_TTS_OVERDUB", "\n".join(errs))

        # Also check parent/mastered/*.py
        with tempfile.TemporaryDirectory() as td:
            slot = Path(td)
            (slot / "mastered").mkdir()
            (slot / "mastered" / "master_legacy.py").write_text("import edge_tts\n", encoding="utf-8")
            unverified_mp4 = slot / "SOFIA_UNVERIFIED_1080p.mp4"
            unverified_mp4.write_bytes(b"UNVERIFIED_BYTES")
            ok_sub, errs_sub = block7_publisher.check_robot_tts_quarantine_and_audio_provenance(
                unverified_mp4.name, mp4_path=unverified_mp4
            )
            self.assertFalse(ok_sub, msg="Sibling script in parent/mastered MUST fail closed")
            self.assertIn("BLOCKED_NO_EDGE_TTS_OVERDUB", "\n".join(errs_sub))

            # Fake REMOTION_V2 filename without clean provenance MUST STILL FAIL CLOSED
            fake_rem = slot / "SOFIA_FAKE_REMOTION_V2_1080p.mp4"
            fake_rem.write_bytes(b"FAKE_REMOTION_V2_BYTES")
            ok_fake, errs_fake = block7_publisher.check_robot_tts_quarantine_and_audio_provenance(
                fake_rem.name, mp4_path=fake_rem
            )
            self.assertFalse(ok_fake, msg="REMOTION_V2 without clean provenance MUST still fail closed")

            # Explicit clean REMOTION_V2 artifact WITH clean native Flow provenance -> ALLOWED!
            clean_rem = slot / "SOFIA_CLEAN_REMOTION_V2_1080p.mp4"
            clean_rem.write_bytes(b"CLEAN_REMOTION_V2_BYTES")
            clean_rem.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "montage_engine": "remotion_v2",
                        "audio_source": "google_flow_native_veo3",
                        "used_edge_tts": False,
                    }
                ),
                encoding="utf-8",
            )
            ok_clean, errs_clean = block7_publisher.check_robot_tts_quarantine_and_audio_provenance(
                clean_rem.name, mp4_path=clean_rem
            )
            self.assertTrue(ok_clean, msg=f"Explicit clean remotion_v2 artifact should pass: {errs_clean}")

    def test_10_defect02_globs_qa_master_star_json_sidecars(self) -> None:
        import block7_publisher

        with tempfile.TemporaryDirectory() as td:
            slot = Path(td)
            mp4 = slot / "SOFIA_FRESH_1080p.mp4"
            mp4.write_bytes(b"FRESH_MP4_BYTES_QA_GLOB")
            (slot / "qa_master_sofia.json").write_text(
                json.dumps({"tts_engine": "edge-tts", "voice": "es-US-PalomaNeural"}),
                encoding="utf-8",
            )
            ok, errs = block7_publisher.check_robot_tts_quarantine_and_audio_provenance(mp4.name, mp4_path=mp4)
            self.assertFalse(ok, msg="qa_master_sofia.json with edge-tts MUST fail closed")
            self.assertIn("BLOCKED_NO_EDGE_TTS_OVERDUB", "\n".join(errs))

    def test_11_defect03_and_defect05_vault_full_scan_and_atrim_filter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_repo = Path(td)
            slot = fake_repo / "outputs" / "vault_jan2027" / "new_slot_01"
            slot.mkdir(parents=True)
            (slot / "render_new_slot.py").write_text("import edge_tts\n", encoding="utf-8")
            (slot / "trim_audio.sh").write_text(
                "#!/usr/bin/env bash\nffmpeg -i raw.mp4 -af 'atrim=start=1.50,asetpts=PTS-STARTPTS' out.mp4\n",
                encoding="utf-8",
            )
            rc, res = _run_linter("--repo-root", str(fake_repo))
            rules = {v["rule_id"] for v in res["violations"]}
            self.assertNotEqual(rc, 0, msg=f"Default scan must catch non-master* vault scripts: {res}")
            self.assertIn("NO_EDGE_TTS_OVERDUB", rules)
            self.assertIn("NO_L20_HOOK_TRIM_CLIP", rules)

            # Direct atrim negative + positive checks
            bad_atrim = fake_repo / "neg_atrim_1_5.py"
            bad_atrim.write_text("af = '[0:a]atrim=start=1.50,asetpts=PTS-STARTPTS[a0]'\n", encoding="utf-8")
            rc_b, res_b = _run_linter("--paths", str(bad_atrim))
            self.assertNotEqual(rc_b, 0)
            self.assertIn("NO_L20_HOOK_TRIM_CLIP", {v["rule_id"] for v in res_b["violations"]})

            good_atrim = fake_repo / "pos_atrim_0_25.py"
            good_atrim.write_text("af = '[0:a]atrim=start=0.25,asetpts=PTS-STARTPTS[a0]'\n", encoding="utf-8")
            rc_g, res_g = _run_linter("--paths", str(good_atrim))
            self.assertEqual(rc_g, 0, msg=res_g)

    def test_12_defect04_pre_commit_hooks_synced_with_agents_md(self) -> None:
        src_hook = (REPO_ROOT / "scripts" / "git_hooks" / "pre-commit").read_text(encoding="utf-8")
        git_hook = (REPO_ROOT / ".git" / "hooks" / "pre-commit").read_text(encoding="utf-8")
        self.assertEqual(src_hook, git_hook, msg="scripts/git_hooks/pre-commit and .git/hooks/pre-commit diverged")
        self.assertIn("tests/test_no_edge_tts_native_flow_audio.py", src_hook)
        self.assertIn("tests/test_48h_attribution_lag_lock.py", src_hook)

    def test_13_defect06_approve_rechecks_quarantine_and_law_c_and_enqueue_exposes_quarantine_blocked(self) -> None:
        import block6_factory
        import block7_publisher
        import pages_registry

        caption = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ready_dir = root / "ready_to_post"
            ready_dir.mkdir()
            db_path = root / "state.db"
            sched_file = root / "schedule.json"
            pages_file = root / "pages.json"
            pages_registry.load_pages(pages_file)

            q_mp4 = ready_dir / "SOFIA_ES_ROUTINE_HOOK_01_MASTER_1080p.mp4"
            q_mp4.write_bytes(b"QUARANTINED_MASTER_PAYLOAD")
            clean_mp4 = ready_dir / "SOFIA_CLEAN_FLOW_01.mp4"
            clean_mp4.write_bytes(b"CLEAN_NATIVE_FLOW_PAYLOAD")

            with mock.patch.object(block6_factory, "READY_DIR", ready_dir), \
                 mock.patch.object(block6_factory, "probe_media", return_value=GOOD_MEDIA_PROBE), \
                 mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.0):
                enq_q = block7_publisher.enqueue_scheduled_reel(
                    q_mp4.name,
                    caption,
                    1799000000.0,
                    page_key="sofia",
                    sched_file=sched_file,
                    db_path=db_path,
                    pages_file=pages_file,
                )
                self.assertFalse(enq_q["ok"])
                self.assertTrue(enq_q.get("quarantine_blocked"), msg=f"Missing quarantine_blocked flag: {enq_q}")

                # Pre-existing pending_qa quarantined entry -> approve_scheduled_reel MUST refuse!
                block7_publisher.save_schedule(
                    [
                        {
                            "id": "pub_preexisting_q",
                            "filename": q_mp4.name,
                            "page_key": "sofia",
                            "status": "pending_qa",
                            "caption": caption,
                        },
                        {
                            "id": "pub_preexisting_clean",
                            "filename": clean_mp4.name,
                            "page_key": "sofia",
                            "status": "pending_qa",
                            "caption": caption,
                        },
                    ],
                    sched_file,
                )
                app_q = block7_publisher.approve_scheduled_reel("pub_preexisting_q", sched_file=sched_file)
                self.assertFalse(app_q["ok"], msg="approve_scheduled_reel MUST block quarantined pending_qa item")
                self.assertTrue(app_q.get("quarantine_blocked"))

                # Clean pending_qa WITHOUT Gemini multimodal audit -> MUST refuse!
                app_no_mm = block7_publisher.approve_scheduled_reel("pub_preexisting_clean", sched_file=sched_file)
                self.assertFalse(app_no_mm["ok"], msg="approve_scheduled_reel MUST enforce Law C multimodal audit")
                self.assertTrue(app_no_mm.get("multimodal_audit_blocked"))
                self.assertIn("BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED", app_no_mm["error"])

                # Verify status stayed pending_qa for both
                items_after = {it["id"]: it["status"] for it in block7_publisher.load_schedule(sched_file)}
                self.assertEqual(items_after["pub_preexisting_q"], "pending_qa")
                self.assertEqual(items_after["pub_preexisting_clean"], "pending_qa")

                # Clean pending_qa WITH valid Gemini multimodal audit -> MUST transition to scheduled!
                app_ok = block7_publisher.approve_scheduled_reel(
                    "pub_preexisting_clean",
                    sched_file=sched_file,
                    gemini_audit=_make_valid_gemini_audit(clean_mp4.name, "sofia"),
                )
                self.assertTrue(app_ok["ok"], msg=app_ok)
                self.assertEqual(app_ok["item"]["status"], "scheduled")

    def test_14_defect07_block2_ai_neural_voices_blank_frame1_and_production_wiring(self) -> None:
        import block2_ai

        # Reject banned neural voices in build_essentialism_native_flow_prompt
        for bad_voice in ("es-US-PalomaNeural", "PalomaNeural", "en-US-AriaNeural", "AriaNeural"):
            with self.assertRaises(ValueError, msg=f"Must reject neural voice {bad_voice}"):
                block2_ai.build_essentialism_native_flow_prompt(
                    page_key="sofia",
                    frame1_action="rotating jar at chest-high eye-level",
                    pain_hook=f"Oye usando {bad_voice}",
                    cta_line="Busca Rootation en Amazon y enlace en mi bio.",
                )

        # Reject blank frame1_action
        for blank_action in ("", "   ", "..."):
            with self.assertRaises(ValueError, msg=f"Must reject blank frame1_action={blank_action!r}"):
                block2_ai.build_essentialism_native_flow_prompt(
                    page_key="sofia",
                    frame1_action=blank_action,
                    pain_hook="Oye, escúchame sobre los antojos nocturnos.",
                    cta_line="Busca Rootation en Amazon y toca el enlace en mi bio.",
                )

        # Production build_product_locked_prompt rejects edge-tts & PalomaNeural & silent-overdub
        for bad_vis, bad_line in (
            ("Handheld smartphone chest-high video with edge-tts voiceover", "Dos gomitas sin azúcar"),
            ("Handheld smartphone chest-high video", "Usa voz es-US-PalomaNeural para leer esto"),
            ("Handheld smartphone chest-high video, mouth remains closed", "Dos gomitas sin azúcar"),
        ):
            with self.assertRaises(ValueError):
                block2_ai.build_product_locked_prompt(bad_vis, bad_line, page_key="sofia")

        # Production lint_flow_prompt rejects edge-tts / AriaNeural / dub-in-post and passes clean native Flow
        bad_lint = block2_ai.lint_flow_prompt(
            "Use AriaNeural for smooth voiceover on this hook line",
            "Handheld smartphone video at chest-high eye-level",
            role="hook",
        )
        self.assertFalse(bad_lint["ok"])
        self.assertFalse(bad_lint["no_edge_tts_overdub"])
        self.assertIn("NO_EDGE_TTS_OVERDUB", "\n".join(bad_lint["errors"]))

        good_lint = block2_ai.lint_flow_prompt(
            "Antes cargaba tres botes grandes en la lonchera y jamás me los tomaba cada tarde",
            "Handheld smartphone video at chest-high eye-level in natural sunlight",
            role="hook",
        )
        self.assertTrue(good_lint["ok"], msg=good_lint)
        self.assertEqual(good_lint["audio_policy"], "FLOW_NATIVE_AUDIO_ONLY")
        self.assertTrue(good_lint["no_edge_tts_overdub"])

    def test_15_law_c_gemini_multimodal_audit_killers_marisol_freeze_and_linter(self) -> None:
        import block7_publisher

        # 1. Valid 6-axis SHIP + independent_fresh_model=True -> PASS
        good = _make_valid_gemini_audit("P2_R3_HECTOR_REMOTION_V2_1080p.mp4", "hector")
        ok, errs = block7_publisher.check_gemini_native_multimodal_audit(
            "P2_R3_HECTOR_REMOTION_V2_1080p.mp4", page_key="hector", audit_receipt=good
        )
        self.assertTrue(ok, msg=errs)

        # 2. Missing audit -> FAIL CLOSED
        ok_m, errs_m = block7_publisher.check_gemini_native_multimodal_audit("HECTOR_NO_AUDIT.mp4", page_key="hector")
        self.assertFalse(ok_m)
        self.assertIn("BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED", "\n".join(errs_m))

        # 3. independent_fresh_model missing or False -> FAIL CLOSED
        for bad_ind in (False, None, "true"):
            a = json.loads(json.dumps(good))
            if bad_ind is None:
                a.pop("independent_fresh_model")
            else:
                a["independent_fresh_model"] = bad_ind
            ok_i, _ = block7_publisher.check_gemini_native_multimodal_audit(
                "P2_R3_HECTOR_REMOTION_V2_1080p.mp4", page_key="hector", audit_receipt=a
            )
            self.assertFalse(ok_i, msg=f"independent_fresh_model={bad_ind!r} MUST fail closed")

        # 4. Non-SHIP verdict -> FAIL CLOSED
        for bad_v in ("FIX_BEFORE_SHIP", "KILL", "PENDING"):
            a = json.loads(json.dumps(good))
            a["verdict"] = bad_v
            ok_v, _ = block7_publisher.check_gemini_native_multimodal_audit(
                "P2_R3_HECTOR_REMOTION_V2_1080p.mp4", page_key="hector", audit_receipt=a
            )
            self.assertFalse(ok_v, msg=f"verdict={bad_v} MUST fail closed")

        # 5. Missing axis or mismatched total_score_100 -> FAIL CLOSED
        a_axis = json.loads(json.dumps(good))
        del a_axis["subscores"]["product_jar_fidelity"]
        ok_ax, _ = block7_publisher.check_gemini_native_multimodal_audit(
            "P2_R3_HECTOR_REMOTION_V2_1080p.mp4", page_key="hector", audit_receipt=a_axis
        )
        self.assertFalse(ok_ax)

        a_tot = json.loads(json.dumps(good))
        a_tot["total_score_100"] = 99
        ok_tot, _ = block7_publisher.check_gemini_native_multimodal_audit(
            "P2_R3_HECTOR_REMOTION_V2_1080p.mp4", page_key="hector", audit_receipt=a_tot
        )
        self.assertFalse(ok_tot)

        # 6. Killers (edge_tts, lipsync, jar-overlap) -> FAIL CLOSED
        killer_variants = [
            {"edge_tts_detected": True},
            {"lipsync_desync": True},
            {"jar_overlap": True},
            {"killers": ["robotic edge-tts voice"]},
            {"remaining_flaws": ["Severe lip-desync at 2.0-5.0s"]},
            {"remaining_flaws": ["Karaoke covers the Rootation jar label at 4.0s"]},
            {"remaining_flaws": ["Detected edge-tts PalomaNeural robotic voice"]},
        ]
        for kv in killer_variants:
            a = json.loads(json.dumps(good))
            a.update(kv)
            ok_k, errs_k = block7_publisher.check_gemini_native_multimodal_audit(
                "P2_R3_HECTOR_REMOTION_V2_1080p.mp4", page_key="hector", audit_receipt=a
            )
            self.assertFalse(ok_k, msg=f"Killer {kv} MUST fail closed")
            self.assertIn("BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED", "\n".join(errs_k))

        # 7. Target video mismatch spoofing -> FAIL CLOSED
        ok_sp, _ = block7_publisher.check_gemini_native_multimodal_audit(
            "SOFIA_DIFFERENT_VIDEO.mp4", page_key="sofia", audit_receipt=good
        )
        self.assertFalse(ok_sp)

        # 8. Legacy grandfathered freeze ONLY for Marisol ab_es_pdp_marisol_20261214
        ok_mar, errs_mar = block7_publisher.check_gemini_native_multimodal_audit(
            "MARISOL_PDP_01.mp4", page_key="marisol", freeze_experiment_id="ab_es_pdp_marisol_20261214"
        )
        self.assertTrue(ok_mar, msg=f"Marisol active freeze MUST pass: {errs_mar}")

        ok_mar_no_id, _ = block7_publisher.check_gemini_native_multimodal_audit("MARISOL_PDP_01.mp4", page_key="marisol")
        self.assertFalse(ok_mar_no_id, msg="Marisol WITHOUT explicit freeze ID MUST still require audit")

        ok_sof_spoof, _ = block7_publisher.check_gemini_native_multimodal_audit(
            "SOFIA_01.mp4", page_key="sofia", freeze_experiment_id="ab_es_pdp_marisol_20261214"
        )
        self.assertFalse(ok_sof_spoof, msg="Non-Marisol page MUST NOT inherit Marisol freeze")

        # 9. Linter rule GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED blocks bypasses & forged audits, passes clean SHIP JSON
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bad_py = td_p / "bypass_law_c.py"
            bad_py.write_text("preflight_reel_for_publish('a.mp4', 'cap', require_multimodal_audit=False)\n", encoding="utf-8")
            rc1, res1 = _run_linter("--paths", str(bad_py))
            self.assertNotEqual(rc1, 0)
            self.assertIn("GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED", {v["rule_id"] for v in res1["violations"]})

            bad_json = td_p / "forged_gemini_audit.json"
            forged = json.loads(json.dumps(good))
            forged["independent_fresh_model"] = False
            bad_json.write_text(json.dumps(forged), encoding="utf-8")
            rc2, res2 = _run_linter("--paths", str(bad_json))
            self.assertNotEqual(rc2, 0)
            self.assertIn("GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED", {v["rule_id"] for v in res2["violations"]})

            good_json = td_p / "valid_gemini_audit.json"
            good_json.write_text(json.dumps(good), encoding="utf-8")
            rc3, res3 = _run_linter("--paths", str(good_json))
            self.assertEqual(rc3, 0, msg=res3)

    def test_16_r3_adv_probe_b_wildcard_dir_audit_blocked_and_target_video_required(self) -> None:
        """R2-DEFECT-01 (ADV_PROBE_B): directory-level wildcard gemini_audit.json MUST NOT approve unaudited MP4s."""
        import block7_publisher

        with tempfile.TemporaryDirectory() as td:
            ready_dir = Path(td)
            lupita_mp4 = ready_dir / "LUPITA_22_SCORE_UNAUDITED.mp4"
            lupita_mp4.write_bytes(b"UNAUDITED_LUPITA_MP4")
            hector_mp4 = ready_dir / "HECTOR_AUDITED_V2.mp4"
            hector_mp4.write_bytes(b"AUDITED_HECTOR_MP4")

            # 1. Directory-level gemini_audit.json WITHOUT target_video MUST NOT approve any MP4
            wildcard_audit = _make_valid_gemini_audit(hector_mp4.name, "hector")
            wildcard_audit.pop("target_video")
            (ready_dir / "gemini_audit.json").write_text(json.dumps(wildcard_audit), encoding="utf-8")

            ok_wild, errs_wild = block7_publisher.check_gemini_native_multimodal_audit(
                lupita_mp4.name, page_key="lupita", mp4_path=lupita_mp4
            )
            self.assertFalse(ok_wild, msg="ADV_PROBE_B: wildcard gemini_audit.json without target_video MUST fail closed")
            self.assertIn("BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED", "\n".join(errs_wild))

            # Direct audit_receipt missing target_video MUST also fail closed when filename is provided
            ok_direct, errs_direct = block7_publisher.check_gemini_native_multimodal_audit(
                lupita_mp4.name, page_key="lupita", audit_receipt=wildcard_audit
            )
            self.assertFalse(ok_direct, msg="Direct audit_receipt missing target_video MUST fail closed")
            self.assertIn("target_video", "\n".join(errs_direct))

            # 2. Directory-level gemini_audit.json bound to HECTOR_AUDITED_V2.mp4 passes Hector ONLY, blocks Lupita
            bound_audit = _make_valid_gemini_audit(hector_mp4.name, "hector")
            (ready_dir / "gemini_audit.json").write_text(json.dumps(bound_audit), encoding="utf-8")

            ok_h, errs_h = block7_publisher.check_gemini_native_multimodal_audit(
                hector_mp4.name, page_key="hector", mp4_path=hector_mp4
            )
            self.assertTrue(ok_h, msg=f"Exact matching target_video in gemini_audit.json should pass Hector: {errs_h}")

            ok_l, errs_l = block7_publisher.check_gemini_native_multimodal_audit(
                lupita_mp4.name, page_key="lupita", mp4_path=lupita_mp4
            )
            self.assertFalse(ok_l, msg="Mismatched target_video in gemini_audit.json MUST block Lupita")
            self.assertIn("BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED", "\n".join(errs_l))

            # 3. Per-video <stem>_gemini_audit.json missing target_video MUST ALSO fail closed
            (ready_dir / f"{lupita_mp4.stem}_gemini_audit.json").write_text(json.dumps(wildcard_audit), encoding="utf-8")
            ok_stem_no_tv, errs_stem_no_tv = block7_publisher.check_gemini_native_multimodal_audit(
                lupita_mp4.name, page_key="lupita", mp4_path=lupita_mp4
            )
            self.assertFalse(ok_stem_no_tv, msg="Per-video audit missing target_video MUST fail closed")
            self.assertIn("target_video", "\n".join(errs_stem_no_tv))

    def test_17_r3_adv_probe_c_and_d_approve_persists_and_schedulers_forward_law_c_fields(self) -> None:
        """R2-DEFECT-02 (ADV_PROBE_C & ADV_PROBE_D): approve persists audit/freeze; both schedulers forward to start_publish_job."""
        import block3_closer
        import block6_factory
        import block7_publisher
        import pages_registry

        caption = "Dos gomitas sin azúcar con tu cena. Toca el enlace azul en mi bio. #ad #bienestar"
        now_ts = 1799000000.0
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ready_dir = root / "ready_to_post"
            ready_dir.mkdir()
            scratch_dir = root / "scratch"
            scratch_dir.mkdir()
            db_path = root / "state.db"
            sched_file = root / "schedule.json"
            cfg_file = root / "config.json"
            pages_file = root / "pages.json"
            pages = pages_registry.load_pages(pages_file)
            for pg in pages:
                if pg.get("page_key") in ("sofia", "marisol", "hector"):
                    pg["enabled"] = True
            pages_registry.save_pages(pages, pages_file)
            block7_publisher.save_config({"scheduler_paused": False, "max_per_day": 14}, cfg_file=cfg_file)

            sofia_mp4 = ready_dir / "SOFIA_APPROVE_PERSIST_01.mp4"
            sofia_mp4.write_bytes(b"SOFIA_APPROVE_PERSIST_BYTES")
            hector_mp4 = ready_dir / "HECTOR_SCRATCH_AUDIT_01.mp4"
            hector_mp4.write_bytes(b"HECTOR_SCRATCH_AUDIT_BYTES")
            marisol_mp4 = ready_dir / "MARISOL_FREEZE_BATCH_01.mp4"
            marisol_mp4.write_bytes(b"MARISOL_FREEZE_BATCH_BYTES")

            sofia_audit = _make_valid_gemini_audit(sofia_mp4.name, "sofia")
            hector_audit_file = scratch_dir / "hector_custom_gemini_audit.json"
            hector_audit_file.write_text(json.dumps(_make_valid_gemini_audit(hector_mp4.name, "hector")), encoding="utf-8")

            block7_publisher.save_schedule(
                [
                    {
                        "id": "pub_adv_c_audit",
                        "filename": sofia_mp4.name,
                        "page_key": "sofia",
                        "status": "pending_qa",
                        "caption": caption,
                        "scheduled_ts": now_ts - 60.0,
                    },
                    {
                        "id": "pub_adv_c_path",
                        "filename": hector_mp4.name,
                        "page_key": "hector",
                        "status": "pending_qa",
                        "caption": caption,
                        "scheduled_ts": now_ts + 3600.0,
                    },
                    {
                        "id": "pub_adv_c_freeze",
                        "filename": marisol_mp4.name,
                        "page_key": "marisol",
                        "status": "pending_qa",
                        "caption": caption,
                        "scheduled_ts": now_ts + 7200.0,
                    },
                ],
                sched_file,
            )

            with mock.patch.object(block6_factory, "READY_DIR", ready_dir), \
                 mock.patch.object(block6_factory, "probe_media", return_value=GOOD_MEDIA_PROBE), \
                 mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.0):
                # ADV_PROBE_C: approve_scheduled_reel MUST persist approval-time gemini_audit, gemini_audit_path, freeze_experiment_id
                r_aud = block7_publisher.approve_scheduled_reel(
                    "pub_adv_c_audit", sched_file=sched_file, gemini_audit=sofia_audit
                )
                self.assertTrue(r_aud["ok"], msg=r_aud)
                r_path = block7_publisher.approve_scheduled_reel(
                    "pub_adv_c_path", sched_file=sched_file, gemini_audit_path=hector_audit_file
                )
                self.assertTrue(r_path["ok"], msg=r_path)
                r_frz = block7_publisher.approve_scheduled_reel(
                    "pub_adv_c_freeze",
                    sched_file=sched_file,
                    freeze_experiment_id="ab_es_pdp_marisol_20261214",
                )
                self.assertTrue(r_frz["ok"], msg=r_frz)

            persisted = {it["id"]: it for it in block7_publisher.load_schedule(sched_file)}
            self.assertEqual(persisted["pub_adv_c_audit"].get("gemini_multimodal_audit"), sofia_audit)
            self.assertEqual(persisted["pub_adv_c_path"].get("gemini_audit_path"), str(hector_audit_file))
            self.assertEqual(persisted["pub_adv_c_freeze"].get("freeze_experiment_id"), "ab_es_pdp_marisol_20261214")

            # ADV_PROBE_D (1): run_due_scheduled_reels() MUST forward gemini_audit, gemini_audit_path, freeze_experiment_id
            due_calls: list[dict] = []

            def spy_start_due(**kwargs):
                due_calls.append(kwargs)
                block7_publisher._PUB_JOB.update({"running": False, "state": "done", "error": "", "error_stage": "", "post_id": "p1"})
                return {"ok": True, "started": True}

            with mock.patch.object(block3_closer, "_is_phone_busy_with_chrome_or_locked", return_value=(False, "")), \
                 mock.patch.object(block7_publisher, "start_publish_job", side_effect=spy_start_due):
                tick = block7_publisher.run_due_scheduled_reels(
                    now_ts=now_ts,
                    sched_file=sched_file,
                    db_path=db_path,
                    pages_file=pages_file,
                    cfg_file=cfg_file,
                    poll_sec=0.01,
                )
            self.assertTrue(tick["ran"], msg=tick)
            self.assertEqual(len(due_calls), 1)
            self.assertEqual(due_calls[0].get("gemini_audit"), sofia_audit)
            self.assertIsNone(due_calls[0].get("gemini_audit_path"))
            self.assertEqual(due_calls[0].get("freeze_experiment_id"), "")

            # ADV_PROBE_D (2): run_native_mbs_batch_schedule() MUST forward gemini_audit_path & freeze_experiment_id
            batch_calls: list[dict] = []

            def spy_start_batch(**kwargs):
                batch_calls.append(kwargs)
                block7_publisher._PUB_JOB.update({"running": False, "state": "done", "error": "", "error_stage": "", "post_id": "p2", "mbs_readback": "ok"})
                return {"ok": True, "started": True}

            with mock.patch.object(block3_closer, "acquire_mbs_publish_tab_lock", return_value=True), \
                 mock.patch.object(block3_closer, "release_mbs_publish_tab_lock", return_value=None), \
                 mock.patch.object(block7_publisher, "start_publish_job", side_effect=spy_start_batch):
                batch_res = block7_publisher.run_native_mbs_batch_schedule(
                    max_total=5,
                    now_ts=now_ts,
                    sched_file=sched_file,
                    db_path=db_path,
                    pages_file=pages_file,
                    poll_sec=0.01,
                    spacing_sec=0.0,
                )
            self.assertTrue(batch_res["ok"], msg=batch_res)
            by_file = {c["filename"]: c for c in batch_calls}
            self.assertIn(hector_mp4.name, by_file)
            self.assertEqual(by_file[hector_mp4.name].get("gemini_audit_path"), hector_audit_file)
            self.assertIn(marisol_mp4.name, by_file)
            self.assertEqual(by_file[marisol_mp4.name].get("freeze_experiment_id"), "ab_es_pdp_marisol_20261214")

    def test_18_r3_adv_probe_a_marisol_freeze_blocks_non_marisol_filename_spoof(self) -> None:
        """R2-DEFECT-03 (ADV_PROBE_A): Marisol freeze MUST NOT leak to non-Marisol filenames when page_key='marisol'."""
        import block6_factory
        import block7_publisher
        import pages_registry

        # Direct gate check: SOFIA/HECTOR/unnamed filenames with page_key='marisol' + freeze ID MUST fail closed
        for spoof_name in ("SOFIA_ES_UNAUDITED_01.mp4", "HECTOR_ES_UNAUDITED_01.mp4", "GENERIC_UNAUDITED_01.mp4"):
            ok, errs = block7_publisher.check_gemini_native_multimodal_audit(
                spoof_name,
                page_key="marisol",
                freeze_experiment_id="ab_es_pdp_marisol_20261214",
            )
            self.assertFalse(ok, msg=f"ADV_PROBE_A: {spoof_name} MUST NOT inherit Marisol freeze")
            self.assertIn("BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED", "\n".join(errs))

        # Genuine Marisol filename with page_key='marisol' + freeze ID MUST still pass
        ok_real, errs_real = block7_publisher.check_gemini_native_multimodal_audit(
            "MARISOL_PDP_01.mp4",
            page_key="marisol",
            freeze_experiment_id="ab_es_pdp_marisol_20261214",
        )
        self.assertTrue(ok_real, msg=errs_real)

        # Preflight check: multimodal_audit_blocked MUST be True for SOFIA_ES_UNAUDITED_01.mp4 even with page_key='marisol'
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ready_dir = root / "ready_to_post"
            ready_dir.mkdir()
            spoof_mp4 = ready_dir / "SOFIA_ES_UNAUDITED_01.mp4"
            spoof_mp4.write_bytes(b"SPOOF_SOFIA_ON_MARISOL_FREEZE")
            pages_file = root / "pages.json"
            pages_registry.load_pages(pages_file)
            with mock.patch.object(block6_factory, "READY_DIR", ready_dir), \
                 mock.patch.object(block6_factory, "probe_media", return_value=GOOD_MEDIA_PROBE), \
                 mock.patch.object(block6_factory, "measure_integrated_lufs", return_value=-14.0):
                pre = block7_publisher.preflight_reel_for_publish(
                    spoof_mp4.name,
                    "Dos gomitas sin azúcar con tu cena. Enlace en mi bio. #ad",
                    page_key="marisol",
                    db_path=root / "state.db",
                    sched_file=root / "sched.json",
                    pages_file=pages_file,
                    freeze_experiment_id="ab_es_pdp_marisol_20261214",
                )
            self.assertFalse(pre["ok"])
            self.assertTrue(pre.get("multimodal_audit_blocked"), msg=pre)

    def test_19_r3_defect04_pre_law_c_hector_receipt_fail_closed_until_independent_reattest(self) -> None:
        """R2-DEFECT-04: Pre-Law-C Hector receipt fails closed without independent_fresh_model=true; passes once independently re-attested."""
        import block7_publisher

        hector_receipt_path = REPO_ROOT / "scratch" / "hector_r3_remotion_v2_gemini_audit.json"
        self.assertTrue(hector_receipt_path.is_file(), msg="Expected Hector V2 pre-Law-C reference receipt on disk")
        raw_hector = json.loads(hector_receipt_path.read_text(encoding="utf-8"))
        hector_mp4_name = Path(raw_hector["target_video"]).name

        # 1. Pre-Law-C receipt lacking independent_fresh_model MUST fail closed with explicit re-attestation message
        if raw_hector.get("independent_fresh_model") is not True:
            ok_raw, errs_raw = block7_publisher.check_gemini_native_multimodal_audit(
                hector_mp4_name,
                page_key="hector",
                audit_path=hector_receipt_path,
            )
            self.assertFalse(ok_raw, msg="Pre-Law-C receipt lacking independent_fresh_model=true MUST fail closed")
            joined = "\n".join(errs_raw)
            self.assertIn("independent_fresh_model=true is mandatory", joined)
            self.assertIn("re-attested", joined)

        # 2. Once independently re-attested with independent_fresh_model=True, all 6 axes / 85 score / target_video / killers PASS cleanly
        reattested = json.loads(json.dumps(raw_hector))
        reattested["independent_fresh_model"] = True
        ok_re, errs_re = block7_publisher.check_gemini_native_multimodal_audit(
            hector_mp4_name,
            page_key="hector",
            audit_receipt=reattested,
        )
        self.assertTrue(ok_re, msg=f"Independently re-attested Hector V2 schema MUST pass cleanly: {errs_re}")

        # 3. Self-certified builder receipts MUST ALWAYS fail closed even with independent_fresh_model=True
        builder_forged = json.loads(json.dumps(reattested))
        builder_forged["auditor"] = "builder-self-certified-agent"
        ok_bf, _ = block7_publisher.check_gemini_native_multimodal_audit(
            hector_mp4_name, page_key="hector", audit_receipt=builder_forged
        )
        self.assertFalse(ok_bf, msg="Builder self-certified receipt MUST fail closed")

        self_graded = json.loads(json.dumps(reattested))
        self_graded["self_graded"] = True
        ok_sg, _ = block7_publisher.check_gemini_native_multimodal_audit(
            hector_mp4_name, page_key="hector", audit_receipt=self_graded
        )
        self.assertFalse(ok_sg, msg="self_graded=True receipt MUST fail closed")

    def test_20_r3_defect05_multicap_azure_neural_voice_regex(self) -> None:
        """R2-DEFECT-05: _NEURAL_VOICE_TOKEN_RE catches multi-cap & case-insensitive Azure neural voice names."""
        import block2_ai

        for bad_voice in (
            "en-US-CustomFakeNeural",
            "CustomFakeNeural",
            "EN-US-CUSTOMFAKENEURAL",
            "es-MX-MultiCapV2Neural",
            "en-us-customfakeneural",
        ):
            with self.assertRaises(ValueError, msg=f"build_essentialism_native_flow_prompt MUST reject {bad_voice}"):
                block2_ai.build_essentialism_native_flow_prompt(
                    page_key="sofia",
                    frame1_action="rotating Rootation jar at chest-high eye-level",
                    pain_hook=f"Oye probando {bad_voice}",
                    cta_line="Busca Rootation en Amazon y enlace en mi bio.",
                )
            with self.assertRaises(ValueError, msg=f"build_product_locked_prompt MUST reject {bad_voice}"):
                block2_ai.build_product_locked_prompt(
                    "Handheld smartphone chest-high video",
                    f"Narration with {bad_voice} voice",
                    page_key="sofia",
                )
            lint_res = block2_ai.lint_flow_prompt(
                f"Usa voz {bad_voice} para este gancho natural",
                "Handheld smartphone video at chest-high eye-level",
                role="hook",
            )
            self.assertFalse(lint_res["ok"], msg=f"lint_flow_prompt MUST reject {bad_voice}: {lint_res}")
            self.assertFalse(lint_res["no_edge_tts_overdub"])

        # Sanity: normal native Spanish/English text without neural voice tokens stays clean
        clean_lint = block2_ai.lint_flow_prompt(
            "Oye antes cargaba tres botes grandes en mi bolsa y nunca me los tomaba cada noche",
            "Handheld smartphone video at chest-high eye-level in warm kitchen daylight",
            role="hook",
        )
        self.assertTrue(clean_lint["ok"], msg=clean_lint)


if __name__ == "__main__":
    unittest.main()
