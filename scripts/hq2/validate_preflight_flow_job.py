#!/usr/bin/env python3
"""validate_preflight_flow_job.py — Tier-0 HQ-2 Pre-Flight Flow Job Gate (BEFORE 1 cr is spent).

Enforces the 4 anti-gaming & narrative-integrity locks on Flow job manifests:
  1. Explicit `video_type` declaration (`type_a_native_talking_head` OR `type_b_pure_broll_pov`)
  2. Type A Native Talking-Head rules (0 silent-mouth directives, 0 edge-tts dubbing,
     native Flow spoken dialogue in prompt, CEO Neon preflight signoff)
  3. Type B Pure POV B-Roll rules (0 silent-staring talking-head portrait paired with
     first-person voiceover, TTS speed cap <= +15% / <= 185 WPM)
  4. Ogilvy + McKee Script Narrative Integrity (no unanswered "to tell you why..." hooks,
     0 MAYA, 0 FDA/FTC claims, 0 DM engagement-bait)

Exit codes:
  0 = PASS
  2 = REJECT (fail-closed)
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

from scripts.hq2 import MAYA_RE, read_json
from scripts.hq2.gate_berger_viral_triggers import ENGAGEMENT_BAIT_RE
from scripts.hq2.gate_mckee_story_persona import MEDICAL_CLAIM_RE
from scripts.hq2.mathis_creative_rules import validate_mathis_job_rules

VALID_VIDEO_TYPES = ("type_a_native_talking_head", "type_b_pure_broll_pov")

SILENT_MOUTH_RE = re.compile(
    r"\b(mouth\s+(?:remains|stays)\s+closed|no\s+talking|no\s+lip\s+movement|"
    r"silent\s+visual\s+reaction|lips\s+shut|without\s+speaking|zero\s+talking)\b",
    re.I,
)
NATIVE_SPEECH_PROMPT_RE = re.compile(
    r'(["\u201c][^"\u201d]{8,}["\u201d]|'
    r"\b(?:speaks?\s+(?:directly|naturally|clearly|the\s+line|into)|"
    r"speaking\s+(?:directly|naturally|clearly|to\s+camera)|"
    r"says?\s+(?:directly|naturally|to\s+camera|the\s+line)|"
    r"native\s+(?:flow\s+)?speech|spoken\s+dialogue|dialogue\s*:)\b)",
    re.I,
)
EXTERNAL_TTS_RE = re.compile(
    r"\b(edge[-_ ]?tts|en-us-arianeural|es-us-[a-z]+neural|neural\s*tts|external\s*tts)\b",
    re.I,
)
FACE_STARE_RE = re.compile(
    r"\b(selfie|front-facing|to\s+the\s+camera|toward\s+the\s+camera|eye\s+contact|"
    r"direct[- ]to[- ]camera|talking[- ]head|nods?\s+calmly|smiles?\s+(?:warmly|calmly|confidently))\b",
    re.I,
)
FIRST_PERSON_VO_RE = re.compile(
    r"\b(i'?m\s+standing\s+right\s+here|i'?m\s+here\s+to|i\s+used\s+to|i\s+just\s+started|"
    r"estoy\s+aqu[ií]|yo\s+antes|empec[eé]\s+a)\b",
    re.I,
)
HOOK_PROMISE_RE = re.compile(
    r"\b(to\s+tell\s+you\s+why|here'?s\s+why|this\s+is\s+why|"
    r"para\s+decirte\s+por\s+qu[eé]|por\s+esto\s+te\s+pasa)\b",
    re.I,
)
CAUSAL_BODY_RE = re.compile(
    r"\b(because|reason|causes?|makes?\s+you|spikes?|drops?|triggers?|"
    r"due\s+to|since\s+your|that'?s\s+why|porque|raz[oó]n|por\s+eso|"
    r"causa|provoca|dispara)\b",
    re.I,
)
EXTRA_BAIT_RE = re.compile(
    r"\b(escribe\s+(?:yo|info)|comenta\s+link|comment\s+link|comenta\s+precio|comment\s+price)\b",
    re.I,
)
PCT_RATE_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")


def _extract_script_sections(job: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return (hook_text, body_text, cta_text, all_script_text)."""
    hook_parts: list[str] = []
    body_parts: list[str] = []
    cta_parts: list[str] = []
    extra_parts: list[str] = []

    for mod_key in ("modular_script_en", "modular_script_es", "modular_script"):
        mod = job.get(mod_key)
        if isinstance(mod, dict):
            for hk in ("pre_hook_swappable", "pre_hook", "hook"):
                if mod.get(hk):
                    hook_parts.append(str(mod[hk]))
            for bk in ("locked_body_review", "locked_body", "body"):
                if mod.get(bk):
                    body_parts.append(str(mod[bk]))
            for ck in ("cta_bio_only", "cta"):
                if mod.get(ck):
                    cta_parts.append(str(mod[ck]))

    for hk in ("pre_hook", "hook", "hook_text"):
        if job.get(hk):
            hook_parts.append(str(job[hk]))
    for bk in ("body", "body_text", "locked_body"):
        if job.get(bk):
            body_parts.append(str(job[bk]))
    for ck in ("cta", "cta_text", "cta_bio_only"):
        if job.get(ck):
            cta_parts.append(str(job[ck]))

    for sk in ("script", "spoken_script", "voiceover_script", "narration"):
        val = job.get(sk)
        if isinstance(val, str) and val.strip():
            extra_parts.append(val.strip())
        elif isinstance(val, dict):
            extra_parts.extend(str(v) for v in val.values() if isinstance(v, str) and v.strip())

    for clip in job.get("clips") or []:
        if isinstance(clip, dict):
            for k in ("spoken_dialogue", "voiceover_text", "dialogue"):
                if clip.get(k):
                    extra_parts.append(str(clip[k]))

    hook_txt = " ".join(hook_parts).strip()
    body_txt = " ".join(body_parts).strip()
    cta_txt = " ".join(cta_parts).strip()

    if not hook_txt and not body_txt and extra_parts:
        joined = " ".join(extra_parts).strip()
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", joined) if s.strip()]
        if sents:
            hook_txt = sents[0]
            body_txt = " ".join(sents[1:]).strip()

    all_txt = " ".join(p for p in (hook_txt, body_txt, cta_txt, " ".join(extra_parts)) if p).strip()
    return hook_txt, body_txt, cta_txt, all_txt


