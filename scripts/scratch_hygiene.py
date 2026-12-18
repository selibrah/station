#!/usr/bin/env python3
"""
scratch_hygiene.py — Station Memory OS P2 Automated Scratch Hygiene ($0.00, 0 daemons).

Implements safe, manifest-logged Hot/Warm/Cold TTL retention for scratch/, verified
cold archiving of scratch/m41a/, and dependency-audited duplicate APK reclamation:
  - Default mode is --dry-run (safe preview; modifies 0 files).
  - Explicit --apply executes approved reclaim/archive operations and writes a
    machine-readable SHA-256 manifest to scratch/scratch_hygiene_manifest_<YYYYMMDD>.json.
  - Protected shield NEVER touches backups (hooks_backup_*, emem_backup_*),
    receipts (memory_*, fp_*, ceo_*, company_os*, ready_inventory_pool.json,
    scratch_hygiene_manifest*), live schedules (live_*), refinery_locks/, or
    any non-APK/non-m41a file created/modified within the Hot TTL (default 72h).
  - APK Safety Lock: Scans all active repo code/scripts/configs (.py, .sh, .json,
    .yaml, .yml, .mjs, .js, .ts, .kt, .kts, .swift, .plist, Makefile,
    deploy_fleet_safe.py, apps/node-control/, scripts/) BEFORE touching any APK
    in scratch/. NEVER deletes any APK referenced by active code/scripts or any
    APK outside scratch/.
"""
from __future__ import annotations

import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_HOT_HOURS = 72.0
DEFAULT_WARM_DAYS = 14.0

# Top-level names or glob patterns inside scratch/ that are ALWAYS protected.
PROTECTED_TOP_PATTERNS: tuple[str, ...] = (
    "hooks_backup_*",
    "emem_backup_*",
    "memory_*",
    "fp_*",
    "ceo_*",
    "live_*",
    "company_os*",
    "refinery_locks",
    "ready_inventory_pool.json",
    "scratch_hygiene_manifest*",
    "_archive",
)

ACTIVE_CODE_EXTS = frozenset(
    {
        ".py",
        ".sh",
        ".bash",
        ".zsh",
        ".json",
        ".jsonl",
        ".yaml",
        ".yml",
        ".toml",
        ".mjs",
        ".js",
        ".ts",
        ".tsx",
        ".kt",
        ".kts",
        ".swift",
        ".plist",
        ".cfg",
        ".ini",
    }
)
PROSE_EXTS = frozenset({".md", ".txt", ".rst"})
SPECIAL_FILENAMES = frozenset({"Makefile", "Dockerfile", "pre-commit"})
SKIP_SCAN_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "build",
        "target",
        ".gradle",
        "__pycache__",
        "outputs",
        ".pytest_cache",
        ".mypy_cache",
        "scratch",
        "docs",
    }
)

# Files that deliberately reference "m41a" ONLY as a fail-closed refusal guard
# or hygiene scanner (zero live or fallback data loaders allowed here).
M41A_NON_REQUIRED_ALLOWLIST = frozenset(
    {
        "scripts/scratch_hygiene.py",
        "scripts/compile_world_state.py",
        "scripts/company_os_gate.py",
    }
)

_M41A_CODE_EXTS = frozenset({".py", ".sh", ".bash", ".zsh", ".mjs", ".js", ".ts"})


