#!/usr/bin/env python3
"""
station_mem.py — Station Memory OS v1 Zero-Daemon Local Institutional Ledger ($0.00).

Pure Python stdlib + SQLite WAL/FTS5 + flock:
  - state/decisions.jsonl : Git-tracked append-only source of truth (<1 KB single-line JSON records)
  - state/decisions.tsv   : Auto-materialized TSV view with exact data row-count parity with decisions.jsonl
  - state/ledger.sqlite   : Gitignored SQLite WAL + FTS5 BM25 + event_entities index rebuilt in <50ms

Hard Admission Gate:
  1. len(summary) <= 240 chars (non-empty)
  2. kind in {DECISION, INCIDENT, VERIFIED_SHIP, LOCK_CHANGE, DISCOVERY, DIRECTIVE, REGRESSION, QUARANTINE}
  3. evidence_paths non-empty AND every path exists on disk
  4. VERIFIED_SHIP / LOCK_CHANGE require verifier_conv_id non-empty AND verifier_conv_id != producer_conv_id
  5. Superseded events hidden by default unless --include-superseded
"""
from __future__ import annotations

import argparse
import csv
import datetime
import fcntl
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]

ALLOWED_KINDS = frozenset(
    {
        "DECISION",
        "INCIDENT",
        "VERIFIED_SHIP",
        "LOCK_CHANGE",
        "DISCOVERY",
        "DIRECTIVE",
        "REGRESSION",
        "QUARANTINE",
    }
)
ALLOWED_SEVERITIES = frozenset({"P0", "P1", "P2", "INFO"})
VERIFIER_REQUIRED_KINDS = frozenset({"VERIFIED_SHIP", "LOCK_CHANGE"})
MAX_SUMMARY_CHARS = 240
INVALID_CONV_ID_SENTINELS = frozenset(
    {
        "",
        "unknown",
        "none",
        "null",
        "nil",
        "n/a",
        "na",
        "tbd",
        "undefined",
        "placeholder",
        "-",
        "?",
    }
)


def _is_sentinel_conv_id(val: str | None) -> bool:
    if val is None:
        return True
    norm = val.strip().lower()
    if not norm or norm in INVALID_CONV_ID_SENTINELS:
        return True
    return re.sub(r"\s+", "", norm) in INVALID_CONV_ID_SENTINELS

TSV_COLUMNS = (
    "event_id",
    "ts_utc",
    "kind",
    "severity",
    "entities",
    "scopes",
    "summary",
    "evidence_paths",
    "supersedes_event_id",
    "producer_role",
    "producer_conv_id",
    "verifier_conv_id",
    "verified",
    "ttl_days",
)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")


class LedgerValidationError(ValueError):
    """Raised when an event fails the Hard Ledger Admission Gate."""


def _state_paths(repo_root: Path) -> dict[str, Path]:
    st = repo_root / "state"
    return {
        "state_dir": st,
        "jsonl": st / "decisions.jsonl",
        "tsv": st / "decisions.tsv",
        "sqlite": st / "ledger.sqlite",
        "lock": st / ".ledger.lock",
    }


def _now_utc_iso(now_ts: float | None = None) -> str:
    ts = float(now_ts) if now_ts is not None else time.time()
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve_evidence_path(repo_root: Path, raw_path: str) -> Path:
    p = Path(raw_path)
    return p if p.is_absolute() else (repo_root / p)


def _norm_str_list(val: Any) -> list[str]:
    if isinstance(val, str):
        items = [x.strip() for x in val.split(",") if x.strip()]
    elif isinstance(val, list):
        items = [str(x).strip() for x in val if str(x).strip()]
    else:
        items = []
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        low = it.lower()
        if low not in seen:
            seen.add(low)
            out.append(low)
    return out


