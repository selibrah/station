#!/usr/bin/env python3
"""
Phase 3 — Closed-Loop Self-Improving QA Machine (`Station Node Control`).

Closes the feedback loop from Human QA actions back into the autonomous fleet:
  1. DM Edit Diff Logger (`record_dm_edit_diff`): diffs human-edited DMs vs AI drafts and logs
     structured reason codes (`DM_NON_US_MISS`, `DM_MEDICAL_DRIFT`, `DM_TONE_FIXED`).
  2. Per-Page Gene Weight Modifiers (`compute_qa_gene_modifiers`): wires per-page
     `block9_gene_overrides.json` + creative QA rejects/winners from `data/qa_feedback.jsonl`
     directly into Block 9 `compute_gene_selection_weights` (`0x` blacklisted, `0.5x` on >=2 rejects,
     `1.25x` on `HOOK_WINNER`).
  3. Deterministic Lint Graduation & `evals/gold.jsonl` Promotion (`promote_verified_feedback_to_rules_and_evals`):
     graduating ONLY repeated verified misses (`>= 2` occurrences) into `data/dynamic_lint_rules.json`
     and frozen regression test cases (never mutating raw LLM prompts on a single noisy edit).
  4. Per-Page Min-N Statistical Drift Watchdog (`evaluate_per_page_drift`): auto-escalates drifting
     pages back to strict `require_pre_publish_qa = True` (`100% Gate`) and emits a P1 alert.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import block15_account_qa
import pages_registry
import qa_alerts

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parents[1] if (APP_DIR.parents[1] / "evals").is_dir() else APP_DIR
DATA_DIR = APP_DIR / "data"
DYNAMIC_LINT_FILE = DATA_DIR / "dynamic_lint_rules.json"
DRIFT_STATE_FILE = DATA_DIR / "qa_drift_state.json"
GOLD_EVAL_FILE = (REPO_ROOT / "evals" / "gold.jsonl") if (REPO_ROOT / "evals").is_dir() else (DATA_DIR / "qa_gold_evals.jsonl")
GENE_OVERRIDES_FILE = DATA_DIR / "block9_gene_overrides.json"

_LOOP_LOCK = threading.Lock()

_MEDICAL_TOKENS_RE = re.compile(
    r"\b(cura|curar|trata|tratar|diagnostica|diabetes|insulina|hipertensi[oó]n|presi[oó]n alta|colesterol|embaraz|medicina|medicamento|metformina|bajar el az[uú]car)\b",
    re.IGNORECASE,
)
_LINK_RE = re.compile(r"https?://|linktw\.in|linktwin\.co|amazon\.com", re.IGNORECASE)
_NON_US_CLOSURE_RE = re.compile(
    r"(solo (?:en|a) (?:amazon )?ee\.?\s*uu\.?|no hacemos env[ií]os|fuera de ee\.?\s*uu\.?|familiar en ee\.?\s*uu\.?)",
    re.IGNORECASE,
)

CREATIVE_REJECT_CODES = frozenset({"REEL_BAD_BOTTLE", "REEL_FACE_DRIFT", "REEL_HOOK_OFFBRAND", "REEL_AUDIO_LUFS"})
PROMOTABLE_MISS_CODES = frozenset({
    "DM_MEDICAL_DRIFT",
    "DM_NON_US_MISS",
    "DM_DUPLICATE_RISK",
    "REEL_BAD_BOTTLE",
    "REEL_FACE_DRIFT",
    "REEL_HOOK_OFFBRAND",
    "REEL_AUDIO_LUFS",
})


def _now_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if ts is None else ts))


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# 1. Human DM Edit Diff Logger
# ---------------------------------------------------------------------------

def record_dm_edit_diff(
    *,
    page_key: str,
    buyer_name: str,
    ai_draft: str,
    final_sent: str,
    inbound_text: str = "",
    actor: str = "qa_operator",
    feedback_file: Path | None = None,
) -> dict[str, Any] | None:
    """Compare human-edited DM against AI draft; log structured QA feedback when meaningfully changed."""
    before = re.sub(r"\s+", " ", str(ai_draft or "")).strip()
    after = re.sub(r"\s+", " ", str(final_sent or "")).strip()
    if not before or not after or before == after:
        return None
    sim = difflib.SequenceMatcher(None, before.lower(), after.lower()).ratio()
    diff_ratio = round(1.0 - sim, 3)
    if diff_ratio < 0.08:
        return None

    # Classify exact edit reason deterministically
    had_link = bool(_LINK_RE.search(before))
    has_link = bool(_LINK_RE.search(after))
    had_med = bool(_MEDICAL_TOKENS_RE.search(before))
    has_med = bool(_MEDICAL_TOKENS_RE.search(after))

    if had_link and not has_link and _NON_US_CLOSURE_RE.search(after):
        reason_code = "DM_NON_US_MISS"
        note = f"Human removed US link and sent non-US closure for {buyer_name}"
    elif had_med and not has_med:
        reason_code = "DM_MEDICAL_DRIFT"
        removed_terms = sorted({m.group(0).lower() for m in _MEDICAL_TOKENS_RE.finditer(before)})
        note = f"Human stripped medical wording ({', '.join(removed_terms[:4])}) from AI draft"
    else:
        reason_code = "DM_TONE_FIXED"
        note = f"Human edited AI DM draft ({int(diff_ratio * 100)}% delta) for {buyer_name}"

    return block15_account_qa.append_qa_feedback(
        page_key=page_key,
        action="dm_edit_diff",
        reason_code=reason_code,
        target_type="dm_draft",
        target_id=buyer_name[:60],
        note=note,
        actor=actor,
        extra={
            "buyer_name": buyer_name[:80],
            "inbound_text": str(inbound_text or "")[:200],
            "ai_draft": before[:300],
            "final_sent": after[:300],
            "diff_ratio": diff_ratio,
        },
        feedback_file=feedback_file,
    )


# ---------------------------------------------------------------------------
# 2. Per-Page Gene Weight Feedback Modifiers
# ---------------------------------------------------------------------------

def compute_qa_gene_modifiers(
    page_key: str = "",
    *,
    feedback_file: Path | None = None,
    overrides_file: Path | None = None,
) -> dict[str, Any]:
    """Return per-gene weight multipliers (`0.0` blacklisted, `0.5` decayed, `1.25` winner boost)."""
    pk = str(page_key or "").strip().lower()
    ov_path = Path(overrides_file) if overrides_file is not None else GENE_OVERRIDES_FILE
    overrides = _read_json(ov_path, {})
    if not isinstance(overrides, dict):
        overrides = {}

    multipliers: dict[str, float] = {}
    statuses: dict[str, str] = {}

    # 1) Apply explicit global and per-page overrides (`hook::...` and `<page_key>::hook::...`)
    for raw_k, raw_st in overrides.items():
        st = str(raw_st or "").strip().upper()
        k_str = str(raw_k or "").strip()
        if not k_str:
            continue
        target_gid = ""
        if k_str.startswith("hook::"):
            target_gid = k_str
        elif pk and k_str.lower().startswith(f"{pk}::hook::"):
            target_gid = k_str.split("::", 1)[1]
        if not target_gid:
            continue
        if st == "BLACKLISTED":
            multipliers[target_gid] = 0.0
            statuses[target_gid] = "BLACKLISTED"
        elif st == "WINNING":
            multipliers[target_gid] = max(multipliers.get(target_gid, 1.0), 1.35)
            statuses[target_gid] = "WINNING"

    # 2) Fold structured creative QA feedback from `data/qa_feedback.jsonl`
    fb_rows = block15_account_qa.load_qa_feedback(page_key=pk or "all", limit=400, feedback_file=feedback_file)
    reject_counts: dict[str, int] = {}
    winner_counts: dict[str, int] = {}
    for row in fb_rows:
        code = str(row.get("reason_code") or "").upper()
        extra = row.get("extra") if isinstance(row.get("extra"), dict) else {}
        gid = str(extra.get("hook_gene") or "").strip()
        if not gid:
            tid = str(row.get("target_id") or "")
            if tid.startswith("hook::"):
                gid = tid
        if not gid:
            continue
        if code in CREATIVE_REJECT_CODES:
            reject_counts[gid] = reject_counts.get(gid, 0) + 1
        elif code == "HOOK_WINNER":
            winner_counts[gid] = winner_counts.get(gid, 0) + 1

    for gid, cnt in reject_counts.items():
        if statuses.get(gid) == "BLACKLISTED":
            continue
        if cnt >= 2:
            multipliers[gid] = min(multipliers.get(gid, 1.0), 0.5)
            statuses[gid] = f"QA_DECAY ({cnt} rejects)"
    for gid, cnt in winner_counts.items():
        if statuses.get(gid) == "BLACKLISTED":
            continue
        if cnt >= 1 and gid not in reject_counts:
            multipliers[gid] = max(multipliers.get(gid, 1.0), 1.25)
            statuses[gid] = f"QA_WINNER ({cnt}x)"

    return {
        "page_key": pk,
        "multipliers": multipliers,
        "statuses": statuses,
        "reject_counts": reject_counts,
        "winner_counts": winner_counts,
    }


# ---------------------------------------------------------------------------
# 3. Dynamic Lint Rules & Automated `evals/gold.jsonl` Regression Promotion
# ---------------------------------------------------------------------------

def load_dynamic_lint_rules(rules_file: Path | None = None) -> list[dict[str, Any]]:
    rf = Path(rules_file) if rules_file is not None else DYNAMIC_LINT_FILE
    data = _read_json(rf, {"rules": []})
    rules = data.get("rules") if isinstance(data, dict) else []
    return [r for r in rules if isinstance(r, dict) and r.get("active", True)]


def check_dynamic_lint_rules(
    text: str,
    *,
    channel: str = "dm",
    rules_file: Path | None = None,
) -> tuple[bool, list[str]]:
    """Run graduated dynamic QA lint rules against outbound text."""
    txt = str(text or "")
    if not txt:
        return True, []
    ch = str(channel or "dm").strip().lower()
    issues: list[str] = []
    for r in load_dynamic_lint_rules(rules_file):
        r_ch = str(r.get("channel") or "all").strip().lower()
        if r_ch not in ("all", ch):
            continue
        pat = str(r.get("pattern") or "").strip()
        if not pat:
            continue
        try:
            if re.search(pat, txt, re.IGNORECASE):
                issues.append(f"QA Dynamic Lint ({r.get('id')}): {r.get('message') or pat}")
        except re.error:
            continue
    return len(issues) == 0, issues


def promote_verified_feedback_to_rules_and_evals(
    *,
    min_occurrences: int = 2,
    feedback_file: Path | None = None,
    rules_file: Path | None = None,
    gold_file: Path | None = None,
) -> dict[str, Any]:
    """Graduate repeated verified QA misses (`>= min_occurrences`) into dynamic lints + `evals/gold.jsonl`."""
    threshold = max(2, int(min_occurrences))
    rf = Path(rules_file) if rules_file is not None else DYNAMIC_LINT_FILE
    gf = Path(gold_file) if gold_file is not None else GOLD_EVAL_FILE
    fb_rows = block15_account_qa.load_qa_feedback(page_key="all", limit=1000, feedback_file=feedback_file)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in fb_rows:
        code = str(row.get("reason_code") or "").strip().upper()
        if code in PROMOTABLE_MISS_CODES:
            grouped.setdefault(code, []).append(row)

    with _LOOP_LOCK:
        rules_doc = _read_json(rf, {"version": 1, "rules": []})
        if not isinstance(rules_doc, dict) or not isinstance(rules_doc.get("rules"), list):
            rules_doc = {"version": 1, "rules": []}
        existing_rule_ids = {str(r.get("id") or "") for r in rules_doc["rules"] if isinstance(r, dict)}

        existing_gold_ids: set[str] = set()
        if gf.is_file():
            for ln in gf.read_text(encoding="utf-8", errors="ignore").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    existing_gold_ids.add(str(json.loads(ln).get("id") or ""))
                except Exception:
                    continue

        promoted_rules: list[dict[str, Any]] = []
        promoted_evals: list[dict[str, Any]] = []

        rule_templates: dict[str, dict[str, str]] = {
            "DM_MEDICAL_DRIFT": {
                "channel": "dm",
                "pattern": r"\b(cura|curar|diagnostica|tratar la diabetes|reemplaza tu medicina)\b",
                "message": "Blocked promoted medical claim pattern from repeated QA feedback",
            },
            "DM_NON_US_MISS": {
                "channel": "dm",
                "pattern": r"(?:env[ií]o gratis a (?:m[eé]xico|colombia|per[uú]|venezuela|chile|argentina|ecuador))",
                "message": "Blocked non-US shipping promise promoted from repeated QA feedback",
            },
            "REEL_HOOK_OFFBRAND": {
                "channel": "reel",
                "pattern": r"\b(milagro|cura definitiva|100% garantizado|adi[oó]s diabetes)\b",
                "message": "Blocked off-brand/hype Reel copy promoted from repeated QA feedback",
            },
        }

        for code, items in grouped.items():
            if len(items) < threshold:
                continue

            # 1) Graduate deterministic lint rule if template exists and not yet active
            rid = f"dyn_{code.lower()}"
            if code in rule_templates and rid not in existing_rule_ids:
                tpl = rule_templates[code]
                new_rule = {
                    "id": rid,
                    "reason_code": code,
                    "channel": tpl["channel"],
                    "pattern": tpl["pattern"],
                    "message": tpl["message"],
                    "source_occurrences": len(items),
                    "active": True,
                    "promoted_at": _now_iso(),
                }
                rules_doc["rules"].append(new_rule)
                existing_rule_ids.add(rid)
                promoted_rules.append(new_rule)

            # 2) Freeze permanent regression case in evals/gold.jsonl (idempotent per code)
            eid = f"qa_reg_{code.lower()}"
            if eid not in existing_gold_ids:
                sample = items[0]
                sample_extra = sample.get("extra") if isinstance(sample.get("extra"), dict) else {}
                eval_case = {
                    "id": eid,
                    "kind": "qa_regression",
                    "reason_code": code,
                    "occurrences": len(items),
                    "page_key": str(sample.get("page_key") or "all"),
                    "must_never_regress": True,
                    "sample_inbound": str(sample_extra.get("inbound_text") or "")[:160],
                    "sample_bad_draft": str(sample_extra.get("ai_draft") or sample.get("note") or "")[:200],
                    "sample_fixed": str(sample_extra.get("final_sent") or "")[:200],
                    "note": f"Auto-promoted from {len(items)} verified human QA flags ({code})",
                    "promoted_at": _now_iso(),
                }
                gf.parent.mkdir(parents=True, exist_ok=True)
                with gf.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(eval_case, ensure_ascii=False) + "\n")
                existing_gold_ids.add(eid)
                promoted_evals.append(eval_case)

        if promoted_rules:
            rules_doc["updated_at"] = _now_iso()
            _write_json(rf, rules_doc)

    return {
        "ok": True,
        "min_occurrences": threshold,
        "counts_by_code": {k: len(v) for k, v in grouped.items()},
        "promoted_rules": promoted_rules,
        "promoted_evals": promoted_evals,
        "total_dynamic_rules": len(rules_doc.get("rules") or []),
        "gold_file": str(gf),
    }


def run_gold_replay_eval(*, gold_file: Path | None = None) -> dict[str, Any]:
    """Run deterministic offline contract & regression replay over `evals/gold.jsonl`."""
    gf = Path(gold_file) if gold_file is not None else GOLD_EVAL_FILE
    if not gf.is_file():
        return {"ok": True, "passed": True, "total_cases": 0, "qa_regression_cases": 0, "errors": []}

    cases: list[dict[str, Any]] = []
    errors: list[str] = []
    kinds: dict[str, int] = {}
    for idx, ln in enumerate(gf.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
        ln = ln.strip()
        if not ln:
            continue
        try:
            c = json.loads(ln)
        except Exception as exc:
            errors.append(f"Line {idx}: invalid JSON ({exc})")
            continue
        cases.append(c)
        k = str(c.get("kind") or "unknown")
        kinds[k] = kinds.get(k, 0) + 1
        if not c.get("id") or not c.get("note"):
            errors.append(f"Line {idx}: missing id or note")
        if k == "page_validity" and c.get("expected_page_validity") != "VALID":
            if c.get("must_never_promote") is not True:
                errors.append(f"{c.get('id')}: invalid page_validity case must set must_never_promote=true")
        elif k == "idempotency" and c.get("op_class") == "MUTATING" and c.get("sent_to_ws"):
            if c.get("expected_retryable") is not False or c.get("expected_uncertain") is not True:
                errors.append(f"{c.get('id')}: mutating idempotency invariant broken")
        elif k == "qa_regression":
            if c.get("must_never_regress") is not True or not c.get("reason_code"):
                errors.append(f"{c.get('id')}: qa_regression missing reason_code or must_never_regress=true")
        elif k == "conversation_qa":
            if c.get("must_never_regress") is not True or not isinstance(c.get("expected"), dict) or not c.get("channel"):
                errors.append(f"{c.get('id')}: conversation_qa missing channel, expected, or must_never_regress=true")

    return {
        "ok": True,
        "passed": len(errors) == 0,
        "total_cases": len(cases),
        "qa_regression_cases": kinds.get("qa_regression", 0),
        "kinds": kinds,
        "errors": errors,
        "checked_at": _now_iso(),
    }


# ---------------------------------------------------------------------------
# 4. Per-Page Min-N Statistical Drift Watchdog
# ---------------------------------------------------------------------------

def evaluate_per_page_drift(
    accounts_metrics: list[dict[str, Any]],
    *,
    auto_escalate: bool = True,
    pages_file: Path | None = None,
    drift_file: Path | None = None,
    alerts_state_file: Path | None = None,
    alerts_log_file: Path | None = None,
) -> dict[str, Any]:
    """Check Min-N statistical drift triggers per page_key and auto-escalate to 100% Gate (`require_pre_publish_qa=True`).

    Min-N Triggers (Agent #7):
      - 3s Hold drop <= -6.0 pp vs baseline_hold_3s_pct (when views >= 500)
      - US Geo share < 70% (when clicks >= 20)
      - Response rate < 60% (when convs >= 5)
      - >= 3 consecutive error codes
    """
    drifts: list[dict[str, Any]] = []
    escalated_pages: list[str] = []

    for row in accounts_metrics:
        if not isinstance(row, dict):
            continue
        pk = str(row.get("page_key") or "").strip().lower()
        if not pk:
            continue
        triggers: list[str] = []

        views = int(row.get("views") or 0)
        hold = row.get("hold_3s_pct")
        base_hold = row.get("baseline_hold_3s_pct")
        if views >= 500 and hold is not None and base_hold is not None:
            delta = float(hold) - float(base_hold)
            if delta <= -6.0:
                triggers.append(f"3s Hold dropped {delta:.1f} pp ({hold:.1f}% vs {base_hold:.1f}%, n={views} views)")

        clicks = int(row.get("clicks") or 0)
        us_pct = row.get("us_geo_pct")
        if clicks >= 20 and us_pct is not None and float(us_pct) < 70.0:
            triggers.append(f"US Geo fell to {float(us_pct):.1f}% (<70%, n={clicks} clicks)")

        convs = int(row.get("convs") or 0)
        resp = row.get("response_rate_pct")
        if convs >= 5 and resp is not None and float(resp) < 60.0:
            triggers.append(f"Response rate fell to {float(resp):.1f}% (<60%, n={convs} convs)")

        consec_err = int(row.get("consecutive_errors") or 0)
        if consec_err >= 3:
            triggers.append(f"{consec_err} consecutive error codes detected")

        if triggers:
            drifts.append({
                "page_key": pk,
                "triggers": triggers,
                "escalated_to_100_gate": False,
                "detected_at": _now_iso(),
            })
            if auto_escalate:
                try:
                    pages = pages_registry.load_pages(pages_file)
                    changed = False
                    for pg in pages:
                        if str(pg.get("page_key") or "").strip().lower() == pk:
                            if pg.get("require_pre_publish_qa") is not True:
                                pg["require_pre_publish_qa"] = True
                                pg["updated_at"] = time.time()
                                changed = True
                    if changed:
                        pages_registry.save_pages(pages, pages_file)
                    drifts[-1]["escalated_to_100_gate"] = True
                    escalated_pages.append(pk)
                except Exception:
                    pass
                qa_alerts.emit_alert(
                    tier="P1",
                    dedup_key=f"drift:{pk}:{len(triggers)}",
                    title=f"Drift Watchdog: {pk} escalated to 100% Gate",
                    body="; ".join(triggers),
                    page_key=pk,
                    state_file=alerts_state_file,
                    log_file=alerts_log_file,
                )

    report = {
        "ok": True,
        "checked_accounts": len(accounts_metrics),
        "drifting_count": len(drifts),
        "drifts": drifts,
        "escalated_pages": escalated_pages,
        "checked_at": _now_iso(),
    }
    _write_json(Path(drift_file) if drift_file is not None else DRIFT_STATE_FILE, report)
    return report


def collect_closed_loop_status(
    *,
    assigned_pages: list[str] | None = None,
    feedback_file: Path | None = None,
    rules_file: Path | None = None,
    gold_file: Path | None = None,
    drift_file: Path | None = None,
) -> dict[str, Any]:
    """Compact Phase 3 Closed-Loop Intelligence snapshot for `/qa` Cockpit."""
    scope_all = not assigned_pages or "*" in assigned_pages
    allowed = {str(p).strip().lower() for p in (assigned_pages or []) if str(p).strip()}

    fb_rows = block15_account_qa.load_qa_feedback(page_key="all", limit=200, feedback_file=feedback_file)
    if not scope_all:
        fb_rows = [r for r in fb_rows if str(r.get("page_key") or "").strip().lower() in allowed]

    counts: dict[str, int] = {}
    for r in fb_rows:
        c = str(r.get("reason_code") or "").strip().upper()
        if c:
            counts[c] = counts.get(c, 0) + 1

    rules = load_dynamic_lint_rules(rules_file)
    replay = run_gold_replay_eval(gold_file=gold_file)
    drift = _read_json(Path(drift_file) if drift_file is not None else DRIFT_STATE_FILE, {"drifts": [], "checked_at": ""})
    if not scope_all and isinstance(drift, dict):
        drift = dict(drift, drifts=[d for d in (drift.get("drifts") or []) if str(d.get("page_key") or "").lower() in allowed])

    gene_mods = compute_qa_gene_modifiers(page_key="", feedback_file=feedback_file)

    return {
        "ok": True,
        "feedback_total": len(fb_rows),
        "feedback_by_code": counts,
        "dynamic_lint_rules": rules,
        "gold_replay": replay,
        "drift": drift,
        "gene_modifiers": gene_mods,
    }
