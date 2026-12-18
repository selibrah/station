#!/usr/bin/env python3
"""
compile_agent_context.py — Station Memory OS v1 Scoped Brief Compiler (<=10,000 chars / <=2,500 est tokens).

Compiles deterministic, role-tailored context briefs from live Tier-0 planes:
  1. state/world_state.json via scripts/compile_world_state.py (lazy auto-refresh if age > ttl_s; EXPIRED_REFUSED=null)
  2. ops/directives_index.json (filtered live against now_ts so expired directives never appear active)
  3. scripts/station_mem.py (BM25 + recent non-superseded institutional ledger events)
  4. state/leases.json via scripts/station_refinery.py (active hardware + code-path/glob sibling leases)
  5. evals/gold.jsonl (scope-matched regression invariants)

Roles:
  - ceo      : Constitutional locks + live world_state KPIs + active directives + open P0s + sibling leases + last 10 decisions
  - builder  : Hard locks + live scoped state + forbidden sibling-leased paths + scoped ledger events + matching gold traps
  - verifier : BLIND CLEAN-ROOM MODE — hard locks + acceptance contract + gold invariants + fresh telemetry ONLY;
               mechanically excludes ALL events/discoveries/narratives authored by --exclude-conv
  - auditor  : Same blind isolation as verifier + raw primary DB/log paths for //BLIND audit
  - phone_op : Device locks (P2/P4 wifi_on==0, geckoview-140-esr) + frozen page roster + Marisol guard + live Refinery lock table

Pure Python stdlib (0 daemons, 0 LLM tokens, $0.00 spend, 0 external HTTP calls).
"""
from __future__ import annotations

import argparse
import ast
import datetime
import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(DEFAULT_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEFAULT_REPO_ROOT))

from scripts.compile_world_state import (  # noqa: E402
    MAX_WORLD_STATE_BYTES,
    WORLD_STATE_TTL_S,
    compile_world_state,
    serialize_world_state_bounded,
    write_world_state_atomic,
)
from scripts.station_mem import query_events, recall_events  # noqa: E402
from scripts.station_refinery import status_leases  # noqa: E402

VALID_ROLES = ("ceo", "builder", "verifier", "auditor", "phone_op")
HARD_MAX_CHARS = 10_000
HARD_MAX_TOKENS = 2_500
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")
_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "this",
        "that",
        "scripts",
        "tests",
        "json",
        "py",
        "md",
        "ops",
        "state",
    }
)


def _iso_utc(ts: float) -> str:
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


