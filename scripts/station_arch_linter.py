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
    # Root Countersign Soufiane 2026-12-17T09:36Z conversation://ad5015c5-46fd-45bb-8b8d-ae1e31f92045
    "scripts/pre_ship_media_qa_gate.py": "fb7b7776655661dc19927d877459047e829efd766823a8ccde78c1f1ff5b4cfc",
}
IMMUTABLE_BASENAMES = frozenset(Path(p).name for p in IMMUTABLE_REL_PATHS)
COUNTERSIGN_TOKEN_RE = re.compile(r"^ROOT-COUNTERSIGN-[A-Z0-9][A-Z0-9_-]{3,}$")

DEFAULT_SCAN_DIRS = ("scripts", "apps/node-control", "fleet-performance-viewer", "evals")
SUPPORTED_EXTS = frozenset({".py", ".sh", ".bash", ".zsh", ".js", ".ts", ".mjs", ".json", ".yaml", ".yml"})
SKIP_DIR_NAMES = frozenset({"__pycache__", ".git", ".venv", "venv", "node_modules", "data", "assets", "logs", "tests"})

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
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    lines = text.splitlines()
    display_path = rel or str(path)

    try:
        tree = ast.parse(text, filename=display_path)
    except SyntaxError:
        return _lint_text_lines(path, rel, text, countersigned=countersigned)

    doc_ids = _collect_docstring_nodes(tree)
    is_guard = _is_guard_or_audit(rel)
    allow_maya = is_guard or (rel in LEGACY_FROZEN_MAYA_FILES)
    allow_model = is_guard or (rel in LEGACY_FROZEN_MODEL_FILES)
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
        # --- AST Call inspections (Rules 1, 2, 3, 4, 5, 6) ---
        if isinstance(node, ast.Call):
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

        # --- Assignment inspections (Assign + AnnAssign) ---
        elif isinstance(node, ast.Assign):
            ln, snip = _line(node)
            vals = _resolve_str_expr(node.value, str_env, list_env)
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    _check_var_binding(tgt.id, vals, ln, snip)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            ln, snip = _line(node)
            vals = _resolve_str_expr(node.value, str_env, list_env)
            _check_var_binding(node.target.id, vals, ln, snip)

        # --- Dict literal inspections ---
        elif isinstance(node, ast.Dict):
            ln, snip = _line(node)
            for k_node, v_node in zip(node.keys, node.values):
                if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
                    k_low = k_node.value.lower()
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
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    display_path = rel or str(path)
    is_guard = _is_guard_or_audit(rel)
    allow_maya = is_guard or (rel in LEGACY_FROZEN_MAYA_FILES)
    allow_model = is_guard or (rel in LEGACY_FROZEN_MODEL_FILES)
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
                    if child.is_file() and child.suffix.lower() in SUPPORTED_EXTS:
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
        target_files = _collect_default_files(repo_root)

    for fp in target_files:
        rel = _rel_posix(fp, repo_root)
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if fp.suffix.lower() == ".py":
            violations.extend(_lint_python_ast(fp, rel, text, countersigned=countersigned))
        else:
            violations.extend(_lint_text_lines(fp, rel, text, countersigned=countersigned))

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
