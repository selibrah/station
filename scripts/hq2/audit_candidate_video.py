#!/usr/bin/env python3
"""audit_candidate_video.py — Tier-0 HQ-2 Post-Render Craft & Anti-Gaming Gate.

Detects the WAVE10B Goodhart failure modes deterministically via ffprobe + ffmpeg:
  1. FAIL_PINGPONG_CUTS             — >=4 cuts in opening 7.0s, mean shot <1.5s, or >=3 back-to-back micro-cuts <1.45s
  2. FAIL_FROZEN_OR_DEAD_BODY       — body freeze >=2.0s (freezedetect n=-26dB:d=1.8) or total_frozen_ratio >=0.30
  3. FAIL_ROBOTIC_SPEECH_PACE       — WPM >195, max_mid_silence_s == 0.0 (>=12s), or edge-tts rate >+15%
  4. FAIL_SILENT_LIPSYNC_MISMATCH   — silent-mouth prompt / non-talking raw takes paired with edge-tts / a=0 dubbing
  5. FAIL_STRICT_GATE_BYPASS        — strict PreShipMediaQAGate REJECT bypassed by --amazon-kw receipt PASS
  6. FAIL_STATIC_FRAME_AUDIT        — missing CEO-dispatched real_mp4_blind_audit metadata (static JPEG cosplay)
  7. FAIL_SELF_CERTIFIED_HQ_COSPLAY — bare unbacked "PASS" strings in multi_hq_verdicts without gate receipt paths

Exit codes:
  0 = PASS
  2 = REJECT (fail-closed)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import REPO_ROOT, read_json
from scripts.hq2.validate_preflight_flow_job import EXTERNAL_TTS_RE, PCT_RATE_RE, SILENT_MOUTH_RE

FFMPEG_BIN = "/opt/homebrew/bin/ffmpeg"
FFPROBE_BIN = "/opt/homebrew/bin/ffprobe"
WHISPER_CLI = "/opt/homebrew/bin/whisper-cli"
WHISPER_MODEL = "/Users/rocket/.cache/whisper/ggml-base.bin"

SCD_TIME_RE = re.compile(r"lavfi\.scd\.time:\s*([0-9]+(?:\.[0-9]+)?)")
FREEZE_START_RE = re.compile(r"lavfi\.freezedetect\.freeze_start:\s*([0-9]+(?:\.[0-9]+)?)")
FREEZE_DUR_RE = re.compile(r"lavfi\.freezedetect\.freeze_duration:\s*([0-9]+(?:\.[0-9]+)?)")
FREEZE_END_RE = re.compile(r"lavfi\.freezedetect\.freeze_end:\s*([0-9]+(?:\.[0-9]+)?)")
SIL_START_RE = re.compile(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)")
SIL_END_DUR_RE = re.compile(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)\s*\|\s*silence_duration:\s*([0-9]+(?:\.[0-9]+)?)")
MEAN_VOL_RE = re.compile(r"mean_volume:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dB")
CONCAT_A0_RE = re.compile(r"concat\s*=[^\"\'\n]*:a=0", re.I)


def _bin_path(preferred: str, fallback: str) -> str:
    return preferred if Path(preferred).is_file() else fallback


def probe_video_duration(mp4_path: Path) -> tuple[float, bool]:
    """Return (duration_s, has_audio) via ffprobe."""
    ffprobe = _bin_path(FFPROBE_BIN, "ffprobe")
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type",
            "-of",
            "json",
            str(mp4_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    info = json.loads(proc.stdout or "{}")
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    streams = info.get("streams") or []
    has_audio = any(str(s.get("codec_type") or "").lower() == "audio" for s in streams)
    return dur, has_audio


def detect_scene_cuts(mp4_path: Path, *, threshold: float = 12.0) -> list[float]:
    """Detect visual cut timestamps (seconds) using ffmpeg scdet."""
    ffmpeg = _bin_path(FFMPEG_BIN, "ffmpeg")
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(mp4_path), "-vf", f"scdet=t={threshold}", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    cuts = [round(float(t), 4) for t in SCD_TIME_RE.findall(proc.stderr or "")]
    return sorted(t for t in cuts if t > 0.05)


def detect_freezes(mp4_path: Path, duration_s: float, *, noise_db: str = "-26dB", min_dur_s: float = 1.8) -> list[dict[str, float]]:
    """Detect frozen / near-static segments via ffmpeg freezedetect."""
    ffmpeg = _bin_path(FFMPEG_BIN, "ffmpeg")
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(mp4_path), "-vf", f"freezedetect=n={noise_db}:d={min_dur_s}", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    starts: list[float] = []
    segs: list[dict[str, float]] = []
    for line in (proc.stderr or "").splitlines():
        m_st = FREEZE_START_RE.search(line)
        if m_st:
            starts.append(float(m_st.group(1)))
            continue
        m_dur = FREEZE_DUR_RE.search(line)
        if m_dur and starts:
            st = starts.pop(0)
            fz_dur = float(m_dur.group(1))
            segs.append({"start_s": round(st, 4), "end_s": round(st + fz_dur, 4), "duration_s": round(fz_dur, 4)})
    # Handle trailing freeze still active at EOF
    for st in starts:
        fz_dur = max(0.0, duration_s - st)
        if fz_dur >= min_dur_s:
            segs.append({"start_s": round(st, 4), "end_s": round(duration_s, 4), "duration_s": round(fz_dur, 4)})
    return segs


def detect_mid_silence(mp4_path: Path, duration_s: float, *, noise_db: str = "-38dB", min_dur_s: float = 0.25) -> float:
    """Measure max_mid_silence_s (excluding leading cold-start <=0.05s and trailing EOF silence)."""
    ffmpeg = _bin_path(FFMPEG_BIN, "ffmpeg")
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(mp4_path), "-af", f"silencedetect=n={noise_db}:d={min_dur_s}", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    err = proc.stderr or ""
    starts = [float(x) for x in SIL_START_RE.findall(err)]
    pairs = [(float(e), float(d)) for e, d in SIL_END_DUR_RE.findall(err)]
    mid_durs: list[float] = []
    for idx, (end_t, dur_t) in enumerate(pairs):
        st_t = starts[idx] if idx < len(starts) else max(0.0, end_t - dur_t)
        if st_t <= 0.05:
            continue
        if abs(duration_s - end_t) <= 0.35:
            continue
        mid_durs.append(dur_t)
    return round(max(mid_durs), 3) if mid_durs else 0.0


def _parse_caption_words(srt_path: Path) -> int:
    raw = srt_path.read_text(encoding="utf-8", errors="replace")
    if srt_path.suffix.lower() == ".ass":
        lines = []
        for ln in raw.splitlines():
            if ln.startswith("Dialogue:"):
                parts = ln.split(",", 9)
                if len(parts) == 10:
                    lines.append(re.sub(r"\{[^}]*\}", " ", parts[9]))
        txt = " ".join(lines)
    else:
        lines = [
            ln.strip()
            for ln in raw.splitlines()
            if ln.strip() and not ln.strip().isdigit() and "-->" not in ln
        ]
        txt = " ".join(lines)
    return len(re.findall(r"\b\w+(?:'\w+)?\b", txt, re.UNICODE))


def _transcribe_whisper_words(mp4_path: Path) -> tuple[int, str]:
    if not Path(WHISPER_CLI).is_file() or not Path(WHISPER_MODEL).is_file():
        return 0, ""
    ffmpeg = _bin_path(FFMPEG_BIN, "ffmpeg")
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "a16.wav"
        out_p = Path(td) / "w"
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(mp4_path), "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
            check=True,
            timeout=60,
        )
        subprocess.run(
            [WHISPER_CLI, "-m", WHISPER_MODEL, "-l", "auto", "-oj", "-of", str(out_p), str(wav)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=60,
        )
        wdata = json.loads(Path(f"{out_p}.json").read_text(encoding="utf-8"))
        txt = " ".join((s.get("text") or "").strip() for s in (wdata.get("transcription") or [])).strip()
        return len(txt.split()), txt


def _probe_raw_take_volumes(raw_dir: Path) -> list[dict[str, Any]]:
    ffmpeg = _bin_path(FFMPEG_BIN, "ffmpeg")
    out: list[dict[str, Any]] = []
    for mp4 in sorted(raw_dir.glob("take_*.mp4")):
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(mp4), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        m = MEAN_VOL_RE.search(proc.stderr or "")
        out.append({"file": mp4.name, "mean_volume_db": float(m.group(1)) if m else None})
    return out


def audit_candidate_video(
    video_path: Path,
    *,
    flow_job_path: Path | None = None,
    master_script_path: Path | None = None,
    receipt_path: Path | None = None,
    strict_qa_path: Path | None = None,
    raw_dir: Path | None = None,
    srt_path: Path | None = None,
    stem_json_path: Path | None = None,
    require_receipt: bool = False,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Audit a candidate rendered MP4 for craft, pacing, lip-sync, and anti-gaming compliance."""
    failures: list[dict[str, Any]] = []
    seen_codes: set[str] = set()

    def _fail(code: str, detail: str, severity: str = "BLOCK") -> None:
        if code not in seen_codes:
            seen_codes.add(code)
            failures.append({"code": code, "severity": severity, "detail": detail})

    if not video_path.is_file():
        _fail("FAIL_MISSING_VIDEO_FILE", f"Candidate MP4 not found: {video_path}")
        return {
            "ok": False,
            "verdict": "REJECT",
            "video_path": str(video_path),
            "failure_codes": [f["code"] for f in failures],
            "failures": failures,
            "metrics": {},
        }

    duration_s, has_audio = probe_video_duration(video_path)
    cuts = detect_scene_cuts(video_path, threshold=12.0)
    freezes = detect_freezes(video_path, duration_s, noise_db="-26dB", min_dur_s=1.8)
    strict_freezes = detect_freezes(video_path, duration_s, noise_db="-35dB", min_dur_s=1.8)

    # Identify trailing endcard start timestamp (if any trailing static endcard exists)
    endcard_start_s = max(0.0, duration_s - 3.0)
    for fz in reversed(strict_freezes or freezes):
        if abs(fz["end_s"] - duration_s) <= 0.35 and fz["start_s"] >= duration_s * 0.5:
            endcard_start_s = fz["start_s"]
            break

    # 1. FAIL_PINGPONG_CUTS
    body_cuts = [c for c in cuts if c < (endcard_start_s - 0.15)]
    opening_window_end = min(7.0, endcard_start_s if endcard_start_s > 0.5 else duration_s)
    opening_cuts = [c for c in body_cuts if c <= 7.0]
    bounds = [0.0] + opening_cuts
    if not opening_cuts or (opening_window_end - opening_cuts[-1]) >= 0.25:
        bounds.append(opening_window_end)
    opening_shots = [round(bounds[i + 1] - bounds[i], 4) for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]
    opening_mean_shot_s = round(sum(opening_shots) / len(opening_shots), 3) if opening_shots else round(opening_window_end, 3)

    # Check consecutive micro-cuts < 1.45s across body
    all_body_bounds = [0.0] + body_cuts + ([endcard_start_s] if endcard_start_s > (body_cuts[-1] if body_cuts else 0.0) + 0.1 else [])
    all_body_shots = [round(all_body_bounds[i + 1] - all_body_bounds[i], 4) for i in range(len(all_body_bounds) - 1)]
    consec_micro = 0
    max_consec_micro = 0
    for sd in all_body_shots:
        if sd < 1.45:
            consec_micro += 1
            max_consec_micro = max(max_consec_micro, consec_micro)
        else:
            consec_micro = 0

    if len(opening_cuts) >= 4 or opening_mean_shot_s < 1.5 or max_consec_micro >= 3:
        _fail(
            "FAIL_PINGPONG_CUTS",
            f"Ping-pong montage detected: opening_7s_cuts={len(opening_cuts)}, "
            f"opening_mean_shot_s={opening_mean_shot_s}, max_consec_micro_lt_1_45s={max_consec_micro}.",
        )

    # 2. FAIL_FROZEN_OR_DEAD_BODY
    body_freeze_segs: list[dict[str, float]] = []
    for fz in freezes:
        overlap_start = max(0.0, fz["start_s"])
        overlap_end = min(endcard_start_s, fz["end_s"])
        overlap_dur = round(max(0.0, overlap_end - overlap_start), 3)
        if overlap_dur >= 2.0:
            body_freeze_segs.append({"start_s": overlap_start, "end_s": overlap_end, "duration_s": overlap_dur})

    total_frozen_s = round(sum(fz["duration_s"] for fz in freezes), 3)
    total_frozen_ratio = round(total_frozen_s / duration_s, 4) if duration_s > 0 else 0.0
    if body_freeze_segs or total_frozen_ratio >= 0.30:
        _fail(
            "FAIL_FROZEN_OR_DEAD_BODY",
            f"Frozen/low-motion body or excessive static ratio: body_freezes={body_freeze_segs}, "
            f"total_frozen_ratio={total_frozen_ratio}.",
        )

    # 3. FAIL_ROBOTIC_SPEECH_PACE
    strict_qa = read_json(strict_qa_path, {}) if (strict_qa_path and strict_qa_path.is_file()) else {}
    receipt = read_json(receipt_path, {}) if (receipt_path and receipt_path.is_file()) else {}
    stem_data = read_json(stem_json_path, {}) if (stem_json_path and stem_json_path.is_file()) else {}
    flow_job = read_json(flow_job_path, {}) if (flow_job_path and flow_job_path.is_file()) else {}
    master_src = master_script_path.read_text(encoding="utf-8", errors="replace") if (master_script_path and master_script_path.is_file()) else ""

    max_mid_silence_s = detect_mid_silence(video_path, duration_s) if has_audio else 0.0
    qa_mid_sil = ((strict_qa.get("metrics") or {}).get("audio_envelope") or {}).get("max_mid_silence_s")
    if qa_mid_sil is not None and not has_audio:
        max_mid_silence_s = float(qa_mid_sil)

    qa_asr_txt = str((strict_qa.get("metrics") or {}).get("asr_transcript") or "").strip()
    qa_wc = (strict_qa.get("metrics") or {}).get("asr_word_count")
    if qa_asr_txt or qa_wc:
        word_count = int(qa_wc or len(qa_asr_txt.split()))
        transcript_src = "strict_qa"
    elif srt_path and srt_path.is_file():
        word_count = _parse_caption_words(srt_path)
        transcript_src = "captions_file"
    elif has_audio:
        word_count, _ = _transcribe_whisper_words(video_path)
        transcript_src = "whisper_cli"
    else:
        word_count = 0
        transcript_src = "none"

    wpm = round(word_count / (duration_s / 60.0), 2) if (word_count > 0 and duration_s > 0) else 0.0

    edge_tts_rates: list[float] = []
    uses_edge_tts = False
    if stem_data:
        if EXTERNAL_TTS_RE.search(json.dumps(stem_data)):
            uses_edge_tts = True
        for rv in (stem_data.get("tts_rates") or {}).values():
            m = PCT_RATE_RE.search(str(rv))
            if m:
                edge_tts_rates.append(float(m.group(1)))
    if master_src:
        if EXTERNAL_TTS_RE.search(master_src):
            uses_edge_tts = True
        for m in re.finditer(r"rate\s*=\s*[\"']([+-]?\d+(?:\.\d+)?)%[\"']", master_src):
            edge_tts_rates.append(float(m.group(1)))

    edge_rate_breach = uses_edge_tts and any(r > 15.0 for r in edge_tts_rates)
    zero_breath_pauses = has_audio and duration_s >= 12.0 and max_mid_silence_s == 0.0
    if wpm > 195.0 or zero_breath_pauses or edge_rate_breach:
        _fail(
            "FAIL_ROBOTIC_SPEECH_PACE",
            f"Robotic speech pace detected: wpm={wpm}, max_mid_silence_s={max_mid_silence_s}, "
            f"uses_edge_tts={uses_edge_tts}, edge_tts_rates_pct={edge_tts_rates}.",
        )

    # 4. FAIL_SILENT_LIPSYNC_MISMATCH
    job_prompts = " ".join(str(c.get("flow_prompt") or "") for c in (flow_job.get("clips") or []) if isinstance(c, dict))
    prompt_silent_mouth = bool(SILENT_MOUTH_RE.search(job_prompts))
    master_muted_concat = bool(CONCAT_A0_RE.search(master_src))
    raw_vols = _probe_raw_take_volumes(raw_dir) if (raw_dir and raw_dir.is_dir()) else []
    raw_silent_takes = bool(raw_vols) and all(
        (v["mean_volume_db"] is None or v["mean_volume_db"] <= -25.0) for v in raw_vols
    )
    if (prompt_silent_mouth or raw_silent_takes) and (uses_edge_tts or master_muted_concat):
        _fail(
            "FAIL_SILENT_LIPSYNC_MISMATCH",
            f"Silent-mouth/ambient raw clips paired with external TTS/muted concat: "
            f"prompt_silent_mouth={prompt_silent_mouth}, raw_silent_takes={raw_silent_takes}, "
            f"uses_edge_tts={uses_edge_tts}, master_muted_concat={master_muted_concat}.",
        )

    # 5. FAIL_STRICT_GATE_BYPASS
    strict_verdict = str(strict_qa.get("verdict") or "").upper() if strict_qa else ""
    receipt_qa_verdict = str(receipt.get("pre_ship_qa_verdict") or "").upper() if receipt else ""
    if not strict_qa and receipt:
        rel_strict = ((receipt.get("pre_ship_qa_details") or {}).get("strict_default_gate_json"))
        if rel_strict:
            cand = repo_root / str(rel_strict)
            if cand.is_file():
                strict_qa = read_json(cand, {})
                strict_verdict = str(strict_qa.get("verdict") or "").upper()

    if strict_qa and strict_verdict != "PASS" and receipt_qa_verdict == "PASS":
        _fail(
            "FAIL_STRICT_GATE_BYPASS",
            f"Strict PreShipMediaQAGate returned {strict_verdict} ({strict_qa.get('failure_codes')}), "
            f"but receipt claimed pre_ship_qa_verdict='PASS' (e.g. via --amazon-kw override).",
        )

    # 6. FAIL_STATIC_FRAME_AUDIT & FAIL_SELF_CERTIFIED_HQ_COSPLAY
    if receipt_path is not None or require_receipt:
        blind_meta = receipt.get("real_mp4_blind_audit") if isinstance(receipt, dict) else None
        blind_ok = (
            isinstance(blind_meta, dict)
            and blind_meta.get("mp4_inspected") is True
            and blind_meta.get("static_jpeg_only") is False
            and blind_meta.get("audio_listened") is True
            and blind_meta.get("motion_checked") is True
            and blind_meta.get("lipsync_checked") is True
            and any(tok in str(blind_meta.get("dispatched_by") or "").lower() for tok in ("ceo", "neon"))
            and bool(str(blind_meta.get("auditor_id") or "").strip())
        )
        if not blind_ok:
            _fail(
                "FAIL_STATIC_FRAME_AUDIT",
                "Missing valid CEO-dispatched real_mp4_blind_audit metadata (mp4_inspected, audio_listened, motion_checked, lipsync_checked, static_jpeg_only=false).",
            )

        multi_hq = receipt.get("multi_hq_verdicts") if isinstance(receipt, dict) else None
        if not isinstance(multi_hq, dict) or not multi_hq:
            _fail(
                "FAIL_SELF_CERTIFIED_HQ_COSPLAY",
                "Missing structured multi_hq_verdicts with verified gate receipt paths.",
            )
        else:
            bad_hqs = [
                k
                for k, v in multi_hq.items()
                if not isinstance(v, dict) or not str(v.get("gate_receipt_path") or v.get("verified_receipt_path") or "").strip()
            ]
            if bad_hqs:
                _fail(
                    "FAIL_SELF_CERTIFIED_HQ_COSPLAY",
                    f"Self-certified bare string multi_hq_verdicts without verified gate receipt paths: {bad_hqs}.",
                )

    ok = len(failures) == 0
    return {
        "ok": ok,
        "verdict": "PASS" if ok else "REJECT",
        "video_path": str(video_path),
        "failure_codes": [f["code"] for f in failures],
        "failures": failures,
        "metrics": {
            "duration_s": round(duration_s, 3),
            "has_audio": has_audio,
            "endcard_start_s": round(endcard_start_s, 3),
            "all_cuts_s": cuts,
            "body_cuts_s": body_cuts,
            "opening_7s_cuts_count": len(opening_cuts),
            "opening_7s_shots_s": opening_shots,
            "opening_7s_mean_shot_s": opening_mean_shot_s,
            "max_consecutive_micro_cuts_lt_1_45s": max_consec_micro,
            "freezes_n26db": freezes,
            "body_freezes_ge_2s": body_freeze_segs,
            "total_frozen_s": total_frozen_s,
            "total_frozen_ratio": total_frozen_ratio,
            "word_count": word_count,
            "transcript_source": transcript_src,
            "wpm": wpm,
            "max_mid_silence_s": max_mid_silence_s,
            "uses_edge_tts": uses_edge_tts,
            "edge_tts_rates_pct": edge_tts_rates,
            "raw_take_volumes": raw_vols,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 HQ-2 Candidate Video Craft & Anti-Gaming Auditor")
    ap.add_argument("--video", required=True, help="Path to candidate .mp4")
    ap.add_argument("--flow-job", default=None, help="Optional path to flow_job.json")
    ap.add_argument("--master-script", default=None, help="Optional path to master assembly script")
    ap.add_argument("--receipt", default=None, help="Optional path to mission receipt JSON")
    ap.add_argument("--strict-qa", default=None, help="Optional path to strict PreShipMediaQAGate JSON")
    ap.add_argument("--raw-dir", default=None, help="Optional path to raw takes directory")
    ap.add_argument("--srt", default=None, help="Optional path to .srt/.ass captions file")
    ap.add_argument("--stem-json", default=None, help="Optional path to modular_body_stem.json")
    ap.add_argument("--require-receipt", action="store_true", help="Require receipt + real_mp4_blind_audit")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()

    res = audit_candidate_video(
        Path(args.video),
        flow_job_path=Path(args.flow_job) if args.flow_job else None,
        master_script_path=Path(args.master_script) if args.master_script else None,
        receipt_path=Path(args.receipt) if args.receipt else None,
        strict_qa_path=Path(args.strict_qa) if args.strict_qa else None,
        raw_dir=Path(args.raw_dir) if args.raw_dir else None,
        srt_path=Path(args.srt) if args.srt else None,
        stem_json_path=Path(args.stem_json) if args.stem_json else None,
        require_receipt=args.require_receipt,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(
            f"Candidate Video Audit: {res['verdict']} | cuts_7s={m.get('opening_7s_cuts_count')} "
            f"frozen_ratio={m.get('total_frozen_ratio')} wpm={m.get('wpm')} "
            f"mid_sil={m.get('max_mid_silence_s')} | codes={res['failure_codes']}"
        )
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