def _parse_csv_items(raw_items: list[str] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items or []:
        for part in str(item).split(","):
            s = part.strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def _scope_tokens(scopes: list[str]) -> list[str]:
    toks: list[str] = []
    seen: set[str] = set()
    for sc in scopes:
        for t in _TOKEN_RE.findall(sc.lower()):
            if len(t) >= 2 and t not in _STOP_WORDS and t not in seen:
                seen.add(t)
                toks.append(t)
    return toks


def _safe_float(val: Any, default: float) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _as_dict(val: Any) -> dict[str, Any]:
    return val if isinstance(val, dict) else {}


def _as_list(val: Any) -> list[Any]:
    return val if isinstance(val, list) else []


def _mk_expired_field(orig: Any, stale_reason: str, fallback_as_of: Any = None) -> dict[str, Any]:
    orig_as_of = orig.get("as_of_utc") if isinstance(orig, dict) else fallback_as_of
    return {
        "value": None,
        "as_of_utc": orig_as_of,
        "freshness_state": "EXPIRED_REFUSED",
        "stale_reason": stale_reason,
    }


def _fail_closed_expired_world_state(existing: dict[str, Any], stale_reason: str) -> dict[str, Any]:
    """Fail-closed sanitize an expired world_state.json under --no-refresh so zero stale values leak."""
    out: dict[str, Any] = dict(existing)
    orig_as_of = existing.get("as_of_utc")
    refused: set[str] = {str(x) for x in _as_list(existing.get("expired_refused_fields")) if x}

    def _refuse(key_path: str, orig_val: Any) -> dict[str, Any]:
        refused.add(key_path)
        return _mk_expired_field(orig_val, stale_reason, fallback_as_of=orig_as_of)

    hl_raw = _as_dict(existing.get("hard_locks"))
    out["hard_locks"] = {
        "morocco_dev_clicks": _refuse("hard_locks.morocco_dev_clicks", hl_raw.get("morocco_dev_clicks")),
        "p2_wifi_on": _refuse("hard_locks.p2_wifi_on", hl_raw.get("p2_wifi_on")),
        "p4_wifi_on": _refuse("hard_locks.p4_wifi_on", hl_raw.get("p4_wifi_on")),
        "marisol_ab_frozen": _refuse("hard_locks.marisol_ab_frozen", hl_raw.get("marisol_ab_frozen")),
        "maya_active_count": _refuse("hard_locks.maya_active_count", hl_raw.get("maya_active_count")),
    }

    fh_raw = _as_dict(existing.get("fleet_health"))
    out["fleet_health"] = {
        "immune_overall_status": _refuse("fleet_health.immune_overall_status", fh_raw.get("immune_overall_status")),
        "p0_count": _refuse("fleet_health.p0_count", fh_raw.get("p0_count")),
        "p1_count": _refuse("fleet_health.p1_count", fh_raw.get("p1_count")),
        "phones_ssh_ok": _refuse("fleet_health.phones_ssh_ok", fh_raw.get("phones_ssh_ok")),
        "freshness_state": "EXPIRED_REFUSED",
    }

    kpis_raw = _as_dict(existing.get("kpis"))
    runway_raw = _as_dict(kpis_raw.get("runway_days_by_device"))
    runway_sanitized: dict[str, Any] = {}
    for dev in ("phone1", "phone2", "phone4"):
        if dev in runway_raw:
            runway_sanitized[dev] = _refuse(f"kpis.runway_days_by_device.{dev}", runway_raw.get(dev))
    out["kpis"] = {
        "revenue_30d_mature_usd": _refuse("kpis.revenue_30d_mature_usd", kpis_raw.get("revenue_30d_mature_usd")),
        "us_clicks_by_page": _refuse("kpis.us_clicks_by_page", kpis_raw.get("us_clicks_by_page")),
        "flow_credits_remaining": _refuse("kpis.flow_credits_remaining", kpis_raw.get("flow_credits_remaining")),
        "runway_days_by_device": runway_sanitized,
        "company_os_truth_score": _refuse("kpis.company_os_truth_score", kpis_raw.get("company_os_truth_score")),
        "company_os_verdict": _refuse("kpis.company_os_verdict", kpis_raw.get("company_os_verdict")),
    }
    out["git"] = _as_dict(existing.get("git"))
    out["open_p0_blockers"] = _as_list(existing.get("open_p0_blockers"))
    out["expired_refused_fields"] = sorted(refused)
    out["world_state_expired_refused"] = True
    out["world_state_stale_reason"] = stale_reason
    return out


def _enforce_world_state_freshness(ws: dict[str, Any], now: float) -> dict[str, Any]:
    """Sanitize section types and enforce per-field 2*max_age_s EXPIRED_REFUSED governance."""
    out: dict[str, Any] = dict(ws)
    out["git"] = _as_dict(ws.get("git"))
    hl = dict(_as_dict(ws.get("hard_locks")))
    fh = dict(_as_dict(ws.get("fleet_health")))
    kpis = dict(_as_dict(ws.get("kpis")))
    refused: set[str] = {str(x) for x in _as_list(ws.get("expired_refused_fields")) if x}

    def _check_field(key_path: str, field: Any) -> Any:
        if not isinstance(field, dict):
            return field
        fstate = str(field.get("freshness_state") or "").upper()
        if fstate == "EXPIRED_REFUSED" or field.get("value") is None:
            refused.add(key_path)
            return field
        f_as_of = _parse_iso_ts(field.get("as_of_utc"))
        max_age = _safe_float(field.get("max_age_s"), 0.0)
        if f_as_of is not None and max_age > 0.0:
            age_s = max(0.0, now - f_as_of)
            if age_s > 2.0 * max_age:
                refused.add(key_path)
                return _mk_expired_field(
                    field,
                    f"{key_path} age {int(round(age_s))}s > 2*max_age_s ({int(round(2.0 * max_age))}s)",
                )
        return field

    for k in ("morocco_dev_clicks", "p2_wifi_on", "p4_wifi_on"):
        if k in hl:
            hl[k] = _check_field(f"hard_locks.{k}", hl[k])

    for k in ("revenue_30d_mature_usd", "us_clicks_by_page", "flow_credits_remaining", "company_os_truth_score"):
        if k in kpis:
            kpis[k] = _check_field(f"kpis.{k}", kpis[k])

    runway = dict(_as_dict(kpis.get("runway_days_by_device")))
    if runway:
        for dev in list(runway.keys()):
            runway[dev] = _check_field(f"kpis.runway_days_by_device.{dev}", runway[dev])
        kpis["runway_days_by_device"] = runway

    out["hard_locks"] = hl
    out["fleet_health"] = fh
    out["kpis"] = kpis
    out["open_p0_blockers"] = _as_list(ws.get("open_p0_blockers"))
    out["expired_refused_fields"] = sorted(refused)
    out["world_state_expired_refused"] = bool(ws.get("world_state_expired_refused"))
    return out


def _load_or_refresh_world_state(
    repo_root: Path,
    now: float,
    *,
    no_refresh: bool = False,
) -> tuple[dict[str, Any], bool]:
    ws_path = repo_root / "state" / "world_state.json"
    existing = _read_json(ws_path)
    if isinstance(existing, dict):
        as_of_ts = _parse_iso_ts(existing.get("as_of_utc"))
        raw_ttl = existing.get("ttl_s")
        ttl_s = _safe_float(raw_ttl, -1.0) if raw_ttl is not None else float(WORLD_STATE_TTL_S)
        is_fresh = as_of_ts is not None and ttl_s > 0.0 and (now - as_of_ts) <= ttl_s
        if is_fresh:
            return _enforce_world_state_freshness(existing, now), False
        if no_refresh:
            if as_of_ts is None:
                reason = "world_state.json missing or invalid as_of_utc (--no-refresh)"
            elif ttl_s <= 0.0:
                reason = f"world_state.json corrupt ttl_s={raw_ttl!r} (--no-refresh)"
            else:
                age_s = int(round(max(0.0, now - as_of_ts)))
                reason = f"world_state.json expired (age={age_s}s > ttl_s={int(round(ttl_s))}s; --no-refresh)"
            return _fail_closed_expired_world_state(existing, reason), False
    compiled = compile_world_state(repo_root=repo_root, now_ts=now)
    if not no_refresh:
        try:
            text = serialize_world_state_bounded(compiled, max_bytes=MAX_WORLD_STATE_BYTES)
            write_world_state_atomic(repo_root, ws_path, text)
        except Exception:
            pass
    return _enforce_world_state_freshness(compiled, now), True


def _load_active_directives(repo_root: Path, now: float, scope_toks: list[str], role: str) -> list[dict[str, Any]]:
    """Load ops/directives_index.json and strictly drop expired/revoked directives as of now."""
    data = _read_json(repo_root / "ops" / "directives_index.json")
    if not isinstance(data, dict):
        return []
    raw_dirs = data.get("directives")
    if not isinstance(raw_dirs, list):
        return []
    active: list[dict[str, Any]] = []
    for d in raw_dirs:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        status = str(d.get("status") or "").upper()
        if status != "ACTIVE":
            continue
        exp_ts = _parse_iso_ts(d.get("expires_at_utc"))
        if exp_ts is not None and exp_ts <= now:
            continue
        active.append(d)

    if role == "ceo" or not scope_toks:
        return active
    scored: list[tuple[int, dict[str, Any]]] = []
    tok_set = set(scope_toks)
    for d in active:
        d_scopes = {str(s).lower() for s in _as_list(d.get("scopes"))}
        text_toks = set(_TOKEN_RE.findall(f"{d.get('id','')} {d.get('title','')} {d.get('summary','')}".lower()))
        score = len(tok_set & d_scopes) * 3 + len(tok_set & text_toks)
        scored.append((score, d))
    scored.sort(key=lambda x: (-x[0], str(x[1].get("id") or "")))
    return [d for _, d in scored]


def _fmt_gated(field: Any) -> str:
    """Render a freshness-gated world_state field; NEVER invent fallback values for EXPIRED_REFUSED."""
    if not isinstance(field, dict):
        return "null" if field is None else str(field)
    fstate = str(field.get("freshness_state") or "UNKNOWN").upper()
    val = field.get("value")
    if fstate == "EXPIRED_REFUSED" or val is None:
        reason = str(field.get("stale_reason") or "expired").strip()
        return f"null [EXPIRED_REFUSED: {reason[:90]}]"
    if fstate == "STALE_WARN":
        return f"{val} [STALE_WARN]"
    return str(val)


def _load_filtered_discoveries(
    repo_root: Path,
    now: float,
    excluded_lower: set[str],
    *,
    blind_mode: bool,
    limit: int = 5,
) -> tuple[list[dict[str, Any]], int]:
    path = repo_root / "state" / "discoveries.jsonl"
    if not path.is_file():
        return [], 0
    cutoff = now - 72 * 3600.0
    kept: list[dict[str, Any]] = []
    excluded_cnt = 0
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        authors = {
            str(obj.get(k) or "").strip().lower()
            for k in ("producer_conv_id", "conv_id", "owner_conv_id", "author_conv_id")
            if obj.get(k)
        }
        if authors & excluded_lower:
            excluded_cnt += 1
            continue
        ts_parsed = _parse_iso_ts(obj.get("ts_utc"))
        ts = ts_parsed if ts_parsed is not None else _safe_float(obj.get("ts"), 0.0)
        if ts > 0 and ts < cutoff:
            continue
        if blind_mode and excluded_lower:
            # In blind mode with an excluded producer, drop anonymous/unattributed discoveries too
            if not authors:
                excluded_cnt += 1
                continue
        kept.append(
            {
                "ts_utc": obj.get("ts_utc") or (_iso_utc(ts) if ts > 0 else ""),
                "producer_conv_id": str(obj.get("producer_conv_id") or obj.get("conv_id") or ""),
                "summary": str(obj.get("summary") or "")[:140],
            }
        )
    return kept[-limit:], excluded_cnt


def _load_ledger_events(
    repo_root: Path,
    role: str,
    scope_toks: list[str],
    excluded_lower: set[str],
    *,
    limit: int = 10,
) -> tuple[list[dict[str, Any]], int]:
    """Query/recall non-superseded ledger events while mechanically excluding excluded_lower conv IDs."""
    # Verifier/auditor blind mode only reads verified/constitutional/non-excluded institutional memory
    candidates: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    sql_exclude: list[str] | None = sorted(excluded_lower) if excluded_lower else None

    if scope_toks:
        try:
            rec = recall_events(
                repo_root,
                " ".join(scope_toks[:8]),
                limit=limit * 2,
                source="decision",
                include_superseded=False,
                exclude_conv=sql_exclude,
            )
            for row in rec.get("results") or []:
                eid = str(row.get("event_id") or "")
                if eid and eid not in seen_ids:
                    seen_ids.add(eid)
                    candidates.append(row)
        except Exception:
            pass

    try:
        recent = query_events(
            repo_root,
            source="decision",
            limit=limit * 3,
            include_superseded=False,
            exclude_conv=sql_exclude,
        )
        for row in recent.get("results") or []:
            eid = str(row.get("event_id") or "")
            if eid and eid not in seen_ids:
                seen_ids.add(eid)
                candidates.append(row)
    except Exception:
        pass

    # Also count how many decision rows were excluded by --exclude-conv (for audit telemetry only)
    excluded_cnt = 0
    if excluded_lower:
        try:
            all_recent = query_events(repo_root, source="decision", limit=200, include_superseded=False)
            for row in all_recent.get("results") or []:
                pconv = str(row.get("producer_conv_id") or "").strip().lower()
                if pconv in excluded_lower:
                    excluded_cnt += 1
        except Exception:
            pass

    # Defense-in-depth Python filter: mechanically guarantee ZERO rows authored by excluded_lower
    filtered: list[dict[str, Any]] = []
    for row in candidates:
        pconv = str(row.get("producer_conv_id") or "").strip().lower()
        if pconv in excluded_lower:
            continue
        if role in ("verifier", "auditor") and excluded_lower:
            # Also exclude any event whose verifier is the excluded builder (should never happen, belt-and-suspenders)
            vconv = str(row.get("verifier_conv_id") or "").strip().lower()
            if vconv in excluded_lower:
                continue
        filtered.append(row)
        if len(filtered) >= limit:
            break

    return filtered, excluded_cnt


def _load_matching_gold_evals(repo_root: Path, scope_toks: list[str], *, limit: int = 5) -> list[dict[str, Any]]:
    gp = repo_root / "evals" / "gold.jsonl"
    if not gp.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for ln in gp.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict) and obj.get("id"):
            rows.append(obj)
    if not rows:
        return []
    if not scope_toks:
        return rows[-limit:]
    tok_set = set(scope_toks)
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, g in enumerate(rows):
        blob = " ".join(
            str(g.get(k) or "") for k in ("id", "category", "failure_mode", "invariant", "verified_by", "title")
        ).lower()
        gtoks = set(_TOKEN_RE.findall(blob))
        overlap = len(tok_set & gtoks)
        if overlap > 0:
            scored.append((overlap, idx, g))
    if not scored:
        return rows[-min(3, limit) :]
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [g for _, _, g in scored[:limit]]


