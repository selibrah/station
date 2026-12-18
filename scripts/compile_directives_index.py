#!/usr/bin/env python3
"""
compile_directives_index.py — Tier-0 Deterministic CEO Directives Index Compiler ($0.00, 0 LLM tokens).

Scans ops/ceo_directives/*.md (supporting optional YAML-like frontmatter plus structured markdown headers)
and compiles canonical ops/directives_index.json with active/expired status, timestamps, scopes,
countersign grants, supersedes links, and SHA-256 checksums.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIRECTIVES_REL = Path("ops") / "ceo_directives"
DEFAULT_OUT_REL = Path("ops") / "directives_index.json"

_ISO_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?(?:\s*UTC|Z)\b")
_EXPIRES_LINE_RE = re.compile(
    r"(?im)^\s*(?:-\s*)?\*{0,2}Expires(?:_at_utc)?\s*:?\*{0,2}\s*:?\s*`?(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?(?:\s*UTC|Z)`?",
)
_WINDOW_ARROW_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?(?:\s*UTC|Z)?\s*`?\s*(?:->|→|to)\s*`?"
    r"(?:(\d{4}-\d{2}-\d{2})[T ])?(\d{2}:\d{2})(?::(\d{2}))?(?:\s*UTC|Z)"
)

_SCOPE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ceo", ("ceo command center", "human ceo", "pinned hq", "solo leveling")),
    ("p1", ("p1", "phone #1", "phone1", "sofia", "carlos", "lupita")),
    ("p2", ("p2", "phone #2", "phone2", "marisol", "elena", "hector", "héctor")),
    ("p4", ("p4", "phone #4", "phone4", "ray", "denise", "grace")),
    ("remotion", ("remotion", "universalnativereel")),
    ("flow", ("google flow", "flow audio", "flow prompt", "flow credit", "11,604")),
    ("block7", ("block7", "mbs", "schedul", "pinned comment")),
    ("hq1", ("hq-1", "hq1", "bioplumbingcro", "false-positive council")),
    ("preship_qa", ("preshipmediaqagate", "pre_ship_media_qa_gate")),
    ("bio_plumbing", ("bio_bleed", "bio_plumbing", "bio cta", "bio-150", "linktwin")),
    ("multimodal_audit", ("gemini multimodal", "model eyes", "law c")),
    ("mustapha_150", ("mustapha", "150%", "60% commission", "searching rootation", "buscando rootation")),
    ("mathis_rules", ("mathis", "dollar tree", "way 2", "2g:1s", "l19", "content puzzle")),
)


def _norm_iso(date_str: str, hm_str: str, sec_str: str | None) -> str:
    sec = sec_str if sec_str else "00"
    return f"{date_str}T{hm_str}:{sec}Z"


def _parse_iso_ts(val: str | None) -> float | None:
    if not val or not isinstance(val, str):
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end_idx = None
    for i in range(1, min(len(lines), 60)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}, text
    meta: dict[str, Any] = {}
    for raw in lines[1:end_idx]:
        ln = raw.strip()
        if not ln or ln.startswith("#") or ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        key = k.strip().lower()
        val = v.strip()
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            meta[key] = [x.strip().strip("\"'") for x in inner.split(",") if x.strip()] if inner else []
        elif val.lower() in ("null", "none", "~", ""):
            meta[key] = None
        else:
            meta[key] = val.strip("\"'")
    return meta, "\n".join(lines[end_idx + 1 :])


def _extract_summary(body: str, title: str, fm: dict[str, Any]) -> str:
    if isinstance(fm.get("summary"), str) and fm["summary"].strip():
        return fm["summary"].strip()[:240]
    clean_title = re.sub(r"[`*#]+", "", title).strip()
    # Look for concise scope/basis line if short title alone is terse
    for line in body.splitlines():
        s = line.strip()
        if s.startswith(("- **Scope", "**Window:**", "**Status:**")):
            snippet = re.sub(r"[`*]+", "", s).lstrip("- ").strip()
            combined = f"{clean_title} — {snippet}" if clean_title else snippet
            return combined[:240]
    return clean_title[:240]


def _detect_scopes(text_low: str, fm: dict[str, Any]) -> list[str]:
    if isinstance(fm.get("scopes"), list) and fm["scopes"]:
        return [str(x).strip().lower() for x in fm["scopes"] if str(x).strip()]
    found: list[str] = []
    for scope, needles in _SCOPE_KEYWORDS:
        if any(n in text_low for n in needles):
            found.append(scope)
    return found or ["fleet"]


def _detect_countersign_scopes(text: str, fm: dict[str, Any]) -> list[str]:
    if isinstance(fm.get("countersign_scopes"), list):
        return [str(x).strip() for x in fm["countersign_scopes"] if str(x).strip()]
    grants: list[str] = []
    for line in text.splitlines():
        up = line.upper()
        if "ROOT_COUNTERSIGN=1" in up and "GRANTED" in up:
            if "pre_ship_media_qa_gate.py" in line:
                grants.append("scripts/pre_ship_media_qa_gate.py")
            if "preflight_browser_guard.py" in line:
                grants.append("scripts/preflight_browser_guard.py")
    return sorted(set(grants))


def parse_directive_file(path: Path, repo_root: Path, now_ts: float) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    sha256 = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    fm, body = _parse_frontmatter(raw)
    body_lines = body.splitlines()
    title = ""
    for ln in body_lines:
        if ln.lstrip().startswith("# "):
            title = ln.lstrip()[2:].strip()
            break
    if not title:
        title = path.stem

    issued_at_utc: str | None = fm.get("issued_at_utc") if isinstance(fm.get("issued_at_utc"), str) else None
    expires_at_utc: str | None = fm.get("expires_at_utc") if isinstance(fm.get("expires_at_utc"), str) else None

    # Parse explicit time-boxed window first (e.g. "2026-12-17 17:50 UTC -> 2026-12-17 23:50 UTC")
    if expires_at_utc is None:
        m_win = _WINDOW_ARROW_RE.search(body)
        if m_win:
            d1, hm1, s1, d2, hm2, s2 = m_win.groups()
            if issued_at_utc is None:
                issued_at_utc = _norm_iso(d1, hm1, s1)
            expires_at_utc = _norm_iso(d2 or d1, hm2, s2)
    if expires_at_utc is None:
        m_exp = _EXPIRES_LINE_RE.search(body)
        if m_exp:
            expires_at_utc = _norm_iso(*m_exp.groups())

    if issued_at_utc is None:
        m_iso = _ISO_RE.search(body)
        if m_iso:
            issued_at_utc = _norm_iso(*m_iso.groups())
        else:
            mtime = path.stat().st_mtime
            issued_at_utc = datetime.datetime.fromtimestamp(mtime, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Compute deterministic status against now_ts
    declared_status = str(fm.get("status") or "").strip().upper()
    exp_ts = _parse_iso_ts(expires_at_utc)
    if declared_status in ("REVOKED", "SUPERSEDED", "ARCHIVED"):
        status = declared_status
    elif exp_ts is not None and now_ts >= exp_ts:
        status = "EXPIRED"
    else:
        status = "ACTIVE"

    supersedes = fm.get("supersedes")
    if supersedes is None:
        m_sup = re.search(r"(?im)^\s*(?:-\s*)?\*{0,2}Supersedes\*{0,2}:\s*`?([^\s`]+)`?", body)
        if m_sup and m_sup.group(1).lower() not in ("null", "none", "-"):
            supersedes = m_sup.group(1).strip()

    try:
        rel_path = path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        rel_path = path.as_posix()

    return {
        "id": str(fm.get("id") or path.stem),
        "path": rel_path,
        "title": re.sub(r"[`*]+", "", title).strip(),
        "status": status,
        "issued_at_utc": issued_at_utc,
        "expires_at_utc": expires_at_utc,
        "scopes": _detect_scopes(raw.lower(), fm),
        "countersign_scopes": _detect_countersign_scopes(raw, fm),
        "supersedes": supersedes,
        "sha256": sha256,
        "summary": _extract_summary(body, title, fm),
    }


def compile_directives_index(
    repo_root: Path = DEFAULT_REPO_ROOT,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    now = float(now_ts) if now_ts is not None else time.time()
    directives_dir = repo_root / DEFAULT_DIRECTIVES_REL
    entries: list[dict[str, Any]] = []
    if directives_dir.is_dir():
        for md in sorted(directives_dir.glob("*.md")):
            if md.is_file():
                entries.append(parse_directive_file(md, repo_root, now))

    # Apply supersedes transitions if an ACTIVE directive supersedes an earlier id
    superseded_ids = {
        str(d["supersedes"])
        for d in entries
        if d.get("status") == "ACTIVE" and d.get("supersedes")
    }
    for d in entries:
        if d["id"] in superseded_ids and d["status"] == "ACTIVE":
            d["status"] = "SUPERSEDED"

    active_ids = [d["id"] for d in entries if d["status"] == "ACTIVE"]
    expired_ids = [d["id"] for d in entries if d["status"] == "EXPIRED"]

    return {
        "schema_version": "1.0.0",
        "compiled_at_utc": datetime.datetime.fromtimestamp(now, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "directives_count": len(entries),
        "active_count": len(active_ids),
        "expired_count": len(expired_ids),
        "active_ids": active_ids,
        "expired_ids": expired_ids,
        "directives": entries,
    }


def evaluate_directives_index_live(index_payload: dict[str, Any], *, now_ts: float | None = None) -> dict[str, Any]:
    """Re-evaluate directive expiry dynamically against now_ts so stale disk snapshots never report expired directives ACTIVE."""
    now = float(now_ts) if now_ts is not None else time.time()
    out = json.loads(json.dumps(index_payload))
    raw_dirs = out.get("directives") if isinstance(out.get("directives"), list) else []
    for d in raw_dirs:
        if not isinstance(d, dict):
            continue
        status = str(d.get("status") or "").strip().upper()
        exp_ts = _parse_iso_ts(d.get("expires_at_utc"))
        if status == "ACTIVE" and exp_ts is not None and now >= exp_ts:
            d["status"] = "EXPIRED"
    active_ids = [str(d["id"]) for d in raw_dirs if isinstance(d, dict) and d.get("id") and str(d.get("status") or "").upper() == "ACTIVE"]
    expired_ids = [str(d["id"]) for d in raw_dirs if isinstance(d, dict) and d.get("id") and str(d.get("status") or "").upper() == "EXPIRED"]
    out["directives_count"] = len(raw_dirs)
    out["active_count"] = len(active_ids)
    out["expired_count"] = len(expired_ids)
    out["active_ids"] = active_ids
    out["expired_ids"] = expired_ids
    return out


def load_live_directives_index(
    repo_root: Path = DEFAULT_REPO_ROOT,
    *,
    now_ts: float | None = None,
    refresh_disk: bool = False,
) -> dict[str, Any]:
    """Load ops/directives_index.json with live expiry evaluation (optionally refreshing stale disk file)."""
    now = float(now_ts) if now_ts is not None else time.time()
    idx_path = repo_root / DEFAULT_OUT_REL
    directives_dir = repo_root / DEFAULT_DIRECTIVES_REL
    if directives_dir.is_dir() and any(directives_dir.glob("*.md")):
        compiled = compile_directives_index(repo_root=repo_root, now_ts=now)
        if refresh_disk:
            try:
                existing = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.is_file() else {}
            except Exception:
                existing = {}
            if (
                existing.get("active_ids") != compiled.get("active_ids")
                or existing.get("expired_count") != compiled.get("expired_count")
                or existing.get("directives_count") != compiled.get("directives_count")
            ):
                try:
                    write_atomic_json(idx_path, compiled)
                except OSError:
                    pass
        return compiled
    if idx_path.is_file():
        try:
            raw = json.loads(idx_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return evaluate_directives_index_live(raw, now_ts=now)
        except Exception:
            pass
    return compile_directives_index(repo_root=repo_root, now_ts=now)


def write_atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def main() -> int:
    ap = argparse.ArgumentParser(description="Compile ops/ceo_directives/*.md into ops/directives_index.json")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--out", type=Path, default=None, help="Output JSON path (default: ops/directives_index.json)")
    ap.add_argument("--now-ts", type=float, default=None, help="Override UTC epoch seconds (tests)")
    ap.add_argument("--no-write", action="store_true", help="Do not write output JSON file")
    ap.add_argument("--json", action="store_true", help="Print full JSON to stdout")
    args = ap.parse_args()

    repo_root = args.repo_root.resolve()
    idx = compile_directives_index(repo_root=repo_root, now_ts=args.now_ts)
    if not args.no_write:
        out_path = args.out.resolve() if args.out else (repo_root / DEFAULT_OUT_REL)
        write_atomic_json(out_path, idx)
    if args.json:
        print(json.dumps(idx, indent=2, ensure_ascii=False))
    else:
        print(
            f"DIRECTIVES_INDEX OK | total={idx['directives_count']} active={idx['active_count']} "
            f"expired={idx['expired_count']} active_ids={idx['active_ids']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