def _iso_utc(ts: float | None = None) -> str:
    val = time.time() if ts is None else float(ts)
    return datetime.datetime.fromtimestamp(val, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _date_tag(ts: float | None = None) -> str:
    val = time.time() if ts is None else float(ts)
    return datetime.datetime.fromtimestamp(val, tz=datetime.timezone.utc).strftime("%Y%m%d")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def is_protected_path(rel_under_scratch: str) -> tuple[bool, str]:
    """Return (True, matched_pattern) if a scratch-relative POSIX path is permanently shielded."""
    norm = rel_under_scratch.replace("\\", "/").lstrip("/")
    if not norm:
        return True, "scratch_root"
    top = norm.split("/", 1)[0]
    for pat in PROTECTED_TOP_PATTERNS:
        if fnmatch.fnmatch(top, pat) or fnmatch.fnmatch(norm, pat):
            return True, pat
    return False, ""


def measure_dir_usage(root: Path) -> tuple[int, int]:
    """Return (file_count, total_bytes) for regular non-symlink files strictly inside root."""
    if root.is_symlink() or not root.is_dir():
        return 0, 0
    file_count = 0
    total_bytes = 0
    for cur, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [
            d
            for d in dirs
            if not (Path(cur) / d).is_symlink() and _is_strictly_inside(Path(cur) / d, root)
        ]
        for fname in files:
            p = Path(cur) / fname
            try:
                st = p.lstat()
            except OSError:
                continue
            if os.path.islink(p) or not _is_strictly_inside(p, root):
                continue
            file_count += 1
            total_bytes += int(st.st_size)
    return file_count, total_bytes


def _is_strictly_inside(candidate: Path, parent: Path) -> bool:
    try:
        candidate.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _has_symlink_component(candidate: Path, boundary: Path) -> bool:
    """Return True if boundary, candidate, or any path segment between them is a symlink."""
    if boundary.is_symlink():
        return True
    try:
        rel = candidate.relative_to(boundary)
    except ValueError:
        return candidate.is_symlink() or not _is_strictly_inside(candidate, boundary)
    cur = boundary
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def scan_apk_references(
    repo_root: Path,
    apk_paths: list[Path],
) -> dict[str, dict[str, Any]]:
    """
    Scan the entire repository (outside scratch/) for references to each candidate APK.

    Distinguishes:
      - active_code_refs: references in .py/.sh/.json/.yaml/.yml/.mjs/.js/.ts/.kt/.swift/.plist/Makefile
        (HARD BLOCK against deletion!)
      - prose_refs: mentions in .md/.txt documentation receipts (logged for audit transparency)
    """
    scratch_dir = repo_root / "scratch"
    needles: dict[str, tuple[str, str]] = {}
    results: dict[str, dict[str, Any]] = {}
    for apk in apk_paths:
        rel = apk.relative_to(repo_root).as_posix()
        needles[rel] = (apk.name, rel)
        results[rel] = {
            "path": rel,
            "basename": apk.name,
            "active_code_refs": [],
            "prose_refs": [],
            "scanned_code_files": 0,
            "scanned_prose_files": 0,
        }

    if not needles:
        return results

    scanned_code = 0
    scanned_prose = 0

    for cur, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d not in SKIP_SCAN_DIRS]
        for fname in files:
            ext = Path(fname).suffix.lower()
            is_code = ext in ACTIVE_CODE_EXTS or fname in SPECIAL_FILENAMES
            is_prose = ext in PROSE_EXTS
            if not (is_code or is_prose):
                continue
            fpath = Path(cur) / fname
            if _is_strictly_inside(fpath, scratch_dir):
                continue
            try:
                if fpath.stat().st_size > 2_000_000:
                    continue
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            if is_code:
                scanned_code += 1
            else:
                scanned_prose += 1

            # Fast pre-filter before per-APK line scan
            if ".apk" not in text.lower() and not any(bn in text for bn, _ in needles.values()):
                continue

            rel_file = fpath.relative_to(repo_root).as_posix()
            lines = text.splitlines()
            for rel_apk, (basename, rel_path) in needles.items():
                if basename not in text and rel_path not in text:
                    continue
                bucket = "active_code_refs" if is_code else "prose_refs"
                for idx, line in enumerate(lines, 1):
                    if basename in line or rel_path in line:
                        results[rel_apk][bucket].append(f"{rel_file}:{idx}: {line.strip()[:140]}")

    for info in results.values():
        info["scanned_code_files"] = scanned_code
        info["scanned_prose_files"] = scanned_prose
    return results