def _load_phone_op_roster(repo_root: Path) -> list[dict[str, Any]]:
    """Read local frozen page roster (zero HTTP calls, zero dynamic imports)."""
    json_path = repo_root / "apps" / "node-control" / "data" / "pages_registry.json"
    pages_raw: list[Any] | None = None
    if json_path.is_file():
        loaded = _read_json(json_path)
        if isinstance(loaded, list):
            pages_raw = loaded
        elif isinstance(loaded, dict) and isinstance(loaded.get("pages"), list):
            pages_raw = loaded["pages"]
    if pages_raw is None:
        py_path = repo_root / "apps" / "node-control" / "pages_registry.py"
        if py_path.is_file():
            try:
                tree = ast.parse(py_path.read_text(encoding="utf-8", errors="replace"))
                for node in tree.body:
                    val_node = None
                    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "DEFAULT_PAGES":
                        val_node = node.value
                    elif isinstance(node, ast.Assign):
                        for tgt in node.targets:
                            if isinstance(tgt, ast.Name) and tgt.id == "DEFAULT_PAGES":
                                val_node = node.value
                    if val_node is not None:
                        parsed = ast.literal_eval(val_node)
                        if isinstance(parsed, list):
                            pages_raw = parsed
                            break
            except Exception:
                pages_raw = None

    roster: list[dict[str, Any]] = []
    for item in pages_raw or []:
        if not isinstance(item, dict):
            continue
        if item.get("enabled") is False:
            continue
        pk = str(item.get("page_key") or "").strip()
        if not pk:
            continue
        roster.append(
            {
                "page_key": pk,
                "asset_id": str(item.get("asset_id") or ""),
                "mode": str(item.get("mode") or ""),
                "bio_link": str(item.get("bio_link") or ""),
                "dm_link": str(item.get("dm_link") or ""),
            }
        )
    return roster[:12]