def validate_event_record(
    record: dict[str, Any],
    repo_root: Path,
    *,
    check_evidence_exists: bool = True,
) -> dict[str, Any]:
    """Validate and normalize a canonical ledger event against all Hard Admission Gates."""
    if not isinstance(record, dict):
        raise LedgerValidationError("Event record must be a JSON object")

    kind = str(record.get("kind") or "").strip().upper()
    if kind not in ALLOWED_KINDS:
        raise LedgerValidationError(f"Invalid kind '{kind}'; allowed={sorted(ALLOWED_KINDS)}")

    severity = str(record.get("severity") or "INFO").strip().upper()
    if severity not in ALLOWED_SEVERITIES:
        raise LedgerValidationError(f"Invalid severity '{severity}'; allowed={sorted(ALLOWED_SEVERITIES)}")

    summary = " ".join(str(record.get("summary") or "").replace("\t", " ").splitlines()).strip()
    if not summary:
        raise LedgerValidationError("summary must be non-empty")
    if len(summary) > MAX_SUMMARY_CHARS:
        raise LedgerValidationError(f"summary length {len(summary)} exceeds max {MAX_SUMMARY_CHARS} chars")

    raw_ev = record.get("evidence_paths")
    if not isinstance(raw_ev, list) or not raw_ev:
        raise LedgerValidationError("evidence_paths must be a non-empty list")
    evidence_paths: list[str] = []
    for ep in raw_ev:
        s = str(ep).strip()
        if not s:
            raise LedgerValidationError("evidence_paths contains empty path")
        if check_evidence_exists:
            resolved = _resolve_evidence_path(repo_root, s)
            if not resolved.is_file():
                raise LedgerValidationError(f"evidence_path does not exist on disk: {s}")
        evidence_paths.append(s)

    producer_role = str(record.get("producer_role") or "builder").strip().lower()
    producer_raw = record.get("producer_conv_id")
    if not isinstance(producer_raw, str):
        raise LedgerValidationError(
            f"producer_conv_id must be a non-empty, non-sentinel string identifier (got {producer_raw!r})"
        )
    producer_conv_id = producer_raw.strip()
    if _is_sentinel_conv_id(producer_conv_id):
        raise LedgerValidationError(
            f"producer_conv_id must be a non-empty, non-sentinel identifier (got {producer_raw!r})"
        )

    verifier_conv_id_raw = record.get("verifier_conv_id")
    if verifier_conv_id_raw is None:
        verifier_conv_id: str | None = None
    else:
        if not isinstance(verifier_conv_id_raw, str):
            raise LedgerValidationError(
                f"verifier_conv_id must be a non-empty, non-sentinel string identifier when provided (got {verifier_conv_id_raw!r})"
            )
        verifier_conv_id = verifier_conv_id_raw.strip()
        if _is_sentinel_conv_id(verifier_conv_id):
            raise LedgerValidationError(
                f"verifier_conv_id must be a non-empty, non-sentinel identifier when provided (got {verifier_conv_id_raw!r})"
            )

    if kind in VERIFIER_REQUIRED_KINDS:
        if not verifier_conv_id:
            raise LedgerValidationError(
                f"kind={kind} requires non-empty, non-sentinel verifier_conv_id (Builder != Verifier)"
            )

    if verifier_conv_id is not None and verifier_conv_id.lower() == producer_conv_id.lower():
        raise LedgerValidationError(
            f"kind={kind} forbids self-verification (verifier_conv_id == producer_conv_id == {producer_conv_id})"
        )

    ts_utc = str(record.get("ts_utc") or _now_utc_iso()).strip()
    event_id = str(record.get("event_id") or "").strip()
    if not event_id:
        ts_compact = re.sub(r"[^0-9TZ]", "", ts_utc)[:16] or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        digest = hashlib.sha256(f"{ts_utc}|{kind}|{summary}".encode("utf-8")).hexdigest()[:6]
        event_id = f"evt_{ts_compact}_{digest}"

    supersedes_raw = record.get("supersedes_event_id")
    supersedes_event_id = str(supersedes_raw).strip() if supersedes_raw else None

    entities = _norm_str_list(record.get("entities"))
    scopes = _norm_str_list(record.get("scopes"))
    verified = bool(record.get("verified", kind in VERIFIER_REQUIRED_KINDS))
    ttl_days = int(record.get("ttl_days") if record.get("ttl_days") is not None else 90)
    if ttl_days < 1:
        raise LedgerValidationError("ttl_days must be >= 1")

    return {
        "event_id": event_id,
        "ts_utc": ts_utc,
        "kind": kind,
        "severity": severity,
        "entities": entities,
        "scopes": scopes,
        "summary": summary,
        "evidence_paths": evidence_paths,
        "supersedes_event_id": supersedes_event_id,
        "producer_role": producer_role,
        "producer_conv_id": producer_conv_id,
        "verifier_conv_id": verifier_conv_id,
        "verified": verified,
        "ttl_days": ttl_days,
    }


def load_decisions_jsonl(jsonl_path: Path) -> list[dict[str, Any]]:
    if not jsonl_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for lineno, raw in enumerate(jsonl_path.read_text(encoding="utf-8").splitlines(), 1):
        s = raw.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError as exc:
            raise LedgerValidationError(f"{jsonl_path}:{lineno} invalid JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise LedgerValidationError(f"{jsonl_path}:{lineno} must be a JSON object")
        rows.append(obj)
    return rows


def _sanitize_tsv_cell(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, list):
        s = ",".join(str(x) for x in val)
    else:
        s = str(val)
    return s.replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()


def write_decisions_tsv_atomic(tsv_path: Path, records: list[dict[str, Any]]) -> None:
    tsv_path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(TSV_COLUMNS)
    for rec in records:
        writer.writerow([_sanitize_tsv_cell(rec.get(col)) for col in TSV_COLUMNS])
    content = buf.getvalue()
    fd, tmp_name = tempfile.mkstemp(prefix=f".{tsv_path.name}.", suffix=".tmp", dir=str(tsv_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, tsv_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _sqlite_sidecar_paths(db_path: Path) -> tuple[Path, Path, Path]:
    return (
        Path(f"{db_path}-wal"),
        Path(f"{db_path}-shm"),
        Path(f"{db_path}-journal"),
    )


def _unlink_sqlite_files(db_path: Path, *, include_main: bool = True) -> None:
    targets: list[Path] = list(_sqlite_sidecar_paths(db_path))
    if include_main:
        targets.insert(0, db_path)
    for target in targets:
        try:
            target.unlink()
        except FileNotFoundError:
            pass


def _connect_sqlite(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
    except Exception:
        conn.close()
        raise
    return conn


def _connect_sqlite_readonly(db_path: Path) -> sqlite3.Connection:
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
    except Exception:
        conn.close()
        raise
    return conn


def _sqlite_quick_check_ok(conn: sqlite3.Connection) -> tuple[bool, str]:
    rows = conn.execute("PRAGMA quick_check(1);").fetchall()
    if len(rows) == 1 and str(rows[0][0]).lower() == "ok":
        return True, "ok"
    detail = "; ".join(str(r[0]) for r in rows) or "empty quick_check result"
    return False, detail


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            source TEXT NOT NULL DEFAULT 'decision',
            ts_utc TEXT NOT NULL,
            kind TEXT NOT NULL,
            severity TEXT NOT NULL,
            entities_json TEXT NOT NULL,
            scopes_json TEXT NOT NULL,
            summary TEXT NOT NULL,
            evidence_paths_json TEXT NOT NULL,
            supersedes_event_id TEXT,
            producer_role TEXT NOT NULL,
            producer_conv_id TEXT NOT NULL,
            verifier_conv_id TEXT,
            verified INTEGER NOT NULL DEFAULT 0,
            ttl_days INTEGER NOT NULL DEFAULT 90,
            is_superseded INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS event_entities (
            event_id TEXT NOT NULL,
            entity TEXT NOT NULL,
            PRIMARY KEY (event_id, entity)
        );
        CREATE INDEX IF NOT EXISTS idx_event_entities_entity ON event_entities(entity);
        CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts_utc DESC);
        CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);
        CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
            event_id UNINDEXED,
            source UNINDEXED,
            kind,
            severity,
            entities,
            scopes,
            summary,
            content,
            tokenize='unicode61'
        );
        """
    )


def _insert_event_row(conn: sqlite3.Connection, rec: dict[str, Any], *, source: str, is_superseded: int, extra_content: str = "") -> None:
    entities = _norm_str_list(rec.get("entities"))
    scopes = _norm_str_list(rec.get("scopes"))
    ev_paths = rec.get("evidence_paths") if isinstance(rec.get("evidence_paths"), list) else []
    conn.execute(
        """
        INSERT OR REPLACE INTO events (
            event_id, source, ts_utc, kind, severity, entities_json, scopes_json,
            summary, evidence_paths_json, supersedes_event_id, producer_role,
            producer_conv_id, verifier_conv_id, verified, ttl_days, is_superseded
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rec["event_id"],
            source,
            rec["ts_utc"],
            rec["kind"],
            rec["severity"],
            json.dumps(entities, ensure_ascii=False),
            json.dumps(scopes, ensure_ascii=False),
            rec["summary"],
            json.dumps(ev_paths, ensure_ascii=False),
            rec.get("supersedes_event_id"),
            rec.get("producer_role") or "system",
            rec.get("producer_conv_id") or "system",
            rec.get("verifier_conv_id"),
            1 if rec.get("verified") else 0,
            int(rec.get("ttl_days") or 90),
            is_superseded,
        ),
    )
    for ent in entities:
        conn.execute("INSERT OR IGNORE INTO event_entities(event_id, entity) VALUES (?, ?)", (rec["event_id"], ent))
    content_blob = " ".join(
        [
            str(rec.get("event_id") or ""),
            " ".join(str(p) for p in ev_paths),
            extra_content,
        ]
    ).strip()
    conn.execute(
        "INSERT INTO events_fts(event_id, source, kind, severity, entities, scopes, summary, content) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            rec["event_id"],
            source,
            rec["kind"],
            rec["severity"],
            " ".join(entities),
            " ".join(scopes),
            rec["summary"],
            content_blob,
        ),
    )