def scan_m41a_active_loaders(repo_root: Path) -> dict[str, Any]:
    """
    Audit active code files across repo_root for references to scratch/m41a.
    Returns blocking_loaders (active scripts requiring scratch/m41a) vs
    non_required_mentions (refusal guards / tests / archive tools).
    """
    blocking: list[dict[str, Any]] = []
    non_required: list[str] = []
    rx = re.compile(r"""(?:scratch[/\\]m41a|["']m41a["'])""", re.IGNORECASE)
    scanned = 0

    for cur, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d not in SKIP_SCAN_DIRS and d not in ("tests", "evals")]
        for fname in files:
            ext = Path(fname).suffix.lower()
            if ext not in _M41A_CODE_EXTS:
                continue
            fpath = Path(cur) / fname
            rel_file = fpath.relative_to(repo_root).as_posix()
            if "/tests/" in f"/{rel_file}":
                continue
            try:
                if fpath.stat().st_size > 2_000_000:
                    continue
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            scanned += 1
            if "m41a" not in text.lower():
                continue

            matched_lines: list[str] = []
            for idx, line in enumerate(text.splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith("#") or stripped.startswith("//"):
                    continue
                if rx.search(stripped):
                    matched_lines.append(f"L{idx}: {stripped[:120]}")
            if not matched_lines:
                continue
            if rel_file in M41A_NON_REQUIRED_ALLOWLIST:
                non_required.append(rel_file)
            else:
                blocking.append({"file": rel_file, "lines": matched_lines})

    return {
        "scanned_code_files": scanned,
        "blocking_loaders": blocking,
        "blocking_count": len(blocking),
        "non_required_guards_or_legacy": sorted(set(non_required)),
    }


def archive_paths_tar_gz(
    repo_root: Path,
    file_paths: list[Path],
    archive_path: Path,
    *,
    allowed_root: Path | None = None,
) -> dict[str, Any]:
    """
    Atomically pack file_paths into a gzip tar archive and verify every member before returning.
    Refuses symlinks and any path resolving outside allowed_root (default: repo_root).
    """
    repo_root = repo_root.resolve()
    boundary_root = (allowed_root if allowed_root is not None else repo_root).resolve()
    inventory: list[dict[str, Any]] = []
    total_uncompressed = 0
    for fp in sorted(file_paths):
        if (
            fp.is_symlink()
            or _has_symlink_component(fp, boundary_root)
            or not _is_strictly_inside(fp, boundary_root)
            or not _is_strictly_inside(fp, repo_root)
            or not fp.is_file()
        ):
            continue
        rel = fp.resolve().relative_to(repo_root).as_posix()
        sz = fp.stat().st_size
        inventory.append({"path": rel, "bytes": sz, "sha256": _sha256_file(fp)})
        total_uncompressed += sz

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{archive_path.name}.", suffix=".tmp", dir=str(archive_path.parent))
    os.close(fd)
    try:
        with tarfile.open(tmp_name, "w:gz", dereference=False) as tf:
            for item in inventory:
                full = repo_root / item["path"]
                if (
                    full.is_symlink()
                    or _has_symlink_component(full, boundary_root)
                    or not _is_strictly_inside(full, boundary_root)
                ):
                    raise ValueError(f"Refusing to archive symlink or out-of-bounds path: {item['path']}")
                tf.add(full, arcname=item["path"], recursive=False)
        # Verify archive integrity BEFORE replacing destination
        verified_count = 0
        verified_bytes = 0
        with tarfile.open(tmp_name, "r:gz") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk():
                    raise RuntimeError(f"Unexpected symlink/hardlink member in archive: {member.name}")
                if member.isfile():
                    verified_count += 1
                    verified_bytes += member.size
        if verified_count != len(inventory) or verified_bytes != total_uncompressed:
            raise RuntimeError(
                f"Archive verification mismatch: expected ({len(inventory)}, {total_uncompressed}B), "
                f"got ({verified_count}, {verified_bytes}B)"
            )
        os.replace(tmp_name, archive_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    return {
        "archive_path": archive_path.relative_to(repo_root).as_posix()
        if _is_strictly_inside(archive_path, repo_root)
        else str(archive_path),
        "archive_sha256": _sha256_file(archive_path),
        "compressed_bytes": archive_path.stat().st_size,
        "uncompressed_bytes": total_uncompressed,
        "file_count": len(inventory),
        "verified": True,
        "files": inventory,
    }


def _prune_empty_dirs(root: Path, scratch_root: Path) -> int:
    removed = 0
    if root.is_symlink() or not root.is_dir():
        return 0
    for cur, _dirs, _files in os.walk(root, topdown=False, followlinks=False):
        p = Path(cur)
        if p.is_symlink() or _has_symlink_component(p, scratch_root) or not _is_strictly_inside(p, scratch_root):
            continue
        if p.resolve() == scratch_root.resolve():
            continue
        rel = p.relative_to(scratch_root).as_posix()
        prot, _ = is_protected_path(rel)
        if prot:
            continue
        try:
            if not any(p.iterdir()):
                p.rmdir()
                removed += 1
        except OSError:
            pass
    return removed


def run_scratch_hygiene(
    repo_root: Path = DEFAULT_REPO_ROOT,
    *,
    apply: bool = False,
    hot_hours: float = DEFAULT_HOT_HOURS,
    warm_days: float = DEFAULT_WARM_DAYS,
    archive_dir: Path | None = None,
    manifest_path: Path | None = None,
    now_ts: float | None = None,
    reclaim_apks: bool = True,
    archive_m41a: bool = True,
) -> dict[str, Any]:
    """Execute dry-run preview or explicit apply of Station scratch hygiene."""
    repo_root = repo_root.resolve()
    scratch_dir = repo_root / "scratch"
    now = time.time() if now_ts is None else float(now_ts)
    dtag = _date_tag(now)
    cold_archive_root = (archive_dir or (repo_root / "docs" / "archive" / "scratch_hygiene")).resolve()
    out_manifest = (
        manifest_path
        if manifest_path is not None
        else (scratch_dir / f"scratch_hygiene_manifest_{dtag}.json")
    )

    before_files, before_bytes = measure_dir_usage(scratch_dir)
    hot_cutoff_s = float(hot_hours) * 3600.0
    warm_cutoff_s = float(warm_days) * 86400.0

    report: dict[str, Any] = {
        "schema_version": "scratch_hygiene.v1",
        "as_of_utc": _iso_utc(now),
        "ttl_s": 86400,
        "mode": "apply" if apply else "dry_run",
        "repo_root": str(repo_root),
        "policy": {
            "hot_hours": hot_hours,
            "warm_days": warm_days,
            "protected_top_patterns": list(PROTECTED_TOP_PATTERNS),
        },
        "before": {
            "files": before_files,
            "bytes": before_bytes,
            "mib": round(before_bytes / 1048576.0, 2),
            "mb_decimal": round(before_bytes / 1_000_000.0, 2),
        },
        "apk_reclaim": {
            "enabled": reclaim_apks,
            "candidates_found": 0,
            "reclaimed": [],
            "skipped_referenced": [],
            "skipped_protected": [],
            "reclaimed_bytes": 0,
        },
        "m41a_archive": {
            "enabled": archive_m41a,
            "present": False,
            "loader_audit": {},
            "status": "ABSENT",
            "reclaimed_bytes": 0,
        },
        "ttl_retention": {
            "hot_kept_files": 0,
            "protected_kept_files": 0,
            "warm_candidates": [],
            "warm_archive": None,
            "warm_reclaimed_bytes": 0,
            "cold_pruned": [],
            "cold_reclaimed_bytes": 0,
            "empty_dirs_removed": 0,
        },
        "manifest_path": None,
        "errors": [],
    }

    if scratch_dir.is_symlink():
        report["errors"].append(
            "SCRATCH_DIR_IS_SYMLINK: scratch/ is a symlink; refusing traversal, archiving, or deletion"
        )
        report["after"] = dict(report["before"])
        report["reclaimed_bytes"] = 0
        report["reclaimed_mib"] = 0.0
        report["reclaimed_mb_decimal"] = 0.0
        report["ok"] = False
        return report

    if not scratch_dir.is_dir():
        report["after"] = dict(report["before"])
        report["reclaimed_bytes"] = 0
        report["reclaimed_mib"] = 0.0
        report["reclaimed_mb_decimal"] = 0.0
        report["ok"] = True
        return report

    handled_paths: set[Path] = set()

    # 1. Dependency-verified duplicate APK reclamation (strictly inside scratch/)
    if reclaim_apks:
        apk_candidates: list[Path] = []
        for cur, dirs, files in os.walk(scratch_dir, followlinks=False):
            dirs[:] = [
                d
                for d in dirs
                if not (Path(cur) / d).is_symlink() and _is_strictly_inside(Path(cur) / d, scratch_dir)
            ]
            for fname in sorted(files):
                if fname.lower().endswith(".apk"):
                    p = Path(cur) / fname
                    if (
                        not p.is_symlink()
                        and not _has_symlink_component(p, scratch_dir)
                        and _is_strictly_inside(p, scratch_dir)
                    ):
                        apk_candidates.append(p)
        report["apk_reclaim"]["candidates_found"] = len(apk_candidates)
        ref_map = scan_apk_references(repo_root, apk_candidates)

        for apk in sorted(apk_candidates):
            rel_under = apk.relative_to(scratch_dir).as_posix()
            rel_repo = apk.relative_to(repo_root).as_posix()
            prot, pat = is_protected_path(rel_under)
            ref_info = ref_map.get(rel_repo, {})
            sz = apk.stat().st_size
            sha = _sha256_file(apk)

            if prot:
                report["apk_reclaim"]["skipped_protected"].append(
                    {"path": rel_repo, "bytes": sz, "sha256": sha, "protected_pattern": pat}
                )
                handled_paths.add(apk.resolve())
                continue

            if ref_info.get("active_code_refs"):
                report["apk_reclaim"]["skipped_referenced"].append(
                    {
                        "path": rel_repo,
                        "bytes": sz,
                        "sha256": sha,
                        "active_code_refs": ref_info["active_code_refs"],
                    }
                )
                handled_paths.add(apk.resolve())
                continue

            entry = {
                "path": rel_repo,
                "bytes": sz,
                "mib": round(sz / 1048576.0, 2),
                "sha256": sha,
                "active_code_refs_count": 0,
                "scanned_code_files": ref_info.get("scanned_code_files", 0),
                "prose_refs": ref_info.get("prose_refs", []),
                "action": "RECLAIMED" if apply else "WOULD_RECLAIM",
            }
            if apply:
                apk.unlink()
            report["apk_reclaim"]["reclaimed"].append(entry)
            report["apk_reclaim"]["reclaimed_bytes"] += sz
            handled_paths.add(apk.resolve())

    # 2. Safe cold archiving of scratch/m41a/ (ONLY when non-symlink, contained, and 0 active loaders)
    m41a_dir = scratch_dir / "m41a"
    skip_m41a_in_ttl = False
    if archive_m41a and (m41a_dir.is_symlink() or m41a_dir.is_dir()):
        report["m41a_archive"]["present"] = True
        if m41a_dir.is_symlink() or _has_symlink_component(m41a_dir, scratch_dir) or not _is_strictly_inside(m41a_dir, scratch_dir):
            skip_m41a_in_ttl = True
            report["m41a_archive"]["status"] = "SKIPPED_SYMLINK"
            report["m41a_archive"]["skipped_reason"] = "m41a_is_symlink_or_escapes_scratch"
            report["errors"].append(
                "M41A_SYMLINK_REFUSED: scratch/m41a is a symlink or resolves outside scratch/; refusing archive and rmtree"
            )
        else:
            escaped_symlinks: list[str] = []
            m41a_files: list[Path] = []
            for cur, dirs, files in os.walk(m41a_dir, followlinks=False):
                safe_dirs: list[str] = []
                for d in sorted(dirs):
                    dp = Path(cur) / d
                    if dp.is_symlink() or not _is_strictly_inside(dp, scratch_dir):
                        if not _is_strictly_inside(dp, scratch_dir) or dp.is_symlink():
                            escaped_symlinks.append(dp.relative_to(repo_root).as_posix())
                        continue
                    safe_dirs.append(d)
                dirs[:] = safe_dirs
                for fname in sorted(files):
                    fp = Path(cur) / fname
                    if fp.is_symlink():
                        if not _is_strictly_inside(fp, scratch_dir):
                            escaped_symlinks.append(fp.relative_to(repo_root).as_posix())
                        continue
                    if _has_symlink_component(fp, scratch_dir) or not _is_strictly_inside(fp, scratch_dir):
                        escaped_symlinks.append(fp.relative_to(repo_root).as_posix())
                        continue
                    m41a_files.append(fp)

            for p in m41a_files:
                handled_paths.add(p.resolve())

            if escaped_symlinks:
                skip_m41a_in_ttl = True
                report["m41a_archive"]["status"] = "SKIPPED_SYMLINK"
                report["m41a_archive"]["skipped_reason"] = "m41a_contains_escaping_symlink"
                report["m41a_archive"]["escaped_symlinks"] = escaped_symlinks
                report["errors"].append(
                    f"M41A_SYMLINK_REFUSED: scratch/m41a contains symlink(s) escaping scratch/: {escaped_symlinks}"
                )
            else:
                loader_audit = scan_m41a_active_loaders(repo_root)
                report["m41a_archive"]["loader_audit"] = loader_audit
                m41a_bytes = sum(p.stat().st_size for p in m41a_files if p.is_file())

                if loader_audit["blocking_count"] > 0:
                    skip_m41a_in_ttl = True
                    report["m41a_archive"]["status"] = "BLOCKED_ACTIVE_LOADERS"
                    report["errors"].append(
                        f"Refused to archive scratch/m41a/: {loader_audit['blocking_count']} active code loader(s) still reference it"
                    )
                else:
                    tar_dest = cold_archive_root / "scratch_m41a_20261216.tar.gz"
                    if apply:
                        arch_meta = archive_paths_tar_gz(repo_root, m41a_files, tar_dest, allowed_root=scratch_dir)
                        if m41a_dir.is_symlink() or not _is_strictly_inside(m41a_dir, scratch_dir):
                            raise RuntimeError("Refusing shutil.rmtree on symlinked/out-of-bounds scratch/m41a")
                        shutil.rmtree(m41a_dir)
                        report["m41a_archive"].update(
                            {
                                "status": "ARCHIVED_AND_REMOVED",
                                "reclaimed_bytes": m41a_bytes,
                                "archive": arch_meta,
                            }
                        )
                    else:
                        report["m41a_archive"].update(
                            {
                                "status": "WOULD_ARCHIVE",
                                "file_count": len(m41a_files),
                                "reclaimed_bytes": m41a_bytes,
                                "target_archive": tar_dest.relative_to(repo_root).as_posix()
                                if _is_strictly_inside(tar_dest, repo_root)
                                else str(tar_dest),
                            }
                        )

    # 3. Hot / Warm / Cold TTL retention for remaining scratch/ items
    warm_paths: list[Path] = []
    for cur, dirs, files in os.walk(scratch_dir, followlinks=False):
        cur_p = Path(cur)
        safe_ttl_dirs: list[str] = []
        for d in sorted(dirs):
            dp = cur_p / d
            if skip_m41a_in_ttl and dp == m41a_dir:
                continue
            if dp.is_symlink() or _has_symlink_component(dp, scratch_dir) or not _is_strictly_inside(dp, scratch_dir):
                continue
            safe_ttl_dirs.append(d)
        dirs[:] = safe_ttl_dirs
        for fname in sorted(files):
            p = cur_p / fname
            if (
                p.is_symlink()
                or _has_symlink_component(p, scratch_dir)
                or not _is_strictly_inside(p, scratch_dir)
                or not p.is_file()
            ):
                continue
            if p.resolve() in handled_paths:
                continue
            rel_under = p.relative_to(scratch_dir).as_posix()
            prot, _pat = is_protected_path(rel_under)
            if prot:
                report["ttl_retention"]["protected_kept_files"] += 1
                continue
            try:
                st = p.lstat()
            except OSError:
                continue
            age_s = max(0.0, now - float(st.st_mtime))
            if age_s <= hot_cutoff_s:
                report["ttl_retention"]["hot_kept_files"] += 1
                continue
            rel_repo = p.relative_to(repo_root).as_posix()
            sz = int(st.st_size)
            if age_s <= warm_cutoff_s:
                warm_paths.append(p)
                report["ttl_retention"]["warm_candidates"].append(
                    {"path": rel_repo, "bytes": sz, "age_hours": round(age_s / 3600.0, 1)}
                )
            else:
                sha = _sha256_file(p)
                if apply:
                    p.unlink()
                report["ttl_retention"]["cold_pruned"].append(
                    {
                        "path": rel_repo,
                        "bytes": sz,
                        "age_days": round(age_s / 86400.0, 1),
                        "sha256": sha,
                        "action": "PRUNED" if apply else "WOULD_PRUNE",
                    }
                )
                report["ttl_retention"]["cold_reclaimed_bytes"] += sz

    if warm_paths:
        warm_bytes = sum(p.stat().st_size for p in warm_paths if p.is_file())
        warm_dest = cold_archive_root / f"scratch_warm_{dtag}.tar.gz"
        if warm_dest.exists():
            warm_dest = cold_archive_root / f"scratch_warm_{dtag}_{int(now)}.tar.gz"
        if apply:
            warm_meta = archive_paths_tar_gz(repo_root, warm_paths, warm_dest, allowed_root=scratch_dir)
            for p in warm_paths:
                if not p.is_symlink() and _is_strictly_inside(p, scratch_dir) and p.is_file():
                    p.unlink()
            report["ttl_retention"]["warm_archive"] = warm_meta
            report["ttl_retention"]["warm_reclaimed_bytes"] = warm_bytes
        else:
            report["ttl_retention"]["warm_archive"] = {
                "target_archive": warm_dest.relative_to(repo_root).as_posix()
                if _is_strictly_inside(warm_dest, repo_root)
                else str(warm_dest),
                "file_count": len(warm_paths),
                "uncompressed_bytes": warm_bytes,
                "action": "WOULD_ARCHIVE",
            }
            report["ttl_retention"]["warm_reclaimed_bytes"] = warm_bytes

    if apply:
        report["ttl_retention"]["empty_dirs_removed"] = _prune_empty_dirs(scratch_dir, scratch_dir)

    after_files, after_bytes = measure_dir_usage(scratch_dir)
    planned_reclaim = (
        report["apk_reclaim"]["reclaimed_bytes"]
        + report["m41a_archive"]["reclaimed_bytes"]
        + report["ttl_retention"]["warm_reclaimed_bytes"]
        + report["ttl_retention"]["cold_reclaimed_bytes"]
    )
    actual_reclaim = max(0, before_bytes - after_bytes) if apply else planned_reclaim

    report["after"] = {
        "files": after_files,
        "bytes": after_bytes,
        "mib": round(after_bytes / 1048576.0, 2),
        "mb_decimal": round(after_bytes / 1_000_000.0, 2),
    }
    report["reclaimed_bytes"] = actual_reclaim
    report["reclaimed_mib"] = round(actual_reclaim / 1048576.0, 2)
    report["reclaimed_mb_decimal"] = round(actual_reclaim / 1_000_000.0, 2)
    report["ok"] = len(report["errors"]) == 0

    if apply:
        rel_manifest = (
            out_manifest.relative_to(repo_root).as_posix()
            if _is_strictly_inside(out_manifest, repo_root)
            else str(out_manifest)
        )
        report["manifest_path"] = rel_manifest
        _atomic_write_json(out_manifest, report)

    return report


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")
    ap = argparse.ArgumentParser(
        description="Station Memory OS P2 Scratch Hygiene (default: --dry-run preview; pass --apply to execute)"
    )
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--dry-run", action="store_true", help="Safe preview without deleting or moving files (default)")
    ap.add_argument("--apply", action="store_true", help="Execute approved APK reclaim, m41a archive, and TTL hygiene")
    ap.add_argument("--json", action="store_true", help="Emit structured JSON summary")
    ap.add_argument("--hot-hours", type=float, default=DEFAULT_HOT_HOURS)
    ap.add_argument("--warm-days", type=float, default=DEFAULT_WARM_DAYS)
    ap.add_argument("--archive-dir", type=Path, default=None)
    ap.add_argument("--manifest-path", type=Path, default=None)
    ap.add_argument("--no-apk-reclaim", action="store_true")
    ap.add_argument("--no-m41a-archive", action="store_true")
    args = ap.parse_args(argv)

    if args.apply and args.dry_run:
        print("ERROR: --apply and --dry-run are mutually exclusive.", file=sys.stderr)
        return 2

    res = run_scratch_hygiene(
        repo_root=args.repo_root,
        apply=bool(args.apply),
        hot_hours=args.hot_hours,
        warm_days=args.warm_days,
        archive_dir=args.archive_dir,
        manifest_path=args.manifest_path,
        reclaim_apks=not args.no_apk_reclaim,
        archive_m41a=not args.no_m41a_archive,
    )

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        tag = "APPLY" if res["mode"] == "apply" else "DRY_RUN"
        print(
            f"SCRATCH_HYGIENE {tag} | before={res['before']['mib']} MiB ({res['before']['files']} files) "
            f"-> after={res['after']['mib']} MiB ({res['after']['files']} files) | "
            f"reclaimed={res['reclaimed_mib']} MiB ({res['reclaimed_mb_decimal']} MB) | "
            f"apks={len(res['apk_reclaim']['reclaimed'])} skipped_ref={len(res['apk_reclaim']['skipped_referenced'])} | "
            f"m41a={res['m41a_archive']['status']}"
        )
        if res.get("manifest_path"):
            print(f"  manifest: {res['manifest_path']}")
        for err in res.get("errors", []):
            print(f"  ERROR: {err}", file=sys.stderr)
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