def _render_brief_sections(
    *,
    repo_root: Path,
    role: str,
    scopes: list[str],
    excluded_convs: list[str],
    now: float,
    ws: dict[str, Any],
    directives: list[dict[str, Any]],
    active_leases: list[dict[str, Any]],
    events: list[dict[str, Any]],
    gold_evals: list[dict[str, Any]],
    discoveries: list[dict[str, Any]],
    phone_roster: list[dict[str, Any]],
    max_events: int,
    max_gold: int,
    max_discoveries: int,
    summary_chars: int,
) -> str:
    blind_mode = role in ("verifier", "auditor")
    excluded_lower = {c.lower() for c in excluded_convs}
    git = _as_dict(ws.get("git"))
    hl = _as_dict(ws.get("hard_locks"))
    fh = _as_dict(ws.get("fleet_health"))
    kpis = _as_dict(ws.get("kpis"))
    worker_md = (repo_root / "ops" / "worker.md").as_posix()

    lines: list[str] = [
        f"MANDATORY FIRST READ: Read {worker_md} before anything else.",
        f"# Station Memory OS Scoped Context Brief (role={role})",
        f"- compiled_at_utc: {_iso_utc(now)} | world_state_as_of: {ws.get('as_of_utc')} | git: {git.get('branch')}@{git.get('head')} (dirty={git.get('dirty_tracked')}, untracked={git.get('untracked')})",
        f"- scope: {', '.join(scopes) if scopes else '(global)'}"
        + (f" | blind_exclude_conv: {', '.join(excluded_convs)}" if excluded_convs else ""),
        "",
        "## 1. Constitutional Hard Locks (Zero Exceptions)",
        f"- Zero-Click Lock: morocco_dev_clicks={_fmt_gated(hl.get('morocco_dev_clicks'))} (NEVER curl/HEAD/fetch affiliate URLs)",
        "- 48h Amazon Orders Lag Lock: T-48h..T0 is PENDING_48H_LAG (clicks real-time; Orders/RPM/KILL require MATURE <= T-48h)",
        f"- Hardware & Persona Locks: P2 wifi_on={_fmt_gated(hl.get('p2_wifi_on'))} | P4 wifi_on={_fmt_gated(hl.get('p4_wifi_on'))} | marisol_frozen={_fmt_gated(hl.get('marisol_ab_frozen'))} | retired_persona_active={_fmt_gated(hl.get('maya_active_count'))}",
        "- Immutable Gates: scripts/preflight_browser_guard.py & scripts/pre_ship_media_qa_gate.py (0B diff unless ROOT_COUNTERSIGN=1)",
        "- Fleet Video Laws A+B+C: Native Flow audio only + Remotion minimal montage + fresh Gemini multimodal SHIP audit",
        "- Safety Locks: ELEMENTAL_NO_CLIPBOARD=1 / --no-clipboard | $0.00 spend | 0 new daemons | Builder != Verifier | no direct origin/main push",
        "",
        "## 2. Live World State (EXPIRED_REFUSED=null Strictly Enforced)",
        f"- Fleet Health: status={_fmt_gated(fh.get('immune_overall_status'))} | P0={_fmt_gated(fh.get('p0_count'))} | P1={_fmt_gated(fh.get('p1_count'))} | ssh={_fmt_gated(fh.get('phones_ssh_ok'))}",
        f"- Company OS Gate: verdict={_fmt_gated(kpis.get('company_os_verdict'))} | truth_score={_fmt_gated(kpis.get('company_os_truth_score'))}",
        f"- Revenue (30d mature): {_fmt_gated(kpis.get('revenue_30d_mature_usd'))} | Flow Credits: {_fmt_gated(kpis.get('flow_credits_remaining'))}",
    ]

    if ws.get("world_state_expired_refused"):
        lines.append(
            f"- WORLD_STATE_STATUS: EXPIRED_REFUSED ({ws.get('world_state_stale_reason') or 'stale snapshot refused'})"
        )

    runway = _as_dict(kpis.get("runway_days_by_device"))
    if runway:
        rw_parts = [f"{dev}={_fmt_gated(runway.get(dev))}" for dev in ("phone1", "phone2", "phone4") if dev in runway]
        if rw_parts:
            lines.append(f"- Runway Days: {' | '.join(rw_parts)}")

    us_clicks = _as_dict(kpis.get("us_clicks_by_page"))
    if us_clicks.get("freshness_state") == "EXPIRED_REFUSED":
        lines.append(f"- US Clicks by Page: {_fmt_gated(us_clicks)}")
    elif isinstance(us_clicks.get("value"), dict):
        top_clicks = sorted(
            us_clicks["value"].items(),
            key=lambda kv: (not isinstance(kv[1], (int, float)) or isinstance(kv[1], bool), -_safe_float(kv[1], 0.0)),
        )[:6]
        lines.append("- US Clicks (top): " + ", ".join(f"{k}={v}" for k, v in top_clicks))

    expired_fields = _as_list(ws.get("expired_refused_fields"))
    if expired_fields:
        lines.append(f"- EXPIRED_REFUSED Fields (do NOT guess): {', '.join(str(x) for x in expired_fields)}")

    p0s = _as_list(ws.get("open_p0_blockers"))
    if p0s:
        lines.append(f"- Open P0 Blockers: {', '.join(str(x) for x in p0s[:6])}")

    lines.append("")
    lines.append("## 3. Active Non-Expired Directives")
    if directives:
        for d in directives[:5]:
            exp = d.get("expires_at_utc") or "none"
            lines.append(f"- [{d.get('id')}] (expires={exp}) {str(d.get('summary') or d.get('title') or '')[:summary_chars]}")
    else:
        lines.append("- (none active)")

    lines.append("")
    lines.append("## 4. Active Sibling Leases & Forbidden Paths (state/leases.json)")
    if active_leases:
        for lease in active_leases[:10]:
            owner_id = str(lease.get("owner_conv_id") or lease.get("owner") or "")
            paths_str = ", ".join(str(x) for x in _as_list(lease.get("paths"))) or "-"
            res_str = ", ".join(str(x) for x in _as_list(lease.get("resources"))) or "-"
            ttl_rem = int(round(_safe_float(lease.get("ttl_remaining_sec"), 0.0)))
            if blind_mode and owner_id.lower() in excluded_lower:
                # Never leak excluded builder narrative/purpose in blind verification mode
                lines.append(f"- [{lease.get('lease_id')}] owner=[REDACTED_EXCLUDED] ttl={ttl_rem}s hw={res_str} paths={paths_str}")
            else:
                lines.append(
                    f"- [{lease.get('lease_id')}] owner={owner_id[:16]} role={lease.get('role')} "
                    f"ttl={ttl_rem}s hw={res_str} paths={paths_str}"
                )
    else:
        lines.append("- (no active leases)")

    # Role-specific contract block
    lines.append("")
    if role == "ceo":
        lines.extend(
            [
                "## 5. CEO Command Center Mode",
                "- Keep thread <60k ctx; dispatch heavy work via scripts/dispatch_worker.py (atomic lease + --no-clipboard).",
                f"- Open beads: {ws.get('open_beads_count', 0)} | Gold evals: {ws.get('gold_eval_count', 0)} | Shift at >160k via --ceo-shift (<2 KB delta card).",
            ]
        )
    elif role == "builder":
        lines.extend(
            [
                "## 5. Builder Execution Contract",
                "- Edit ONLY paths leased to your conv_id; PreToolUse denies writes to sibling-leased paths.",
                "- Record receipt in scratch/ with `self_certified: false`; NEVER self-certify (Builder != Verifier).",
                "- Run station_arch_linter.py, replay_eval.py, targeted pytest, and py_compile before handoff.",
            ]
        )
    elif role == "verifier":
        lines.extend(
            [
                "## 5. Verifier Blind Clean-Room Contract",
                "- BLIND MODE ACTIVE: All events, discoveries, and narratives authored by excluded conv(s) were mechanically stripped.",
                "- Verify strictly from raw disk artifacts, unit/negative tests, arch linter, and replay_eval — zero trust in narrative claims.",
            ]
        )
    elif role == "auditor":
        lines.extend(
            [
                "## 5. Blind Auditor Raw Primary Sources (//BLIND //TRUTH)",
                "- BLIND MODE ACTIVE: Excluded producer events/discoveries mechanically stripped.",
                "- Raw primary sources: fleet-performance-viewer/data/duckdb_waterfall_report.json, plans/immune_status.json, scratch/company_os_gate_latest.json, state/decisions.jsonl, evals/gold.jsonl",
            ]
        )
    elif role == "phone_op":
        lines.append("## 5. Phone Operator Frozen Roster & Guardrails")
        lines.append("- Preflight target page_key/asset_id/device & acquire Refinery lock (P1/P2/P4/block7-schedule) BEFORE any phone write.")
        lines.append("- Enforce P2/P4 wifi_on==0, geckoview-140-esr only, Marisol ab_es_pdp_marisol_20261214 frozen.")
        if phone_roster:
            for p in phone_roster[:8]:
                lines.append(
                    f"- {p['page_key']}: asset={p['asset_id']} mode={p['mode']} bio={p['bio_link']} dm={p['dm_link']}"
                )

    if max_events > 0:
        lines.append("")
        lines.append("## 6. Scoped Institutional Ledger Events (Non-Superseded)")
        if events:
            for ev in events[:max_events]:
                lines.append(
                    f"- [{ev.get('kind')}/{ev.get('severity')}] {ev.get('event_id')} ({ev.get('ts_utc')}): "
                    f"{str(ev.get('summary') or '')[:summary_chars]}"
                )
        else:
            lines.append("- (no matching events)")

    if max_gold > 0:
        lines.append("")
        lines.append("## 7. Matching Regression Traps (evals/gold.jsonl)")
        if gold_evals:
            for g in gold_evals[:max_gold]:
                inv = str(g.get("invariant") or g.get("failure_mode") or "")[:summary_chars]
                lines.append(f"- {g.get('id')} ({g.get('category')}): {inv}")
        else:
            lines.append("- (none)")

    if max_discoveries > 0 and discoveries:
        lines.append("")
        lines.append("## 8. Recent Sibling Discoveries (72h)")
        for disc in discoveries[:max_discoveries]:
            lines.append(f"- ({disc.get('ts_utc')}) {str(disc.get('summary') or '')[:summary_chars]}")

    return "\n".join(lines).strip() + "\n"