def _collect_tts_rates_and_wpm(job: dict[str, Any]) -> tuple[list[float], list[float], bool]:
    """Return (pct_rates, wpm_values, external_tts_detected)."""
    pcts: list[float] = []
    wpms: list[float] = []
    ext_tts = False

    def _scan_obj(obj: Any) -> None:
        nonlocal ext_tts
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                if kl in ("use_edge_tts", "external_tts") and v is True:
                    ext_tts = True
                elif kl in ("tts_voice", "tts_engine", "voiceover_engine", "audio_source", "audio_mode"):
                    s = str(v or "")
                    if EXTERNAL_TTS_RE.search(s) or kl == "tts_voice" and s.strip():
                        ext_tts = True
                elif kl in ("tts_rate", "voiceover_rate") and isinstance(v, (str, int, float)):
                    m = PCT_RATE_RE.search(str(v))
                    if m:
                        pcts.append(float(m.group(1)))
                    elif isinstance(v, (int, float)):
                        pcts.append(float(v))
                elif kl == "tts_rates" and isinstance(v, dict):
                    for rv in v.values():
                        m = PCT_RATE_RE.search(str(rv))
                        if m:
                            pcts.append(float(m.group(1)))
                        elif isinstance(rv, (int, float)):
                            pcts.append(float(rv))
                elif kl in ("speech_wpm", "target_wpm", "tts_wpm", "wpm") and isinstance(v, (int, float)):
                    wpms.append(float(v))
                else:
                    _scan_obj(v)
        elif isinstance(obj, list):
            for item in obj:
                _scan_obj(item)
        elif isinstance(obj, str):
            if EXTERNAL_TTS_RE.search(obj):
                ext_tts = True

    # Scan non-signoff fields for external TTS markers
    sanitized = {k: v for k, v in job.items() if k != "multi_hq_signoff"}
    _scan_obj(sanitized)
    return pcts, wpms, ext_tts


