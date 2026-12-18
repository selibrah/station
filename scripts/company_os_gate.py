#!/usr/bin/env python3
"""
company_os_gate.py — Company OS v2 Outcome-Weighted Fail-Closed Truth Gate (<400 LOC).

Computes 5 un-gameable business KPIs directly from primary data artifacts (0 LLM tokens, $0.00):
  1. 7d_net_comm_run_rate_usd    vs North-Star ($40k/mo) & Stretch ($100k/mo)
  2. verified_us_clicks_by_page  flags active pages with 0 verified US clicks + MA==280 lock
  3. flow_credits_burn_velocity  24h burn vs ~960 cr/day needed before Dec 29 expiry + open_slots_3h
  4. scheduled_runway_days       per device/page (FAIL <4.0d, WARN <7.0d, PASS >=7.0d)
  5. active_p0_count             from plans/immune_status.json + stale sync >2h -> FAIL CLOSED

Never scores 88/100 while P0s are screaming or sync is stale. Runs side-by-side with scripts/hq1..hq6.
"""
from __future__ import annotations

import argparse, datetime, json, sys, time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(DEFAULT_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEFAULT_REPO_ROOT))
from scripts.hq1.gate_bio_plumbing_cro import evaluate_bio_plumbing_cro
DEFAULT_OUT_REL = Path("scratch") / "company_os_gate_latest.json"
COMPAT_OUT_REL = Path("scratch") / "company_os_v2_gate_latest.json"

NORTH_STAR_MONTHLY_USD = 40_000.0
STRETCH_MONTHLY_USD = 100_000.0
MOROCCO_DEV_CLICKS_LOCK = 280
FLOW_DEC29_EXPIRY_TS = datetime.datetime(2026, 12, 29, 19, 52, tzinfo=datetime.timezone.utc).timestamp()
FLOW_MAX_SUBMITS_PER_3H = 3
FLOW_BALANCE_MAX_AGE_SEC = 43200.0
RUNWAY_FAIL_DAYS = 4.0
RUNWAY_TARGET_DAYS = 7.0
RUNWAY_SOURCE_MAX_AGE_SEC = 43200.0
M41A_FALLBACK_MAX_AGE_SEC = 7200.0
STALE_SYNC_MAX_SEC = 7200.0
ORDERS_ATTRIBUTION_LAG_HOURS, MATURE_COHORT_MIN_AGE_HOURS = 48, 72
FUTURE_STATUSES = frozenset({"mbs_scheduled", "scheduled", "queued", "pending"})


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return {} if default is None else default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {} if default is None else default


