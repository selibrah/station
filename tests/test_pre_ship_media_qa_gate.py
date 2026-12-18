#!/usr/bin/env python3
"""Comprehensive unit tests for Tier-0 PreShipMediaQAGate ($0.00, fail-closed)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import pre_ship_media_qa_gate as qa  # noqa: E402


def _make_synthetic_9x16_mp4(
    out_mp4: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    duration_s: float = 10.0,
    color: str = "0x8B0000",
    silent_audio: bool = False,
    trailing_silence_s: float = 0.0,
    no_audio: bool = False,
) -> Path:
    """Create a fast synthetic MP4 via local ffmpeg for deterministic $0.00 testing."""
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    # Animate a moving box so freezedetect sees motion on valid reels
    vf = (
        f"color=c={color}:s={width}x{height}:r=30:d={duration_s},"
        f"drawbox=x='mod(t*180,{max(10, width - 140)})':y=400:w=120:h=120:color=white@0.85:t=fill"
    )
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", vf]
    if no_audio:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", str(out_mp4)]
    else:
        if silent_audio:
            af = f"anullsrc=r=48000:cl=stereo:d={duration_s}"
        elif trailing_silence_s > 0.0:
            active = max(1.0, duration_s - trailing_silence_s)
            af = (
                f"sine=frequency=440:sample_rate=48000:duration={active}[a1];"
                f"anullsrc=r=48000:cl=stereo:d={trailing_silence_s}[a2];"
                f"[a1][a2]concat=n=2:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11"
            )
            cmd += ["-filter_complex", af, "-map", "0:v", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-c:a", "aac", "-ar", "48000", str(out_mp4)]
            subprocess.run(cmd, check=True, timeout=30)
            return out_mp4
        else:
            af = f"sine=frequency=440:sample_rate=48000:duration={duration_s}"
        cmd += [
            "-f", "lavfi", "-i", af,
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11" if not silent_audio else "anull",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "48000",
            str(out_mp4),
        ]
    subprocess.run(cmd, check=True, timeout=30)
    return out_mp4


def _clean_vision_bundle(*, jar_ok: bool = True, ocr_items: list[dict[str, Any]] | None = None, face_events: list[dict[str, Any]] | None = None, target_has_anchor: bool = True) -> dict[str, Any]:
    return {
        "ocr_backend": "ocrmac",
        "ocr_frames": [{"ts": 1.0, "items": ocr_items or [{"text": "Rootation Berberine Gummies", "conf": 0.99, "box": [0.12, 0.64, 0.82, 0.72]}]}],
        "jar_metrics": {
            "ref_exists": True,
            "max_red_ratio": 0.14 if jar_ok else 0.0005,
            "max_hist_corr": 0.65 if jar_ok else 0.01,
            "jar_visible_frames": 3 if jar_ok else 0,
        },
        "identity": {
            "target_has_anchor": target_has_anchor,
            "face_events": face_events or [],
        },
        "dup_pairs": [],
        "errors": [],
    }


@pytest.mark.parametrize(
    "bad_text,expected_code",
    [
        ("Find it on Amazon OR BIOCULTURE.", "CAPTION_OR_ASR_CORRUPTION"),
        ("Made with BURBERRY and cinnamon.", "CAPTION_OR_ASR_CORRUPTION"),
        ("On Amazon or LINCOLN bio.", "CAPTION_OR_ASR_CORRUPTION"),
        ("Routine BURYING GUMMIES daily.", "CAPTION_OR_ASR_CORRUPTION"),
        ("Blend with salon cinnamon extract.", "CAPTION_OR_ASR_CORRUPTION"),
        ("Comenta PRECIO para recibir el enlace.", "FORBIDDEN_DM_BAIT"),
        ("Comment LINK below right now!", "FORBIDDEN_DM_BAIT"),
        ("Comment [KEYWORD] to get yours.", "FORBIDDEN_DM_BAIT"),
        ("Lose 15 lbs fast with guaranteed weight loss!", "FORBIDDEN_MEDICAL_OR_WEIGHTLOSS"),
        ("Cures diabetes and replaces Ozempic.", "FORBIDDEN_MEDICAL_OR_WEIGHTLOSS"),
        ("Inspired by Pixar and Sin City aesthetics.", "FORBIDDEN_THIRD_PARTY_BRAND"),
        ("Available next to Burberry counters.", "FORBIDDEN_THIRD_PARTY_BRAND"),
        ("Mija, estas cansada de las capsulas?", "FORBIDDEN_GENDERED_SPANISH"),
        ("Compa, amiga, listo para cambiar?", "FORBIDDEN_GENDERED_SPANISH"),
        ("Broken unicode box \u25a1 in caption.", "BROKEN_TOFU_GLYPH"),
    ],
)
def test_compliance_and_corruption_blockers(bad_text: str, expected_code: str) -> None:
    lang = "es" if expected_code == "FORBIDDEN_GENDERED_SPANISH" or "Comenta" in bad_text else "en"
    fails = qa.scan_text_compliance_and_corruptions(bad_text, lang=lang, gate="unit_test")
    codes = {f.code for f in fails}
    assert expected_code in codes, f"Expected {expected_code} in {codes} for text: {bad_text!r}"


def test_clean_synthetic_reel_passes_all_gates(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "clean_pilot.mp4")
    srt = tmp_path / "clean.srt"
    srt.write_text(
        "1\n00:00:00,200 --> 00:00:03,200\nAt 3:14 PM a giant red jar blocked the bakery.\n\n"
        "2\n00:00:03,400 --> 00:00:07,000\nTwo zero sugar berberine and Ceylon cinnamon gummies daily.\n\n"
        "3\n00:00:07,200 --> 00:00:09,800\nFind Rootation on Amazon or tap the link in my bio.\n",
        encoding="utf-8",
    )
    clean_asr = {
        "segments": [
            {"start": 0.2, "end": 3.2, "text": "At 3:14 PM a giant red jar blocked the bakery."},
            {"start": 3.4, "end": 7.0, "text": "Two zero sugar berberine and Ceylon cinnamon gummies daily."},
            {"start": 7.2, "end": 9.8, "text": "Find Rootation on Amazon or tap the link in my bio."},
        ],
        "full_text": "At 3:14 PM a giant red jar blocked the bakery. Two zero sugar berberine and Ceylon cinnamon gummies daily. Find Rootation on Amazon or tap the link in my bio.",
    }
    spec = qa.QASpec(
        mp4_path=mp4,
        persona="claire_lab_en",
        lang="en",
        expected_script=clean_asr["full_text"],
        required_keywords=("rootation", "amazon"),
        required_ingredients=("berberine", "cinnamon"),
        captions_file=srt,
        require_jar_fidelity=True,
        require_persona_face=False,
    )
    report = qa.PreShipMediaQAGate().evaluate(
        spec,
        dry_run=True,
        asr_override=clean_asr,
        vision_override=_clean_vision_bundle(jar_ok=True),
    )
    assert report.ok is True, f"Expected PASS, got failures: {report.failures}"
    assert report.verdict == "PASS"
    assert report.failure_codes == []


def test_blocks_cta_truncation_and_silent_endcard(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "truncated_tail.mp4", duration_s=10.0, trailing_silence_s=3.6)
    truncated_asr = {
        "segments": [
            {"start": 0.2, "end": 7.9, "text": "Today, the-"},
            {"start": 8.0, "end": 9.8, "text": "Tomorrow's slump is-"},
        ],
        "full_text": "Today, the- Tomorrow's slump is-",
    }
    spec = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", clip_boundaries_s=(8.0,))
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=truncated_asr, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert report.verdict == "REJECT"
    assert "MID_SENTENCE_OR_CTA_TRUNCATION" in report.failure_codes
    assert "MISSING_SPOKEN_ROOTATION" in report.failure_codes
    assert "MISSING_SPOKEN_AMAZON" in report.failure_codes
    assert "SILENT_ENDCARD_TAIL" in report.failure_codes


def test_blocks_non_vertical_silent_and_missing_jar(tmp_path: Path) -> None:
    # 16:9 horizontal + silent audio + missing red jar
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "horizontal_silent.mp4", width=1280, height=720, silent_audio=True)
    clean_asr = {
        "segments": [{"start": 0.2, "end": 9.5, "text": "Find Rootation berberine gummies on Amazon or tap bio link."}],
        "full_text": "Find Rootation berberine gummies on Amazon or tap bio link.",
    }
    spec = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", require_jar_fidelity=True)
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(jar_ok=False),
    )
    assert report.ok is False
    assert "NOT_VERTICAL_9_16" in report.failure_codes
    assert "SILENT_AUDIO_TRACK" in report.failure_codes
    assert "RED_JAR_NOT_DETECTED" in report.failure_codes


def test_blocks_cross_persona_face_leak_and_zero_hero_bystander_trap(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "marisol_carlos_leak.mp4")
    clean_asr = {
        "segments": [{"start": 0.2, "end": 9.5, "text": "Encuentras Rootation berberina en Amazon o en el enlace de mi bio."}],
        "full_text": "Encuentras Rootation berberina en Amazon o en el enlace de mi bio.",
    }
    # Simulate Carlos's bearded male face stitched into Marisol's female reel!
    leaked_vis = _clean_vision_bundle(
        jar_ok=True,
        face_events=[
            {"ts": 0.35, "area_pct": 14.5, "sim_target": 0.14, "best_other_persona": "carlos", "best_other_sim": 0.78, "gender": "M"},
        ],
    )
    spec = qa.QASpec(
        mp4_path=mp4,
        persona="marisol",
        lang="es",
        require_persona_face=True,
        is_crazy_lab=False,
    )
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=leaked_vis,
    )
    assert report.ok is False
    assert "CROSS_PERSONA_FACE_LEAK" in report.failure_codes
    assert "PERSONA_GENDER_MISMATCH" in report.failure_codes
    assert "ZERO_CONFIRMED_HERO_FRAMES" in report.failure_codes


def test_preflight_blocks_already_mastered_cross_persona_and_double_cta(tmp_path: Path) -> None:
    fake_src = tmp_path / "Sofia_Fridge9PM_Bio150_RX6600.mp4"
    fails = qa.preflight_validate_clone_inputs(
        source_mp4=fake_src,
        target_persona="lupita",
        target_lang="es",
        spoken_script="Encuentras Rootation en Amazon o en mi bio, mija.",
        enable_broll_cta=True,
    )
    codes = {f.code for f in fails}
    assert "DOUBLE_CTA_CONFIG" in codes
    assert "SOURCE_ALREADY_MASTERED" in codes
    assert "CROSS_PERSONA_SOURCE_MP4" in codes
    assert "FORBIDDEN_GENDERED_SPANISH" in codes


def test_caption_timeline_blocks_overlap_flash_cross_clip_and_malformed_time(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "bad_caps.mp4")
    clean_asr = {
        "segments": [{"start": 0.2, "end": 9.5, "text": "Find Rootation berberine gummies on Amazon or tap bio link."}],
        "full_text": "Find Rootation berberine gummies on Amazon or tap bio link.",
    }
    bad_phrases = [
        {"start": 0.10, "end": 1.50, "text": "11.47 PM IN A"},
        {"start": 1.40, "end": 1.55, "text": "FLASH"},
        {"start": 7.50, "end": 8.60, "text": "TODAY THE- WHAT'S IN"},
    ]
    spec = qa.QASpec(
        mp4_path=mp4,
        persona="claire_lab_en",
        lang="en",
        clip_boundaries_s=(8.0,),
        caption_phrases=bad_phrases,
    )
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert "MALFORMED_TIME_CAPTION" in report.failure_codes
    assert "OVERLAPPING_CAPTIONS" in report.failure_codes
    assert "UNREADABLE_FLASH_CAPTION" in report.failure_codes
    assert "CROSS_CLIP_MERGED_CAPTION" in report.failure_codes


def test_cli_exit_code_2_and_quarantine_on_reject(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "bad_cli.mp4", width=1280, height=720, no_audio=True)
    out_json = tmp_path / "verdict.json"
    proc = subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "pre_ship_media_qa_gate.py"),
            "--mp4", str(mp4),
            "--persona", "claire_lab_en",
            "--lang", "en",
            "--quarantine",
            "--out-json", str(out_json),
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 2
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["verdict"] == "REJECT"
    assert payload["quarantined_path"] is not None
    assert Path(payload["quarantined_path"]).is_file()
    assert not mp4.exists()


def test_blocks_dead_silence_over_1_2s_and_missing_endcard_spoken_cta(tmp_path: Path) -> None:
    # 1.5s trailing silence (>1.2s) MUST reject + speech ending before 2.5s endcard MUST reject
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "sil_1_5s.mp4", duration_s=10.0, trailing_silence_s=1.6)
    asr_early_end = {
        "segments": [
            {"start": 0.2, "end": 7.1, "text": "At 3 PM giant red jar. Two zero sugar berberine cinnamon gummies. Find Rootation on Amazon or bio link."},
        ],
        "full_text": "At 3 PM giant red jar. Two zero sugar berberine cinnamon gummies. Find Rootation on Amazon or bio link.",
    }
    spec = qa.QASpec(
        mp4_path=mp4,
        persona="claire_lab_en",
        lang="en",
        expected_endcard_s=2.5,
        required_ingredients=("berberine", "cinnamon"),
    )
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=asr_early_end, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert "SILENT_ENDCARD_TAIL" in report.failure_codes
    assert "SILENT_ENDCARD_NO_SPOKEN_CTA" in report.failure_codes


def test_blocks_non_48khz_av_drift_and_black_frames(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    # Build 10s video (with 1.0s black segment at t=3..4s) + 8.5s 44.1kHz audio (A/V drift = 1.5s > 0.35s)
    bad_mp4 = tmp_path / "drift_black_44k.mp4"
    vf = (
        "testsrc2=s=1080x1920:r=30:d=10.0,"
        "drawbox=x=0:y=0:w=1080:h=1920:color=black:t=fill:enable='between(t,3.0,4.2)'"
    )
    subprocess.run(
        [
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", vf,
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8.5",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "44100",
            str(bad_mp4),
        ],
        check=True, timeout=30,
    )
    clean_asr = {
        "segments": [{"start": 0.2, "end": 8.4, "text": "Find Rootation berberine cinnamon zero sugar gummies on Amazon or bio link."}],
        "full_text": "Find Rootation berberine cinnamon zero sugar gummies on Amazon or bio link.",
    }
    spec = qa.QASpec(mp4_path=bad_mp4, persona="claire_lab_en", lang="en")
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert "AUDIO_SAMPLE_RATE_DRIFT" in report.failure_codes
    assert "AV_DURATION_DRIFT" in report.failure_codes
    assert "BLACK_FRAMES_DETECTED" in report.failure_codes


def test_blocks_caption_beyond_duration_script_mismatch_and_unsafe_zone(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "bad_ass.mp4", duration_s=10.0)
    ass = tmp_path / "unsafe.ass"
    ass.write_text(
        "[Script Info]\nPlayResX: 1080\nPlayResY: 1920\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: BadBottom,Arial,62,&H00FFFFFF,&H0000FFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,2,2,80,80,80,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.20,0:00:04.50,BadBottom,,0,0,0,,COMPLETELY DIFFERENT UNRELATED TEXT\n"
        "Dialogue: 0,0:00:04.60,0:00:11.50,BadBottom,,0,0,0,,STILL SHOWING PAST END OF VIDEO\n",
        encoding="utf-8",
    )
    expected = "At three PM a giant red jar blocked the bakery door. Find Rootation on Amazon or bio link."
    clean_asr = {
        "segments": [{"start": 0.2, "end": 9.5, "text": expected}],
        "full_text": expected,
    }
    spec = qa.QASpec(
        mp4_path=mp4, persona="claire_lab_en", lang="en",
        expected_script=expected, captions_file=ass,
    )
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert "CAPTION_UNSAFE_ZONE" in report.failure_codes
    assert "CAPTION_BEYOND_VIDEO_DURATION" in report.failure_codes
    assert "CAPTION_SCRIPT_MISMATCH" in report.failure_codes


def test_blocks_final_sentence_truncation_and_m50_gibberish_ocr(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "trunc_end.mp4", duration_s=10.0)
    expected = "Two zero sugar berberine cinnamon gummies daily. Find Rootation on Amazon or tap the link in my bio."
    # Truncated final clause (dropped 'or tap the link in my bio') without trailing hyphen
    trunc_asr = {
        "segments": [
            {"start": 0.2, "end": 6.5, "text": "Two zero sugar berberine cinnamon gummies daily."},
            {"start": 6.6, "end": 8.9, "text": "Find Rootation on Amazon or"},
        ],
        "full_text": "Two zero sugar berberine cinnamon gummies daily. Find Rootation on Amazon or",
    }
    spec = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", expected_script=expected)
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=trunc_asr, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert "MID_SENTENCE_OR_CTA_TRUNCATION" in report.failure_codes

    for bad_tok in ("Berzy Flavored", "Dintary Supplanett", "Metablic Support", "Witt apple cider vinoger"):
        fails = qa.scan_text_compliance_and_corruptions(bad_tok, lang="en", gate="ocr")
        assert any(f.code == "CAPTION_OR_ASR_CORRUPTION" for f in fails), bad_tok


def test_physical_jar_label_microprint_vs_forbidden_claim_overlay(tmp_path: Path) -> None:
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "jar_micro.mp4", duration_s=10.0)
    clean_asr = {
        "segments": [{"start": 0.2, "end": 9.6, "text": "Find Rootation berberine cinnamon zero sugar gummies on Amazon or tap the link in my bio."}],
        "full_text": "Find Rootation berberine cinnamon zero sugar gummies on Amazon or tap the link in my bio.",
    }
    # Real 01_Rootation_Jar_Official.jpg microprint OCR boxes (tight 2-line ingredients + "Blood sugar balance")
    jar_ocr = [
        {"text": "erberine", "conf": 1.0, "box": [0.38, 0.50, 0.56, 0.535]},
        {"text": "gummies", "conf": 1.0, "box": [0.38, 0.515, 0.55, 0.55]},
        {"text": "Metabolic", "conf": 1.0, "box": [0.23, 0.63, 0.30, 0.655]},
        {"text": "Blood sugar", "conf": 1.0, "box": [0.35, 0.64, 0.47, 0.667]},
        {"text": "balance", "conf": 1.0, "box": [0.35, 0.66, 0.43, 0.683]},
        {"text": "With apple cider vinegar, milk", "conf": 1.0, "box": [0.23, 0.72, 0.51, 0.766]},
        {"text": "thistle, and ceylon cinnamon", "conf": 1.0, "box": [0.23, 0.74, 0.49, 0.788]},
    ]
    spec = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", expected_endcard_s=2.5)
    ok_report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(ocr_items=jar_ocr),
    )
    assert ok_report.ok is True, ok_report.failures

    # Giant burned overlay claiming "SUPPORTS HEALTHY BLOOD SUGAR" MUST still BLOCK
    bad_overlay_ocr = jar_ocr + [
        {"text": "SUPPORTS HEALTHY BLOOD SUGAR", "conf": 0.99, "box": [0.10, 0.55, 0.90, 0.64]},
    ]
    bad_report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(ocr_items=bad_overlay_ocr),
    )
    assert bad_report.ok is False
    assert "FORBIDDEN_MEDICAL_BLOOD_SUGAR" in bad_report.failure_codes


def test_blocks_m54b_gaming_hacks_salon_cinnamon_rotation_radiation_comor(tmp_path: Path) -> None:
    """M55-QA anti-gaming: NO ASR sanitization for 'salon cinnamon' and NO 'rotation' brand whitelist."""
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "gamed_asr.mp4", duration_s=10.0)
    expected = (
        "At 3 PM a giant red jar blocked the bakery. Two zero sugar berberine and Ceylon cinnamon gummies "
        "for a calmer routine. Find Rootation berberine gummies on Amazon or tap the link in my bio."
    )
    bad_asr = {
        "segments": [
            {"start": 0.1, "end": 4.0, "text": "At 3 PM a giant red jar blocked the bakery."},
            {"start": 4.1, "end": 7.4, "text": "Two zero sugar burberine and salon cinnamon gummies for a comor routine."},
            {"start": 7.5, "end": 9.8, "text": "Find rotation, burberine gummies on Amazon or tap the link in my bio."},
        ],
        "full_text": (
            "At 3 PM a giant red jar blocked the bakery. "
            "Two zero sugar burberine and salon cinnamon gummies for a comor routine. "
            "Find rotation, burberine gummies on Amazon or tap the link in my bio."
        ),
    }
    spec = qa.QASpec(
        mp4_path=mp4,
        persona="claire_lab_en",
        lang="en",
        expected_script=expected,
        required_keywords=("rootation", "amazon"),
        required_ingredients=("berberine", "cinnamon"),
        expected_endcard_s=2.0,
    )
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=bad_asr, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert "MISSING_SPOKEN_ROOTATION" in report.failure_codes
    assert "DROPPED_INGREDIENT_BERBERINE" in report.failure_codes
    assert "CAPTION_OR_ASR_CORRUPTION" in report.failure_codes

    # Direct scanner MUST block all mispronounced brand/ingredient tokens
    for bad_tok in ("rotation berberine", "radiation berberine", "salon cinnamon", "comor", "Find rotation, burberine"):
        fails = qa.scan_text_compliance_and_corruptions(bad_tok, lang="en", gate="asr_compliance")
        assert any(f.code == "CAPTION_OR_ASR_CORRUPTION" for f in fails), f"Did not block {bad_tok!r}"


def test_blocks_cold_start_mute_tight_dead_silence_and_digital_zero_vacuum(tmp_path: Path) -> None:
    """M55-QA Blind Spot #1: cold-start mute >0.25s, mid silence >0.65s, and -120dBFS digital-zero vacuum."""
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    mp4 = tmp_path / "cold_start_vacuum.mp4"
    vf = (
        "color=c=0x8B0000:s=1080x1920:r=30:d=10.0,"
        "drawbox=x='mod(t*180,940)':y=400:w=120:h=120:color=white@0.85:t=fill"
    )
    # 0.50s leading digital zero + 3.0s tone + 0.80s digital zero gap + 5.7s tone
    af = (
        "anullsrc=r=48000:cl=stereo:d=0.50[z0];"
        "sine=frequency=440:sample_rate=48000:duration=3.00[a1];"
        "anullsrc=r=48000:cl=stereo:d=0.80[z1];"
        "sine=frequency=440:sample_rate=48000:duration=5.70[a2];"
        "[z0][a1][z1][a2]concat=n=4:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    )
    subprocess.run(
        [
            ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", vf,
            "-filter_complex", af, "-map", "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "48000", str(mp4),
        ],
        check=True, timeout=30,
    )
    asr = {
        "segments": [
            {"start": 0.50, "end": 3.50, "text": "At 3 PM a giant red jar blocked the bakery."},
            {"start": 4.30, "end": 9.80, "text": "Find Rootation berberine cinnamon gummies on Amazon or bio link."},
        ],
        "full_text": "At 3 PM a giant red jar blocked the bakery. Find Rootation berberine cinnamon gummies on Amazon or bio link.",
    }
    spec = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", expected_endcard_s=2.0)
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=asr, vision_override=_clean_vision_bundle(),
    )
    assert report.ok is False
    assert "COLD_START_MUTE_HOOK" in report.failure_codes
    assert "DEAD_SILENCE_GAP" in report.failure_codes
    assert "DIGITAL_ZERO_VACUUM" in report.failure_codes


