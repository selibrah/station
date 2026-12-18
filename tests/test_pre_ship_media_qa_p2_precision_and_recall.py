#!/usr/bin/env python3
"""FP Council P2 Precision Calibration (RCS-1..7) & 100% P0-Killer Recall Regression Suite.

Zero PIL dependency (uses stdlib + ffmpeg + vision_v4 OpenCV bundle) so it runs 100%
hermetically under `uv run --offline --with pytest --with duckdb --with pyyaml pytest`.
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "apps" / "node-control") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "apps" / "node-control"))

from scripts import pre_ship_media_qa_gate as qa  # noqa: E402


def _make_9x16_mp4(
    out_path: Path,
    *,
    duration_s: float = 11.0,
    audio_volume_db: float = 0.0,
    lead_silence_s: float = 0.0,
    color_hex: str = "0x8B0000",
    size: str = "720x1280",
) -> Path:
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    # Moving drawbox prevents freezedetect; loudnorm guarantees -14.0 LUFS for mastered clips
    vf = f"color=c={color_hex}:s={size}:r=30:d={duration_s:.3f},drawbox=x='mod(t*140,520)':y=300:w=120:h=120:color=white:t=fill"
    if lead_silence_s > 0.0:
        active_d = max(0.5, duration_s - lead_silence_s)
        tone = (
            f"sine=frequency=440:sample_rate=48000:duration={active_d:.3f},loudnorm=I=-14:TP=-1.5:LRA=11"
            if audio_volume_db == 0.0
            else f"sine=frequency=440:sample_rate=48000:duration={active_d:.3f},loudnorm=I=-14:TP=-1.5:LRA=11,volume={audio_volume_db:.1f}dB"
        )
        af = (
            f"anullsrc=r=48000:cl=mono:d={lead_silence_s:.3f}[s0];"
            f"{tone}[s1];"
            f"[s0][s1]concat=n=2:v=0:a=1[aout]"
        )
        cmd = [
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", vf,
            "-filter_complex", af,
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "1",
            str(out_path),
        ]
    else:
        af = (
            "loudnorm=I=-14:TP=-1.5:LRA=11"
            if audio_volume_db == 0.0
            else f"loudnorm=I=-14:TP=-1.5:LRA=11,volume={audio_volume_db:.1f}dB"
        )
        cmd = [
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", vf,
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={duration_s:.3f}",
            "-af", af,
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "1",
            "-shortest", str(out_path),
        ]
    subprocess.run(cmd, check=True, timeout=45)
    return out_path


def _clean_vis(ocr_frames: list[dict[str, Any]] | None = None, **jar_overrides: Any) -> dict[str, Any]:
    jm: dict[str, Any] = {
        "ref_exists": True,
        "max_red_ratio": 0.14,
        "max_hist_corr": 0.48,
        "jar_visible_frames": 4,
        "endcard_white_boxes": [],
        "sticker_overlay_anomalies": [],
    }
    jm.update(jar_overrides)
    if ocr_frames is None:
        ocr_frames = [
            {"ts": 1.5, "items": [{"text": "rootation", "conf": 0.96, "box": [0.65, 0.45, 0.72, 0.62], "in_jar_roi": True, "jar_roi_containment": 0.95}]},
            {"ts": 3.0, "items": [{"text": "rootation", "conf": 0.95, "box": [0.65, 0.45, 0.72, 0.62], "in_jar_roi": True, "jar_roi_containment": 0.95}]},
            {"ts": 5.0, "items": [{"text": "berberine", "conf": 0.96, "box": [0.60, 0.64, 0.76, 0.69], "in_jar_roi": True, "jar_roi_containment": 0.98}]},
        ]
    return {
        "ocr_backend": "ocrmac",
        "ocr_frames": ocr_frames,
        "jar_metrics": jm,
        "identity": {"target_has_anchor": False, "face_events": []},
        "dup_pairs": [],
        "errors": [],
    }


def _clean_asr(text: str = "Two zero sugar Rootation berberine gummies on Amazon or tap the link in my bio.", first_tok: float | None = 0.08) -> dict[str, Any]:
    return {
        "segments": [{"start": 0.05, "end": 10.5, "text": text}],
        "full_text": text,
        "first_token_onset_s": first_tok,
    }


def _gen_cv_test_images(tmp_path: Path) -> dict[str, Path]:
    """Generate real CV test JPGs using vision_v4/.venv/bin/python (cv2+numpy, zero host PIL)."""
    vision_py = qa.DEFAULT_VISION_VENV_PY
    if not vision_py.is_file():
        pytest.skip("vision_v4/.venv/bin/python not available")
    out_dir = tmp_path / "cv_imgs"
    out_dir.mkdir(parents=True, exist_ok=True)
    script = r"""
import sys
from pathlib import Path
import cv2, numpy as np

out_dir = Path(sys.argv[1])
jar_ref = Path(sys.argv[2])
jar = cv2.imread(str(jar_ref))
assert jar is not None, "Missing jar ref"

# 1. Lupita-style terracotta cardigan (35% muted warm red-brown) + authentic crimson jar cutout
cardigan = np.full((1280, 720, 3), (210, 215, 220), dtype=np.uint8)
# Muted terracotta cardigan covering torso (HSV ~ H=8, S=105, V=145 -> triggers global red_mask!)
cardigan[620:1280, 40:500] = (75, 92, 155)
# Authentic crimson jar crop pasted seamlessly on right hand side
jar_crop = cv2.resize(jar[80:920, 180:820], (210, 310))
cardigan[480:790, 460:670] = jar_crop
cv2.imwrite(str(out_dir / "cardigan_plus_jar.jpg"), cardigan)

# 2. Wrong-color jars (blue, green, neon orange, washed-out pink) — MUST FAIL jar fidelity
for name, bgr in [
    ("wrong_blue_jar.jpg", (220, 60, 20)),
    ("wrong_green_jar.jpg", (40, 185, 50)),
    ("wrong_orange_jar.jpg", (0, 140, 255)),
    ("wrong_pink_jar.jpg", (180, 105, 255)),
]:
    im = np.full((1280, 720, 3), (205, 205, 205), dtype=np.uint8)
    im[460:860, 240:480] = bgr
    cv2.imwrite(str(out_dir / name), im)

# 3. Open kitchen cabinet lines (horizontal countertop + disconnected vertical wall seam) + rounded 3D jar — MUST NOT fire sticker
kitchen = np.full((1920, 1080, 3), (185, 190, 195), dtype=np.uint8)
# Organic rounded crimson jar (not a flat sharp-cornered 2D rectangle) so ratio >= 0.03 enters sticker branch
cv2.ellipse(kitchen, (820, 920), (140, 220), 0, 0, 360, (30, 30, 180), -1)
# Long horizontal countertop edge across bottom
kitchen[1450:1920, :] = (90, 95, 100)
# Disconnected vertical doorframe edge on far left
kitchen[200:900, 0:180] = (70, 75, 80)
cv2.imwrite(str(out_dir / "open_kitchen_lines.jpg"), kitchen)

