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

import argparse
import datetime
import json
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_REL = Path("scratch") / "company_os_v2_gate_latest.json"

NORTH_STAR_MONTHLY_USD = 40_000.0
STRETCH_MONTHLY_USD = 100_000.0
MOROCCO_DEV_CLICKS_LOCK = 280
FLOW_DEC29_EXPIRY_TS = datetime.datetime(2026, 12, 29, 19, 52, tzinfo=datetime.timezone.utc).timestamp()
FLOW_MAX_SUBMITS_PER_3H = 3
RUNWAY_FAIL_DAYS = 4.0
RUNWAY_TARGET_DAYS = 7.0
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
        "status": status,
        "implied_7d_net_comm_usd": implied_7d_usd,
        "monthly_run_rate_usd": monthly_run_rate_usd,
        "north_star_monthly_usd": NORTH_STAR_MONTHLY_USD,
        "stretch_monthly_usd": STRETCH_MONTHLY_USD,
        "pct_of_40k_north_star": pct_40k,
        "pct_of_100k_stretch": pct_100k,
        "lens_orders": orders,
        "lens_sales_usd": round(gmv, 2),
        "net_rpm_per_1m_views_usd": rpm_per_1m,
        "orders_attribution_lag_hours": ORDERS_ATTRIBUTION_LAG_HOURS,
        "maturity_guard": {
            "orders_attribution_lag_hours": ORDERS_ATTRIBUTION_LAG_HOURS,
            "mature_orders_window": {"window": "<= T-48h", "cutoff_utc": cutoff_utc, "min_cohort_age_hours": ORDERS_ATTRIBUTION_LAG_HOURS, "full_day_eval_age_hours": MATURE_COHORT_MIN_AGE_HOURS, "status": "MATURE_LE_T_MINUS_48H"},
            "last_48h_clicks_orders_pending": {"window": "T-48h..T0", "status": "PENDING_48H_LAG", "external_clicks_in_lag_window": pending_clicks, "orders_excluded_from_cvr": True},
        },
    }