def _load_gold_records(repo_root: Path) -> list[tuple[dict[str, Any], str]]:
    gp = repo_root / "evals" / "gold.jsonl"
    if not gp.is_file():
        return []
    out: list[tuple[dict[str, Any], str]] = []
    for raw in gp.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            g = json.loads(raw)
        except Exception:
            continue
        if not isinstance(g, dict):
            continue
        gid = str(g.get("id") or "").strip()
        if not gid:
            continue
        summary = str(g.get("title") or g.get("invariant") or g.get("bug") or gid)[:240]
        tags = g.get("tags") if isinstance(g.get("tags"), list) else []
        entities = _norm_str_list([gid, g.get("category") or "", *tags])
        scopes = _norm_str_list([g.get("category") or "gold_eval"])
        rec = {
            "event_id": f"gold:{gid}",
            "ts_utc": str(g.get("created_at_utc") or "2026-12-17T00:00:00Z"),
            "kind": "REGRESSION",
            "severity": str(g.get("severity") or "P0").upper(),
            "entities": entities,
            "scopes": scopes,
            "summary": summary,
            "evidence_paths": ["evals/gold.jsonl"],
            "supersedes_event_id": None,
            "producer_role": "eval",
            "producer_conv_id": "gold_eval",
            "verifier_conv_id": "replay_eval",
            "verified": True,
            "ttl_days": 365,
        }
        extra = " ".join(str(g.get(k) or "") for k in ("invariant", "description", "bug", "symptom", "root_cause"))
        out.append((rec, extra))
    return out