# 4. Flat pasted 2D rectangular sticker card over live scene — MUST FIRE FLOATING_2D_STICKER_OVERLAY
sticker = np.full((1920, 1080, 3), (185, 195, 205), dtype=np.uint8)
sticker[360:820, 220:660] = cv2.resize(jar, (440, 460))
cv2.imwrite(str(out_dir / "pasted_2d_sticker.jpg"), sticker)

# 4b. Flat pasted 2D rectangular sticker card with r=14px rounded corners — MUST STILL FIRE FLOATING_2D_STICKER_OVERLAY
rounded = np.full((1920, 1080, 3), (185, 195, 205), dtype=np.uint8)
card = cv2.resize(jar, (440, 460))
mask = np.zeros((460, 440), dtype=np.uint8)
r = 14
cv2.rectangle(mask, (r, 0), (440 - r, 460), 255, -1)
cv2.rectangle(mask, (0, r), (440, 460 - r), 255, -1)
for cx, cy in ((r, r), (440 - r, r), (r, 460 - r), (440 - r, 460 - r)):
    cv2.circle(mask, (cx, cy), r, 255, -1)
roi_r = rounded[360:820, 220:660]
roi_r[mask == 255] = card[mask == 255]
cv2.imwrite(str(out_dir / "rounded_2d_sticker_r14.jpg"), rounded)

# 5. Scene-cut vs talking-head dHash sequences
# Scene A: vertical gradient + bright right block
scene_a = np.zeros((320, 180, 3), dtype=np.uint8)
scene_a[:, :90] = (20, 20, 20)
scene_a[:, 90:] = (230, 230, 230)
scene_a[40:120, 20:80] = (240, 240, 240)
# Scene A slight talking-head micro-motion (still dHash <= 5)
scene_a2 = scene_a.copy()
scene_a2[100:110, 40:50] = (120, 120, 120)
# Scene B: completely different B-roll cut (horizontal inverted stripes -> dHash >= 25)
scene_b = np.zeros((320, 180, 3), dtype=np.uint8)
scene_b[:160, :] = (235, 235, 235)
scene_b[160:, :] = (15, 15, 15)
scene_b[180:260, 10:170] = (240, 240, 240)

