#!/usr/bin/env python3
"""gate_kohavi_experiment.py — Tier-0 Kohavi A/B Power, Wilson CI, SRM, Twyman's Law & Zero-Click Lock Gate (15%)."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq1 import (
    GATE_WEIGHTS,
    MOROCCO_DEV_CLICKS_LOCK,
    REPO_ROOT,
    build_gate_result,
    clamp_score,
    read_json,
)

MIN_POST_CLICKS_PER_ARM = 25
Z_95 = 1.959963984540054


def wilson_ci(successes: int, trials: int, z: float = Z_95) -> tuple[float, float, float]:
    """Return (rate_pct, ci_low_pct, ci_high_pct) via exact Wilson score interval."""
    if trials <= 0:
        return 0.0, 0.0, 0.0
    s = max(0, min(int(successes), int(trials)))
    n = int(trials)
    p = s / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return round(100.0 * p, 2), round(100.0 * max(0.0, center - margin), 2), round(100.0 * min(1.0, center + margin), 2)


def two_proportion_z_test(s1: int, n1: int, s2: int, n2: int) -> tuple[float | None, float | None]:
    """Return (z_stat, two_sided_p_value) for p1=(s1/n1) vs p2=(s2/n2)."""
    if n1 <= 0 or n2 <= 0:
        return None, None
    s1 = max(0, min(int(s1), int(n1)))
    s2 = max(0, min(int(s2), int(n2)))
    p_pool = (s1 + s2) / (n1 + n2)
    if p_pool <= 0.0 or p_pool >= 1.0:
        return 0.0, 1.0
    se = math.sqrt(max(0.0, p_pool * (1.0 - p_pool) * (1.0 / n1 + 1.0 / n2)))
    if se <= 0.0:
        return None, None
    z = (s1 / n1 - s2 / n2) / se
    p_val = math.erfc(abs(z) / math.sqrt(2.0))
    return round(z, 3), round(p_val, 4)


def two_proportion_power(n1: int, n2: int, p_base: float = 0.25, mde_pp: float = 0.15, alpha: float = 0.05) -> float:
    """Normal-approximation statistical power to detect +mde_pp lift from p_base."""
    if n1 <= 0 or n2 <= 0:
        return 0.0
    p1 = max(0.01, min(0.99, p_base + mde_pp))
    p2 = max(0.01, min(0.99, p_base))
    p_pool = (p1 + p2) / 2.0
    se_null = math.sqrt(p_pool * (1.0 - p_pool) * (1.0 / n1 + 1.0 / n2))
    se_alt = math.sqrt(p1 * (1.0 - p1) / n1 + p2 * (1.0 - p2) / n2)
    if se_null <= 0.0 or se_alt <= 0.0:
        return 0.0
    z_crit = 1.959963984540054 if abs(alpha - 0.05) < 1e-6 else 1.6448536269514722
    # Power = P(Z > z_crit - delta/se) + P(Z < -z_crit - delta/se)
    delta = abs(p1 - p2)
    z_upper = (z_crit * se_null - delta) / se_alt
    power = 0.5 * math.erfc(z_upper / math.sqrt(2.0))
    return round(max(0.0, min(1.0, power)), 4)


def check_srm_chi2(obs_treatment: int, obs_control: int, expected_treat_share: float = 1.0 / 3.0) -> dict[str, Any]:
    """Sample Ratio Mismatch chi-square check (1 df); guarded when total < 20."""
    total = int(obs_treatment) + int(obs_control)
    if total < 20:
        return {"status": "INSUFFICIENT_N", "total": total, "chi2": None, "p_value": None, "srm_alert": False}
    e1 = max(1e-9, total * expected_treat_share)
    e2 = max(1e-9, total * (1.0 - expected_treat_share))
    chi2 = ((obs_treatment - e1) ** 2) / e1 + ((obs_control - e2) ** 2) / e2
    # 1-df chi-square survival function P(X >= chi2) = erfc(sqrt(chi2 / 2))
    p_val = math.erfc(math.sqrt(max(0.0, chi2) / 2.0))
    return {
        "status": "SRM_ALERT" if p_val < 0.001 else "OK",
        "total": total,
        "chi2": round(chi2, 3),
        "p_value": round(p_val, 6),
        "srm_alert": p_val < 0.001,
    }


def evaluate_kohavi_experiment(
    repo_root: Path = REPO_ROOT,
    *,
    ab_eval: dict[str, Any] | None = None,
    day1_lt_after: dict[str, Any] | None = None,
    min_clicks_per_arm: int = MIN_POST_CLICKS_PER_ARM,
) -> dict[str, Any]:
    ev = ab_eval if ab_eval is not None else read_json(repo_root / "scratch" / "marisol_48h_eval_post.json", {})
    lt_after = day1_lt_after if day1_lt_after is not None else read_json(repo_root / "scratch" / "day1_linktwin_after.json", {})

    arms = ev.get("arms") or {}
    mar = arms.get("marisol") or {}
    ele = arms.get("elena") or {}
    hec = arms.get("hector") or {}

    m_clicks = int(mar.get("clicks_since_start") or mar.get("external_clicks") or 0)
    m_atc = int(mar.get("lens_atc") or 0)
    m_orders = int(mar.get("lens_orders") or 0)

    e_clicks = int(ele.get("clicks_since_start") or ele.get("external_clicks") or 0)
    h_clicks = int(hec.get("clicks_since_start") or hec.get("external_clicks") or 0)
    ctrl_clicks = e_clicks + h_clicks
    ctrl_atc = int(ele.get("lens_atc") or 0) + int(hec.get("lens_atc") or 0)
    ctrl_orders = int(ele.get("lens_orders") or 0) + int(hec.get("lens_orders") or 0)

    m_rate, m_ci_lo, m_ci_hi = wilson_ci(m_atc, m_clicks)
    c_rate, c_ci_lo, c_ci_hi = wilson_ci(ctrl_atc, ctrl_clicks)
    z_stat, p_val = two_proportion_z_test(m_atc, m_clicks, ctrl_atc, ctrl_clicks)
    power = two_proportion_power(m_clicks, ctrl_clicks)
    srm = check_srm_chi2(m_clicks, ctrl_clicks)

    morocco_values: dict[str, int] = {}
    if "morocco_dev_clicks_global" in ev:
        morocco_values["marisol_48h_eval_post"] = int(ev["morocco_dev_clicks_global"])
    if isinstance(lt_after, dict) and "morocco_dev_clicks" in lt_after:
        morocco_values["day1_linktwin_after"] = int(lt_after["morocco_dev_clicks"])
    if not morocco_values:
        p1_cache = read_json(repo_root / "scratch" / "m41a" / "p1" / "block5_linktwin_cache.json", {})
        if "geo" in p1_cache and "morocco_dev_clicks" in p1_cache["geo"]:
            morocco_values["m41a_p1_cache"] = int(p1_cache["geo"]["morocco_dev_clicks"])

    zero_click_ok = bool(morocco_values) and all(v == MOROCCO_DEV_CLICKS_LOCK for v in morocco_values.values())

    twyman_anomalies: list[str] = []
    if m_orders > m_clicks or ctrl_orders > ctrl_clicks:
        twyman_anomalies.append("orders_exceed_clicks")
    if (m_clicks >= 10 and m_rate > 60.0) or (ctrl_clicks >= 10 and c_rate > 60.0):
        twyman_anomalies.append("implausible_atc_gt_60pct")
    if not zero_click_ok:
        twyman_anomalies.append(f"morocco_dev_clicks_drift({morocco_values})")

    min_arm_clicks = min(m_clicks, ctrl_clicks)
    sufficient_sample = (m_clicks >= min_clicks_per_arm) and (ctrl_clicks >= min_clicks_per_arm)
    allow_url_flip = bool(
        sufficient_sample
        and zero_click_ok
        and not srm["srm_alert"]
        and not twyman_anomalies
        and p_val is not None
        and p_val < 0.05
        and m_rate > c_rate
    )

    failing_items: list[dict[str, Any]] = []
    if not zero_click_ok:
        failing_items.append(
            {
                "code": "ZERO_CLICK_LOCK_BREACH",
                "severity": "CRITICAL",
                "detail": f"morocco_dev_clicks deviated from locked {MOROCCO_DEV_CLICKS_LOCK}: {morocco_values}.",
                "owner": "Kohavi",
            }
        )
    if not sufficient_sample:
        failing_items.append(
            {
                "code": "AB_UNDERPOWERED_HOLD",
                "severity": "HIGH",
                "detail": f"ab_es_pdp_marisol_20261214 blocked from URL flip: treatment={m_clicks}, control={ctrl_clicks} (< {min_clicks_per_arm} post-start clicks/arm; power={power:.1%}).",
                "owner": "Kohavi",
            }
        )
    if srm["srm_alert"]:
        failing_items.append(
            {
                "code": "SRM_DETECTED",
                "severity": "CRITICAL",
                "detail": f"Sample Ratio Mismatch chi2={srm['chi2']} p={srm['p_value']} < 0.001.",
                "owner": "Kohavi",
            }
        )
    for anom in twyman_anomalies:
        if not anom.startswith("morocco_dev_clicks_drift"):
            failing_items.append(
                {
                    "code": "TWYMANS_LAW_ANOMALY",
                    "severity": "HIGH",
                    "detail": f"Twyman's Law anomaly triggered: {anom}.",
                    "owner": "Kohavi",
                }
            )

    if not zero_click_ok:
        score = 0.0
    else:
        lock_pts = 40.0
        sample_pts = 35.0 * min(1.0, (min(m_clicks, min_clicks_per_arm) + min(ctrl_clicks, min_clicks_per_arm)) / (2.0 * min_clicks_per_arm))
        hygiene_pts = 25.0 if (not srm["srm_alert"] and not twyman_anomalies) else 0.0
        score = clamp_score(lock_pts + sample_pts + hygiene_pts)

    status = "FAIL" if (not zero_click_ok or srm["srm_alert"] or twyman_anomalies) else ("PASS" if sufficient_sample else "WARN")

    return build_gate_result(
        agent="Kohavi",
        gate_id="gate_kohavi_experiment",
        weight=GATE_WEIGHTS["Kohavi"],
        score=score,
        status=status,
        veto=(not zero_click_ok) or (not allow_url_flip),
        checks={
            "zero_click_lock_280_verified": zero_click_ok,
            "min_25_clicks_per_arm_met": sufficient_sample,
            "allow_url_flip": allow_url_flip,
            "srm_clean": not srm["srm_alert"],
            "twyman_law_clean": len(twyman_anomalies) == 0,
        },
        failing_items=failing_items,
        metrics={
            "experiment_id": ev.get("experiment_id") or "ab_es_pdp_marisol_20261214",
            "treatment_clicks": m_clicks,
            "treatment_atc": m_atc,
            "treatment_atc_pct": m_rate,
            "treatment_95ci": [m_ci_lo, m_ci_hi],
            "control_clicks": ctrl_clicks,
            "control_elena_clicks": e_clicks,
            "control_hector_clicks": h_clicks,
            "control_atc": ctrl_atc,
            "control_atc_pct": c_rate,
            "control_95ci": [c_ci_lo, c_ci_hi],
            "z_stat": z_stat,
            "p_value": p_val,
            "statistical_power_15pp_lift": power,
            "srm": srm,
            "twyman_anomalies": twyman_anomalies,
            "morocco_dev_clicks_observed": morocco_values,
            "min_arm_clicks": min_arm_clicks,
            "required_clicks_per_arm": min_clicks_per_arm,
            "allow_url_flip": allow_url_flip,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Kohavi Experimentation & Zero-Click Lock Gate")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args()
    res = evaluate_kohavi_experiment()
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        m = res["metrics"]
        print(f"Kohavi Gate: {res['score']}/100 ({res['status']}) | treat={m['treatment_clicks']} ctrl={m['control_clicks']} flip={m['allow_url_flip']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