def _parse_iso_ts(val: str | None) -> float | None:
    if not val or not isinstance(val, str):
        return None
    try:
        return datetime.datetime.fromisoformat(val.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _kpi_revenue_run_rate(wf: dict[str, Any], repo_root: Path, now_ts: float) -> dict[str, Any]:
    w = wf.get("waterfall") or {}
    net_comm, orders = float(w.get("est_net_comm_150_usd") or 0.0), int(w.get("lens_orders") or 0)
    gmv, views = float(w.get("lens_sales_usd") or 0.0), int(w.get("total_views") or 0)
    implied_7d_usd, monthly_run_rate_usd = round(net_comm * (7.0 / 30.0), 2), round(net_comm, 2)
    pct_40k = round(100.0 * monthly_run_rate_usd / NORTH_STAR_MONTHLY_USD, 2)
    pct_100k = round(100.0 * monthly_run_rate_usd / STRETCH_MONTHLY_USD, 2)
    rpm_per_1m = round((net_comm / views) * 1_000_000.0, 2) if views > 0 else 0.0
    status = "PASS" if monthly_run_rate_usd >= NORTH_STAR_MONTHLY_USD else ("WARN" if monthly_run_rate_usd >= 10_000.0 else "FAIL")
    snaps: list[dict[str, Any]] = []
    sp = repo_root / "fleet-performance-viewer" / "data" / "snapshots.jsonl"
    if sp.is_file():
        for ln in sp.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                if ln.strip():
                    snaps.append(json.loads(ln))
            except Exception:
                continue
    ref_ts = float(snaps[-1].get("ts") or now_ts) if snaps else now_ts
    cutoff_ts = ref_ts - ORDERS_ATTRIBUTION_LAG_HOURS * 3600.0
    older = [s for s in snaps if float(s.get("ts") or 0.0) <= cutoff_ts]
    pending_clicks = max(0, int(snaps[-1].get("clicks") or 0) - int(older[-1].get("clicks") or 0)) if (snaps and older) else None
    cutoff_utc = datetime.datetime.fromtimestamp(cutoff_ts, tz=datetime.timezone.utc).isoformat()
    return {
        "status": status, "implied_7d_net_comm_usd": implied_7d_usd, "monthly_run_rate_usd": monthly_run_rate_usd,
        "north_star_monthly_usd": NORTH_STAR_MONTHLY_USD, "stretch_monthly_usd": STRETCH_MONTHLY_USD,
        "pct_of_40k_north_star": pct_40k, "pct_of_100k_stretch": pct_100k, "lens_orders": orders,
        "lens_sales_usd": round(gmv, 2), "net_rpm_per_1m_views_usd": rpm_per_1m,
        "orders_attribution_lag_hours": ORDERS_ATTRIBUTION_LAG_HOURS,
        "maturity_guard": {
            "orders_attribution_lag_hours": ORDERS_ATTRIBUTION_LAG_HOURS,
            "mature_orders_window": {"window": "<= T-48h", "cutoff_utc": cutoff_utc, "min_cohort_age_hours": ORDERS_ATTRIBUTION_LAG_HOURS, "full_day_eval_age_hours": MATURE_COHORT_MIN_AGE_HOURS, "status": "MATURE_LE_T_MINUS_48H"},
            "last_48h_clicks_orders_pending": {"window": "T-48h..T0", "status": "PENDING_48H_LAG", "external_clicks_in_lag_window": pending_clicks, "orders_excluded_from_cvr": True},
        },
    }


def _kpi_us_clicks_by_page(wf: dict[str, Any]) -> dict[str, Any]:
    w, per_page = wf.get("waterfall") or {}, wf.get("per_page") or []
    ma_dev, by_page = int(w.get("morocco_dev_clicks") or 0), {}
    zero_pages, missing_geo_pages, pages_with_us, total_page_us = [], [], 0, 0
    for row in per_page:
        if not isinstance(row, dict) or not row.get("page_key"):
            continue
        pk = str(row["page_key"])
        bio_geo, dm_geo = str(row.get("bio_geo_status") or "").upper(), str(row.get("dm_geo_status") or "").upper()
        bio_miss = bio_geo == "MISSING" or ("bio_us_clicks_verified" in row and row["bio_us_clicks_verified"] is None)
        dm_miss = dm_geo == "MISSING" or ("dm_us_clicks_verified" in row and row["dm_us_clicks_verified"] is None)
        bio_us = None if bio_miss else int(row["bio_us_clicks_verified"] if "bio_us_clicks_verified" in row else (row.get("bio_us_clicks") or 0))
        dm_us = None if dm_miss else int(row["dm_us_clicks_verified"] if "dm_us_clicks_verified" in row else (row.get("dm_us_clicks") or 0))
        tot_us = None if (bio_us is None or dm_us is None) else (bio_us + dm_us)
        by_page[pk] = {
            "bio_us_clicks": bio_us, "bio_us_clicks_verified": bio_us, "bio_geo_status": bio_geo or "UNSPECIFIED",
            "dm_us_clicks": dm_us, "dm_us_clicks_verified": dm_us, "dm_geo_status": dm_geo or "UNSPECIFIED",
            "total_us_clicks": tot_us,
        }
        if tot_us is None:
            missing_geo_pages.append(pk)
        else:
            total_page_us += tot_us
            zero_pages.append(pk) if tot_us == 0 else None
            pages_with_us += 1 if tot_us > 0 else 0

    verified_items = [(k, v) for k, v in by_page.items() if v["total_us_clicks"] is not None]
    top_page = max(verified_items, key=lambda kv: kv[1]["total_us_clicks"], default=("none", {"total_us_clicks": 0}))
    top_conc_pct = round(100.0 * top_page[1]["total_us_clicks"] / total_page_us, 1) if total_page_us > 0 else 0.0
    ma_lock_ok = ma_dev == MOROCCO_DEV_CLICKS_LOCK
    status = "FAIL" if (not ma_lock_ok or not by_page or len(zero_pages) > len(by_page) // 2) else ("WARN" if (zero_pages or missing_geo_pages) else "PASS")
    return {
        "status": status, "active_pages_total": len(by_page), "pages_with_us_clicks": pages_with_us,
        "zero_us_click_count": len(zero_pages), "zero_us_click_pages": sorted(zero_pages),
        "missing_geo_count": len(missing_geo_pages), "missing_geo_pages": sorted(missing_geo_pages),
        "total_verified_page_us_clicks": total_page_us, "top_page": top_page[0],
        "top_page_concentration_pct": top_conc_pct, "morocco_dev_clicks": ma_dev,
        "morocco_dev_lock_ok": ma_lock_ok, "by_page": by_page,
    }


def _resolve_flow_balance(repo_root: Path, now_ts: float) -> tuple[dict[str, Any], str | None, str, str | None]:
    canonical = repo_root / "state" / "flow_balance_latest.json"
    cands = ([canonical] if canonical.is_file() else []) + [
        p for p in sorted((repo_root / "scratch").glob("live_flow_balance*.json")) if p.is_file()
    ]
    best: tuple[float, int, Path, dict[str, Any]] | None = None
    for p in cands:
        d = _read_json(p, None)
        if not isinstance(d, dict):
            continue
        ts = next((t for k in ("as_of_utc", "captured_at_utc", "evaluated_at_utc", "ts_utc") if (t := _parse_iso_ts(d.get(k)))), None)
        if ts is None:
            raw_t = d.get("ts")
            ts = float(raw_t) if isinstance(raw_t, (int, float)) and raw_t > 0 else float(p.stat().st_mtime)
        prio = 1 if p == canonical else 0
        if best is None or (ts, prio) > (best[0], best[1]):
            best = (ts, prio, p, d)
    if best is None:
        return {}, None, "EXPIRED_REFUSED", "no live flow balance file found"
    ts, _, chosen, data = best
    age_s = round(max(0.0, now_ts - ts), 1)
    rel = chosen.relative_to(repo_root).as_posix()
    if age_s > FLOW_BALANCE_MAX_AGE_SEC:
        return data, rel, "EXPIRED_REFUSED", f"flow balance age {round(age_s / 3600.0, 1)}h > 12.0h"
    return data, rel, ("STALE_WARN" if age_s > FLOW_BALANCE_MAX_AGE_SEC / 2.0 else "FRESH"), None


def _kpi_flow_burn_velocity(repo_root: Path, now_ts: float) -> dict[str, Any]:
    ledger = _read_json(repo_root / "scratch" / "flow_ultra_submit_ledger.json", {})
    bal, bal_src, bal_fresh, bal_reason = _resolve_flow_balance(repo_root, now_ts)
    submits = ledger.get("submits") if isinstance(ledger.get("submits"), list) else []
    halted = float(ledger.get("halt_until_ts") or 0.0) > now_ts
    cut_24h, cut_3h = now_ts - 86400.0, now_ts - 10800.0
    cr_24h = sub_24h = sub_3h = 0
    for s in submits:
        if isinstance(s, dict):
            ts = float(s.get("ts") or 0.0)
            if cut_24h <= ts <= now_ts + 300.0:
                cr_24h += int(s.get("credits") or 0)
                sub_24h += 1
            if cut_3h <= ts <= now_ts + 300.0:
                sub_3h += 1
    open_slots_3h = 0 if halted else max(0, FLOW_MAX_SUBMITS_PER_3H - sub_3h)
    days_left = max(1.0, (FLOW_DEC29_EXPIRY_TS - now_ts) / 86400.0)
    if bal_fresh == "EXPIRED_REFUSED" or bal.get("live_credits_remaining") is None:
        live_credits, required_cr_day, vel_pct, status = None, None, None, "FAIL"
    else:
        live_credits = int(bal["live_credits_remaining"])
        required_cr_day = round(live_credits / days_left, 1)
        vel_pct = round(100.0 * cr_24h / max(1.0, required_cr_day), 1)
        status = "FAIL" if (halted or vel_pct < 50.0) else ("WARN" if vel_pct < 85.0 else "PASS")
    return {
        "status": status, "credits_burned_24h": cr_24h, "submits_24h": sub_24h, "submits_last_3h": sub_3h,
        "open_slots_3h": open_slots_3h, "halted": halted, "halt_reason": ledger.get("halt_reason"),
        "live_credits_remaining": live_credits, "days_until_dec29_expiry": round(days_left, 2),
        "required_cr_per_day": required_cr_day, "velocity_pct_of_required": vel_pct,
        "balance_source": bal_src, "balance_freshness_state": bal_fresh, "balance_stale_reason": bal_reason,
    }


def _kpi_scheduled_runway(repo_root: Path, now_ts: float) -> dict[str, Any]:
    sources = {
        "phone1": (repo_root / "scratch" / "live_p1_block7_schedule.json", repo_root / "scratch" / "m41a" / "p1" / "block7_schedule.json"),
        "phone2": (repo_root / "scratch" / "live_p2_block7_schedule.json", repo_root / "scratch" / "m41a" / "p2" / "block7_schedule.json"),
        "phone4": (repo_root / "scratch" / "live_p4_block7_schedule.json", repo_root / "scratch" / "m41a" / "p4" / "block7_schedule.json"),
    }
    by_device: dict[str, dict[str, Any]] = {}
    page_max_ts: dict[str, float] = {}
    page_counts: dict[str, int] = {}
    for dev, (live_p, m41a_p) in sources.items():
        if live_p.is_file():
            chosen, is_m41a, max_age = live_p, False, RUNWAY_SOURCE_MAX_AGE_SEC
        elif m41a_p.is_file():
            chosen, is_m41a, max_age = m41a_p, True, M41A_FALLBACK_MAX_AGE_SEC
        else:
            chosen, is_m41a, max_age = None, False, RUNWAY_SOURCE_MAX_AGE_SEC
        age_s = round(max(0.0, now_ts - float(chosen.stat().st_mtime)), 1) if chosen else None
        if chosen is None or (age_s is not None and age_s > max_age):
            reason = "missing schedule" if chosen is None else (
                f"m41a fallback expired ({round(age_s / 3600.0, 1)}h > 2.0h)" if is_m41a else f"live schedule expired ({round(age_s / 3600.0, 1)}h > 12.0h)"
            )
            by_device[dev] = {
                "future_count": 0, "runway_days": 0.0, "runway_days_verified": None,
                "source": chosen.relative_to(repo_root).as_posix() if chosen else "missing",
                "freshness_state": "EXPIRED_REFUSED", "stale_reason": reason,
                "m41a_fallback_refused": is_m41a, "status": "FAIL",
            }
            continue
        items = _read_json(chosen, [])
        items = items if isinstance(items, list) else []
        future_ts: list[float] = []
        for it in items:
            if isinstance(it, dict) and str(it.get("status") or "").strip().lower() in FUTURE_STATUSES:
                ts = float(it.get("scheduled_ts") or 0.0)
                if ts > now_ts:
                    future_ts.append(ts)
                    pk = str(it.get("page_key") or "unknown").strip().lower()
                    page_counts[pk] = page_counts.get(pk, 0) + 1
                    page_max_ts[pk] = max(page_max_ts.get(pk, 0.0), ts)
        runway_d = round((max(future_ts) - now_ts) / 86400.0, 2) if future_ts else 0.0
        fresh_st = "STALE_WARN" if (age_s is not None and age_s > max_age / 2.0) else "FRESH"
        by_device[dev] = {
            "future_count": len(future_ts), "runway_days": runway_d, "runway_days_verified": runway_d,
            "source": chosen.relative_to(repo_root).as_posix(), "freshness_state": fresh_st,
            "m41a_fallback_used": is_m41a,
            "status": "PASS" if runway_d >= RUNWAY_TARGET_DAYS else ("WARN" if runway_d >= RUNWAY_FAIL_DAYS else "FAIL"),
        }

    by_page = {pk: {"future_count": page_counts[pk], "runway_days": round((page_max_ts[pk] - now_ts) / 86400.0, 2)} for pk in sorted(page_counts)}
    dev_days = [d["runway_days"] for d in by_device.values()]
    min_dev_days = min(dev_days) if dev_days else 0.0
    below_4d = sorted(dev for dev, d in by_device.items() if d["runway_days"] < RUNWAY_FAIL_DAYS)
    total_future = sum(d["future_count"] for d in by_device.values())
    status = "FAIL" if below_4d else ("WARN" if min_dev_days < RUNWAY_TARGET_DAYS else "PASS")
    return {
        "status": status, "total_future_scheduled": total_future, "min_device_runway_days": min_dev_days,
        "devices_below_4d": below_4d, "fail_threshold_days": RUNWAY_FAIL_DAYS, "target_days": RUNWAY_TARGET_DAYS,
        "by_device": by_device, "by_page": by_page,
    }


def _kpi_active_p0_and_freshness(repo_root: Path, wf: dict[str, Any], dp: dict[str, Any], now_ts: float) -> dict[str, Any]:
    imm = _read_json(repo_root / "plans" / "immune_status.json", {})
    summary, alerts = imm.get("summary") or {}, imm.get("alerts") if isinstance(imm.get("alerts"), list) else []
    p0_alerts = [a for a in alerts if isinstance(a, dict) and str(a.get("severity") or "").upper() == "P0"]
    p0_count, p1_count = max(int(summary.get("p0_alerts") or 0), len(p0_alerts)), int(summary.get("p1_alerts") or 0)
    imm_ts = float(imm.get("ts") or 0.0) or (_parse_iso_ts(imm.get("ts_utc")) or 0.0)
    wf_ts, dp_ts = _parse_iso_ts(wf.get("generated_at_utc")) or 0.0, float(dp.get("generated_at_ts") or 0.0)
    ages_sec = {
        "immune_status_age_sec": round(max(0.0, now_ts - imm_ts), 1) if imm_ts > 0 else None,
        "duckdb_waterfall_age_sec": round(max(0.0, now_ts - wf_ts), 1) if wf_ts > 0 else None,
        "dashboard_payload_age_sec": round(max(0.0, now_ts - dp_ts), 1) if dp_ts > 0 else None,
    }
    stale_sources = [name for name, age in ages_sec.items() if age is None or age > STALE_SYNC_MAX_SEC]
    stale_sync = len(stale_sources) > 0
    fail_closed = (p0_count > 0) or stale_sync or (not imm)
    return {
        "status": "FAIL" if fail_closed else ("WARN" if p1_count > 0 else "PASS"), "fail_closed": fail_closed,
        "p0_count": p0_count, "p1_count": p1_count, "immune_overall_status": str(imm.get("overall_status") or "MISSING"),
        "p0_codes": [f"{a.get('component')}:{a.get('code')}" for a in p0_alerts], "stale_sync": stale_sync,
        "stale_threshold_sec": STALE_SYNC_MAX_SEC, "stale_sources": stale_sources, "ages_sec": ages_sec,
    }


def evaluate_company_os(repo_root: Path = DEFAULT_REPO_ROOT, *, now_ts: float | None = None) -> dict[str, Any]:
    now = float(now_ts) if now_ts is not None else time.time()
    wf = _read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    dp = _read_json(repo_root / "fleet-performance-viewer" / "data" / "dashboard_payload.json", {})

    k1, k2 = _kpi_revenue_run_rate(wf, repo_root, now), _kpi_us_clicks_by_page(wf)
    k3, k4 = _kpi_flow_burn_velocity(repo_root, now), _kpi_scheduled_runway(repo_root, now)
    k5 = _kpi_active_p0_and_freshness(repo_root, wf, dp, now)
    bio_cro = evaluate_bio_plumbing_cro(repo_root, waterfall=wf, company_os_gate_snapshot={})
    bio_vis = bio_cro.get("bio_visibility_audit") or {}
    bio_cro_surface = {
        "status": bio_cro["status"], "score": bio_cro["score"], "pages_bleeding_count": len(bio_cro["pages_bleeding"]),
        "pages_bleeding": bio_cro["pages_bleeding"], "baseline_visit_to_bio_ctr_pct": bio_cro["metrics"]["baseline_visit_to_bio_ctr_pct"],
        "bio_visibility_verified": len(bio_vis.get("verified_pages") or []), "bio_visibility_broken": len(bio_vis.get("broken_pages") or []),
        "bio_visibility_unverified": len(bio_vis.get("unverified_pages") or []), "findings": bio_cro["findings"],
        "recommended_actions": bio_cro["recommended_actions"],
    }
    kpis = {
        "7d_net_comm_run_rate_usd": k1, "verified_us_clicks_by_page": k2, "flow_credits_burn_velocity": k3,
        "scheduled_runway_days": k4, "active_p0_count": k5,
    }

    # Outcome-weighted raw score (0..100), strictly CAPPED <= 49.0 when FAIL_CLOSED!
    rev_pts = min(30.0, 30.0 * (k1["pct_of_40k_north_star"] / 100.0))
    page_ratio = (k2["pages_with_us_clicks"] / max(1, k2["active_pages_total"])) if k2["morocco_dev_lock_ok"] else 0.0
    page_pts = 20.0 * page_ratio
    flow_vel = k3["velocity_pct_of_required"]
    flow_pts = min(15.0, 15.0 * (float(flow_vel) / 100.0)) if (not k3["halted"] and flow_vel is not None) else 0.0
    runway_pts = min(15.0, 15.0 * (k4["min_device_runway_days"] / RUNWAY_TARGET_DAYS))
    p0_pts = 20.0 if not k5["fail_closed"] else 0.0
    raw_score = round(rev_pts + page_pts + flow_pts + runway_pts + p0_pts, 2)

    fail_closed_reasons: list[str] = []
    if k5["p0_count"] > 0:
        fail_closed_reasons.append(f"active_p0_count={k5['p0_count']} ({', '.join(k5['p0_codes'])})")
    if k5["stale_sync"]:
        fail_closed_reasons.append(f"stale_sync_gt_2h={k5['stale_sources']}")
    if not k2["morocco_dev_lock_ok"]:
        fail_closed_reasons.append(f"morocco_dev_clicks={k2['morocco_dev_clicks']} != {MOROCCO_DEV_CLICKS_LOCK}")

    is_fail_closed = len(fail_closed_reasons) > 0
    any_kpi_fail = any(v["status"] == "FAIL" for v in kpis.values())
    truth_score = min(raw_score, 49.0) if is_fail_closed else raw_score

    if is_fail_closed:
        verdict, gate_pass = "FAIL_CLOSED", False
    elif any_kpi_fail:
        verdict, gate_pass = "FAIL_KPI", False
    elif any(v["status"] == "WARN" for v in kpis.values()):
        verdict, gate_pass = "WARN", True
    else:
        verdict, gate_pass = "PASS", True

    return {
        "schema_version": "company_os_v2_gate.v1",
        "evaluated_at_utc": datetime.datetime.fromtimestamp(now, tz=datetime.timezone.utc).isoformat(),
        "overall_verdict": verdict, "gate_pass": gate_pass, "truth_score": truth_score,
        "fail_closed_reasons": fail_closed_reasons, "kpis": kpis, "bio_plumbing_cro": bio_cro_surface,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Company OS v2 Fail-Closed 5-KPI Outcome Truth Gate")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--out", type=Path, default=None, help="Output JSON path (default: scratch/company_os_gate_latest.json)")
    ap.add_argument("--no-write", action="store_true", help="Do not write output JSON file")
    ap.add_argument("--now-ts", type=float, default=None, help="Override current UTC epoch seconds (tests)")
    ap.add_argument("--json", action="store_true", help="Print full JSON report to stdout")
    ap.add_argument("--no-fail-exit", action="store_true", help="Always exit 0 even when FAIL_CLOSED")
    args = ap.parse_args()

    repo_root = args.repo_root.resolve()
    rep = evaluate_company_os(repo_root=repo_root, now_ts=args.now_ts)

    if not args.no_write:
        out_path = args.out.resolve() if args.out else (repo_root / DEFAULT_OUT_REL)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(out_path)
        if args.out is None:
            compat = repo_root / COMPAT_OUT_REL
            try:
                if compat.is_symlink() or compat.exists():
                    compat.unlink()
                compat.symlink_to(out_path.name)
            except OSError:
                compat.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        k = rep["kpis"]
        print(
            f"COMPANY_OS_V2_GATE: {rep['overall_verdict']} | truth_score={rep['truth_score']}/100 | "
            f"P0={k['active_p0_count']['p0_count']} stale={k['active_p0_count']['stale_sync']} | "
            f"net_mo=${k['7d_net_comm_run_rate_usd']['monthly_run_rate_usd']:.2f} ({k['7d_net_comm_run_rate_usd']['pct_of_40k_north_star']}% of $40k) | "
            f"zero_us_pages={k['verified_us_clicks_by_page']['zero_us_click_count']}/{k['verified_us_clicks_by_page']['active_pages_total']} | "
            f"flow_24h={k['flow_credits_burn_velocity']['credits_burned_24h']}/{k['flow_credits_burn_velocity']['required_cr_per_day']}cr (slots={k['flow_credits_burn_velocity']['open_slots_3h']}) | "
            f"min_runway={k['scheduled_runway_days']['min_device_runway_days']}d"
        )
    if args.no_fail_exit:
        return 0
    return 0 if rep["gate_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