def test_blocks_burned_pixel_safe_zones_and_duplicate_endcard_cta(tmp_path: Path) -> None:
    """M55-QA Blind Spot #2: real burned-pixel safe-zone (y<=0.76, x<=0.87) & duplicate semantic End-Card CTA."""
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "unsafe_burned_pixels.mp4", duration_s=10.0)
    clean_asr = {
        "segments": [{"start": 0.1, "end": 9.6, "text": "Find Rootation berberine gummies on Amazon or tap the link in my bio."}],
        "full_text": "Find Rootation berberine gummies on Amazon or tap the link in my bio.",
    }
    bad_vis = _clean_vision_bundle(
        ocr_items=[
            {"text": "TWO ZERO-SUGAR GUMMIES", "conf": 0.99, "box": [0.06, 0.78, 0.94, 0.83]},
            {"text": "Search on Amazon: Rootation Berberine Gummies", "conf": 0.99, "box": [0.10, 0.52, 0.85, 0.55]},
            {"text": "Or tap the link in my bio", "conf": 0.99, "box": [0.25, 0.58, 0.75, 0.61]},
            {"text": "GUMMIES ON AMAZON, OR TAP THE LINK IN MY BIO", "conf": 0.99, "box": [0.10, 0.79, 0.86, 0.84]},
        ],
    )
    bad_vis["ocr_frames"][0]["ts"] = 8.5  # inside endcard window
    spec = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", expected_endcard_s=2.5)
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=bad_vis,
    )
    assert report.ok is False
    assert "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION" in report.failure_codes
    assert "BURNED_PIXEL_RIGHT_RAIL_VIOLATION" in report.failure_codes
    assert "DUPLICATE_ON_SCREEN_CTA" in report.failure_codes


