#!/usr/bin/env python3
"""
impatient_sleeping_bandit.py — Spotify Impatient Bandit + Duolingo Sleeping/Recovering Bandit (HQ-5).

Zero LLM tokens. Zero external HTTP calls (morocco_dev_clicks == 280 locked). Zero clipboard writes.
Pure Python 3 stdlib so it runs identically across every local and remote Station v2 environment.

Combines two research-backed bandit mechanisms tailored for Rootation Station v2:
  1. Spotify Impatient Bandits (Zhang et al., 2025):
     Progressive Gaussian Bayesian fusion of fast T+6h..T+48h US_CLICK_SURROGATE_ONLY proxies
     (3s hold, completion proxy, real-time 0h-lag Linktw.in US clicks) with delayed mature
     T+72h+ ground-truth Amazon Bio-150% RPM (48h Amazon Orders attribution lag + 24h mature cohort),
     explicitly weighting 97.4% Bio Creator Connections ($68.93/order) vs 2.56% DM ($22.98/order)
     and penalizing mature high-view / low-ATC Vampire clickbait (e.g. Carlos 3.14% ATC).
     Refuses KILL/DOWNWEIGHT on zero orders inside the 48h/72h lag window (HOLD_PENDING_48H_LAG).
  2. Duolingo Sleeping, Recovering Bandits (Yancey & Settles, KDD 2020):
     Context eligibility masks (permanently blocking retired Maya, freezing Marisol A/B ES PDP
     against slot mutation) plus pull-induced creative fatigue decay and exponential cooldown
     recovery that sleeps fatigued arms and automatically re-admits them once recovered.

Usage:
  python3 scripts/hq5/impatient_sleeping_bandit.py --json
  python3 scripts/hq5/impatient_sleeping_bandit.py --simulate-cooldown-demo --json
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

from scripts.hq5 import (
    ACTIVE_FB_PAGES,
    BIO_COMMISSION_PCT,
    BIO_PAYOUT_PER_ORDER_USD,
    DM_COMMISSION_PCT,
    EN_FB_PAGES,
    ES_FB_PAGES,
    MOROCCO_DEV_CLICKS_LOCK,
    REPO_ROOT,
    RETIRED_PERSONAS,
)

# Empirically calibrated M50 / Station v2 objective weights (97.4% Bio vs 2.56% DM)
BIO_CHANNEL_WEIGHT = 0.974
DM_CHANNEL_WEIGHT = 0.0256
_CHANNEL_WEIGHT_SUM = BIO_CHANNEL_WEIGHT + DM_CHANNEL_WEIGHT
BIO_WEIGHT_NORM = BIO_CHANNEL_WEIGHT / _CHANNEL_WEIGHT_SUM
DM_WEIGHT_NORM = DM_CHANNEL_WEIGHT / _CHANNEL_WEIGHT_SUM

DM_TO_BIO_COMMISSION_RATIO = DM_COMMISSION_PCT / BIO_COMMISSION_PCT  # 50 / 150 = 1/3
ATTRIBUTION_LAG_HOURS = 48.0
MIN_ORDER_EVAL_AGE_HOURS = 72.0
IMMATURE_SIGNAL_MODE = "US_CLICK_SURROGATE_ONLY"
MATURE_ORDER_EVAL_WINDOW = "T+72h+"
FROZEN_AB_PERSONAS: frozenset[str] = frozenset({"marisol"})
RETIRED_PERSONAS_SET: frozenset[str] = frozenset(p.lower() for p in RETIRED_PERSONAS)

DEFAULT_WATERFALL_PATH = REPO_ROOT / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json"
DEFAULT_DASHBOARD_PATH = REPO_ROOT / "fleet-performance-viewer" / "data" / "dashboard_payload.json"
DEFAULT_SNAPSHOTS_PATH = REPO_ROOT / "fleet-performance-viewer" / "data" / "snapshots.jsonl"
DEFAULT_GENOME_PATH = REPO_ROOT / "data" / "hook_dna_genome.json"
DEFAULT_HOOKS_BANK_PATH = REPO_ROOT / "plans" / "rootation_coach_hooks_bank.json"


def _normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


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


def assert_not_retired_persona(persona: str) -> None:
    if (persona or "").strip().lower() in RETIRED_PERSONAS_SET:
        raise ValueError(
            f"NO_MAYA_LOCK_VIOLATION: Persona '{persona}' is permanently retired and forbidden."
        )


def compute_weighted_bio150_rpm_per_1m(
    *,
    views: float,
    bio_us_clicks: float,
    dm_us_clicks: float,
    us_epc_usd: float = 3.08,
) -> dict[str, float]:
    """Compute Bio-150% objective RPM ($ per 1M views) weighting 97.4% Bio vs 2.56% DM."""
    safe_views = max(float(views), 1.0)
    bio_rev_usd = float(bio_us_clicks) * float(us_epc_usd)
    dm_rev_usd = float(dm_us_clicks) * float(us_epc_usd) * DM_TO_BIO_COMMISSION_RATIO
    raw_combined_rev_usd = bio_rev_usd + dm_rev_usd
    # Objective-weighted channel revenue emphasizing Bio-150% (97.4%) vs DM-50% (2.56%)
    weighted_rev_usd = (BIO_CHANNEL_WEIGHT * bio_rev_usd) + (DM_CHANNEL_WEIGHT * dm_rev_usd)
    scale_1m = 1_000_000.0 / safe_views
    return {
        "bio_rev_usd": round(bio_rev_usd, 2),
        "dm_rev_usd": round(dm_rev_usd, 2),
        "raw_combined_rev_usd": round(raw_combined_rev_usd, 2),
        "weighted_rev_usd": round(weighted_rev_usd, 2),
        "raw_rpm_per_1m_usd": round(raw_combined_rev_usd * scale_1m, 2),
        "bio150_weighted_rpm_per_1m_usd": round(weighted_rev_usd * scale_1m, 2),
    }


@dataclass
class BanditHyperparams:
    t6h_hold_weight: float = 0.35
    t6h_completion_weight: float = 0.25
    t6h_bio_intent_weight: float = 0.40
    fatigue_decay_rate: float = 0.42
    cooldown_hours_same_page: float = 72.0
    recovery_tau_hours: float = 48.0
    readmit_recovery_threshold: float = 0.65
    vampire_atc_penalty_floor: float = 0.35
    min_fatigue_floor: float = 0.15
    hook_decay_penalty_trigger_pct: float = 20.0
    cold_start_prior_rpm_usd: float = 220.0
    prior_std_rpm_usd: float = 420.0
    proxy_noise_std_rpm_usd: float = 340.0
    obs_scale_views: float = 60_000.0
    allocation_temperature: float = 280.0

    @classmethod
    def from_genome(cls, genome: dict[str, Any] | None) -> "BanditHyperparams":
        hp = (genome or {}).get("bandit_hyperparams") or {}
        base = cls()
        return cls(
            t6h_hold_weight=_safe_float(hp.get("t6h_hold_weight"), base.t6h_hold_weight),
            t6h_completion_weight=_safe_float(hp.get("t6h_completion_weight"), base.t6h_completion_weight),
            t6h_bio_intent_weight=_safe_float(hp.get("t6h_bio_intent_weight"), base.t6h_bio_intent_weight),
            fatigue_decay_rate=_safe_float(hp.get("fatigue_decay_rate"), base.fatigue_decay_rate),
            cooldown_hours_same_page=_safe_float(hp.get("cooldown_hours_same_page"), base.cooldown_hours_same_page),
            recovery_tau_hours=_safe_float(hp.get("recovery_tau_hours"), base.recovery_tau_hours),
            readmit_recovery_threshold=_safe_float(
                hp.get("readmit_recovery_threshold"), base.readmit_recovery_threshold
            ),
            vampire_atc_penalty_floor=_safe_float(
                hp.get("vampire_atc_penalty_floor"), base.vampire_atc_penalty_floor
            ),
        )


@dataclass
class ArmTelemetry:
    arm_id: str
    page_key: str
    phone: str
    language: str
    views: float
    hold_3s_pct: float
    visits: float
    completion_proxy: float
    bio_ext_clicks: float
    bio_us_clicks: float
    dm_ext_clicks: float
    dm_us_clicks: float
    bio_ctr_pct: float
    us_bio_share_pct: float
    recent_pulls: int = 0
    hours_since_last_pull: float = 96.0
    hook_3d_decay_pct: float = 0.0
    is_partner_50_50: bool = False
    vampire_suspect: bool = False
    cohort_age_hours: float | None = None
    observed_orders: int | None = None
    mature_lens_backed: bool = False


@dataclass
class RecoveryStatus:
    state: str  # AWAKE | COOLDOWN_SLEEPING | RECOVERED_ELIGIBLE | FROZEN_AB | RETIRED_BLOCKED | CONTEXT_SLEEPING
    eligible: bool
    sleeping_reason: str | None
    fatigue_floor: float
    recovery_multiplier: float
    hours_since_last_pull: float
    hours_until_readmit: float | None
    cooldown_window_hours: float = 72.0


@dataclass
class ArmPosteriorEvaluation:
    arm_id: str
    page_key: str
    phone: str
    language: str
    views: int
    hold_3s_pct: float
    completion_proxy: float
    bio_intent_score: float
    vampire_penalty: float
    t6h_surrogate_rpm_usd: float
    observed_bio150_rpm_usd: float
    posterior_mean_rpm_usd: float
    posterior_std_rpm_usd: float
    ucb_95_rpm_usd: float
    thompson_sample_rpm_usd: float
    prob_beat_fleet_median: float
    recovery: dict[str, Any]
    effective_allocation_score: float
    recommended_slot_share_pct: float
    action: str
    attribution_lag_status: str = "MATURE_ELIGIBLE"
    signal_mode: str = "MATURE_BIO150_AND_SURROGATE"


def evaluate_order_maturity_guard(
    cohort_age_hours: float | None,
    *,
    observed_orders: int | None = None,
    mature_lens_backed: bool = False,
) -> dict[str, Any]:
    """Fail-closed 48h/72h Amazon Orders attribution lag guard for bandit arms."""
    if cohort_age_hours is not None and float(cohort_age_hours) < MIN_ORDER_EVAL_AGE_HOURS and not mature_lens_backed:
        return {
            "mature_for_orders": False,
            "allow_order_based_kill_or_downweight": False,
            "status": "HOLD_PENDING_48H_LAG",
            "signal_mode": IMMATURE_SIGNAL_MODE,
            "cohort_age_hours": float(cohort_age_hours),
            "observed_orders": observed_orders,
            "attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
            "min_order_eval_age_hours": MIN_ORDER_EVAL_AGE_HOURS,
        }
    return {
        "mature_for_orders": True,
        "allow_order_based_kill_or_downweight": True,
        "status": "MATURE_ELIGIBLE",
        "signal_mode": "MATURE_BIO150_AND_SURROGATE",
        "cohort_age_hours": float(cohort_age_hours) if cohort_age_hours is not None else None,
        "observed_orders": observed_orders,
        "attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
        "min_order_eval_age_hours": MIN_ORDER_EVAL_AGE_HOURS,
    }


class SleepingRecoveringArmTracker:
    """Duolingo Sleeping, Recovering Bandit state tracker (fatigue decay + exponential recovery)."""

    def __init__(self, hp: BanditHyperparams | None = None) -> None:
        self.hp = hp or BanditHyperparams()
        self._state: dict[str, dict[str, Any]] = {}

    def register_arm(
        self,
        arm_id: str,
        *,
        page_key: str,
        recent_pulls: int = 0,
        hours_since_last_pull: float = 96.0,
        hook_3d_decay_pct: float = 0.0,
    ) -> None:
        assert_not_retired_persona(page_key)
        self._state[arm_id] = {
            "page_key": page_key.lower(),
            "recent_pulls": max(0, int(recent_pulls)),
            "hours_since_last_pull": max(0.0, float(hours_since_last_pull)),
            "hook_3d_decay_pct": max(0.0, float(hook_3d_decay_pct)),
        }

    def record_pull(self, arm_id: str, *, hook_3d_decay_pct: float | None = None) -> RecoveryStatus:
        st = self._state.setdefault(
            arm_id,
            {"page_key": arm_id.lower(), "recent_pulls": 0, "hours_since_last_pull": 0.0, "hook_3d_decay_pct": 0.0},
        )
        assert_not_retired_persona(st["page_key"])
        st["recent_pulls"] = int(st["recent_pulls"]) + 1
        st["hours_since_last_pull"] = 0.0
        if hook_3d_decay_pct is not None:
            st["hook_3d_decay_pct"] = max(0.0, float(hook_3d_decay_pct))
        return self.evaluate_eligibility(arm_id)

    def advance_time_hours(self, delta_hours: float) -> None:
        dh = max(0.0, float(delta_hours))
        for st in self._state.values():
            st["hours_since_last_pull"] = float(st["hours_since_last_pull"]) + dh

    def evaluate_eligibility(
        self,
        arm_id: str,
        *,
        page_key: str | None = None,
        allowed_languages: set[str] | None = None,
        arm_language: str | None = None,
        allowed_phones: set[str] | None = None,
        arm_phone: str | None = None,
    ) -> RecoveryStatus:
        st = self._state.get(
            arm_id,
            {
                "page_key": (page_key or arm_id).lower(),
                "recent_pulls": 0,
                "hours_since_last_pull": 96.0,
                "hook_3d_decay_pct": 0.0,
            },
        )
        pk = (page_key or st.get("page_key") or arm_id).strip().lower()
        pulls = max(0, int(st.get("recent_pulls", 0)))
        dt_h = max(0.0, float(st.get("hours_since_last_pull", 96.0)))
        decay_3d = max(0.0, float(st.get("hook_3d_decay_pct", 0.0)))

        # Hard Lock 1: Retired Maya is permanently blocked (strict RFC 8259 JSON: None, never Infinity)
        if pk in RETIRED_PERSONAS_SET:
            return RecoveryStatus(
                state="RETIRED_BLOCKED",
                eligible=False,
                sleeping_reason="NO_MAYA_LOCK",
                fatigue_floor=0.0,
                recovery_multiplier=0.0,
                hours_since_last_pull=round(dt_h, 2),
                hours_until_readmit=None,
                cooldown_window_hours=self.hp.cooldown_hours_same_page,
            )

        # Hard Lock 2: Marisol A/B ES PDP freeze sleeps mutable reallocation
        if pk in FROZEN_AB_PERSONAS:
            return RecoveryStatus(
                state="FROZEN_AB",
                eligible=False,
                sleeping_reason="MARISOL_AB_FREEZE",
                fatigue_floor=1.0,
                recovery_multiplier=0.0,
                hours_since_last_pull=round(dt_h, 2),
                hours_until_readmit=0.0,
                cooldown_window_hours=self.hp.cooldown_hours_same_page,
            )

        # Context eligibility mask (Sleeping Bandit)
        if allowed_languages and arm_language and arm_language not in allowed_languages:
            return RecoveryStatus(
                state="CONTEXT_SLEEPING",
                eligible=False,
                sleeping_reason=f"LANGUAGE_MASK:{arm_language}",
                fatigue_floor=1.0,
                recovery_multiplier=0.0,
                hours_since_last_pull=round(dt_h, 2),
                hours_until_readmit=0.0,
                cooldown_window_hours=self.hp.cooldown_hours_same_page,
            )
        if allowed_phones and arm_phone and arm_phone not in allowed_phones:
            return RecoveryStatus(
                state="CONTEXT_SLEEPING",
                eligible=False,
                sleeping_reason=f"PHONE_MASK:{arm_phone}",
                fatigue_floor=1.0,
                recovery_multiplier=0.0,
                hours_since_last_pull=round(dt_h, 2),
                hours_until_readmit=0.0,
                cooldown_window_hours=self.hp.cooldown_hours_same_page,
            )

        if pulls == 0 and decay_3d < self.hp.hook_decay_penalty_trigger_pct:
            return RecoveryStatus(
                state="AWAKE",
                eligible=True,
                sleeping_reason=None,
                fatigue_floor=1.0,
                recovery_multiplier=1.0,
                hours_since_last_pull=round(dt_h, 2),
                hours_until_readmit=0.0,
                cooldown_window_hours=self.hp.cooldown_hours_same_page,
            )

        # Duolingo fatigue floor + Andromeda leading 3d hook-rate decay modifier
        base_floor = math.exp(-self.hp.fatigue_decay_rate * max(pulls, 1))
        if decay_3d >= self.hp.hook_decay_penalty_trigger_pct:
            extra_penalty = max(0.35, 1.0 - (decay_3d / 100.0))
            base_floor *= extra_penalty
        fatigue_floor = max(self.hp.min_fatigue_floor, min(0.99, base_floor))

        # Exponential recovery curve as arm rests (bounded by cooldown_hours_same_page window)
        tau = max(1.0, self.hp.recovery_tau_hours)
        cooldown_cap = max(1.0, self.hp.cooldown_hours_same_page)
        recovery = 1.0 - (1.0 - fatigue_floor) * math.exp(-dt_h / tau)
        recovery = max(fatigue_floor, min(1.0, recovery))

        thresh = self.hp.readmit_recovery_threshold
        # Hard cooldown gate when severe over-pull (>=4) or hook decay occurs inside cooldown_hours_same_page
        severe_cooldown_active = (pulls >= 4 or decay_3d >= self.hp.hook_decay_penalty_trigger_pct) and (dt_h < cooldown_cap)
        if (recovery < thresh and dt_h < cooldown_cap) or severe_cooldown_active:
            # Solve 1 - (1 - f)*exp(-t/tau) = thresh -> t_req = -tau * ln((1 - thresh) / (1 - f))
            ratio = max(1e-9, (1.0 - thresh) / max(1e-9, 1.0 - fatigue_floor))
            t_req = min(cooldown_cap, max(0.0, -tau * math.log(ratio)))
            if severe_cooldown_active:
                t_req = max(t_req, cooldown_cap)
            rem = max(0.0, t_req - dt_h)
            return RecoveryStatus(
                state="COOLDOWN_SLEEPING",
                eligible=False,
                sleeping_reason=f"FATIGUE_COOLDOWN(pulls={pulls},recovery={recovery:.3f}<{thresh:.2f},window={cooldown_cap:.0f}h)",
                fatigue_floor=round(fatigue_floor, 4),
                recovery_multiplier=round(recovery, 4),
                hours_since_last_pull=round(dt_h, 2),
                hours_until_readmit=round(rem, 2),
                cooldown_window_hours=cooldown_cap,
            )

        state = "RECOVERED_ELIGIBLE" if pulls > 0 else "AWAKE"
        return RecoveryStatus(
            state=state,
            eligible=True,
            sleeping_reason=None,
            fatigue_floor=round(fatigue_floor, 4),
            recovery_multiplier=round(recovery, 4),
            hours_since_last_pull=round(dt_h, 2),
            hours_until_readmit=0.0,
            cooldown_window_hours=cooldown_cap,
        )


class ImpatientSleepingBanditEngine:
    """Fuses Spotify Impatient T+6h Bayesian posteriors with Duolingo Sleeping/Recovering eligibility."""

    def __init__(
        self,
        *,
        hp: BanditHyperparams | None = None,
        fleet_baseline_rpm_usd: float = 1157.49,
        us_epc_usd: float = 3.08,
        seed: int = 42,
    ) -> None:
        self.hp = hp or BanditHyperparams()
        self.fleet_baseline_rpm_usd = float(fleet_baseline_rpm_usd)
        self.us_epc_usd = float(us_epc_usd)
        self.seed = int(seed)
        self.tracker = SleepingRecoveringArmTracker(self.hp)

    def predict_t6h_surrogate_rpm(self, arm: ArmTelemetry) -> tuple[float, float, float]:
        """Map fast T+6h proxies (3s hold, completion, Bio-intent) -> calibrated Bio-150% RPM ($/1M)."""
        hold_norm = max(0.0, min(1.6, arm.hold_3s_pct / 35.0))
        comp_norm = max(0.05, min(1.5, arm.completion_proxy / 0.45))

        # Bio-intent proxy: explicitly weights Bio 97.4% vs DM 2.56% and US audience share
        total_ext = arm.bio_ext_clicks + arm.dm_ext_clicks
        if total_ext > 0:
            bio_route_ratio = arm.bio_ext_clicks / total_ext
            dm_route_ratio = arm.dm_ext_clicks / total_ext
            channel_quality = (BIO_WEIGHT_NORM * bio_route_ratio) + (
                DM_WEIGHT_NORM * dm_route_ratio * DM_TO_BIO_COMMISSION_RATIO
            )
            us_share = max(0.0, min(1.0, arm.us_bio_share_pct / 100.0))
            ctr_factor = max(0.0, min(2.0, arm.bio_ctr_pct / 4.2))
            bio_intent = min(1.8, ctr_factor * (0.25 + 0.75 * us_share) * max(0.25, channel_quality * 1.05))
        else:
            # Conservative empirical-Bayes cold-start shrinkage for 0-click pages
            # Pages with >10k views and 0 clicks decay sharply toward low RPM; tiny pages retain modest exploration prior
            visit_rate = (arm.visits / max(arm.views, 1.0)) if arm.views > 0 else 0.01
            zero_click_shrink = 1.0 / (1.0 + (max(arm.views, 0.0) / 8_000.0))
            bio_intent = max(0.03, min(0.32, (0.14 + (visit_rate / 0.015) * 0.12) * zero_click_shrink))

        # Vampire Clickbait discount (Carlos pattern: >100k views with low US share or weak Bio CTR)
        # Fail-closed 48h/72h attribution lag lock: NEVER downweight an immature (<72h) non-Lens-backed cohort!
        guard = evaluate_order_maturity_guard(
            arm.cohort_age_hours,
            observed_orders=arm.observed_orders,
            mature_lens_backed=arm.mature_lens_backed,
        )
        vampire_penalty = 1.0
        if guard["allow_order_based_kill_or_downweight"] and (
            arm.vampire_suspect
            or (arm.views >= 100_000 and (arm.us_bio_share_pct < 60.0 or arm.bio_ctr_pct < 3.0))
        ):
            us_ratio = max(0.1, min(1.0, arm.us_bio_share_pct / 85.0)) if total_ext > 0 else 0.30
            vampire_penalty = max(self.hp.vampire_atc_penalty_floor, us_ratio * 0.65)

        w_sum = max(1e-9, self.hp.t6h_hold_weight + self.hp.t6h_completion_weight + self.hp.t6h_bio_intent_weight)
        composite_idx = (
            self.hp.t6h_hold_weight * hold_norm
            + self.hp.t6h_completion_weight * comp_norm
            + self.hp.t6h_bio_intent_weight * bio_intent
        ) / w_sum

        if total_ext > 0:
            # Calibrate active click-producing pages around fleet Bio-150% RPM anchor
            surrogate_rpm = self.fleet_baseline_rpm_usd * (0.45 * composite_idx + 0.55 * bio_intent) * vampire_penalty
        else:
            # Zero-click pages are strictly capped to calibrated cold-start surrogate range ($30..$260/1M)
            surrogate_rpm = self.hp.cold_start_prior_rpm_usd * (0.50 * composite_idx + 0.50 * (bio_intent / 0.25)) * vampire_penalty
        return round(max(0.0, surrogate_rpm), 2), round(bio_intent, 4), round(vampire_penalty, 4)

    def score_arms(
        self,
        arms: list[ArmTelemetry],
        *,
        allowed_languages: set[str] | None = None,
        allowed_phones: set[str] | None = None,
    ) -> dict[str, Any]:
        rng = random.Random(self.seed)
        filtered_arms: list[ArmTelemetry] = []
        blocked_retired: list[str] = []

        for arm in arms:
            if arm.page_key.strip().lower() in RETIRED_PERSONAS_SET:
                blocked_retired.append(arm.arm_id)
                continue
            filtered_arms.append(arm)
            self.tracker.register_arm(
                arm.arm_id,
                page_key=arm.page_key,
                recent_pulls=arm.recent_pulls,
                hours_since_last_pull=arm.hours_since_last_pull,
                hook_3d_decay_pct=arm.hook_3d_decay_pct,
            )

        # Compute progressive Bayesian posteriors with conservative cold-start empirical Bayes prior
        raw_evals: list[tuple[ArmTelemetry, float, float, float, float, float, float, RecoveryStatus, dict[str, Any]]] = []
        prior_mu = self.hp.cold_start_prior_rpm_usd
        prior_tau = 1.0 / (self.hp.prior_std_rpm_usd ** 2)

        for arm in filtered_arms:
            guard = evaluate_order_maturity_guard(
                arm.cohort_age_hours,
                observed_orders=arm.observed_orders,
                mature_lens_backed=arm.mature_lens_backed,
            )
            surrogate_rpm, bio_intent, vampire_penalty = self.predict_t6h_surrogate_rpm(arm)
            obs = compute_weighted_bio150_rpm_per_1m(
                views=arm.views,
                bio_us_clicks=arm.bio_us_clicks,
                dm_us_clicks=arm.dm_us_clicks,
                us_epc_usd=self.us_epc_usd,
            )
            obs_rpm = obs["bio150_weighted_rpm_per_1m_usd"]

            # Surrogate observation precision scales with early impressions
            proxy_conf = min(1.0, max(0.25, math.sqrt(max(arm.views, 100.0) / 15_000.0)))
            proxy_tau = proxy_conf / (self.hp.proxy_noise_std_rpm_usd ** 2)

            # Delayed ground-truth precision grows linearly with views & real click or exposure evidence.
            # Inside <48h lag window with 0 US clicks, do NOT drag posterior to $0; route strictly to surrogate.
            immature_zero_click_lag = (
                not guard["allow_order_based_kill_or_downweight"]
                and (arm.bio_us_clicks + arm.dm_us_clicks) <= 0
                and arm.cohort_age_hours is not None
                and arm.cohort_age_hours < ATTRIBUTION_LAG_HOURS
            )
            has_obs_signal = ((arm.bio_ext_clicks + arm.dm_ext_clicks) > 0 or arm.views >= 5_000) and not immature_zero_click_lag
            obs_weight = (arm.views / self.hp.obs_scale_views) if has_obs_signal else 0.0
            obs_tau = obs_weight / ((self.hp.prior_std_rpm_usd * 0.45) ** 2)

            post_tau = prior_tau + proxy_tau + obs_tau
            post_mu = (prior_tau * prior_mu + proxy_tau * surrogate_rpm + obs_tau * obs_rpm) / post_tau
            post_mu = max(0.0, post_mu)
            post_std = 1.0 / math.sqrt(post_tau)

            rec = self.tracker.evaluate_eligibility(
                arm.arm_id,
                page_key=arm.page_key,
                allowed_languages=allowed_languages,
                arm_language=arm.language,
                allowed_phones=allowed_phones,
                arm_phone=arm.phone,
            )
            raw_evals.append(
                (arm, bio_intent, vampire_penalty, surrogate_rpm, obs_rpm, post_mu, post_std, rec, guard)
            )

        means = sorted(x[5] for x in raw_evals) or [self.hp.cold_start_prior_rpm_usd]
        fleet_median = means[len(means) // 2]

        evaluated: list[ArmPosteriorEvaluation] = []
        eligible_scores: dict[str, float] = {}

        for arm, bio_intent, vampire_penalty, surrogate_rpm, obs_rpm, post_mu, post_std, rec, guard in raw_evals:
            z = (post_mu - fleet_median) / max(post_std, 1e-6)
            p_beat = _normal_cdf(z)
            ucb_95 = post_mu + 1.645 * post_std
            ts_sample = max(0.0, rng.gauss(post_mu, post_std))

            would_vampire_kill = arm.vampire_suspect or (arm.views >= 100_000 and vampire_penalty < 0.75)

            # Auto-Kill / Auto-Scale decision rules (from Blueprint Part II.12 + 48h/72h Attribution Lag Lock)
            if rec.state == "FROZEN_AB":
                action = "FROZEN_OBSERVE_ONLY"
            elif rec.state == "COOLDOWN_SLEEPING":
                action = "SLEEP_COOLDOWN"
            elif rec.state == "CONTEXT_SLEEPING":
                action = "SLEEP_CONTEXT"
            elif not guard["allow_order_based_kill_or_downweight"] and (
                would_vampire_kill or arm.observed_orders == 0
            ):
                action = "HOLD_PENDING_48H_LAG"
            elif would_vampire_kill:
                action = "AUTO_KILL_VAMPIRE_ANGLE"
            elif p_beat >= 0.80 and post_mu >= self.fleet_baseline_rpm_usd * 0.80:
                action = "AUTO_SCALE"
            elif arm.views < 5_000:
                action = "EXPLORE_REVIVE_ZERO_US"
            else:
                action = "HOLD_OPTIMIZE"

            # Effective allocation score blends Posterior + Thompson, discounted on mature Vampire arms only
            if rec.eligible:
                vamp_slot_mult = 0.45 if action == "AUTO_KILL_VAMPIRE_ANGLE" else 1.0
                eff_score = (0.75 * post_mu + 0.25 * ts_sample) * vamp_slot_mult * rec.recovery_multiplier
                eligible_scores[arm.arm_id] = max(0.0, eff_score)
            else:
                eff_score = 0.0

            evaluated.append(
                ArmPosteriorEvaluation(
                    arm_id=arm.arm_id,
                    page_key=arm.page_key,
                    phone=arm.phone,
                    language=arm.language,
                    views=int(arm.views),
                    hold_3s_pct=round(arm.hold_3s_pct, 2),
                    completion_proxy=round(arm.completion_proxy, 4),
                    bio_intent_score=bio_intent,
                    vampire_penalty=vampire_penalty,
                    t6h_surrogate_rpm_usd=surrogate_rpm,
                    observed_bio150_rpm_usd=obs_rpm,
                    posterior_mean_rpm_usd=round(post_mu, 2),
                    posterior_std_rpm_usd=round(post_std, 2),
                    ucb_95_rpm_usd=round(ucb_95, 2),
                    thompson_sample_rpm_usd=round(ts_sample, 2),
                    prob_beat_fleet_median=round(p_beat, 4),
                    recovery=asdict(rec),
                    effective_allocation_score=round(eff_score, 2),
                    recommended_slot_share_pct=0.0,
                    action=action,
                    attribution_lag_status=guard["status"],
                    signal_mode=guard["signal_mode"],
                )
            )

        # Boltzmann/softmax slot allocation over eligible arms (exploits proven Bio-150% winners, bounds exploration)
        if eligible_scores:
            temp = max(50.0, self.hp.allocation_temperature)
            max_s = max(eligible_scores.values())
            exps = {k: math.exp((v - max_s) / temp) for k, v in eligible_scores.items()}
            tot_exp = sum(exps.values()) or 1.0
            for item in evaluated:
                if item.arm_id in exps:
                    item.recommended_slot_share_pct = round(100.0 * exps[item.arm_id] / tot_exp, 2)

        evaluated.sort(key=lambda x: (x.effective_allocation_score, x.posterior_mean_rpm_usd), reverse=True)
        return {
            "fleet_median_posterior_rpm_usd": round(fleet_median, 2),
            "bio_channel_weight": BIO_CHANNEL_WEIGHT,
            "dm_channel_weight": DM_CHANNEL_WEIGHT,
            "attribution_lag_policy": {
                "attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
                "min_order_eval_age_hours": MIN_ORDER_EVAL_AGE_HOURS,
                "immature_signal_mode": IMMATURE_SIGNAL_MODE,
                "mature_order_eval_window": MATURE_ORDER_EVAL_WINDOW,
            },
            "blocked_retired_personas": blocked_retired,
            "arms": [asdict(e) for e in evaluated],
        }


def load_station_arm_telemetries(
    *,
    waterfall_path: Path = DEFAULT_WATERFALL_PATH,
    dashboard_path: Path = DEFAULT_DASHBOARD_PATH,
    snapshots_path: Path = DEFAULT_SNAPSHOTS_PATH,
) -> tuple[list[ArmTelemetry], dict[str, Any]]:
    """Build real ArmTelemetry rows from Station v2 local DuckDB waterfall + dashboard + snapshots."""
    wf = _load_json(waterfall_path, {})
    dp = _load_json(dashboard_path, {})

    waterfall_summary = wf.get("waterfall") or {}
    per_page = wf.get("per_page") or []
    morocco_clicks = int(waterfall_summary.get("morocco_dev_clicks", -1))
    us_epc = _safe_float(waterfall_summary.get("net_epc_us_click_usd"), 3.08)
    total_views = max(1.0, _safe_float(waterfall_summary.get("total_views"), 1_887_691.0))
    est_net_comm = _safe_float(waterfall_summary.get("est_net_comm_150_usd"), 2184.98)
    fleet_rpm = round((est_net_comm / total_views) * 1_000_000.0, 2)

    # Aggregate engagement / video count per page from dashboard_payload.json
    videos_by_page: dict[str, list[dict[str, Any]]] = {}
    for vid in dp.get("videos") or []:
        if isinstance(vid, dict):
            pk = str(vid.get("page_key") or "").strip().lower()
            if pk and pk not in RETIRED_PERSONAS_SET:
                videos_by_page.setdefault(pk, []).append(vid)

    # Estimate recent pull frequency and time since last view burst from snapshots.jsonl
    page_pull_counts: dict[str, int] = {}
    page_last_burst_hours: dict[str, float] = {}
    if snapshots_path.is_file():
        snaps: list[dict[str, Any]] = []
        with snapshots_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    snaps.append(json.loads(line))
                except Exception:
                    continue
        if len(snaps) >= 2:
            latest_ts = _safe_float(snaps[-1].get("ts"), 0.0)
            # Count distinct view-increase windows over last ~48 snapshots
            window = snaps[-min(len(snaps), 48) :]
            for idx in range(1, len(window)):
                prev_bp = window[idx - 1].get("by_page") or {}
                curr_bp = window[idx].get("by_page") or {}
                curr_ts = _safe_float(window[idx].get("ts"), latest_ts)
                for pk in ACTIVE_FB_PAGES:
                    dv = _safe_float(curr_bp.get(pk), 0.0) - _safe_float(prev_bp.get(pk), 0.0)
                    if dv > 0:
                        page_pull_counts[pk] = page_pull_counts.get(pk, 0) + 1
                        page_last_burst_hours[pk] = max(0.0, (latest_ts - curr_ts) / 3600.0)

    arms: list[ArmTelemetry] = []
    for row in per_page:
        if not isinstance(row, dict):
            continue
        pk = str(row.get("page_key") or "").strip().lower()
        if not pk or pk in RETIRED_PERSONAS_SET:
            continue
        views = _safe_float(row.get("views"), 0.0)
        visits = _safe_float(row.get("visits"), 0.0)
        hold_3s = _safe_float(row.get("hold_3s_pct"), 25.0)
        bio_ext = _safe_float(row.get("bio_ext_clicks"), 0.0)
        bio_us = _safe_float(row.get("bio_us_clicks"), 0.0)
        dm_ext = _safe_float(row.get("dm_ext_clicks"), 0.0)
        dm_us = _safe_float(row.get("dm_us_clicks"), 0.0)
        bio_ctr = _safe_float(row.get("bio_ctr_pct"), 0.0)
        us_share = _safe_float(row.get("us_bio_share_pct"), 0.0)
        phone = str(row.get("phone") or "phone1")
        lang = "en-US" if pk in EN_FB_PAGES else "es-US"

        vids = videos_by_page.get(pk, [])
        avg_eng = (
            sum(_safe_float(v.get("engagement_rate_pct"), 0.5) for v in vids) / len(vids)
            if vids
            else 0.5
        )
        # Completion proxy combines 3s hold & engagement density (bounded 0.15..0.85)
        comp_proxy = max(0.15, min(0.85, (hold_3s / 100.0) * 0.95 + (avg_eng / 100.0) * 8.0))

        # Scale raw snapshot ticks to discrete daily hook-pull load (0..3)
        raw_ticks = page_pull_counts.get(pk, 0)
        recent_pulls = min(3, raw_ticks // 12) if raw_ticks > 0 else 0
        hours_since = page_last_burst_hours.get(pk, 96.0)
        if recent_pulls == 0:
            hours_since = max(hours_since, 72.0)

        vampire_suspect = (pk == "carlos") or (views >= 100_000 and us_share < 60.0 and bio_ext > 0)

        arms.append(
            ArmTelemetry(
                arm_id=f"page::{pk}",
                page_key=pk,
                phone=phone,
                language=lang,
                views=views,
                hold_3s_pct=hold_3s,
                visits=visits,
                completion_proxy=round(comp_proxy, 4),
                bio_ext_clicks=bio_ext,
                bio_us_clicks=bio_us,
                dm_ext_clicks=dm_ext,
                dm_us_clicks=dm_us,
                bio_ctr_pct=bio_ctr,
                us_bio_share_pct=us_share,
                recent_pulls=recent_pulls,
                hours_since_last_pull=round(hours_since, 2),
                hook_3d_decay_pct=0.0,
                is_partner_50_50=bool(row.get("is_partner_50_50", False)),
                vampire_suspect=vampire_suspect,
            )
        )

    meta = {
        "morocco_dev_clicks": morocco_clicks,
        "morocco_dev_lock_ok": morocco_clicks == MOROCCO_DEV_CLICKS_LOCK,
        "us_epc_usd": us_epc,
        "fleet_baseline_rpm_usd": fleet_rpm,
        "waterfall_generated_at_utc": wf.get("generated_at_utc"),
        "active_pages_loaded": len(arms),
        "zero_maya_ok": all(a.page_key not in RETIRED_PERSONAS_SET for a in arms),
        "marisol_frozen_ok": any(a.page_key == "marisol" for a in arms),
    }
    return arms, meta


def run_cooldown_recovery_demo(hp: BanditHyperparams | None = None) -> dict[str, Any]:
    """Deterministic proof of Duolingo fatigue cooldown -> sleeping -> exponential recovery re-admission."""
    tracker = SleepingRecoveringArmTracker(hp or BanditHyperparams())
    tracker.register_arm("hook::sofia_dinner_gummies", page_key="sofia", recent_pulls=0, hours_since_last_pull=96.0)
    timeline: list[dict[str, Any]] = []

    st0 = tracker.evaluate_eligibility("hook::sofia_dinner_gummies")
    timeline.append({"step": "initial_fresh", **asdict(st0)})

    # 3 rapid pulls trigger creative fatigue -> COOLDOWN_SLEEPING
    for i in range(1, 4):
        st_pull = tracker.record_pull("hook::sofia_dinner_gummies")
        timeline.append({"step": f"after_pull_{i}", **asdict(st_pull)})

    # Advance time in 24h increments until exponential recovery re-admits arm
    for h in (24.0, 24.0, 24.0):
        tracker.advance_time_hours(h)
        st_t = tracker.evaluate_eligibility("hook::sofia_dinner_gummies")
        timeline.append({"step": f"after_rest_{int(st_t.hours_since_last_pull)}h", **asdict(st_t)})

    entered_cooldown = any(t["state"] == "COOLDOWN_SLEEPING" for t in timeline)
    recovered_readmitted = timeline[-1]["state"] == "RECOVERED_ELIGIBLE" and timeline[-1]["eligible"] is True
    return {
        "arm_id": "hook::sofia_dinner_gummies",
        "entered_cooldown_sleeping": entered_cooldown,
        "recovered_and_readmitted": recovered_readmitted,
        "timeline": timeline,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description="HQ-5 Spotify Impatient + Duolingo Sleeping/Recovering Bandit (Station v2)"
    )
    ap.add_argument("--waterfall", type=Path, default=DEFAULT_WATERFALL_PATH)
    ap.add_argument("--dashboard", type=Path, default=DEFAULT_DASHBOARD_PATH)
    ap.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS_PATH)
    ap.add_argument("--genome", type=Path, default=DEFAULT_GENOME_PATH)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--simulate-cooldown-demo", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    genome = _load_json(args.genome, {})
    hp = BanditHyperparams.from_genome(genome)
    arms, meta = load_station_arm_telemetries(
        waterfall_path=args.waterfall,
        dashboard_path=args.dashboard,
        snapshots_path=args.snapshots,
    )

    if not meta["morocco_dev_lock_ok"]:
        err = {
            "ok": False,
            "error": "ZERO_CLICK_ATTRIBUTION_LOCK_BREACH",
            "expected_morocco_dev_clicks": MOROCCO_DEV_CLICKS_LOCK,
            "observed_morocco_dev_clicks": meta["morocco_dev_clicks"],
        }
        print(json.dumps(err, indent=2))
        return 2

    engine = ImpatientSleepingBanditEngine(
        hp=hp,
        fleet_baseline_rpm_usd=meta["fleet_baseline_rpm_usd"],
        us_epc_usd=meta["us_epc_usd"],
        seed=args.seed,
    )
    ranking = engine.score_arms(arms)

    payload: dict[str, Any] = {
        "schema_version": "hq5_impatient_sleeping_bandit.v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "ok": True,
        "meta": meta,
        "hyperparams": asdict(hp),
        "ranking": ranking,
    }
    if args.simulate_cooldown_demo:
        payload["cooldown_recovery_demo"] = run_cooldown_recovery_demo(hp)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(
            f"IMPATIENT+SLEEPING BANDIT OK | pages={meta['active_pages_loaded']} "
            f"| MA_clicks={meta['morocco_dev_clicks']} | fleet_rpm=${meta['fleet_baseline_rpm_usd']}"
        )
        for a in ranking["arms"][:5]:
            print(
                f"  {a['page_key']:8s} post_rpm=${a['posterior_mean_rpm_usd']:8.2f} "
                f"share={a['recommended_slot_share_pct']:5.1f}% state={a['recovery']['state']:18s} "
                f"action={a['action']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
