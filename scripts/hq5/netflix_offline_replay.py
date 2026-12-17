#!/usr/bin/env python3
"""
netflix_offline_replay.py — Netflix Offline Counterfactual Replay Backtester (IPS / SNIPS / Doubly-Robust).

Zero LLM tokens. Zero external HTTP calls (morocco_dev_clicks == 280 locked). Zero clipboard writes.
Backtests candidate bandit & genome slot-allocation policies offline against historical Station v2
telemetry (`duckdb_waterfall_report.json`, `snapshots.jsonl`, `dashboard_payload.json`) BEFORE
touching live production publishing slots.

Estimators implemented (pure stdlib Python 3):
  1. Direct Rejection-Sampling Replay (Netflix / Li et al. unbiased matched-arm replay)
  2. Clipped IPS (Inverse Propensity Scoring)
  3. SNIPS (Self-Normalized IPS — variance-reduced, scale-invariant)
  4. Doubly-Robust (DR — fuses Impatient T+6h surrogate reward model with IPS residuals)
  + Effective Sample Size (ESS) & seeded 500-resample Bootstrap 95% Confidence Intervals.

Usage:
  python3 scripts/hq5/netflix_offline_replay.py --json --out scratch/lauren_tan_upgrade/wave3_bandit_replay_report.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import ACTIVE_FB_PAGES, EN_FB_PAGES, MOROCCO_DEV_CLICKS_LOCK, REPO_ROOT
from scripts.hq5.impatient_sleeping_bandit import (
    BIO_CHANNEL_WEIGHT,
    DM_CHANNEL_WEIGHT,
    FROZEN_AB_PERSONAS,
    RETIRED_PERSONAS_SET,
    ArmTelemetry,
    BanditHyperparams,
    ImpatientSleepingBanditEngine,
    compute_weighted_bio150_rpm_per_1m,
    load_station_arm_telemetries,
    run_cooldown_recovery_demo,
)

DEFAULT_WATERFALL_PATH = REPO_ROOT / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json"
DEFAULT_DASHBOARD_PATH = REPO_ROOT / "fleet-performance-viewer" / "data" / "dashboard_payload.json"
DEFAULT_SNAPSHOTS_PATH = REPO_ROOT / "fleet-performance-viewer" / "data" / "snapshots.jsonl"
DEFAULT_GENOME_PATH = REPO_ROOT / "data" / "hook_dna_genome.json"
DEFAULT_OUT_PATH = REPO_ROOT / "scratch" / "lauren_tan_upgrade" / "wave3_bandit_replay_report.json"


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None:
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _load_json(path: Path, default: Any = None) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return {} if default is None else default


@dataclass
class HistoricalEpisode:
    episode_id: str
    ts: float
    logged_arm: str
    delta_views: float
    logging_propensity: float
    realized_bio150_rpm_usd: float
    surrogate_by_arm: dict[str, float]
    available_arms: list[str]
    episode_weight: float = 1.0


def _build_arm_reward_and_surrogate_tables(
    arms: list[ArmTelemetry],
    engine: ImpatientSleepingBanditEngine,
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    """Return (realized_rpm_by_page, surrogate_rpm_by_page, historical_view_share_by_page)."""
    total_views = sum(max(0.0, a.views) for a in arms if a.page_key not in FROZEN_AB_PERSONAS)
    total_views = max(total_views, 1.0)

    realized_rpm: dict[str, float] = {}
    surrogate_rpm: dict[str, float] = {}
    hist_share: dict[str, float] = {}

    for arm in arms:
        pk = arm.page_key
        if pk in RETIRED_PERSONAS_SET or pk in FROZEN_AB_PERSONAS:
            continue
        obs = compute_weighted_bio150_rpm_per_1m(
            views=arm.views,
            bio_us_clicks=arm.bio_us_clicks,
            dm_us_clicks=arm.dm_us_clicks,
            us_epc_usd=engine.us_epc_usd,
        )
        sur_rpm, _, _ = engine.predict_t6h_surrogate_rpm(arm)
        realized_rpm[pk] = obs["bio150_weighted_rpm_per_1m_usd"]
        surrogate_rpm[pk] = sur_rpm
        hist_share[pk] = max(0.02, arm.views / total_views)

    # Normalize historical logging propensity across mutable active pages
    s_tot = sum(hist_share.values()) or 1.0
    hist_share = {k: v / s_tot for k, v in hist_share.items()}
    return realized_rpm, surrogate_rpm, hist_share


def build_historical_episodes(
    *,
    arms: list[ArmTelemetry],
    engine: ImpatientSleepingBanditEngine,
    snapshots_path: Path = DEFAULT_SNAPSHOTS_PATH,
    propensity_floor: float = 0.015,
) -> tuple[list[HistoricalEpisode], dict[str, Any]]:
    """Extract counterfactual replay episodes from real snapshots.jsonl view/revenue deltas."""
    realized_rpm, surrogate_rpm, static_share = _build_arm_reward_and_surrogate_tables(arms, engine)
    mutable_pages = sorted(realized_rpm.keys())

    snaps: list[dict[str, Any]] = []
    if snapshots_path.is_file():
        with snapshots_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    if isinstance(rec, dict) and isinstance(rec.get("by_page"), dict):
                        snaps.append(rec)
                except Exception:
                    continue

    episodes: list[HistoricalEpisode] = []
    snaps_used = 0
    if len(snaps) >= 2:
        # First pass: collect actual positive view-delta observations across snapshots with time-local context
        raw_events: list[tuple[int, float, str, float, float, dict[str, float]]] = []
        arm_event_counts: dict[str, int] = {pk: 0 for pk in mutable_pages}
        for idx in range(1, len(snaps)):
            prev_s = snaps[idx - 1]
            curr_s = snaps[idx]
            prev_bp = prev_s.get("by_page") or {}
            curr_bp = curr_s.get("by_page") or {}
            ts = _safe_float(curr_s.get("ts"), float(idx))
            d_orders = max(0.0, _safe_float(curr_s.get("orders"), 0.0) - _safe_float(prev_s.get("orders"), 0.0))
            rev_pulse = min(1.15, 0.98 + 0.06 * d_orders)

            deltas: dict[str, float] = {}
            for pk in mutable_pages:
                dv = _safe_float(curr_bp.get(pk), 0.0) - _safe_float(prev_bp.get(pk), 0.0)
                if dv > 0:
                    deltas[pk] = dv
            if not deltas:
                continue
            snaps_used += 1
            snap_tot_dv = sum(deltas.values()) or 1.0
            # Contextual surrogate scaled by snapshot velocity pulse (non-stationary T+6h context)
            ctx_surrogate = {
                pk: round(surrogate_rpm[pk] * (0.92 + 0.16 * (deltas.get(pk, 0.0) / snap_tot_dv)), 2)
                for pk in mutable_pages
            }
            for pk, dv in sorted(deltas.items()):
                arm_event_counts[pk] = arm_event_counts.get(pk, 0) + 1
                raw_events.append((idx, ts, pk, dv, rev_pulse, ctx_surrogate))

        # Calibrated empirical logging propensity blended lightly with cumulative fleet exposure
        total_events = max(1, len(raw_events))
        p0_empirical = {
            pk: max(propensity_floor, 0.85 * (arm_event_counts.get(pk, 0) / total_events) + 0.15 * static_share[pk])
            for pk in mutable_pages
        }
        p0_sum = sum(p0_empirical.values()) or 1.0
        p0_empirical = {pk: v / p0_sum for pk, v in p0_empirical.items()}

        for idx, ts, pk, dv, rev_pulse, ctx_surrogate in raw_events:
            ep_weight = max(1.0, math.log1p(dv))
            episodes.append(
                HistoricalEpisode(
                    episode_id=f"snap_{idx:04d}_{pk}",
                    ts=ts,
                    logged_arm=pk,
                    delta_views=dv,
                    logging_propensity=round(p0_empirical[pk], 6),
                    realized_bio150_rpm_usd=round(realized_rpm[pk] * rev_pulse, 2),
                    surrogate_by_arm=ctx_surrogate,
                    available_arms=list(mutable_pages),
                    episode_weight=round(ep_weight, 4),
                )
            )

    # Fallback if snapshots file is absent or empty in a synthetic test: synthesize episodes from per_page views
    if not episodes and mutable_pages:
        for pk in mutable_pages:
            arm_obj = next((a for a in arms if a.page_key == pk), None)
            views = max(100.0, arm_obj.views if arm_obj else 100.0)
            n_chunks = max(2, min(25, int(math.log1p(views))))
            for c in range(n_chunks):
                episodes.append(
                    HistoricalEpisode(
                        episode_id=f"fallback_{pk}_{c:02d}",
                        ts=float(c),
                        logged_arm=pk,
                        delta_views=views / n_chunks,
                        logging_propensity=round(max(propensity_floor, static_share[pk]), 6),
                        realized_bio150_rpm_usd=round(realized_rpm[pk], 2),
                        surrogate_by_arm=dict(surrogate_rpm),
                        available_arms=list(mutable_pages),
                        episode_weight=1.0,
                    )
                )

    return episodes, {
        "snapshots_read": len(snaps),
        "snapshots_with_positive_deltas": snaps_used,
        "episodes_constructed": len(episodes),
        "mutable_arms": mutable_pages,
        "frozen_excluded_from_reallocation": sorted(FROZEN_AB_PERSONAS),
        "retired_excluded": sorted(RETIRED_PERSONAS_SET),
    }


def _normalize_policy(raw_probs: dict[str, float], arms: list[str], min_explore: float = 0.0) -> dict[str, float]:
    clean = {a: max(min_explore, float(raw_probs.get(a, 0.0))) for a in arms}
    tot = sum(clean.values())
    if tot <= 0:
        u = 1.0 / max(1, len(arms))
        return {a: u for a in arms}
    return {a: v / tot for a, v in clean.items()}


def build_policy_distributions(
    *,
    arms: list[ArmTelemetry],
    ranking: dict[str, Any],
    genome: dict[str, Any] | None = None,
) -> dict[str, dict[str, float]]:
    """Construct comparable slot-allocation policies over mutable active pages (excluding Maya & Marisol)."""
    mutable = sorted(
        a.page_key
        for a in arms
        if a.page_key not in RETIRED_PERSONAS_SET and a.page_key not in FROZEN_AB_PERSONAS
    )
    views_map = {a.page_key: max(1.0, a.views) for a in arms if a.page_key in mutable}
    hold_map = {a.page_key: max(1.0, a.hold_3s_pct) for a in arms if a.page_key in mutable}

    # 1. Baseline Historical (matches observed fleet view share: Sofia ~62%, Carlos ~31%, Elena ~5%, etc.)
    baseline = _normalize_policy(views_map, mutable, min_explore=0.005)

    # 2. Naive Vanity-Reach Greedy (chases raw view spikes & 3s hold without Bio-150% attribution -> Carlos/Elena trap!)
    vanity_raw = {
        pk: (math.log1p(views_map[pk]) * (hold_map[pk] / 30.0)) * (1.8 if pk == "carlos" else 1.0)
        for pk in mutable
    }
    naive_views = _normalize_policy(vanity_raw, mutable, min_explore=0.01)

    # 3. Impatient + Sleeping Bandit v1 (uses Bandit Boltzmann slot shares directly)
    bandit_raw: dict[str, float] = {}
    for item in ranking.get("arms") or []:
        pk = str(item.get("page_key") or "").lower()
        if pk in mutable:
            bandit_raw[pk] = max(0.0, _safe_float(item.get("recommended_slot_share_pct"), 0.0))
    impatient_bandit = _normalize_policy(bandit_raw, mutable, min_explore=0.005)

    policies: dict[str, dict[str, float]] = {
        "baseline_historical": baseline,
        "naive_vanity_views_greedy": naive_views,
        "impatient_sleeping_bandit": impatient_bandit,
    }

    # 4. Optional Champion/Candidate Genome Policy (if genome persona_weights provided)
    g_weights = ((genome or {}).get("active_alleles") or {}).get("persona_weights")
    if isinstance(g_weights, dict) and g_weights:
        g_raw = {pk: max(0.0, _safe_float(g_weights.get(pk), 0.0)) for pk in mutable}
        policies["hook_dna_genome_policy"] = _normalize_policy(g_raw, mutable, min_explore=0.005)

    return policies


def _bootstrap_ci95(
    values: list[float],
    weights: list[float] | None = None,
    *,
    n_boot: int = 400,
    seed: int = 42,
) -> tuple[float, float]:
    n = len(values)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return round(values[0], 2), round(values[0], 2)
    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(n_boot):
        if weights is None:
            tot = 0.0
            for _j in range(n):
                tot += values[rng.randrange(n)]
            samples.append(tot / n)
        else:
            num = 0.0
            den = 0.0
            for _j in range(n):
                idx = rng.randrange(n)
                num += weights[idx] * values[idx]
                den += weights[idx]
            samples.append(num / den if den > 1e-12 else 0.0)
    samples.sort()
    lo = samples[int(0.025 * len(samples))]
    hi = samples[min(len(samples) - 1, int(0.975 * len(samples)))]
    return round(lo, 2), round(hi, 2)


def evaluate_policy_counterfactual(
    *,
    policy_name: str,
    policy_probs: dict[str, float],
    episodes: list[HistoricalEpisode],
    clip_max: float = 10.0,
    n_boot: int = 400,
    seed: int = 42,
) -> dict[str, Any]:
    """Evaluate a target policy using Direct Replay, Clipped IPS, SNIPS, and Doubly-Robust."""
    if not episodes:
        return {
            "policy_name": policy_name,
            "episodes": 0,
            "direct_replay_rpm_usd": 0.0,
            "ips_rpm_usd": 0.0,
            "snips_rpm_usd": 0.0,
            "doubly_robust_rpm_usd": 0.0,
            "effective_sample_size": 0.0,
        }

    # Top deterministic arm for Netflix rejection-sampling direct replay match
    top_arm = max(policy_probs.items(), key=lambda kv: kv[1])[0]

    ips_terms: list[float] = []
    ep_weights: list[float] = []
    snips_weights: list[float] = []
    snips_rewards: list[float] = []
    dr_terms: list[float] = []
    matched_rewards: list[float] = []
    clipped_count = 0

    for ep in episodes:
        a = ep.logged_arm
        pi_a = max(0.0, float(policy_probs.get(a, 0.0)))
        p0_a = max(1e-6, float(ep.logging_propensity))
        raw_w = pi_a / p0_a
        if raw_w > clip_max:
            clipped_count += 1
        w = min(clip_max, raw_w)
        ew = max(1e-6, float(ep.episode_weight))
        r = ep.realized_bio150_rpm_usd

        # Direct Replay matching (Netflix rejection sampling on greedy top arm)
        if a == top_arm:
            matched_rewards.append(r)

        # Exposure-weighted IPS & SNIPS
        ips_terms.append(w * r)
        ep_weights.append(ew)
        snips_weights.append(w * ew)
        snips_rewards.append(r)

        # Doubly-Robust: DM(x, pi) + w * (r - r_hat(x, a))
        dm_pred = sum(
            float(policy_probs.get(arm_k, 0.0)) * float(ep.surrogate_by_arm.get(arm_k, 0.0))
            for arm_k in ep.available_arms
        )
        r_hat_a = float(ep.surrogate_by_arm.get(a, 0.0))
        dr_terms.append(dm_pred + w * (r - r_hat_a))

    n = len(episodes)
    sum_ew = sum(ep_weights) or 1.0
    ips_est = sum(ew * t for ew, t in zip(ep_weights, ips_terms)) / sum_ew
    sum_w = sum(snips_weights)
    sum_w2 = sum(w * w for w in snips_weights)
    snips_est = (sum(w * r for w, r in zip(snips_weights, snips_rewards)) / sum_w) if sum_w > 1e-12 else 0.0
    dr_est = sum(ew * t for ew, t in zip(ep_weights, dr_terms)) / sum_ew
    direct_est = (sum(matched_rewards) / len(matched_rewards)) if matched_rewards else snips_est
    ess = (sum_w * sum_w / sum_w2) if sum_w2 > 1e-12 else 0.0

    snips_ci = _bootstrap_ci95(snips_rewards, snips_weights, n_boot=n_boot, seed=seed)
    dr_ci = _bootstrap_ci95(dr_terms, ep_weights, n_boot=n_boot, seed=seed + 17)

    return {
        "policy_name": policy_name,
        "episodes": n,
        "greedy_top_arm": top_arm,
        "direct_replay_matches": len(matched_rewards),
        "direct_replay_rpm_usd": round(direct_est, 2),
        "ips_rpm_usd": round(ips_est, 2),
        "snips_rpm_usd": round(snips_est, 2),
        "snips_ci95_usd": list(snips_ci),
        "doubly_robust_rpm_usd": round(dr_est, 2),
        "doubly_robust_ci95_usd": list(dr_ci),
        "effective_sample_size": round(ess, 2),
        "ess_ratio": round(ess / max(1, n), 4),
        "clipped_weights_count": clipped_count,
        "policy_allocation_pct": {k: round(v * 100.0, 2) for k, v in sorted(policy_probs.items())},
    }


def run_offline_replay_backtest(
    *,
    waterfall_path: Path = DEFAULT_WATERFALL_PATH,
    dashboard_path: Path = DEFAULT_DASHBOARD_PATH,
    snapshots_path: Path = DEFAULT_SNAPSHOTS_PATH,
    genome: dict[str, Any] | None = None,
    seed: int = 42,
    clip_max: float = 10.0,
    n_boot: int = 400,
    min_ess: float = 20.0,
) -> dict[str, Any]:
    """Run full Spotify+Duolingo Bandit ranking + Netflix Offline Counterfactual Replay."""
    hp = BanditHyperparams.from_genome(genome)
    arms, meta = load_station_arm_telemetries(
        waterfall_path=waterfall_path,
        dashboard_path=dashboard_path,
        snapshots_path=snapshots_path,
    )
    if not meta["morocco_dev_lock_ok"]:
        raise RuntimeError(
            f"ZERO_CLICK_ATTRIBUTION_LOCK_BREACH: expected {MOROCCO_DEV_CLICKS_LOCK}, got {meta['morocco_dev_clicks']}"
        )

    engine = ImpatientSleepingBanditEngine(
        hp=hp,
        fleet_baseline_rpm_usd=meta["fleet_baseline_rpm_usd"],
        us_epc_usd=meta["us_epc_usd"],
        seed=seed,
    )
    ranking = engine.score_arms(arms)
    episodes, ep_meta = build_historical_episodes(
        arms=arms,
        engine=engine,
        snapshots_path=snapshots_path,
    )
    policies = build_policy_distributions(arms=arms, ranking=ranking, genome=genome)

    evals: dict[str, dict[str, Any]] = {}
    for pname, pprobs in policies.items():
        evals[pname] = evaluate_policy_counterfactual(
            policy_name=pname,
            policy_probs=pprobs,
            episodes=episodes,
            clip_max=clip_max,
            n_boot=n_boot,
            seed=seed,
        )

    base = evals["baseline_historical"]
    base_snips = max(1e-6, base["snips_rpm_usd"])
    base_dr = max(1e-6, base["doubly_robust_rpm_usd"])

    for pname, ev in evals.items():
        ev["lift_vs_baseline_snips_pct"] = round(100.0 * (ev["snips_rpm_usd"] - base_snips) / base_snips, 2)
        ev["lift_vs_baseline_dr_pct"] = round(100.0 * (ev["doubly_robust_rpm_usd"] - base_dr) / base_dr, 2)

    cand = evals["impatient_sleeping_bandit"]
    promote_ok = (
        cand["lift_vs_baseline_snips_pct"] > 0.0
        and cand["lift_vs_baseline_dr_pct"] > 0.0
        and cand["snips_ci95_usd"][0] > base["snips_rpm_usd"] * 0.95
        and cand["effective_sample_size"] >= min_ess
        and meta["morocco_dev_lock_ok"]
        and meta["zero_maya_ok"]
    )
    verdict = "PROMOTE_POLICY" if promote_ok else "HOLD_POLICY"

    return {
        "schema_version": "hq5_netflix_offline_replay.v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "ok": True,
        "verdict": verdict,
        "objective_weights": {
            "bio_weight": BIO_CHANNEL_WEIGHT,
            "dm_weight": DM_CHANNEL_WEIGHT,
        },
        "meta": meta,
        "episode_dataset": ep_meta,
        "bandit_ranking": ranking,
        "cooldown_recovery_proof": run_cooldown_recovery_demo(hp),
        "offline_replay_evaluations": evals,
        "headline_lift": {
            "baseline_snips_rpm_usd": base["snips_rpm_usd"],
            "bandit_snips_rpm_usd": cand["snips_rpm_usd"],
            "bandit_lift_snips_pct": cand["lift_vs_baseline_snips_pct"],
            "baseline_dr_rpm_usd": base["doubly_robust_rpm_usd"],
            "bandit_dr_rpm_usd": cand["doubly_robust_rpm_usd"],
            "bandit_lift_dr_pct": cand["lift_vs_baseline_dr_pct"],
            "naive_vanity_lift_snips_pct": evals["naive_vanity_views_greedy"]["lift_vs_baseline_snips_pct"],
            "bandit_ess": cand["effective_sample_size"],
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description="HQ-5 Netflix Offline Counterfactual Replay (IPS / SNIPS / Doubly-Robust)"
    )
    ap.add_argument("--waterfall", type=Path, default=DEFAULT_WATERFALL_PATH)
    ap.add_argument("--dashboard", type=Path, default=DEFAULT_DASHBOARD_PATH)
    ap.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS_PATH)
    ap.add_argument("--genome", type=Path, default=DEFAULT_GENOME_PATH)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--clip-max", type=float, default=10.0)
    ap.add_argument("--n-boot", type=int, default=400)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    genome = _load_json(args.genome, {})
    try:
        report = run_offline_replay_backtest(
            waterfall_path=args.waterfall,
            dashboard_path=args.dashboard,
            snapshots_path=args.snapshots,
            genome=genome,
            seed=args.seed,
            clip_max=args.clip_max,
            n_boot=args.n_boot,
        )
    except RuntimeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 2

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        hl = report["headline_lift"]
        print(
            f"NETFLIX OFFLINE REPLAY {report['verdict']} | episodes={report['episode_dataset']['episodes_constructed']} "
            f"| SNIPS lift={hl['bandit_lift_snips_pct']:+.2f}% | DR lift={hl['bandit_lift_dr_pct']:+.2f}% "
            f"| ESS={hl['bandit_ess']} | MA_clicks={report['meta']['morocco_dev_clicks']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