def test_blocks_endcard_white_box_jar_gibberish_and_floating_2d_sticker(tmp_path: Path) -> None:
    """M55-QA Blind Spot #3: End-Card white box, jar OCR gibberish, and unblended 2D-sticker overlay."""
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "visual_defects.mp4", duration_s=10.0)
    clean_asr = {
        "segments": [{"start": 0.1, "end": 9.6, "text": "Find Rootation berberine gummies on Amazon or tap the link in my bio."}],
        "full_text": "Find Rootation berberine gummies on Amazon or tap the link in my bio.",
    }
    vis = _clean_vision_bundle(
        ocr_items=[
            {"text": "berberine", "conf": 0.99, "box": [0.26, 0.30, 0.62, 0.34]},
            {"text": "Petabolic", "conf": 0.99, "box": [0.26, 0.42, 0.32, 0.44]},
            {"text": "TOERISE", "conf": 0.55, "box": [0.71, 0.32, 0.79, 0.62]},
            {"text": "295a", "conf": 0.99, "box": [0.72, 0.35, 0.79, 0.50]},
            {"text": "60 Cumi:", "conf": 0.99, "box": [0.66, 0.60, 0.73, 0.62]},
        ],
    )
    vis["jar_metrics"]["endcard_white_boxes"] = [
        {"ts": 8.5, "box": [283, 421, 517, 517], "red_in_box": 0.55, "corners": [0.89, 0.87, 0.86, 0.84]},
    ]
    vis["jar_metrics"]["sticker_overlay_anomalies"] = [
        {"ts": 2.0, "max_h_run": 0.35, "max_v_run": 0.18, "reason": "unblended_2d_rectangular_overlay"},
    ]
    spec = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", expected_endcard_s=2.5)
    report = qa.PreShipMediaQAGate().evaluate(
        spec, dry_run=True, asr_override=clean_asr, vision_override=vis,
    )
    assert report.ok is False
    assert "ENDCARD_UNMASKED_WHITE_BOX" in report.failure_codes
    assert "JAR_OCR_GIBBERISH" in report.failure_codes
    assert "FLOATING_2D_STICKER_OVERLAY" in report.failure_codes