def _load_directive_records(repo_root: Path) -> list[tuple[dict[str, Any], str]]:
    dp = repo_root / "ops" / "directives_index.json"
    if not dp.is_file():
        return []
    try:
        data = json.loads(dp.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = data.get("directives") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out: list[tuple[dict[str, Any], str]] = []
    for d in items:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        did = str(d["id"])
        rec = {
            "event_id": f"dir:{did}",
            "ts_utc": str(d.get("issued_at_utc") or data.get("compiled_at_utc") or "2026-12-17T00:00:00Z"),
            "kind": "DIRECTIVE",
            "severity": "P0",
            "entities": _norm_str_list([did, *(d.get("scopes") or [])]),
            "scopes": _norm_str_list(d.get("scopes") or ["fleet"]),
            "summary": str(d.get("summary") or d.get("title") or did)[:240],
            "evidence_paths": [str(d.get("path") or "ops/directives_index.json")],
            "supersedes_event_id": f"dir:{d['supersedes']}" if d.get("supersedes") else None,
            "producer_role": "ceo",
            "producer_conv_id": "human_ceo",
            "verifier_conv_id": None,
            "verified": True,
            "ttl_days": 365,
        }
        is_inactive = str(d.get("status") or "").upper() in ("EXPIRED", "REVOKED", "SUPERSEDED")
        extra = f"{d.get('title') or ''} status={d.get('status') or ''}"
        out.append((rec, extra + (" [INACTIVE]" if is_inactive else "")))
    return out


def _rebuild_sqlite_unlocked(
    conn: sqlite3.Connection,
    repo_root: Path,
    decisions: list[dict[str, Any]],
) -> tuple[int, int]:
    """Atomically populate SQLite WAL/FTS5 from decisions + gold evals + directives under flock."""
    superseded_ids = {
        str(r["supersedes_event_id"])
        for r in decisions
        if r.get("supersedes_event_id")
    }
    gold_rows = _load_gold_records(repo_root)
    dir_rows = _load_directive_records(repo_root)
    _init_schema(conn)
    conn.execute("BEGIN IMMEDIATE;")
    conn.execute("DELETE FROM events;")
    conn.execute("DELETE FROM event_entities;")
    conn.execute("DELETE FROM events_fts;")
    for rec in decisions:
        is_sup = 1 if rec.get("event_id") in superseded_ids else 0
        _insert_event_row(conn, rec, source="decision", is_superseded=is_sup)
    for rec, extra in gold_rows:
        _insert_event_row(conn, rec, source="gold_eval", is_superseded=0, extra_content=extra)
    for rec, extra in dir_rows:
        is_sup = 1 if "[INACTIVE]" in extra else 0
        _insert_event_row(conn, rec, source="directive", is_superseded=is_sup, extra_content=extra)
    conn.execute("COMMIT;")
    return len(gold_rows), len(dir_rows)


def _build_sqlite_temp_unlocked(
    db_path: Path,
    repo_root: Path,
    decisions: list[dict[str, Any]],
) -> tuple[Path, int, int]:
    """Build and verify a complete SQLite WAL/FTS5 ledger in a sibling temp file (caller holds flock)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{db_path.name}.", suffix=".tmp", dir=str(db_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        conn = _connect_sqlite(tmp_path)
        try:
            gold_count, dir_count = _rebuild_sqlite_unlocked(conn, repo_root, decisions)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            qc_ok, qc_detail = _sqlite_quick_check_ok(conn)
            if not qc_ok:
                raise sqlite3.DatabaseError(f"Freshly built SQLite failed quick_check: {qc_detail}")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
        _unlink_sqlite_files(tmp_path, include_main=False)
        return tmp_path, gold_count, dir_count
    except Exception:
        _unlink_sqlite_files(tmp_path, include_main=True)
        raise


def _install_sqlite_temp_unlocked(tmp_path: Path, db_path: Path) -> None:
    """Atomically replace db_path with a verified temp SQLite DB, removing stale WAL/SHM/journal files."""
    _unlink_sqlite_files(db_path, include_main=False)
    os.replace(tmp_path, db_path)


def _rebuild_sqlite_atomic_unlocked(
    db_path: Path,
    repo_root: Path,
    decisions: list[dict[str, Any]],
) -> tuple[int, int]:
    """Deterministically build SQLite WAL/FTS5 in a temp file and atomically replace db_path under flock."""
    tmp_path, gold_count, dir_count = _build_sqlite_temp_unlocked(db_path, repo_root, decisions)
    try:
        _install_sqlite_temp_unlocked(tmp_path, db_path)
    except Exception:
        _unlink_sqlite_files(tmp_path, include_main=True)
        raise
    return gold_count, dir_count


def _sqlite_needs_rebuild_unlocked(
    db_path: Path,
    repo_root: Path,
    existing_decisions: list[dict[str, Any]],
) -> bool:
    """Return True if derived SQLite is missing, empty, corrupt, non-WAL, drifted, or missing gold/directives."""
    if (not db_path.is_file()) or (db_path.stat().st_size == 0):
        return True
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_sqlite_readonly(db_path)
        jm_row = conn.execute("PRAGMA journal_mode;").fetchone()
        if not jm_row or str(jm_row[0]).lower() != "wal":
            return True
        qc_ok, _ = _sqlite_quick_check_ok(conn)
        if not qc_ok:
            return True
        sqlite_ids = {
            str(r[0])
            for r in conn.execute("SELECT event_id FROM events WHERE source = 'decision'").fetchall()
        }
        existing_ids = {str(e.get("event_id") or "") for e in existing_decisions}
        if sqlite_ids != existing_ids:
            return True
        total_cnt = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        fts_cnt = int(conn.execute("SELECT COUNT(*) FROM events_fts").fetchone()[0])
        if fts_cnt != total_cnt:
            return True
        non_decision_cnt = total_cnt - len(sqlite_ids)
        if non_decision_cnt == 0 and (_load_gold_records(repo_root) or _load_directive_records(repo_root)):
            return True
        return False
    except (sqlite3.Error, OSError):
        return True
    finally:
        if conn is not None:
            conn.close()


def _append_jsonl_line_unlocked(jsonl_path: Path, line: str) -> None:
    needs_leading_nl = False
    if jsonl_path.is_file() and jsonl_path.stat().st_size > 0:
        with open(jsonl_path, "rb") as rfh:
            rfh.seek(-1, os.SEEK_END)
            needs_leading_nl = rfh.read(1) != b"\n"
    with open(jsonl_path, "a", encoding="utf-8") as jfh:
        if needs_leading_nl:
            jfh.write("\n")
        jfh.write(line + "\n")
        jfh.flush()
        os.fsync(jfh.fileno())


def rebuild_ledger(repo_root: Path = DEFAULT_REPO_ROOT) -> dict[str, Any]:
    """Deterministically rebuild state/decisions.tsv and state/ledger.sqlite atomically under flock."""
    t0 = time.perf_counter()
    paths = _state_paths(repo_root)
    paths["state_dir"].mkdir(parents=True, exist_ok=True)
    with open(paths["lock"], "a+", encoding="utf-8") as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            decisions = load_decisions_jsonl(paths["jsonl"])
            write_decisions_tsv_atomic(paths["tsv"], decisions)
            gold_count, dir_count = _rebuild_sqlite_atomic_unlocked(paths["sqlite"], repo_root, decisions)
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ok": True,
        "decisions_count": len(decisions),
        "tsv_data_rows": len(decisions),
        "gold_evals_indexed": gold_count,
        "directives_indexed": dir_count,
        "sqlite_path": str(paths["sqlite"]),
        "elapsed_ms": elapsed_ms,
        "daemons": 0,
    }


def append_decision(repo_root: Path, raw_record: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically append a decision to JSONL + TSV + SQLite WAL/FTS5 under flock."""
    rec = validate_event_record(raw_record, repo_root, check_evidence_exists=True)
    line = json.dumps(rec, separators=(",", ":"), ensure_ascii=False)
    if len(line.encode("utf-8")) > 2048:
        raise LedgerValidationError(f"Serialized JSONL line too large ({len(line.encode('utf-8'))} B > 2048 B)")

    paths = _state_paths(repo_root)
    paths["state_dir"].mkdir(parents=True, exist_ok=True)
    with open(paths["lock"], "a+", encoding="utf-8") as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            existing = load_decisions_jsonl(paths["jsonl"])
            if any(e.get("event_id") == rec["event_id"] for e in existing):
                raise LedgerValidationError(f"Duplicate event_id: {rec['event_id']}")
            all_rows = existing + [rec]
            need_full_rebuild = _sqlite_needs_rebuild_unlocked(paths["sqlite"], repo_root, existing)

            if need_full_rebuild:
                # Stage & verify full replacement SQLite BEFORE mutating canonical JSONL/TSV so
                # corrupt/unreadable derived SQLite never causes split-brain JSONL+TSV mutation.
                tmp_sqlite, _, _ = _build_sqlite_temp_unlocked(paths["sqlite"], repo_root, all_rows)
                try:
                    _append_jsonl_line_unlocked(paths["jsonl"], line)
                    write_decisions_tsv_atomic(paths["tsv"], all_rows)
                    _install_sqlite_temp_unlocked(tmp_sqlite, paths["sqlite"])
                except Exception:
                    _unlink_sqlite_files(tmp_sqlite, include_main=True)
                    raise
            else:
                _append_jsonl_line_unlocked(paths["jsonl"], line)
                write_decisions_tsv_atomic(paths["tsv"], all_rows)

                conn: sqlite3.Connection | None = None
                try:
                    conn = _connect_sqlite(paths["sqlite"])
                    _init_schema(conn)
                    conn.execute("BEGIN IMMEDIATE;")
                    if rec.get("supersedes_event_id"):
                        conn.execute(
                            "UPDATE events SET is_superseded = 1 WHERE event_id = ?",
                            (rec["supersedes_event_id"],),
                        )
                    _insert_event_row(conn, rec, source="decision", is_superseded=0)
                    conn.execute("COMMIT;")
                except sqlite3.Error:
                    if conn is not None:
                        try:
                            if conn.in_transaction:
                                conn.execute("ROLLBACK;")
                        except sqlite3.Error:
                            pass
                        conn.close()
                        conn = None
                    _rebuild_sqlite_atomic_unlocked(paths["sqlite"], repo_root, all_rows)
                except Exception:
                    if conn is not None and conn.in_transaction:
                        conn.execute("ROLLBACK;")
                    raise
                finally:
                    if conn is not None:
                        conn.close()
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)
    return rec