def compile_agent_context(
    *,
    role: str,
    scope: str | list[str] = "",
    exclude_conv: str | list[str] | None = None,
    repo_root: Path = DEFAULT_REPO_ROOT,
    now_ts: float | None = None,
    max_chars: int = HARD_MAX_CHARS,
    no_refresh: bool = False,
) -> dict[str, Any]:
    """Compile a bounded (<=10,000 chars / <=2,500 est tokens) role-scoped context brief."""
    role_norm = str(role or "").strip().lower()
    if role_norm not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'; valid={VALID_ROLES}")
    if max_chars <= 0 or max_chars > HARD_MAX_CHARS:
        raise ValueError(f"max_chars must be in 1..{HARD_MAX_CHARS} (got {max_chars})")

    t0 = time.perf_counter()
    now = float(now_ts) if now_ts is not None else time.time()
    scopes = _parse_csv_items([scope] if isinstance(scope, str) else list(scope))
    scope_toks = _scope_tokens(scopes)
    excluded_convs = _parse_csv_items(
        [] if exclude_conv is None else ([exclude_conv] if isinstance(exclude_conv, str) else list(exclude_conv))
    )
    excluded_lower = {c.lower() for c in excluded_convs}
    blind_mode = role_norm in ("verifier", "auditor")

    ws, ws_refreshed = _load_or_refresh_world_state(repo_root, now, no_refresh=no_refresh)
    directives = _load_active_directives(repo_root, now, scope_toks, role_norm)

    _, lease_status = status_leases(repo_root / "state" / "leases.json", include_expired=False, now_ts=now)
    active_leases = list(lease_status.get("active_leases") or [])

    events, excluded_events_count = _load_ledger_events(
        repo_root, role_norm, scope_toks, excluded_lower, limit=10
    )
    gold_evals = _load_matching_gold_evals(repo_root, scope_toks, limit=5)
    discoveries, excluded_disc_count = _load_filtered_discoveries(
        repo_root, now, excluded_lower, blind_mode=blind_mode, limit=5
    )
    phone_roster = _load_phone_op_roster(repo_root) if role_norm == "phone_op" else []

    # Progressive structural budget fitting: strictly <= max_chars (<=10,000 chars / <=2,500 est tokens)
    profiles = (
        (10, 5, 5, 180),
        (8, 4, 3, 150),
        (6, 3, 2, 120),
        (4, 2, 0, 100),
        (2, 1, 0, 80),
        (0, 0, 0, 60),
    )
    brief = ""
    chosen_limits = profiles[-1]
    for max_ev, max_g, max_d, sum_c in profiles:
        candidate = _render_brief_sections(
            repo_root=repo_root,
            role=role_norm,
            scopes=scopes,
            excluded_convs=excluded_convs,
            now=now,
            ws=ws,
            directives=directives,
            active_leases=active_leases,
            events=events,
            gold_evals=gold_evals,
            discoveries=discoveries,
            phone_roster=phone_roster,
            max_events=max_ev,
            max_gold=max_g,
            max_discoveries=max_d,
            summary_chars=sum_c,
        )
        brief = candidate
        chosen_limits = (max_ev, max_g, max_d, sum_c)
        if len(brief) <= max_chars:
            break

    if len(brief) > max_chars:
        marker = "\n... [TRUNCATED_TO_HARD_CAP]\n"
        keep = max(0, max_chars - len(marker))
        brief = brief[:keep] + marker[: max_chars - keep]

    char_count = len(brief)
    est_tokens = math.ceil(char_count / 4.0)
    if char_count > HARD_MAX_CHARS or est_tokens > HARD_MAX_TOKENS:
        raise RuntimeError(f"Brief exceeded structural ceiling: {char_count} chars / {est_tokens} tokens")

    # Double-check zero excluded producer events survived in structured output
    included_events = events[: chosen_limits[0]]
    assert all(
        str(ev.get("producer_conv_id") or "").strip().lower() not in excluded_lower for ev in included_events
    ), "Blind isolation invariant violated!"

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ok": True,
        "schema_version": "1.0.0",
        "role": role_norm,
        "scope": scopes,
        "exclude_conv_ids": excluded_convs,
        "blind_mode": blind_mode,
        "compiled_at_utc": _iso_utc(now),
        "world_state_as_of_utc": ws.get("as_of_utc"),
        "world_state_refreshed": ws_refreshed,
        "world_state_expired_refused": bool(ws.get("world_state_expired_refused")),
        "expired_refused_fields": list(_as_list(ws.get("expired_refused_fields"))),
        "active_directive_ids": [d.get("id") for d in directives],
        "active_leases_count": len(active_leases),
        "ledger_events_count": len(included_events),
        "ledger_events": included_events,
        "gold_evals_count": len(gold_evals[: chosen_limits[1]]),
        "discoveries_count": len(discoveries[: chosen_limits[2]]),
        "excluded_events_count": excluded_events_count,
        "excluded_discoveries_count": excluded_disc_count,
        "char_count": char_count,
        "est_tokens": est_tokens,
        "max_chars": max_chars,
        "max_tokens": HARD_MAX_TOKENS,
        "elapsed_ms": elapsed_ms,
        "daemons": 0,
        "brief_markdown": brief,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Station Memory OS v1 Scoped Brief Compiler (<=10,000 chars / <=2,500 est tokens)")
    ap.add_argument("--role", required=True, choices=VALID_ROLES, help="Target agent role profile")
    ap.add_argument("--scope", action="append", default=[], help="Comma-separated or repeatable target paths/topics")
    ap.add_argument("--exclude-conv", action="append", default=[], help="Conversation ID(s) to exclude (blind verifier/auditor mode)")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--now-ts", type=float, default=None, help="Override UTC epoch seconds (tests)")
    ap.add_argument("--max-chars", type=int, default=HARD_MAX_CHARS, help=f"Hard char cap (<= {HARD_MAX_CHARS})")
    ap.add_argument("--no-refresh", action="store_true", help="Do not lazily recompile state/world_state.json")
    ap.add_argument("--json", action="store_true", help="Print structured JSON output including brief_markdown")
    args = ap.parse_args()

    try:
        res = compile_agent_context(
            role=args.role,
            scope=args.scope,
            exclude_conv=args.exclude_conv,
            repo_root=args.repo_root.resolve(),
            now_ts=args.now_ts,
            max_chars=args.max_chars,
            no_refresh=args.no_refresh,
        )
    except Exception as exc:
        err = {"ok": False, "error": str(exc)}
        if args.json:
            print(json.dumps(err, indent=2, ensure_ascii=False))
        else:
            print(f"COMPILE_AGENT_CONTEXT_ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        sys.stdout.write(res["brief_markdown"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