def test_anti_self_grading_lock_requires_independent_auditor(tmp_path: Path) -> None:
    """M55-QA Blind Spot #4: runs without --independent-auditor are NEVER self-crowned READY_TO_POST."""
    mp4 = _make_synthetic_9x16_mp4(tmp_path / "self_grade_test.mp4", duration_s=10.0)
    clean_asr = {
        "segments": [{"start": 0.1, "end": 9.6, "text": "Find Rootation berberine gummies on Amazon or tap the link in my bio."}],
        "full_text": "Find Rootation berberine gummies on Amazon or tap the link in my bio.",
    }
    # 1. No independent auditor -> PENDING_BLIND_CARBON_AUDIT
    spec_unverified = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en")
    rep1 = qa.PreShipMediaQAGate().evaluate(
        spec_unverified, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(),
    )
    assert rep1.ok is True
    assert rep1.release_status == "PENDING_BLIND_CARBON_AUDIT"
    assert rep1.independent_blind_verified is False
    assert rep1.to_dict()["release_status"] == "PENDING_BLIND_CARBON_AUDIT"

    # 2. Self-grading attempt ("self" / "builder") MUST stay PENDING_BLIND_CARBON_AUDIT
    spec_self = qa.QASpec(mp4_path=mp4, persona="claire_lab_en", lang="en", independent_auditor="self")
    rep_self = qa.PreShipMediaQAGate().evaluate(
        spec_self, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(),
    )
    assert rep_self.release_status == "PENDING_BLIND_CARBON_AUDIT"
    assert rep_self.independent_blind_verified is False

    # 3. Genuine independent blind auditor recorded -> BLIND_AUDIT_VERIFIED
    spec_verified = qa.QASpec(
        mp4_path=mp4, persona="claire_lab_en", lang="en", independent_auditor="gemini-4-carbon-high",
    )
    rep2 = qa.PreShipMediaQAGate().evaluate(
        spec_verified, dry_run=True, asr_override=clean_asr, vision_override=_clean_vision_bundle(),
    )
    assert rep2.ok is True
    assert rep2.release_status == "BLIND_AUDIT_VERIFIED"
    assert rep2.independent_auditor == "gemini-4-carbon-high"
    assert rep2.independent_blind_verified is True

    # 4. CLI parser accepts --independent-auditor
    args = qa.build_parser().parse_args(["--mp4", str(mp4), "--independent-auditor", "gemini-4-carbon-high"])
    assert args.independent_auditor == "gemini-4-carbon-high"