def _row_to_dict(row: tuple[Any, ...], score: float | None = None) -> dict[str, Any]:
    out = {
        "event_id": row[0],
        "source": row[1],
        "ts_utc": row[2],
        "kind": row[3],
        "severity": row[4],
        "entities": json.loads(row[5]),
        "scopes": json.loads(row[6]),
        "summary": row[7],
        "evidence_paths": json.loads(row[8]),
        "supersedes_event_id": row[9],
        "producer_role": row[10],
        "producer_conv_id": row[11],
        "verifier_conv_id": row[12],
        "verified": bool(row[13]),
        "ttl_days": int(row[14]),
        "is_superseded": bool(row[15]),
    }
    if score is not None:
        out["bm25_score"] = round(float(score), 4)
    return out


def _build_fts_expr(tokens: list[str], operator: str) -> str:
    # Quote each token safely and allow prefix match for high recall on stems
    parts = [f'"{t}"*' for t in tokens if t]
    return f" {operator} ".join(parts)


def _run_sqlite_read_with_recovery(repo_root: Path, db_path: Path, query_fn: Any) -> Any:
    """Execute a SQLite read query; auto-rebuild derived ledger.sqlite once if missing, empty, or corrupt."""
    if (not db_path.is_file()) or (db_path.stat().st_size == 0):
        rebuild_ledger(repo_root)

    for attempt in range(2):
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect_sqlite_readonly(db_path)
            return query_fn(conn)
        except sqlite3.Error:
            if conn is not None:
                conn.close()
                conn = None
            if attempt == 0:
                rebuild_ledger(repo_root)
                continue
            raise
        finally:
            if conn is not None:
                conn.close()


