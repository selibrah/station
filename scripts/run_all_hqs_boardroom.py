#!/usr/bin/env python3
"""DEPRECATED: Superseded by scripts/company_os_gate.py.

run_all_hqs_boardroom.py — Legacy Unified 6-HQ Executive Boardroom Runner (0 LLM tokens, $0.00).

WARNING (DEPRECATED):
  This equal-weighted 6-HQ score (historically inflated to ~88/100 even when active P0s exist)
  is DEPRECATED and superseded by the outcome-weighted, fail-closed Company OS v2 Truth Gate:
      python3 scripts/company_os_gate.py --json   (writes scratch/company_os_gate_latest.json)
  Retained strictly for backward compatibility with legacy HQ-1..HQ-6 unit tests.
"""
from __future__ import annotations

DEPRECATED = True
SUPERSEDED_BY = "scripts/company_os_gate.py"
DEPRECATION_BANNER = (
    "DEPRECATED: Superseded by scripts/company_os_gate.py — "
    "do NOT use legacy 6-HQ equal-weighted score as Company OS truth."
)

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}

HQ_SPECS: tuple[tuple[str, str, str], ...] = (
    ("HQ-1", "hq1_conversion", "Conversion & Revenue"),
    ("HQ-2", "hq2_creative", "Creative & Production"),
    ("HQ-3", "hq3_distribution", "Distribution & Scale"),
    ("HQ-4", "hq4_compliance", "QA, Compliance & Safety"),
    ("HQ-5", "hq5_intelligence", "Intelligence & Strategy"),
    ("HQ-6", "hq6_infrastructure", "Infrastructure & SRE"),
)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _extract_score(idx: int, sc: dict[str, Any]) -> float:
    key = f"hq{idx}_score"
    if key in sc and sc[key] is not None:
        return round(float(sc[key]), 2)
    for k, v in sc.items():
        if k.endswith("_score") and isinstance(v, (int, float)):
            return round(float(v), 2)
    return 0.0


def _load_or_run_hq(idx: int, repo_root: Path, *, read_cached: bool, write_hq_outputs: bool) -> dict[str, Any]:
    if read_cached:
        p = repo_root / "scratch" / f"hq{idx}_daily_scorecard.json"
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8", errors="replace"))
    if idx == 1:
        from scripts.hq1.run_hq1_daily_scorecard import run_scorecard as r1
        return r1(repo_root=repo_root, append_history=False, write_outputs=write_hq_outputs)
    if idx == 2:
        from scripts.hq2.run_hq2_daily_scorecard import run_scorecard as r2
        return r2(repo_root=repo_root, write_outputs=write_hq_outputs)
    if idx == 3:
        from scripts.hq3.run_hq3_daily_scorecard import run_scorecard as r3
        return r3(repo_root=repo_root, write_outputs=write_hq_outputs)
    if idx == 4:
        from scripts.hq4.run_hq4_daily_scorecard import run_scorecard as r4
        return r4(repo_root=repo_root, write_outputs=write_hq_outputs)
    if idx == 5:
        from scripts.hq5.run_hq5_daily_scorecard import run_scorecard as r5
        return r5(repo_root=repo_root, write_outputs=write_hq_outputs)
    from scripts.hq6.run_hq6_daily_scorecard import run_scorecard as r6
    return r6(repo_root=repo_root, write_outputs=write_hq_outputs)


