#!/usr/bin/env python3
"""gate_murch_craft_editing.py — Tier-0 Walter Murch Editing Craft, Speech-Tail & Mastering Gate (15%)."""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2 import (
    GATE_WEIGHTS,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    read_json,
)

DEFAULT_JAR_REL = Path("plans") / "flow_refs" / "01_Rootation_Jar_Official.jpg"
TARGET_LUFS = -14.0
LUFS_TOLERANCE = 0.5
TAIL_RMS_MAX_DBFS = -35.0
MIN_QUIET_MS_REQ = 250


def inspect_builder_script(builder_path: Path) -> dict[str, Any]:
    """Statically inspect scripts/build_24cr_ugc_reel.py for speech-tail guard & zero pixel/aloop hacks."""
    if not builder_path.is_file():
        return {
            "exists": False,
            "has_speech_tail_guard": False,
            "min_quiet_ms_default": 0,
            "speech_rms_thresh_db_default": 0.0,
            "zero_active_aloop": False,
            "zero_pixel_hacks": False,
        }

    src = builder_path.read_text(encoding="utf-8", errors="replace")
    has_guard = False
    min_quiet_ms = 0
    speech_rms_thresh_db = 0.0
    cv2_imported = False
    pixel_hack_calls: list[str] = []

    try:
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "find_safe_speech_tail_cut":
                has_guard = True
                args = node.args.args
                defaults = node.args.defaults
                # Map positional args with defaults from the right
                if defaults:
                    for arg, dflt in zip(args[-len(defaults):], defaults):
                        if arg.arg == "min_quiet_ms" and isinstance(dflt, ast.Constant):
                            min_quiet_ms = int(dflt.value)
                        elif arg.arg == "speech_rms_thresh_db" and isinstance(dflt, (ast.Constant, ast.UnaryOp)):
                            speech_rms_thresh_db = float(ast.literal_eval(dflt))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in ("cv2", "numpy"):
                        cv2_imported = True
            elif isinstance(node, ast.ImportFrom):
                if node.module in ("cv2", "numpy"):
                    cv2_imported = True
            elif isinstance(node, ast.Attribute):
                if node.attr in ("putpixel", "getdata", "alpha_composite"):
                    pixel_hack_calls.append(node.attr)
    except SyntaxError:
        pass

    # Check aloop only appears in guard/comments/docstrings, never in an actual filter string assignment
    active_aloop_lines: list[int] = []
    for lineno, line in enumerate(src.splitlines(), start=1):
        low = line.lower()
        if "aloop" not in low:
            continue
        stripped = low.strip()
        if (
            stripped.startswith("#")
            or "zero aloop" in low
            or "zero_aloop" in low
            or "aloop is strictly banned" in low
            or '"aloop" in fc_aud' in low
            or '"aloop" not in fc_aud' in low
            or stripped.startswith("-")
        ):
            continue
        active_aloop_lines.append(lineno)

    speech_guard_ok = has_guard and min_quiet_ms >= MIN_QUIET_MS_REQ and speech_rms_thresh_db <= TAIL_RMS_MAX_DBFS
    zero_pixel_hacks = (not cv2_imported) and (len(pixel_hack_calls) == 0)
    zero_active_aloop = len(active_aloop_lines) == 0

    return {
        "exists": True,
        "has_speech_tail_guard": speech_guard_ok,
        "min_quiet_ms_default": min_quiet_ms,
        "speech_rms_thresh_db_default": speech_rms_thresh_db,
        "zero_active_aloop": zero_active_aloop,
        "active_aloop_lines": active_aloop_lines,
        "zero_pixel_hacks": zero_pixel_hacks,
        "cv2_imported": cv2_imported,
        "pixel_hack_calls": pixel_hack_calls,
    }


