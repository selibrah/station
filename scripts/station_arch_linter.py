#!/usr/bin/env python3
"""
station_arch_linter.py — Tier-0 OpenAI/Boris Remediation-Injecting AST Architecture Linter.

Pure deterministic Python (0 LLM tokens, <1s). Mechanically detects and blocks violations
of Station v2 Hard Locks with exact, actionable remediation messages naming the replacement:

  ARCH001_ZERO_CLICK_VIOLATION  Direct HTTP calls to linktw.in / linktwin.co / affiliate amazon.com
  ARCH002_RETIRED_MAYA_PERSONA  Active generation/scheduling/activation of retired Maya / 04_Persona_Maya_EN.jpg
  ARCH003_P2_P4_WIFI_ENABLE     Enabling Wi-Fi on P2/P4 (wifi_on=1 / Android wifi-enable commands)
  ARCH004_IMMUTABLE_GATE_EDIT   Un-countersigned edits/writes to preflight_browser_guard.py or pre_ship_media_qa_gate.py
  ARCH005_UNPROTECTED_PBCOPY    Unprotected pbcopy invocations without ELEMENTAL_NO_CLIPBOARD guard
  ARCH006_RETIRED_MODEL_STRING  Retired/banned model strings (flash_lite/flash-lite, 3.5-flash, 3.8-flash, argon, opus-4-6, sonnet-4-6)
  NO_EDGE_TTS_OVERDUB                   Banned synthetic/robotic TTS (edge-tts, edge_tts, gtts, pyttsx3, elevenlabs) in active scripts
  NO_L20_HOOK_TRIM_CLIP                 Hard-trimming trim/atrim=start>=0.5s in active mastering scripts (chops L20 0.0s-1.2s hook)
  GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED  Fail-closed CEO Law C Model Eyes/Ears audit wiring & anti-bypass enforcement
  ARCH009_ZERO_FLOW_ALTERATION          CEO Law A.2: Bans atempo!=1.0, Flow setpts!=1.0, Frankenstein multi-take audio splicing, and '0G AZÚCAR' caption typo

Usage:
  python3 scripts/station_arch_linter.py
  python3 scripts/station_arch_linter.py --staged --json
  python3 scripts/station_arch_linter.py --paths path/to/file.py --json
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]

IMMUTABLE_REL_PATHS = frozenset(
    {
        "scripts/preflight_browser_guard.py",
        "scripts/pre_ship_media_qa_gate.py",
    }
)
IMMUTABLE_PINNED_SHA256: dict[str, str] = {
    "scripts/preflight_browser_guard.py": "ab443ded84a53025d3fc73800eaa13f167e06e499aa4e0d97b39686406864667",
    # Root Countersign Soufiane 2026-12-17T20:24:43Z (ops/ceo_directives/2026-12-17_fp_council_p0_p2_countersign.md)
    # + HQ#2 Red-Gate Release 2026-12-17T21:04:04Z: FP Council P2 Precision Calibration (RCS-1..7, Retry #1 adversarial recall hardening)
    "scripts/pre_ship_media_qa_gate.py": "fd31b830ad33c5f368fce37c3d0fd133b55ea839b4a4b86de18a774810f2a382",
}
IMMUTABLE_BASENAMES = frozenset(Path(p).name for p in IMMUTABLE_REL_PATHS)
COUNTERSIGN_TOKEN_RE = re.compile(r"^ROOT-COUNTERSIGN-[A-Z0-9][A-Z0-9_-]{3,}$")

DEFAULT_SCAN_DIRS = (
    "scripts",
    "apps/node-control",
    "apps/remotion-studio/scripts",
    "apps/remotion-studio/src",
    "fleet-performance-viewer",
    "evals",
)
SUPPORTED_EXTS = frozenset({".py", ".sh", ".bash", ".zsh", ".js", ".ts", ".tsx", ".mjs", ".json", ".yaml", ".yml"})
SKIP_DIR_NAMES = frozenset({"__pycache__", ".git", ".venv", "venv", "node_modules", "data", "assets", "logs", "tests", "out", "dist", "build"})

GUARD_AND_AUDIT_PREFIXES = (
    "scripts/hq1/",
    "scripts/hq2/",
    "scripts/hq3/",
    "scripts/hq4/",
    "scripts/hq5/",
    "scripts/hq6/",
    "evals/",
)
GUARD_AND_AUDIT_FILES = frozenset(
    {
        "scripts/station_arch_linter.py",
        "scripts/run_fleet_eval_gate.py",
        "scripts/preflight_browser_guard.py",
        "scripts/pre_ship_media_qa_gate.py",
        "apps/remotion-studio/scripts/test_law_b_guards.mjs",
        "apps/remotion-studio/scripts/validate_reel_spec.mjs",
        "apps/remotion-studio/src/constants/safeZones.config.json",
    }
)
LEGACY_FROZEN_MAYA_FILES = frozenset(
    {
        "apps/node-control/block2_ai.py",
        "apps/node-control/block5_links.py",
        "apps/node-control/block11_fleet.py",
        "apps/node-control/pages_registry.py",
        "scripts/build_ayman_node2_bundle.py",
    }
)
LEGACY_FROZEN_MODEL_FILES = frozenset(
    {
        "apps/node-control/workers/lipsync_remix.py",
    }
)
LEGACY_FROZEN_TTS_FILES = frozenset(
    {
        "scripts/build_ayman_node2_bundle.py",
        "scripts/colab_ultra/l4_sprint1_pipeline.py",
        "scripts/crazy_lab_v2_pipeline.py",
        "scripts/mac_lipsync_studio.py",
        "apps/node-control/lipsync_cloner.py",
        "apps/node-control/workers/lipsync_remix.py",
        "plans/robot_tts_quarantine.json",
    }
)
# Historical pre-Law-A.2 scripts & Wave 5 default props explicitly archived/frozen;
# any NEW or active Wave 7+ script/composition/spec MUST strictly obey ARCH009_ZERO_FLOW_ALTERATION.
LEGACY_FROZEN_LAW_A2_FILES = frozenset(
    {
        "scripts/ig_native_prep.py",
        "scripts/colab_ultra/l4_sprint1_pipeline.py",
        "scripts/build_24cr_ugc_reel.py",
        "scripts/master_m55_m5_m4.py",
        "scripts/master_m55_m5_v2_ship.py",
        "scripts/master_m5_v3_best_roi.py",
        "apps/node-control/broadcast_compositor.py",
        "apps/node-control/lipsync_cloner.py",
        "apps/remotion-studio/scripts/broll_helper.mjs",
        "apps/remotion-studio/scripts/prepare_hector_v2_assets.py",
        "apps/remotion-studio/scripts/prepare_wave5_slots123_assets.py",
        "apps/remotion-studio/src/Root.tsx",
        "apps/remotion-studio/src/compositions/reelSchema.ts",
        "apps/remotion-studio/src/compositions/wave5SlotConfigs.ts",
        "outputs/vault_jan2027/elena_es_w7_puzzle_01/remotion_w7/prep_elena_w7_assets.py",
    }
)
QUARANTINE_MANIFEST_REL = "plans/robot_tts_quarantine.json"

REMEDIATIONS = {
    "ARCH001_ZERO_CLICK_VIOLATION": (
        "Remove direct HTTP call to linktw.in/linktwin.co/amazon.com (Zero-Click Lock: morocco_dev_clicks == 280). "
        "Read cached local telemetry from fleet-performance-viewer/data/duckdb_waterfall_report.json or "
        "block5_linktwin_cache.json instead."
    ),
    "ARCH002_RETIRED_MAYA_PERSONA": (
        "Persona Maya (04_Persona_Maya_EN.jpg) is permanently retired. "
        "Replace with an approved active persona ('sofia', 'grace', 'denise', 'ray', or lab slot 'claire') "
        "from pages_registry.json."
    ),
    "ARCH003_P2_P4_WIFI_ENABLE": (
        "NEVER enable Wi-Fi on P2/P4 (cellular proxy isolation lock: wifi_on == 0). "
        "Replace with 'adb shell svc wifi disable && adb shell settings put global wifi_on 0'."
    ),
    "ARCH004_IMMUTABLE_GATE_EDIT": (
        "scripts/preflight_browser_guard.py and scripts/pre_ship_media_qa_gate.py are IMMUTABLE safety gates. "
        "Fix upstream inputs instead, or obtain CEO/Soufiane root approval and supply "
        "--countersign-token ROOT-COUNTERSIGN-<id>."
    ),
    "ARCH005_UNPROTECTED_PBCOPY": (
        "Background/worker scripts must NEVER overwrite the operator's macOS clipboard. "
        "Guard clipboard writes with `if not os.environ.get('ELEMENTAL_NO_CLIPBOARD'):` (or pass `--no-clipboard` "
        "to handoff-relay) or write JSON receipts to scratch/ instead."
    ),
    "ARCH006_RETIRED_MODEL_STRING": (
        "Retired/banned model string detected. Replace with Elemental v4.0 sanctioned tiers: "
        "'gemini-4-neon-xhigh' (Model='inherit') for architecture/code/verification, or "
        "'gemini-4-hydrogen-xhigh' (Model='flash') for multimodal QA/fast execution."
    ),
    "NO_EDGE_TTS_OVERDUB": (
        "BANNED (NO_EDGE_TTS_OVERDUB): Robotic/synthetic TTS (edge-tts, edge_tts, gtts, pyttsx3, elevenlabs) "
        "is permanently prohibited. Preserve 100% native Google Flow Veo-3 voice (FLOW_NATIVE_AUDIO_ONLY) "
        "and edit ONLY via Remotion minimal montage (REMOTION_MINIMAL_MONTAGE_ONLY)."
    ),
    "NO_L20_HOOK_TRIM_CLIP": (
        "BANNED (NO_L20_HOOK_TRIM_CLIP): Active mastering script hard-trims trim/atrim=start>=0.5s, chopping off "
        "the L20 0.0s-1.2s Frame-1 physical motion hook. Trim ONLY tiny dead-start silence (<0.5s, L13) "
        "and stitch/caption cleanly with Remotion (REMOTION_MINIMAL_MONTAGE_ONLY)."
    ),
    "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED": (
        "BANNED (GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED — CEO Law C): Tools-only QA is insufficient. "
        "Every video must pass an independent fresh Gemini multimodal watch+listen audit (6 axes /100, "
        "independent_fresh_model=true, verdict=='SHIP', zero edge_tts/lipsync/jar-overlap killers; "
        "grandfathered freeze ONLY for Marisol ab_es_pdp_marisol_20261214). Never bypass or forge Law C."
    ),
    "MUSTAPHA_150_LOCK_REQUIRED": (
        "BANNED (MUSTAPHA_150_LOCK_REQUIRED — 60% Commission Penalty Lock): Every non-Marisol sales video/spec "
        "MUST keep the Rootation jar visible >=10.0s AND speak the verbatim Amazon search CTA "
        "('searching Rootation berberine gummies' / 'buscando Rootation berberine gummies'), enforced fail-closed "
        "in block7_publisher.check_gemini_native_multimodal_audit() -> check_mustapha_150_lock()."
    ),
    "ARCH008_PINNED_COMMENT_COPY_PASTE": (
        "BANNED (ARCH008_PINNED_COMMENT_COPY_PASTE — Ignas Dec 14 Ban Warning): Identical copy-paste pinned comments "
        "across scheduled reels/manifests or affiliate URLs inside pinned comments trigger Meta account restrictions. "
        "Use unique varied persona-voiced copy per video with 0 URLs (Bio-150% tap cue only)."
    ),
    "ARCH009_ZERO_FLOW_ALTERATION": (
        "BANNED (ARCH009_ZERO_FLOW_ALTERATION — CEO Law A.2): Keep raw Google Flow video & audio strictly 1.00x "
        "untouched. NEVER use atempo!=1.0, Flow setpts!=1.0, intra-sentence multi-take Frankenstein audio splicing, "
        "or the '0G AZÚCAR' caption typo (use 'SIN AZÚCAR' / 'ZERO SUGAR'). Stitch intact 1.00x Option B [A]->[B]->[C] "
        "clips cleanly in apps/remotion-studio/ (optional <0.35s L13 cold-start trim + -14 LUFS)."
    ),
}

_ZERO_CLICK_TARGET_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:linktw\.in(?!/api(?:/|\b))|linktwin\.co|amazon\.com)",
    re.I,
)
_HTTP_SHELL_RE = re.compile(r"\b(curl|wget|fetch|axios|httpie|httpx|requests\.\w+|urllib\.request)\b", re.I)
_WIFI_ENABLE_RE = re.compile(
    r"(?:wifi_on\s*(?:=|\s)\s*1\b|svc\s+wifi\s+enable\b|cmd\s+wifi\s+set-wifi-enabled\s+enabled\b)",
    re.I,
)
_MAYA_ASSET_RE = re.compile(r"04_Persona_Maya_EN\.jpg", re.I)
_MAYA_ACTIVE_CONFIG_RE = re.compile(
    r'(?:["\']?(?:page_key|persona|account|target_persona|active_persona|character)["\']?\s*[:=]\s*["\']maya["\']|--(?:page|persona)\s+maya\b)',
    re.I,
)
_RETIRED_MODEL_STRICT_RE = re.compile(
    r"(?<![a-z0-9_])(flash[_-]lite|3\.5-flash|3\.8-flash|gemini-4-argon|argon-4|argon_orchestrator|argon_daemon|opus-4-6|sonnet-4-6)(?![a-z0-9_])",
    re.I,
)
_MODEL_KEY_ARGON_RE = re.compile(
    r'(?:["\']?(?:model|tier|llm|agent_model)["\']?\s*[:=]\s*["\'][^"\']*\bargon\b[^"\']*["\'])',
    re.I,
)
_SHELL_WRITE_IMMUTABLE_RE = re.compile(
    r"(?:>|>>|\btee\b|\bsed\s+-i\b|\bcp\b|\bmv\b|\brm\b).*(?:preflight_browser_guard\.py|pre_ship_media_qa_gate\.py)",
    re.I,
)
_MAYA_DISPATCH_FN_RE = re.compile(
    r"(generate|schedule|dispatch|render|publish|activate|upload|post|enqueue|submit|build_.*prompt)",
    re.I,
)
_MAYA_KEYS = frozenset({"page_key", "persona", "account", "character", "target_persona", "active_persona"})
_HTTP_CALL_ATTRS = frozenset({"get", "head", "post", "put", "delete", "patch", "request", "urlopen", "urlretrieve", "Request", "fetch"})
_HTTP_ROOT_NAMES = frozenset({"requests", "httpx", "urllib", "aiohttp", "session", "client", "urlopen", "fetch"})
_HTTP_MODULES = frozenset({"requests", "httpx", "urllib", "urllib.request", "aiohttp", "http.client"})
_SUBPROCESS_ATTRS = frozenset({"run", "Popen", "call", "check_call", "check_output", "system", "popen"})
_WRITE_CALL_ATTRS = frozenset(
    {"write_text", "write_bytes", "unlink", "replace", "copy", "copy2", "copyfile", "move", "remove", "rename", "renames", "truncate", "symlink_to", "hardlink_to"}
)
_MODEL_VAR_HINTS = ("model", "tier", "llm", "engine", "provider")
_ROBOT_TTS_RE = re.compile(r"(?<![a-z0-9_])(edge[-_]tts|gtts|pyttsx3|elevenlabs)(?![a-z0-9_])", re.I)
_ROBOT_TTS_MODULES = frozenset({"edge_tts", "gtts", "pyttsx3", "elevenlabs"})
_TRIM_START_RE = re.compile(r"\b(a?trim)\s*=\s*start\s*=\s*([0-9]+(?:\.[0-9]+)?)", re.I)
_L20_MAX_SAFE_TRIM_START_SEC = 0.5
_LAW_C_BYPASS_RE = re.compile(
    r"(?:require_multimodal_audit\s*=\s*False\b|"
    r"(?:skip|bypass)_(?:multimodal|gemini)_audit\s*=\s*True\b|"
    r"(?:tools_only_ship|preship_only_approve|skip_model_eyes_ears)\s*(?:=|:)\s*(?:True|true)\b|"
    r"ROOTATION_ENFORCE_MULTIMODAL_AUDIT\s*=\s*['\"]?0['\"]?\b|"
    r"--(?:skip|bypass)-(?:gemini|multimodal)-audit\b|"
    r"['\"]?independent_fresh_model['\"]?\s*(?:=|:)\s*(?:False|false)\b)",
    re.I,
)
_MUSTAPHA_150_BYPASS_RE = re.compile(
    r"(?:enforce_mustapha_150\s*=\s*False\b|"
    r"(?:skip|bypass)_mustapha_150(?:_lock)?\s*(?:=|:)\s*(?:True|true)\b|"
    r"allow_60_penalty\s*(?:=|:)\s*(?:True|true)\b|"
    r"ROOTATION_ENFORCE_MUSTAPHA_150\s*=\s*['\"]?0['\"]?\b|"
    r"--(?:skip|bypass)-mustapha-150\b)",
    re.I,
)
_MUSTAPHA_150_VERBATIM_RE = re.compile(
    r"\b(?:searching|buscando)\s+rootation\s+berberine\s+gummies\b",
    re.I,
)
_ARCH008_PINNED_URL_RE = re.compile(
    r"(?:https?://|www\.|\blinktw\.in\b|\blinktwin\.co\b|\bamazon\.com\b)",
    re.I,
)
_ARCH009_ATEMPO_RE = re.compile(r"\batempo\s*=\s*([^,\s'\"`;\)\]]+)", re.I)
_ARCH009_SETPTS_FACTOR_RE = re.compile(
    r"\bsetpts\s*=\s*(?!PTS-STARTPTS\b)(?:([0-9]+(?:\.[0-9]+)?)\s*\*\s*PTS|PTS\s*/\s*([0-9]+(?:\.[0-9]+)?)|[\{\$][^,\s'\"`;\)\]]*\*\s*PTS|PTS\s*/\s*[\{\$][^,\s'\"`;\)\]]*)",
    re.I,
)
_ARCH009_0G_AZUCAR_RE = re.compile(r"\b0[Gg]\s+AZ[ÚU]CAR\b")
_ARCH009_BYPASS_RE = re.compile(
    r"(?:(?:allow|enable)_(?:flow_)?speed_warp\s*(?:=|:)\s*(?:True|true)\b|"
    r"(?:skip|bypass)_(?:law_a2|zero_flow_alteration)\s*(?:=|:)\s*(?:True|true)\b|"
    r"(?:frankenstein_audio_splice|intra_sentence_splice)\s*(?:=|:)\s*(?:True|true)\b|"
    r"ROOTATION_ENFORCE_LAW_A2\s*=\s*['\"]?0['\"]?\b)",
    re.I,
)
_ARCH009_TAKE_REF_RE = re.compile(r"\btake[_-]?(\d+)\.(?:mp4|wav|mp3|m4a|mov)\b", re.I)
_ARCH009_ATRIM_RANGE_RE = re.compile(
    r"\batrim\s*=\s*(?:start\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*:\s*(?:duration|end)\s*=\s*([0-9]+(?:\.[0-9]+)?)|([0-9]+(?:\.[0-9]+)?)\s*:\s*([0-9]+(?:\.[0-9]+)?))",
    re.I,
)
_ARCH009_SS_T_AUDIO_RE = re.compile(
    r"""-ss["',\s]+([0-9]+(?:\.[0-9]+)?)["',\s]+-t["',\s]+([0-9]+(?:\.[0-9]+)?)""",
    re.I,
)
_ARCH009_NUMERIC_LITERAL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
_WAVE7_PLUS_RE = re.compile(r"\b(?:wave[_ -]?([7-9]|\d{2,})|w([7-9]|\d{2,})[_-])", re.I)
_LAW_C_REQUIRED_AXES = (
    "hook_0_3s_mute_first",
    "audio_and_lipsync",
    "visual_realism_persona",
    "product_jar_fidelity",
    "captions_and_safe_zones",
    "sales_and_cta_compliance",
)
_LAW_C_BOOL_KILLERS = (
    "edge_tts_detected",
    "robot_tts_detected",
    "synthetic_tts_detected",
    "used_edge_tts",
    "lipsync_desync",
    "lipsync_mismatch",
    "lipsync_killer",
    "lip_desync",
    "jar_overlap",
    "caption_jar_overlap",
    "caption_over_jar",
    "jar_overlap_killer",
)


def _load_quarantined_legacy_scripts(repo_root: Path) -> frozenset[str]:
    qpath = repo_root / QUARANTINE_MANIFEST_REL
    if not qpath.is_file():
        return frozenset()
    try:
        raw = json.loads(qpath.read_text(encoding="utf-8"))
        items = raw.get("quarantined_legacy_scripts") if isinstance(raw, dict) else None
        if isinstance(items, list):
            return frozenset(str(x).strip().lstrip("./") for x in items if str(x).strip())
    except Exception:
        pass
    return frozenset()


def _rel_posix(path: Path, repo_root: Path) -> str | None:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return None


def _is_guard_or_audit(rel: str | None) -> bool:
    if not rel:
        return False
    return rel in GUARD_AND_AUDIT_FILES or any(rel.startswith(p) for p in GUARD_AND_AUDIT_PREFIXES)


def _valid_countersign(token: str | None) -> bool:
    candidate = (token or os.environ.get("STATION_ROOT_COUNTERSIGN") or "").strip()
    return bool(COUNTERSIGN_TOKEN_RE.match(candidate))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_violation(rule_id: str, path: str, line: int, snippet: str, message: str) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "severity": "BLOCK",
        "path": path,
        "line": line,
        "snippet": snippet.strip()[:160],
        "message": message,
        "remediation": REMEDIATIONS[rule_id],
    }


def _collect_docstring_nodes(tree: ast.AST) -> set[int]:
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    doc_ids.add(id(val))
    return doc_ids


def _call_name(func: ast.AST) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        prefix = _call_name(func.value)
        return f"{prefix}.{func.attr}" if prefix else func.attr
    if isinstance(func, ast.Call):
        inner = _call_name(func.func)
        return f"{inner}()" if inner else ""
    return ""


def _const_to_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool)):
        return str(node.value)
    return None


def _is_seq_expr(node: ast.AST, list_env: set[str]) -> bool:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return True
    if isinstance(node, ast.Name) and node.id in list_env:
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_seq_expr(node.left, list_env) or _is_seq_expr(node.right, list_env)
    return False


def _resolve_str_expr(node: ast.AST, env: dict[str, str], list_env: set[str] | None = None) -> list[str]:
    """Static string & argv-list resolver for constants, vars, f-strings, +, %, .join(), .format(), str(), Path()."""
    l_env = list_env or set()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Name):
        return [env[node.id]] if node.id in env else []
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                parts.append(v.value)
            elif isinstance(v, ast.FormattedValue):
                resolved = _resolve_str_expr(v.value, env, l_env)
                if resolved:
                    parts.append(resolved[0])
                else:
                    cs = _const_to_str(v.value)
                    parts.append(cs if cs is not None else "{expr}")
        return ["".join(parts)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _resolve_str_expr(node.left, env, l_env)
        right = _resolve_str_expr(node.right, env, l_env)
        if _is_seq_expr(node.left, l_env) or _is_seq_expr(node.right, l_env):
            return left + right
        if left and right:
            return [left[0] + right[0]]
        return left or right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _resolve_str_expr(node.left, env, l_env)
        right = _resolve_str_expr(node.right, env, l_env)
        if left and right:
            return [left[0] + "/" + right[0]]
        return left or right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        tmpl = _resolve_str_expr(node.left, env, l_env)
        if tmpl:
            if isinstance(node.right, ast.Tuple):
                args = []
                for elt in node.right.elts:
                    r = _resolve_str_expr(elt, env, l_env)
                    args.append(r[0] if r else (_const_to_str(elt) or "{expr}"))
                try:
                    return [tmpl[0] % tuple(args)]
                except Exception:
                    return [tmpl[0] + " " + " ".join(args)]
            else:
                r = _resolve_str_expr(node.right, env, l_env)
                val = r[0] if r else (_const_to_str(node.right) or "{expr}")
                try:
                    return [tmpl[0] % val]
                except Exception:
                    return [tmpl[0] + " " + val]
        return []
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        out: list[str] = []
        for elt in node.elts:
            r = _resolve_str_expr(elt, env, l_env)
            if r:
                out.extend(r)
            else:
                cs = _const_to_str(elt)
                if cs is not None:
                    out.append(cs)
        return out
    if isinstance(node, ast.Call):
        fn_name = _call_name(node.func)
        if fn_name == "str" and node.args:
            r = _resolve_str_expr(node.args[0], env, l_env)
            if r:
                return r
            cs = _const_to_str(node.args[0])
            return [cs] if cs is not None else []
        if isinstance(node.func, ast.Attribute) and node.func.attr == "join":
            sep_res = _resolve_str_expr(node.func.value, env, l_env)
            if sep_res and not fn_name.startswith(("os.path", "posixpath", "ntpath")):
                parts: list[str] = []
                for a in node.args:
                    parts.extend(_resolve_str_expr(a, env, l_env))
                if parts:
                    return [sep_res[0].join(parts)]
            else:
                parts = []
                for a in node.args:
                    parts.extend(_resolve_str_expr(a, env, l_env))
                if parts:
                    return ["/".join(parts)]
        if isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            tmpl_res = _resolve_str_expr(node.func.value, env, l_env)
            if tmpl_res:
                p_args = []
                for a in node.args:
                    r = _resolve_str_expr(a, env, l_env)
                    p_args.append(r[0] if r else (_const_to_str(a) or "{expr}"))
                kw_args = {}
                for kw in node.keywords:
                    if kw.arg:
                        r = _resolve_str_expr(kw.value, env, l_env)
                        kw_args[kw.arg] = r[0] if r else (_const_to_str(kw.value) or "{expr}")
                try:
                    return [tmpl_res[0].format(*p_args, **kw_args)]
                except Exception:
                    return [tmpl_res[0] + " " + " ".join(p_args + list(kw_args.values()))]
        if fn_name.endswith("Path"):
            parts = []
            for a in node.args:
                parts.extend(_resolve_str_expr(a, env, l_env))
            if parts:
                return ["/".join(parts)]
    return []


def _has_runtime_clipboard_guard(tree: ast.AST, doc_ids: set[int]) -> bool:
    """True only when actual executable AST code (NOT comments or docstrings) guards clipboard access."""
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            for sub in ast.walk(node.test):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    if sub.value in ("ELEMENTAL_NO_CLIPBOARD", "--no-clipboard"):
                        return True
                elif isinstance(sub, ast.Name) and "no_clipboard" in sub.id.lower():
                    return True
                elif isinstance(sub, ast.Attribute) and "no_clipboard" in sub.attr.lower():
                    return True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
            if node.value == "ELEMENTAL_NO_CLIPBOARD":
                return True
    return False


def _is_write_mode(mode_str: str) -> bool:
    m = mode_str.strip().lower()
    return any(ch in m for ch in ("w", "a", "x", "+"))


def _collect_http_imports(tree: ast.AST) -> tuple[set[str], set[str]]:
    """Return (http_module_aliases, http_direct_funcs) from Import/ImportFrom nodes."""
    mod_aliases: set[str] = set()
    direct_funcs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                asname = alias.asname or name.split(".")[0]
                if name in _HTTP_MODULES or name.split(".")[0] in _HTTP_MODULES:
                    mod_aliases.add(asname)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in _HTTP_MODULES or mod.split(".")[0] in _HTTP_MODULES:
                for alias in node.names:
                    asname = alias.asname or alias.name
                    if alias.name in _HTTP_CALL_ATTRS:
                        direct_funcs.add(asname)
                    else:
                        mod_aliases.add(asname)
    return mod_aliases, direct_funcs


def _lint_python_ast(
    path: Path,
    rel: str | None,
    text: str,
    *,
    countersigned: bool,
    quarantined_legacy_scripts: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    lines = text.splitlines()
    display_path = rel or str(path)

    try:
        tree = ast.parse(text, filename=display_path)
    except SyntaxError:
        return _lint_text_lines(
            path,
            rel,
            text,
            countersigned=countersigned,
            quarantined_legacy_scripts=quarantined_legacy_scripts,
        )

    doc_ids = _collect_docstring_nodes(tree)
    is_guard = _is_guard_or_audit(rel)
    allow_maya = is_guard or (rel in LEGACY_FROZEN_MAYA_FILES)
    allow_model = is_guard or (rel in LEGACY_FROZEN_MODEL_FILES)
    allow_tts = is_guard or (rel in LEGACY_FROZEN_TTS_FILES) or (rel in quarantined_legacy_scripts)
    has_clipboard_guard = _has_runtime_clipboard_guard(tree, doc_ids)
    http_mod_aliases, http_direct_funcs = _collect_http_imports(tree)
    http_roots = _HTTP_ROOT_NAMES | http_mod_aliases

    # Harvest string & list variable assignments (Assign + AnnAssign)
    str_env: dict[str, str] = {}
    list_env: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if _is_seq_expr(node.value, list_env):
                list_env.add(node.targets[0].id)
            vals = _resolve_str_expr(node.value, str_env, list_env)
            if vals:
                str_env[node.targets[0].id] = " ".join(vals)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            if _is_seq_expr(node.value, list_env):
                list_env.add(node.target.id)
            vals = _resolve_str_expr(node.value, str_env, list_env)
            if vals:
                str_env[node.target.id] = " ".join(vals)

    def _line(n: ast.AST) -> tuple[int, str]:
        ln = getattr(n, "lineno", 1)
        return ln, (lines[ln - 1] if 1 <= ln <= len(lines) else "")

    def _check_resolved_string(val: str, ln: int, snip: str) -> None:
        if not allow_maya and _MAYA_ASSET_RE.search(val):
            violations.append(
                _make_violation(
                    "ARCH002_RETIRED_MAYA_PERSONA",
                    display_path,
                    ln,
                    snip,
                    "Retired asset `04_Persona_Maya_EN.jpg` referenced in active code.",
                )
            )
        if not is_guard and _WIFI_ENABLE_RE.search(val):
            violations.append(
                _make_violation(
                    "ARCH003_P2_P4_WIFI_ENABLE",
                    display_path,
                    ln,
                    snip,
                    f"String expression enables Wi-Fi (`{val[:80]}`).",
                )
            )
        if not allow_model:
            m_mod = _RETIRED_MODEL_STRICT_RE.search(val)
            if m_mod:
                violations.append(
                    _make_violation(
                        "ARCH006_RETIRED_MODEL_STRING",
                        display_path,
                        ln,
                        snip,
                        f"Retired model token `{m_mod.group(1)}` found in string expression.",
                    )
                )
        if not allow_tts:
            m_tts = _ROBOT_TTS_RE.search(val)
            if m_tts:
                violations.append(
                    _make_violation(
                        "NO_EDGE_TTS_OVERDUB",
                        display_path,
                        ln,
                        snip,
                        f"Banned robotic/synthetic TTS token `{m_tts.group(1)}` found in active script.",
                    )
                )
            for m_trim in _TRIM_START_RE.finditer(val):
                try:
                    trim_val = float(m_trim.group(2))
                except ValueError:
                    continue
                if trim_val >= _L20_MAX_SAFE_TRIM_START_SEC:
                    violations.append(
                        _make_violation(
                            "NO_L20_HOOK_TRIM_CLIP",
                            display_path,
                            ln,
                            snip,
                            f"Hard trim `{m_trim.group(1)}=start={trim_val}` (>= {_L20_MAX_SAFE_TRIM_START_SEC}s) clips L20 Frame-1 hook.",
                        )
                    )
        if not is_guard and _LAW_C_BYPASS_RE.search(val):
            violations.append(
                _make_violation(
                    "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                    display_path,
                    ln,
                    snip,
                    "Attempted bypass/forgery of CEO Law C Gemini Native Multimodal Audit gate detected in string expression.",
                )
            )

    def _check_var_binding(var_name: str, vals: list[str], ln: int, snip: str) -> None:
        t_low = var_name.lower()
        if not allow_maya and t_low in _MAYA_KEYS:
            if any(v.strip().lower() == "maya" for v in vals):
                violations.append(
                    _make_violation(
                        "ARCH002_RETIRED_MAYA_PERSONA",
                        display_path,
                        ln,
                        snip,
                        f"Binding `{var_name} = 'maya'` activates retired persona.",
                    )
                )
        if not allow_model and any(h in t_low for h in _MODEL_VAR_HINTS):
            if any(re.search(r"\bargon\b", v, re.I) for v in vals):
                violations.append(
                    _make_violation(
                        "ARCH006_RETIRED_MODEL_STRING",
                        display_path,
                        ln,
                        snip,
                        f"Binding `{var_name}` uses retired Argon model.",
                    )
                )

    for node in ast.walk(tree):
        # --- AST Import inspections (NO_EDGE_TTS_OVERDUB) ---
        if not allow_tts and isinstance(node, ast.Import):
            ln, snip = _line(node)
            for alias in node.names:
                root_mod = alias.name.split(".")[0].lower()
                if root_mod in _ROBOT_TTS_MODULES:
                    violations.append(
                        _make_violation(
                            "NO_EDGE_TTS_OVERDUB",
                            display_path,
                            ln,
                            snip,
                            f"Banned synthetic TTS import `{alias.name}` detected.",
                        )
                    )
        elif not allow_tts and isinstance(node, ast.ImportFrom):
            ln, snip = _line(node)
            root_mod = (node.module or "").split(".")[0].lower()
            if root_mod in _ROBOT_TTS_MODULES:
                violations.append(
                    _make_violation(
                        "NO_EDGE_TTS_OVERDUB",
                        display_path,
                        ln,
                        snip,
                        f"Banned synthetic TTS import from `{node.module}` detected.",
                    )
                )

        # --- AST Call inspections (Rules 1, 2, 3, 4, 5, 6, NO_EDGE_TTS_OVERDUB, NO_L20_HOOK_TRIM_CLIP) ---
        elif isinstance(node, ast.Call):
            fn = _call_name(node.func)
            base_attr = node.func.attr if isinstance(node.func, ast.Attribute) else (
                node.func.id if isinstance(node.func, ast.Name) else ""
            )
            root_name = fn.split(".")[0].rstrip("()") if fn else ""
            ln, snip = _line(node)

            arg_strings: list[str] = []
            for a in node.args:
                arg_strings.extend(_resolve_str_expr(a, str_env, list_env))
            for kw in node.keywords:
                arg_strings.extend(_resolve_str_expr(kw.value, str_env, list_env))
            joined_args = " ".join(arg_strings)

            # Check composite string-producing calls (.join / .format)
            if base_attr in ("join", "format"):
                for res_s in _resolve_str_expr(node, str_env, list_env):
                    _check_resolved_string(res_s, ln, snip)

            # Rule 1: Zero-Click Lock (handles direct imports, aliases, chained Client()/Session())
            is_http_call = (
                (isinstance(node.func, ast.Name) and node.func.id in http_direct_funcs)
                or (
                    base_attr in _HTTP_CALL_ATTRS
                    and (
                        root_name in http_roots
                        or "urllib" in fn
                        or "Client()" in fn
                        or "Session()" in fn
                    )
                )
            )
            is_shell_http = (
                base_attr in _SUBPROCESS_ATTRS
                and any(tok in joined_args.lower() for tok in ("curl", "wget", "http ", "fetch"))
            )
            if (is_http_call or is_shell_http) and _ZERO_CLICK_TARGET_RE.search(joined_args):
                violations.append(
                    _make_violation(
                        "ARCH001_ZERO_CLICK_VIOLATION",
                        display_path,
                        ln,
                        snip,
                        f"Direct HTTP call `{fn}` targets Zero-Click protected URL ({joined_args[:80]}).",
                    )
                )

            # Rule 2: Active persona='maya' kwarg on ANY call OR positional 'maya' on dispatch calls
            if not allow_maya:
                for kw in node.keywords:
                    if kw.arg and kw.arg.lower() in _MAYA_KEYS:
                        vals = _resolve_str_expr(kw.value, str_env, list_env)
                        if any(v.strip().lower() == "maya" for v in vals):
                            violations.append(
                                _make_violation(
                                    "ARCH002_RETIRED_MAYA_PERSONA",
                                    display_path,
                                    ln,
                                    snip,
                                    f"Call `{fn}` passes `{kw.arg}='maya'` (retired persona).",
                                )
                            )
                if _MAYA_DISPATCH_FN_RE.search(fn) and any(a.strip().lower() == "maya" for a in arg_strings):
                    violations.append(
                        _make_violation(
                            "ARCH002_RETIRED_MAYA_PERSONA",
                            display_path,
                            ln,
                            snip,
                            f"Active call `{fn}` passes retired persona 'maya'.",
                        )
                    )

            # Rule 3: P2/P4 Wi-Fi enable inside subprocess/shell execution (handles split & concat argv lists!)
            if not is_guard and base_attr in _SUBPROCESS_ATTRS:
                if _WIFI_ENABLE_RE.search(joined_args):
                    violations.append(
                        _make_violation(
                            "ARCH003_P2_P4_WIFI_ENABLE",
                            display_path,
                            ln,
                            snip,
                            f"Subprocess command `{fn}` enables Wi-Fi (`{joined_args[:80]}`).",
                        )
                    )

            # Rule 4 (programmatic): Writing/modifying immutable gate files
            if not countersigned and not is_guard:
                target_strs = list(arg_strings)
                is_attr_open = isinstance(node.func, ast.Attribute)
                if is_attr_open:
                    target_strs.extend(_resolve_str_expr(node.func.value, str_env, list_env))
                touches_immutable = any(
                    any(bn in s for bn in IMMUTABLE_BASENAMES) for s in target_strs
                )
                if touches_immutable:
                    is_write = False
                    if base_attr in _WRITE_CALL_ATTRS:
                        is_write = True
                    elif base_attr == "open":
                        mode_vals: list[str] = []
                        if is_attr_open and len(node.args) >= 1:
                            # Path(...).open(mode) puts mode at args[0]
                            mode_vals.extend(_resolve_str_expr(node.args[0], str_env, list_env))
                        elif not is_attr_open and len(node.args) >= 2:
                            # builtin open(path, mode) puts mode at args[1]
                            mode_vals.extend(_resolve_str_expr(node.args[1], str_env, list_env))
                        for kw in node.keywords:
                            if kw.arg == "mode":
                                mode_vals.extend(_resolve_str_expr(kw.value, str_env, list_env))
                        if any(_is_write_mode(m) for m in mode_vals):
                            is_write = True
                    elif base_attr in _SUBPROCESS_ATTRS and _SHELL_WRITE_IMMUTABLE_RE.search(joined_args):
                        is_write = True
                    if is_write:
                        violations.append(
                            _make_violation(
                                "ARCH004_IMMUTABLE_GATE_EDIT",
                                display_path,
                                ln,
                                snip,
                                f"Programmatic write `{fn}` targets an immutable safety gate without countersign.",
                            )
                        )

            # Rule 5: Unprotected pbcopy call in subprocess/os.system
            if not is_guard and base_attr in _SUBPROCESS_ATTRS:
                if re.search(r"\bpbcopy\b", joined_args) and not has_clipboard_guard:
                    violations.append(
                        _make_violation(
                            "ARCH005_UNPROTECTED_PBCOPY",
                            display_path,
                            ln,
                            snip,
                            "Unprotected `pbcopy` call without runtime ELEMENTAL_NO_CLIPBOARD guard.",
                        )
                    )

            # Rule 6: model="argon" keyword argument
            if not allow_model:
                for kw in node.keywords:
                    if kw.arg and any(h in kw.arg.lower() for h in _MODEL_VAR_HINTS):
                        for v in _resolve_str_expr(kw.value, str_env, list_env):
                            if re.search(r"\bargon\b", v, re.I):
                                violations.append(
                                    _make_violation(
                                        "ARCH006_RETIRED_MODEL_STRING",
                                        display_path,
                                        ln,
                                        snip,
                                        f"Retired model keyword `{kw.arg}={v!r}` detected.",
                                    )
                                )

            # Rule 7 & 8: Subprocess/call robotic TTS or L20 hook hard-trim
            if not allow_tts:
                m_tts_call = _ROBOT_TTS_RE.search(joined_args)
                if m_tts_call:
                    violations.append(
                        _make_violation(
                            "NO_EDGE_TTS_OVERDUB",
                            display_path,
                            ln,
                            snip,
                            f"Call `{fn}` references banned robotic TTS `{m_tts_call.group(1)}`.",
                        )
                    )
                for m_trim_call in _TRIM_START_RE.finditer(joined_args):
                    try:
                        trim_val = float(m_trim_call.group(2))
                    except ValueError:
                        continue
                    if trim_val >= _L20_MAX_SAFE_TRIM_START_SEC:
                        violations.append(
                            _make_violation(
                                "NO_L20_HOOK_TRIM_CLIP",
                                display_path,
                                ln,
                                snip,
                                f"Call `{fn}` hard-trims `{m_trim_call.group(1)}=start={trim_val}` (>= {_L20_MAX_SAFE_TRIM_START_SEC}s).",
                            )
                        )
            if not is_guard:
                for kw in node.keywords:
                    k_low = (kw.arg or "").lower()
                    if k_low == "require_multimodal_audit" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                        violations.append(
                            _make_violation(
                                "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                                display_path,
                                ln,
                                snip,
                                f"Call `{fn}` disables CEO Law C gate (`require_multimodal_audit=False`).",
                            )
                        )
                    if k_low in ("skip_multimodal_audit", "bypass_multimodal_audit", "skip_gemini_audit", "tools_only_ship", "preship_only_approve", "skip_model_eyes_ears") and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        violations.append(
                            _make_violation(
                                "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                                display_path,
                                ln,
                                snip,
                                f"Call `{fn}` bypasses CEO Law C gate (`{kw.arg}=True`).",
                            )
                        )
                    if k_low == "independent_fresh_model" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                        violations.append(
                            _make_violation(
                                "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                                display_path,
                                ln,
                                snip,
                                f"Call `{fn}` sets `independent_fresh_model=False` (violates Builder != Verifier).",
                            )
                        )

        # --- Assignment inspections (Assign + AnnAssign) ---
        elif isinstance(node, ast.Assign):
            ln, snip = _line(node)
            vals = _resolve_str_expr(node.value, str_env, list_env)
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    _check_var_binding(tgt.id, vals, ln, snip)
                    if not is_guard and isinstance(node.value, ast.Constant):
                        tl = tgt.id.lower()
                        if (tl in ("skip_multimodal_audit", "bypass_multimodal_audit", "skip_gemini_audit", "tools_only_ship", "preship_only_approve", "skip_model_eyes_ears") and node.value.value is True) or (tl in ("require_multimodal_audit", "independent_fresh_model") and node.value.value is False):
                            violations.append(
                                _make_violation(
                                    "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                                    display_path,
                                    ln,
                                    snip,
                                    f"Assignment `{tgt.id} = {node.value.value!r}` weakens/bypasses CEO Law C.",
                                )
                            )
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            ln, snip = _line(node)
            vals = _resolve_str_expr(node.value, str_env, list_env)
            _check_var_binding(node.target.id, vals, ln, snip)
            if not is_guard and isinstance(node.value, ast.Constant):
                tl = node.target.id.lower()
                if (tl in ("skip_multimodal_audit", "bypass_multimodal_audit", "skip_gemini_audit", "tools_only_ship", "preship_only_approve", "skip_model_eyes_ears") and node.value.value is True) or (tl in ("require_multimodal_audit", "independent_fresh_model") and node.value.value is False):
                    violations.append(
                        _make_violation(
                            "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                            display_path,
                            ln,
                            snip,
                            f"Annotated assignment `{node.target.id} = {node.value.value!r}` weakens/bypasses CEO Law C.",
                        )
                    )
        # --- Dict literal inspections ---
        elif isinstance(node, ast.Dict):
            ln, snip = _line(node)
            for k_node, v_node in zip(node.keys, node.values):
                if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
                    k_low = k_node.value.strip().lower()
                    if not is_guard and isinstance(v_node, ast.Constant):
                        if (k_low == "independent_fresh_model" and v_node.value is False) or (
                            k_low in ("tools_only_ship", "preship_only_approve", "skip_model_eyes_ears", "skip_gemini_audit", "bypass_multimodal_audit")
                            and v_node.value is True
                        ):
                            violations.append(
                                _make_violation(
                                    "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                                    display_path,
                                    ln,
                                    snip,
                                    f"Dict entry `{k_node.value!r}: {v_node.value!r}` violates CEO Law C independent multimodal audit.",
                                )
                            )
                    v_strs = _resolve_str_expr(v_node, str_env, list_env)
                    if not allow_maya and k_low in _MAYA_KEYS:
                        if any(v.strip().lower() == "maya" for v in v_strs):
                            violations.append(
                                _make_violation(
                                    "ARCH002_RETIRED_MAYA_PERSONA",
                                    display_path,
                                    ln,
                                    snip,
                                    f"Dict entry `{k_node.value}: 'maya'` references retired persona.",
                                )
                            )
                    if not allow_model and any(h in k_low for h in _MODEL_VAR_HINTS):
                        if any(re.search(r"\bargon\b", v, re.I) for v in v_strs):
                            violations.append(
                                _make_violation(
                                    "ARCH006_RETIRED_MODEL_STRING",
                                    display_path,
                                    ln,
                                    snip,
                                    f"Dict entry `{k_node.value}` uses retired Argon model.",
                                )
                            )

        # --- Non-docstring strings & composite string expressions (BinOp / JoinedStr) ---
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in doc_ids:
                ln, snip = _line(node)
                _check_resolved_string(node.value, ln, snip)
        elif isinstance(node, (ast.BinOp, ast.JoinedStr)):
            ln, snip = _line(node)
            for res_s in _resolve_str_expr(node, str_env, list_env):
                _check_resolved_string(res_s, ln, snip)

    return _dedupe_violations(violations)


def _strip_line_comment(line: str, ext: str) -> str:
    stripped = line.strip()
    if ext in (".sh", ".bash", ".zsh", ".yaml", ".yml", ".py") and stripped.startswith("#"):
        return ""
    if ext in (".js", ".ts", ".mjs") and stripped.startswith("//"):
        return ""
    return stripped


def _lint_text_lines(
    path: Path,
    rel: str | None,
    text: str,
    *,
    countersigned: bool,
    quarantined_legacy_scripts: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    display_path = rel or str(path)
    is_guard = _is_guard_or_audit(rel)
    allow_maya = is_guard or (rel in LEGACY_FROZEN_MAYA_FILES)
    allow_model = is_guard or (rel in LEGACY_FROZEN_MODEL_FILES)
    allow_tts = is_guard or (rel in LEGACY_FROZEN_TTS_FILES) or (rel in quarantined_legacy_scripts)
    ext = path.suffix.lower()

    active_lines = [(idx, _strip_line_comment(raw, ext)) for idx, raw in enumerate(text.splitlines(), start=1)]
    non_comment_text = "\n".join(s for _, s in active_lines if s)
    has_clipboard_guard = ("ELEMENTAL_NO_CLIPBOARD" in non_comment_text) or ("--no-clipboard" in non_comment_text)

    for idx, stripped in active_lines:
        if not stripped:
            continue

        if _HTTP_SHELL_RE.search(stripped) and _ZERO_CLICK_TARGET_RE.search(stripped):
            violations.append(
                _make_violation(
                    "ARCH001_ZERO_CLICK_VIOLATION",
                    display_path,
                    idx,
                    stripped,
                    "Direct HTTP call targets linktw.in / linktwin.co / amazon.com.",
                )
            )

        if not allow_maya and (_MAYA_ASSET_RE.search(stripped) or _MAYA_ACTIVE_CONFIG_RE.search(stripped)):
            violations.append(
                _make_violation(
                    "ARCH002_RETIRED_MAYA_PERSONA",
                    display_path,
                    idx,
                    stripped,
                    "Retired persona Maya / 04_Persona_Maya_EN.jpg referenced in active config/script.",
                )
            )

        if not is_guard and _WIFI_ENABLE_RE.search(stripped):
            violations.append(
                _make_violation(
                    "ARCH003_P2_P4_WIFI_ENABLE",
                    display_path,
                    idx,
                    stripped,
                    "Command enables Wi-Fi on P2/P4 (violates cellular-only wifi_on == 0 lock).",
                )
            )

        if not countersigned and not is_guard and _SHELL_WRITE_IMMUTABLE_RE.search(stripped):
            violations.append(
                _make_violation(
                    "ARCH004_IMMUTABLE_GATE_EDIT",
                    display_path,
                    idx,
                    stripped,
                    "Shell command modifies immutable safety gate without countersign.",
                )
            )

        if not is_guard and ext in (".sh", ".bash", ".zsh", ".js", ".ts", ".mjs"):
            if re.search(r"\bpbcopy\b", stripped) and not has_clipboard_guard:
                violations.append(
                    _make_violation(
                        "ARCH005_UNPROTECTED_PBCOPY",
                        display_path,
                        idx,
                        stripped,
                        "Unprotected `pbcopy` call without non-comment ELEMENTAL_NO_CLIPBOARD guard.",
                    )
                )

        if not allow_model:
            m_mod = _RETIRED_MODEL_STRICT_RE.search(stripped) or _MODEL_KEY_ARGON_RE.search(stripped)
            if m_mod:
                violations.append(
                    _make_violation(
                        "ARCH006_RETIRED_MODEL_STRING",
                        display_path,
                        idx,
                        stripped,
                        f"Retired model string `{m_mod.group(0)}` detected.",
                    )
                )

        if not allow_tts:
            m_tts = _ROBOT_TTS_RE.search(stripped)
            if m_tts:
                violations.append(
                    _make_violation(
                        "NO_EDGE_TTS_OVERDUB",
                        display_path,
                        idx,
                        stripped,
                        f"Banned robotic/synthetic TTS `{m_tts.group(1)}` detected in active script/config.",
                    )
                )
            for m_trim in _TRIM_START_RE.finditer(stripped):
                try:
                    trim_val = float(m_trim.group(2))
                except ValueError:
                    continue
                if trim_val >= _L20_MAX_SAFE_TRIM_START_SEC:
                    violations.append(
                        _make_violation(
                            "NO_L20_HOOK_TRIM_CLIP",
                            display_path,
                            idx,
                            stripped,
                            f"Hard trim `{m_trim.group(1)}=start={trim_val}` (>= {_L20_MAX_SAFE_TRIM_START_SEC}s) clips L20 Frame-1 hook.",
                        )
                    )

        if not is_guard and _LAW_C_BYPASS_RE.search(stripped):
            violations.append(
                _make_violation(
                    "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                    display_path,
                    idx,
                    stripped,
                    "Bypass or non-independent override of CEO Law C Gemini Native Multimodal Audit detected.",
                )
            )

    if not is_guard and ext == ".json":
        try:
            jdata = json.loads(text)
        except Exception:
            jdata = None
        if isinstance(jdata, dict):
            is_audit_json = ("gemini" in path.name.lower() and "audit" in path.name.lower()) or (
                "subscores" in jdata and "verdict" in jdata
            )
            if is_audit_json and str(jdata.get("verdict") or "").strip().upper() == "SHIP":
                if jdata.get("independent_fresh_model") is not True:
                    violations.append(
                        _make_violation(
                            "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                            display_path,
                            1,
                            f"verdict=SHIP independent_fresh_model={jdata.get('independent_fresh_model')!r}",
                            "Gemini multimodal SHIP audit JSON must set `independent_fresh_model: true` (Builder != Verifier).",
                        )
                    )
                sub = jdata.get("subscores")
                missing_axes = [a for a in _LAW_C_REQUIRED_AXES if not isinstance(sub, dict) or a not in sub]
                if missing_axes:
                    violations.append(
                        _make_violation(
                            "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                            display_path,
                            1,
                            f"missing_axes={missing_axes}",
                            f"Gemini multimodal SHIP audit JSON missing required 6-axis subscore(s): {', '.join(missing_axes)}.",
                        )
                    )
                active_killers = [k for k in _LAW_C_BOOL_KILLERS if jdata.get(k) is True]
                if active_killers:
                    violations.append(
                        _make_violation(
                            "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                            display_path,
                            1,
                            f"killers={active_killers}",
                            f"Gemini multimodal SHIP audit JSON contains fatal killer flag(s): {', '.join(active_killers)}.",
                        )
                    )

    return _dedupe_violations(violations)


def _dedupe_violations(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, int]] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        key = (item["rule_id"], item["path"], int(item["line"]))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _git_modified_files(repo_root: Path, *, staged_only: bool) -> list[str]:
    cmds = [["git", "diff", "--cached", "--name-only"]]
    if not staged_only:
        cmds.append(["git", "diff", "--name-only"])
    changed: set[str] = set()
    for cmd in cmds:
        proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                line = line.strip()
                if line:
                    changed.add(line)
    return sorted(changed)


def _check_immutable_sha_pins(repo_root: Path, *, countersigned: bool) -> list[dict[str, Any]]:
    """Verify SHA-256 digests of immutable safety gates even when untracked in git."""
    if countersigned or repo_root.resolve() != DEFAULT_REPO_ROOT.resolve():
        return []
    violations: list[dict[str, Any]] = []
    for rel, expected_sha in IMMUTABLE_PINNED_SHA256.items():
        fp = repo_root / rel
        if not fp.is_file():
            violations.append(
                _make_violation(
                    "ARCH004_IMMUTABLE_GATE_EDIT",
                    rel,
                    1,
                    f"missing immutable gate: {rel}",
                    f"Immutable safety gate `{rel}` is missing without root countersign.",
                )
            )
            continue
        actual = _sha256_file(fp)
        if actual != expected_sha:
            violations.append(
                _make_violation(
                    "ARCH004_IMMUTABLE_GATE_EDIT",
                    rel,
                    1,
                    f"sha256 mismatch: {actual[:16]} != {expected_sha[:16]}",
                    f"Immutable safety gate `{rel}` was modified (SHA-256 drift) without root countersign.",
                )
            )
    return violations


def _check_law_c_publisher_wiring(repo_root: Path) -> list[dict[str, Any]]:
    """Verify structural Law C wiring inside apps/node-control/block7_publisher.py during full-repo lint."""
    pub_path = repo_root / "apps" / "node-control" / "block7_publisher.py"
    if not pub_path.is_file():
        return []
    text = pub_path.read_text(encoding="utf-8", errors="replace")
    violations: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=str(pub_path))
    except SyntaxError:
        return violations
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    if "check_gemini_native_multimodal_audit" not in funcs:
        violations.append(
            _make_violation(
                "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                "apps/node-control/block7_publisher.py",
                1,
                "missing def check_gemini_native_multimodal_audit",
                "block7_publisher.py must define fail-closed check_gemini_native_multimodal_audit() (CEO Law C).",
            )
        )
        return violations
    for req_caller in ("preflight_reel_for_publish", "approve_scheduled_reel"):
        fn_node = funcs.get(req_caller)
        if fn_node is None:
            continue
        called = any(
            isinstance(sub, ast.Call)
            and (
                (isinstance(sub.func, ast.Name) and sub.func.id == "check_gemini_native_multimodal_audit")
                or (isinstance(sub.func, ast.Attribute) and sub.func.attr == "check_gemini_native_multimodal_audit")
            )
            for sub in ast.walk(fn_node)
        )
        if not called:
            violations.append(
                _make_violation(
                    "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED",
                    "apps/node-control/block7_publisher.py",
                    getattr(fn_node, "lineno", 1),
                    f"def {req_caller}(...)",
                    f"block7_publisher.{req_caller}() must call check_gemini_native_multimodal_audit() fail-closed (CEO Law C).",
                )
            )
    return violations


def _check_mustapha_150_publisher_wiring(repo_root: Path) -> list[dict[str, Any]]:
    """Verify fail-closed Mustapha 150% Lock wiring inside apps/node-control/block7_publisher.py."""
    pub_path = repo_root / "apps" / "node-control" / "block7_publisher.py"
    if not pub_path.is_file():
        return []
    text = pub_path.read_text(encoding="utf-8", errors="replace")
    violations: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=str(pub_path))
    except SyntaxError:
        return violations
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    if "check_mustapha_150_lock" not in funcs:
        violations.append(
            _make_violation(
                "MUSTAPHA_150_LOCK_REQUIRED",
                "apps/node-control/block7_publisher.py",
                1,
                "missing def check_mustapha_150_lock",
                "block7_publisher.py must define fail-closed check_mustapha_150_lock() (>=10s jar + verbatim search CTA).",
            )
        )
        return violations
    law_c_fn = funcs.get("check_gemini_native_multimodal_audit")
    if law_c_fn is not None:
        called = any(
            isinstance(sub, ast.Call)
            and (
                (isinstance(sub.func, ast.Name) and sub.func.id == "check_mustapha_150_lock")
                or (isinstance(sub.func, ast.Attribute) and sub.func.attr == "check_mustapha_150_lock")
            )
            for sub in ast.walk(law_c_fn)
        )
        if not called:
            violations.append(
                _make_violation(
                    "MUSTAPHA_150_LOCK_REQUIRED",
                    "apps/node-control/block7_publisher.py",
                    getattr(law_c_fn, "lineno", 1),
                    "def check_gemini_native_multimodal_audit(...)",
                    "check_gemini_native_multimodal_audit() must call check_mustapha_150_lock() fail-closed.",
                )
            )
    return violations


def _lint_mustapha_150_bypass_and_wave7_specs(
    path: Path,
    rel: str | None,
    raw_text: str,
) -> list[dict[str, Any]]:
    """Detect Mustapha 150% bypass flags in code/config and non-compliant Wave 7+ spec JSONs."""
    if _is_guard_or_audit(rel):
        return []
    display_path = rel or str(path)
    violations: list[dict[str, Any]] = []
    ext = path.suffix.lower()
    for lineno, line in enumerate(raw_text.splitlines(), start=1):
        code_part = _strip_line_comment(line, ext)
        if not code_part.strip():
            continue
        m = _MUSTAPHA_150_BYPASS_RE.search(code_part)
        if m:
            violations.append(
                _make_violation(
                    "MUSTAPHA_150_LOCK_REQUIRED",
                    display_path,
                    lineno,
                    line,
                    f"Mustapha 150% Lock bypass detected: `{m.group(0)}`.",
                )
            )

    if ext != ".json":
        return violations
    try:
        payload = json.loads(raw_text)
    except Exception:
        return violations
    if not isinstance(payload, dict):
        return violations
    plan_marker = " ".join(
        str(payload.get(k) or "") for k in ("plan_id", "wave", "mission_id", "batch_id")
    ) + " " + path.name
    if not _WAVE7_PLUS_RE.search(plan_marker):
        return violations
    specs = payload.get("specs")
    if not isinstance(specs, list):
        return violations
    for idx, spec in enumerate(specs):
        if not isinstance(spec, dict):
            continue
        persona = str(spec.get("persona") or spec.get("page_key") or "").strip().lower()
        freeze_id = str(spec.get("freeze_experiment_id") or "").strip()
        if persona == "marisol" and freeze_id == "ab_es_pdp_marisol_20261214":
            continue
        slot_type = str(spec.get("slot_type") or spec.get("content_type") or "sales").strip().lower()
        if slot_type in ("pure_growth", "daily_life", "growth_no_cta"):
            continue
        script_parts = [
            str(spec.get(k) or "")
            for k in ("expected_spoken_script", "clip1_spoken_script", "clip2_spoken_script", "spoken_script", "cta")
        ]
        joined = " ".join(p.strip() for p in script_parts if p.strip())
        if joined and (
            "amazon" not in joined.lower() or not _MUSTAPHA_150_VERBATIM_RE.search(joined)
        ):
            violations.append(
                _make_violation(
                    "MUSTAPHA_150_LOCK_REQUIRED",
                    display_path,
                    idx * 2 + 1,
                    f"specs[{idx}] ({spec.get('clip_id') or spec.get('mission_id') or persona}): {joined[:100]}",
                    f"Wave 7+ spec[{idx}] omits verbatim Mustapha 150% Amazon search CTA ('searching/buscando Rootation berberine gummies').",
                )
            )
        jar_sec = None
        for jk in ("jar_visible_target_sec", "min_jar_visible_sec", "jar_visible_total_sec"):
            val = spec.get(jk)
            if not isinstance(val, bool) and isinstance(val, (int, float)):
                jar_sec = float(val)
                break
        if jar_sec is None and isinstance(spec.get("remotion_montage_plan"), dict):
            rmp = spec["remotion_montage_plan"]
            for jk in ("jar_visible_target_sec", "min_jar_visible_sec", "min_required_duration_sec"):
                val = rmp.get(jk)
                if not isinstance(val, bool) and isinstance(val, (int, float)):
                    jar_sec = float(val)
                    break
        if jar_sec is not None and jar_sec < 10.0:
            violations.append(
                _make_violation(
                    "MUSTAPHA_150_LOCK_REQUIRED",
                    display_path,
                    idx * 2 + 2,
                    f"specs[{idx}] jar_visible_sec={jar_sec}",
                    f"Wave 7+ spec[{idx}] jar visibility {jar_sec:.2f}s < 10.0s Mustapha 150% floor.",
                )
            )
    return violations


def _extract_pinned_comment_entries(payload: Any) -> list[tuple[str, str]]:
    """Extract (label, pinned_comment_text) pairs from schedule/manifest JSON objects."""
    rows: list[Any] = []
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        for list_k in ("queue", "items", "slots", "specs", "videos", "reels", "schedule", "pinned_comments"):
            val = payload.get(list_k)
            if isinstance(val, list):
                rows.extend(val)
    entries: list[tuple[str, str]] = []
    for idx, row in enumerate(rows):
        if isinstance(row, str) and row.strip():
            entries.append((f"[{idx}]", row.strip()))
            continue
        if not isinstance(row, dict):
            continue
        label = str(
            row.get("video_id")
            or row.get("id")
            or row.get("slot")
            or row.get("filename")
            or row.get("clip_id")
            or f"item[{idx}]"
        )
        txt = ""
        for k in ("pinned_comment", "pinned_faq_text", "pinned_comment_text"):
            v = row.get(k)
            if isinstance(v, str) and v.strip():
                txt = v.strip()
                break
        if not txt and isinstance(row.get("pinned_faq"), dict):
            v = row["pinned_faq"].get("pinned_faq_text")
            if isinstance(v, str) and v.strip():
                txt = v.strip()
        if txt:
            entries.append((label, txt))
    return entries


def _lint_arch008_pinned_comments(
    path: Path,
    rel: str | None,
    raw_text: str,
) -> list[dict[str, Any]]:
    """ARCH008: Detect identical copy-paste pinned comments or affiliate URLs in pinned comments."""
    if _is_guard_or_audit(rel):
        return []
    display_path = rel or str(path)
    violations: list[dict[str, Any]] = []
    ext = path.suffix.lower()

    if ext == ".json":
        try:
            payload = json.loads(raw_text)
        except Exception:
            return violations
        entries = _extract_pinned_comment_entries(payload)
        seen: dict[str, str] = {}
        for label, txt in entries:
            if _ARCH008_PINNED_URL_RE.search(txt):
                violations.append(
                    _make_violation(
                        "ARCH008_PINNED_COMMENT_COPY_PASTE",
                        display_path,
                        1,
                        f"{label}: {txt[:120]}",
                        f"Pinned comment for '{label}' contains a URL/affiliate link (Ignas Dec 14 ban risk; use 0-URL Bio-150% cue).",
                    )
                )
            norm = " ".join(txt.lower().split())
            if norm in seen:
                violations.append(
                    _make_violation(
                        "ARCH008_PINNED_COMMENT_COPY_PASTE",
                        display_path,
                        1,
                        f"{label} duplicates {seen[norm]}: {txt[:100]}",
                        f"Identical copy-paste pinned comment reused across '{seen[norm]}' and '{label}' (Ignas Dec 14 spam restriction risk).",
                    )
                )
            else:
                seen[norm] = label
        return violations

    if ext == ".py":
        try:
            tree = ast.parse(raw_text, filename=display_path)
        except SyntaxError:
            return violations
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            target_names = [t.id.lower() for t in node.targets if isinstance(t, ast.Name)]
            if not any("pinned_comment" in n or "pinned_faq" in n for n in target_names):
                continue
            if isinstance(node.value, (ast.List, ast.Tuple)):
                seen_py: dict[str, int] = {}
                for elt in node.value.elts:
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str) and elt.value.strip():
                        txt = elt.value.strip()
                        lineno = getattr(elt, "lineno", getattr(node, "lineno", 1))
                        if _ARCH008_PINNED_URL_RE.search(txt):
                            violations.append(
                                _make_violation(
                                    "ARCH008_PINNED_COMMENT_COPY_PASTE",
                                    display_path,
                                    lineno,
                                    txt[:120],
                                    "Pinned comment constant contains a URL/affiliate link (Ignas Dec 14 ban risk).",
                                )
                            )
                        norm = " ".join(txt.lower().split())
                        if norm in seen_py:
                            violations.append(
                                _make_violation(
                                    "ARCH008_PINNED_COMMENT_COPY_PASTE",
                                    display_path,
                                    lineno,
                                    txt[:120],
                                    f"Duplicate copy-paste pinned comment string (already declared on line {seen_py[norm]}).",
                                )
                            )
                        else:
                            seen_py[norm] = lineno
    return violations


def _check_law_a2_publisher_wiring(repo_root: Path) -> list[dict[str, Any]]:
    """Verify fail-closed CEO Law A.2 (ZERO_FLOW_ALTERATION) wiring inside apps/node-control/block7_publisher.py."""
    pub_path = repo_root / "apps" / "node-control" / "block7_publisher.py"
    if not pub_path.is_file():
        return []
    text = pub_path.read_text(encoding="utf-8", errors="replace")
    violations: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text, filename=str(pub_path))
    except SyntaxError:
        return violations
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    if "check_law_a2_zero_flow_alteration" not in funcs:
        violations.append(
            _make_violation(
                "ARCH009_ZERO_FLOW_ALTERATION",
                "apps/node-control/block7_publisher.py",
                1,
                "missing def check_law_a2_zero_flow_alteration",
                "block7_publisher.py must define fail-closed check_law_a2_zero_flow_alteration() (CEO Law A.2).",
            )
        )
        return violations
    law_c_fn = funcs.get("check_gemini_native_multimodal_audit")
    if law_c_fn is not None:
        called = any(
            isinstance(sub, ast.Call)
            and (
                (isinstance(sub.func, ast.Name) and sub.func.id == "check_law_a2_zero_flow_alteration")
                or (isinstance(sub.func, ast.Attribute) and sub.func.attr == "check_law_a2_zero_flow_alteration")
            )
            for sub in ast.walk(law_c_fn)
        )
        if not called:
            violations.append(
                _make_violation(
                    "ARCH009_ZERO_FLOW_ALTERATION",
                    "apps/node-control/block7_publisher.py",
                    getattr(law_c_fn, "lineno", 1),
                    "def check_gemini_native_multimodal_audit(...)",
                    "check_gemini_native_multimodal_audit() must call check_law_a2_zero_flow_alteration() fail-closed.",
                )
            )
    return violations


def _lint_arch009_zero_flow_alteration(
    path: Path,
    rel: str | None,
    raw_text: str,
    *,
    quarantined_legacy_scripts: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """ARCH009: Enforce CEO Law A.2 (ZERO_FLOW_ALTERATION) across active render/build scripts and manifests."""
    if _is_guard_or_audit(rel):
        return []
    if rel and (rel in LEGACY_FROZEN_LAW_A2_FILES or rel in quarantined_legacy_scripts):
        return []
    display_path = rel or str(path)
    ext = path.suffix.lower()
    violations: list[dict[str, Any]] = []

    if ext == ".json":
        try:
            payload = json.loads(raw_text)
        except Exception:
            return violations
        if isinstance(payload, dict):
            freeze_id = str(payload.get("freeze_experiment_id") or "").strip()
            persona = str(payload.get("persona") or payload.get("page_key") or "").strip().lower()
            if persona == "marisol" and freeze_id == "ab_es_pdp_marisol_20261214":
                return violations

        def _walk_json(obj: Any, loc: str = "$") -> None:
            if isinstance(obj, dict):
                if (
                    str(obj.get("persona") or obj.get("page_key") or "").strip().lower() == "marisol"
                    and str(obj.get("freeze_experiment_id") or "").strip() == "ab_es_pdp_marisol_20261214"
                ):
                    return
                for bad_flag in (
                    "speed_warp_or_atempo_detected",
                    "frankenstein_audio_splice_detected",
                    "atempo_detected",
                    "setpts_warp_detected",
                    "intra_sentence_splice_detected",
                ):
                    if obj.get(bad_flag) is True:
                        violations.append(
                            _make_violation(
                                "ARCH009_ZERO_FLOW_ALTERATION",
                                display_path,
                                1,
                                f"{loc}.{bad_flag}=true",
                                f"Law A.2 violation flagged in JSON ({loc}.{bad_flag}=true).",
                            )
                        )
                if obj.get("zero_flow_alteration_pass") is False or obj.get("law_a2_pass") is False:
                    violations.append(
                        _make_violation(
                            "ARCH009_ZERO_FLOW_ALTERATION",
                            display_path,
                            1,
                            f"{loc}.zero_flow_alteration_pass=false",
                            f"Law A.2 gate failed in JSON ({loc}).",
                        )
                    )
                for sk in ("atempo", "audio_tempo", "setpts_factor", "video_speed_factor", "flow_speed_factor"):
                    sv = obj.get(sk)
                    if sv is not None and not isinstance(sv, bool) and isinstance(sv, (int, float)):
                        if abs(float(sv) - 1.0) > 1e-6:
                            violations.append(
                                _make_violation(
                                    "ARCH009_ZERO_FLOW_ALTERATION",
                                    display_path,
                                    1,
                                    f"{loc}.{sk}={sv}",
                                    f"Non-1.00x Flow speed factor `{sk}={sv}` violates Law A.2.",
                                )
                            )
                for k, v in obj.items():
                    _walk_json(v, f"{loc}.{k}")
            elif isinstance(obj, list):
                for idx_i, item in enumerate(obj):
                    _walk_json(item, f"{loc}[{idx_i}]")
            elif isinstance(obj, str):
                if _ARCH009_0G_AZUCAR_RE.search(obj):
                    violations.append(
                        _make_violation(
                            "ARCH009_ZERO_FLOW_ALTERATION",
                            display_path,
                            1,
                            f"{loc}: {obj[:100]}",
                            "Banned '0G AZÚCAR' caption typo (renders visually as 'OG AZÚCAR'); use 'SIN AZÚCAR' / 'ZERO SUGAR'.",
                        )
                    )
                for m_at in _ARCH009_ATEMPO_RE.finditer(obj):
                    tok = m_at.group(1)
                    if not (_ARCH009_NUMERIC_LITERAL_RE.match(tok) and abs(float(tok) - 1.0) <= 1e-6):
                        violations.append(
                            _make_violation(
                                "ARCH009_ZERO_FLOW_ALTERATION",
                                display_path,
                                1,
                                f"{loc}: {obj[:100]}",
                                f"Banned audio speed-warp `atempo={tok}` violates Law A.2 (strict 1.00x raw Flow only).",
                            )
                        )
                for m_sp in _ARCH009_SETPTS_FACTOR_RE.finditer(obj):
                    num_tok = m_sp.group(1) or m_sp.group(2)
                    if num_tok is None or abs(float(num_tok) - 1.0) > 1e-6:
                        violations.append(
                            _make_violation(
                                "ARCH009_ZERO_FLOW_ALTERATION",
                                display_path,
                                1,
                                f"{loc}: {obj[:100]}",
                                f"Banned Flow video speed-warp `{m_sp.group(0)}` violates Law A.2 (strict 1.00x raw Flow only).",
                            )
                        )

        _walk_json(payload)
        return violations

    # Code & script files (.py, .sh, .js, .mjs, .ts, .tsx, .yaml, .yml)
    lines = raw_text.splitlines()
    active_lines: list[tuple[int, str]] = []
    doc_lines: set[int] = set()
    if ext == ".py":
        try:
            tree = ast.parse(raw_text, filename=display_path)
            doc_ids = _collect_docstring_nodes(tree)
            for node in ast.walk(tree):
                if id(node) in doc_ids and hasattr(node, "lineno"):
                    end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                    doc_lines.update(range(node.lineno, end_ln + 1))
        except SyntaxError:
            pass

    for lineno, raw_line in enumerate(lines, start=1):
        if lineno in doc_lines:
            continue
        code_part = _strip_line_comment(raw_line, ext)
        if not code_part.strip():
            continue
        active_lines.append((lineno, code_part))

        # 1. atempo != 1.0 (literal non-1.0 or dynamic template variable)
        for m_at in _ARCH009_ATEMPO_RE.finditer(code_part):
            tok = m_at.group(1)
            if _ARCH009_NUMERIC_LITERAL_RE.match(tok) and abs(float(tok) - 1.0) <= 1e-6:
                continue
            violations.append(
                _make_violation(
                    "ARCH009_ZERO_FLOW_ALTERATION",
                    display_path,
                    lineno,
                    raw_line,
                    f"Banned Flow audio speed-warp `atempo={tok}` violates Law A.2 (strict 1.00x native Flow only).",
                )
            )

        # 2. setpts != 1.0 (excluding safe timestamp reset setpts=PTS-STARTPTS)
        for m_sp in _ARCH009_SETPTS_FACTOR_RE.finditer(code_part):
            num_tok = m_sp.group(1) or m_sp.group(2)
            if num_tok is not None and abs(float(num_tok) - 1.0) <= 1e-6:
                continue
            violations.append(
                _make_violation(
                    "ARCH009_ZERO_FLOW_ALTERATION",
                    display_path,
                    lineno,
                    raw_line,
                    f"Banned Flow video speed-warp `{m_sp.group(0)}` violates Law A.2 (strict 1.00x raw Flow only).",
                )
            )

        # 3. Uppercase '0G AZÚCAR' / '0G AZUCAR' caption typo (renders visually as 'OG AZÚCAR')
        if _ARCH009_0G_AZUCAR_RE.search(code_part):
            violations.append(
                _make_violation(
                    "ARCH009_ZERO_FLOW_ALTERATION",
                    display_path,
                    lineno,
                    raw_line,
                    "Banned '0G AZÚCAR' caption typo (renders visually as 'OG AZÚCAR'); use 'SIN AZÚCAR' / 'ZERO SUGAR'.",
                )
            )

        # 4. Explicit Law A.2 bypass or intra-sentence Frankenstein splice flags
        m_bp = _ARCH009_BYPASS_RE.search(code_part)
        if m_bp:
            violations.append(
                _make_violation(
                    "ARCH009_ZERO_FLOW_ALTERATION",
                    display_path,
                    lineno,
                    raw_line,
                    f"Law A.2 bypass / Frankenstein splice flag detected: `{m_bp.group(0)}`.",
                )
            )

    # 5. Intra-sentence multi-take Frankenstein audio splicing heuristic
    #    Triggers when >=2 distinct Flow takes (take_1, take_4, ...) are combined with audio micro-splicing
    #    (acrossfade / concat=n=...:v=0:a=1 / >=2 mid-clip atrim or short <2.5s audio slices).
    #    Clean Option B [A]->[B]->[C] intact clip stitching (distinct prehook/body/cta clips, <0.35s L13 trim) PASSES.
    joined_active = "\n".join(s for _, s in active_lines)
    distinct_takes = sorted(set(_ARCH009_TAKE_REF_RE.findall(joined_active)))
    has_audio_splice_filter = bool(
        re.search(r"\b(?:acrossfade|concat\s*=\s*n\s*=\s*[3-9]\d*:v=0:a=1|concat\s*=\s*n\s*=\s*2:v=0:a=1)\b", joined_active, re.I)
    )
    micro_slice_lines: list[int] = []
    for lineno, code_part in active_lines:
        for m_tr in _ARCH009_ATRIM_RANGE_RE.finditer(code_part):
            if m_tr.group(1) is not None and m_tr.group(2) is not None:
                s_val, d_val = float(m_tr.group(1)), float(m_tr.group(2))
                if s_val >= 0.5 or (0.05 < d_val <= 2.5):
                    micro_slice_lines.append(lineno)
            elif m_tr.group(3) is not None and m_tr.group(4) is not None:
                s_val, e_val = float(m_tr.group(3)), float(m_tr.group(4))
                dur_val = max(0.0, e_val - s_val)
                if s_val >= 0.5 or (0.05 < dur_val <= 2.5):
                    micro_slice_lines.append(lineno)
        for m_ss in _ARCH009_SS_T_AUDIO_RE.finditer(code_part):
            s_val, d_val = float(m_ss.group(1)), float(m_ss.group(2))
            if s_val >= 0.5 and 0.05 < d_val <= 2.5:
                micro_slice_lines.append(lineno)

    if len(distinct_takes) >= 2 and (has_audio_splice_filter or len(micro_slice_lines) >= 1):
        hit_ln = micro_slice_lines[0] if micro_slice_lines else active_lines[0][0]
        hit_snip = lines[hit_ln - 1] if 1 <= hit_ln <= len(lines) else ""
        violations.append(
            _make_violation(
                "ARCH009_ZERO_FLOW_ALTERATION",
                display_path,
                hit_ln,
                hit_snip,
                f"Frankenstein intra-sentence multi-take audio splicing detected across Flow takes {distinct_takes} "
                f"(Law A.2 forbids chopping/stitching fragments across multiple Flow takes).",
            )
        )
    elif len(micro_slice_lines) >= 3 and has_audio_splice_filter:
        hit_ln = micro_slice_lines[0]
        hit_snip = lines[hit_ln - 1] if 1 <= hit_ln <= len(lines) else ""
        violations.append(
            _make_violation(
                "ARCH009_ZERO_FLOW_ALTERATION",
                display_path,
                hit_ln,
                hit_snip,
                f"Frankenstein audio micro-splicing detected ({len(micro_slice_lines)} mid-clip/short audio slices + audio concat/acrossfade).",
            )
        )

    return violations


def _collect_default_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for sub in DEFAULT_SCAN_DIRS:
        base = repo_root / sub
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTS:
                continue
            if any(part in SKIP_DIR_NAMES for part in p.relative_to(repo_root).parts):
                continue
            files.append(p)
    vault_dir = repo_root / "outputs" / "vault_jan2027"
    if vault_dir.exists():
        for p in sorted(vault_dir.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in (".py", ".sh", ".bash", ".zsh"):
                continue
            if any(part in SKIP_DIR_NAMES for part in p.relative_to(repo_root).parts):
                continue
            files.append(p)
    return files


def lint_targets(
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    paths: list[Path] | None = None,
    staged: bool = False,
    countersign_token: str | None = None,
) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    countersigned = _valid_countersign(countersign_token)
    violations: list[dict[str, Any]] = []
    target_files: list[Path] = []

    if staged:
        git_changed = _git_modified_files(repo_root, staged_only=True)
        for rel in git_changed:
            if rel in IMMUTABLE_REL_PATHS and not countersigned:
                violations.append(
                    _make_violation(
                        "ARCH004_IMMUTABLE_GATE_EDIT",
                        rel,
                        1,
                        f"staged modification: {rel}",
                        f"Staged edit to immutable gate `{rel}` blocked without root countersign.",
                    )
                )
            fp = repo_root / rel
            if fp.is_file() and fp.suffix.lower() in SUPPORTED_EXTS:
                target_files.append(fp)
    elif paths:
        git_dirty = set(_git_modified_files(repo_root, staged_only=False))
        for raw_p in paths:
            p = raw_p if raw_p.is_absolute() else (Path.cwd() / raw_p)
            if p.is_dir():
                for child in sorted(p.rglob("*")):
                    if not child.is_file() or child.suffix.lower() not in SUPPORTED_EXTS:
                        continue
                    try:
                        rel_parts = child.relative_to(p).parts
                    except ValueError:
                        rel_parts = child.parts
                    if any(part in SKIP_DIR_NAMES for part in rel_parts):
                        continue
                    target_files.append(child)
            elif p.is_file():
                target_files.append(p)
                rel = _rel_posix(p, repo_root)
                if rel in IMMUTABLE_REL_PATHS and not countersigned:
                    if rel in git_dirty or (
                        repo_root == DEFAULT_REPO_ROOT.resolve()
                        and rel in IMMUTABLE_PINNED_SHA256
                        and _sha256_file(p) != IMMUTABLE_PINNED_SHA256[rel]
                    ):
                        violations.append(
                            _make_violation(
                                "ARCH004_IMMUTABLE_GATE_EDIT",
                                rel,
                                1,
                                f"modified immutable gate: {rel}",
                                f"Un-countersigned edit to immutable gate `{rel}` blocked.",
                            )
                        )
    else:
        git_dirty = _git_modified_files(repo_root, staged_only=False)
        for rel in git_dirty:
            if rel in IMMUTABLE_REL_PATHS and not countersigned:
                violations.append(
                    _make_violation(
                        "ARCH004_IMMUTABLE_GATE_EDIT",
                        rel,
                        1,
                        f"modified immutable gate: {rel}",
                        f"Un-countersigned edit to immutable gate `{rel}` blocked.",
                    )
                )
        violations.extend(_check_immutable_sha_pins(repo_root, countersigned=countersigned))
        violations.extend(_check_law_c_publisher_wiring(repo_root))
        violations.extend(_check_mustapha_150_publisher_wiring(repo_root))
        violations.extend(_check_law_a2_publisher_wiring(repo_root))
        target_files = _collect_default_files(repo_root)

    quarantined_legacy_scripts = _load_quarantined_legacy_scripts(repo_root)
    for fp in target_files:
        rel = _rel_posix(fp, repo_root)
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if fp.suffix.lower() == ".py":
            violations.extend(
                _lint_python_ast(
                    fp,
                    rel,
                    text,
                    countersigned=countersigned,
                    quarantined_legacy_scripts=quarantined_legacy_scripts,
                )
            )
        else:
            violations.extend(
                _lint_text_lines(
                    fp,
                    rel,
                    text,
                    countersigned=countersigned,
                    quarantined_legacy_scripts=quarantined_legacy_scripts,
                )
            )
        violations.extend(_lint_mustapha_150_bypass_and_wave7_specs(fp, rel, text))
        violations.extend(_lint_arch008_pinned_comments(fp, rel, text))
        violations.extend(
            _lint_arch009_zero_flow_alteration(
                fp,
                rel,
                text,
                quarantined_legacy_scripts=quarantined_legacy_scripts,
            )
        )

    violations = _dedupe_violations(violations)
    by_rule: dict[str, int] = {}
    for v in violations:
        by_rule[v["rule_id"]] = by_rule.get(v["rule_id"], 0) + 1

    return {
        "ok": len(violations) == 0,
        "repo_root": str(repo_root),
        "mode": "staged" if staged else ("paths" if paths else "default_repo"),
        "countersigned": countersigned,
        "files_scanned": len(target_files),
        "violation_count": len(violations),
        "by_rule": by_rule,
        "violations": violations,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Station v2 Tier-0 Remediation-Injecting Architecture Linter")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--paths", nargs="+", type=Path, default=None, help="Specific file(s) or dir(s) to lint")
    ap.add_argument("--staged", action="store_true", help="Lint git-staged files only (pre-commit mode)")
    ap.add_argument("--countersign-token", type=str, default=None, help="Root countersign token for immutable gate edits")
    ap.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = ap.parse_args()

    res = lint_targets(
        repo_root=args.repo_root,
        paths=args.paths,
        staged=args.staged,
        countersign_token=args.countersign_token,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        verdict = "ARCH LINT PASS" if res["ok"] else "ARCH LINT FAIL"
        print(f"{verdict} | mode={res['mode']} files={res['files_scanned']} violations={res['violation_count']}")
        for v in res["violations"][:20]:
            print(f"  [{v['rule_id']}] {v['path']}:{v['line']} — {v['message']}")
            print(f"    FIX -> {v['remediation']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
