#!/usr/bin/env python3
"""
compile_world_state.py — Station Memory OS v1 Tier-0 Compiled World State (<8,192 B, <2s, $0.00).

Compiles canonical state/world_state.json from live primary receipts/caches with strict per-field
freshness governance:
  - FRESH:           age_s <= max_age_s                  -> value published normally
  - STALE_WARN:      max_age_s < age_s <= 2 * max_age_s  -> value published with stale_warning=true
  - EXPIRED_REFUSED: age_s > 2 * max_age_s (or missing)  -> value MUST be null + stale_reason

NEVER silently falls back to stale historical snapshots (e.g. scratch/m41a/) or hardcoded dated filenames.
Pure Python stdlib + flock + atomic os.replace (0 daemons, 0 LLM tokens, 0 external network).
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(DEFAULT_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEFAULT_REPO_ROOT))

from scripts.compile_directives_index import compile_directives_index, write_atomic_json as _write_directives_json  # noqa: E402

MAX_WORLD_STATE_BYTES = 8192
WORLD_STATE_TTL_S = 300

# Per-source freshness ceilings (max_age_s); EXPIRED_REFUSED triggers strictly above 2 * max_age_s.
MAX_AGE_WATERFALL_S = 1800
MAX_AGE_IMMUNE_S = 900
MAX_AGE_COMPANY_GATE_S = 1800
MAX_AGE_FLOW_BALANCE_S = 21600  # 6h -> EXPIRED_REFUSED > 12h
MAX_AGE_RUNWAY_S = 21600        # 6h -> EXPIRED_REFUSED > 12h

FUTURE_SCHEDULE_STATUSES = frozenset({"mbs_scheduled", "scheduled", "queued", "pending"})


def _iso_utc(ts: float | None) -> str | None:
    if ts is None or ts <= 0:
        return None
    return datetime.datetime.fromtimestamp(float(ts), tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_ts(val: Any) -> float | None:
    if not isinstance(val, str) or not val.strip():
        return None
    try:
        return datetime.datetime.fromisoformat(val.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _extract_ts(payload: Any, path: Path | None, keys: tuple[str, ...]) -> float | None:
    if isinstance(payload, dict):
        for k in keys:
            v = payload.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return float(v)
            if isinstance(v, str):
                parsed = _parse_iso_ts(v)
                if parsed is not None:
                    return parsed
    if path is not None and path.is_file():
        try:
            return float(path.stat().st_mtime)
        except OSError:
            return None
    return None


def evaluate_freshness(
    as_of_ts: float | None,
    now_ts: float,
    max_age_s: int,
    source_label: str,
) -> dict[str, Any]:
    """Classify source freshness under strict FRESH / STALE_WARN / EXPIRED_REFUSED contract."""
    if as_of_ts is None or as_of_ts <= 0:
        return {
            "as_of_utc": None,
            "age_s": None,
            "max_age_s": int(max_age_s),
            "freshness_state": "EXPIRED_REFUSED",
            "stale_reason": f"{source_label} missing or invalid timestamp",
        }
    age_s = round(max(0.0, float(now_ts) - float(as_of_ts)), 1)
    as_of_utc = _iso_utc(as_of_ts)
    if age_s <= max_age_s:
        return {
            "as_of_utc": as_of_utc,
            "age_s": age_s,
            "max_age_s": int(max_age_s),
            "freshness_state": "FRESH",
        }
    if age_s <= 2 * max_age_s:
        return {
            "as_of_utc": as_of_utc,
            "age_s": age_s,
            "max_age_s": int(max_age_s),
            "freshness_state": "STALE_WARN",
            "stale_warning": True,
        }
    return {
        "as_of_utc": as_of_utc,
        "age_s": age_s,
        "max_age_s": int(max_age_s),
        "freshness_state": "EXPIRED_REFUSED",
        "stale_reason": f"{source_label} age {round(age_s / 3600.0, 2)}h > {round((2 * max_age_s) / 3600.0, 2)}h",
    }


def _gated_field(value: Any, meta: dict[str, Any], *, extra_reason: str | None = None) -> dict[str, Any]:
    """Return a per-field freshness-wrapped value, guaranteeing value=None on EXPIRED_REFUSED."""
    if meta["freshness_state"] == "EXPIRED_REFUSED":
        return {
            "value": None,
            "as_of_utc": meta.get("as_of_utc"),
            "max_age_s": meta.get("max_age_s"),
            "freshness_state": "EXPIRED_REFUSED",
            "stale_reason": extra_reason or meta.get("stale_reason") or "expired",
        }
    if value is None and extra_reason:
        return {
            "value": None,
            "as_of_utc": meta.get("as_of_utc"),
            "max_age_s": meta.get("max_age_s"),
            "freshness_state": "EXPIRED_REFUSED",
            "stale_reason": extra_reason,
        }
    out: dict[str, Any] = {
        "value": value,
        "as_of_utc": meta.get("as_of_utc"),
        "max_age_s": meta.get("max_age_s"),
        "freshness_state": meta["freshness_state"],
    }
    if meta.get("stale_warning"):
        out["stale_warning"] = True
    return out


def _resolve_freshest_flow_balance(repo_root: Path) -> tuple[Path | None, dict[str, Any] | None, float | None]:
    """Dynamically resolve freshest flow balance file (state/flow_balance_latest.json or scratch/live_flow_balance*.json)."""
    candidates: list[Path] = []
    canonical = repo_root / "state" / "flow_balance_latest.json"
    if canonical.is_file():
        candidates.append(canonical)
    scratch_dir = repo_root / "scratch"
    if scratch_dir.is_dir():
        for p in sorted(scratch_dir.glob("live_flow_balance*.json")):
            if p.is_file():
                candidates.append(p)
    best: tuple[float, int, Path, dict[str, Any]] | None = None
    for idx, p in enumerate(candidates):
        data = _read_json(p)
        if not isinstance(data, dict):
            continue
        ts = _extract_ts(data, p, ("as_of_utc", "captured_at_utc", "evaluated_at_utc", "ts_utc", "ts"))
        rank_ts = ts if ts is not None else 0.0
        # Prefer canonical state/flow_balance_latest.json on exact timestamp tie
        prio = 1 if p == canonical else 0
        if best is None or (rank_ts, prio, -idx) > (best[0], best[1], -999999):
            best = (rank_ts, prio, p, data)
    if best is None:
        return None, None, None
    return best[2], best[3], best[0] if best[0] > 0 else None


def _resolve_company_os_gate(repo_root: Path) -> tuple[Path | None, dict[str, Any] | None, float | None]:
    """Prefer canonical scratch/company_os_gate_latest.json; check v2 compat path only if canonical absent."""
    canonical = repo_root / "scratch" / "company_os_gate_latest.json"
    compat = repo_root / "scratch" / "company_os_v2_gate_latest.json"
    chosen = canonical if canonical.is_file() else (compat if compat.is_file() else None)
    if chosen is None:
        return None, None, None
    data = _read_json(chosen)
    if not isinstance(data, dict):
        return chosen, None, None
    ts = _extract_ts(data, chosen, ("evaluated_at_utc", "as_of_utc", "ts_utc", "ts"))
    return chosen, data, ts


def _git_summary(repo_root: Path) -> dict[str, Any]:
    try:
        head = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        ).strip()
        branch = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        ).strip()
        porcelain = subprocess.check_output(
            ["git", "-C", str(repo_root), "status", "--porcelain"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        ).splitlines()
        dirty_tracked = sum(1 for ln in porcelain if ln and not ln.startswith("??"))
        untracked = sum(1 for ln in porcelain if ln.startswith("??"))
        return {
            "head": head,
            "branch": branch,
            "dirty_tracked": dirty_tracked,
            "untracked": untracked,
        }
    except Exception:
        return {"head": None, "branch": None, "dirty_tracked": 0, "untracked": 0}


def _compute_runway_days(schedule_path: Path, now_ts: float) -> tuple[float | None, int, dict[str, Any]]:
    if not schedule_path.is_file():
        meta = evaluate_freshness(None, now_ts, MAX_AGE_RUNWAY_S, schedule_path.name)
        return None, 0, meta
    try:
        mtime = float(schedule_path.stat().st_mtime)
    except OSError:
        mtime = None
    meta = evaluate_freshness(mtime, now_ts, MAX_AGE_RUNWAY_S, schedule_path.name)
    if meta["freshness_state"] == "EXPIRED_REFUSED":
        return None, 0, meta
    items = _read_json(schedule_path)
    if not isinstance(items, list):
        bad_meta = evaluate_freshness(None, now_ts, MAX_AGE_RUNWAY_S, f"{schedule_path.name} invalid JSON")
        return None, 0, bad_meta
    future_ts = [
        float(it.get("scheduled_ts") or 0.0)
        for it in items
        if isinstance(it, dict)
        and str(it.get("status") or "").strip().lower() in FUTURE_SCHEDULE_STATUSES
        and float(it.get("scheduled_ts") or 0.0) > now_ts
    ]
    days = round((max(future_ts) - now_ts) / 86400.0, 2) if future_ts else 0.0
    return days, len(future_ts), meta


def _safe_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        out = float(val)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _load_active_leases(repo_root: Path, now_ts: float) -> list[dict[str, Any]]:
    data = _read_json(repo_root / "state" / "leases.json")
    if not isinstance(data, dict):
        return []
    raw_leases = data.get("leases")
    if not isinstance(raw_leases, dict):
        return []
    active: list[dict[str, Any]] = []
    for key, info in sorted(raw_leases.items()):
        if not isinstance(info, dict):
            continue
        exp = _safe_float(info.get("expires_at_ts"), 0.0)
        if exp > now_ts:
            active.append(
                {
                    "resource": str(key),
                    "owner": str(info.get("owner_conv_id") or "")[:12],
                    "expires_in_s": int(round(exp - now_ts)),
                }
            )
    return active


def _load_recent_discoveries(repo_root: Path, now_ts: float, limit: int = 3) -> list[dict[str, Any]]:
    path = repo_root / "state" / "discoveries.jsonl"
    if not path.is_file():
        return []
    cutoff = now_ts - 72 * 3600.0
    rows: list[dict[str, Any]] = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        ts = _parse_iso_ts(obj.get("ts_utc")) or float(obj.get("ts") or 0.0)
        if ts <= 0 or ts >= cutoff:
            rows.append(
                {
                    "ts_utc": obj.get("ts_utc") or _iso_utc(ts),
                    "summary": str(obj.get("summary") or "")[:120],
                }
            )
    return rows[-limit:]


def _count_open_beads(repo_root: Path) -> int:
    bp = repo_root / "data" / "station_beads.jsonl"
    if not bp.is_file():
        return 0
    cnt = 0
    for ln in bp.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict) and str(obj.get("status") or "").lower() in ("open", "in_progress"):
            cnt += 1
    return cnt


def _count_gold_evals(repo_root: Path) -> int:
    gp = repo_root / "evals" / "gold.jsonl"
    if not gp.is_file():
        return 0
    return sum(1 for ln in gp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())


def _verified_page_us_clicks(row: dict[str, Any]) -> tuple[int | None, bool]:
    bio_geo = str(row.get("bio_geo_status") or "").upper()
    dm_geo = str(row.get("dm_geo_status") or "").upper()
    bio_miss = bio_geo == "MISSING" or ("bio_us_clicks_verified" in row and row["bio_us_clicks_verified"] is None)
    dm_miss = dm_geo == "MISSING" or ("dm_us_clicks_verified" in row and row["dm_us_clicks_verified"] is None)
    if bio_miss or dm_miss:
        return None, True
    bio_us = int(row["bio_us_clicks_verified"] if "bio_us_clicks_verified" in row else (row.get("bio_us_clicks") or 0))
    dm_us = int(row["dm_us_clicks_verified"] if "dm_us_clicks_verified" in row else (row.get("dm_us_clicks") or 0))
    return bio_us + dm_us, False


def _rel_str(path: Path | None, repo_root: Path) -> str | None:
    if path is None:
        return None
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _extract_phone_wifi_on(
    imm: dict[str, Any] | None,
    phones_mod: dict[str, Any],
    label: str,
    *,
    imm_ok: bool,
) -> int | None:
    """Extract numeric wifi_on (0/1) for P2/P4 only when immune_status is fresh and phone SSH is reachable.

    Strictly returns None (forcing EXPIRED_REFUSED=null per gold_028) when immune_status is stale,
    phone ssh_ok is not True, or no explicit numeric wifi_on key is reported.
    """
    if not imm_ok or not isinstance(imm, dict):
        return None
    raw = phones_mod.get(label)
    if not isinstance(raw, dict) or raw.get("ssh_ok") is not True:
        return None
    lbl_low = label.lower()
    for candidate in (
        raw.get("wifi_on"),
        raw.get("wifi_on_adb"),
        raw.get(f"{lbl_low}_wifi_on"),
        (imm.get("hard_locks") or {}).get(f"{lbl_low}_wifi_on") if isinstance(imm.get("hard_locks"), dict) else None,
        imm.get(f"{lbl_low}_wifi_on"),
        imm.get(f"{lbl_low}_wifi_on_adb"),
    ):
        if candidate is not None and not isinstance(candidate, bool):
            try:
                val = int(candidate)
                if val in (0, 1):
                    return val
            except (TypeError, ValueError):
                continue
    return None


def compile_world_state(
    repo_root: Path = DEFAULT_REPO_ROOT,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    now = float(now_ts) if now_ts is not None else time.time()

    # 1. DuckDB Waterfall
    wf_path = repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json"
    wf = _read_json(wf_path) if wf_path.is_file() else None
    wf_ts = _extract_ts(wf, wf_path, ("generated_at_utc", "as_of_utc")) if isinstance(wf, dict) else None
    wf_meta = evaluate_freshness(wf_ts, now, MAX_AGE_WATERFALL_S, "duckdb_waterfall")
    wf_ok = isinstance(wf, dict) and wf_meta["freshness_state"] != "EXPIRED_REFUSED"

    wf_w = (wf.get("waterfall") or {}) if isinstance(wf, dict) else {}
    wf_pages = (wf.get("per_page") or []) if isinstance(wf, dict) else []
    us_clicks_by_page: dict[str, int | None] | None = None
    missing_geo_pages: list[str] | None = None
    if wf_ok:
        us_clicks_by_page = {}
        missing_geo_pages = []
        for r in wf_pages:
            if not isinstance(r, dict) or not r.get("page_key"):
                continue
            pk = str(r["page_key"])
            tot_verified, is_missing = _verified_page_us_clicks(r)
            us_clicks_by_page[pk] = tot_verified
            if is_missing:
                missing_geo_pages.append(pk)
        missing_geo_pages.sort()
    ma_clicks_val = int(wf_w.get("morocco_dev_clicks")) if (wf_ok and wf_w.get("morocco_dev_clicks") is not None) else None
    rev_30d_val = (
        round(float(wf_w.get("est_net_comm_150_usd")), 2)
        if (wf_ok and wf_w.get("est_net_comm_150_usd") is not None)
        else None
    )
    maya_active = (
        sum(1 for r in wf_pages if isinstance(r, dict) and str(r.get("page_key") or "").lower() == "maya")
        if wf_ok
        else None
    )

    # 2. Immune Status (plans/immune_status.json)
    imm_path = repo_root / "plans" / "immune_status.json"
    imm = _read_json(imm_path) if imm_path.is_file() else None
    imm_ts = _extract_ts(imm, imm_path, ("ts", "ts_utc")) if isinstance(imm, dict) else None
    imm_meta = evaluate_freshness(imm_ts, now, MAX_AGE_IMMUNE_S, "immune_status")
    imm_ok = isinstance(imm, dict) and imm_meta["freshness_state"] != "EXPIRED_REFUSED"

    phones_mod = ((imm.get("modules") or {}).get("phones") or {}) if isinstance(imm, dict) else {}
    p2_wifi_val = _extract_phone_wifi_on(imm, phones_mod, "P2", imm_ok=imm_ok)
    p4_wifi_val = _extract_phone_wifi_on(imm, phones_mod, "P4", imm_ok=imm_ok)

    p0_alerts = (
        [
            f"{a.get('component')}:{a.get('code')}"
            for a in (imm.get("alerts") or [])
            if isinstance(a, dict) and str(a.get("severity") or "").upper() == "P0"
        ]
        if imm_ok
        else ["EXPIRED_REFUSED:immune_status"]
    )
    imm_summary = (imm.get("summary") or {}) if isinstance(imm, dict) else {}
    fleet_health = {
        "immune_overall_status": str(imm.get("overall_status")) if imm_ok else None,
        "p0_count": int(imm_summary.get("p0_alerts") or len(p0_alerts)) if imm_ok else None,
        "p1_count": int(imm_summary.get("p1_alerts") or 0) if imm_ok else None,
        "phones_ssh_ok": {
            ph: bool((phones_mod.get(ph) or {}).get("ssh_ok"))
            for ph in ("P1", "P2", "P4")
            if isinstance(phones_mod.get(ph), dict)
        }
        if imm_ok
        else None,
        "freshness_state": imm_meta["freshness_state"],
    }

    # 3. Company OS Gate
    gate_path, gate_data, gate_ts = _resolve_company_os_gate(repo_root)
    gate_meta = evaluate_freshness(gate_ts, now, MAX_AGE_COMPANY_GATE_S, "company_os_gate")
    gate_ok = isinstance(gate_data, dict) and gate_meta["freshness_state"] != "EXPIRED_REFUSED"

    # 4. Flow Balance (dynamic resolution — ZERO hardcoded Dec 16 filename!)
    flow_path, flow_data, flow_ts = _resolve_freshest_flow_balance(repo_root)
    flow_meta = evaluate_freshness(flow_ts, now, MAX_AGE_FLOW_BALANCE_S, "live_flow_balance")
    flow_ok = isinstance(flow_data, dict) and flow_meta["freshness_state"] != "EXPIRED_REFUSED"
    flow_credits_raw = (
        int(flow_data["live_credits_remaining"])
        if (flow_ok and flow_data.get("live_credits_remaining") is not None)
        else None
    )
    flow_credits_field = _gated_field(flow_credits_raw, flow_meta)

    # 5. Live Runway by Device (strictly scratch/live_p{1,2,4}_block7_schedule.json — NEVER m41a!)
    runway_by_device: dict[str, dict[str, Any]] = {}
    runway_sources: dict[str, dict[str, Any]] = {}
    for dev, fname in (
        ("phone1", "live_p1_block7_schedule.json"),
        ("phone2", "live_p2_block7_schedule.json"),
        ("phone4", "live_p4_block7_schedule.json"),
    ):
        sp = repo_root / "scratch" / fname
        days, fcnt, rmeta = _compute_runway_days(sp, now)
        field = _gated_field(days, rmeta)
        if field["value"] is not None:
            field["future_count"] = fcnt
        runway_by_device[dev] = field
        runway_sources[f"runway_{dev}"] = {"path": _rel_str(sp, repo_root), **rmeta}

    # 6. Directives Index (active as of now_ts; auto-refresh stale on-disk index when expiry flips)
    idx_path = repo_root / "ops" / "directives_index.json"
    dir_idx = compile_directives_index(repo_root=repo_root, now_ts=now)
    if (repo_root / "ops" / "ceo_directives").is_dir() and dir_idx.get("directives_count", 0) > 0:
        existing_idx = _read_json(idx_path)
        if not isinstance(existing_idx, dict) or (
            existing_idx.get("active_ids") != dir_idx.get("active_ids")
            or existing_idx.get("expired_count") != dir_idx.get("expired_count")
            or existing_idx.get("directives_count") != dir_idx.get("directives_count")
        ):
            try:
                _write_directives_json(idx_path, dir_idx)
            except OSError:
                pass
    active_directives = list(dir_idx.get("active_ids") or [])

    # 7. Marisol A/B Freeze Manifest
    marisol_manifest = _read_json(repo_root / "plans" / "ab_test_es_pdp_marisol.json")
    marisol_frozen = (
        isinstance(marisol_manifest, dict)
        and marisol_manifest.get("experiment_id") == "ab_es_pdp_marisol_20261214"
    )

    # 8. Coordination & Repo Counters
    active_leases = _load_active_leases(repo_root, now)
    recent_discoveries = _load_recent_discoveries(repo_root, now, limit=3)

    sources = {
        "duckdb_waterfall": {"path": _rel_str(wf_path, repo_root), **wf_meta},
        "immune_status": {"path": _rel_str(imm_path, repo_root), **imm_meta},
        "company_os_gate": {"path": _rel_str(gate_path, repo_root), **gate_meta},
        "flow_balance": {"path": _rel_str(flow_path, repo_root), **flow_meta},
        "directives_index": {"path": _rel_str(idx_path, repo_root), "as_of_utc": dir_idx["compiled_at_utc"], "freshness_state": "FRESH"},
        **runway_sources,
    }

    p2_wifi_field = _gated_field(
        p2_wifi_val,
        imm_meta,
        extra_reason="P2 wifi_on missing or P2 ssh unreachable in immune_status" if (imm_ok and p2_wifi_val is None) else None,
    )
    p4_wifi_field = _gated_field(
        p4_wifi_val,
        imm_meta,
        extra_reason="P4 wifi_on missing or P4 ssh unreachable in immune_status" if (imm_ok and p4_wifi_val is None) else None,
    )
    ma_field = _gated_field(
        ma_clicks_val,
        wf_meta,
        extra_reason="morocco_dev_clicks missing in duckdb_waterfall" if (wf_ok and ma_clicks_val is None) else None,
    )

    # Track every field whose value was refused due to EXPIRED_REFUSED (zero silent fallbacks!)
    expired_fields: list[str] = []
    for fname_key, fobj in (
        ("hard_locks.morocco_dev_clicks", ma_field),
        ("hard_locks.p2_wifi_on", p2_wifi_field),
        ("hard_locks.p4_wifi_on", p4_wifi_field),
        ("kpis.flow_credits_remaining", flow_credits_field),
        ("kpis.runway_days_by_device.phone1", runway_by_device["phone1"]),
        ("kpis.runway_days_by_device.phone2", runway_by_device["phone2"]),
        ("kpis.runway_days_by_device.phone4", runway_by_device["phone4"]),
    ):
        if fobj.get("freshness_state") == "EXPIRED_REFUSED":
            expired_fields.append(fname_key)
    if not wf_ok:
        expired_fields.extend(["kpis.revenue_30d_mature_usd", "kpis.us_clicks_by_page"])
    if not gate_ok:
        expired_fields.append("kpis.company_os_truth_score")

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "as_of_utc": _iso_utc(now),
        "ttl_s": WORLD_STATE_TTL_S,
        "git": _git_summary(repo_root),
        "hard_locks": {
            "morocco_dev_clicks": ma_field,
            "p2_wifi_on": p2_wifi_field,
            "p4_wifi_on": p4_wifi_field,
            "marisol_ab_frozen": marisol_frozen,
            "maya_active_count": maya_active,
        },
        "sources": sources,
        "fleet_health": fleet_health,
        "kpis": {
            "revenue_30d_mature_usd": _gated_field(rev_30d_val, wf_meta),
            "us_clicks_by_page": _gated_field(us_clicks_by_page, wf_meta),
            "missing_geo_pages": missing_geo_pages,
            "linktwin_caches_merged": (wf.get("linktwin_caches_merged") if wf_ok else None),
            "flow_credits_remaining": flow_credits_field,
            "runway_days_by_device": runway_by_device,
            "company_os_truth_score": _gated_field(
                gate_data.get("truth_score") if gate_ok else None,
                gate_meta,
            ),
            "company_os_verdict": gate_data.get("overall_verdict") if gate_ok else None,
        },
        "active_directives": active_directives,
        "open_p0_blockers": p0_alerts[:10],
        "active_leases_count": len(active_leases),
        "active_leases": active_leases[:8],
        "recent_discoveries": recent_discoveries,
        "open_beads_count": _count_open_beads(repo_root),
        "gold_eval_count": _count_gold_evals(repo_root),
        "expired_refused_fields": expired_fields,
    }
    return payload


def serialize_world_state_bounded(payload: dict[str, Any], max_bytes: int = MAX_WORLD_STATE_BYTES) -> str:
    """Serialize world state JSON strictly under max_bytes (8,192 B)."""
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if len(text.encode("utf-8")) < max_bytes:
        return text
    # Drop optional verbose slices before falling back to compact JSON
    trimmed = dict(payload)
    trimmed["recent_discoveries"] = []
    trimmed["active_leases"] = (payload.get("active_leases") or [])[:4]
    text = json.dumps(trimmed, indent=2, ensure_ascii=False) + "\n"
    if len(text.encode("utf-8")) < max_bytes:
        return text
    text = json.dumps(trimmed, separators=(",", ":"), ensure_ascii=False) + "\n"
    if len(text.encode("utf-8")) >= max_bytes:
        raise ValueError(f"world_state.json exceeded hard ceiling {max_bytes} bytes ({len(text.encode('utf-8'))} B)")
    return text


def write_world_state_atomic(repo_root: Path, out_path: Path, text: str) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lock_dir = repo_root / "state"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / ".world_state.lock"
    with open(lock_path, "a+", encoding="utf-8") as lfh:
        fcntl.flock(lfh.fileno(), fcntl.LOCK_EX)
        try:
            fd, tmp_name = tempfile.mkstemp(prefix=f".{out_path.name}.", suffix=".tmp", dir=str(out_path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, out_path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        finally:
            fcntl.flock(lfh.fileno(), fcntl.LOCK_UN)


def main() -> int:
    ap = argparse.ArgumentParser(description="Compile Station Memory OS v1 state/world_state.json (<8KB, <2s)")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--out", type=Path, default=None, help="Output JSON path (default: state/world_state.json)")
    ap.add_argument("--now-ts", type=float, default=None, help="Override UTC epoch seconds (tests)")
    ap.add_argument("--no-write", action="store_true", help="Do not write state/world_state.json")
    ap.add_argument("--json", action="store_true", help="Print compiled JSON to stdout")
    args = ap.parse_args()

    t0 = time.perf_counter()
    repo_root = args.repo_root.resolve()
    payload = compile_world_state(repo_root=repo_root, now_ts=args.now_ts)
    text = serialize_world_state_bounded(payload, max_bytes=MAX_WORLD_STATE_BYTES)
    byte_len = len(text.encode("utf-8"))

    if not args.no_write:
        out_path = args.out.resolve() if args.out else (repo_root / "state" / "world_state.json")
        write_world_state_atomic(repo_root, out_path, text)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if args.json:
        sys.stdout.write(text)
    else:
        print(
            f"WORLD_STATE OK | {byte_len}B (<{MAX_WORLD_STATE_BYTES}B) | {elapsed_ms}ms | "
            f"p0={len(payload['open_p0_blockers'])} | directives={len(payload['active_directives'])} | "
            f"expired_refused={len(payload['expired_refused_fields'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