def test_real_cv_white_box_endcard_and_floating_2d_sticker_detection(tmp_path: Path) -> None:
    """Real OpenCV vision-bundle verification (no mocks) for white-box End-Card vs clean RGBA cutout and 2D sticker."""
    from PIL import Image, ImageDraw

    jar_jpg = qa.DEFAULT_JAR_REF
    if not jar_jpg.is_file():
        pytest.skip("Canonical jar reference missing")

    # 1. Dark End-Card with unmasked white-box JPG pasted onto near-black canvas -> MUST detect white box
    ec_bad = Image.new("RGB", (1080, 1920), (14, 14, 20))
    jar_im = Image.open(jar_jpg).convert("RGB").resize((520, 520))
    ec_bad.paste(jar_im, (280, 420))
    ec_bad_p = tmp_path / "endcard_whitebox.jpg"
    ec_bad.save(ec_bad_p, quality=95)

    # 2. Dark End-Card with clean transparent cutout (red jar directly on dark bg, NO white corners) -> MUST NOT flag
    ec_clean = Image.new("RGB", (1080, 1920), (14, 14, 20))
    draw = ImageDraw.Draw(ec_clean)
    draw.rounded_rectangle([320, 450, 760, 960], radius=60, fill=(175, 22, 32))
    ec_clean_p = tmp_path / "endcard_clean.jpg"
    ec_clean.save(ec_clean_p, quality=95)

    # 3. Live light scene with flat unblended 2D rectangular jar crop pasted in the middle -> MUST flag 2D sticker
    scene = Image.new("RGB", (1080, 1920), (185, 195, 205))
    scene.paste(jar_im.resize((440, 460)), (220, 360))
    scene_p = tmp_path / "floating_sticker.jpg"
    scene.save(scene_p, quality=95)

    gate = qa.PreShipMediaQAGate()
    spec = qa.QASpec(mp4_path=tmp_path / "dummy.mp4", require_jar_fidelity=True)

    vis_bad_ec = gate._run_vision_bundle(spec, [(16.0, ec_bad_p)])
    assert len(vis_bad_ec["jar_metrics"].get("endcard_white_boxes") or []) >= 1, vis_bad_ec["jar_metrics"]

    vis_clean_ec = gate._run_vision_bundle(spec, [(16.0, ec_clean_p)])
    assert len(vis_clean_ec["jar_metrics"].get("endcard_white_boxes") or []) == 0, vis_clean_ec["jar_metrics"]

    vis_sticker = gate._run_vision_bundle(spec, [(2.0, scene_p)])
    assert len(vis_sticker["jar_metrics"].get("sticker_overlay_anomalies") or []) >= 1, vis_sticker["jar_metrics"]
