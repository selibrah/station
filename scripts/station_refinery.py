#!/usr/bin/env python3
"""
station_refinery.py — Yegge Refinery Atomic `flock` Serialized Lock & Unified Lease Manager CLI.

Prevents concurrent agent collisions across BOTH:
  1. Hardware / operational resources (`P1`, `P2`, `P4`, `chrome-19922`, `git-commit`, `block7-schedule`)
  2. Code-path & glob leases managed in `state/leases.json` (30m default TTL, atomic `fcntl.flock` + `os.replace()`)

100% backward-compatible with all existing `acquire`, `release`, `status` subcommands and Python APIs
(`MANAGED_RESOURCES`, `acquire_lock`, `release_lock`, `status_locks`), while adding unified `state/leases.json`
management (`acquire_lease`, `release_lease`, `rebind_lease_owner`, `status_leases`, `check_path_collision`).
Zero external dependencies, zero daemons, $0.00 spend.
"""
from __future__ import annotations

from collections import deque
import argparse
import datetime
import fcntl
import hashlib
import json
import math
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK_DIR = DEFAULT_REPO_ROOT / "scratch" / "refinery_locks"
DEFAULT_LEASES_FILE = DEFAULT_REPO_ROOT / "state" / "leases.json"
DEFAULT_LEASE_TTL_S = 1800.0  # 30 minutes
MANAGED_RESOURCES = ("P1", "P2", "P4", "chrome-19922", "git-commit", "block7-schedule")