def _kpi_us_clicks_by_page(wf: dict[str, Any]) -> dict[str, Any]:
    w = wf.get("waterfall") or {}
    per_page = wf.get("per_page") or []
    ma_dev = int(w.get("morocco_dev_clicks") or 0)
    by_page: dict[str, dict[str, int]] = {}
    zero_pages: list[str] = []
    total_page_us = 0
    for row in per_page:
        if not isinstance(row, dict) or not row.get("page_key"):
            continue
        pk = str(row["page_key"])
        bio_us = int(row.get("bio_us_clicks") or 0)
        dm_us = int(row.get("dm_us_clicks") or 0)
        tot_us = bio_us + dm_us
        by_page[pk] = {"bio_us_clicks": bio_us, "dm_us_clicks": dm_us, "total_us_clicks": tot_us}
        total_page_us += tot_us
        if tot_us == 0:
            zero_pages.append(pk)

    top_page = max(by_page.items(), key=lambda kv: kv[1]["total_us_clicks"], default=("none", {"total_us_clicks": 0}))
    top_conc_pct = round(100.0 * top_page[1]["total_us_clicks"] / total_page_us, 1) if total_page_us > 0 else 0.0
    ma_lock_ok = ma_dev == MOROCCO_DEV_CLICKS_LOCK
    if not ma_lock_ok or len(by_page) == 0 or len(zero_pages) > (len(by_page) // 2):
        status = "FAIL"
    elif zero_pages:
        status = "WARN"
    else:
        status = "PASS"
    return {
        "status": status,
        "active_pages_total": len(by_page),
        "pages_with_us_clicks": len(by_page) - len(zero_pages),
        "zero_us_click_count": len(zero_pages),
        "zero_us_click_pages": sorted(zero_pages),
        "total_verified_page_us_clicks": total_page_us,
        "top_page": top_page[0],
        "top_page_concentration_pct": top_conc_pct,
        "morocco_dev_clicks": ma_dev,
        "morocco_dev_lock_ok": ma_lock_ok,
        "by_page": by_page,
    }


def _kpi_flow_burn_velocity(repo_root: Path, now_ts: float) -> dict[str, Any]:
    ledger = _read_json(repo_root / "scratch" / "flow_ultra_submit_ledger.json", {})
    bal = _read_json(repo_root / "scratch" / "live_flow_balance_20261216_1545z.json", {})
    submits = ledger.get("submits") if isinstance(ledger.get("submits"), list) else []
    halt_until = float(ledger.get("halt_until_ts") or 0.0)
    halted = halt_until > now_ts

    cut_24h = now_ts - 86400.0
    cut_3h = now_ts - 10800.0
    cr_24h = 0
    sub_24h = 0
    sub_3h = 0
    for s in submits:
        if not isinstance(s, dict):
            continue
        ts = float(s.get("ts") or 0.0)
        if ts >= cut_24h and ts <= now_ts + 300.0:
            cr_24h += int(s.get("credits") or 0)
            sub_24h += 1
        if ts >= cut_3h and ts <= now_ts + 300.0:
            sub_3h += 1

    open_slots_3h = 0 if halted else max(0, FLOW_MAX_SUBMITS_PER_3H - sub_3h)
    live_credits = int(bal["live_credits_remaining"]) if bal.get("live_credits_remaining") is not None else 11604
    days_left = max(1.0, (FLOW_DEC29_EXPIRY_TS - now_ts) / 86400.0)
    required_cr_day = round(live_credits / days_left, 1)
    vel_pct = round(100.0 * cr_24h / max(1.0, required_cr_day), 1)

    if halted or vel_pct < 50.0:
        status = "FAIL"
    elif vel_pct < 85.0:
        status = "WARN"
    else:
        status = "PASS"
    return {
        "status": status,
        "credits_burned_24h": cr_24h,
        "submits_24h": sub_24h,
        "submits_last_3h": sub_3h,
        "open_slots_3h": open_slots_3h,
        "halted": halted,
        "halt_reason": ledger.get("halt_reason"),
        "live_credits_remaining": live_credits,
        "days_until_dec29_expiry": round(days_left, 2),
        "required_cr_per_day": required_cr_day,
        "velocity_pct_of_required": vel_pct,
    }


def _kpi_scheduled_runway(repo_root: Path, now_ts: float) -> dict[str, Any]:
    sources = {
        "phone1": [repo_root / "scratch" / "live_p1_block7_schedule.json", repo_root / "scratch" / "m41a" / "p1" / "block7_schedule.json"],
        "phone2": [repo_root / "scratch" / "live_p2_block7_schedule.json", repo_root / "scratch" / "m41a" / "p2" / "block7_schedule.json"],
        "phone4": [repo_root / "scratch" / "live_p4_block7_schedule.json", repo_root / "scratch" / "m41a" / "p4" / "block7_schedule.json"],
    }
    by_device: dict[str, dict[str, Any]] = {}
    page_max_ts: dict[str, float] = {}
    page_counts: dict[str, int] = {}

    for dev, cands in sources.items():
        chosen = next((p for p in cands if p.is_file()), None)
        items = _read_json(chosen, []) if chosen else []
        if not isinstance(items, list):
            items = []
        future_ts: list[float] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            st = str(it.get("status") or "").strip().lower()
            ts = float(it.get("scheduled_ts") or 0.0)
            if st in FUTURE_STATUSES and ts > now_ts:
                future_ts.append(ts)
                pk = str(it.get("page_key") or "unknown").strip().lower()
                page_counts[pk] = page_counts.get(pk, 0) + 1
                page_max_ts[pk] = max(page_max_ts.get(pk, 0.0), ts)
        runway_d = round((max(future_ts) - now_ts) / 86400.0, 2) if future_ts else 0.0
        by_device[dev] = {
            "future_count": len(future_ts),
            "runway_days": runway_d,
            "source": str(chosen.relative_to(repo_root)) if chosen else "missing",
            "status": "PASS" if runway_d >= RUNWAY_TARGET_DAYS else ("WARN" if runway_d >= RUNWAY_FAIL_DAYS else "FAIL"),
        }

    by_page = {
        pk: {
            "future_count": page_counts[pk],
            "runway_days": round((page_max_ts[pk] - now_ts) / 86400.0, 2),
        }
        for pk in sorted(page_counts)
    }
    dev_days = [d["runway_days"] for d in by_device.values()]
    min_dev_days = min(dev_days) if dev_days else 0.0
    below_4d = sorted(dev for dev, d in by_device.items() if d["runway_days"] < RUNWAY_FAIL_DAYS)
    total_future = sum(d["future_count"] for d in by_device.values())
    status = "FAIL" if below_4d else ("WARN" if min_dev_days < RUNWAY_TARGET_DAYS else "PASS")
    return {
        "status": status,
        "total_future_scheduled": total_future,
        "min_device_runway_days": min_dev_days,
        "devices_below_4d": below_4d,
        "fail_threshold_days": RUNWAY_FAIL_DAYS,
        "target_days": RUNWAY_TARGET_DAYS,
        "by_device": by_device,
        "by_page": by_page,
    }


def _kpi_active_p0_and_freshness(
    repo_root: Path,
    wf: dict[str, Any],
    dp: dict[str, Any],
    now_ts: float,
) -> dict[str, Any]:
    imm = _read_json(repo_root / "plans" / "immune_status.json", {})
    summary = imm.get("summary") or {}
    alerts = imm.get("alerts") if isinstance(imm.get("alerts"), list) else []
    p0_alerts = [a for a in alerts if isinstance(a, dict) and str(a.get("severity") or "").upper() == "P0"]
    p0_count = max(int(summary.get("p0_alerts") or 0), len(p0_alerts))
    p1_count = int(summary.get("p1_alerts") or 0)

    imm_ts = float(imm.get("ts") or 0.0) or (_parse_iso_ts(imm.get("ts_utc")) or 0.0)
    wf_ts = _parse_iso_ts(wf.get("generated_at_utc")) or 0.0
    dp_ts = float(dp.get("generated_at_ts") or 0.0)

    ages_sec = {
        "immune_status_age_sec": round(max(0.0, now_ts - imm_ts), 1) if imm_ts > 0 else None,
        "duckdb_waterfall_age_sec": round(max(0.0, now_ts - wf_ts), 1) if wf_ts > 0 else None,
        "dashboard_payload_age_sec": round(max(0.0, now_ts - dp_ts), 1) if dp_ts > 0 else None,
    }
    stale_sources = [
        name for name, age in ages_sec.items() if age is None or age > STALE_SYNC_MAX_SEC
    ]
    stale_sync = len(stale_sources) > 0
    fail_closed = (p0_count > 0) or stale_sync or (not imm)

    return {
        "status": "FAIL" if fail_closed else ("WARN" if p1_count > 0 else "PASS"),
        "fail_closed": fail_closed,
        "p0_count": p0_count,
        "p1_count": p1_count,
        "immune_overall_status": str(imm.get("overall_status") or "MISSING"),
        "p0_codes": [f"{a.get('component')}:{a.get('code')}" for a in p0_alerts],
        "stale_sync": stale_sync,
        "stale_threshold_sec": STALE_SYNC_MAX_SEC,
        "stale_sources": stale_sources,
        "ages_sec": ages_sec,
    }


def evaluate_company_os(
    repo_root: Path = DEFAULT_REPO_ROOT,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    now = float(now_ts) if now_ts is not None else time.time()
    wf = _read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    dp = _read_json(repo_root / "fleet-performance-viewer" / "data" / "dashboard_payload.json", {})

    k1 = _kpi_revenue_run_rate(wf, repo_root, now)
    k2 = _kpi_us_clicks_by_page(wf)
    k3 = _kpi_flow_burn_velocity(repo_root, now)
    k4 = _kpi_scheduled_runway(repo_root, now)
    k5 = _kpi_active_p0_and_freshness(repo_root, wf, dp, now)

    kpis = {
        "7d_net_comm_run_rate_usd": k1,
        "verified_us_clicks_by_page": k2,
        "flow_credits_burn_velocity": k3,
        "scheduled_runway_days": k4,
        "active_p0_count": k5,
    }

    # Outcome-weighted raw score (0..100), strictly CAPPED <= 49.0 when FAIL_CLOSED!
    rev_pts = min(30.0, 30.0 * (k1["pct_of_40k_north_star"] / 100.0))
    page_ratio = (k2["pages_with_us_clicks"] / max(1, k2["active_pages_total"])) if k2["morocco_dev_lock_ok"] else 0.0
    page_pts = 20.0 * page_ratio
    flow_pts = min(15.0, 15.0 * (k3["velocity_pct_of_required"] / 100.0)) if not k3["halted"] else 0.0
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
        verdict = "FAIL_CLOSED"
        gate_pass = False
    elif any_kpi_fail:
        verdict = "FAIL_KPI"
        gate_pass = False
    elif any(v["status"] == "WARN" for v in kpis.values()):
        verdict = "WARN"
        gate_pass = True
    else:
        verdict = "PASS"
        gate_pass = True

    return {
        "schema_version": "company_os_v2_gate.v1",
        "evaluated_at_utc": datetime.datetime.fromtimestamp(now, tz=datetime.timezone.utc).isoformat(),
        "overall_verdict": verdict,
        "gate_pass": gate_pass,
        "truth_score": truth_score,
        "fail_closed_reasons": fail_closed_reasons,
        "kpis": kpis,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Company OS v2 Fail-Closed 5-KPI Outcome Truth Gate")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--out", type=Path, default=None, help="Output JSON path (default: scratch/company_os_v2_gate_latest.json)")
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
        out_path.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")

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