def inspect_anti_gaming_video_gates(repo_root: Path) -> dict[str, Any]:
    """Verify Stage-1 pre-flight and Stage-3 post-render anti-gaming video gates exist and compile cleanly."""
    preflight_p = repo_root / "scripts" / "hq2" / "validate_preflight_flow_job.py"
    auditor_p = repo_root / "scripts" / "hq2" / "audit_candidate_video.py"
    checks: dict[str, bool] = {}
    for key, path, fn_name in (
        ("preflight_validator_ok", preflight_p, "validate_preflight_flow_job"),
        ("candidate_auditor_ok", auditor_p, "audit_candidate_video"),
    ):
        ok = False
        if path.is_file():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
                ok = any(isinstance(n, ast.FunctionDef) and n.name == fn_name for n in tree.body)
            except SyntaxError:
                ok = False
        checks[key] = ok
    checks["anti_gaming_video_gates_ready"] = all(checks.values())
    return {
        **checks,
        "preflight_validator_path": str(preflight_p),
        "candidate_auditor_path": str(auditor_p),
    }


def evaluate_murch_craft_editing(
    repo_root: Path = REPO_ROOT,
    *,
    builder_path: Path | None = None,
    tail_fix_receipt: dict[str, Any] | None = None,
    schedule_receipt: dict[str, Any] | None = None,
    jar_ref_path: Path | None = None,
) -> dict[str, Any]:
    b_path = builder_path if builder_path is not None else (repo_root / "scripts" / "build_24cr_ugc_reel.py")
    tf = tail_fix_receipt if tail_fix_receipt is not None else read_json(repo_root / "scratch" / "p4_grace_v3_tail_fix_receipt.json", {})
    sr = schedule_receipt if schedule_receipt is not None else read_json(repo_root / "scratch" / "wave6_p4_grace_v3_schedule_receipt.json", {})
    jar_path = jar_ref_path if jar_ref_path is not None else (repo_root / DEFAULT_JAR_REL)

    builder_info = inspect_builder_script(b_path)
    anti_gaming_info = inspect_anti_gaming_video_gates(repo_root)

    container = tf.get("container_verified") or {}
    tail_lufs = container.get("lufs")
    sched_video = sr.get("video") or {}
    sched_lufs = sched_video.get("integrated_lufs")

    lufs_vals = [float(v) for v in (tail_lufs, sched_lufs) if v is not None]
    lufs_ok = bool(lufs_vals) and all(abs(v - TARGET_LUFS) <= LUFS_TOLERANCE for v in lufs_vals)

    xcorr = tf.get("xcorr_proof_vs_7.00_7.25") or {}
    receipt_zero_aloop = bool(xcorr.get("zero_aloop", False)) and bool(xcorr.get("all_cta_pauses_below_0_15", False))

    tail_rms = tf.get("tail_rms_proof") or {}
    raw_tail_db = tail_rms.get("raw_clip_tail_7.50_7.70_dbfs")
    tail_clean = bool(tail_rms.get("raw_clip_below_minus_37_dbfs", False)) or (
        raw_tail_db is not None and float(raw_tail_db) <= TAIL_RMS_MAX_DBFS
    )
    jar_exists = jar_path.is_file()

    failing_items: list[dict[str, Any]] = []
    if not builder_info["has_speech_tail_guard"]:
        failing_items.append(
            {
                "code": "MISSING_SPEECH_TAIL_GUARD",
                "severity": "CRITICAL",
                "detail": "scripts/build_24cr_ugc_reel.py missing permanent find_safe_speech_tail_cut(>=250ms, <=-35dBFS).",
                "owner": "Murch",
            }
        )
    if not builder_info["zero_active_aloop"] or not receipt_zero_aloop:
        failing_items.append(
            {
                "code": "ALOOP_ARTIFACT_OR_INVARIANT_BREACH",
                "severity": "CRITICAL",
                "detail": "Audio aloop filter or xcorr echo breach detected in builder or latest render receipt.",
                "owner": "Murch",
            }
        )
    if not builder_info["zero_pixel_hacks"]:
        failing_items.append(
            {
                "code": "PIXEL_HACK_OR_CV2_DETECTED",
                "severity": "HIGH",
                "detail": "OpenCV (cv2) or pixel-level hack detected inside build_24cr_ugc_reel.py.",
                "owner": "Murch",
            }
        )
    if not lufs_ok:
        failing_items.append(
            {
                "code": "LUFS_MASTERING_OFF_TARGET",
                "severity": "HIGH",
                "detail": f"Latest render LUFS ({lufs_vals}) deviates from -14.0 LUFS +/- {LUFS_TOLERANCE}.",
                "owner": "Murch",
            }
        )
    if not tail_clean:
        failing_items.append(
            {
                "code": "SPEECH_TAIL_NOT_QUIET",
                "severity": "HIGH",
                "detail": f"Latest render tail RMS ({raw_tail_db} dBFS) exceeds {TAIL_RMS_MAX_DBFS} dBFS.",
                "owner": "Murch",
            }
        )
    if not jar_exists:
        failing_items.append(
            {
                "code": "OFFICIAL_RED_JAR_REF_MISSING",
                "severity": "CRITICAL",
                "detail": f"Official Red Jar reference asset missing at {jar_path}.",
                "owner": "Murch",
            }
        )
    if not anti_gaming_info["anti_gaming_video_gates_ready"]:
        failing_items.append(
            {
                "code": "MISSING_HQ2_ANTI_GAMING_VIDEO_GATE",
                "severity": "CRITICAL",
                "detail": "Missing or invalid scripts/hq2/validate_preflight_flow_job.py or audit_candidate_video.py.",
                "owner": "Murch",
            }
        )

    score_parts = [
        20.0 if builder_info["has_speech_tail_guard"] else 0.0,
        20.0 if (builder_info["zero_active_aloop"] and receipt_zero_aloop) else 0.0,
        15.0 if builder_info["zero_pixel_hacks"] else 0.0,
        15.0 if lufs_ok else 0.0,
        10.0 if tail_clean else 0.0,
        10.0 if jar_exists else 0.0,
        10.0 if anti_gaming_info["anti_gaming_video_gates_ready"] else 0.0,
    ]
    score = clamp_score(sum(score_parts))
    status = "PASS" if not failing_items else ("FAIL" if score < 60.0 else "WARN")

    return build_gate_result(
        agent="Murch",
        gate_id="gate_murch_craft_editing",
        weight=GATE_WEIGHTS["Murch"],
        score=score,
        status=status,
        checks={
            "speech_tail_guard_present": builder_info["has_speech_tail_guard"],
            "zero_aloop_verified": builder_info["zero_active_aloop"] and receipt_zero_aloop,
            "zero_opencv_pixel_hacks": builder_info["zero_pixel_hacks"],
            "lufs_minus_14_verified": lufs_ok,
            "speech_tail_clean": tail_clean,
            "official_red_jar_ref_exists": jar_exists,
            "anti_gaming_video_gates_ready": anti_gaming_info["anti_gaming_video_gates_ready"],
        },
        failing_items=failing_items,
        metrics={
            "builder_inspection": builder_info,
            "anti_gaming_video_gates": anti_gaming_info,
            "tail_fix_lufs": tail_lufs,
            "schedule_receipt_lufs": sched_lufs,
            "raw_clip_tail_dbfs": raw_tail_db,
            "receipt_zero_aloop": receipt_zero_aloop,
            "official_red_jar_path": str(jar_path),
            "official_red_jar_exists": jar_exists,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Murch Craft & Editing Invariants Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_murch_craft_editing()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(
            f"Murch Gate: {res['score']}/100 ({res['status']}) | "
            f"lufs={m['tail_fix_lufs']} tail={m['raw_clip_tail_dbfs']} jar={m['official_red_jar_exists']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