_GLOB_META_CHARS = frozenset("*?[")


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Safely coerce val to a finite float; reject None, bool, non-numeric, NaN, and +/-Inf."""
    if val is None or isinstance(val, bool):
        return default
    try:
        out = float(val)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _iso_utc(ts: float) -> str:
    return datetime.datetime.fromtimestamp(float(ts), tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _lock_paths(lock_dir: Path, resource: str) -> tuple[Path, Path]:
    safe = resource.replace("/", "_")
    return lock_dir / f"{safe}.flock", lock_dir / f"{safe}.lock.json"


def _read_meta(meta_path: Path) -> dict[str, Any] | None:
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_json_atomic(target_path: Path, payload: dict[str, Any]) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target_path.name}.", suffix=".tmp", dir=str(target_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _write_meta_atomic(meta_path: Path, payload: dict[str, Any]) -> None:
    _write_json_atomic(meta_path, payload)


def _has_glob_meta(pattern: str) -> bool:
    return any(ch in _GLOB_META_CHARS for ch in pattern)


def _norm_posix_segments(path_str: str) -> str:
    """Collapse redundant '/', '.', and non-escaping '..' segments without collapsing across '**'."""
    is_abs = path_str.startswith("/")
    parts: list[str] = []
    for seg in path_str.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if parts and parts[-1] not in ("..", "**"):
                parts.pop()
            elif not is_abs:
                parts.append("..")
        else:
            parts.append(seg)
    if is_abs:
        return "/" + "/".join(parts)
    return "/".join(parts)


def _has_explicit_dir_hint(raw_path: str) -> bool:
    s = str(raw_path or "").strip().replace("\\", "/")
    return bool(s) and (s.endswith("/") or s.endswith("/.")) and not _has_glob_meta(s)


def _resolve_static_glob_prefix(raw_glob: str, *, is_abs: bool, real_root: str, raw_root: str) -> str | None:
    """Resolve leading non-glob segments via os.path.realpath and relativize against real_root."""
    segs = (raw_glob.lstrip("/") if is_abs else raw_glob).split("/")
    static_segs: list[str] = []
    rest_segs: list[str] = []
    for idx, seg in enumerate(segs):
        if _has_glob_meta(seg):
            rest_segs = segs[idx:]
            break
        if seg:
            static_segs.append(seg)
    if not static_segs:
        return None

    candidates: list[str] = []
    if is_abs:
        candidates.append("/" + "/".join(static_segs))
    else:
        bases = [real_root]
        if raw_root and raw_root != real_root:
            bases.append(raw_root)
        for base in bases:
            candidates.append(os.path.join(base, *static_segs))

    for cand in candidates:
        try:
            resolved_prefix = os.path.realpath(cand).rstrip("/")
        except OSError:
            continue
        if resolved_prefix == real_root:
            return "/".join(rest_segs)
        if resolved_prefix.startswith(real_root + "/"):
            rel_prefix = resolved_prefix[len(real_root) + 1 :]
            return "/".join([rel_prefix, *rest_segs]) if rest_segs else rel_prefix
    return None


def normalize_lease_path(raw_path: str, repo_root: Path = DEFAULT_REPO_ROOT) -> str:
    """Normalize a code path or glob pattern to a clean POSIX path relative to repo_root when inside it."""
    s = str(raw_path or "").strip().replace("\\", "/")
    if not s:
        return ""
    has_glob = _has_glob_meta(s)
    real_root = os.path.realpath(str(repo_root)).rstrip("/")
    raw_root = os.path.abspath(str(repo_root)).rstrip("/")

    if s.startswith("/") and not has_glob:
        try:
            resolved_str = os.path.realpath(s).rstrip("/") or "/"
            if resolved_str == real_root:
                s = ""
            elif resolved_str.startswith(real_root + "/"):
                s = resolved_str[len(real_root) + 1 :]
            else:
                s = resolved_str
        except Exception:
            s = _norm_posix_segments(s)
    elif s.startswith("/") and has_glob:
        resolved_glob = _resolve_static_glob_prefix(s, is_abs=True, real_root=real_root, raw_root=raw_root)
        if resolved_glob is not None:
            s = resolved_glob
        else:
            s = _norm_posix_segments(s)
            for rcand in (real_root, raw_root):
                if s == rcand:
                    s = ""
                    break
                if s.startswith(rcand + "/"):
                    s = s[len(rcand) + 1 :]
                    break
    else:
        if not has_glob:
            bases = [real_root]
            if raw_root and raw_root != real_root:
                bases.append(raw_root)
            resolved_rel: str | None = None
            for base in bases:
                try:
                    resolved_str = os.path.realpath(os.path.join(base, s)).rstrip("/")
                except OSError:
                    continue
                if resolved_str == real_root:
                    resolved_rel = ""
                    break
                if resolved_str.startswith(real_root + "/"):
                    resolved_rel = resolved_str[len(real_root) + 1 :]
                    break
            s = resolved_rel if resolved_rel is not None else _norm_posix_segments(s)
        else:
            resolved_glob = _resolve_static_glob_prefix(s, is_abs=False, real_root=real_root, raw_root=raw_root)
            s = resolved_glob if resolved_glob is not None else _norm_posix_segments(s)
    s = _norm_posix_segments(s)
    if s != "/":
        s = s.rstrip("/")
    return s


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a POSIX glob pattern supporting **, *, ?, and [...] into a compiled anchored regex."""
    i = 0
    n = len(pattern)
    out: list[str] = ["^"]
    while i < n:
        c = pattern[i]
        if c == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[":
            j = i + 1
            if j < n and pattern[j] in ("!", "^"):
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                out.append(re.escape(c))
                i += 1
            else:
                body = pattern[i + 1 : j]
                if body.startswith(("!", "^")):
                    body = "^" + body[1:]
                    if "/" not in body:
                        body = body + "/"
                out.append(f"[{body}]")
                i = j + 1
        else:
            out.append(re.escape(c))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def path_matches_lease_pattern(target_rel: str, pattern: str, repo_root: Path = DEFAULT_REPO_ROOT) -> bool:
    """Return True if normalized target_rel falls under pattern (exact file, directory prefix, or glob)."""
    t = normalize_lease_path(target_rel, repo_root=repo_root)
    p = normalize_lease_path(pattern, repo_root=repo_root)
    if not t or not p:
        return False
    if t == p:
        return True
    if not _has_glob_meta(p):
        return t.startswith(p + "/")
    return bool(_glob_to_regex(p).match(t))


_CharMatcher = tuple[bool, frozenset[str], bool]
_NFA = tuple[list[list[int]], list[list[tuple[_CharMatcher, int]]], frozenset[int]]


def _parse_glob_char_class(body: str) -> tuple[bool, frozenset[str]]:
    negated = False
    i = 0
    if body and body[0] in ("!", "^"):
        negated = True
        i = 1
    chars: set[str] = set()
    n = len(body)
    while i < n:
        if i + 2 < n and body[i + 1] == "-":
            lo, hi = ord(body[i]), ord(body[i + 2])
            if lo <= hi and (hi - lo) <= 1024:
                for code in range(lo, hi + 1):
                    chars.add(chr(code))
            else:
                chars.add(body[i])
                chars.add("-")
                chars.add(body[i + 2])
            i += 3
        else:
            chars.add(body[i])
            i += 1
    return negated, frozenset(chars)


def _matchers_overlap(m1: _CharMatcher, m2: _CharMatcher) -> bool:
    neg1, chars1, noslash1 = m1
    neg2, chars2, noslash2 = m2
    ban_slash = noslash1 or noslash2
    if not neg1 and not neg2:
        common = chars1 & chars2
        return bool(common - {"/"} if ban_slash else common)
    if not neg1 and neg2:
        common = chars1 - chars2
        return bool(common - {"/"} if ban_slash else common)
    if neg1 and not neg2:
        common = chars2 - chars1
        return bool(common - {"/"} if ban_slash else common)
    return True


_CONCRETE_FILE_EXT_RE = re.compile(r"^[^.].*\.[A-Za-z][A-Za-z0-9]{0,7}$")


def _is_likely_concrete_file(pattern: str, repo_root: Path = DEFAULT_REPO_ROOT) -> bool:
    """Return True if a non-glob lease path looks like a concrete file (not a directory prefix)."""
    last_seg = pattern.rsplit("/", 1)[-1]
    if not last_seg or not _CONCRETE_FILE_EXT_RE.match(last_seg):
        return False
    try:
        cand = Path(pattern) if pattern.startswith("/") else (repo_root / pattern)
        if cand.is_dir():
            return False
    except OSError:
        pass
    return True


def _compile_lease_nfa(pattern: str, repo_root: Path = DEFAULT_REPO_ROOT, *, force_dir: bool = False) -> _NFA:
    """Compile a normalized path/dir or POSIX glob pattern into a compact character NFA."""
    eps: list[list[int]] = [[]]
    trans: list[list[tuple[_CharMatcher, int]]] = [[]]

    def new_state() -> int:
        eps.append([])
        trans.append([])
        return len(eps) - 1

    if not _has_glob_meta(pattern):
        cur = 0
        for ch in pattern:
            nxt = new_state()
            trans[cur].append(((False, frozenset({ch}), False), nxt))
            cur = nxt
        accept = {cur}
        if force_dir or not _is_likely_concrete_file(pattern, repo_root=repo_root):
            s_slash = new_state()
            s_desc = new_state()
            if pattern == "/":
                trans[cur].append(((True, frozenset(), True), s_desc))
            else:
                trans[cur].append(((False, frozenset({"/"}), False), s_slash))
                trans[s_slash].append(((True, frozenset(), True), s_desc))
            trans[s_desc].append(((True, frozenset(), False), s_desc))
            accept.add(s_desc)
        return eps, trans, frozenset(accept)

    cur = 0
    i = 0
    n = len(pattern)
    while i < n:
        c = pattern[i]
        if c == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    s_dir_start = new_state()
                    s_in_seg = new_state()
                    s_next = new_state()
                    eps[cur].append(s_next)
                    eps[cur].append(s_dir_start)
                    trans[s_dir_start].append(((True, frozenset(), True), s_in_seg))
                    trans[s_in_seg].append(((True, frozenset(), True), s_in_seg))
                    trans[s_in_seg].append(((False, frozenset({"/"}), False), s_next))
                    eps[s_next].append(s_dir_start)
                    cur = s_next
                    i += 3
                else:
                    s_next = new_state()
                    trans[cur].append(((True, frozenset(), False), cur))
                    eps[cur].append(s_next)
                    cur = s_next
                    i += 2
            else:
                s_next = new_state()
                trans[cur].append(((True, frozenset(), True), cur))
                eps[cur].append(s_next)
                cur = s_next
                i += 1
        elif c == "?":
            s_next = new_state()
            trans[cur].append(((True, frozenset(), True), s_next))
            cur = s_next
            i += 1
        elif c == "[":
            j = i + 1
            if j < n and pattern[j] in ("!", "^"):
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                s_next = new_state()
                trans[cur].append(((False, frozenset({c}), False), s_next))
                cur = s_next
                i += 1
            else:
                neg, chars = _parse_glob_char_class(pattern[i + 1 : j])
                s_next = new_state()
                trans[cur].append(((neg, chars, True), s_next))
                cur = s_next
                i = j + 1
        else:
            s_next = new_state()
            trans[cur].append(((False, frozenset({c}), False), s_next))
            cur = s_next
            i += 1
    return eps, trans, frozenset({cur})


def _eps_closures(eps: list[list[int]]) -> list[frozenset[int]]:
    closures: list[frozenset[int]] = []
    for start in range(len(eps)):
        seen = {start}
        stack = [start]
        while stack:
            node = stack.pop()
            for nxt in eps[node]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        closures.append(frozenset(seen))
    return closures


def patterns_overlap(p1_raw: str, p2_raw: str, repo_root: Path = DEFAULT_REPO_ROOT) -> bool:
    """Return True iff two path/dir/glob lease patterns can match any common file (exact product-NFA intersection)."""
    force_dir_1 = _has_explicit_dir_hint(p1_raw)
    force_dir_2 = _has_explicit_dir_hint(p2_raw)
    p1 = normalize_lease_path(p1_raw, repo_root=repo_root)
    p2 = normalize_lease_path(p2_raw, repo_root=repo_root)
    if not p1 or not p2:
        return False
    if p1 == p2:
        return True
    if not _has_glob_meta(p1) and not _has_glob_meta(p2):
        if p1.startswith(p2 + "/") or p2.startswith(p1 + "/"):
            return True

    eps1, trans1, accept1 = _compile_lease_nfa(p1, repo_root=repo_root, force_dir=force_dir_1)
    eps2, trans2, accept2 = _compile_lease_nfa(p2, repo_root=repo_root, force_dir=force_dir_2)
    cl1 = _eps_closures(eps1)
    cl2 = _eps_closures(eps2)

    visited: set[tuple[int, int]] = set()
    queue: deque[tuple[int, int]] = deque()
    for s1 in cl1[0]:
        for s2 in cl2[0]:
            pair = (s1, s2)
            if pair not in visited:
                visited.add(pair)
                queue.append(pair)

    while queue:
        s1, s2 = queue.popleft()
        if s1 in accept1 and s2 in accept2:
            return True
        t1_list = trans1[s1]
        t2_list = trans2[s2]
        if not t1_list or not t2_list:
            continue
        for m1, dst1 in t1_list:
            for m2, dst2 in t2_list:
                if _matchers_overlap(m1, m2):
                    for ns1 in cl1[dst1]:
                        for ns2 in cl2[dst2]:
                            pair = (ns1, ns2)
                            if pair not in visited:
                                visited.add(pair)
                                queue.append(pair)
    return False


def _leases_lock_path(leases_file: Path) -> Path:
    return leases_file.parent / f".{leases_file.name}.lock"


def _read_leases_doc(leases_file: Path) -> dict[str, Any]:
    if not leases_file.is_file():
        return {"schema_version": "1.0.0", "updated_at_utc": None, "leases": {}}
    try:
        data = json.loads(leases_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("leases"), dict):
            return data
    except Exception:
        pass
    return {"schema_version": "1.0.0", "updated_at_utc": None, "leases": {}}


def _prune_expired_leases(leases_map: dict[str, Any], now: float) -> list[str]:
    expired_keys: list[str] = []
    for k, info in list(leases_map.items()):
        if not isinstance(info, dict):
            expired_keys.append(k)
            leases_map.pop(k, None)
            continue
        exp = _safe_float(info.get("expires_at_ts"), 0.0)
        if exp <= now:
            expired_keys.append(k)
            leases_map.pop(k, None)
    return expired_keys


def _lease_hardware_resources(info: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    if not isinstance(info, dict):
        return out
    res = info.get("resource")
    if isinstance(res, str) and res in MANAGED_RESOURCES:
        out.add(res)
    raw_res = info.get("resources")
    if isinstance(raw_res, (list, tuple, set)):
        for r in raw_res:
            if isinstance(r, str) and r in MANAGED_RESOURCES:
                out.add(r)
    return out


def _lease_paths(info: dict[str, Any]) -> list[str]:
    if not isinstance(info, dict):
        return []
    paths: list[str] = []
    raw_paths = info.get("paths")
    if isinstance(raw_paths, (list, tuple)):
        for p in raw_paths:
            if isinstance(p, str):
                s = p.strip()
                if s:
                    paths.append(s)
    if not paths and info.get("kind") == "path":
        res = info.get("resource")
        if isinstance(res, str) and res.strip():
            paths.append(res.strip())
    return paths


def _resolve_target_leases(lock_dir: Path, leases_file: Path | None) -> Path | None:
    if leases_file is not None:
        return leases_file
    if lock_dir.resolve() == DEFAULT_LOCK_DIR.resolve():
        return DEFAULT_LEASES_FILE
    return None


def _is_mixed_hardware_lease(info: dict[str, Any]) -> bool:
    return (
        info.get("kind") == "mixed"
        or bool(_lease_paths(info))
        or len(_lease_hardware_resources(info)) > 1
    )


def _sync_hardware_lock_to_leases(
    leases_file: Path,
    resource: str,
    *,
    action: str,
    owner: str,
    ttl_sec: float = 300.0,
    purpose: str = "",
    force: bool = False,
    now_ts: float | None = None,
) -> tuple[int, dict[str, Any]]:
    """Mirror hardware lock acquire/release into unified state/leases.json atomically under flock with ownership checks."""
    now = float(now_ts) if now_ts is not None else time.time()
    leases_file.parent.mkdir(parents=True, exist_ok=True)
    with open(_leases_lock_path(leases_file), "a+", encoding="utf-8") as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            doc = _read_leases_doc(leases_file)
            leases = dict(doc.get("leases") or {})
            pruned = _prune_expired_leases(leases, now)
            matching_keys = [k for k, info in sorted(leases.items()) if resource in _lease_hardware_resources(info)]

            if action == "acquire":
                for k in matching_keys:
                    info = leases[k]
                    holder = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                    if holder and holder != owner:
                        exp = _safe_float(info.get("expires_at_ts"), 0.0)
                        return 2, {
                            "ok": False,
                            "acquired": False,
                            "reason": "LOCK_HELD",
                            "resource": resource,
                            "holder": holder,
                            "holder_pid": info.get("pid"),
                            "purpose": info.get("purpose", ""),
                            "ttl_remaining_sec": round(max(0.0, exp - now), 2),
                            "held_by_lease_id": k,
                        }
                refreshed_existing = False
                for k in matching_keys:
                    info = leases[k]
                    holder = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                    if holder == owner:
                        updated = dict(info)
                        updated["owner_conv_id"] = owner
                        updated["owner"] = owner
                        updated["pid"] = os.getpid()
                        updated["expires_at_utc"] = _iso_utc(now + ttl_sec)
                        updated["expires_at_ts"] = round(now + ttl_sec, 3)
                        updated["ttl_sec"] = float(ttl_sec)
                        if purpose:
                            updated["purpose"] = purpose
                        leases[k] = updated
                        refreshed_existing = True
                if not refreshed_existing:
                    leases[resource] = {
                        "lease_id": resource,
                        "kind": "hardware",
                        "resource": resource,
                        "resources": [resource],
                        "owner_conv_id": owner,
                        "owner": owner,
                        "role": "refinery",
                        "scope": resource,
                        "paths": [],
                        "purpose": purpose,
                        "pid": os.getpid(),
                        "acquired_at_utc": _iso_utc(now),
                        "acquired_at_ts": round(now, 3),
                        "expires_at_utc": _iso_utc(now + ttl_sec),
                        "expires_at_ts": round(now + ttl_sec, 3),
                        "ttl_sec": float(ttl_sec),
                    }
                doc["schema_version"] = "1.0.0"
                doc["updated_at_utc"] = _iso_utc(now)
                doc["leases"] = leases
                _write_json_atomic(leases_file, doc)
                return 0, {
                    "ok": True,
                    "refreshed": bool(matching_keys),
                    "recovered_stale": resource in pruned,
                }

            if action == "release":
                for k in matching_keys:
                    info = leases[k]
                    holder = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                    if holder and holder != owner:
                        if _is_mixed_hardware_lease(info):
                            return 2, {
                                "ok": False,
                                "released": False,
                                "reason": "NOT_OWNER",
                                "resource": resource,
                                "holder": holder,
                                "requested_owner": owner,
                                "lease_id": k,
                                "mixed_lease_protected": True,
                            }
                        if not force:
                            return 2, {
                                "ok": False,
                                "released": False,
                                "reason": "NOT_OWNER",
                                "resource": resource,
                                "holder": holder,
                                "requested_owner": owner,
                                "lease_id": k,
                            }
                previous_owner = ""
                for k in matching_keys:
                    info = leases[k]
                    if not previous_owner:
                        previous_owner = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                    if _is_mixed_hardware_lease(info):
                        raw_res = info.get("resources") if isinstance(info.get("resources"), list) else []
                        rem_res = [r for r in raw_res if isinstance(r, str) and r != resource]
                        rem_paths = _lease_paths(info)
                        if rem_res or rem_paths:
                            updated = dict(info)
                            updated["resources"] = rem_res
                            if updated.get("resource") == resource:
                                updated["resource"] = rem_res[0] if rem_res else (rem_paths[0] if rem_paths else k)
                            updated["kind"] = (
                                "mixed" if (rem_res and rem_paths) else ("hardware" if rem_res else "path")
                            )
                            leases[k] = updated
                        else:
                            leases.pop(k, None)
                    else:
                        leases.pop(k, None)
                doc["schema_version"] = "1.0.0"
                doc["updated_at_utc"] = _iso_utc(now)
                doc["leases"] = leases
                if matching_keys or pruned:
                    _write_json_atomic(leases_file, doc)
                return 0, {
                    "ok": True,
                    "released": True,
                    "had_unified_lease": bool(matching_keys),
                    "previous_owner": previous_owner,
                }

            return 2, {"ok": False, "error": f"Unknown sync action '{action}'"}
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)


def acquire_lock(
    lock_dir: Path,
    resource: str,
    *,
    owner: str,
    ttl_sec: float = 300.0,
    purpose: str = "",
    leases_file: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    if resource not in MANAGED_RESOURCES:
        return 2, {"ok": False, "acquired": False, "error": f"Unknown resource '{resource}'", "managed": list(MANAGED_RESOURCES)}
    if ttl_sec <= 0:
        return 2, {"ok": False, "acquired": False, "error": "ttl_sec must be > 0"}

    lock_dir.mkdir(parents=True, exist_ok=True)
    flock_path, meta_path = _lock_paths(lock_dir, resource)
    target_leases = _resolve_target_leases(lock_dir, leases_file)
    now = time.time()

    with open(flock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            existing = _read_meta(meta_path)
            recovered_stale = False
            refreshed = False

            if target_leases is not None:
                target_leases.parent.mkdir(parents=True, exist_ok=True)
                with open(_leases_lock_path(target_leases), "a+", encoding="utf-8") as lfh:
                    fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
                    try:
                        doc = _read_leases_doc(target_leases)
                        leases = dict(doc.get("leases") or {})
                        pruned = _prune_expired_leases(leases, now)
                        matching_keys = [
                            k for k, info in sorted(leases.items()) if resource in _lease_hardware_resources(info)
                        ]

                        for k in matching_keys:
                            info = leases[k]
                            holder = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                            if holder and holder != owner:
                                exp = _safe_float(info.get("expires_at_ts"), 0.0)
                                return 2, {
                                    "ok": False,
                                    "acquired": False,
                                    "reason": "LOCK_HELD",
                                    "resource": resource,
                                    "holder": holder,
                                    "holder_pid": info.get("pid"),
                                    "purpose": info.get("purpose", ""),
                                    "ttl_remaining_sec": round(max(0.0, exp - now), 2),
                                    "held_by_lease_id": k,
                                }

                        if existing is not None:
                            synced_from = str(existing.get("synced_leases_file") or "")
                            synced_to_target = (
                                bool(synced_from)
                                and synced_from == str(target_leases.resolve())
                                and target_leases.is_file()
                            )
                            if not synced_to_target:
                                exp = _safe_float(existing.get("expires_at_ts"), 0.0)
                                holder = str(existing.get("owner") or "")
                                if exp > now and holder and holder != owner:
                                    return 2, {
                                        "ok": False,
                                        "acquired": False,
                                        "reason": "LOCK_HELD",
                                        "resource": resource,
                                        "holder": holder,
                                        "holder_pid": existing.get("pid"),
                                        "purpose": existing.get("purpose", ""),
                                        "ttl_remaining_sec": round(exp - now, 2),
                                    }
                                if holder == owner and exp > now:
                                    refreshed = True
                                elif exp <= now:
                                    recovered_stale = True

                        if matching_keys:
                            refreshed = True
                        if resource in pruned:
                            recovered_stale = True

                        record = {
                            "resource": resource,
                            "owner": owner,
                            "pid": os.getpid(),
                            "purpose": purpose,
                            "acquired_at_ts": round(now, 3),
                            "expires_at_ts": round(now + ttl_sec, 3),
                            "ttl_sec": ttl_sec,
                            "synced_leases_file": str(target_leases.resolve()),
                        }
                        refreshed_existing = False
                        for k in matching_keys:
                            info = leases[k]
                            holder = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                            if holder == owner:
                                updated = dict(info)
                                updated["owner_conv_id"] = owner
                                updated["owner"] = owner
                                updated["pid"] = os.getpid()
                                updated["expires_at_utc"] = _iso_utc(now + ttl_sec)
                                updated["expires_at_ts"] = round(now + ttl_sec, 3)
                                updated["ttl_sec"] = float(ttl_sec)
                                if purpose:
                                    updated["purpose"] = purpose
                                leases[k] = updated
                                refreshed_existing = True
                        if not refreshed_existing:
                            leases[resource] = {
                                "lease_id": resource,
                                "kind": "hardware",
                                "resource": resource,
                                "resources": [resource],
                                "owner_conv_id": owner,
                                "owner": owner,
                                "role": "refinery",
                                "scope": resource,
                                "paths": [],
                                "purpose": purpose,
                                "pid": os.getpid(),
                                "acquired_at_utc": _iso_utc(now),
                                "acquired_at_ts": round(now, 3),
                                "expires_at_utc": _iso_utc(now + ttl_sec),
                                "expires_at_ts": round(now + ttl_sec, 3),
                                "ttl_sec": float(ttl_sec),
                            }
                        doc["schema_version"] = "1.0.0"
                        doc["updated_at_utc"] = _iso_utc(now)
                        doc["leases"] = leases
                        _write_json_atomic(target_leases, doc)
                        _write_meta_atomic(meta_path, record)
                        return 0, {
                            "ok": True,
                            "acquired": True,
                            "refreshed": refreshed,
                            "recovered_stale": recovered_stale,
                            **{k: v for k, v in record.items() if k != "synced_leases_file"},
                        }
                    finally:
                        fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)

            if existing is not None:
                exp = _safe_float(existing.get("expires_at_ts"), 0.0)
                holder = str(existing.get("owner") or "")
                if exp > now and holder and holder != owner:
                    return 2, {
                        "ok": False,
                        "acquired": False,
                        "reason": "LOCK_HELD",
                        "resource": resource,
                        "holder": holder,
                        "holder_pid": existing.get("pid"),
                        "purpose": existing.get("purpose", ""),
                        "ttl_remaining_sec": round(exp - now, 2),
                    }
                if holder == owner and exp > now:
                    refreshed = True
                elif exp <= now:
                    recovered_stale = True

            record = {
                "resource": resource,
                "owner": owner,
                "pid": os.getpid(),
                "purpose": purpose,
                "acquired_at_ts": round(now, 3),
                "expires_at_ts": round(now + ttl_sec, 3),
                "ttl_sec": ttl_sec,
            }
            _write_meta_atomic(meta_path, record)
            return 0, {
                "ok": True,
                "acquired": True,
                "refreshed": refreshed,
                "recovered_stale": recovered_stale,
                **record,
            }
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def release_lock(
    lock_dir: Path,
    resource: str,
    *,
    owner: str,
    force: bool = False,
    leases_file: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    if resource not in MANAGED_RESOURCES:
        return 2, {"ok": False, "released": False, "error": f"Unknown resource '{resource}'"}

    lock_dir.mkdir(parents=True, exist_ok=True)
    flock_path, meta_path = _lock_paths(lock_dir, resource)
    target_leases = _resolve_target_leases(lock_dir, leases_file)
    now = time.time()

    with open(flock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            existing = _read_meta(meta_path)
            if target_leases is not None:
                target_leases.parent.mkdir(parents=True, exist_ok=True)
                with open(_leases_lock_path(target_leases), "a+", encoding="utf-8") as lfh:
                    fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
                    try:
                        doc = _read_leases_doc(target_leases)
                        leases = dict(doc.get("leases") or {})
                        pruned = _prune_expired_leases(leases, now)
                        matching_keys = [
                            k for k, info in sorted(leases.items()) if resource in _lease_hardware_resources(info)
                        ]

                        for k in matching_keys:
                            info = leases[k]
                            holder = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                            if holder and holder != owner:
                                if _is_mixed_hardware_lease(info):
                                    return 2, {
                                        "ok": False,
                                        "released": False,
                                        "reason": "NOT_OWNER",
                                        "resource": resource,
                                        "holder": holder,
                                        "requested_owner": owner,
                                        "lease_id": k,
                                        "mixed_lease_protected": True,
                                    }
                                if not force:
                                    return 2, {
                                        "ok": False,
                                        "released": False,
                                        "reason": "NOT_OWNER",
                                        "resource": resource,
                                        "holder": holder,
                                        "requested_owner": owner,
                                        "lease_id": k,
                                    }

                        meta_holder = ""
                        synced_to_target = False
                        if existing is not None:
                            synced_from = str(existing.get("synced_leases_file") or "")
                            synced_to_target = (
                                bool(synced_from)
                                and synced_from == str(target_leases.resolve())
                                and target_leases.is_file()
                            )
                            if not synced_to_target:
                                meta_exp = _safe_float(existing.get("expires_at_ts"), 0.0)
                                meta_holder = str(existing.get("owner") or "").strip()
                                if not force and meta_exp > now and meta_holder and meta_holder != owner:
                                    return 2, {
                                        "ok": False,
                                        "released": False,
                                        "reason": "NOT_OWNER",
                                        "resource": resource,
                                        "holder": meta_holder,
                                        "requested_owner": owner,
                                    }

                        if not matching_keys and (existing is None or synced_to_target):
                            if pruned:
                                doc["schema_version"] = "1.0.0"
                                doc["updated_at_utc"] = _iso_utc(now)
                                doc["leases"] = leases
                                _write_json_atomic(target_leases, doc)
                            if existing is not None:
                                meta_path.unlink(missing_ok=True)
                            return 0, {"ok": True, "released": True, "already_free": True, "resource": resource}

                        previous_owner = meta_holder
                        for k in matching_keys:
                            info = leases[k]
                            if not previous_owner:
                                previous_owner = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                            if _is_mixed_hardware_lease(info):
                                raw_res = info.get("resources") if isinstance(info.get("resources"), list) else []
                                rem_res = [r for r in raw_res if isinstance(r, str) and r != resource]
                                rem_paths = _lease_paths(info)
                                if rem_res or rem_paths:
                                    updated = dict(info)
                                    updated["resources"] = rem_res
                                    if updated.get("resource") == resource:
                                        updated["resource"] = rem_res[0] if rem_res else (rem_paths[0] if rem_paths else k)
                                    updated["kind"] = (
                                        "mixed" if (rem_res and rem_paths) else ("hardware" if rem_res else "path")
                                    )
                                    leases[k] = updated
                                else:
                                    leases.pop(k, None)
                            else:
                                leases.pop(k, None)

                        if matching_keys or pruned:
                            doc["schema_version"] = "1.0.0"
                            doc["updated_at_utc"] = _iso_utc(now)
                            doc["leases"] = leases
                            _write_json_atomic(target_leases, doc)
                        meta_path.unlink(missing_ok=True)
                        return 0, {
                            "ok": True,
                            "released": True,
                            "forced": force,
                            "resource": resource,
                            "previous_owner": previous_owner,
                        }
                    finally:
                        fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)

            if existing is None:
                return 0, {"ok": True, "released": True, "already_free": True, "resource": resource}
            holder = str(existing.get("owner") or "")
            if not force and holder and holder != owner:
                return 2, {
                    "ok": False,
                    "released": False,
                    "reason": "NOT_OWNER",
                    "resource": resource,
                    "holder": holder,
                    "requested_owner": owner,
                }
            meta_path.unlink(missing_ok=True)
            return 0, {"ok": True, "released": True, "forced": force, "resource": resource, "previous_owner": holder}
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def status_locks(
    lock_dir: Path,
    resource: str | None = None,
    *,
    leases_file: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    targets = [resource] if resource else list(MANAGED_RESOURCES)
    for r in targets:
        if r not in MANAGED_RESOURCES:
            return 2, {"ok": False, "error": f"Unknown resource '{r}'", "managed": list(MANAGED_RESOURCES)}

    target_leases = _resolve_target_leases(lock_dir, leases_file)
    now = time.time()
    unified_by_res: dict[str, dict[str, Any]] = {}
    if target_leases is not None and target_leases.is_file():
        doc = _read_leases_doc(target_leases)
        for _k, info in sorted((doc.get("leases") or {}).items()):
            if not isinstance(info, dict):
                continue
            exp = _safe_float(info.get("expires_at_ts"), 0.0)
            if exp <= now:
                continue
            for res_name in _lease_hardware_resources(info):
                unified_by_res.setdefault(res_name, info)

    out: dict[str, dict[str, Any]] = {}
    for r in targets:
        if r in unified_by_res:
            u = unified_by_res[r]
            exp = _safe_float(u.get("expires_at_ts"), 0.0)
            rem = round(exp - now, 2)
            out[r] = {
                "state": "HELD",
                "owner": u.get("owner_conv_id") or u.get("owner"),
                "pid": u.get("pid"),
                "ttl_remaining_sec": max(0.0, rem),
                "purpose": u.get("purpose", ""),
            }
            continue
        _, meta_path = _lock_paths(lock_dir, r)
        existing = _read_meta(meta_path)
        if existing is not None and target_leases is not None and target_leases.is_file():
            synced_from = str(existing.get("synced_leases_file") or "")
            if synced_from and synced_from == str(target_leases.resolve()):
                existing = None
        if existing is None:
            out[r] = {"state": "FREE", "owner": None, "ttl_remaining_sec": 0.0, "purpose": ""}
        else:
            exp = _safe_float(existing.get("expires_at_ts"), 0.0)
            rem = round(exp - now, 2)
            state = "HELD" if rem > 0 else "STALE_EXPIRED"
            out[r] = {
                "state": state,
                "owner": existing.get("owner"),
                "pid": existing.get("pid"),
                "ttl_remaining_sec": max(0.0, rem),
                "purpose": existing.get("purpose", ""),
            }
    return 0, {"ok": True, "lock_dir": str(lock_dir), "resources": out}


def acquire_lease(
    leases_file: Path,
    *,
    owner_conv_id: str,
    resources: list[str] | None = None,
    paths: list[str] | None = None,
    scope: str = "",
    role: str = "builder",
    purpose: str = "",
    ttl_sec: float = DEFAULT_LEASE_TTL_S,
    lease_id: str | None = None,
    repo_root: Path = DEFAULT_REPO_ROOT,
    now_ts: float | None = None,
) -> tuple[int, dict[str, Any]]:
    """Atomically acquire hardware and/or code-path/glob leases in state/leases.json under flock."""
    owner = str(owner_conv_id or "").strip()
    if not owner:
        return 2, {"ok": False, "acquired": False, "error": "owner_conv_id must be non-empty"}
    if ttl_sec <= 0:
        return 2, {"ok": False, "acquired": False, "error": "ttl_sec must be > 0"}

    req_resources = [str(r).strip() for r in (resources or []) if str(r).strip()]
    for r in req_resources:
        if r not in MANAGED_RESOURCES:
            return 2, {
                "ok": False,
                "acquired": False,
                "error": f"Unknown hardware resource '{r}'",
                "managed": list(MANAGED_RESOURCES),
            }

    req_paths: list[str] = []
    seen_p: set[str] = set()
    for raw_p in paths or []:
        norm_p = normalize_lease_path(str(raw_p), repo_root=repo_root)
        if norm_p and norm_p not in seen_p:
            seen_p.add(norm_p)
            req_paths.append(norm_p)

    if not req_resources and not req_paths:
        return 2, {"ok": False, "acquired": False, "error": "At least one hardware --resource or code --path is required"}

    now = float(now_ts) if now_ts is not None else time.time()
    leases_file.parent.mkdir(parents=True, exist_ok=True)

    with open(_leases_lock_path(leases_file), "a+", encoding="utf-8") as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            doc = _read_leases_doc(leases_file)
            leases = dict(doc.get("leases") or {})
            pruned = _prune_expired_leases(leases, now)

            collisions: list[dict[str, Any]] = []
            for key, info in sorted(leases.items()):
                holder = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
                if not holder or holder == owner:
                    continue
                exp = _safe_float(info.get("expires_at_ts"), 0.0)
                rem = round(max(0.0, exp - now), 2)
                existing_hw = _lease_hardware_resources(info)
                for r in req_resources:
                    if r in existing_hw:
                        collisions.append(
                            {
                                "type": "hardware",
                                "requested": r,
                                "held_by_lease_id": key,
                                "holder_conv_id": holder,
                                "ttl_remaining_sec": rem,
                                "purpose": info.get("purpose", ""),
                            }
                        )
                existing_paths = _lease_paths(info)
                for rp in req_paths:
                    for ep in existing_paths:
                        if patterns_overlap(rp, ep, repo_root=repo_root):
                            collisions.append(
                                {
                                    "type": "path",
                                    "requested": rp,
                                    "held_pattern": ep,
                                    "held_by_lease_id": key,
                                    "holder_conv_id": holder,
                                    "ttl_remaining_sec": rem,
                                    "purpose": info.get("purpose", ""),
                                }
                            )

            if collisions:
                return 2, {
                    "ok": False,
                    "acquired": False,
                    "reason": "LEASE_COLLISION",
                    "owner_conv_id": owner,
                    "collisions": collisions,
                    "recovered_stale": pruned,
                }

            if lease_id:
                chosen_id = str(lease_id).strip()
            elif len(req_resources) == 1 and not req_paths:
                chosen_id = req_resources[0]
            elif len(req_paths) == 1 and not req_resources:
                chosen_id = req_paths[0]
            else:
                digest = hashlib.sha256(
                    json.dumps({"owner": owner, "res": sorted(req_resources), "paths": sorted(req_paths)}).encode("utf-8")
                ).hexdigest()[:8]
                slug_base = re.sub(r"[^a-zA-Z0-9._-]+", "-", (scope or role or "lease").strip().lower()).strip("-")[:24] or "lease"
                chosen_id = f"lease:{slug_base}:{digest}"

            kind = "hardware" if (req_resources and not req_paths) else ("path" if (req_paths and not req_resources) else "mixed")
            refreshed = chosen_id in leases and str(leases[chosen_id].get("owner_conv_id") or "") == owner

            record = {
                "lease_id": chosen_id,
                "kind": kind,
                "resource": chosen_id,
                "resources": req_resources,
                "owner_conv_id": owner,
                "owner": owner,
                "role": str(role or "builder").strip().lower(),
                "scope": str(scope or "").strip(),
                "paths": req_paths,
                "purpose": str(purpose or "").strip(),
                "pid": os.getpid(),
                "acquired_at_utc": _iso_utc(now),
                "acquired_at_ts": round(now, 3),
                "expires_at_utc": _iso_utc(now + ttl_sec),
                "expires_at_ts": round(now + ttl_sec, 3),
                "ttl_sec": float(ttl_sec),
            }
            leases[chosen_id] = record
            doc["schema_version"] = "1.0.0"
            doc["updated_at_utc"] = _iso_utc(now)
            doc["leases"] = leases
            _write_json_atomic(leases_file, doc)

            return 0, {
                "ok": True,
                "acquired": True,
                "refreshed": refreshed,
                "recovered_stale": pruned,
                "leases_file": str(leases_file),
                "lease": record,
            }
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)


def rebind_lease_owner(
    leases_file: Path,
    *,
    lease_id: str,
    old_owner_conv_id: str,
    new_owner_conv_id: str,
    ttl_sec: float | None = None,
    now_ts: float | None = None,
) -> tuple[int, dict[str, Any]]:
    """Atomically transfer lease_id from old_owner_conv_id to new_owner_conv_id under flock."""
    lid = str(lease_id or "").strip()
    old_o = str(old_owner_conv_id or "").strip()
    new_o = str(new_owner_conv_id or "").strip()
    if not lid or not old_o or not new_o:
        return 2, {"ok": False, "error": "lease_id, old_owner_conv_id, and new_owner_conv_id are required"}

    now = float(now_ts) if now_ts is not None else time.time()
    leases_file.parent.mkdir(parents=True, exist_ok=True)

    with open(_leases_lock_path(leases_file), "a+", encoding="utf-8") as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            doc = _read_leases_doc(leases_file)
            leases = dict(doc.get("leases") or {})
            _prune_expired_leases(leases, now)
            rec = leases.get(lid)
            if not isinstance(rec, dict):
                return 2, {"ok": False, "reason": "LEASE_NOT_FOUND", "lease_id": lid}
            holder = str(rec.get("owner_conv_id") or rec.get("owner") or "").strip()
            if holder != old_o:
                return 2, {"ok": False, "reason": "NOT_OWNER", "lease_id": lid, "holder": holder, "expected": old_o}
            rec = dict(rec)
            rec["owner_conv_id"] = new_o
            rec["owner"] = new_o
            if ttl_sec is not None and ttl_sec > 0:
                rec["ttl_sec"] = float(ttl_sec)
                rec["expires_at_ts"] = round(now + ttl_sec, 3)
                rec["expires_at_utc"] = _iso_utc(now + ttl_sec)
            leases[lid] = rec
            doc["schema_version"] = "1.0.0"
            doc["updated_at_utc"] = _iso_utc(now)
            doc["leases"] = leases
            _write_json_atomic(leases_file, doc)
            return 0, {"ok": True, "rebound": True, "lease": rec}
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)


def release_lease(
    leases_file: Path,
    *,
    owner_conv_id: str,
    lease_id: str | None = None,
    resources: list[str] | None = None,
    paths: list[str] | None = None,
    force: bool = False,
    repo_root: Path = DEFAULT_REPO_ROOT,
    now_ts: float | None = None,
) -> tuple[int, dict[str, Any]]:
    """Atomically release one or more leases in state/leases.json under flock."""
    owner = str(owner_conv_id or "").strip()
    if not owner and not force:
        return 2, {"ok": False, "released": False, "error": "owner_conv_id is required unless --force"}

    now = float(now_ts) if now_ts is not None else time.time()
    leases_file.parent.mkdir(parents=True, exist_ok=True)
    req_res = {str(r).strip() for r in (resources or []) if str(r).strip()}
    req_paths = {normalize_lease_path(str(p), repo_root=repo_root) for p in (paths or []) if str(p).strip()}

    with open(_leases_lock_path(leases_file), "a+", encoding="utf-8") as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            doc = _read_leases_doc(leases_file)
            leases = dict(doc.get("leases") or {})
            pruned = _prune_expired_leases(leases, now)

            target_keys: list[str] = []
            if lease_id:
                if lease_id in leases:
                    target_keys.append(lease_id)
            elif req_res or req_paths:
                for k, info in leases.items():
                    hw_hit = bool(req_res & _lease_hardware_resources(info))
                    path_hit = bool(req_paths & set(_lease_paths(info)))
                    if hw_hit or path_hit:
                        target_keys.append(k)
            else:
                for k, info in leases.items():
                    if str(info.get("owner_conv_id") or info.get("owner") or "").strip() == owner:
                        target_keys.append(k)

            if not target_keys:
                doc["schema_version"] = "1.0.0"
                doc["updated_at_utc"] = _iso_utc(now)
                doc["leases"] = leases
                if pruned:
                    _write_json_atomic(leases_file, doc)
                return 0, {
                    "ok": True,
                    "released": True,
                    "already_free": True,
                    "released_lease_ids": [],
                    "recovered_stale": pruned,
                }

            blocked: list[dict[str, Any]] = []
            for k in target_keys:
                holder = str(leases[k].get("owner_conv_id") or leases[k].get("owner") or "").strip()
                if not force and holder and holder != owner:
                    blocked.append({"lease_id": k, "holder": holder, "requested_owner": owner})

            if blocked:
                return 2, {
                    "ok": False,
                    "released": False,
                    "reason": "NOT_OWNER",
                    "blocked": blocked,
                }

            for k in target_keys:
                leases.pop(k, None)

            doc["schema_version"] = "1.0.0"
            doc["updated_at_utc"] = _iso_utc(now)
            doc["leases"] = leases
            _write_json_atomic(leases_file, doc)
            return 0, {
                "ok": True,
                "released": True,
                "forced": force,
                "released_lease_ids": target_keys,
                "recovered_stale": pruned,
            }
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)


def status_leases(
    leases_file: Path,
    *,
    include_expired: bool = False,
    now_ts: float | None = None,
) -> tuple[int, dict[str, Any]]:
    """Return active (and optionally expired) leases from state/leases.json."""
    now = float(now_ts) if now_ts is not None else time.time()
    doc = _read_leases_doc(leases_file)
    raw = doc.get("leases") or {}
    active: list[dict[str, Any]] = []
    expired: list[dict[str, Any]] = []
    for k, info in sorted(raw.items()):
        if not isinstance(info, dict):
            continue
        exp = _safe_float(info.get("expires_at_ts"), 0.0)
        rem = round(exp - now, 2)
        item = {
            **info,
            "lease_id": str(info.get("lease_id") or k),
            "state": "HELD" if rem > 0 else "STALE_EXPIRED",
            "ttl_remaining_sec": max(0.0, rem),
        }
        if rem > 0:
            active.append(item)
        else:
            expired.append(item)
    payload: dict[str, Any] = {
        "ok": True,
        "leases_file": str(leases_file),
        "updated_at_utc": doc.get("updated_at_utc"),
        "active_count": len(active),
        "expired_count": len(expired),
        "active_leases": active,
    }
    if include_expired:
        payload["expired_leases"] = expired
    return 0, payload


def check_path_collision(
    leases_file: Path,
    target_path: str,
    current_conv_id: str,
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    now_ts: float | None = None,
) -> dict[str, Any] | None:
    """Fail-open read check: return collision dict iff another live owner holds target_path in leases_file."""
    curr = str(current_conv_id or "").strip()
    if not curr or not target_path or not leases_file.is_file():
        return None
    try:
        data = json.loads(leases_file.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("leases"), dict):
        return None

    target_rel = normalize_lease_path(target_path, repo_root=repo_root)
    if not target_rel:
        return None
    now = float(now_ts) if now_ts is not None else time.time()

    for key, info in sorted(data["leases"].items()):
        if not isinstance(info, dict):
            continue
        exp = _safe_float(info.get("expires_at_ts"), 0.0)
        if exp <= now:
            continue
        owner = str(info.get("owner_conv_id") or info.get("owner") or "").strip()
        if not owner or owner == curr:
            continue
        for pat in _lease_paths(info):
            if path_matches_lease_pattern(target_rel, pat, repo_root=repo_root):
                return {
                    "lease_id": str(info.get("lease_id") or key),
                    "owner_conv_id": owner,
                    "role": str(info.get("role") or ""),
                    "scope": str(info.get("scope") or ""),
                    "matched_pattern": pat,
                    "target_rel_path": target_rel,
                    "expires_at_utc": info.get("expires_at_utc"),
                    "ttl_remaining_sec": round(max(0.0, exp - now), 2),
                }
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Station v2 Refinery Atomic flock Lock & Unified Lease Manager")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--lock-dir", type=Path, default=DEFAULT_LOCK_DIR)
    ap.add_argument("--leases-file", type=Path, default=None, help="Override unified leases JSON (default: state/leases.json)")
    ap.add_argument("--json", action="store_true", help="Print JSON output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # Legacy hardware lock subcommands (100% backward-compatible)
    p_acq = sub.add_parser("acquire", help="Atomically acquire a hardware resource lock")
    p_acq.add_argument("resource", choices=MANAGED_RESOURCES)
    p_acq.add_argument("--owner", required=True)
    p_acq.add_argument("--ttl", type=float, default=300.0)
    p_acq.add_argument("--purpose", default="")

    p_rel = sub.add_parser("release", help="Release a held hardware resource lock")
    p_rel.add_argument("resource", choices=MANAGED_RESOURCES)
    p_rel.add_argument("--owner", required=True)
    p_rel.add_argument("--force", action="store_true")

    p_st = sub.add_parser("status", help="Inspect hardware lock status")
    p_st.add_argument("resource", nargs="?", default=None)

    # Unified state/leases.json subcommands (hardware + code-path/glob leases, 30m default TTL)
    p_lacq = sub.add_parser("lease-acquire", help="Atomically acquire hardware and/or code-path/glob lease in state/leases.json")
    p_lacq.add_argument("--owner", required=True, help="Owner conversation ID")
    p_lacq.add_argument("--resource", action="append", default=[], choices=MANAGED_RESOURCES, help="Hardware resource (repeatable)")
    p_lacq.add_argument("--path", action="append", default=[], help="Code path or glob pattern (repeatable)")
    p_lacq.add_argument("--scope", default="", help="Logical scope label")
    p_lacq.add_argument("--role", default="builder", help="Owner role (ceo|builder|verifier|auditor|phone_op)")
    p_lacq.add_argument("--purpose", default="", help="Short purpose note")
    p_lacq.add_argument("--ttl", type=float, default=DEFAULT_LEASE_TTL_S, help="Lease TTL in seconds (default 1800s = 30m)")
    p_lacq.add_argument("--lease-id", default=None, help="Optional explicit lease ID")

    p_lrel = sub.add_parser("lease-release", help="Release hardware/path lease(s) from state/leases.json")
    p_lrel.add_argument("--owner", required=True, help="Owner conversation ID")
    p_lrel.add_argument("--lease-id", default=None)
    p_lrel.add_argument("--resource", action="append", default=[])
    p_lrel.add_argument("--path", action="append", default=[])
    p_lrel.add_argument("--force", action="store_true")

    p_lst = sub.add_parser("lease-status", help="Inspect unified leases in state/leases.json")
    p_lst.add_argument("--include-expired", action="store_true")

    p_lchk = sub.add_parser("lease-check", help="Check whether a path collides with another active lease")
    p_lchk.add_argument("target_path", help="Target file path")
    p_lchk.add_argument("--conv-id", required=True, help="Current conversation ID")

    args = ap.parse_args()
    repo_root = args.repo_root.resolve()
    lock_dir = args.lock_dir.resolve()
    leases_file = args.leases_file.resolve() if args.leases_file is not None else (repo_root / "state" / "leases.json")
    explicit_leases = args.leases_file.resolve() if args.leases_file is not None else None

    if args.cmd == "acquire":
        rc, payload = acquire_lock(
            lock_dir,
            args.resource,
            owner=args.owner,
            ttl_sec=args.ttl,
            purpose=args.purpose,
            leases_file=explicit_leases,
        )
    elif args.cmd == "release":
        rc, payload = release_lock(
            lock_dir,
            args.resource,
            owner=args.owner,
            force=args.force,
            leases_file=explicit_leases,
        )
    elif args.cmd == "status":
        rc, payload = status_locks(lock_dir, resource=args.resource, leases_file=explicit_leases)
    elif args.cmd == "lease-acquire":
        rc, payload = acquire_lease(
            leases_file,
            owner_conv_id=args.owner,
            resources=args.resource,
            paths=args.path,
            scope=args.scope,
            role=args.role,
            purpose=args.purpose,
            ttl_sec=args.ttl,
            lease_id=args.lease_id,
            repo_root=repo_root,
        )
    elif args.cmd == "lease-release":
        rc, payload = release_lease(
            leases_file,
            owner_conv_id=args.owner,
            lease_id=args.lease_id,
            resources=args.resource,
            paths=args.path,
            force=args.force,
            repo_root=repo_root,
        )
    elif args.cmd == "lease-status":
        rc, payload = status_leases(leases_file, include_expired=args.include_expired)
    elif args.cmd == "lease-check":
        hit = check_path_collision(leases_file, args.target_path, args.conv_id, repo_root=repo_root)
        rc = 2 if hit is not None else 0
        payload = {"ok": hit is None, "collision": hit}
    else:
        rc, payload = 2, {"ok": False, "error": f"Unknown command: {args.cmd}"}

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        if args.cmd == "status":
            for r, info in payload.get("resources", {}).items():
                print(f"{r:16s} {info['state']:13s} owner={info['owner'] or '-'} ttl={info['ttl_remaining_sec']}s {info['purpose']}")
        elif args.cmd == "lease-status":
            print(f"LEASES active={payload['active_count']} expired={payload['expired_count']} ({payload['leases_file']})")
            for item in payload.get("active_leases", []):
                print(
                    f"  {item['lease_id']} [{item.get('kind')}] owner={item.get('owner_conv_id')} "
                    f"ttl={item['ttl_remaining_sec']}s paths={item.get('paths') or []}"
                )
        else:
            print(json.dumps(payload))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