def _norm_exclude_convs(exclude_conv: str | list[str] | tuple[str, ...] | set[str] | None) -> list[str]:
    if not exclude_conv:
        return []
    raw_items = [exclude_conv] if isinstance(exclude_conv, str) else list(exclude_conv)
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        for part in str(item or "").split(","):
            s = part.strip().lower()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def recall_events(
    repo_root: Path,
    query: str,
    *,
    limit: int = 10,
    kind: str | None = None,
    scope: str | None = None,
    source: str | None = None,
    include_superseded: bool = False,
    exclude_conv: str | list[str] | tuple[str, ...] | set[str] | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    paths = _state_paths(repo_root)

    tokens = [t.lower() for t in _TOKEN_RE.findall(query or "") if t]
    if not tokens:
        if (not paths["sqlite"].is_file()) or (paths["sqlite"].stat().st_size == 0):
            rebuild_ledger(repo_root)
        return {"query": query, "count": 0, "results": [], "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2), "daemons": 0}

    where_clauses: list[str] = []
    base_params: list[Any] = []
    if not include_superseded:
        where_clauses.append("e.is_superseded = 0")
    if kind:
        where_clauses.append("e.kind = ?")
        base_params.append(kind.strip().upper())
    if source:
        where_clauses.append("e.source = ?")
        base_params.append(source.strip().lower())
    excl_list = _norm_exclude_convs(exclude_conv)
    if excl_list:
        placeholders = ", ".join("?" for _ in excl_list)
        where_clauses.append(f"LOWER(e.producer_conv_id) NOT IN ({placeholders})")
        base_params.extend(excl_list)
    if scope:
        where_clauses.append("e.scopes_json LIKE ?")
        base_params.append(f'%"{scope.strip().lower()}"%')

    where_sql = (" AND " + " AND ".join(where_clauses)) if where_clauses else ""
    sql = f"""
        SELECT
            e.event_id, e.source, e.ts_utc, e.kind, e.severity,
            e.entities_json, e.scopes_json, e.summary, e.evidence_paths_json,
            e.supersedes_event_id, e.producer_role, e.producer_conv_id,
            e.verifier_conv_id, e.verified, e.ttl_days, e.is_superseded,
            bm25(events_fts, 0.0, 0.0, 1.0, 0.5, 4.0, 2.0, 3.0, 1.0) AS score
        FROM events_fts
        JOIN events e ON e.event_id = events_fts.event_id
        WHERE events_fts MATCH ?{where_sql}
        ORDER BY CASE WHEN e.source = 'decision' THEN 0 ELSE 1 END, score ASC, e.ts_utc DESC
        LIMIT ?
    """

    def _run_recall(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
        and_expr = _build_fts_expr(tokens, "AND")
        rows = conn.execute(sql, [and_expr, *base_params, int(limit)]).fetchall()
        if not rows and len(tokens) > 1:
            or_expr = _build_fts_expr(tokens, "OR")
            rows = conn.execute(sql, [or_expr, *base_params, int(limit)]).fetchall()
        return rows

    rows = _run_sqlite_read_with_recovery(repo_root, paths["sqlite"], _run_recall)

    results = [_row_to_dict(r[:16], score=r[16]) for r in rows]
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "query": query,
        "count": len(results),
        "elapsed_ms": elapsed_ms,
        "daemons": 0,
        "results": results,
    }


def query_events(
    repo_root: Path,
    *,
    entity: str | None = None,
    scope: str | None = None,
    kind: str | None = None,
    severity: str | None = None,
    source: str | None = "decision",
    limit: int = 20,
    include_superseded: bool = False,
    exclude_conv: str | list[str] | tuple[str, ...] | set[str] | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    paths = _state_paths(repo_root)

    joins = ""
    where: list[str] = []
    params: list[Any] = []
    if entity:
        joins = "JOIN event_entities ee ON ee.event_id = e.event_id"
        where.append("ee.entity = ?")
        params.append(entity.strip().lower())
    if not include_superseded:
        where.append("e.is_superseded = 0")
    if source and source != "all":
        where.append("e.source = ?")
        params.append(source.strip().lower())
    if kind:
        where.append("e.kind = ?")
        params.append(kind.strip().upper())
    if severity:
        where.append("e.severity = ?")
        params.append(severity.strip().upper())
    if scope:
        where.append("e.scopes_json LIKE ?")
        params.append(f'%"{scope.strip().lower()}"%')
    excl_list = _norm_exclude_convs(exclude_conv)
    if excl_list:
        placeholders = ", ".join("?" for _ in excl_list)
        where.append(f"LOWER(e.producer_conv_id) NOT IN ({placeholders})")
        params.extend(excl_list)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""
        SELECT
            e.event_id, e.source, e.ts_utc, e.kind, e.severity,
            e.entities_json, e.scopes_json, e.summary, e.evidence_paths_json,
            e.supersedes_event_id, e.producer_role, e.producer_conv_id,
            e.verifier_conv_id, e.verified, e.ttl_days, e.is_superseded
        FROM events e
        {joins}
        {where_sql}
        ORDER BY e.ts_utc DESC
        LIMIT ?
    """
    rows = _run_sqlite_read_with_recovery(
        repo_root,
        paths["sqlite"],
        lambda conn: conn.execute(sql, [*params, int(limit)]).fetchall(),
    )

    results = [_row_to_dict(r) for r in rows]
    return {
        "count": len(results),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "daemons": 0,
        "results": results,
    }


def verify_ledger(repo_root: Path) -> dict[str, Any]:
    """Audit JSONL schema, admission gates, TSV exact row-count parity, and SQLite WAL parity."""
    paths = _state_paths(repo_root)
    errors: list[str] = []
    decisions: list[dict[str, Any]] = []

    if not paths["jsonl"].is_file():
        errors.append("Missing state/decisions.jsonl")
    else:
        try:
            decisions = load_decisions_jsonl(paths["jsonl"])
        except LedgerValidationError as exc:
            errors.append(str(exc))

    seen_ids: set[str] = set()
    for i, rec in enumerate(decisions, 1):
        try:
            norm = validate_event_record(rec, repo_root, check_evidence_exists=True)
            if norm["event_id"] in seen_ids:
                errors.append(f"Duplicate event_id at row {i}: {norm['event_id']}")
            seen_ids.add(norm["event_id"])
        except LedgerValidationError as exc:
            errors.append(f"Row {i} ({rec.get('event_id')}): {exc}")

    tsv_data_rows = 0
    if not paths["tsv"].is_file():
        errors.append("Missing state/decisions.tsv")
    else:
        with open(paths["tsv"], "r", encoding="utf-8", newline="") as fh:
            reader = list(csv.reader(fh, delimiter="\t"))
        if not reader:
            errors.append("state/decisions.tsv is empty (missing header)")
        else:
            header = tuple(reader[0])
            if header != TSV_COLUMNS:
                errors.append(f"TSV header mismatch: expected {TSV_COLUMNS}, got {header}")
            tsv_rows = reader[1:]
            tsv_data_rows = len(tsv_rows)
            if tsv_data_rows != len(decisions):
                errors.append(f"TSV row count ({tsv_data_rows}) != JSONL row count ({len(decisions)})")
            else:
                for idx, (jrow, trow) in enumerate(zip(decisions, tsv_rows), 1):
                    if not trow or trow[0] != jrow.get("event_id"):
                        errors.append(f"TSV/JSONL event_id mismatch at row {idx}")

    sqlite_decisions = 0
    journal_mode = None
    if not paths["sqlite"].is_file():
        errors.append("Missing state/ledger.sqlite (run rebuild)")
    elif paths["sqlite"].stat().st_size == 0:
        errors.append("Corrupt/empty state/ledger.sqlite (0 bytes; run rebuild)")
    else:
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect_sqlite_readonly(paths["sqlite"])
            jm_row = conn.execute("PRAGMA journal_mode;").fetchone()
            journal_mode = str(jm_row[0]).lower() if jm_row and jm_row[0] is not None else None
            if journal_mode != "wal":
                errors.append(f"SQLite journal_mode must be 'wal' (got {journal_mode!r})")
            qc_ok, qc_detail = _sqlite_quick_check_ok(conn)
            if not qc_ok:
                errors.append(f"SQLite quick_check failed: {qc_detail}")
            sqlite_ids = {
                str(r[0])
                for r in conn.execute("SELECT event_id FROM events WHERE source = 'decision'").fetchall()
            }
            sqlite_decisions = len(sqlite_ids)
            if sqlite_decisions != len(decisions):
                errors.append(f"SQLite decision count ({sqlite_decisions}) != JSONL ({len(decisions)})")
            elif len(seen_ids) == len(decisions) and sqlite_ids != seen_ids:
                errors.append("SQLite decision event_id set != JSONL event_id set")
        except (sqlite3.Error, OSError) as exc:
            errors.append(f"SQLite verification error: {exc}")
        finally:
            if conn is not None:
                conn.close()

    return {
        "ok": len(errors) == 0,
        "jsonl_rows": len(decisions),
        "tsv_data_rows": tsv_data_rows,
        "sqlite_decision_rows": sqlite_decisions,
        "journal_mode": journal_mode,
        "daemons": 0,
        "errors": errors,
    }


def status_ledger(repo_root: Path) -> dict[str, Any]:
    paths = _state_paths(repo_root)
    decisions = load_decisions_jsonl(paths["jsonl"]) if paths["jsonl"].is_file() else []
    sqlite_exists = paths["sqlite"].is_file()
    sqlite_bytes = paths["sqlite"].stat().st_size if sqlite_exists else 0
    journal_mode = None
    total_indexed = 0
    sqlite_error: str | None = None
    if sqlite_exists:
        if sqlite_bytes == 0:
            sqlite_error = "Corrupt/empty state/ledger.sqlite (0 bytes)"
        else:
            conn: sqlite3.Connection | None = None
            try:
                conn = _connect_sqlite_readonly(paths["sqlite"])
                jm_row = conn.execute("PRAGMA journal_mode;").fetchone()
                journal_mode = str(jm_row[0]).lower() if jm_row and jm_row[0] is not None else None
                qc_ok, qc_detail = _sqlite_quick_check_ok(conn)
                if not qc_ok:
                    sqlite_error = f"SQLite quick_check failed: {qc_detail}"
                else:
                    total_indexed = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            except (sqlite3.Error, OSError) as exc:
                sqlite_error = str(exc)
            finally:
                if conn is not None:
                    conn.close()
    res: dict[str, Any] = {
        "ok": sqlite_error is None,
        "backend": "sqlite_wal_fts5_stdlib",
        "daemons": 0,
        "decisions_jsonl_rows": len(decisions),
        "decisions_tsv_exists": paths["tsv"].is_file(),
        "sqlite_exists": sqlite_exists,
        "sqlite_bytes": sqlite_bytes,
        "sqlite_journal_mode": journal_mode,
        "sqlite_total_indexed": total_indexed,
        "latest_event_ts_utc": decisions[-1].get("ts_utc") if decisions else None,
    }
    if sqlite_error is not None:
        res["sqlite_error"] = sqlite_error
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="Station Memory OS v1 Zero-Daemon Local Memory Ledger")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_reb = sub.add_parser("rebuild", help="Rebuild decisions.tsv and SQLite WAL/FTS5 ledger.sqlite")
    p_reb.add_argument("--json", action="store_true")

    p_rec = sub.add_parser("recall", help="BM25 FTS5 recall over decisions + gold evals + directives (<50ms)")
    p_rec.add_argument("query", type=str)
    p_rec.add_argument("--limit", type=int, default=10)
    p_rec.add_argument("--kind", type=str, default=None)
    p_rec.add_argument("--scope", type=str, default=None)
    p_rec.add_argument("--source", type=str, default=None)
    p_rec.add_argument("--include-superseded", action="store_true")
    p_rec.add_argument("--exclude-conv", action="append", default=[])
    p_rec.add_argument("--json", action="store_true")

    p_q = sub.add_parser("query", help="Structured filter query over ledger events")
    p_q.add_argument("--entity", type=str, default=None)
    p_q.add_argument("--scope", type=str, default=None)
    p_q.add_argument("--kind", type=str, default=None)
    p_q.add_argument("--severity", type=str, default=None)
    p_q.add_argument("--source", type=str, default="decision")
    p_q.add_argument("--limit", type=int, default=20)
    p_q.add_argument("--include-superseded", action="store_true")
    p_q.add_argument("--exclude-conv", action="append", default=[])
    p_q.add_argument("--json", action="store_true")

    p_app = sub.add_parser("append", help="Append a verified event to decisions.jsonl + decisions.tsv + SQLite")
    p_app.add_argument("--kind", required=True)
    p_app.add_argument("--severity", default="INFO")
    p_app.add_argument("--summary", required=True)
    p_app.add_argument("--entities", default="")
    p_app.add_argument("--scopes", default="")
    p_app.add_argument("--evidence", action="append", required=True, help="On-disk evidence path (repeatable)")
    p_app.add_argument("--producer-role", default="builder")
    p_app.add_argument("--producer-conv-id", required=True)
    p_app.add_argument("--verifier-conv-id", default=None)
    p_app.add_argument("--supersedes", default=None)
    p_app.add_argument("--verified", action="store_true")
    p_app.add_argument("--ttl-days", type=int, default=90)
    p_app.add_argument("--event-id", default=None)
    p_app.add_argument("--ts-utc", default=None)
    p_app.add_argument("--json", action="store_true")

    p_ver = sub.add_parser("verify-ledger", help="Verify JSONL/TSV/SQLite parity and admission gates")
    p_ver.add_argument("--json", action="store_true")

    p_st = sub.add_parser("status", help="Show ledger status (0 daemons)")
    p_st.add_argument("--json", action="store_true")

    args = ap.parse_args()
    repo_root = args.repo_root.resolve()

    if args.cmd == "rebuild":
        res = rebuild_ledger(repo_root)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(
                f"LEDGER REBUILD OK | decisions={res['decisions_count']} tsv_rows={res['tsv_data_rows']} "
                f"gold={res['gold_evals_indexed']} directives={res['directives_indexed']} "
                f"elapsed={res['elapsed_ms']}ms daemons=0"
            )
        return 0

    if args.cmd == "recall":
        res = recall_events(
            repo_root,
            args.query,
            limit=args.limit,
            kind=args.kind,
            scope=args.scope,
            source=args.source,
            include_superseded=args.include_superseded,
            exclude_conv=args.exclude_conv,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"RECALL '{res['query']}' | hits={res['count']} | {res['elapsed_ms']}ms | daemons=0")
            for r in res["results"]:
                print(f"  [{r['kind']}/{r['severity']}] {r['event_id']} ({r['ts_utc']}): {r['summary']}")
        return 0

    if args.cmd == "query":
        res = query_events(
            repo_root,
            entity=args.entity,
            scope=args.scope,
            kind=args.kind,
            severity=args.severity,
            source=args.source,
            limit=args.limit,
            include_superseded=args.include_superseded,
            exclude_conv=args.exclude_conv,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"QUERY | hits={res['count']} | {res['elapsed_ms']}ms | daemons=0")
            for r in res["results"]:
                print(f"  [{r['kind']}/{r['severity']}] {r['event_id']} ({r['ts_utc']}): {r['summary']}")
        return 0

    if args.cmd == "append":
        ev_list: list[str] = []
        for item in args.evidence:
            for part in item.split(","):
                if part.strip():
                    ev_list.append(part.strip())
        try:
            rec = append_decision(
                repo_root,
                {
                    "event_id": args.event_id,
                    "ts_utc": args.ts_utc,
                    "kind": args.kind,
                    "severity": args.severity,
                    "entities": args.entities,
                    "scopes": args.scopes,
                    "summary": args.summary,
                    "evidence_paths": ev_list,
                    "supersedes_event_id": args.supersedes,
                    "producer_role": args.producer_role,
                    "producer_conv_id": args.producer_conv_id,
                    "verifier_conv_id": args.verifier_conv_id,
                    "verified": args.verified,
                    "ttl_days": args.ttl_days,
                },
            )
        except LedgerValidationError as exc:
            print(f"LEDGER_ADMISSION_REJECTED: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(rec, indent=2, ensure_ascii=False))
        else:
            print(f"APPEND OK | {rec['event_id']} | {rec['kind']} | {rec['summary']}")
        return 0

    if args.cmd == "verify-ledger":
        res = verify_ledger(repo_root)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            st = "PASS" if res["ok"] else "FAIL"
            print(
                f"VERIFY_LEDGER {st} | jsonl={res['jsonl_rows']} tsv={res['tsv_data_rows']} "
                f"sqlite={res['sqlite_decision_rows']} mode={res['journal_mode']} errors={len(res['errors'])}"
            )
            for err in res["errors"]:
                print(f"  ERROR: {err}", file=sys.stderr)
        return 0 if res["ok"] else 2

    if args.cmd == "status":
        res = status_ledger(repo_root)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            st = "OK" if res["ok"] else "FAIL"
            print(
                f"STATION_MEM {st} | backend={res['backend']} daemons=0 | "
                f"decisions={res['decisions_jsonl_rows']} indexed={res['sqlite_total_indexed']} "
                f"mode={res['sqlite_journal_mode']}"
            )
            if res.get("sqlite_error"):
                print(f"  ERROR: {res['sqlite_error']}", file=sys.stderr)
        return 0 if res["ok"] else 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
