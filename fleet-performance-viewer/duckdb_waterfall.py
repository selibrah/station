#!/usr/bin/env python3
"""
duckdb_waterfall.py — Finalist #2: DuckDB Unified Attribution & Surrogate-KPI Waterfall Engine.

Queries raw Phone #1, Phone #2 (and optional Phone #4) SQLite DBs + LinkTwin/Meta/Phase2 JSON
files directly in-process via DuckDB (0 background daemons, <1.0s wall-clock, <100 MB RAM).

Eliminates:
  - Casablanca/Morocco operator dev-click contamination
  - Bio vs. DM attribution blind spots
  - Small-sample (n=21) order-only noise via 95% Wilson CIs on high-frequency surrogate KPIs
  - Manual reconciliation across split SQLite DBs + Phone #4 50/50 partner P&L split
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

try:
    import duckdb
except ModuleNotFoundError:
    _venv_py = Path(__file__).resolve().parent.parent / "vision_v4" / ".venv" / "bin" / "python"
    if __name__ == "__main__" and _venv_py.is_file() and Path(sys.executable).resolve() != _venv_py.resolve():
        os.execv(str(_venv_py), [str(_venv_py), *sys.argv])
    raise

VIEWER_DIR = Path(__file__).resolve().parent
DATA_DIR = VIEWER_DIR / "data"
SYNC_CACHE_DIR = DATA_DIR / "duckdb_sync"
DEFAULT_OUT = DATA_DIR / "duckdb_waterfall_report.json"

PHONE4_PARTNER_PAGES = frozenset({"ray", "denise", "grace"})
PHONE1_SSH_HOST = "jazolino-s20fe"
PHONE2_SSH_HOST = "jazolino-phone2"
PHONE4_SSH_HOST = "jazolino-phone4-usb"  # Canonical USB ADB control-plane SSH host (P4 wifi_on == 0)
BIO_COMMISSION_MULTIPLIER = 1.50  # 150% Amazon Creator Connections Bio tier
ORDERS_ATTRIBUTION_LAG_HOURS = 48
CLICKS_ATTRIBUTION_LAG_HOURS = 0
MATURE_COHORT_MIN_AGE_HOURS = 72


def parse_slug_geo_metrics(
    cnt: int,
    geo_entry: dict[str, Any] | None,
    *,
    has_per_slug_geo: bool = False,
) -> tuple[int | None, int | None, int | None]:
    """Extract (external_clicks, us_pr_clicks, morocco_dev_clicks) for a single LinkTwin slug.

    Supports canonical block5_linktwin_cache.json per_slug keys (`morocco_dev_clicks`,
    `us_clicks`, `external_total`) with backward-compatible fallback to legacy keys
    (`morocco_dev`, `us`, `external`, and nested `countries`).

    When `has_per_slug_geo=True` and `geo_entry` is absent/empty, returns `(None, None, None)`
    (explicit MISSING) rather than silently coercing an unparsed slug to `(0, 0, 0)`.
    """
    cnt_i = max(0, int(cnt or 0))
    if not isinstance(geo_entry, dict) or not geo_entry:
        if has_per_slug_geo:
            return (None, None, None)
        return (cnt_i, 0, 0)

    countries = geo_entry.get("countries") if isinstance(geo_entry.get("countries"), dict) else {}

    if geo_entry.get("morocco_dev_clicks") is not None:
        ma = int(geo_entry["morocco_dev_clicks"])
    elif geo_entry.get("morocco_dev") is not None:
        ma = int(geo_entry["morocco_dev"])
    elif countries.get("Morocco") is not None:
        ma = int(countries["Morocco"])
    else:
        ma = 0
    ma = max(0, ma)

    if geo_entry.get("us_clicks") is not None:
        # Canonical block5_links.py already includes Puerto Rico inside `us_clicks`
        us_pr = int(geo_entry["us_clicks"]) + int(geo_entry.get("pr_clicks") or 0)
    elif geo_entry.get("us") is not None:
        us_pr = int(geo_entry["us"]) + int(countries.get("Puerto Rico") or geo_entry.get("pr_clicks") or 0)
    else:
        us_pr = int(countries.get("United States") or 0) + int(countries.get("Puerto Rico") or 0)
    us_pr = max(0, us_pr)

    if geo_entry.get("external_total") is not None:
        ext = int(geo_entry["external_total"])
    elif geo_entry.get("external") is not None:
        ext = int(geo_entry["external"])
    else:
        ext = max(0, cnt_i - ma)
    ext = max(0, ext)
    return (ext, us_pr, ma)


def wilson_ci(k: int, n: int, z: float = 1.959964) -> dict[str, float]:
    """Exact 95% Wilson score confidence interval (percentages)."""
    if n <= 0:
        return {"pct": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    k = max(0, min(int(k), int(n)))
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return {
        "pct": round(p * 100.0, 2),
        "ci_low": round(max(0.0, center - margin) * 100.0, 2),
        "ci_high": round(min(1.0, center + margin) * 100.0, 2),
    }


def _load_json(path: Path) -> Any:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


_LINKTWIN_PHONE_TIEBREAK: dict[str, int] = {"phone1": 3, "phone2": 2, "phone4": 1}


def _cache_freshness_ts(cache: Any, path: Path | None = None) -> float:
    """Resolve freshness epoch timestamp from a block5_linktwin_cache.json payload or file mtime."""
    if isinstance(cache, dict):
        for key in ("synced_at", "ts", "timestamp", "updated_at"):
            val = cache.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
                return float(val)
        for key in ("synced_at_utc", "generated_at_utc", "updated_at_utc"):
            raw = cache.get(key)
            if isinstance(raw, str) and raw.strip():
                try:
                    return datetime.datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).timestamp()
                except ValueError:
                    pass
    if path is not None and path.is_file():
        try:
            return float(path.stat().st_mtime)
        except OSError:
            pass
    return 0.0


def merge_linktwin_caches(
    phone_caches: list[tuple[str, dict[str, Any], float]],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, int], list[str]]:
    """Merge LinkTwin account summary, geo.per_slug, and slug_clicks across synced phones.

    - Account-level geo summary comes from the primary/freshest valid phone cache (never summed
      across phones, avoiding double-counting global morocco_dev_clicks or raw_clicks).
    - geo.per_slug merges across ALL phones so slugs dropped by one phone's cap (e.g. Elena's
      npgjdi us_clicks=1 on phone2) are preserved; when multiple phones have the same slug,
      prefers highest cumulative clicks/US-clicks, then freshest timestamp, then deterministic
      phone tie-break (phone1 > phone2 > phone4).
    - slug_clicks takes the monotonic max per slug across all synced phone caches.
    """
    valid: list[tuple[str, dict[str, Any], float]] = [
        (ph, data, ts) for ph, data, ts in phone_caches if isinstance(data, dict) and data
    ]
    if not valid:
        return ({}, {}, {}, [])

    phones_used = [ph for ph, _, _ in valid]

    def _primary_rank(item: tuple[str, dict[str, Any], float]) -> tuple[int, int, float, int]:
        ph, data, ts = item
        g = data.get("geo") if isinstance(data.get("geo"), dict) else {}
        has_geo = 1 if g else 0
        total_parsed = int(g.get("total_parsed") or (data.get("account") or {}).get("period_total") or 0)
        return (has_geo, total_parsed, float(ts), _LINKTWIN_PHONE_TIEBREAK.get(ph, 0))

    primary_cache = max(valid, key=_primary_rank)[1]

    merged_per_slug: dict[str, dict[str, Any]] = {}
    best_rank_by_slug: dict[str, tuple[int, int, int, float, int]] = {}
    merged_slug_clicks: dict[str, int] = {}

    for ph, data, ts in valid:
        ph_rank = _LINKTWIN_PHONE_TIEBREAK.get(ph, 0)
        sc_map = data.get("slug_clicks") if isinstance(data.get("slug_clicks"), dict) else {}
        for sl_raw, cnt_raw in sc_map.items():
            sl = str(sl_raw).strip()
            if not sl:
                continue
            cnt_i = max(0, int(cnt_raw or 0))
            if cnt_i > merged_slug_clicks.get(sl, -1):
                merged_slug_clicks[sl] = cnt_i

        g = data.get("geo") if isinstance(data.get("geo"), dict) else {}
        ps_map = g.get("per_slug") if isinstance(g.get("per_slug"), dict) else {}
        for sl_raw, entry in ps_map.items():
            sl = str(sl_raw).strip()
            if not sl or not isinstance(entry, dict) or not entry:
                continue
            raw_clicks = max(0, int(entry.get("clicks") or sc_map.get(sl) or 0))
            ext_v, us_v, ma_v = parse_slug_geo_metrics(raw_clicks, entry, has_per_slug_geo=True)
            ext, us_pr, ma = int(ext_v or 0), int(us_v or 0), int(ma_v or 0)
            eff_clicks = max(raw_clicks, ext + ma)
            rank = (eff_clicks, us_pr, ext, float(ts), ph_rank)
            prev_rank = best_rank_by_slug.get(sl)
            if prev_rank is None or rank > prev_rank:
                best_rank_by_slug[sl] = rank
                merged_per_slug[sl] = dict(entry)
            if eff_clicks > merged_slug_clicks.get(sl, -1):
                merged_slug_clicks[sl] = eff_clicks

    return (primary_cache, merged_per_slug, merged_slug_clicks, phones_used)


_SCP_CONN_ERR_MARKERS = (
    "timed out",
    "connection refused",
    "connection reset",
    "connection closed",
    "no route to host",
    "host is down",
    "network is unreachable",
    "could not resolve",
    "name or service not known",
    "lost connection",
    "kex_exchange_identification",
    "ssh: connect to host",
)


def sync_raw_snapshots(
    dest_root: Path = SYNC_CACHE_DIR,
    timeout: int = 12,
    *,
    phone4_host: str = PHONE4_SSH_HOST,
) -> dict[str, Any]:
    """Pull lightweight read-only raw DBs & JSON caches from Phone #1, #2, and #4 over SSH/SCP."""
    manifest: dict[str, Any] = {"ts": time.time(), "phones": {}}
    targets = [
        (
            "phone1",
            PHONE1_SSH_HOST,
            [
                ("~/station-node-control/data/block5_linktwin_cache.json", "station-node-control/data/block5_linktwin_cache.json"),
                ("~/station-node-control/data/block8_meta_cache.json", "station-node-control/data/block8_meta_cache.json"),
                ("~/station-node-control/data/pages_registry.json", "station-node-control/data/pages_registry.json"),
                ("~/station-node-control/data/phase2_official_api_state.json", "station-node-control/data/phase2_official_api_state.json"),
                ("~/station-node-control/data/flight_recorder.db", "station-node-control/data/flight_recorder.db"),
                ("~/rootation-sofia/brave_transport.db", "rootation-sofia/brave_transport.db"),
            ],
        ),
        (
            "phone2",
            PHONE2_SSH_HOST,
            [
                ("~/station-node-control/data/block5_linktwin_cache.json", "station-node-control/data/block5_linktwin_cache.json"),
                ("~/station-node-control/data/block8_meta_cache.json", "station-node-control/data/block8_meta_cache.json"),
                ("~/station-node-control/data/pages_registry.json", "station-node-control/data/pages_registry.json"),
                ("~/station-node-control/data/phase2_official_api_state.json", "station-node-control/data/phase2_official_api_state.json"),
                ("~/station-node-control/data/flight_recorder.db", "station-node-control/data/flight_recorder.db"),
                ("~/rootation-phone2/brave_transport.db", "rootation-phone2/brave_transport.db"),
            ],
        ),
        (
            "phone4",
            phone4_host,
            [
                ("~/station-node-control/data/block5_linktwin_cache.json", "station-node-control/data/block5_linktwin_cache.json"),
                ("~/station-node-control/data/block8_meta_cache.json", "station-node-control/data/block8_meta_cache.json"),
                ("~/station-node-control/data/pages_registry.json", "station-node-control/data/pages_registry.json"),
                ("~/station-node-control/data/phase2_official_api_state.json", "station-node-control/data/phase2_official_api_state.json"),
                ("~/station-node-control/data/flight_recorder.db", "station-node-control/data/flight_recorder.db"),
                ("~/rootation-phone4/brave_transport.db", "rootation-phone4/brave_transport.db"),
            ],
        ),
    ]
    for label, host, pairs in targets:
        copied: list[str] = []
        errors: list[str] = []
        short_circuited = False
        for remote, rel_local in pairs:
            dst = dest_root / label / rel_local
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = dst.with_name(f".{dst.name}.tmp")
            tmp_dst.unlink(missing_ok=True)
            try:
                proc = subprocess.run(
                    ["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", f"{host}:{remote}", str(tmp_dst)],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
            except (subprocess.TimeoutExpired, OSError) as exc:
                tmp_dst.unlink(missing_ok=True)
                if isinstance(exc, subprocess.TimeoutExpired):
                    errors.append(f"{rel_local}: timeout after {timeout}s (host unreachable, LKG preserved)")
                else:
                    errors.append(f"{rel_local}: {exc.__class__.__name__}: {str(exc)[:100]}")
                short_circuited = True
                break
            if proc.returncode == 0 and tmp_dst.is_file():
                tmp_dst.replace(dst)
                copied.append(rel_local)
            elif proc.returncode == 0 and dst.is_file():
                copied.append(rel_local)
            else:
                tmp_dst.unlink(missing_ok=True)
                err_txt = (proc.stderr or f"rc={proc.returncode}").strip()
                errors.append(f"{rel_local}: {err_txt[:120]}")
                if proc.returncode == 255 or any(m in err_txt.lower() for m in _SCP_CONN_ERR_MARKERS):
                    short_circuited = True
                    break
        manifest["phones"][label] = {
            "host": host,
            "copied": len(copied),
            "errors": errors,
            "short_circuited": short_circuited,
        }
    return manifest


def _open_duckdb() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(database=":memory:")
    con.execute("SET threads TO 2;")
    con.execute("SET memory_limit = '96MB';")
    try:
        con.execute("LOAD sqlite;")
    except duckdb.Error:
        con.execute("INSTALL sqlite; LOAD sqlite;")
    return con


def _attach_sqlite_ro(con: duckdb.DuckDBPyConnection, alias: str, db_path: Path) -> bool:
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return False
    safe = str(db_path).replace("'", "''")
    con.execute(f"ATTACH '{safe}' AS {alias} (TYPE SQLITE, READ_ONLY);")
    return True


def run_duckdb_waterfall(
    audit_root: Path = SYNC_CACHE_DIR,
    *,
    out_json: Path | None = DEFAULT_OUT,
) -> dict[str, Any]:
    """Run the full DuckDB attribution waterfall + failure Pareto over raw SQLite + JSON artifacts."""
    t0 = time.perf_counter()
    con = _open_duckdb()

    p1_dir = audit_root / "phone1"
    p2_dir = audit_root / "phone2"
    p4_dir = audit_root / "phone4"

    has_bt1 = _attach_sqlite_ro(con, "bt1", p1_dir / "rootation-sofia/brave_transport.db")
    has_fr1 = _attach_sqlite_ro(con, "fr1", p1_dir / "station-node-control/data/flight_recorder.db")
    has_bt2 = _attach_sqlite_ro(con, "bt2", p2_dir / "rootation-phone2/brave_transport.db")
    has_fr2 = _attach_sqlite_ro(con, "fr2", p2_dir / "station-node-control/data/flight_recorder.db")
    has_bt4 = _attach_sqlite_ro(con, "bt4", p4_dir / "rootation-phone4/brave_transport.db")

    # 1. Amazon Lens telemetry (ATC, Orders, GMV) from brave_transport.db via DuckDB
    lens = {"atc": 0, "orders": 0, "sales_usd": 0.0, "snapshot_rows": 0}
    if has_bt1:
        row = con.execute(
            """
            SELECT
                COALESCE(MAX(lens_atc), 0)::BIGINT,
                COALESCE(MAX(lens_orders), 0)::BIGINT,
                COALESCE(MAX(lens_sales_usd), 0.0)::DOUBLE,
                COUNT(*)::BIGINT
            FROM bt1.telemetry_snapshots
            """
        ).fetchone()
        if row:
            lens = {
                "atc": int(row[0]),
                "orders": int(row[1]),
                "sales_usd": round(float(row[2]), 2),
                "snapshot_rows": int(row[3]),
            }

    # 2. Buyer funnel stages & inbound message counts across attached phones
    buyer_stages: dict[str, int] = {}
    inbound_msgs_total = 0
    if has_bt1:
        for stage, cnt in con.execute(
            "SELECT COALESCE(funnel_stage, 'unknown'), COUNT(*)::BIGINT FROM bt1.buyer_profiles GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall():
            buyer_stages[str(stage)] = int(cnt)
        inbound_row = con.execute(
            "SELECT COUNT(*)::BIGINT FROM bt1.buyer_messages WHERE LOWER(COALESCE(direction, '')) IN ('in', 'inbound', 'buyer')"
        ).fetchone()
        inbound_msgs_total = int(inbound_row[0]) if inbound_row else 0

    # 3. Failure-Mode Pareto from flight_recorder.db across Phone #1 & Phone #2
    chronicle_summary: dict[str, Any] = {
        "p1_rows": 0,
        "p1_occurrences": 0,
        "p2_rows": 0,
        "p2_occurrences": 0,
        "header_lock_rows": 0,
        "header_lock_occurrences": 0,
        "header_lock_dm_occurrences": 0,
        "top_event_codes": [],
    }
    unions: list[str] = []
    if has_fr1:
        r1 = con.execute("SELECT COUNT(*)::BIGINT, COALESCE(SUM(occurrences), 0)::BIGINT FROM fr1.chronicle_events").fetchone()
        chronicle_summary["p1_rows"] = int(r1[0])
        chronicle_summary["p1_occurrences"] = int(r1[1])
        hl_all = con.execute(
            """
            SELECT COUNT(*)::BIGINT, COALESCE(SUM(occurrences), 0)::BIGINT
            FROM fr1.chronicle_events
            WHERE title ILIKE '%HEADER-LOCK%' OR summary ILIKE '%HEADER-LOCK%'
            """
        ).fetchone()
        hl_dm = con.execute(
            """
            SELECT COUNT(*)::BIGINT, COALESCE(SUM(occurrences), 0)::BIGINT
            FROM fr1.chronicle_events
            WHERE (title ILIKE '%HEADER-LOCK%' OR summary ILIKE '%HEADER-LOCK%')
              AND (title ILIKE '%mismatch%' OR summary ILIKE '%mismatch%')
            """
        ).fetchone()
        chronicle_summary["header_lock_rows"] = int(hl_all[0])
        chronicle_summary["header_lock_occurrences"] = int(hl_all[1])
        chronicle_summary["header_lock_dm_occurrences"] = int(hl_dm[1])
        unions.append("SELECT 'phone1' AS phone, event_code, title, occurrences FROM fr1.chronicle_events")
    if has_fr2:
        r2 = con.execute("SELECT COUNT(*)::BIGINT, COALESCE(SUM(occurrences), 0)::BIGINT FROM fr2.chronicle_events").fetchone()
        chronicle_summary["p2_rows"] = int(r2[0])
        chronicle_summary["p2_occurrences"] = int(r2[1])
        unions.append("SELECT 'phone2' AS phone, event_code, title, occurrences FROM fr2.chronicle_events")

    if unions:
        sql_pareto = f"""
            WITH all_ev AS ({' UNION ALL '.join(unions)})
            SELECT phone, event_code, COUNT(*)::BIGINT AS rows, SUM(occurrences)::BIGINT AS occ
            FROM all_ev
            GROUP BY 1, 2
            ORDER BY occ DESC
            LIMIT 12
        """
        chronicle_summary["top_event_codes"] = [
            {"phone": str(r[0]), "event_code": str(r[1]), "rows": int(r[2]), "occurrences": int(r[3])}
            for r in con.execute(sql_pareto).fetchall()
        ]

    # 4. LinkTwin geo & per-page Meta insights joined inside DuckDB (multi-phone LinkTwin merge)
    lt_cache_inputs: list[tuple[str, dict[str, Any], float]] = []
    for ph_label, ph_dir in (("phone1", p1_dir), ("phone2", p2_dir), ("phone4", p4_dir)):
        lt_path = ph_dir / "station-node-control/data/block5_linktwin_cache.json"
        lt_data = _load_json(lt_path)
        if isinstance(lt_data, dict) and lt_data:
            lt_cache_inputs.append((ph_label, lt_data, _cache_freshness_ts(lt_data, lt_path)))
    primary_lt, per_slug_geo, slug_clicks, linktwin_caches_merged = merge_linktwin_caches(lt_cache_inputs)

    p1_bm = _load_json(p1_dir / "station-node-control/data/block8_meta_cache.json")
    p2_bm = _load_json(p2_dir / "station-node-control/data/block8_meta_cache.json")
    p4_bm = _load_json(p4_dir / "station-node-control/data/block8_meta_cache.json")
    p1_mc = _load_json(p1_dir / "station-node-control/data/phase2_official_api_state.json")

    reg_rows: list[dict[str, Any]] = []
    for ph, reg_path in (
        ("phone1", p1_dir / "station-node-control/data/pages_registry.json"),
        ("phone2", p2_dir / "station-node-control/data/pages_registry.json"),
        ("phone4", p4_dir / "station-node-control/data/pages_registry.json"),
    ):
        raw_reg = _load_json(reg_path)
        items = raw_reg if isinstance(raw_reg, list) else (raw_reg.get("pages") or [])
        for pg in items:
            if isinstance(pg, dict) and pg.get("page_key"):
                reg_rows.append({"phone": ph, **pg})

    slug_map: dict[str, dict[str, str]] = {}
    for pg in reg_rows:
        pk = str(pg.get("page_key"))
        for role in ("bio_link", "dm_link"):
            url = str(pg.get(role) or "").strip()
            if url:
                slug_map[url.rstrip("/").split("/")[-1]] = {
                    "phone": pg["phone"],
                    "page_key": pk,
                    "role": role,
                }

    geo = primary_lt.get("geo") or {}
    countries = geo.get("countries") or {}

    raw_clicks = int(geo.get("total_parsed") or (primary_lt.get("account") or {}).get("period_total") or 0)
    morocco_dev_clicks = int(countries.get("Morocco") or geo.get("morocco_dev_clicks") or 0)
    us_clicks = int(countries.get("United States") or geo.get("us_clicks") or 0)
    pr_clicks = int(countries.get("Puerto Rico") or 0)
    us_pr_clicks = us_clicks + pr_clicks
    external_clicks = max(0, raw_clicks - morocco_dev_clicks)
    latam_other_clicks = max(0, external_clicks - us_pr_clicks)

    # Register page-level facts into DuckDB temp table for clean SQL aggregation & P&L splits
    if str(VIEWER_DIR) not in sys.path:
        sys.path.insert(0, str(VIEWER_DIR))
    from collect_metrics import extract_page_banner_metrics, extract_page_content_views_fallback

    phone_cache = _load_json(audit_root.parent / "phone_cache.json")
    page_records: list[tuple[Any, ...]] = []
    page_meta_lookup: dict[str, dict[str, Any]] = {}
    for ph, bm in (("phone1", p1_bm), ("phone2", p2_bm), ("phone4", p4_bm)):
        raw_content_rows = bm.get("content_rows") or []
        banners = extract_page_banner_metrics(raw_content_rows)
        content_views = extract_page_content_views_fallback(raw_content_rows, ph)
        cached_phone = phone_cache.get(ph) if isinstance(phone_cache, dict) else None
        cached_bp = (
            cached_phone.get("by_page")
            if isinstance(cached_phone, dict) and isinstance(cached_phone.get("by_page"), dict)
            else {}
        )
        for pk, pdata in (bm.get("by_page") or {}).items():
            pk_low = str(pk).strip().lower()
            merged = {"phone": ph, **pdata}
            if not merged.get("ok") and int(merged.get("views") or 0) == 0:
                prev = cached_bp.get(pk) or cached_bp.get(pk_low)
                if isinstance(prev, dict) and int(prev.get("views") or 0) > 0:
                    merged = {"phone": ph, **prev, "stale_lkg": True}
            b = banners.get(pk) or banners.get(pk_low) or {}
            if int(merged.get("views") or 0) == 0 and int(b.get("views") or 0) > 0:
                merged["views"] = int(b["views"])
            if int(merged.get("net_follows") or merged.get("follows") or 0) == 0 and int(b.get("follows") or 0) > 0:
                merged["follows"] = int(b["follows"])
            if int(merged.get("views") or 0) == 0:
                fallback_v = int(content_views.get(pk_low) or 0)
                if fallback_v > 0:
                    merged["views"] = fallback_v
                    merged["views_source"] = "content_rows_dedup_fallback"
            page_meta_lookup[pk] = merged

    # Aggregate external & US bio/dm clicks per page from per_slug geo (tracking MISSING slugs explicitly)
    slug_rows_by_page: dict[str, dict[str, int]] = {}
    missing_geo_slugs: set[str] = set()
    missing_slugs_by_page: dict[str, set[str]] = {}
    merged_slug_clicks: dict[str, int] = {str(k): int(v or 0) for k, v in slug_clicks.items()}
    for sl, g_entry in per_slug_geo.items():
        if sl not in merged_slug_clicks and isinstance(g_entry, dict):
            merged_slug_clicks[sl] = int(g_entry.get("clicks") or 0)
    has_per_slug_geo = bool(per_slug_geo)

    for slug, cnt in merged_slug_clicks.items():
        if cnt <= 0:
            continue
        meta = slug_map.get(slug, {"phone": "legacy", "page_key": "legacy", "role": "legacy"})
        pk = meta["page_key"]
        g = per_slug_geo.get(slug)
        ext, us_pr, ma = parse_slug_geo_metrics(cnt, g, has_per_slug_geo=has_per_slug_geo)
        if ext is None or us_pr is None or ma is None:
            missing_geo_slugs.add(slug)
            missing_slugs_by_page.setdefault(pk, set()).add(slug)
            continue
        slot = slug_rows_by_page.setdefault(
            pk, {"bio_ext": 0, "bio_us": 0, "dm_ext": 0, "dm_us": 0, "ma_dev": 0}
        )
        slot["ma_dev"] += ma
        if meta["role"] == "dm_link":
            slot["dm_ext"] += ext
            slot["dm_us"] += us_pr
        else:
            slot["bio_ext"] += ext
            slot["bio_us"] += us_pr

    # Track per-page registered slug geo presence (PRESENT / MISSING / ZERO_CLICKS / UNREGISTERED)
    page_geo_meta: dict[str, dict[str, Any]] = {}
    for pk in page_meta_lookup:
        reg = next((r for r in reg_rows if r.get("page_key") == pk), {})
        p_missing = set(missing_slugs_by_page.get(pk) or ())
        role_status: dict[str, str] = {}
        for role in ("bio_link", "dm_link"):
            url = str(reg.get(role) or "").strip()
            sl = url.rstrip("/").split("/")[-1] if url else ""
            if not sl:
                role_status[role] = "UNREGISTERED"
            elif sl in per_slug_geo:
                role_status[role] = "PRESENT"
            elif has_per_slug_geo:
                if sl in merged_slug_clicks and merged_slug_clicks[sl] == 0:
                    role_status[role] = "ZERO_CLICKS"
                else:
                    role_status[role] = "MISSING"
                    missing_geo_slugs.add(sl)
                    p_missing.add(sl)
            else:
                role_status[role] = "UNAVAILABLE"
        page_geo_meta[pk] = {
            "bio_geo_status": role_status["bio_link"],
            "dm_geo_status": role_status["dm_link"],
            "missing_geo_slugs": sorted(p_missing),
        }

    for pk, pdata in page_meta_lookup.items():
        cl = slug_rows_by_page.get(pk, {"bio_ext": 0, "bio_us": 0, "dm_ext": 0, "dm_us": 0, "ma_dev": 0})
        reg = next((r for r in reg_rows if r.get("page_key") == pk), {})
        page_records.append(
            (
                pk,
                pdata["phone"],
                bool(reg.get("manychat_managed", False)),
                pk in PHONE4_PARTNER_PAGES,
                int(pdata.get("views") or 0),
                int(pdata.get("viewers") or 0),
                float(pdata.get("hold_3s_pct") or 0.0),
                int(pdata.get("visits") or 0),
                int(pdata.get("follows") or 0),
                cl["bio_ext"],
                cl["bio_us"],
                cl["dm_ext"],
                cl["dm_us"],
                cl["ma_dev"],
            )
        )

    con.execute(
        """
        CREATE TEMP TABLE page_funnel (
            page_key VARCHAR,
            phone VARCHAR,
            manychat_managed BOOLEAN,
            is_partner_50_50 BOOLEAN,
            views BIGINT,
            viewers BIGINT,
            hold_3s_pct DOUBLE,
            visits BIGINT,
            follows BIGINT,
            bio_ext_clicks BIGINT,
            bio_us_clicks BIGINT,
            dm_ext_clicks BIGINT,
            dm_us_clicks BIGINT,
            morocco_dev_clicks BIGINT
        )
        """
    )
    if page_records:
        con.executemany(
            "INSERT INTO page_funnel VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            page_records,
        )

    fleet_agg = con.execute(
        """
        SELECT
            COALESCE(SUM(views), 0)::BIGINT,
            COALESCE(SUM(visits), 0)::BIGINT,
            COALESCE(SUM(follows), 0)::BIGINT,
            COALESCE(SUM(bio_ext_clicks), 0)::BIGINT,
            COALESCE(SUM(bio_us_clicks), 0)::BIGINT,
            COALESCE(SUM(CASE WHEN is_partner_50_50 THEN bio_us_clicks + dm_us_clicks ELSE 0 END), 0)::BIGINT
        FROM page_funnel
        """
    ).fetchone()
    total_views, total_visits, total_follows, page_bio_ext, page_bio_us, partner_us_clicks = [int(x) for x in fleet_agg]

    per_page_rows = con.execute(
        """
        SELECT
            page_key, phone, manychat_managed, is_partner_50_50,
            views, hold_3s_pct, visits, bio_ext_clicks, bio_us_clicks, dm_ext_clicks, dm_us_clicks,
            morocco_dev_clicks,
            ROUND(100.0 * views / NULLIF(SUM(views) OVER (), 0), 2) AS view_share_pct,
            ROUND(100.0 * bio_ext_clicks / NULLIF(visits, 0), 2) AS bio_ctr_pct,
            ROUND(100.0 * bio_us_clicks / NULLIF(bio_ext_clicks, 0), 2) AS us_bio_share_pct
        FROM page_funnel
        ORDER BY views DESC
        """
    ).fetchall()
    per_page = []
    for r in per_page_rows:
        gmeta = page_geo_meta.get(r[0]) or {"bio_geo_status": "UNREGISTERED", "dm_geo_status": "UNREGISTERED", "missing_geo_slugs": []}
        bio_us_i, dm_us_i = int(r[8]), int(r[10])
        per_page.append(
            {
                "page_key": r[0],
                "phone": r[1],
                "manychat_managed": bool(r[2]),
                "is_partner_50_50": bool(r[3]),
                "views": int(r[4]),
                "hold_3s_pct": round(float(r[5]), 1),
                "visits": int(r[6]),
                "bio_ext_clicks": int(r[7]),
                "bio_us_clicks": bio_us_i,
                "bio_geo_status": gmeta["bio_geo_status"],
                "bio_us_clicks_verified": None if gmeta["bio_geo_status"] == "MISSING" else bio_us_i,
                "dm_ext_clicks": int(r[9]),
                "dm_us_clicks": dm_us_i,
                "dm_geo_status": gmeta["dm_geo_status"],
                "dm_us_clicks_verified": None if gmeta["dm_geo_status"] == "MISSING" else dm_us_i,
                "missing_geo_slugs": gmeta["missing_geo_slugs"],
                "morocco_dev_clicks": int(r[11]),
                "view_share_pct": float(r[12] or 0.0),
                "bio_ctr_pct": float(r[13] or 0.0),
                "us_bio_share_pct": float(r[14] or 0.0),
            }
        )

    est_net_comm_150 = round(lens["sales_usd"] * BIO_COMMISSION_MULTIPLIER, 2)
    net_epc_usd = round(est_net_comm_150 / max(1, us_pr_clicks), 2)
    # Phone #4 50/50 split readiness (pro-rated by US clicks until separate Lens tag arrives)
    partner_share_ratio = partner_us_clicks / max(1, us_pr_clicks)
    partner_gross_comm = round(est_net_comm_150 * partner_share_ratio, 2)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    # macOS ru_maxrss is in bytes; Linux is KiB
    ru_maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_mb = round(ru_maxrss / (1024.0 * 1024.0) if sys.platform == "darwin" else ru_maxrss / 1024.0, 2)

    con.close()

    now_dt = datetime.datetime.now(datetime.timezone.utc)
    mature_cutoff_utc = (now_dt - datetime.timedelta(hours=ORDERS_ATTRIBUTION_LAG_HOURS)).isoformat()

    report = {
        "generated_at_utc": now_dt.isoformat(),
        "engine": f"duckdb-{duckdb.__version__}",
        "audit_root": str(audit_root),
        "linktwin_caches_merged": linktwin_caches_merged,
        "missing_geo_slugs": sorted(missing_geo_slugs),
        "attribution_lag_policy": {
            "orders_lag_hours": ORDERS_ATTRIBUTION_LAG_HOURS,
            "clicks_lag_hours": CLICKS_ATTRIBUTION_LAG_HOURS,
            "mature_cohort_min_age_hours": MATURE_COHORT_MIN_AGE_HOURS,
            "lag_window_status": "PENDING_48H_LAG",
            "do_not_divide_recent_orders_by_recent_clicks": True,
            "mature_cutoff_utc": mature_cutoff_utc,
            "leading_signals_0h_lag": ["views", "linktwin_us_clicks"],
            "note": (
                "Amazon Attribution Orders carry a 48h lag (T-48h..T0 = PENDING_48H_LAG); "
                "Linktw.in US clicks are real-time (0h lag). Never divide recent orders by recent clicks; "
                "evaluate order/RPM cohorts only at MATURE <= T-48h (T+72h full cohort)."
            ),
        },
        "benchmark": {
            "elapsed_ms": elapsed_ms,
            "peak_rss_mb": peak_rss_mb,
            "pass_latency_lt_1000ms": elapsed_ms < 1000.0,
        },
        "waterfall": {
            "total_views": total_views,
            "total_visits": total_visits,
            "total_follows": total_follows,
            "raw_clicks": raw_clicks,
            "morocco_dev_clicks": morocco_dev_clicks,
            "external_clicks": external_clicks,
            "us_clicks": us_clicks,
            "pr_clicks": pr_clicks,
            "us_pr_clicks": us_pr_clicks,
            "latam_other_clicks": latam_other_clicks,
            "lens_atc": lens["atc"],
            "lens_orders": lens["orders"],
            "lens_sales_usd": lens["sales_usd"],
            "est_net_comm_150_usd": est_net_comm_150,
            "net_epc_us_click_usd": net_epc_usd,
            "orders_needed_40k_net": math.ceil(40000.0 / max(1.0, (est_net_comm_150 / max(1, lens["orders"])))),
        },
        "surrogate_kpis_95ci": {
            "view_to_ext_click": wilson_ci(external_clicks, total_views),
            "view_to_us_pr_click": wilson_ci(us_pr_clicks, total_views),
            "visit_to_bio_ext_click": wilson_ci(page_bio_ext, total_visits),
            "us_click_to_atc": wilson_ci(lens["atc"], us_pr_clicks),
            "us_click_to_order": wilson_ci(lens["orders"], us_pr_clicks),
            "atc_to_order": wilson_ci(lens["orders"], lens["atc"]),
            "us_share_of_external": wilson_ci(us_pr_clicks, external_clicks),
        },
        "manychat_phase2": {
            "events_total": int(p1_mc.get("events_total") or 0),
            "webhook_401_count": int(p1_mc.get("webhook_401_count") or 0),
            "pages": p1_mc.get("pages") or {},
        },
        "buyer_funnel_p1": {
            "inbound_messages": inbound_msgs_total,
            "stages": buyer_stages,
        },
        "failure_pareto": chronicle_summary,
        "partner_phone4_pnl_50_50": {
            "partner_pages": sorted(PHONE4_PARTNER_PAGES),
            "partner_us_clicks": partner_us_clicks,
            "est_partner_gross_comm_usd": partner_gross_comm,
            "owner_50_usd": round(partner_gross_comm * 0.5, 2),
            "partner_50_usd": round(partner_gross_comm * 0.5, 2),
        },
        "per_page": per_page,
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Station v2 DuckDB Attribution Waterfall & Surrogate KPI Engine")
    ap.add_argument("--audit-root", type=Path, default=SYNC_CACHE_DIR, help="Directory with phone1/ & phone2/ raw snapshots")
    ap.add_argument("--sync", action="store_true", help="Pull fresh read-only DBs & JSON caches from Phone #1 & #2 over SSH")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output JSON report path")
    ap.add_argument("--json", action="store_true", help="Print full JSON to stdout")
    args = ap.parse_args()

    if args.sync:
        sync_res = sync_raw_snapshots(args.audit_root)
        print(f"SYNC_OK: {json.dumps(sync_res['phones'])}", file=sys.stderr)

    rep = run_duckdb_waterfall(args.audit_root, out_json=args.out)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        w = rep["waterfall"]
        ci = rep["surrogate_kpis_95ci"]
        fp = rep["failure_pareto"]
        bm = rep["benchmark"]
        print(
            f"DUCKDB_WATERFALL OK ({bm['elapsed_ms']}ms, RSS={bm['peak_rss_mb']}MB) | "
            f"views={w['total_views']:,} visits={w['total_visits']:,} "
            f"ext_clicks={w['external_clicks']} (MA_dev={w['morocco_dev_clicks']}) "
            f"us_pr={w['us_pr_clicks']} ({ci['us_share_of_external']['pct']}%) | "
            f"ATC={w['lens_atc']} ({ci['us_click_to_atc']['pct']}%) "
            f"orders={w['lens_orders']} (US_CVR={ci['us_click_to_order']['pct']}% [{ci['us_click_to_order']['ci_low']}-{ci['us_click_to_order']['ci_high']}%]) "
            f"GMV=${w['lens_sales_usd']:.2f} NetComm150=${w['est_net_comm_150_usd']:.2f} EPC=${w['net_epc_us_click_usd']:.2f} | "
            f"HL_occ={fp['header_lock_occurrences']:,} (DM_mismatch={fp['header_lock_dm_occurrences']:,})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