def validate_preflight_flow_job(
    job: dict[str, Any],
    *,
    job_path: str | None = None,
) -> dict[str, Any]:
    """Deterministically validate a Flow job manifest BEFORE spending credits."""
    failures: list[dict[str, str]] = []
    seen_codes: set[str] = set()

    def _fail(code: str, detail: str, severity: str = "BLOCK") -> None:
        if code not in seen_codes:
            seen_codes.add(code)
            failures.append({"code": code, "severity": severity, "detail": detail})

    if not isinstance(job, dict) or not job:
        _fail("FAIL_INVALID_FLOW_JOB", "Flow job JSON is missing or empty.")
        return {
            "ok": False,
            "verdict": "REJECT",
            "job_path": job_path,
            "video_type": None,
            "failure_codes": [f["code"] for f in failures],
            "failures": failures,
        }

    video_type = str(job.get("video_type") or "").strip()
    if video_type not in VALID_VIDEO_TYPES:
        _fail(
            "FAIL_MISSING_VIDEO_TYPE",
            f"Explicit 'video_type' in {VALID_VIDEO_TYPES} is required (got {video_type!r}).",
        )

    signoff_block = job.get("preflight_signoff") if isinstance(job.get("preflight_signoff"), dict) else {}
    ceo_approved = (job.get("ceo_neon_preflight_approved") is True) or (
        signoff_block.get("ceo_neon_preflight_approved") is True
    )
    if not ceo_approved:
        _fail(
            "FAIL_MISSING_CEO_PREFLIGHT_SIGNOFF",
            "Missing ceo_neon_preflight_approved: true (CEO/Neon must approve script + prompt before Flow generation).",
        )

    clips = [c for c in (job.get("clips") or []) if isinstance(c, dict)]
    prompts = [str(c.get("flow_prompt") or "") for c in clips]
    hook_txt, body_txt, cta_txt, all_script_txt = _extract_script_sections(job)
    pct_rates, wpm_vals, ext_tts = _collect_tts_rates_and_wpm(job)

    silent_prompt_hits = [
        {"clip_id": c.get("clip_id"), "match": m.group(0)}
        for c in clips
        for m in [SILENT_MOUTH_RE.search(str(c.get("flow_prompt") or ""))]
        if m
    ]

    if video_type == "type_a_native_talking_head":
        if silent_prompt_hits:
            _fail(
                "FAIL_SILENT_TALKING_HEAD_PROMPT",
                f"Type A native talking-head forbids silent-mouth directives in flow_prompt: {silent_prompt_hits}.",
            )
        if ext_tts:
            _fail(
                "FAIL_EXTERNAL_TTS_ON_TALKING_HEAD",
                "Type A native talking-head forbids external edge-tts/TTS dubbing over face clips.",
            )
        has_native_speech = any(
            NATIVE_SPEECH_PROMPT_RE.search(str(c.get("flow_prompt") or ""))
            or (c.get("native_flow_speech") is True and bool(str(c.get("spoken_dialogue") or "").strip()))
            for c in clips
        )
        if not has_native_speech:
            _fail(
                "FAIL_MISSING_NATIVE_FLOW_DIALOGUE",
                "Type A native talking-head requires explicit spoken dialogue or native Flow speech markers in flow_prompt.",
            )
    elif video_type == "type_b_pure_broll_pov":
        has_face_ref = any(
            "persona" in str(ref).lower()
            for c in clips
            for ref in (c.get("reference_images") or [])
        ) or bool(str((job.get("refs") or {}).get("persona_ref") or "").strip())
        face_stare_hit = any(FACE_STARE_RE.search(p) for p in prompts)
        if silent_prompt_hits and (face_stare_hit or has_face_ref) and FIRST_PERSON_VO_RE.search(all_script_txt):
            _fail(
                "FAIL_STARING_SILENT_FACE_WITH_VOICEOVER",
                "Type B pure B-roll POV forbids silent-staring talking-head portraits paired with first-person voiceover.",
            )
        bad_pcts = [r for r in pct_rates if r > 15.0]
        bad_wpms = [w for w in wpm_vals if w > 185.0]
        if bad_pcts or bad_wpms:
            _fail(
                "FAIL_TTS_SPEED_EXCEEDS_CAP",
                f"Type B TTS speed exceeds natural cap (<=+15% / <=185 WPM): rates={bad_pcts}, wpm={bad_wpms}.",
            )
    else:
        # Missing video_type: still flag silent-talking-head conflict if silent mouth directive co-occurs with spoken script
        if silent_prompt_hits and all_script_txt:
            _fail(
                "FAIL_SILENT_TALKING_HEAD_PROMPT",
                f"Silent-mouth directive in flow_prompt conflicts with spoken script: {silent_prompt_hits}.",
            )
        if ext_tts and silent_prompt_hits:
            _fail(
                "FAIL_EXTERNAL_TTS_ON_TALKING_HEAD",
                "External TTS dubbing paired with silent-mouth clip prompt is forbidden.",
            )

    # Ogilvy + McKee Narrative Integrity
    hook_check_src = hook_txt or all_script_txt
    if hook_check_src and HOOK_PROMISE_RE.search(hook_check_src):
        if not CAUSAL_BODY_RE.search(body_txt):
            _fail(
                "FAIL_BROKEN_HOOK_PROMISE",
                "Hook promises an explanation ('to tell you why' / 'here's why'), but body contains zero causal explanation markers.",
            )

    # Zero MAYA across active persona/refs/clips/script/caption (exclude compliance_locks/multi_hq_signoff declarations)
    maya_surfaces = [
        str(job.get("persona") or ""),
        str(job.get("page_key") or ""),
        str(job.get("page_name") or ""),
        json.dumps(job.get("refs") or {}, ensure_ascii=False),
        json.dumps(clips, ensure_ascii=False),
        all_script_txt,
        str(job.get("caption") or ""),
        str(job.get("pinned_comment") or ""),
    ]
    if MAYA_RE.search("\n".join(maya_surfaces)):
        _fail("FAIL_RETIRED_MAYA_PERSONA", "Retired persona 'maya' detected in Flow job manifest.")

    # Zero FDA/FTC claims & DM bait on script, clip prompts, angles, captions (exclude compliance metadata blocks)
    compliance_surfaces = [
        all_script_txt,
        str(job.get("caption") or ""),
        str(job.get("pinned_comment") or ""),
        " ".join(str(c.get("flow_prompt") or "") for c in clips),
        " ".join(str(c.get("angle") or "") for c in clips),
    ]
    combined_surface = "\n".join(s for s in compliance_surfaces if s.strip())
    med_hits = MEDICAL_CLAIM_RE.findall(combined_surface)
    if med_hits:
        _fail(
            "FAIL_FDA_FTC_MEDICAL_CLAIM",
            f"FDA/FTC medical or weight-loss claim detected: {med_hits[:5]}.",
        )
    bait_hits = ENGAGEMENT_BAIT_RE.findall(combined_surface) + EXTRA_BAIT_RE.findall(combined_surface)
    if bait_hits:
        _fail(
            "FAIL_DM_ENGAGEMENT_BAIT",
            f"DM / comment engagement-bait detected: {bait_hits[:5]}.",
        )

    # Mathis Dec 16 creative & safety rules (No Dollar Tree, Way 2 vs stale Way 1, L19 motion/geo, Wave 7+ Mustapha 150%)
    for m_fail in validate_mathis_job_rules(
        job,
        hook_txt=hook_txt,
        body_txt=body_txt,
        cta_txt=cta_txt,
        all_script_txt=all_script_txt,
        clips=clips,
    ):
        _fail(m_fail["code"], m_fail["detail"], severity=m_fail.get("severity", "BLOCK"))

    ok = len(failures) == 0
    return {
        "ok": ok,
        "verdict": "PASS" if ok else "REJECT",
        "job_path": job_path,
        "mission_id": job.get("mission_id"),
        "video_type": video_type or None,
        "ceo_neon_preflight_approved": ceo_approved,
        "failure_codes": [f["code"] for f in failures],
        "failures": failures,
        "metrics": {
            "clip_count": len(clips),
            "silent_prompt_hits": len(silent_prompt_hits),
            "external_tts_detected": ext_tts,
            "tts_rates_pct": pct_rates,
            "wpm_values": wpm_vals,
            "hook_text": hook_txt,
            "body_has_causal_marker": bool(CAUSAL_BODY_RE.search(body_txt)) if body_txt else False,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Pre-Flight Flow Job Gate (HQ-2 Anti-Gaming)")
    ap.add_argument("--job", required=True, help="Path to flow_job.json")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()

    job_p = Path(args.job)
    data = read_json(job_p, {}) if job_p.is_file() else {}
    res = validate_preflight_flow_job(data, job_path=str(job_p))

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Pre-Flight Flow Job: {res['verdict']} | codes={res['failure_codes']}")
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
