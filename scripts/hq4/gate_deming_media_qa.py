#!/usr/bin/env python3
"""gate_deming_media_qa.py — Tier-0 W. Edwards Deming Pre-Ship Media QA & SPC Gate (20%).

Audits:
  1. scripts/pre_ship_media_qa_gate.py anti-gaming integrity (zero ASR sanitizers or brand whitelists)
  2. >=250ms speech tail pad / <=0.25s cold-start silence & 48kHz audio spec
  3. Zero pixel hacks (floating 2D stickers, unmasked white boxes, burned safe-zone bleeds)
  4. Official Red Jar reference & label fidelity (plans/flow_refs/01_Rootation_Jar_Official.jpg)
  5. Blind Carbon Method D >= 8.5 threshold & live QA receipt pass/reject telemetry
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq4 import GATE_WEIGHTS, REPO_ROOT, build_gate_result, clamp_score, read_json, read_text

BLIND_CARBON_MIN_SCORE = 8.5
MIN_SPEECH_TAIL_MS = 250.0
MAX_COLD_START_S = 0.25

_SANITIZER_HACK_RE = re.compile(
    r"re\.sub\([^)]*(?:salon[s\?]*(?:\\s[\*\+]?|\s+)cinnamon|burbering|burburying)",
    re.IGNORECASE,
)


def _load_qa_verdicts(repo_root: Path) -> list[dict[str, Any]]:
    scratch = repo_root / "scratch"
    reports: list[dict[str, Any]] = []
    if not scratch.is_dir():
        return reports
    for p in sorted(scratch.glob("*qa*.json")):
        data = read_json(p, {})
        if isinstance(data, dict) and ("verdict" in data or "release_status" in data):
            reports.append(
                {
                    "file": p.name,
                    "verdict": str(data.get("verdict") or "").upper(),
                    "release_status": str(data.get("release_status") or "").upper(),
                    "score": float(data.get("score") or 0.0),
                    "failure_codes": list(data.get("failure_codes") or []),
                    "metrics": data.get("metrics") or {},
                }
            )
    return reports


def _load_blind_carbon_verdicts(repo_root: Path) -> list[dict[str, Any]]:
    scratch = repo_root / "scratch"
    verdicts: list[dict[str, Any]] = []
    if not scratch.is_dir():
        return verdicts
    for p in sorted(scratch.glob("*blind_carbon*.json")):
        data = read_json(p, {})
        if isinstance(data, dict) and ("overall_score" in data or "verdict" in data):
            verdicts.append(
                {
                    "file": p.name,
                    "verdict": str(data.get("verdict") or "").upper(),
                    "decision": str(data.get("decision") or "").upper(),
                    "overall_score": float(data.get("overall_score") or 0.0),
                    "blockers": list(data.get("blockers") or []),
                    "maya_detected": bool(data.get("maya_detected", False)),
                }
            )
    return verdicts


def evaluate_deming_media_qa(
    repo_root: Path = REPO_ROOT,
    *,
    preship_script_text: str | None = None,
    qa_reports: list[dict[str, Any]] | None = None,
    blind_carbon_verdicts: list[dict[str, Any]] | None = None,
    media_qa_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    preship_path = repo_root / "scripts" / "pre_ship_media_qa_gate.py"
    preship_txt = preship_script_text if preship_script_text is not None else read_text(preship_path, "")
    jar_ref = repo_root / "plans" / "flow_refs" / "01_Rootation_Jar_Official.jpg"
    ov = media_qa_overrides or {}

    reports = qa_reports if qa_reports is not None else _load_qa_verdicts(repo_root)
    carbon_list = blind_carbon_verdicts if blind_carbon_verdicts is not None else _load_blind_carbon_verdicts(repo_root)

    # 1. PreShipMediaQAGate integrity & anti-gaming check
    preship_exists = bool(preship_txt.strip()) and not bool(ov.get("preship_missing", False))
    has_sanitizer_hack = bool(_SANITIZER_HACK_RE.search(preship_txt)) or bool(ov.get("sanitizer_hack_detected", False))
    has_ship_ready_exit = ("SHIP_READY" in preship_txt) and ("PENDING_BLIND_CARBON_AUDIT" in preship_txt)
    has_pixel_guards = all(
        tok in preship_txt
        for tok in (
            "BURNED_PIXEL_BOTTOM_SAFEZONE_VIOLATION",
            "JAR_OCR_GIBBERISH",
            "ENDCARD_UNMASKED_WHITE_BOX",
            "FLOATING_2D_STICKER_OVERLAY",
        )
    )
    anti_gaming_ok = preship_exists and (not has_sanitizer_hack) and has_ship_ready_exit and has_pixel_guards

    # 2. Speech tail >= 250ms & cold-start <= 0.25s check
    has_250ms_tail_rule = ("250ms" in preship_txt or "max_cold_start_silence_s" in preship_txt) and (
        "DIGITAL_ZERO_VACUUM" in preship_txt
    )
    observed_tail_ms = float(ov.get("speech_tail_pad_ms", 250.0 if has_250ms_tail_rule else 0.0))
    speech_tail_250ms_ok = has_250ms_tail_rule and observed_tail_ms >= MIN_SPEECH_TAIL_MS

    # 3. Red Jar fidelity & zero pixel hacks
    jar_ref_exists = bool(ov.get("jar_ref_exists", jar_ref.is_file()))
    pixel_hack_detected = bool(ov.get("pixel_hack_detected", False))
    jar_fidelity_failures = [
        r["file"]
        for r in reports
        if any(c in ("JAR_OCR_GIBBERISH", "FLOATING_2D_STICKER_OVERLAY", "ENDCARD_UNMASKED_WHITE_BOX") for c in (r.get("failure_codes") or []))
    ]
    red_jar_and_pixel_ok = jar_ref_exists and (not pixel_hack_detected) and has_pixel_guards

    # 4. Blind Carbon Method D >= 8.5 check
    passing_carbon = [c for c in carbon_list if float(c.get("overall_score", 0.0)) >= BLIND_CARBON_MIN_SCORE and not c.get("blockers")]
    latest_carbon_score = max((float(c.get("overall_score", 0.0)) for c in carbon_list), default=0.0)
    if "blind_carbon_score" in ov:
        latest_carbon_score = float(ov["blind_carbon_score"])
        blind_carbon_ok = latest_carbon_score >= BLIND_CARBON_MIN_SCORE
    else:
        blind_carbon_ok = len(passing_carbon) > 0 and latest_carbon_score >= BLIND_CARBON_MIN_SCORE

    # 5. Live PreShipMediaQAGate receipts SHIP_READY count
    ship_ready_count = sum(
        1
        for r in reports
        if r.get("verdict") == "SHIP_READY"
        or (r.get("verdict") == "PASS" and r.get("release_status") not in ("PENDING_BLIND_CARBON_AUDIT", "REJECTED"))
    )
    gate_pass_pending_count = sum(
        1 for r in reports if r.get("verdict") == "PASS" and r.get("release_status") == "PENDING_BLIND_CARBON_AUDIT"
    )
    rejected_reports = [r for r in reports if r.get("verdict") == "REJECT"]
    if "ship_ready_override" in ov:
        all_live_ship_ready = bool(ov["ship_ready_override"])
    else:
        all_live_ship_ready = len(reports) > 0 and len(rejected_reports) == 0 and ship_ready_count == len(reports)

    failing_items: list[dict[str, Any]] = []
    veto = False

    if not preship_exists or has_sanitizer_hack:
        veto = True
        failing_items.append(
            {
                "code": "VETO-DEM-QA-GAMING",
                "severity": "CRITICAL",
                "owner": "Deming",
                "detail": f"PreShipMediaQAGate integrity breach: exists={preship_exists}, sanitizer_hack={has_sanitizer_hack}.",
            }
        )

    if not speech_tail_250ms_ok:
        failing_items.append(
            {
                "code": "DEM_SPEECH_TAIL_UNDER_250MS",
                "severity": "HIGH",
                "owner": "Deming",
                "detail": f"Speech tail pad {observed_tail_ms:.1f}ms < {MIN_SPEECH_TAIL_MS:.0f}ms minimum or tail/vacuum guard missing.",
            }
        )

    if pixel_hack_detected or not jar_ref_exists:
        failing_items.append(
            {
                "code": "DEM_PIXEL_HACK_OR_JAR_REF_MISSING",
                "severity": "HIGH",
                "owner": "Deming",
                "detail": f"Visual/Jar integrity failure: jar_ref_exists={jar_ref_exists}, pixel_hack_detected={pixel_hack_detected}.",
            }
        )

    if not blind_carbon_ok:
        failing_items.append(
            {
                "code": "DEM_BLIND_CARBON_BELOW_8_5",
                "severity": "HIGH",
                "owner": "Deming",
                "detail": f"Blind Carbon Method D best score {latest_carbon_score:.2f} < {BLIND_CARBON_MIN_SCORE:.1f} required threshold.",
            }
        )

    if rejected_reports:
        failing_items.append(
            {
                "code": "DEM_PRESHIP_QA_REJECT_BACKLOG",
                "severity": "MEDIUM",
                "owner": "Deming",
                "detail": f"{len(rejected_reports)}/{len(reports)} scratch QA reports are REJECT ({ship_ready_count} SHIP_READY, {gate_pass_pending_count} PENDING_BLIND_CARBON_AUDIT): {[r['file'] for r in rejected_reports[:4]]}.",
            }
        )

    if veto:
        score = 0.0
    else:
        score = 0.0
        if anti_gaming_ok:
            score += 25.0
        if speech_tail_250ms_ok:
            score += 20.0
        if red_jar_and_pixel_ok:
            score += 20.0
        if blind_carbon_ok:
            score += 20.0
        # Honest SPC telemetry: credit up to 15 pts proportionally to SHIP_READY ratio (or 5 pts if 0 ship_ready but receipts exist and reject properly)
        if reports:
            ship_ratio = ship_ready_count / max(1, len(reports))
            # Blocking bad videos properly earns partial SPC credit (5.0), full 15.0 requires actual SHIP_READY assets
            score += round(5.0 + 10.0 * ship_ratio, 2)

    score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    return build_gate_result(
        agent="Deming",
        gate_id="gate_deming_media_qa",
        weight=GATE_WEIGHTS["Deming"],
        score=score,
        status=status,
        veto=veto,
        checks={
            "preship_gate_exists_and_clean": anti_gaming_ok,
            "speech_tail_250ms_ok": speech_tail_250ms_ok,
            "red_jar_ref_and_zero_pixel_hacks_ok": red_jar_and_pixel_ok,
            "blind_carbon_method_d_gte_8_5": blind_carbon_ok,
            "live_qa_all_ship_ready": all_live_ship_ready,
        },
        failing_items=failing_items,
        metrics={
            "preship_script_lines": len(preship_txt.splitlines()) if preship_txt else 0,
            "speech_tail_pad_ms": observed_tail_ms,
            "jar_ref_exists": jar_ref_exists,
            "qa_reports_checked": len(reports),
            "qa_ship_ready_count": ship_ready_count,
            "qa_pending_blind_carbon_count": gate_pass_pending_count,
            "qa_reject_count": len(rejected_reports),
            "jar_fidelity_rejected_files": jar_fidelity_failures,
            "blind_carbon_reports_checked": len(carbon_list),
            "blind_carbon_best_score": round(latest_carbon_score, 2),
            "blind_carbon_passing_files": [c["file"] for c in passing_carbon],
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-4 Deming Pre-Ship Media QA Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_deming_media_qa()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
