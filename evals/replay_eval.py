#!/usr/bin/env python3
"""Offline deterministic replay, schema validation & executable invariant check against evals/gold.jsonl + recipes/."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
GOLD = ROOT / "evals" / "gold.jsonl"
RECIPES_DIR = ROOT / "recipes"


def validate_gold_file(gold_path: Path, *, min_cases: int = 8) -> dict[str, Any]:
    """Validate evals/gold.jsonl supporting both modern regression entries and legacy `kind` entries."""
    assert gold_path.exists(), f"Missing {gold_path}"
    cases = [
        json.loads(line)
        for line in gold_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(cases) >= min_cases, f"Expected >= {min_cases} gold cases, got {len(cases)}"

    seen_ids: set[str] = set()
    categories: dict[str, int] = {}
    ids: list[str] = []

    for idx, c in enumerate(cases, start=1):
        assert isinstance(c, dict), f"Gold line {idx} must be a JSON object"
        cid = str(c.get("id") or "").strip()
        assert cid, f"Gold line {idx} missing non-empty 'id'"
        assert cid not in seen_ids, f"Duplicate gold case id '{cid}'"
        seen_ids.add(cid)
        ids.append(cid)

        kind = c.get("kind")
        cat = str(kind or c.get("category") or "general").strip()
        categories[cat] = categories.get(cat, 0) + 1

        if kind is not None:
            # Backward-compatible legacy contract validation
            assert c.get("note"), f"Legacy kind case '{cid}' missing 'note'"
            if kind == "page_validity":
                if c.get("expected_page_validity") != "VALID":
                    assert c.get("must_never_promote") is True, (
                        f"page_validity case '{cid}' with non-VALID page must set must_never_promote=True"
                    )
            elif kind == "idempotency":
                if c.get("op_class") == "MUTATING" and c.get("sent_to_ws"):
                    assert c.get("expected_retryable") is False
                    assert c.get("expected_uncertain") is True
            elif kind == "qa_regression":
                assert c.get("reason_code"), f"Missing reason_code on {cid}"
                assert c.get("must_never_regress") is True, (
                    f"qa_regression {cid} must set must_never_regress=True"
                )
            elif kind == "conversation_qa":
                assert c.get("channel") in (
                    "direct_dm",
                    "c2dm",
                    "public_comment",
                    "direct_dm_nudge",
                ), f"Invalid channel on {cid}"
                assert isinstance(c.get("expected"), dict) and len(c["expected"]) > 0, (
                    f"Missing expected dict on {cid}"
                )
                assert c.get("must_never_regress") is True, (
                    f"conversation_qa {cid} must set must_never_regress=True"
                )
        else:
            # Modern Station v2 gold regression schema (category/failure_mode/defect/invariant/rule)
            has_rule_or_invariant = any(
                isinstance(c.get(k), str) and c.get(k).strip()
                for k in ("invariant", "rule", "note")
            )
            assert has_rule_or_invariant, (
                f"Gold case '{cid}' must specify a non-empty 'invariant', 'rule', or 'note'"
            )
            has_provenance = any(
                bool(c.get(k)) for k in ("verified_by", "verified_in", "verified_on", "date")
            )
            assert has_provenance, f"Gold case '{cid}' missing provenance (verified_by/verified_in/verified_on/date)"

    return {
        "ok": True,
        "count": len(cases),
        "ids": ids,
        "categories": categories,
        "cases": cases,
    }


def validate_recipes_dir(recipes_dir: Path, *, min_recipes: int = 4) -> dict[str, Any]:
    """Validate every recipe JSON schema in recipes/."""
    recipe_files = sorted(recipes_dir.glob("*.json"))
    assert len(recipe_files) >= min_recipes, f"Expected >= {min_recipes} recipes in {recipes_dir}"
    names: list[str] = []
    for rf in recipe_files:
        r = json.loads(rf.read_text(encoding="utf-8"))
        for req_key in ("id", "version", "domain", "timeout_ms", "fields"):
            assert req_key in r, f"Recipe {rf.name} missing key {req_key}"
        assert isinstance(r["fields"], list) and len(r["fields"]) > 0
        for f in r["fields"]:
            assert (
                f.get("name")
                and isinstance(f.get("selectors"), list)
                and len(f["selectors"]) >= 2
            ), f"Recipe {rf.name} field {f.get('name')} must have >= 2 ordered fallback selectors!"
        names.append(rf.name)
    return {"ok": True, "count": len(names), "recipes": names}


def _select_duckdb_python(repo_root: Path) -> str:
    venv_py = repo_root / "vision_v4" / ".venv" / "bin" / "python"
    if venv_py.is_file() and os.access(venv_py, os.X_OK):
        return str(venv_py)
    return sys.executable


def _inv_reg_002_flow_prompt_sanitizer(repo_root: Path) -> tuple[bool, str]:
    vqg = repo_root / "apps" / "node-control" / "visual_qa_gate.py"
    b2 = repo_root / "apps" / "node-control" / "block2_ai.py"
    if not (vqg.is_file() and b2.is_file()):
        return False, "Missing visual_qa_gate.py or block2_ai.py"
    if "sanitize_flow_visual_prompt" not in vqg.read_text(encoding="utf-8"):
        return False, "sanitize_flow_visual_prompt missing from visual_qa_gate.py"
    if "sanitize_flow_visual_prompt" not in b2.read_text(encoding="utf-8"):
        return False, "sanitize_flow_visual_prompt not wired in block2_ai.py"
    return True, "sanitize_flow_visual_prompt present and wired"


def _inv_reg_004_spanish_abbrev(repo_root: Path) -> tuple[bool, str]:
    b2 = repo_root / "apps" / "node-control" / "block2_ai.py"
    if not b2.is_file():
        return False, "Missing block2_ai.py"
    src = b2.read_text(encoding="utf-8")
    if "cero gramos" not in src or "quinientos miligramos" not in src:
        return False, "Spanish abbreviation expansion missing in block2_ai.py"
    return True, "0g->cero gramos & 500mg->quinientos miligramos present"


def _inv_reg_006_upload_grace(repo_root: Path) -> tuple[bool, str]:
    b7 = repo_root / "apps" / "node-control" / "block7_publisher.py"
    if not b7.is_file():
        return False, "Missing block7_publisher.py"
    src = b7.read_text(encoding="utf-8")
    if "_wait_for_reels_composer_upload" not in src or "180" not in src:
        return False, "_wait_for_reels_composer_upload >=180s grace missing"
    return True, "_wait_for_reels_composer_upload adaptive grace present"


def _inv_gold_013_immutable_gates(repo_root: Path) -> tuple[bool, str]:
    qa = repo_root / "scripts" / "pre_ship_media_qa_gate.py"
    bg = repo_root / "scripts" / "preflight_browser_guard.py"
    if not (qa.is_file() and bg.is_file()):
        return False, "Missing immutable gate file(s)"
    qa_src = qa.read_text(encoding="utf-8")
    for token in ("COLD_START_MUTE_HOOK", "DIGITAL_ZERO_VACUUM", "PENDING_BLIND_CARBON_AUDIT"):
        if token not in qa_src:
            return False, f"Immutable QA gate missing {token}"
    return True, "Immutable pre_ship_media_qa_gate + preflight_browser_guard intact"


def _inv_gold_014_hq2_anti_gaming(repo_root: Path) -> tuple[bool, str]:
    vp = repo_root / "scripts" / "hq2" / "validate_preflight_flow_job.py"
    ac = repo_root / "scripts" / "hq2" / "audit_candidate_video.py"
    if not (vp.is_file() and ac.is_file()):
        return False, "Missing HQ2 preflight/audit scripts"
    ac_src = ac.read_text(encoding="utf-8")
    for token in ("FAIL_PINGPONG_CUTS", "FAIL_SILENT_LIPSYNC_MISMATCH"):
        if token not in ac_src:
            return False, f"HQ2 audit_candidate_video.py missing {token}"
    return True, "HQ2 preflight + candidate video anti-gaming locks present"


def _inv_gold_015_duckdb_linktwin_keys(repo_root: Path) -> tuple[bool, str]:
    wf_py = repo_root / "fleet-performance-viewer" / "duckdb_waterfall.py"
    if not wf_py.is_file():
        return False, "Missing fleet-performance-viewer/duckdb_waterfall.py"
    src = wf_py.read_text(encoding="utf-8")
    for key in ("morocco_dev_clicks", "us_clicks", "external_total", "def parse_slug_geo_metrics"):
        if key not in src:
            return False, f"duckdb_waterfall.py missing canonical handler '{key}'"

    # Execute parse_slug_geo_metrics behaviorally in the duckdb-capable python
    py = _select_duckdb_python(repo_root)
    probe = (
        "import sys; sys.path.insert(0, %r); import duckdb_waterfall as dw; "
        "assert dw.parse_slug_geo_metrics(715, {'clicks':715,'external_total':593,'us_clicks':494,'morocco_dev_clicks':110}, has_per_slug_geo=True) == (593, 494, 110); "
        "assert dw.parse_slug_geo_metrics(13, {'clicks':13,'external_total':0,'us_clicks':0,'morocco_dev_clicks':13}, has_per_slug_geo=True) == (0, 0, 13); "
        "assert dw.parse_slug_geo_metrics(50, {'morocco_dev':5,'us':30,'external':45}, has_per_slug_geo=True) == (45, 30, 5); "
        "print('PROBE_OK')"
    ) % str(repo_root / "fleet-performance-viewer")
    proc = subprocess.run([py, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "PROBE_OK" not in proc.stdout:
        return False, f"parse_slug_geo_metrics behavioral probe failed: {proc.stderr.strip()[:140]}"

    # Also check live generated report if present
    rep_path = repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json"
    if rep_path.is_file():
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        ma = int((rep.get("waterfall") or {}).get("morocco_dev_clicks") or 0)
        if ma != 280:
            return False, f"duckdb_waterfall_report.json morocco_dev_clicks={ma} != 280"
        by_page = {p.get("page_key"): p for p in (rep.get("per_page") or []) if isinstance(p, dict)}
        sofia_us = int((by_page.get("sofia") or {}).get("bio_us_clicks") or 0)
        if sofia_us <= 0:
            return False, f"duckdb_waterfall_report.json sofia bio_us_clicks={sofia_us} <= 0"
    return True, "parse_slug_geo_metrics behavioral probe + live report verified (sofia US > 0, MA=280)"


def _inv_gold_016_replay_eval_wired(repo_root: Path) -> tuple[bool, str]:
    gate_py = repo_root / "scripts" / "run_fleet_eval_gate.py"
    if not gate_py.is_file():
        return False, "Missing scripts/run_fleet_eval_gate.py"
    src = gate_py.read_text(encoding="utf-8")
    if "evals_replay_gold_invariants" not in src:
        return False, "evals_replay_gold_invariants not wired into scripts/run_fleet_eval_gate.py"
    return True, "replay_eval schema drift fixed and wired into run_fleet_eval_gate.py"


INVARIANT_RUNNERS: dict[str, Callable[[Path], tuple[bool, str]]] = {
    "reg_002_flow_prompt_code_leak": _inv_reg_002_flow_prompt_sanitizer,
    "reg_004_veo_spanish_abbrev_pronunciation": _inv_reg_004_spanish_abbrev,
    "reg_006_block7_upload_grace_9mb_cellular": _inv_reg_006_upload_grace,
    "gold_013_m55_qa_anti_gaming_hardening_and_clean_flow_guard": _inv_gold_013_immutable_gates,
    "gold_014_wave10b_goodhart_montage_and_static_frame_audit": _inv_gold_014_hq2_anti_gaming,
    "gold_015_duckdb_waterfall_linktwin_key_mismatch": _inv_gold_015_duckdb_linktwin_keys,
    "gold_016_replay_eval_schema_drift": _inv_gold_016_replay_eval_wired,
}


def run_replay_eval(
    repo_root: Path = ROOT,
    *,
    gold_path: Path | None = None,
    recipes_dir: Path | None = None,
) -> dict[str, Any]:
    gp = gold_path or (repo_root / "evals" / "gold.jsonl")
    rd = recipes_dir or (repo_root / "recipes")

    gold_res = validate_gold_file(gp)
    recipe_res = validate_recipes_dir(rd)

    case_ids = set(gold_res["ids"])
    inv_results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    for cid, runner in INVARIANT_RUNNERS.items():
        if cid not in case_ids:
            inv_results.append({"id": cid, "ok": False, "detail": f"Expected gold case '{cid}' missing from {gp.name}"})
            failed += 1
            continue
        ok, detail = runner(repo_root)
        inv_results.append({"id": cid, "ok": ok, "detail": detail})
        if ok:
            passed += 1
        else:
            failed += 1

    return {
        "ok": failed == 0,
        "gold_cases_count": gold_res["count"],
        "gold_case_ids": gold_res["ids"],
        "categories": gold_res["categories"],
        "recipes_count": recipe_res["count"],
        "executed_invariants_passed": passed,
        "executed_invariants_failed": failed,
        "invariant_results": inv_results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline deterministic replay & invariant verifier for evals/gold.jsonl")
    ap.add_argument("--repo-root", type=Path, default=ROOT)
    ap.add_argument("--gold", type=Path, default=None)
    ap.add_argument("--recipes-dir", type=Path, default=None)
    ap.add_argument("--json", action="store_true", help="Print structured JSON output")
    args = ap.parse_args()

    res = run_replay_eval(
        repo_root=args.repo_root.resolve(),
        gold_path=args.gold.resolve() if args.gold else None,
        recipes_dir=args.recipes_dir.resolve() if args.recipes_dir else None,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        status = "REPLAY OK" if res["ok"] else "REPLAY FAIL"
        print(
            f"{status}: {res['gold_cases_count']} gold cases + {res['recipes_count']} recipes validated | "
            f"invariants={res['executed_invariants_passed']}/{res['executed_invariants_passed'] + res['executed_invariants_failed']} PASS"
        )
        for item in res["invariant_results"]:
            if not item["ok"]:
                print(f"  FAIL {item['id']}: {item['detail']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