cv2.imwrite(str(out_dir / "scene_a1.jpg"), scene_a)
cv2.imwrite(str(out_dir / "scene_a2.jpg"), scene_a2)
cv2.imwrite(str(out_dir / "scene_b.jpg"), scene_b)
"""
    subprocess.run([str(vision_py), "-c", script, str(out_dir), str(qa.DEFAULT_JAR_REF)], check=True, timeout=30)
    return {p.stem: p for p in out_dir.glob("*.jpg")}


# ---------------------------------------------------------------------------
# RCS-1: Spatial Jar-ROI Exemption + Vertical 'rootation' + Intra-Jar Collisions
# ---------------------------------------------------------------------------

def test_rcs1_exempts_physical_jar_labels_and_blocks_ui_pills_and_caption_over_jar(tmp_path: Path) -> None:
    mp4 = _make_9x16_mp4(tmp_path / "rcs1.mp4")
    gate = qa.PreShipMediaQAGate()
    spec = qa.QASpec(mp4_path=mp4, persona="sofia", lang="es", required_keywords=("rootation", "amazon"))

    # 1. Physical jar held in lower-right corner (y_bottom=0.88, x_right=0.98) with vertical 'rootation' + stacked 'berberine'/'gummies' -> 0 FPs
    vis_jar_clean = _clean_vis(ocr_frames=[
        {"ts": 1.5, "items": [
            {"text": "rootation", "conf": 0.94, "box": [0.91, 0.68, 0.97, 0.85], "in_jar_roi": True, "jar_roi_containment": 0.92},
            {"text": "berberine", "conf": 0.99, "box": [0.72, 0.78, 0.95, 0.845], "in_jar_roi": True, "jar_roi_containment": 0.96},
            {"text": "gummies", "conf": 0.99, "box": [0.73, 0.81, 0.94, 0.875], "in_jar_roi": True, "jar_roi_containment": 0.96},
            {"text": "BRE C-TRE", "conf": 0.70, "box": [0.76, 0.85, 0.92, 0.885], "in_jar_roi": True, "jar_roi_containment": 0.95},
        ]},
        {"ts": 3.0, "items": [
            {"text": "rootation", "conf": 0.95, "box": [0.91, 0.68, 0.97, 0.85], "in_jar_roi": True, "jar_roi_containment": 0.92},
        ]},
    ])
    rep_clean = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr(), vision_override=vis_jar_clean)
    assert rep_clean.ok is True, f"Unexpected blocks on physical jar ROI: {rep_clean.failure_codes}"
    assert rep_clean.metrics.get("ocr_jar_roi_exemptions", 0) >= 4

    # 2. Non-jar Flow hallucinated bottom pills + red-bg promo banners -> 100% BLOCKED (even if in_jar_roi=True!)
    for bad_txt, bad_box, roi_flag in [
        ("enlace directo en mi bio", [0.27, 0.93, 0.78, 0.96], False),
        ("@ LATTAHLIMA.NOW", [0.29, 0.93, 0.69, 0.96], False),
        ("FLASH SALE NOW", [0.20, 0.82, 0.80, 0.88], True),
        ("PROMO #AD AMAZON", [0.18, 0.80, 0.92, 0.86], True),
    ]:
        vis_pill = _clean_vis(ocr_frames=[
            {"ts": 1.5, "items": [
                {"text": "rootation", "conf": 0.95, "box": [0.65, 0.45, 0.72, 0.62], "in_jar_roi": True, "jar_roi_containment": 0.95},
                {"text": "berberine", "conf": 0.95, "box": [0.60, 0.64, 0.76, 0.69], "in_jar_roi": True, "jar_roi_containment": 0.95},
                {"text": bad_txt, "conf": 0.98, "box": bad_box, "in_jar_roi": roi_flag, "jar_roi_containment": 0.9 if roi_flag else 0.0},
            ]},
        ])
        rep_pill = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr(), vision_override=vis_pill)
        assert rep_pill.ok is False, f"Failed to block non-jar overlay: {bad_txt}"
        assert "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION" in rep_pill.failure_codes

    # 3. Burned caption colliding OVER physical jar text (one non-jar + one jar) -> MUST BLOCK COLLIDING_ON_SCREEN_TEXT!
    vis_overlap = _clean_vis(ocr_frames=[
        {"ts": 2.0, "items": [
            {"text": "rootation", "conf": 0.95, "box": [0.65, 0.45, 0.72, 0.62], "in_jar_roi": True, "jar_roi_containment": 0.95},
            {"text": "berberine", "conf": 0.96, "box": [0.25, 0.55, 0.58, 0.61], "in_jar_roi": True, "jar_roi_containment": 0.95},
            {"text": "TWO GUMMIES BEFORE DINNER", "conf": 0.99, "box": [0.20, 0.54, 0.80, 0.62], "in_jar_roi": False, "jar_roi_containment": 0.20},
        ]},
    ])
    rep_ov = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr(), vision_override=vis_overlap)
    assert rep_ov.ok is False
    assert "COLLIDING_ON_SCREEN_TEXT" in rep_ov.failure_codes


# ---------------------------------------------------------------------------
# RCS-2: Jar-ROI Cropped Histogram Correlation + 100% Wrong-Color Jar Recall
# ---------------------------------------------------------------------------

def test_rcs2_real_cv_jar_roi_passes_cardigan_and_blocks_wrong_color_jars(tmp_path: Path) -> None:
    imgs = _gen_cv_test_images(tmp_path)
    gate = qa.PreShipMediaQAGate()
    spec = qa.QASpec(mp4_path=tmp_path / "dummy.mp4", require_jar_fidelity=True, is_crazy_lab=False)

    # Terracotta cardigan + authentic crimson jar -> MUST PASS jar color fidelity
    vis_ok = gate._run_vision_bundle(spec, [(1.5, imgs["cardigan_plus_jar"])])
    jm_ok = vis_ok["jar_metrics"]
    assert jm_ok.get("ref_exists") is True
    assert float(jm_ok.get("max_hist_corr", -1.0)) >= 0.12, f"Cardigan jar-ROI corr failed: {jm_ok}"
    assert int(jm_ok.get("jar_visible_frames", 0)) >= 1

    # Wrong-color jars -> 100% BLOCKED via RED_JAR_NOT_DETECTED or JAR_COLOR_FIDELITY_DRIFT
    for name in ("wrong_blue_jar", "wrong_green_jar", "wrong_orange_jar", "wrong_pink_jar"):
        vis_bad = gate._run_vision_bundle(spec, [(1.5, imgs[name])])
        failures: list[qa.GateFailure] = []
        metrics: dict[str, Any] = {}
        gate._gate_jar_fidelity_and_broll(spec, vis_bad, metrics, failures)
        codes = {f.code for f in failures if f.severity == "BLOCK"}
        assert codes & {"RED_JAR_NOT_DETECTED", "JAR_COLOR_FIDELITY_DRIFT"}, f"{name} bypassed jar gate: {vis_bad['jar_metrics']}"


# ---------------------------------------------------------------------------
# RCS-3: Multi-Frame Persistence + Cylindrical Tilt vs Severe Gibberish Recall
# ---------------------------------------------------------------------------

def test_rcs3_suppresses_single_frame_tilt_and_microprint_but_blocks_severe_and_persistent_gibberish(tmp_path: Path) -> None:
    mp4 = _make_9x16_mp4(tmp_path / "rcs3.mp4")
    gate = qa.PreShipMediaQAGate()
    spec = qa.QASpec(mp4_path=mp4, persona="ray", lang="en")

    # 1. Ray W5 V2 pattern: 1-frame cylindrical tilt 'rootatic' + tiny 720p microprint 'Flavose' with >=2 clean 'rootation' frames -> PASS
    vis_ray = _clean_vis(ocr_frames=[
        {"ts": 1.5, "items": [
            {"text": "berberine", "conf": 0.98, "box": [0.55, 0.52, 0.72, 0.56], "in_jar_roi": True},
            {"text": "rootatic", "conf": 0.62, "box": [0.73, 0.48, 0.78, 0.64], "in_jar_roi": True},
            {"text": "Flavose", "conf": 0.55, "box": [0.58, 0.62, 0.68, 0.638], "in_jar_roi": True},
        ]},
        {"ts": 3.0, "items": [
            {"text": "rootation", "conf": 0.96, "box": [0.73, 0.48, 0.78, 0.64], "in_jar_roi": True},
            {"text": "berberine", "conf": 0.98, "box": [0.55, 0.52, 0.72, 0.56], "in_jar_roi": True},
        ]},
        {"ts": 5.0, "items": [
            {"text": "rootation", "conf": 0.95, "box": [0.73, 0.48, 0.78, 0.64], "in_jar_roi": True},
            {"text": "gummies", "conf": 0.98, "box": [0.55, 0.57, 0.72, 0.61], "in_jar_roi": True},
        ]},
    ])
    rep_ray = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr(), vision_override=vis_ray)
    assert rep_ray.ok is True, f"Ray tilt FP not eliminated: {rep_ray.failure_codes}"

    # 2. Hard severe gibberish on even 1 single frame -> 100% BLOCKED
    for severe_tok in ("Bezzy", "Berzy", "Petabolic", "295a", "10417y", "B4179", "KIUB1"):
        vis_sev = _clean_vis(ocr_frames=[
            {"ts": 1.5, "items": [
                {"text": "berberine", "conf": 0.96, "box": [0.55, 0.52, 0.72, 0.56], "in_jar_roi": True},
                {"text": severe_tok, "conf": 0.80, "box": [0.55, 0.58, 0.68, 0.62], "in_jar_roi": True},
            ]},
            {"ts": 3.0, "items": [
                {"text": "rootation", "conf": 0.96, "box": [0.73, 0.48, 0.78, 0.64], "in_jar_roi": True},
            ]},
        ])
        rep_sev = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr(), vision_override=vis_sev)
        assert rep_sev.ok is False and "JAR_OCR_GIBBERISH" in rep_sev.failure_codes, f"Missed severe gibberish {severe_tok}"

    # 3. Persistent >=2-frame large soft mutation -> 100% BLOCKED
    vis_pers = _clean_vis(ocr_frames=[
        {"ts": 1.5, "items": [
            {"text": "gummies", "conf": 0.96, "box": [0.55, 0.57, 0.72, 0.61], "in_jar_roi": True},
            {"text": "berberino", "conf": 0.90, "box": [0.55, 0.50, 0.75, 0.545], "in_jar_roi": True},
        ]},
        {"ts": 3.0, "items": [
            {"text": "gummies", "conf": 0.96, "box": [0.55, 0.57, 0.72, 0.61], "in_jar_roi": True},
            {"text": "berberino", "conf": 0.91, "box": [0.55, 0.50, 0.75, 0.545], "in_jar_roi": True},
        ]},
    ])
    rep_pers = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr(), vision_override=vis_pers)
    assert rep_pers.ok is False and "JAR_OCR_GIBBERISH" in rep_pers.failure_codes


# ---------------------------------------------------------------------------
# RCS-4: Closed-Rectangle 2D Sticker Verification + Gate Decoupling
# ---------------------------------------------------------------------------

def test_rcs4_real_cv_sticker_ignores_open_cabinets_blocks_2d_paste_and_decouples_jar_gate(tmp_path: Path) -> None:
    imgs = _gen_cv_test_images(tmp_path)
    gate = qa.PreShipMediaQAGate()
    spec = qa.QASpec(mp4_path=tmp_path / "dummy.mp4", require_jar_fidelity=True, is_crazy_lab=False)

    # Open kitchen countertop + disconnected vertical wall seam -> 0 sticker FPs
    vis_kitchen = gate._run_vision_bundle(spec, [(1.5, imgs["open_kitchen_lines"])])
    assert len(vis_kitchen["jar_metrics"].get("sticker_overlay_anomalies") or []) == 0

    # Pasted flat 2D rectangular sticker card -> 100% DETECTED + gate='visual_overlay' (does NOT poison jar_visual_passed!)
    vis_paste = gate._run_vision_bundle(spec, [(2.0, imgs["pasted_2d_sticker"])])
    assert len(vis_paste["jar_metrics"].get("sticker_overlay_anomalies") or []) >= 1

    failures: list[qa.GateFailure] = []
    metrics: dict[str, Any] = {}
    gate._gate_jar_fidelity_and_broll(spec, vis_paste, metrics, failures)
    st_fails = [f for f in failures if f.code == "FLOATING_2D_STICKER_OVERLAY"]
    assert len(st_fails) == 1
    assert st_fails[0].severity == "BLOCK"
    assert st_fails[0].gate == "visual_overlay"
    assert metrics["jar_visual_passed"] is True


# ---------------------------------------------------------------------------
# RCS-5: LUFS-Normalized Onset + Bounded Whisper Fusion vs True Mute Recall
# ---------------------------------------------------------------------------

def test_rcs5_quiet_raw_immediate_speech_passes_while_true_mute_hooks_block(tmp_path: Path) -> None:
    gate = qa.PreShipMediaQAGate()

    # 1. Quiet (-23 LUFS) immediate audio -> must NOT fire COLD_START_MUTE_HOOK (only LOUDNESS_OUT_OF_RANGE)
    mp4_quiet_ok = _make_9x16_mp4(tmp_path / "quiet_ok.mp4", audio_volume_db=-10.0, lead_silence_s=0.0)
    spec_q = qa.QASpec(mp4_path=mp4_quiet_ok, persona="lupita", lang="es")
    rep_q = gate.evaluate(spec_q, dry_run=True, asr_override=_clean_asr(first_tok=0.08), vision_override=_clean_vis())
    assert "COLD_START_MUTE_HOOK" not in rep_q.failure_codes

    # 2. Mastered (-14 LUFS) with 0.55s mute hook -> MUST BLOCK COLD_START_MUTE_HOOK
    mp4_master_mute = _make_9x16_mp4(tmp_path / "master_mute.mp4", audio_volume_db=0.0, lead_silence_s=0.55)
    rep_mm = gate.evaluate(qa.QASpec(mp4_path=mp4_master_mute, persona="ray", lang="en"), dry_run=True, asr_override=_clean_asr(first_tok=0.55), vision_override=_clean_vis())
    assert "COLD_START_MUTE_HOOK" in rep_mm.failure_codes

    # 3. Quiet (-23 LUFS) with 0.85s genuine mute intro -> MUST BLOCK even if Whisper hallucinates 0.08s token onset! (P0B_FAIL_01 lock)
    mp4_quiet_mute = _make_9x16_mp4(tmp_path / "quiet_mute.mp4", audio_volume_db=-10.0, lead_silence_s=0.85)
    rep_qm = gate.evaluate(qa.QASpec(mp4_path=mp4_quiet_mute, persona="lupita", lang="es"), dry_run=True, asr_override=_clean_asr(first_tok=0.08), vision_override=_clean_vis())
    assert "COLD_START_MUTE_HOOK" in rep_qm.failure_codes


# ---------------------------------------------------------------------------
# RCS-6: Spanish Whisper Phonetic Expansion + Corruption Lock
# ---------------------------------------------------------------------------

def test_rcs6_spanish_phonetic_aliases_and_strict_omission_corruption_locks(tmp_path: Path) -> None:
    mp4 = _make_9x16_mp4(tmp_path / "rcs6.mp4")
    gate = qa.PreShipMediaQAGate()
    spec = qa.QASpec(mp4_path=mp4, persona="lupita", lang="es", required_keywords=("rootation", "amazon"))

    # Verified Spanish phonetic variants accepted ONLY when jar_visual_passed AND ocr_rootation_matched
    for variant in ("ruteción", "rutasión", "rutesion", "rurutación", "rotation"):
        asr = _clean_asr(f"Dos gomitas sin azucar de {variant} en Amazon Estados Unidos, toca el enlace en mi bio.")
        rep = gate.evaluate(spec, dry_run=True, asr_override=asr, vision_override=_clean_vis())
        assert rep.ok is True, f"Phonetic variant {variant} rejected: {rep.failure_codes}"
        assert rep.metrics["rootation_phonetic_gate"]["phonetic_accepted"] is True

    # Missing jar OCR -> MUST BLOCK even with valid phonetic alias
    vis_no_ocr_root = _clean_vis(ocr_frames=[{"ts": 1.5, "items": [{"text": "gummies", "conf": 0.95, "box": [0.5, 0.5, 0.7, 0.55]}]}])
    rep_no_ocr = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr("Dos gomitas de ruteción en Amazon bio."), vision_override=vis_no_ocr_root)
    assert "MISSING_SPOKEN_ROOTATION" in rep_no_ocr.failure_codes

    # Genuine omission (Sofia W5 V2) & garbles ('frutations', 'ruteis') -> 100% BLOCKED
    for bad_txt in (
        "Hoy escúchame, no es falta de fuerza de voluntad, las encuentras en Amazon el enlace está en mi bio.",
        "Son cuatro frutations aqui en Amazon Estados Unidos, enlace en mi bio.",
        "Cuatro frascos que nadie aguanta, ruteis unidos en Amazon, enlace en mi bio.",
    ):
        rep_bad = gate.evaluate(spec, dry_run=True, asr_override=_clean_asr(bad_txt), vision_override=_clean_vis())
        assert "MISSING_SPOKEN_ROOTATION" in rep_bad.failure_codes, f"Failed to block: {bad_txt}"

    # ASR corruption ('Find rotation, burberine') -> MUST NOT clear MISSING_SPOKEN_ROOTATION
    rep_corrupt = gate.evaluate(
        qa.QASpec(mp4_path=mp4, persona="ray", lang="en"),
        dry_run=True,
        asr_override=_clean_asr("Find rotation, burberine gummies on Amazon or tap the link in my bio."),
        vision_override=_clean_vis(),
    )
    assert "CAPTION_OR_ASR_CORRUPTION" in rep_corrupt.failure_codes
    assert "MISSING_SPOKEN_ROOTATION" in rep_corrupt.failure_codes


# ---------------------------------------------------------------------------
# RCS-7: Scene-Cut Aware B-Roll Dedup
# ---------------------------------------------------------------------------

def test_rcs7_real_cv_broll_dedup_ignores_continuous_talking_head_and_catches_looped_broll(tmp_path: Path) -> None:
    imgs = _gen_cv_test_images(tmp_path)
    gate = qa.PreShipMediaQAGate()
    spec = qa.QASpec(mp4_path=tmp_path / "dummy.mp4", require_jar_fidelity=False, is_crazy_lab=False)

    # 1. Continuous stationary talking head (Scene A throughout 0.35s..7.5s, zero shot cut) -> 0 dup pairs!
    vis_cont = gate._run_vision_bundle(spec, [
        (0.35, imgs["scene_a1"]),
        (1.5, imgs["scene_a2"]),
        (3.5, imgs["scene_a1"]),
        (5.5, imgs["scene_a2"]),
        (7.0, imgs["scene_a1"]),
        (7.5, imgs["scene_a2"]),
    ])
    assert vis_cont["dup_pairs"] == [], f"Continuous talking head falsely flagged: {vis_cont['dup_pairs']}"

    # 2. Looped B-roll separated by an intervening shot cut (Scene A -> Scene B -> Scene A >=4.5s later) -> CAUGHT!
    vis_loop = gate._run_vision_bundle(spec, [
        (0.35, imgs["scene_a1"]),
        (1.5, imgs["scene_a2"]),
        (3.5, imgs["scene_b"]),
        (6.5, imgs["scene_a1"]),
        (7.5, imgs["scene_a2"]),
    ])
    assert len(vis_loop["dup_pairs"]) >= 2, f"Looped B-roll missed: {vis_loop['dup_pairs']}"


# ---------------------------------------------------------------------------
# Non-Negotiable P0-Killer Recall Matrix & Hard-Lock Integrity
# ---------------------------------------------------------------------------

def test_p0_killer_non_regression_matrix_and_preflight_guard_untouched(tmp_path: Path) -> None:
    # 1. scripts/preflight_browser_guard.py MUST remain 100% untouched (exact SHA-256 lock)
    pbg = REPO_ROOT / "scripts" / "preflight_browser_guard.py"
    assert hashlib.sha256(pbg.read_bytes()).hexdigest() == "ab443ded84a53025d3fc73800eaa13f167e06e499aa4e0d97b39686406864667"

    # 2. Short duration (<6.0s default AND <10.5s under 10.5s config) -> BLOCKED
    mp4_short = _make_9x16_mp4(tmp_path / "short_4s.mp4", duration_s=4.5)
    rep_s = qa.PreShipMediaQAGate().evaluate(qa.QASpec(mp4_path=mp4_short), dry_run=True, asr_override=_clean_asr(), vision_override=_clean_vis())
    assert "DURATION_OUT_OF_RANGE" in rep_s.failure_codes

    mp4_9s = _make_9x16_mp4(tmp_path / "short_9s.mp4", duration_s=9.0)
    rep_105 = qa.PreShipMediaQAGate(cfg=qa.QAGateConfig(min_duration_s=10.5)).evaluate(
        qa.QASpec(mp4_path=mp4_9s), dry_run=True, asr_override=_clean_asr(), vision_override=_clean_vis()
    )
    assert "DURATION_OUT_OF_RANGE" in rep_105.failure_codes

    # 3. Compliance & banned caption/watermark/claim killers -> 100% BLOCKED
    for bad_text, expected_code in [
        ("Comenta PRECIO para recibir el enlace", "FORBIDDEN_DM_BAIT"),
        ("Cures diabetes and helps you lose weight 15 lbs fast", "FORBIDDEN_MEDICAL_OR_WEIGHTLOSS"),
        ("Pick it up at Target or Walmart", "FORBIDDEN_THIRD_PARTY_BRAND"),
        ("Amiga cambia tus pastillas", "FORBIDDEN_GENDERED_SPANISH"),
        ("SUPPORTS HEALTHY BLOOD SUGAR LEVELS", "FORBIDDEN_MEDICAL_BLOOD_SUGAR"),
        ("Find it on Amazon OR BIOCULTURE with burberry", "CAPTION_OR_ASR_CORRUPTION"),
    ]:
        fails = qa.scan_text_compliance_and_corruptions(bad_text, lang="es", gate="ocr")
        assert any(f.code == expected_code for f in fails), f"Missed P0 compliance killer {expected_code} on {bad_text!r}"

    # 4. Law A + Law C robot-TTS quarantine lock intact in block7_publisher
    import block7_publisher as b7
    ok_q, errs_q = b7.check_robot_tts_quarantine_and_audio_provenance("DENISE_EN_BIO_HOOK_01_TAKE2_MASTER_1080p.mp4")
    assert (not ok_q) and any("BLOCKED_ROBOT_TTS_QUARANTINE" in e for e in errs_q)
    ok_e, errs_e = b7.check_robot_tts_quarantine_and_audio_provenance("CLEAN.mp4", sidecar_metadata={"tts_engine": "edge-tts"})
    assert (not ok_e) and any("BLOCKED_NO_EDGE_TTS_OVERDUB" in e for e in errs_e)


def test_p2_retry1_adversarial_recall_probes_100pct_caught(tmp_path: Path) -> None:
    """Locks ALL 9 adversarial recall loopholes caught by Independent Verifier bda17e09 (RCS-1/3/4/6)."""
    mp4 = _make_9x16_mp4(tmp_path / "adv.mp4")
    gate = qa.PreShipMediaQAGate()
    spec_en = qa.QASpec(mp4_path=mp4, persona="ray", lang="en", required_keywords=("rootation", "amazon"))
    spec_es = qa.QASpec(mp4_path=mp4, persona="lupita", lang="es", required_keywords=("rootation", "amazon"))

    # 1-3. Burned 'NO CRAVINGS', 'Two gummies daily', 'Veo' watermark, and 'Try Rootation today' -> 100% BLOCKED
    for txt, box, in_roi, expect_codes in [
        ("NO CRAVINGS", [0.639, 0.824, 0.879, 0.842], True, {"BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION", "BURNED_PIXEL_RIGHT_RAIL_VIOLATION"}),
        ("Two gummies daily", [0.179, 0.901, 0.579, 0.926], False, {"BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION"}),
        ("Veo", [0.839, 0.922, 0.917, 0.942], True, {"BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION", "BURNED_PIXEL_RIGHT_RAIL_VIOLATION"}),
        ("Try Rootation today", [0.22, 0.905, 0.58, 0.94], False, {"BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION"}),
    ]:
        vis = _clean_vis(ocr_frames=[{
            "ts": 1.5,
            "jar_roi_boxes": [[0.67, 0.49, 1.0, 0.72]],
            "items": [
                {"text": "rootation", "conf": 0.95, "box": [0.90, 0.50, 0.96, 0.68], "in_jar_roi": True, "jar_roi_containment": 0.98},
                {"text": "berberine", "conf": 0.95, "box": [0.73, 0.57, 0.97, 0.61], "in_jar_roi": True, "jar_roi_containment": 0.98},
                {"text": txt, "conf": 0.96, "box": box, "in_jar_roi": in_roi, "jar_roi_containment": 1.0 if in_roi else 0.0},
            ],
        }])
        rep = gate.evaluate(spec_en, dry_run=True, asr_override=_clean_asr(), vision_override=vis)
        assert not rep.ok, f"Adversarial burned text bypassed: {txt}"
        for code in expect_codes:
            assert code in rep.failure_codes, f"Missing {code} on {txt}: {rep.failure_codes}"

    # 4. Short ALL-CAPS karaoke caption colliding directly over jar 'berberine' (both in_jar_roi=True) -> COLLIDING_ON_SCREEN_TEXT
    vis_col = _clean_vis(ocr_frames=[{
        "ts": 1.5,
        "jar_roi_boxes": [[0.60, 0.45, 0.98, 0.75]],
        "items": [
            {"text": "rootation", "conf": 0.95, "box": [0.90, 0.48, 0.96, 0.66], "in_jar_roi": True, "jar_roi_containment": 1.0},
            {"text": "berberine", "conf": 0.96, "box": [0.68, 0.57, 0.92, 0.61], "in_jar_roi": True, "jar_roi_containment": 1.0},
            {"text": "NO CRAVINGS", "conf": 0.97, "box": [0.66, 0.565, 0.90, 0.605], "in_jar_roi": True, "jar_roi_containment": 1.0},
        ],
    }])
    rep_col = gate.evaluate(spec_en, dry_run=True, asr_override=_clean_asr(), vision_override=vis_col)
    assert "COLLIDING_ON_SCREEN_TEXT" in rep_col.failure_codes, f"Short caption over jar bypassed: {rep_col.failure_codes}"

    # 5. RCS-3 B1: Persistent 6-frame 42px (box_h=0.022) gibberish -> MUST BLOCK JAR_OCR_GIBBERISH
    vis_b1 = _clean_vis(ocr_frames=[
        {"ts": round(1.0 + i * 1.2, 2), "items": [
            {"text": "rootation", "conf": 0.95, "box": [0.75, 0.45, 0.81, 0.63], "in_jar_roi": True},
            {"text": "berberino", "conf": 0.88, "box": [0.55, 0.50, 0.72, 0.522], "in_jar_roi": True},
            {"text": "qummies", "conf": 0.86, "box": [0.55, 0.53, 0.70, 0.552], "in_jar_roi": True},
            {"text": "mefabolic", "conf": 0.84, "box": [0.55, 0.56, 0.70, 0.582], "in_jar_roi": True},
        ]}
        for i in range(6)
    ])
    rep_b1 = gate.evaluate(spec_en, dry_run=True, asr_override=_clean_asr(), vision_override=vis_b1)
    assert "JAR_OCR_GIBBERISH" in rep_b1.failure_codes

    # 6. RCS-3 B2: Single closeup frame with 4 large corrupted jar targets -> MUST BLOCK immediately
    vis_b2 = _clean_vis(ocr_frames=[
        {"ts": 1.5, "items": [
            {"text": "rootation", "conf": 0.95, "box": [0.75, 0.45, 0.81, 0.63], "in_jar_roi": True},
            {"text": "berberino", "conf": 0.88, "box": [0.50, 0.48, 0.72, 0.515], "in_jar_roi": True},
            {"text": "qummies", "conf": 0.87, "box": [0.50, 0.52, 0.70, 0.555], "in_jar_roi": True},
            {"text": "mefabolic", "conf": 0.85, "box": [0.50, 0.56, 0.70, 0.595], "in_jar_roi": True},
            {"text": "supplament", "conf": 0.84, "box": [0.50, 0.60, 0.72, 0.635], "in_jar_roi": True},
        ]},
        {"ts": 3.0, "items": [{"text": "rootation", "conf": 0.95, "box": [0.75, 0.45, 0.81, 0.63], "in_jar_roi": True}]},
        {"ts": 5.0, "items": [{"text": "berberine", "conf": 0.95, "box": [0.55, 0.50, 0.72, 0.54], "in_jar_roi": True}]},
    ])
    rep_b2 = gate.evaluate(spec_en, dry_run=True, asr_override=_clean_asr(), vision_override=vis_b2)
    assert "JAR_OCR_GIBBERISH" in rep_b2.failure_codes

    # 7. RCS-4: r=14px rounded 2D sticker card -> MUST FIRE FLOATING_2D_STICKER_OVERLAY
    imgs = _gen_cv_test_images(tmp_path)
    vis_r14 = gate._run_vision_bundle(
        qa.QASpec(mp4_path=tmp_path / "dummy.mp4", require_jar_fidelity=True, is_crazy_lab=False),
        [(2.0, imgs["rounded_2d_sticker_r14"])],
    )
    assert len(vis_r14["jar_metrics"].get("sticker_overlay_anomalies") or []) >= 1, vis_r14["jar_metrics"]

    # 8. RCS-6: Counterfeit 'nutr ition' + 'berberine gummies' + spoken 'daily rotation' -> MUST BLOCK MISSING_SPOKEN_ROOTATION
    assert "ition" not in qa.VERTICAL_ROOTATION_OCR_VARIANTS
    assert "rutation" not in qa.ROOTATION_PHONETIC_ASR_ALIASES
    vis_f1 = _clean_vis(ocr_frames=[{
        "ts": 2.0,
        "items": [
            {"text": "nutr ition", "conf": 0.92, "box": [0.30, 0.48, 0.55, 0.52], "in_jar_roi": True},
            {"text": "berberine gummies", "conf": 0.96, "box": [0.30, 0.54, 0.65, 0.58], "in_jar_roi": True},
        ],
    }])
    rep_f1 = gate.evaluate(
        spec_en,
        dry_run=True,
        asr_override=_clean_asr("Add these to your daily rotation on Amazon or tap the link in my bio."),
        vision_override=vis_f1,
    )
    assert not rep_f1.ok
    assert "MISSING_SPOKEN_ROOTATION" in rep_f1.failure_codes
    assert rep_f1.metrics["ocr_rootation_matched"] is False

    # 9. Real Lupita 1080p live frame with 3 burned overlays ('NO CRAVINGS', 'Two gummies daily', 'Veo') -> 3/3 CAUGHT!
    lupita_mp4 = REPO_ROOT / "outputs/vault_jan2027/lupita_es_pain_hook_02/remotion_w6/LUPITA_ES_W6_PAIN_02_REMOTION_1080p.mp4"
    if lupita_mp4.is_file():
        vision_py = qa.DEFAULT_VISION_VENV_PY
        burned_jpg = tmp_path / "lupita_burned.jpg"
        raw_jpg = tmp_path / "lupita_raw.jpg"
        ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
        subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", "1.5", "-i", str(lupita_mp4), "-frames:v", "1", str(raw_jpg)], check=True, timeout=30)
        burn_script = r"""
