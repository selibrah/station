#!/usr/bin/env python3
"""
karpathy_autoresearch_ratchet.py — Andrej Karpathy Monotonic KEEP/REVERT Ratchet + Lauren Tan decisions.tsv (HQ-5).

Zero LLM tokens. Zero external HTTP calls (morocco_dev_clicks == 280). Zero clipboard writes.
Evaluates candidate mutations to `data/hook_dna_genome.json` against:
  1. Immutable Station v2 & `company_os_gate` invariants (Zero-Maya, Marisol Freeze,
     morocco_dev_clicks == 280, Sofia zero `#higgsfield`, Bio-150% no DM-bait, zero FDA claims,
     Andromeda max cosine <= 0.82, duration floor >= 14.5s, Bio 97.4% vs DM 2.56% objective)
  2. Immutable metric evaluation via `netflix_offline_replay.py` (SNIPS + Doubly-Robust Bio-150% RPM)
     OR supplied mature live T+72h-7d Bio-150% RPM measurement (T+24h..T+48h is strictly
     US_CLICK_SURROGATE_ONLY due to 48h Amazon Orders attribution lag; Orders/RPM starts at T+72h).

Binary ratchet law:
  - Strictly superior (`candidate_rpm > champion_rpm * (1 + min_lift_pct/100)`) AND all invariants PASS
    -> KEEP: atomically write mutated genome (version += 1, lineage_parent_sha256 recorded)
  - Flat, worse, low ESS, or ANY invariant violation
    -> REVERT: guarantee exact bit-for-bit restoration of pre-mutation champion genome bytes
  - Every evaluation appends a permanent audit row to `decisions.tsv` (Lauren Tan's journal).

Usage:
  python3 scripts/hq5/karpathy_autoresearch_ratchet.py --propose-challenger --dry-run --json
  python3 scripts/hq5/karpathy_autoresearch_ratchet.py --candidate-genome cand.json --decisions-tsv scratch/lauren_tan_upgrade/wave3_ratchet_decisions.tsv --json
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq2.stripe_ralph_factory import load_yaml_file
from scripts.hq5 import ACTIVE_FB_PAGES, MOROCCO_DEV_CLICKS_LOCK, REPO_ROOT, RETIRED_PERSONAS
from scripts.hq5.impatient_sleeping_bandit import BIO_CHANNEL_WEIGHT, DM_CHANNEL_WEIGHT, FROZEN_AB_PERSONAS
from scripts.hq5.netflix_offline_replay import (
    DEFAULT_DASHBOARD_PATH,
    DEFAULT_SNAPSHOTS_PATH,
    DEFAULT_WATERFALL_PATH,
    run_offline_replay_backtest,
)

DEFAULT_GENOME_PATH = REPO_ROOT / "data" / "hook_dna_genome.json"
DEFAULT_DECISIONS_TSV = REPO_ROOT / "scratch" / "lauren_tan_upgrade" / "wave3_ratchet_decisions.tsv"
DEFAULT_QA_LESSONS_YAML = REPO_ROOT / "hq" / "knowledge_base" / "qa_failure_lessons.yaml"

ATTRIBUTION_LAG_HOURS = 48.0
MIN_ORDER_EVAL_AGE_HOURS = 72.0
IMMATURE_SIGNAL_MODE = "US_CLICK_SURROGATE_ONLY"
SURROGATE_METRIC_KINDS: frozenset[str] = frozenset({"us_click_surrogate", "us_click_surrogate_only", "linktwin_us_clicks"})

RETIRED_SET: frozenset[str] = frozenset(p.lower() for p in RETIRED_PERSONAS)
ACTIVE_SET: frozenset[str] = frozenset(ACTIVE_FB_PAGES)

_FALLBACK_DM_BAIT_PHRASES: tuple[str, ...] = (
    "comenta precio",
    "comment link",
    "comenta link",
    "dm me for link",
    "comenta info",
)
_FALLBACK_FDA_CLAIM_TERMS: tuple[str, ...] = (
    "cures diabetes",
    "cure diabetes",
    "lowers blood sugar",
    "lower blood sugar",
    "burns belly fat",
    "burn belly fat",
    "guaranteed weight loss",
    "replaces metformin",
    "replace metformin",
    "cura la diabetes",
    "baja el azucar en sangre",
    "quema grasa abdominal",
)
BLOCKED_URL_RE = re.compile(r"(?:linktw\.in|linktwin\.co|amazon\.com|amzn\.to)", re.I)


def _norm_ascii_lower(text: str) -> str:
    norm = unicodedata.normalize("NFKD", str(text or ""))
    stripped = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _load_compliance_blocklists(qa_yaml: Path = DEFAULT_QA_LESSONS_YAML) -> tuple[tuple[str, ...], tuple[str, ...]]:
    dm_set = {_norm_ascii_lower(p) for p in _FALLBACK_DM_BAIT_PHRASES}
    fda_set = {_norm_ascii_lower(t) for t in _FALLBACK_FDA_CLAIM_TERMS}
    if qa_yaml.is_file():
        try:
            doc = load_yaml_file(qa_yaml)
            for lesson in doc.get("lessons") or []:
                if not isinstance(lesson, dict):
                    continue
                for p in lesson.get("banned_phrases") or []:
                    dm_set.add(_norm_ascii_lower(str(p)))
                for t in lesson.get("banned_claim_terms") or []:
                    fda_set.add(_norm_ascii_lower(str(t)))
        except Exception:
            pass
    return tuple(sorted(dm_set)), tuple(sorted(fda_set))

DECISIONS_TSV_HEADER = (
    "timestamp_utc\trun_id\tmutation_id\tdecision\tchampion_rpm_usd\tcandidate_rpm_usd\t"
    "delta_pct\tess\tinvariants_ok\tgenome_sha256\treason\n"
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_bytes_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, path)


def _try_float(val: Any, default: float | None = None) -> float | None:
    try:
        if val is None or isinstance(val, bool):
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def validate_genome_invariants(
    candidate: dict[str, Any],
    champion: dict[str, Any],
    *,
    waterfall_path: Path = DEFAULT_WATERFALL_PATH,
    qa_lessons_yaml: Path = DEFAULT_QA_LESSONS_YAML,
) -> tuple[bool, list[str]]:
    """Fail-closed validation of ALL Station v2 Hard Locks and company_os_gate invariants."""
    violations: list[str] = []

    if not isinstance(candidate, dict):
        return False, ["GENOME_NOT_JSON_OBJECT"]

    # 1. Zero-Click Attribution Lock verified against live local duckdb_waterfall_report.json
    if waterfall_path.is_file():
        wf = json.loads(waterfall_path.read_text(encoding="utf-8", errors="replace"))
        ma_clicks = _try_float((wf.get("waterfall") or {}).get("morocco_dev_clicks"), -1.0)
        if ma_clicks is None or int(ma_clicks) != MOROCCO_DEV_CLICKS_LOCK:
            violations.append(f"ZERO_CLICK_LOCK_BREACH:observed={ma_clicks}!=280")

    hard_locks = candidate.get("hard_locks") or {}
    if not isinstance(hard_locks, dict):
        return False, ["MALFORMED_HARD_LOCKS_BLOCK"]

    ma_lock = _try_float(hard_locks.get("morocco_dev_clicks_exact"))
    if ma_lock is None or int(ma_lock) != MOROCCO_DEV_CLICKS_LOCK:
        violations.append("GENOME_MOROCCO_LOCK_MISMATCH")

    # Guard hard_locks.retired_personas and hard_locks.frozen_personas against lock-list tampering
    retired_lock_list = {str(x).strip().lower() for x in (hard_locks.get("retired_personas") or [])}
    if not RETIRED_SET.issubset(retired_lock_list):
        violations.append("HARD_LOCK_RETIRED_MAYA_REMOVED")
    frozen_lock_list = {str(x).strip().lower() for x in (hard_locks.get("frozen_personas") or [])}
    if not FROZEN_AB_PERSONAS.issubset(frozen_lock_list):
        violations.append("HARD_LOCK_FROZEN_MARISOL_REMOVED")

    # 2. Bio-150% vs DM-50% objective weight lock
    obj = candidate.get("objective") or {}
    bio_w = _try_float(obj.get("bio_weight")) if isinstance(obj, dict) else None
    dm_w = _try_float(obj.get("dm_weight")) if isinstance(obj, dict) else None
    if bio_w is None or abs(bio_w - BIO_CHANNEL_WEIGHT) > 0.01:
        violations.append("BIO_WEIGHT_DRIFT_FROM_0.974")
    if dm_w is None or abs(dm_w - DM_CHANNEL_WEIGHT) > 0.01:
        violations.append("DM_WEIGHT_DRIFT_FROM_0.0256")

    # 3. Andromeda & Duration & Jar floors cannot be weakened
    andromeda_max = _try_float(hard_locks.get("andromeda_max_cosine"))
    if andromeda_max is None or andromeda_max > 0.82 or andromeda_max <= 0.0:
        violations.append("ANDROMEDA_THRESHOLD_WEAKENED_ABOVE_0.82")
    min_dur = _try_float(hard_locks.get("min_duration_sec"))
    if min_dur is None or min_dur < 14.5:
        violations.append("DURATION_FLOOR_WEAKENED_BELOW_14.5S")
    min_jar = _try_float(hard_locks.get("min_jar_visible_sec"))
    if min_jar is None or min_jar < 10.0:
        violations.append("JAR_FLOOR_WEAKENED_BELOW_10.0S")
    cap_max = _try_float(hard_locks.get("caption_above_fold_max_chars"))
    if cap_max is None or cap_max > 110 or cap_max <= 0:
        violations.append("CAPTION_ABOVE_FOLD_EXCEEDED_110")

    # 4. NO-Maya Lock
    alleles = candidate.get("active_alleles") or {}
    p_weights = alleles.get("persona_weights") if isinstance(alleles, dict) else None
    if not isinstance(p_weights, dict) or not p_weights:
        violations.append("MISSING_PERSONA_WEIGHTS")
    else:
        parsed_weights: dict[str, float] = {}
        for pk, w in p_weights.items():
            low = str(pk).strip().lower()
            if low in RETIRED_SET:
                violations.append(f"NO_MAYA_VIOLATION:persona_weights_contains_{low}")
            if low not in ACTIVE_SET:
                violations.append(f"UNKNOWN_PERSONA_IN_GENOME:{low}")
            fw = _try_float(w)
            if fw is None:
                violations.append(f"MALFORMED_PERSONA_WEIGHT:{low}")
            elif fw < 0.0:
                violations.append(f"NEGATIVE_PERSONA_WEIGHT:{low}")
            else:
                parsed_weights[low] = fw
        w_sum = sum(parsed_weights.values())
        if not (0.95 <= w_sum <= 1.05):
            violations.append(f"PERSONA_WEIGHTS_NOT_NORMALIZED:{w_sum:.4f}")

        # 5. Marisol Freeze Lock (candidate MUST NOT alter Marisol's locked weight!)
        champ_pw = (champion.get("active_alleles") or {}).get("persona_weights") or {}
        for frozen_p in FROZEN_AB_PERSONAS:
            if frozen_p in champ_pw:
                cand_val = parsed_weights.get(frozen_p, -1.0)
                champ_val = float(champ_pw.get(frozen_p, -1.0))
                if abs(cand_val - champ_val) > 1e-6:
                    violations.append(
                        f"MARISOL_FREEZE_VIOLATION:weight_changed_{champ_val}_to_{cand_val}"
                    )

    # 6. Sofia forbidden hashtag & Bio-150% CTA hygiene & Zero-Click URL ban (KB-synced, accent-insensitive)
    sofia_forb = [str(x).lower() for x in (hard_locks.get("sofia_forbidden_hashtags") or [])]
    if "#higgsfield" not in sofia_forb:
        violations.append("SOFIA_HIGGSFIELD_LOCK_REMOVED")

    dm_phrases, fda_terms = _load_compliance_blocklists(qa_lessons_yaml)
    ctas = alleles.get("bio_cta_phrasings") if isinstance(alleles, dict) else None
    if isinstance(ctas, dict):
        for lang, phrases in ctas.items():
            for phrase in phrases or []:
                s = str(phrase)
                norm = _norm_ascii_lower(s)
                if len(s) > 110:
                    violations.append(f"CTA_TOO_LONG:{lang}:{len(s)}")
                if any(dm in norm for dm in dm_phrases):
                    violations.append(f"BIO150_DM_BAIT_IN_CTA:{lang}")
                if any(term in norm for term in fda_terms):
                    violations.append(f"FDA_MEDICAL_CLAIM_IN_CTA:{lang}")
                if BLOCKED_URL_RE.search(s):
                    violations.append(f"ZERO_CLICK_URL_IN_CTA:{lang}")
                if "#higgsfield" in norm:
                    violations.append(f"HIGGSFIELD_TAG_IN_CTA:{lang}")

    return len(violations) == 0, violations


def propose_single_variable_challenger(
    champion: dict[str, Any],
    *,
    direction: str = "scale_bio150_winners",
) -> tuple[str, dict[str, Any]]:
    """Construct a clean single-variable challenger mutation preserving Marisol freeze & NO-Maya."""
    cand = copy.deepcopy(champion)
    pw = dict((cand.get("active_alleles") or {}).get("persona_weights") or {})

    if direction == "scale_bio150_winners":
        # Shift weight from Vampire Carlos toward proven Sofia Bio-150% while freezing Marisol!
        mutation_id = "mut_shift_vampire_carlos_to_sofia_bio150"
        pw["sofia"] = 0.72
        pw["carlos"] = 0.04
        pw["elena"] = 0.05
        pw["hector"] = 0.04
        pw["lupita"] = 0.03
        pw["denise"] = 0.03
        pw["grace"] = 0.03
        pw["ray"] = 0.02
        # Marisol strictly untouched!
        pw["marisol"] = float((champion.get("active_alleles") or {}).get("persona_weights", {}).get("marisol", 0.04))
    elif direction == "regression_vampire_carlos":
        # Deliberate bad mutation that overweights Carlos Vampire 3.14% ATC -> MUST REVERT!
        mutation_id = "mut_bad_overweight_vampire_carlos"
        pw["sofia"] = 0.20
        pw["carlos"] = 0.52
        pw["elena"] = 0.06
        pw["hector"] = 0.05
        pw["lupita"] = 0.04
        pw["denise"] = 0.03
        pw["grace"] = 0.03
        pw["ray"] = 0.03
        pw["marisol"] = float((champion.get("active_alleles") or {}).get("persona_weights", {}).get("marisol", 0.04))
    else:
        raise ValueError(f"Unknown challenger direction: {direction}")

    cand["active_alleles"]["persona_weights"] = pw
    return mutation_id, cand


def _append_decision_tsv(
    tsv_path: Path,
    *,
    run_id: str,
    mutation_id: str,
    decision: str,
    champion_rpm: float,
    candidate_rpm: float,
    delta_pct: float,
    ess: float,
    invariants_ok: bool,
    genome_sha256: str,
    reason: str,
) -> None:
    tsv_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not tsv_path.is_file() or tsv_path.stat().st_size == 0
    ts = dt.datetime.now(dt.timezone.utc).isoformat()
    safe_reason = reason.replace("\t", " ").replace("\n", " ").strip()
    row = (
        f"{ts}\t{run_id}\t{mutation_id}\t{decision}\t{champion_rpm:.2f}\t{candidate_rpm:.2f}\t"
        f"{delta_pct:+.2f}\t{ess:.2f}\t{str(invariants_ok).lower()}\t{genome_sha256[:16]}\t{safe_reason}\n"
    )
    with tsv_path.open("a", encoding="utf-8") as fh:
        if write_header:
            fh.write(DECISIONS_TSV_HEADER)
        fh.write(row)


def run_ratchet_step(
    *,
    genome_path: Path,
    candidate_genome: dict[str, Any],
    mutation_id: str,
    decisions_tsv: Path = DEFAULT_DECISIONS_TSV,
    waterfall_path: Path = DEFAULT_WATERFALL_PATH,
    dashboard_path: Path = DEFAULT_DASHBOARD_PATH,
    snapshots_path: Path = DEFAULT_SNAPSHOTS_PATH,
    min_lift_pct: float = 1.0,
    min_ess: float = 20.0,
    live_metric_override: dict[str, Any] | None = None,
    cohort_age_hours: float | None = None,
    dry_run: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    """Execute one atomic Karpathy KEEP / REVERT ratchet cycle with 48h/72h attribution lag lock."""
    original_bytes = genome_path.read_bytes()
    original_sha = _sha256_bytes(original_bytes)
    champion = json.loads(original_bytes.decode("utf-8"))
    run_id = f"ratchet_{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{original_sha[:6]}"
    eff_age = _try_float(cohort_age_hours)
    if eff_age is None and isinstance(live_metric_override, dict):
        eff_age = _try_float(live_metric_override.get("cohort_age_hours"))
    metric_kind = str((live_metric_override or {}).get("metric_kind") or "bio150_orders_rpm").strip().lower()
    is_surrogate_only = metric_kind in SURROGATE_METRIC_KINDS

    # Step 1: Hard Invariant & company_os_gate safety check (Fail-Closed! Always enforced regardless of cohort age)
    inv_ok, violations = validate_genome_invariants(
        candidate_genome,
        champion,
        waterfall_path=waterfall_path,
    )
    if not inv_ok:
        # Guarantee untouched champion file
        if not dry_run and genome_path.read_bytes() != original_bytes:
            _write_bytes_atomic(genome_path, original_bytes)
        reason = f"INVARIANT_VIOLATION:{';'.join(violations)}"
        _append_decision_tsv(
            decisions_tsv,
            run_id=run_id,
            mutation_id=mutation_id,
            decision="REVERT",
            champion_rpm=0.0,
            candidate_rpm=0.0,
            delta_pct=0.0,
            ess=0.0,
            invariants_ok=False,
            genome_sha256=original_sha,
            reason=reason,
        )
        return {
            "ok": True,
            "run_id": run_id,
            "mutation_id": mutation_id,
            "status": "REVERT",
            "decision": "REVERT",
            "invariants_ok": False,
            "violations": violations,
            "champion_rpm_usd": 0.0,
            "candidate_rpm_usd": 0.0,
            "delta_pct": 0.0,
            "ess": 0.0,
            "cohort_age_hours": eff_age,
            "attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
            "min_order_eval_age_hours": MIN_ORDER_EVAL_AGE_HOURS,
            "reverted_byte_identical": genome_path.read_bytes() == original_bytes,
            "genome_sha256": original_sha,
            "decisions_tsv": str(decisions_tsv),
            "reason": reason,
        }

    # Step 1.5: Fail-Closed 48h/72h Amazon Orders Attribution Lag Guard
    # T+24h..T+48h is strictly US_CLICK_SURROGATE_ONLY; Orders/Bio-150% RPM starts at T+72h.
    if eff_age is not None and eff_age < MIN_ORDER_EVAL_AGE_HOURS and not is_surrogate_only:
        reason = (
            f"HOLD_PENDING_48H_LAG(cohort_age={eff_age:.1f}h<{MIN_ORDER_EVAL_AGE_HOURS:.0f}h;"
            f"orders_lag={ATTRIBUTION_LAG_HOURS:.0f}h;route_to={IMMATURE_SIGNAL_MODE})"
        )
        _append_decision_tsv(
            decisions_tsv,
            run_id=run_id,
            mutation_id=mutation_id,
            decision="HOLD_PENDING_48H_LAG",
            champion_rpm=0.0,
            candidate_rpm=0.0,
            delta_pct=0.0,
            ess=float((live_metric_override or {}).get("ess", 0.0)),
            invariants_ok=True,
            genome_sha256=original_sha,
            reason=reason,
        )
        return {
            "ok": True,
            "run_id": run_id,
            "mutation_id": mutation_id,
            "status": "HOLD_PENDING_48H_LAG",
            "decision": "HOLD_PENDING_48H_LAG",
            "dry_run": dry_run,
            "eval_source": "hold_pending_48h_lag",
            "signal_mode": IMMATURE_SIGNAL_MODE,
            "cohort_age_hours": eff_age,
            "attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
            "min_order_eval_age_hours": MIN_ORDER_EVAL_AGE_HOURS,
            "invariants_ok": True,
            "violations": [],
            "champion_rpm_usd": 0.0,
            "candidate_rpm_usd": 0.0,
            "delta_pct": 0.0,
            "ess": float((live_metric_override or {}).get("ess", 0.0)),
            "previous_genome_sha256": original_sha,
            "final_genome_sha256": original_sha,
            "genome_sha256": original_sha,
            "reverted_byte_identical": False,
            "decisions_tsv": str(decisions_tsv),
            "reason": reason,
        }

    # Step 2: Immutable Metric Evaluation (mature live T+72h-7d override, US-click surrogate, OR Netflix Offline Replay)
    if live_metric_override is not None:
        champ_rpm = float(live_metric_override["champion_rpm_usd"])
        cand_rpm = float(live_metric_override["candidate_rpm_usd"])
        ess = float(live_metric_override.get("ess", 100.0))
        eval_source = "live_us_click_surrogate_only" if is_surrogate_only else "live_t72h_7d_bio_rpm"
        signal_mode = IMMATURE_SIGNAL_MODE if is_surrogate_only else "MATURE_BIO150_ORDERS_RPM"
    else:
        champ_replay = run_offline_replay_backtest(
            waterfall_path=waterfall_path,
            dashboard_path=dashboard_path,
            snapshots_path=snapshots_path,
            genome=champion,
            seed=seed,
            n_boot=250,
        )
        cand_replay = run_offline_replay_backtest(
            waterfall_path=waterfall_path,
            dashboard_path=dashboard_path,
            snapshots_path=snapshots_path,
            genome=candidate_genome,
            seed=seed,
            n_boot=250,
        )
        ch_ev = champ_replay["offline_replay_evaluations"]["hook_dna_genome_policy"]
        ca_ev = cand_replay["offline_replay_evaluations"]["hook_dna_genome_policy"]
        # Use conservative blend of SNIPS + Doubly-Robust Bio-150% RPM
        champ_rpm = round(0.5 * ch_ev["snips_rpm_usd"] + 0.5 * ch_ev["doubly_robust_rpm_usd"], 2)
        cand_rpm = round(0.5 * ca_ev["snips_rpm_usd"] + 0.5 * ca_ev["doubly_robust_rpm_usd"], 2)
        ess = float(ca_ev["effective_sample_size"])
        eval_source = "netflix_offline_replay_snips_dr"
        signal_mode = "MATURE_OFFLINE_REPLAY_SNIPS_DR"

    denom = max(1.0, abs(champ_rpm))
    delta_pct = round(100.0 * (cand_rpm - champ_rpm) / denom, 2)

    # Step 3: Strict Monotonic Binary Decision (KEEP vs REVERT)
    strictly_better = (
        (cand_rpm > 0.0)
        and (delta_pct >= min_lift_pct)
        and (cand_rpm > champ_rpm)
        and (ess >= min_ess)
    )

    if strictly_better:
        decision = "KEEP"
        new_genome = copy.deepcopy(candidate_genome)
        new_genome["genome_version"] = int(champion.get("genome_version", 1)) + 1
        new_genome["updated_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
        new_genome["lineage_parent_sha256"] = original_sha
        new_bytes = (json.dumps(new_genome, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        final_sha = _sha256_bytes(new_bytes)
        if not dry_run:
            _write_bytes_atomic(genome_path, new_bytes)
        reason = f"STRICT_LIFT_ACCEPTED({delta_pct:+.2f}%>={min_lift_pct:.2f}%,ess={ess:.1f},src={eval_source})"
    else:
        decision = "REVERT"
        final_sha = original_sha
        if not dry_run:
            # Explicit bit-for-bit restoration guarantee
            _write_bytes_atomic(genome_path, original_bytes)
        if ess < min_ess:
            reason = f"INSUFFICIENT_ESS({ess:.1f}<{min_ess:.1f})"
        else:
            reason = f"NO_STRICT_LIFT_REVERTED({delta_pct:+.2f}%<{min_lift_pct:.2f}%,src={eval_source})"

    _append_decision_tsv(
        decisions_tsv,
        run_id=run_id,
        mutation_id=mutation_id,
        decision=decision,
        champion_rpm=champ_rpm,
        candidate_rpm=cand_rpm,
        delta_pct=delta_pct,
        ess=ess,
        invariants_ok=True,
        genome_sha256=final_sha,
        reason=reason,
    )

    return {
        "ok": True,
        "run_id": run_id,
        "mutation_id": mutation_id,
        "status": decision,
        "decision": decision,
        "dry_run": dry_run,
        "eval_source": eval_source,
        "signal_mode": signal_mode,
        "cohort_age_hours": eff_age,
        "attribution_lag_hours": ATTRIBUTION_LAG_HOURS,
        "min_order_eval_age_hours": MIN_ORDER_EVAL_AGE_HOURS,
        "invariants_ok": True,
        "violations": [],
        "champion_rpm_usd": champ_rpm,
        "candidate_rpm_usd": cand_rpm,
        "delta_pct": delta_pct,
        "min_lift_pct": min_lift_pct,
        "ess": ess,
        "previous_genome_sha256": original_sha,
        "final_genome_sha256": final_sha,
        "reverted_byte_identical": (genome_path.read_bytes() == original_bytes) if decision == "REVERT" else False,
        "decisions_tsv": str(decisions_tsv),
        "reason": reason,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description="HQ-5 Karpathy autoresearch Weekly KEEP/REVERT Ratchet + decisions.tsv Journal"
    )
    ap.add_argument("--genome", type=Path, default=DEFAULT_GENOME_PATH)
    ap.add_argument("--candidate-genome", type=Path, default=None)
    ap.add_argument(
        "--propose-challenger",
        choices=["scale_bio150_winners", "regression_vampire_carlos"],
        default=None,
    )
    ap.add_argument("--mutation-id", default=None)
    ap.add_argument("--decisions-tsv", type=Path, default=DEFAULT_DECISIONS_TSV)
    ap.add_argument("--waterfall", type=Path, default=DEFAULT_WATERFALL_PATH)
    ap.add_argument("--dashboard", type=Path, default=DEFAULT_DASHBOARD_PATH)
    ap.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS_PATH)
    ap.add_argument("--min-lift-pct", type=float, default=1.0)
    ap.add_argument("--cohort-age-hours", type=float, default=None, help="Cohort age in hours (<72h holds order-RPM eval)")
    ap.add_argument("--dry-run", action="store_true", help="Evaluate & log decision without modifying genome file")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    champion = json.loads(args.genome.read_text(encoding="utf-8"))
    if args.candidate_genome:
        cand = json.loads(args.candidate_genome.read_text(encoding="utf-8"))
        mut_id = args.mutation_id or args.candidate_genome.stem
    else:
        direction = args.propose_challenger or "scale_bio150_winners"
        mut_id, cand = propose_single_variable_challenger(champion, direction=direction)
        if args.mutation_id:
            mut_id = args.mutation_id

    result = run_ratchet_step(
        genome_path=args.genome,
        candidate_genome=cand,
        mutation_id=mut_id,
        decisions_tsv=args.decisions_tsv,
        waterfall_path=args.waterfall,
        dashboard_path=args.dashboard,
        snapshots_path=args.snapshots,
        min_lift_pct=args.min_lift_pct,
        cohort_age_hours=args.cohort_age_hours,
        dry_run=args.dry_run,
    )

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            f"KARPATHY RATCHET {result['decision']} | mut={result['mutation_id']} "
            f"| champ=${result['champion_rpm_usd']} -> cand=${result['candidate_rpm_usd']} "
            f"({result['delta_pct']:+.2f}%) | invariants={result['invariants_ok']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