def run_boardroom(
    repo_root: Path = REPO_ROOT,
    *,
    read_cached: bool = False,
    write_outputs: bool = True,
    write_hq_outputs: bool = False,
    hq_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ov = hq_overrides or {}
    hqs_summary: dict[str, dict[str, Any]] = {}
    all_actions: list[dict[str, Any]] = []
    scores: list[float] = []
    any_veto = False
    any_fail = False
    any_warn = False

    for idx, (label, hq_id, domain) in enumerate(HQ_SPECS, 1):
        sc = ov[label] if label in ov else _load_or_run_hq(
            idx, repo_root, read_cached=read_cached, write_hq_outputs=write_hq_outputs
        )
        score = _extract_score(idx, sc)
        scores.append(score)
        status = str(sc.get("status") or "UNKNOWN")
        hard_vetoes = list(sc.get("hard_vetoes") or [])
        per_agent = dict(sc.get("per_agent_scores") or {})

        if per_agent:
            weak_agent, weak_score = min(per_agent.items(), key=lambda kv: float(kv[1]))
            weakest = {"agent": weak_agent, "score": round(float(weak_score), 2)}
        else:
            weakest = {"agent": "unknown", "score": 0.0}

        if status == "CRITICAL_VETO" or len(hard_vetoes) > 0:
            any_veto = True
        elif status == "FAIL":
            any_fail = True
        elif status == "WARN":
            any_warn = True

        hqs_summary[label] = {
            "hq_id": hq_id,
            "domain": domain,
            "score": score,
            "status": status,
            "hard_vetoes_count": len(hard_vetoes),
            "hard_vetoes": hard_vetoes,
            "weakest_agent": weakest,
            "per_agent_scores": per_agent,
        }

        items = list(sc.get("failing_items") or sc.get("top_recommendations") or [])
        for it in items:
            if not isinstance(it, dict):
                continue
            code = str(it.get("code") or it.get("rule_id") or "ACTION")
            sev = str(it.get("severity") or "MEDIUM").upper()
            owner = str(it.get("owner") or it.get("agent") or weakest["agent"])
            detail = str(it.get("detail") or it.get("message") or it.get("title") or code)
            all_actions.append(
                {
                    "hq": label,
                    "hq_score": score,
                    "severity": sev,
                    "owner": owner,
                    "code": code,
                    "detail": detail,
                }
            )

    company_os_score = round(sum(scores) / len(HQ_SPECS), 2) if scores else 0.0
    if any_veto:
        overall_status = "CRITICAL_VETO"
    elif any_fail or company_os_score < 55.0:
        overall_status = "FAIL"
    elif any_warn or company_os_score < 80.0:
        overall_status = "WARN"
    else:
        overall_status = "PASS"

    all_actions.sort(
        key=lambda a: (
            0 if str(a["code"]).startswith("VETO-") else 1,
            SEVERITY_ORDER.get(a["severity"], 9),
            float(a["hq_score"]),
            a["hq"],
            a["code"],
        )
    )
    seen_keys: set[tuple[str, str]] = set()
    top_5_actions: list[dict[str, Any]] = []
    for act in all_actions:
        k = (act["hq"], act["code"])
        if k in seen_keys:
            continue
        seen_keys.add(k)
        top_5_actions.append(act)
        if len(top_5_actions) >= 5:
            break

    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "deprecated": DEPRECATED,
        "superseded_by": SUPERSEDED_BY,
        "deprecation_warning": DEPRECATION_BANNER,
        "generated_at_utc": _utc_now_iso(),
        "company_os_score": company_os_score,
        "overall_status": overall_status,
        "hq_count": len(HQ_SPECS),
        "spend_usd": 0.0,
        "llm_tokens_used": 0,
        "hqs": hqs_summary,
        "top_5_actions": top_5_actions,
    }

    if write_outputs:
        out_path = repo_root / "scratch" / "all_hqs_boardroom_latest.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return report


def render_executive_table(report: dict[str, Any]) -> str:
    lines = [
        DEPRECATION_BANNER,
        f"COMPANY OS BOARDROOM (6/6 HQs): {report['company_os_score']:.2f}/100 | STATUS={report['overall_status']} | $0.00 / 0 LLM tokens",
        "HQ   | Domain                  | Score  | Status        | Vetoes | Weakest Specialist",
        "-----+-------------------------+--------+---------------+--------+----------------------",
    ]
    for label, _, _ in HQ_SPECS:
        h = report["hqs"][label]
        wk = h["weakest_agent"]
        lines.append(
            f"{label:<4} | {h['domain']:<23} | {h['score']:>6.2f} | {h['status']:<13} | {h['hard_vetoes_count']:>6} | {wk['agent']} ({wk['score']:.1f})"
        )
    lines.append("TOP LEVERAGE ACTIONS:")
    for act in report["top_5_actions"][:3]:
        lines.append(f"  - [{act['hq']}][{act['severity']}][{act['owner']}] {act['code']}: {act['detail'][:72]}")
    lines.append("OUT: scratch/all_hqs_boardroom_latest.json")
    return "\n".join(lines[:15])


def main() -> int:
    ap = argparse.ArgumentParser(description="DEPRECATED: Legacy 6-HQ Boardroom Runner (superseded by scripts/company_os_gate.py)")
    ap.add_argument("--json", action="store_true", help="Print full JSON report")
    ap.add_argument("--read-cached", action="store_true", help="Read existing scratch/hq{1..6}_daily_scorecard.json")
    ap.add_argument("--dry-run", action="store_true", help="Compute without writing scratch/all_hqs_boardroom_latest.json")
    args = ap.parse_args()

    print(f"[WARNING] {DEPRECATION_BANNER}", file=sys.stderr)
    rep = run_boardroom(REPO_ROOT, read_cached=args.read_cached, write_outputs=not args.dry_run)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(render_executive_table(rep))
    return 2 if rep["overall_status"] == "CRITICAL_VETO" else 0


if __name__ == "__main__":
    raise SystemExit(main())