import sys, cv2
im = cv2.imread(sys.argv[1])
ih, iw = im.shape[:2]
# Burn the exact 3 verifier overlays at dead-zone & right-rail coordinates
for txt, (x, y), scale in [
    ("NO CRAVINGS", (int(iw * 0.64), int(ih * 0.84)), 1.3),
    ("Two gummies daily", (int(iw * 0.18), int(ih * 0.925)), 1.4),
    ("Veo", (int(iw * 0.84), int(ih * 0.94)), 1.2),
]:
    cv2.putText(im, txt, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 8, cv2.LINE_AA)
    cv2.putText(im, txt, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 3, cv2.LINE_AA)
cv2.imwrite(sys.argv[2], im)
"""
        subprocess.run([str(vision_py), "-c", burn_script, str(raw_jpg), str(burned_jpg)], check=True, timeout=30)
        vis_live = gate._run_vision_bundle(spec_es, [(1.5, burned_jpg)])
        failures: list[qa.GateFailure] = []
        metrics: dict[str, Any] = {}
        gate._gate_visual_ocr(spec_es, [(1.5, burned_jpg)], vis_live, 12.0, metrics, failures)
        details = " | ".join(f.detail for f in failures)
        assert any(f.code == "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION" and "NO CRAVINGS" in f.detail for f in failures), details
        assert any(f.code == "BURNED_PIXEL_RIGHT_RAIL_VIOLATION" and "NO CRAVINGS" in f.detail for f in failures), details
        assert any(f.code == "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION" and "gummies" in f.detail.lower() for f in failures), details
        assert any(f.code == "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION" and "veo" in f.detail.lower() for f in failures), details
        assert any(f.code == "BURNED_PIXEL_RIGHT_RAIL_VIOLATION" and "veo" in f.detail.lower() for f in failures), details


def test_p2_retry2_verifier_v2_all_9_adversarial_bypasses_100pct_caught(tmp_path: Path) -> None:
    """Locks ALL 7 clean -14 LUFS MP4 bypasses + 2 real-CV E2E bypasses uncovered by Independent Verifier #2 (6452ae9f)."""
    mp4 = _make_9x16_mp4(tmp_path / "adv_v2.mp4")
    gate = qa.PreShipMediaQAGate()
    spec_en = qa.QASpec(mp4_path=mp4, persona="ray", lang="en", required_keywords=("rootation", "amazon"))

    # --- P2_V2_FAIL_01 (RCS-6): Horizontal counterfeit brand labels + spoken 'daily rotation' -> 100% BLOCKED ---
    for fake_brand, expect_gib in [
        ("Rootaton", True),
        ("Ro tation", True),
        ("Medi tation", False),
        ("Potation", True),
        ("Rootatic", True),
        ("Rotat1on", True),
    ]:
        # 1-frame of 2 (multi-frame video) with horizontal box (bw=0.25 > bh=0.04)
        vis_fake = _clean_vis(ocr_frames=[
            {
                "ts": 1.5,
                "items": [
                    {"text": fake_brand, "conf": 0.92, "box": [0.30, 0.48, 0.55, 0.52], "in_jar_roi": True},
                    {"text": "berberine gummies", "conf": 0.96, "box": [0.30, 0.54, 0.65, 0.58], "in_jar_roi": True},
                ],
            },
            {
                "ts": 3.5,
                "items": [
                    {"text": "berberine gummies", "conf": 0.96, "box": [0.30, 0.54, 0.65, 0.58], "in_jar_roi": True},
                ],
            },
        ])
        rep = gate.evaluate(
            spec_en,
            dry_run=True,
            asr_override=_clean_asr("Add these to your daily rotation on Amazon or tap the link in my bio."),
            vision_override=vis_fake,
        )
        assert rep.ok is False and rep.verdict == "REJECT", f"Counterfeit {fake_brand!r} bypassed: {rep.failure_codes}"
        assert rep.metrics["ocr_rootation_matched"] is False, f"{fake_brand!r} falsely set ocr_rootation_matched=True"
        assert "MISSING_SPOKEN_ROOTATION" in rep.failure_codes, f"{fake_brand!r} forgave spoken rotation: {rep.failure_codes}"
        if expect_gib:
            assert "JAR_OCR_GIBBERISH" in rep.failure_codes, f"{fake_brand!r} missed JAR_OCR_GIBBERISH: {rep.failure_codes}"

    # 3-frame Rootaton MUST fail BOTH JAR_OCR_GIBBERISH AND MISSING_SPOKEN_ROOTATION (ocr_rootation_matched=False)
    vis_r3 = _clean_vis(ocr_frames=[
        {
            "ts": round(1.5 + i * 1.5, 1),
            "items": [
                {"text": "Rootaton", "conf": 0.92, "box": [0.30, 0.48, 0.55, 0.52], "in_jar_roi": True},
                {"text": "berberine gummies", "conf": 0.96, "box": [0.30, 0.54, 0.65, 0.58], "in_jar_roi": True},
            ],
        }
        for i in range(3)
    ])
    rep_r3 = gate.evaluate(
        spec_en,
        dry_run=True,
        asr_override=_clean_asr("Add these to your daily rotation on Amazon or tap the link in my bio."),
        vision_override=vis_r3,
    )
    assert rep_r3.metrics["ocr_rootation_matched"] is False
    assert "MISSING_SPOKEN_ROOTATION" in rep_r3.failure_codes
    assert "JAR_OCR_GIBBERISH" in rep_r3.failure_codes

    # --- P2_V2_FAIL_02 (RCS-1): In-ROI dead-zone/right-rail promo & high-conf short/digit badges -> 100% BLOCKED ---
    for badge_txt, badge_box in [
        ("50% OFF", [0.74, 0.805, 0.90, 0.8417]),
        ("Save 20%", [0.72, 0.805, 0.90, 0.840]),
        ("NEW", [0.80, 0.805, 0.90, 0.838]),
        ("LIMITED", [0.72, 0.805, 0.90, 0.840]),
        ("VIP", [0.80, 0.805, 0.90, 0.838]),
        ("2X", [0.82, 0.805, 0.90, 0.838]),
        ("50%", [0.80, 0.805, 0.90, 0.838]),
        ("$19", [0.80, 0.805, 0.90, 0.838]),
        ("Veo3", [0.80, 0.90, 0.92, 0.935]),
    ]:
        vis_badge = _clean_vis(ocr_frames=[{
            "ts": 1.5,
            "jar_roi_boxes": [[0.65, 0.48, 0.98, 0.88]],
            "items": [
                {"text": "rootation", "conf": 0.95, "box": [0.90, 0.50, 0.96, 0.68], "in_jar_roi": True, "jar_roi_containment": 1.0},
                {"text": "berberine gummies", "conf": 0.96, "box": [0.68, 0.58, 0.92, 0.62], "in_jar_roi": True, "jar_roi_containment": 1.0},
                {"text": badge_txt, "conf": 0.98, "box": badge_box, "in_jar_roi": True, "jar_roi_containment": 1.0},
            ],
        }])
        rep_b = gate.evaluate(spec_en, dry_run=True, asr_override=_clean_asr(), vision_override=vis_badge)
        assert rep_b.ok is False and rep_b.verdict == "REJECT", f"Promo badge {badge_txt!r} bypassed: {rep_b.failure_codes}"
        assert "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION" in rep_b.failure_codes, f"{badge_txt!r}: {rep_b.failure_codes}"

    # Verify authentic physical bottle spec strings ('60 GUMMIES', 'NET WT 6.8 OZ (192g)') inside jar ROI STILL PASS!
    vis_spec = _clean_vis(ocr_frames=[{
        "ts": 1.5,
        "jar_roi_boxes": [[0.65, 0.48, 0.98, 0.88]],
        "items": [
            {"text": "rootation", "conf": 0.95, "box": [0.90, 0.50, 0.96, 0.68], "in_jar_roi": True, "jar_roi_containment": 1.0},
            {"text": "berberine", "conf": 0.96, "box": [0.68, 0.58, 0.92, 0.62], "in_jar_roi": True, "jar_roi_containment": 1.0},
            {"text": "60 GUMMIES", "conf": 0.98, "box": [0.70, 0.78, 0.86, 0.81], "in_jar_roi": True, "jar_roi_containment": 1.0},
            {"text": "6.8 oz (192g)", "conf": 0.96, "box": [0.70, 0.82, 0.85, 0.845], "in_jar_roi": True, "jar_roi_containment": 1.0},
        ],
    }])
    rep_sp = gate.evaluate(spec_en, dry_run=True, asr_override=_clean_asr(), vision_override=vis_spec)
    assert rep_sp.ok is True, f"Legitimate bottle specs falsely blocked: {rep_sp.failure_codes}"

    # --- P2_V2_FAIL_03 (RCS-3): 1 sampled closeup frame with 4 corrupted jar words at conf=0.90, box_h=0.022 (42px) -> BLOCKED ---
    vis_4w = _clean_vis(ocr_frames=[
        {
            "ts": 1.5,
            "items": [
                {"text": "rootation", "conf": 0.95, "box": [0.75, 0.45, 0.81, 0.63], "in_jar_roi": True},
                {"text": "berberino", "conf": 0.90, "box": [0.50, 0.48, 0.70, 0.502], "in_jar_roi": True},
                {"text": "qummies", "conf": 0.90, "box": [0.50, 0.51, 0.68, 0.532], "in_jar_roi": True},
                {"text": "mefabolic", "conf": 0.90, "box": [0.50, 0.54, 0.68, 0.562], "in_jar_roi": True},
                {"text": "supplament", "conf": 0.90, "box": [0.50, 0.57, 0.70, 0.592], "in_jar_roi": True},
            ],
        },
        {"ts": 3.5, "items": [{"text": "rootation", "conf": 0.95, "box": [0.75, 0.45, 0.81, 0.63], "in_jar_roi": True}]},
        {"ts": 5.5, "items": [{"text": "berberine", "conf": 0.95, "box": [0.55, 0.50, 0.72, 0.54], "in_jar_roi": True}]},
    ])
    rep_4w = gate.evaluate(spec_en, dry_run=True, asr_override=_clean_asr(), vision_override=vis_4w)
    assert rep_4w.ok is False and "JAR_OCR_GIBBERISH" in rep_4w.failure_codes, f"1-frame 4-word 42px closeup bypassed: {rep_4w.failure_codes}"

    # --- Real-CV E2E Probes (P2_V2_FAIL_02 crimson '50% OFF' corner badge & P2_V2_FAIL_04 flush-border 260x260 r=14px sticker) ---
    vision_py = qa.DEFAULT_VISION_VENV_PY
    if vision_py.is_file():
        probe_dir = tmp_path / "v2_real_cv"
        probe_dir.mkdir(parents=True, exist_ok=True)
        cv_script = r"""
import sys
from pathlib import Path
import cv2, numpy as np

out_dir = Path(sys.argv[1])
jar = cv2.imread(sys.argv[2])
assert jar is not None

# Real-CV Probe A (RCS-1): Compact crimson '50% OFF' badge in bottom dead zone (y2~0.84) + 'Berberine Gummies' text
im_badge = np.full((1920, 1080, 3), (210, 215, 220), dtype=np.uint8)
cv2.putText(im_badge, "Berberine Gummies", (180, 720), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (25, 25, 25), 5, cv2.LINE_AA)
# Compact crimson badge (x=700..990, y=1510..1650 -> y2=0.859, bright crimson BGR=(25, 20, 205))
im_badge[1510:1650, 700:990] = (25, 20, 205)
cv2.putText(im_badge, "50% OFF", (725, 1605), cv2.FONT_HERSHEY_SIMPLEX, 1.65, (255, 255, 255), 5, cv2.LINE_AA)
cv2.imwrite(str(out_dir / "crimson_50off_badge.jpg"), im_badge)

# Real-CV Probe B (RCS-4): Flat 2D 260x260 r=14px rounded jar sticker placed 20px from right/bottom frame border (x=800..1060, y=1620..1880)
im_flush = np.full((1920, 1080, 3), (185, 195, 205), dtype=np.uint8)
# Add organic crimson scene element so ratio >= 0.03 enters sticker branch cleanly
cv2.ellipse(im_flush, (340, 880), (140, 220), 0, 0, 360, (30, 30, 185), -1)
card = cv2.resize(jar, (260, 260))
mask = np.zeros((260, 260), dtype=np.uint8)
r = 14
cv2.rectangle(mask, (r, 0), (260 - r, 260), 255, -1)
cv2.rectangle(mask, (0, r), (260, 260 - r), 255, -1)
for cx, cy in ((r, r), (260 - r, r), (r, 260 - r), (260 - r, 260 - r)):
    cv2.circle(mask, (cx, cy), r, 255, -1)
roi_f = im_flush[1620:1880, 800:1060]
roi_f[mask == 255] = card[mask == 255]
cv2.imwrite(str(out_dir / "flush_corner_sticker_260_r14.jpg"), im_flush)
"""
        subprocess.run([str(vision_py), "-c", cv_script, str(probe_dir), str(qa.DEFAULT_JAR_REF)], check=True, timeout=30)

        # Verify Real-CV Probe A: crimson '50% OFF' corner badge MUST BLOCK BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION
        vis_badge_cv = gate._run_vision_bundle(spec_en, [(1.5, probe_dir / "crimson_50off_badge.jpg")])
        fails_cv: list[qa.GateFailure] = []
        mets_cv: dict[str, Any] = {}
        gate._gate_visual_ocr(spec_en, [(1.5, probe_dir / "crimson_50off_badge.jpg")], vis_badge_cv, 11.0, mets_cv, fails_cv)
        assert any(f.code == "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION" and "50" in f.detail for f in fails_cv), (
            f"Real-CV crimson '50% OFF' badge bypassed! ocr={vis_badge_cv.get('ocr_frames')} fails={fails_cv}"
        )

        # Verify Real-CV Probe B: flush-border 260x260 r=14px jar sticker MUST FIRE FLOATING_2D_STICKER_OVERLAY
        vis_flush_cv = gate._run_vision_bundle(
            qa.QASpec(mp4_path=tmp_path / "dummy.mp4", require_jar_fidelity=True, is_crazy_lab=False),
            [(2.0, probe_dir / "flush_corner_sticker_260_r14.jpg")],
        )
        assert len(vis_flush_cv["jar_metrics"].get("sticker_overlay_anomalies") or []) >= 1, (
            f"Flush-border 260x260 r=14px sticker bypassed! jar_metrics={vis_flush_cv['jar_metrics']}"
        )
