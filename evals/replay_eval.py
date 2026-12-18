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


def _inv_gold_018_bio_cro_and_jit_pool(repo_root: Path) -> tuple[bool, str]:
    bio_py = repo_root / "scripts" / "hq1" / "gate_bio_plumbing_cro.py"
    jit_py = repo_root / "scripts" / "hq3" / "gate_jit_priority_pool.py"
    if not (bio_py.is_file() and jit_py.is_file()):
        return False, "Missing gate_bio_plumbing_cro.py or gate_jit_priority_pool.py"
    probe = (
        "import sys; sys.path.insert(0, %r); "
        "from scripts.hq1.gate_bio_plumbing_cro import evaluate_bio_plumbing_cro; "
        "from scripts.hq3.gate_jit_priority_pool import detect_queue_inversions_and_plan_swaps; "
        "b = evaluate_bio_plumbing_cro(waterfall={'waterfall':{'morocco_dev_clicks':280},'per_page':[{'page_key':'elena','visits':547,'bio_us_clicks':0},{'page_key':'grace','visits':27,'bio_us_clicks':0}]}, company_os_gate_snapshot={}, bio_audit_receipts={}); "
        "assert b['status']=='FAIL' and [p['page_key'] for p in b['pages_bleeding']]==['elena']; "
        "sw = detect_queue_inversions_and_plan_swaps({'P1':[{'id':'f1','page_key':'sofia','status':'mbs_scheduled','scheduled_ts':1000,'tier':'TIER_F'},{'id':'s1','page_key':'sofia','status':'mbs_scheduled','scheduled_ts':5000,'tier':'TIER_S','preship_verdict':'PASS'}]}, now_ts=100); "
        "assert sw['inversions_count']==1 and sw['mass_delete_recommended'] is False and sw['surgical_swap_pairs'][0]['operation']=='SURGICAL_MBS_RESCHEDULE_SWAP'; "
        "print('OWNERS_OK')"
    ) % str(repo_root)
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "OWNERS_OK" not in proc.stdout:
        return False, f"gold_018 behavioral probe failed: {proc.stderr.strip()[:140]}"
    return True, "Bio-Plumbing CRO tripwire & 48h JIT Priority Pool surgical swap invariants verified"


def _inv_gold_019_no_edge_tts_native_flow_audio(repo_root: Path) -> tuple[bool, str]:
    qpath = repo_root / "plans" / "robot_tts_quarantine.json"
    linter_py = repo_root / "scripts" / "station_arch_linter.py"
    worker_md = repo_root / "ops" / "worker.md"
    agents_md = repo_root / "AGENTS.md"
    if not (qpath.is_file() and linter_py.is_file() and worker_md.is_file() and agents_md.is_file()):
        return False, "Missing quarantine manifest, linter, ops/worker.md, or AGENTS.md"
    manifest = json.loads(qpath.read_text(encoding="utf-8"))
    if len(manifest.get("quarantined_masters") or []) < 7:
        return False, "plans/robot_tts_quarantine.json has < 7 quarantined masters"
    linter_src = linter_py.read_text(encoding="utf-8")
    for tok in ("NO_EDGE_TTS_OVERDUB", "NO_L20_HOOK_TRIM_CLIP"):
        if tok not in linter_src:
            return False, f"station_arch_linter.py missing {tok}"
    w_lines = worker_md.read_text(encoding="utf-8").splitlines()
    if len(w_lines) > 45:
        return False, f"ops/worker.md exceeded 45 lines ({len(w_lines)})"
    for label, txt in (("ops/worker.md", "\n".join(w_lines)), ("AGENTS.md", agents_md.read_text(encoding="utf-8"))):
        for tok in ("NO_EDGE_TTS_OVERDUB", "FLOW_NATIVE_AUDIO_ONLY", "REMOTION_MINIMAL_MONTAGE_ONLY"):
            if tok not in txt:
                return False, f"{label} missing {tok}"
    probe = (
        "import sys; sys.path.insert(0, %r); "
        "import block7_publisher as b7; "
        "ok1, e1 = b7.check_robot_tts_quarantine_and_audio_provenance('SOFIA_ES_ROUTINE_HOOK_01_MASTER_1080p.mp4'); "
        "ok2, e2 = b7.check_robot_tts_quarantine_and_audio_provenance('DENISE_EN_BIO_HOOK_01_TAKE2_MASTER_1080p.mp4'); "
        "ok3, e3 = b7.check_robot_tts_quarantine_and_audio_provenance('CLEAN_FLOW.mp4', sidecar_metadata={'tts_engine':'edge-tts'}); "
        "assert (not ok1) and 'BLOCKED_ROBOT_TTS_QUARANTINE' in ' '.join(e1); "
        "assert (not ok2) and 'BLOCKED_ROBOT_TTS_QUARANTINE' in ' '.join(e2); "
        "assert (not ok3) and 'BLOCKED_NO_EDGE_TTS_OVERDUB' in ' '.join(e3); "
        "print('NATIVE_FLOW_OK')"
    ) % str(repo_root / "apps" / "node-control")
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "NATIVE_FLOW_OK" not in proc.stdout:
        return False, f"gold_019 behavioral probe failed: {proc.stderr.strip()[:140]}"
    return True, "NO_EDGE_TTS_OVERDUB + FLOW_NATIVE_AUDIO_ONLY + REMOTION_MINIMAL_MONTAGE_ONLY verified"


def _inv_gold_020_gemini_native_multimodal_audit_law_c(repo_root: Path) -> tuple[bool, str]:
    linter_py = repo_root / "scripts" / "station_arch_linter.py"
    worker_md = repo_root / "ops" / "worker.md"
    agents_md = repo_root / "AGENTS.md"
    src_hook = repo_root / "scripts" / "git_hooks" / "pre-commit"
    git_hook = repo_root / ".git" / "hooks" / "pre-commit"
    for fp in (linter_py, worker_md, agents_md, src_hook, git_hook):
        if not fp.is_file():
            return False, f"Missing required Law C artifact: {fp}"
    if "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED" not in linter_py.read_text(encoding="utf-8"):
        return False, "station_arch_linter.py missing GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED"
    for label, fp in (("ops/worker.md", worker_md), ("AGENTS.md", agents_md)):
        txt = fp.read_text(encoding="utf-8")
        if "GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED" not in txt:
            return False, f"{label} missing GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED"
    if len(worker_md.read_text(encoding="utf-8").splitlines()) > 45:
        return False, "ops/worker.md exceeded 45 lines after Law C codification"
    for label, fp in (("scripts/git_hooks/pre-commit", src_hook), (".git/hooks/pre-commit", git_hook)):
        if "tests/test_no_edge_tts_native_flow_audio.py" not in fp.read_text(encoding="utf-8"):
            return False, f"{label} missing tests/test_no_edge_tts_native_flow_audio.py"
    probe = (
        "import sys; sys.path.insert(0, %r); "
        "import block7_publisher as b7, block2_ai as b2; "
        "good_audit = {'target_video': 'HECTOR_V2.mp4', 'independent_fresh_model': True, 'verdict': 'SHIP', 'total_score_100': 85, "
        "'jar_visible_total_sec': 11.2, 'verbatim_spoken_transcript': 'Las consigues en Amazon buscando Rootation berberine gummies o en mi perfil.', "
        "'subscores': {'hook_0_3s_mute_first': {'score': 16, 'max': 20}, 'audio_and_lipsync': {'score': 22, 'max': 25}, "
        "'visual_realism_persona': {'score': 12, 'max': 15}, 'product_jar_fidelity': {'score': 13, 'max': 15}, "
        "'captions_and_safe_zones': {'score': 8, 'max': 10}, 'sales_and_cta_compliance': {'score': 14, 'max': 15}}}; "
        "ok_g, eg = b7.check_gemini_native_multimodal_audit('HECTOR_V2.mp4', page_key='hector', audit_receipt=good_audit); assert ok_g and not eg; "
        "ok_m, em = b7.check_gemini_native_multimodal_audit('HECTOR_V2.mp4', page_key='hector'); assert (not ok_m) and 'BLOCKED_GEMINI_MULTIMODAL_AUDIT_REQUIRED' in ' '.join(em); "
        "ok_mar, _ = b7.check_gemini_native_multimodal_audit('MARISOL_01.mp4', page_key='marisol', freeze_experiment_id='ab_es_pdp_marisol_20261214'); assert ok_mar; "
        "ok_sof, _ = b7.check_gemini_native_multimodal_audit('SOFIA_01.mp4', page_key='sofia', freeze_experiment_id='ab_es_pdp_marisol_20261214'); assert not ok_sof; "
        "l_bad = b2.lint_flow_prompt('Hola con PalomaNeural', 'Handheld smartphone chest-high video'); assert not l_bad['ok']; "
        "print('LAW_C_OK')"
    ) % str(repo_root / "apps" / "node-control")
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "LAW_C_OK" not in proc.stdout:
        return False, f"gold_020 behavioral probe failed: {proc.stderr.strip()[:160]}"
    return True, "CEO Law C (GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED) + R2 hardening invariants verified"


def _probe_stage1(repo_root: Path, code_snippet: str) -> tuple[bool, str]:
    probe = (
        "import sys; sys.path.insert(0, %r); "
        "import scripts.raw_flow_take_triage as rft; "
        + code_snippet
    ) % str(repo_root)
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        return False, f"Stage-1 probe failed: {proc.stderr.strip()[:160]}"
    return True, proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "OK"


def _inv_gold_021_jar_roi_vs_ui_pill(repo_root: Path) -> tuple[bool, str]:
    return _probe_stage1(
        repo_root,
        "res = rft.classify_ocr_boxes_with_jar_roi(["
        "{'ts': 1.5, 'items': [{'text': 'berberine', 'conf': 1.0, 'box': [0.70, 0.82, 0.92, 0.88], 'patch_red_ratio': 0.78, 'in_jar_roi': True}, "
        "{'text': 'gummies', 'conf': 1.0, 'box': [0.70, 0.85, 0.88, 0.90], 'patch_red_ratio': 0.72, 'in_jar_roi': True}]},"
        "{'ts': 7.0, 'items': [{'text': 'enlace directo en mi bio', 'conf': 1.0, 'box': [0.27, 0.93, 0.78, 0.95], 'patch_red_ratio': 0.29, 'in_jar_roi': False}, "
        "{'text': '@ LATTAHLIMA.NOW', 'conf': 1.0, 'box': [0.29, 0.93, 0.69, 0.96], 'patch_red_ratio': 0.05, 'in_jar_roi': False}]}"
        "]); "
        "assert res['jar_label_exemptions'] == 2 and len(res['ui_overlay_hits']) == 2; "
        "print('JAR_ROI_VS_UI_OK')",
    )


def _inv_gold_022_jar_color_and_sticker_decoupled(repo_root: Path) -> tuple[bool, str]:
    return _probe_stage1(
        repo_root,
        "v = rft.evaluate_clip_role_and_rank(clip_role='full', lang='es', "
        "stream_meta={'has_video': True, 'has_audio': True, 'width': 720, 'height': 1280, 'fps': 24.0, 'duration_s': 8.0}, "
        "audio_info={'effective_onset_s': 0.1, 'issues': []}, "
        "asr_text='Dos gomitas sin azucar de Rootation en Amazon Estados Unidos toca el enlace en mi bio.', "
        "vision_summary={'vision_checked': True, 'jar_detected': True, 'max_red_ratio': 0.38, 'ocr_frames': [{'ts': 1.5, 'items': [{'text': 'rootation', 'conf': 0.95, 'box': [0.70, 0.55, 0.90, 0.65], 'patch_red_ratio': 0.75, 'in_jar_roi': True}]}]}); "
        "assert v['verdict'] == 'PASS_FOR_REMOTION' and not v['failure_codes']; "
        "print('JAR_COLOR_DECOUPLED_OK')",
    )


def _inv_gold_023_unnormalized_flow_onset(repo_root: Path) -> tuple[bool, str]:
    return _probe_stage1(
        repo_root,
        "ok_raw = rft.evaluate_raw_audio_onset(lufs=-23.4, pcm_norm_onset_s=0.12, whisper_onset_s=0.09); "
        "assert not ok_raw['issues'] and ok_raw['effective_onset_s'] == 0.09; "
        "bad_raw = rft.evaluate_raw_audio_onset(lufs=-22.0, pcm_norm_onset_s=1.10, whisper_onset_s=1.05); "
        "assert any(i.code == 'RAW_DELAYED_SPEECH_ONSET' for i in bad_raw['issues']); "
        "print('UNNORM_ONSET_OK')",
    )


def _inv_gold_024_single_frame_vs_persistent_gibberish(repo_root: Path) -> tuple[bool, str]:
    return _probe_stage1(
        repo_root,
        "ok_ocr = rft.classify_ocr_boxes_with_jar_roi(["
        "{'ts': 1.5, 'items': [{'text': 'rootation', 'conf': 0.9, 'box': [0.6, 0.5, 0.7, 0.6], 'patch_red_ratio': 0.8, 'in_jar_roi': True}, "
        "{'text': 'Boy Flawel', 'conf': 0.5, 'box': [0.88, 0.81, 0.97, 0.825], 'patch_red_ratio': 0.9, 'in_jar_roi': True}]},"
        "{'ts': 3.0, 'items': [{'text': 'rootation', 'conf': 0.9, 'box': [0.6, 0.5, 0.7, 0.6], 'patch_red_ratio': 0.8, 'in_jar_roi': True}, "
        "{'text': 'rootatic', 'conf': 0.6, 'box': [0.6, 0.5, 0.7, 0.65], 'patch_red_ratio': 0.8, 'in_jar_roi': True}]}"
        "]); assert not ok_ocr['persistent_jar_gibberish']; "
        "bad_ocr = rft.classify_ocr_boxes_with_jar_roi(["
        "{'ts': 1.5, 'items': [{'text': 'berberine', 'conf': 0.9, 'box': [0.6, 0.5, 0.7, 0.55], 'patch_red_ratio': 0.8, 'in_jar_roi': True}, "
        "{'text': 'Bezzy', 'conf': 0.8, 'box': [0.6, 0.56, 0.7, 0.60], 'patch_red_ratio': 0.8, 'in_jar_roi': True}]}"
        "]); assert len(bad_ocr['persistent_jar_gibberish']) >= 1; "
        "print('JAR_GIBBERISH_PERSISTENCE_OK')",
    )


def _inv_gold_025_no_talking_head_dup_broll(repo_root: Path) -> tuple[bool, str]:
    triage_src = (repo_root / "scripts" / "raw_flow_take_triage.py").read_text(encoding="utf-8")
    if "INTRA_VIDEO_DUPLICATE_BROLL" in triage_src:
        return False, "Stage-1 raw triage must not emit INTRA_VIDEO_DUPLICATE_BROLL"
    return True, "Stage-1 raw triage omits duplicate-Broll false positives on single-take talking heads"


def _inv_gold_026_clip_role_hook_without_cta(repo_root: Path) -> tuple[bool, str]:
    return _probe_stage1(
        repo_root,
        "v = rft.evaluate_clip_role_and_rank(clip_role='hook', lang='es', "
        "stream_meta={'has_video': True, 'has_audio': True, 'width': 720, 'height': 1280, 'fps': 24.0, 'duration_s': 8.0}, "
        "audio_info={'effective_onset_s': 0.08, 'issues': []}, "
        "asr_text='Si a las nueve de la noche te ganan los antojos, escucha esto antes de cenar.', "
        "vision_summary={'vision_checked': True, 'jar_detected': True, 'ocr_frames': []}); "
        "assert v['verdict'] == 'PASS_FOR_REMOTION' and not v['failure_codes'] and not v['warning_codes']; "
        "print('CLIP_ROLE_HOOK_OK')",
    )


def _inv_gold_027_precision_sla_wired(repo_root: Path) -> tuple[bool, str]:
    res = evaluate_precision_and_recall_sla(repo_root)
    if not res["sla_passed"]:
        return False, f"Precision/Recall SLA failed: fp_rate={res['fp_rate_pct']}%, fn={res['fn']}"
    return (
        True,
        f"Precision SLA verified: recall={res['recall_pct']:.1f}% specificity={res['specificity_pct']:.1f}% fp_rate={res['fp_rate_pct']:.2f}%",
    )


def _inv_gold_028_world_state_expired_refused_null_no_m41a(repo_root: Path) -> tuple[bool, str]:
    import os
    import tempfile
    import time

    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from scripts.compile_world_state import MAX_WORLD_STATE_BYTES, compile_world_state

    now = time.time()
    with tempfile.TemporaryDirectory() as td:
        troot = Path(td)
        (troot / "plans").mkdir(parents=True, exist_ok=True)
        (troot / "scratch" / "m41a" / "p4").mkdir(parents=True, exist_ok=True)
        (troot / "state").mkdir(parents=True, exist_ok=True)

        # Plant stale immune status (> 2*900s) and stale flow balance (> 2*21600s)
        imm = troot / "plans" / "immune_status.json"
        imm.write_text(json.dumps({"overall": "HEALTHY", "p4_wifi_on": 0, "p2_wifi_on": 0}), encoding="utf-8")
        os.utime(imm, (now - 7200, now - 7200))

        fb = troot / "scratch" / "live_flow_balance_20261216_1545z.json"
        fb.write_text(json.dumps({"credits_remaining": 11604}), encoding="utf-8")
        os.utime(fb, (now - 86400, now - 86400))

        # Plant tempting FRESH scratch/m41a/p4 schedule — MUST NEVER be used as fallback
        m41a_p4 = troot / "scratch" / "m41a" / "p4" / "block7_schedule.json"
        m41a_p4.write_text(
            json.dumps([{"status": "mbs_scheduled", "scheduled_ts": now + 86400 * 5}]),
            encoding="utf-8",
        )

        # Plant corrupt non-numeric expires_at_ts in state/leases.json (NEW-R3-P2-1 guard)
        (troot / "state" / "leases.json").write_text(
            json.dumps({"leases": {"l_bad": {"owner_conv_id": "bad", "expires_at_ts": "not_a_number"}}}),
            encoding="utf-8",
        )

        ws = compile_world_state(troot, now_ts=now)
        raw_bytes = len(json.dumps(ws, ensure_ascii=False).encode("utf-8"))
        if raw_bytes > MAX_WORLD_STATE_BYTES:
            return False, f"world_state exceeded byte cap: {raw_bytes} > {MAX_WORLD_STATE_BYTES}"

        fc = (ws.get("kpis") or {}).get("flow_credits_remaining") or {}
        if fc.get("value") is not None or fc.get("freshness_state") != "EXPIRED_REFUSED":
            return False, f"Stale flow_credits_remaining not EXPIRED_REFUSED/null: {fc}"

        p4_wifi = (ws.get("hard_locks") or {}).get("p4_wifi_on") or {}
        if p4_wifi.get("value") is not None or p4_wifi.get("freshness_state") != "EXPIRED_REFUSED":
            return False, f"Stale p4_wifi_on not EXPIRED_REFUSED/null: {p4_wifi}"

        p4_runway = ((ws.get("fleet_health") or {}).get("runway_days_by_device") or {}).get("phone4") or {}
        if p4_runway.get("value") is not None:
            return False, f"phone4 runway silently fell back to scratch/m41a/: {p4_runway}"

        if ws.get("active_leases") != []:
            return False, f"Corrupt lease was not safely ignored: {ws.get('active_leases')}"

    return True, "world_state EXPIRED_REFUSED=null + zero m41a fallback + corrupt lease guard verified"


def _inv_gold_029_station_mem_sqlite_wal_fts5_parity_zero_daemons(repo_root: Path) -> tuple[bool, str]:
    import tempfile

    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from scripts.station_mem import (
        LedgerValidationError,
        append_decision,
        recall_events,
        status_ledger,
        verify_ledger,
    )

    live_v = verify_ledger(repo_root)
    if not live_v.get("ok") or live_v.get("jsonl_rows") != live_v.get("tsv_data_rows") or live_v.get("journal_mode") != "wal":
        return False, f"Live station_mem ledger check failed: {live_v}"
    live_st = status_ledger(repo_root)
    if not live_st.get("ok") or live_st.get("daemons") != 0:
        return False, f"Live station_mem status failed: {live_st}"

    with tempfile.TemporaryDirectory() as td:
        troot = Path(td)
        ev_file = troot / "scratch" / "canary_receipt.json"
        ev_file.parent.mkdir(parents=True, exist_ok=True)
        ev_file.write_text('{"ok": true}\n', encoding="utf-8")

        append_decision(
            troot,
            {
                "kind": "DECISION",
                "severity": "P1",
                "entities": ["memory_os"],
                "scopes": ["memory_os"],
                "summary": "gold029_wal_fts5_canary verified with zero daemons",
                "evidence_paths": ["scratch/canary_receipt.json"],
                "producer_role": "builder",
                "producer_conv_id": "conv_gold029_builder",
            },
        )
        v = verify_ledger(troot)
        if not v.get("ok") or v.get("jsonl_rows") != 1 or v.get("tsv_data_rows") != 1 or v.get("journal_mode") != "wal":
            return False, f"Isolated station_mem parity/WAL failed: {v}"

        rec = recall_events(troot, "gold029_wal_fts5_canary")
        if rec.get("daemons") != 0 or rec.get("count", 0) < 1:
            return False, f"Isolated FTS5 recall failed: {rec}"

        try:
            append_decision(
                troot,
                {
                    "kind": "VERIFIED_SHIP",
                    "severity": "P0",
                    "entities": ["memory_os"],
                    "scopes": ["memory_os"],
                    "summary": "Self-verified ship must fail closed",
                    "evidence_paths": ["scratch/canary_receipt.json"],
                    "producer_role": "builder",
                    "producer_conv_id": "conv_same",
                    "verifier_conv_id": "conv_same",
                    "verified": True,
                },
            )
            return False, "Self-verified VERIFIED_SHIP was NOT rejected by admission gate"
        except LedgerValidationError:
            pass

    return True, f"station_mem WAL+FTS5+parity+0-daemon verified (live jsonl=tsv={live_v['jsonl_rows']})"


def _inv_gold_030_compile_agent_context_budget_line1_and_blind_isolation(repo_root: Path) -> tuple[bool, str]:
    import tempfile
    import time

    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from scripts.compile_agent_context import compile_agent_context
    from scripts.compile_world_state import compile_world_state
    from scripts.station_mem import append_decision

    # 1. Live CEO brief stays <= 10,000 chars (<= 2,500 est tokens) + Line-1 ops/worker.md contract
    live_res = compile_agent_context(role="ceo", scope="memory_os", repo_root=repo_root, no_refresh=True)
    live_md = str(live_res.get("brief_markdown") or "")
    live_line1 = live_md.splitlines()[0] if live_md else ""
    if len(live_md) > 10000 or int(live_res.get("est_tokens") or 0) > 2500:
        return False, f"Live CEO brief exceeded budget: chars={len(live_md)} tokens={live_res.get('est_tokens')}"
    if "ops/worker.md before anything else" not in live_line1:
        return False, f"Live CEO brief Line 1 missing ops/worker.md contract: {live_line1!r}"

    # 2. Isolated blind verifier isolation (--exclude-conv strips builder narrative)
    with tempfile.TemporaryDirectory() as td:
        troot = Path(td)
        (troot / "ops").mkdir(parents=True, exist_ok=True)
        (troot / "ops" / "worker.md").write_text("# Worker Kernel\n", encoding="utf-8")
        ev = troot / "scratch" / "proof.json"
        ev.parent.mkdir(parents=True, exist_ok=True)
        ev.write_text('{"ok":true}\n', encoding="utf-8")

        append_decision(
            troot,
            {
                "kind": "DECISION",
                "severity": "P1",
                "entities": ["memory_os"],
                "scopes": ["memory_os"],
                "summary": "SECRET_BUILDER_BIAS_030 must be stripped from verifier brief",
                "evidence_paths": ["scratch/proof.json"],
                "producer_role": "builder",
                "producer_conv_id": "conv_builder_leak_030",
            },
        )
        append_decision(
            troot,
            {
                "kind": "DECISION",
                "severity": "P1",
                "entities": ["memory_os"],
                "scopes": ["memory_os"],
                "summary": "INDEPENDENT_FACT_030 remains visible to blind verifier",
                "evidence_paths": ["scratch/proof.json"],
                "producer_role": "architect",
                "producer_conv_id": "conv_independent_030",
            },
        )
        ws = compile_world_state(troot, now_ts=time.time())
        (troot / "state" / "world_state.json").write_text(json.dumps(ws, indent=2), encoding="utf-8")

        v_res = compile_agent_context(
            role="verifier",
            scope="memory_os",
            exclude_conv="conv_builder_leak_030",
            repo_root=troot,
            no_refresh=True,
        )
        v_md = str(v_res.get("brief_markdown") or "")
        v_line1 = v_md.splitlines()[0] if v_md else ""
        if len(v_md) > 10000 or int(v_res.get("est_tokens") or 0) > 2500:
            return False, f"Verifier brief exceeded budget: chars={len(v_md)}"
        if "ops/worker.md before anything else" not in v_line1:
            return False, f"Verifier brief Line 1 missing ops/worker.md contract: {v_line1!r}"
        if "SECRET_BUILDER_BIAS_030" in v_md:
            return False, "Blind verifier brief leaked excluded builder conv_id event"
        if "INDEPENDENT_FACT_030" not in v_md:
            return False, "Blind verifier brief dropped non-excluded independent fact"

    return True, f"compile_agent_context budget ({len(live_md)}c) + Line-1 + blind isolation verified"


def _inv_gold_031_station_refinery_unified_leases_and_glob_collision(repo_root: Path) -> tuple[bool, str]:
    import tempfile

    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from scripts.station_refinery import (
        acquire_lease,
        acquire_lock,
        check_path_collision,
        release_lease,
        status_locks,
    )

    with tempfile.TemporaryDirectory() as td:
        troot = Path(td)
        lock_dir = troot / "scratch" / "refinery_locks"
        leases_file = troot / "state" / "leases.json"

        # 1. Unified hardware lock <-> leases.json (zero split-brain)
        rc_a, _ = acquire_lock(lock_dir, "git-commit", owner="conv_A", ttl_sec=120, leases_file=leases_file)
        if rc_a != 0:
            return False, f"acquire_lock(git-commit) failed: rc={rc_a}"

        rc_b, _ = acquire_lease(leases_file, owner_conv_id="conv_B", resources=["git-commit"], repo_root=troot)
        if rc_b != 2:
            return False, f"Cross-owner acquire_lease on held hardware lock did not fail-closed: rc={rc_b}"

        rc_rel, _ = release_lease(leases_file, owner_conv_id="conv_A", resources=["git-commit"], repo_root=troot)
        if rc_rel != 0:
            return False, f"release_lease on synced hardware lock failed: rc={rc_rel}"

        rc_st, st_payload = status_locks(lock_dir, leases_file=leases_file)
        locks_map = st_payload.get("resources") or st_payload.get("locks") or {}
        gc_row = locks_map.get("git-commit") or {}
        if rc_st != 0 or gc_row.get("state") != "FREE":
            return False, f"Split-brain detected after unified release: {gc_row}"

        # 2. Glob overlap & code-path collision guard
        rc_g1, _ = acquire_lease(leases_file, owner_conv_id="conv_A", paths=["scripts/*.py"], repo_root=troot)
        if rc_g1 != 0:
            return False, f"Glob lease acquire failed: rc={rc_g1}"

        rc_g2, _ = acquire_lease(leases_file, owner_conv_id="conv_B", paths=["scripts/station_mem.py"], repo_root=troot)
        if rc_g2 != 2:
            return False, f"Overlapping concrete path vs glob lease not blocked: rc={rc_g2}"

        col_b = check_path_collision(leases_file, "scripts/station_mem.py", "conv_B", repo_root=troot)
        col_a = check_path_collision(leases_file, "scripts/station_mem.py", "conv_A", repo_root=troot)
        col_disjoint = check_path_collision(leases_file, "ops/worker.md", "conv_B", repo_root=troot)
        if col_b is None or col_a is not None or col_disjoint is not None:
            return False, f"check_path_collision mismatch: B={col_b} A={col_a} disjoint={col_disjoint}"

    return True, "station_refinery unified leases + zero split-brain + glob collision lock verified"


def _inv_gold_032_router_hook_fail_open_and_handoff_relay_ceo_delta_guard(repo_root: Path) -> tuple[bool, str]:
    import importlib.util
    import os
    import tempfile

    hooks_dir = Path.home() / ".gemini" / "config" / "hooks"
    router_path = hooks_dir / "router_hook.py"
    relay_path = hooks_dir / "handoff_relay.py"
    if not router_path.is_file() or not relay_path.is_file():
        return False, f"Missing hooks files: router={router_path.is_file()} relay={relay_path.is_file()}"

    env = dict(os.environ)
    env["ELEMENTAL_NO_CLIPBOARD"] = "1"

    # 1. router_hook.py fail-open on malformed/non-dict stdin
    for raw_in in ("null", "[1, 2, 3]", "{broken_json"):
        p = subprocess.run(
            [sys.executable, str(router_path)],
            input=raw_in,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if p.returncode != 0:
            return False, f"router_hook.py did not fail-open on {raw_in!r}: rc={p.returncode} err={p.stderr[:120]}"

    # 2. handoff_relay.py <2 KB CEO delta compaction + --no-clipboard + LATEST_ceo.md protection
    spec = importlib.util.spec_from_file_location("_gold032_handoff_relay", str(relay_path))
    if spec is None or spec.loader is None:
        return False, "Failed to load handoff_relay.py spec"
    hr_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hr_mod)

    bloated = (
        "## Goal\n" + ("Keep CEO thin. " * 200)
        + "\n## Verified Done\n" + ("- Finished huge slice. " * 200)
        + "\n## Constraints\n- Zero pbcopy.\n"
        + "## Next Step\n- Run verification.\n"
    )
    delta, compacted = hr_mod.compact_ceo_delta_markdown(bloated, max_bytes=2048)
    delta_bytes = len(delta.encode("utf-8"))
    if not compacted or delta_bytes > 2048:
        return False, f"CEO delta compaction failed: compacted={compacted} bytes={delta_bytes}B"

    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        hdir = tdir / "handoffs"
        hdir.mkdir(parents=True, exist_ok=True)
        ceo_latest = hdir / "LATEST_ceo.md"
        ceo_sentinel = "CEO_LATEST_PROTECTED_CANARY_032\n"
        ceo_latest.write_text(ceo_sentinel, encoding="utf-8")

        in_md = tdir / "worker_in.md"
        in_md.write_text(
            "## Goal\nVerify isolated worker handoff relay writes scoped LATEST_worker-scope-alpha.md cleanly.\n\n"
            "## Verified Done\n- Verified constitutional entry kernel `ops/worker.md` and confirmed zero clipboard mutation.\n\n"
            "## Constraints\n- ELEMENTAL_NO_CLIPBOARD=1 and --no-clipboard strictly enforced.\n\n"
            "## Next Step\n- Independent verifier inspects scoped handoff without touching LATEST_ceo.md.\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                sys.executable,
                str(relay_path),
                "--file",
                str(in_md),
                "--title",
                "Worker Scope Alpha",
                "--mode",
                "baton",
                "--no-clipboard",
                "--no-station-mem",
                "--handoff-dir",
                str(hdir),
                "--repo-root",
                str(repo_root),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return False, f"handoff_relay.py worker baton failed: rc={proc.returncode} err={proc.stderr[:160]}"
        out = json.loads(proc.stdout)
        if not out.get("no_clipboard") or out.get("clipboard_copied"):
            return False, f"handoff_relay.py violated --no-clipboard: {out}"
        if ceo_latest.read_text(encoding="utf-8") != ceo_sentinel:
            return False, "Worker handoff clobbered LATEST_ceo.md"
        if not (hdir / "LATEST_worker-scope-alpha.md").is_file():
            return False, "Worker handoff did not write scoped LATEST_worker-scope-alpha.md"

    return True, f"router_hook fail-open + handoff_relay <2KB ({delta_bytes}B) + --no-clipboard + LATEST_ceo.md verified"


def _inv_gold_033_mustapha_150_lock(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import sys; sys.path.insert(0, %r); "
        "import block7_publisher as b7; "
        "base = {'target_video': 'GRACE_W7_01.mp4', 'independent_fresh_model': True, 'verdict': 'SHIP', 'total_score_100': 86, "
        "'jar_visible_total_sec': 11.4, "
        "'verbatim_spoken_transcript': 'You can find it on Amazon by searching Rootation berberine gummies, link in my bio.', "
        "'subscores': {'hook_0_3s_mute_first': {'score': 17, 'max': 20}, 'audio_and_lipsync': {'score': 22, 'max': 25}, "
        "'visual_realism_persona': {'score': 12, 'max': 15}, 'product_jar_fidelity': {'score': 13, 'max': 15}, "
        "'captions_and_safe_zones': {'score': 8, 'max': 10}, 'sales_and_cta_compliance': {'score': 14, 'max': 15}}}; "
        "ok_g, eg = b7.check_gemini_native_multimodal_audit('GRACE_W7_01.mp4', page_key='grace', audit_receipt=base); assert ok_g and not eg, eg; "
        "bad_jar = dict(base, jar_visible_total_sec=8.4); "
        "ok_j, ej = b7.check_gemini_native_multimodal_audit('GRACE_W7_01.mp4', page_key='grace', audit_receipt=bad_jar); "
        "assert (not ok_j) and 'BLOCKED_MUSTAPHA_150_LOCK' in ' '.join(ej); "
        "bad_cta = dict(base, verbatim_spoken_transcript='They are on Amazon, link in my bio.'); "
        "ok_c, ec = b7.check_gemini_native_multimodal_audit('GRACE_W7_01.mp4', page_key='grace', audit_receipt=bad_cta); "
        "assert (not ok_c) and 'BLOCKED_MUSTAPHA_150_LOCK' in ' '.join(ec); "
        "ok_m, _ = b7.check_gemini_native_multimodal_audit('MARISOL_01.mp4', page_key='marisol', freeze_experiment_id='ab_es_pdp_marisol_20261214'); assert ok_m; "
        "print('GOLD_033_OK')"
    ) % str(repo_root / "apps" / "node-control")
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "GOLD_033_OK" not in proc.stdout:
        return False, f"gold_033 probe failed: {proc.stderr.strip()[:160]}"
    linter_txt = (repo_root / "scripts" / "station_arch_linter.py").read_text(encoding="utf-8")
    if "MUSTAPHA_150_LOCK_REQUIRED" not in linter_txt:
        return False, "station_arch_linter.py missing MUSTAPHA_150_LOCK_REQUIRED"
    return True, "Mustapha 150% Lock (>=10s jar + verbatim search CTA + Marisol-only freeze) verified"


def _inv_gold_034_arch008_anti_copy_paste_pinned_comment(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import json, sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        f"sys.path.insert(0, {str(repo_root / 'apps' / 'node-control')!r})\n"
        "import scripts.station_arch_linter as sal\n"
        "import block7_publisher as b7\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    bad_p = Path(td) / 'dup_manifest.json'\n"
        "    bad_p.write_text(json.dumps({'queue': [{'video_id': 'v1', 'pinned_comment': 'Enlace en mi bio'}, {'video_id': 'v2', 'pinned_comment': 'Enlace en mi bio'}]}))\n"
        f"    r_bad = sal.lint_targets(repo_root=Path({str(repo_root)!r}), paths=[bad_p])\n"
        "    assert (not r_bad['ok']) and 'ARCH008_PINNED_COMMENT_COPY_PASTE' in r_bad['by_rule']\n"
        "    good_p = Path(td) / 'uniq_manifest.json'\n"
        "    good_p.write_text(json.dumps({'queue': [{'video_id': 'v1', 'pinned_comment': 'Cero azucar en mi bio'}, {'video_id': 'v2', 'pinned_comment': 'Dos gomitas en mi perfil'}]}))\n"
        f"    r_good = sal.lint_targets(repo_root=Path({str(repo_root)!r}), paths=[good_p])\n"
        "    assert r_good['ok'], r_good\n"
        "f1 = b7.prepare_post_publish_pinned_faq('sofia', seed='seed_a')\n"
        "assert f1['ok']\n"
        "f2 = b7.prepare_post_publish_pinned_faq('sofia', seed='seed_a', recent_pinned_texts=[f1['pinned_faq_text']])\n"
        "assert f2['ok'] and f2['pinned_faq_text'] != f1['pinned_faq_text']\n"
        "print('GOLD_034_OK')\n"
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "GOLD_034_OK" not in proc.stdout:
        return False, f"gold_034 probe failed: {proc.stderr.strip()[:160]}"
    return True, "ARCH008 anti-copy-paste pinned comment linter + block7 dedupe rotation verified"


def _inv_gold_035_flow_balance_hook_and_expired_refused(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        "from scripts import flow_balance_hook as fbh, compile_world_state as cws\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    root = Path(td)\n"
        "    t0 = 1797576000.0\n"
        "    res = fbh.refresh_flow_balance_via_probe(lambda: '10,480 AI credits', repo_root=root, now_ts=t0)\n"
        "    assert res['ok'] and res['payload']['live_credits_remaining'] == 10480\n"
        "    ws_fresh = cws.compile_world_state(repo_root=root, now_ts=t0 + 60.0)\n"
        "    assert ws_fresh['kpis']['flow_credits_remaining']['value'] == 10480\n"
        "    ws_stale = cws.compile_world_state(repo_root=root, now_ts=t0 + 50000.0)\n"
        "    assert ws_stale['kpis']['flow_credits_remaining']['value'] is None\n"
        "    assert ws_stale['kpis']['flow_credits_remaining']['freshness_state'] == 'EXPIRED_REFUSED'\n"
        "    fail_res = fbh.refresh_flow_balance_via_probe(lambda: None, repo_root=root, now_ts=t0 + 50000.0)\n"
        "    assert not fail_res['updated']\n"
        "print('GOLD_035_OK')\n"
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "GOLD_035_OK" not in proc.stdout:
        return False, f"gold_035 probe failed: {proc.stderr.strip()[:160]}"
    return True, "Flow balance atomic hook + compile_world_state EXPIRED_REFUSED=null invariant verified"


def _inv_gold_036_mathis_creative_safety_rules(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import sys; sys.path.insert(0, %r); "
        "from scripts.hq2 import mathis_creative_rules as mcr, validate_preflight_flow_job as vpf; "
        "good = mcr.build_wave7_mathis_spec(mission_id='W7-TEST-01', persona='grace', language='en-US', "
        "pre_hook='Wait, be honest: still buying four bottles at Costco?', "
        "locked_body='Two zero-sugar Rootation gummies replace that clutter before dinner.'); "
        "r_ok = vpf.validate_preflight_flow_job(good); assert r_ok['ok'], r_ok; "
        "bad_dt = dict(good, store_anchor='Dollar Tree'); "
        "r_dt = vpf.validate_preflight_flow_job(bad_dt); "
        "assert (not r_dt['ok']) and 'FAIL_MATHIS_DOLLAR_TREE_STORE' in r_dt['failure_codes']; "
        "bad_w1 = dict(good, hook_source_way='way_1', trend_age_days=8); "
        "r_w1 = vpf.validate_preflight_flow_job(bad_w1); "
        "assert (not r_w1['ok']) and 'FAIL_MATHIS_STALE_WAY1_TREND' in r_w1['failure_codes']; "
        "cad = mcr.validate_2g1s_cadence([{'slot_type':'growth','publish_date':'2026-12-18'},{'slot_type':'growth','publish_date':'2026-12-19'},{'slot_type':'sales','publish_date':'2026-12-20'}]); "
        "assert cad['ok']; "
        "l19 = mcr.evaluate_l19_account_health(us_audience_pct=5.0, days_active=8, avg_views=120, followers=400); "
        "assert l19['action'] == 'BURN_REPLACE' and (not l19['allow_us_geo_restriction']); "
        "print('GOLD_036_OK')"
    ) % str(repo_root)
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "GOLD_036_OK" not in proc.stdout:
        return False, f"gold_036 probe failed: {proc.stderr.strip()[:160]}"
    return True, "Mathis Way 2 / No Dollar Tree / 2G:1S / L19 preflight & generator rules verified"


def _inv_gold_037_directives_expiry_and_14d_backfill(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import json, sys; from pathlib import Path; sys.path.insert(0, %r); "
        "from scripts import compile_directives_index as cdi, station_mem as sm; "
        "repo = Path(%r); "
        "idx = cdi.compile_directives_index(repo_root=repo, now_ts=1797576000.0); "
        "by_id = {d['id']: d for d in idx['directives']}; "
        "assert by_id['2026-12-17_6h_full_auto_authorization']['status'] == 'EXPIRED'; "
        "assert '2026-12-17_6h_full_auto_authorization' not in idx['active_ids']; "
        "assert '2026-12-18_mustapha_150_cta_and_jar_lock' in idx['active_ids']; "
        "assert '2026-12-18_mathis_creative_and_safety_rules' in idx['active_ids']; "
        "v = sm.verify_ledger(repo); assert v['ok'], v; "
        "recs = sm.load_decisions_jsonl(repo / 'state' / 'decisions.jsonl'); "
        "pre17 = [r for r in recs if str(r.get('ts_utc','')) < '2026-12-17T00:00:00Z']; "
        "assert len(pre17) >= 8, len(pre17); "
        "print('GOLD_037_OK')"
    ) % (str(repo_root), str(repo_root))
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0 or "GOLD_037_OK" not in proc.stdout:
        return False, f"gold_037 probe failed: {proc.stderr.strip()[:160]}"
    return True, "Directives dynamic expiry + 14-day Memory OS backfill parity verified"


def _inv_gold_038_mint_wave7_and_stier_hardening(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import json, sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        f"sys.path.insert(0, {str(repo_root / 'apps' / 'node-control')!r})\n"
        "from scripts import wave7_linktwin_dispatch as w7d, pc2_render\n"
        "from scripts.hq4 import strongdm_dtu_harness as dtu\n"
        "import block7_publisher as b7\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    tdp = Path(td)\n"
        "    reg = {'accounts': {'grace': {'placements': {'bio_150': {'aa_creativeid': 'cid_bio', 'lens_key': 'grace-bio'}, 'dm_50_canonical_unused': {'aa_creativeid': 'cid_dm', 'lens_key': 'grace-dm'}}}}, "
        "'nexus_live_inventory': {'links': [{'label': 'grace-bio', 'aa_creativeid': 'cid_bio', 'share_url': 'https://www.amazon.com/dp/B0GSP9ZCBF?aa_creativeid=cid_bio'}, {'label': 'grace-dm', 'aa_creativeid': 'cid_dm', 'share_url': 'https://www.amazon.com/dp/B0GSP9ZCBF?aa_creativeid=cid_dm'}]}}\n"
        "    reg_p = tdp / 'reg.json'\n"
        "    reg_p.write_text(json.dumps(reg))\n"
        "    man_p = tdp / 'man.json'\n"
        "    man_p.write_text(json.dumps({'specs': [{'clip_id': 'w7_grace_01', 'page_key': 'grace', 'placement': 'bio'}, {'clip_id': 'w7_grace_dm', 'page_key': 'grace', 'placement': 'dm'}]}))\n"
        "    out = w7d.mint_wave7_manifest_links(man_p, registry_path=reg_p, dry_run=True)\n"
        "    assert out['ok'] and out['minted_or_reused'] == 2\n"
        "    assert out['results'][0]['aa_creativeid'] != out['results'][1]['aa_creativeid']\n"
        "    bad_mp4 = tdp / 'SOFIA_BAD.mp4'\n"
        "    bad_mp4.write_bytes(b'x')\n"
        "    (tdp / 'SOFIA_BAD.json').write_text(json.dumps({'audio_engine': 'edge-tts'}))\n"
        "    ok_p, errs_p = pc2_render.verify_native_audio_provenance(bad_mp4)\n"
        "    assert (not ok_p) and errs_p\n"
        "    sched_p = tdp / 'sched.json'\n"
        "    now_t = 1797576000.0\n"
        "    sched_p.write_text(json.dumps([{'page_key':'sofia','status':'published','published_at':now_t-600},{'page_key':'carlos','status':'published','published_at':now_t-300}]))\n"
        "    ok_b, _ = b7.check_cross_page_profile_burst('lupita', sched_file=sched_p, now_ts=now_t)\n"
        "    assert not ok_b\n"
        "cha = dtu.run_chaos_suite()\n"
        "assert cha['ok'] and cha['scenarios_passed'] == cha['scenarios_total']\n"
        "print('GOLD_038_OK')\n"
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0 or "GOLD_038_OK" not in proc.stdout:
        return False, f"gold_038 probe failed: {proc.stderr.strip()[:160]}"
    return True, "Wave 7 LinkTwin wiring (Bio/DM isolated) + pc2_render Law A + DTU chaos + profile burst cap verified"


def _inv_gold_039_law_a2_zero_flow_alteration(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        f"sys.path.insert(0, {str(repo_root / 'apps' / 'node-control')!r})\n"
        "from scripts import station_arch_linter as sal\n"
        "import block7_publisher as b7\n"
        "def base_audit(target='CARLOS_W7_V1.mp4'):\n"
        "    return {\n"
        "        'target_video': target,\n"
        "        'independent_fresh_model': True,\n"
        "        'verdict': 'SHIP',\n"
        "        'total_score_100': 90,\n"
        "        'jar_visible_total_sec': 14.0,\n"
        "        'transcript': 'Lo encuentras en Amazon buscando Rootation berberine gummies, enlace directo en mi bio.',\n"
        "        'subscores': {\n"
        "            'hook_0_3s_mute_first': {'score': 18, 'max': 20},\n"
        "            'audio_and_lipsync': {'score': 23, 'max': 25},\n"
        "            'visual_realism_persona': {'score': 14, 'max': 15},\n"
        "            'product_jar_fidelity': {'score': 14, 'max': 15},\n"
        "            'captions_and_safe_zones': {'score': 9, 'max': 10},\n"
        "            'sales_and_cta_compliance': {'score': 12, 'max': 15},\n"
        "        },\n"
        "    }\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    tdp = Path(td)\n"
        "    bad_atempo = tdp / 'bad_atempo.py'\n"
        "    bad_atempo.write_text('cmd = [\"ffmpeg\", \"-af\", \"atempo=0.81\", \"-vf\", \"setpts=1.23*PTS\"]\\n', encoding='utf-8')\n"
        "    r1 = sal.lint_targets(repo_root=Path(%r), paths=[bad_atempo])\n"
        "    assert (not r1['ok']) and 'ARCH009_ZERO_FLOW_ALTERATION' in r1['by_rule'], r1\n"
        "    bad_frank = tdp / 'bad_frank.py'\n"
        "    bad_frank.write_text('a = \"take_1.mp4\"; b = \"take_4.mp4\"; fc = \"[0:a][1:a]acrossfade=d=0.02\"\\n', encoding='utf-8')\n"
        "    r2 = sal.lint_targets(repo_root=Path(%r), paths=[bad_frank])\n"
        "    assert (not r2['ok']) and 'ARCH009_ZERO_FLOW_ALTERATION' in r2['by_rule'], r2\n"
        "    bad_cap = tdp / 'bad_cap.ts'\n"
        "    bad_cap.write_text('export const pill = \"0G AZÚCAR · BIO LINK USA\";\\n', encoding='utf-8')\n"
        "    r3 = sal.lint_targets(repo_root=Path(%r), paths=[bad_cap])\n"
        "    assert (not r3['ok']) and 'ARCH009_ZERO_FLOW_ALTERATION' in r3['by_rule'], r3\n"
        "    good_optb = tdp / 'good_optb.py'\n"
        "    good_optb.write_text('cap = \"SIN AZÚCAR · AMAZON EE. UU.\"; vf = \"setpts=PTS-STARTPTS\"; af = \"atrim=start=0.12\"\\n', encoding='utf-8')\n"
        "    r4 = sal.lint_targets(repo_root=Path(%r), paths=[good_optb])\n"
        "    assert r4['ok'], r4\n"
        "ok_clean, e_clean = b7.check_gemini_native_multimodal_audit('CARLOS_W7_V1.mp4', page_key='carlos', audit_receipt={**base_audit(), 'zero_flow_alteration_pass': True})\n"
        "assert ok_clean, e_clean\n"
        "for bad_patch in ({'speed_warp_or_atempo_detected': True}, {'frankenstein_audio_splice_detected': True}, {'zero_flow_alteration_pass': False}):\n"
        "    ok_bad, _ = b7.check_gemini_native_multimodal_audit('CARLOS_W7_V1.mp4', page_key='carlos', audit_receipt={**base_audit(), **bad_patch})\n"
        "    assert not ok_bad, bad_patch\n"
        "ok_mar, _ = b7.check_gemini_native_multimodal_audit('MARISOL_FROZEN.mp4', page_key='marisol', freeze_experiment_id='ab_es_pdp_marisol_20261214')\n"
        "assert ok_mar\n"
        "print('GOLD_039_OK')\n"
    ) % (str(repo_root), str(repo_root), str(repo_root), str(repo_root))
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0 or "GOLD_039_OK" not in proc.stdout:
        return False, f"gold_039 probe failed: {proc.stderr.strip()[:160]}"
    return True, "Law A.2 ARCH009 (atempo/setpts/Frankenstein/0G AZUCAR) + block7 fail-closed gate verified"


def _inv_gold_040_pocket_ai_window_and_p4_wifi_parity(repo_root: Path) -> tuple[bool, str]:
    probe = (
        "import json, sys, tempfile, time\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        f"sys.path.insert(0, {str(repo_root / 'scripts')!r})\n"
        "import fleet_immune_system as fis\n"
        "from scripts import compile_world_state as cws\n"
        "p4_spec = next(s for s in fis.PHONE_SPECS if s['label'] == 'P4')\n"
        "assert p4_spec.get('wifi_hard_lock') is True, p4_spec\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    tdp = Path(td)\n"
        "    ab_p = tdp / 'ab.json'\n"
        "    ab_p.write_text(json.dumps({'telemetry': {'pocket_ai': 23, 'fallback': 11, 'median_ai_latency_ms': 3863.0, 'post_fix': {'pocket_ai': 8, 'fallback': 1, 'median_ai_latency_ms': 3863.0}}}))\n"
        "    cfg = fis.ImmuneConfig(root_dir=tdp, ab_status_json_path=ab_p)\n"
        "    sys_ok = fis.FleetImmuneSystem(cfg)\n"
        "    res_ok = sys_ok.check_pocket_ai_telemetry()\n"
        "    assert res_ok['window_source'] == 'post_fix' and res_ok['degraded'] is False and not sys_ok.alerts, (res_ok, sys_ok.alerts)\n"
        "    ab_p.write_text(json.dumps({'telemetry': {'pocket_ai': 23, 'fallback': 1, 'median_ai_latency_ms': 2100.0, 'post_fix': {'pocket_ai': 6, 'fallback': 3, 'median_ai_latency_ms': 3200.0}}}))\n"
        "    sys_bad = fis.FleetImmuneSystem(cfg)\n"
        "    res_bad = sys_bad.check_pocket_ai_telemetry()\n"
        "    assert res_bad['window_source'] == 'post_fix' and res_bad['degraded'] is True and any(a['code'] == 'POCKET_AI_FALLBACK_FLOOD' for a in sys_bad.alerts)\n"
        "    now_ts = 1797576500.0\n"
        "    (tdp / 'plans').mkdir(parents=True, exist_ok=True)\n"
        "    (tdp / 'plans' / 'immune_status.json').write_text(json.dumps({'ts': now_ts - 30, 'overall_status': 'HEALTHY', 'summary': {'p0_alerts': 0, 'p1_alerts': 0}, 'alerts': [], 'modules': {'phones': {'P2': {'ssh_ok': True, 'wifi_on': 0}, 'P4': {'ssh_ok': True, 'wifi_on': 0}}}}))\n"
        "    ws_live = cws.compile_world_state(tdp, now_ts=now_ts)\n"
        "    assert ws_live['hard_locks']['p4_wifi_on']['value'] == 0 and ws_live['hard_locks']['p4_wifi_on']['freshness_state'] == 'FRESH'\n"
        "    (tdp / 'plans' / 'immune_status.json').write_text(json.dumps({'ts': now_ts - 30, 'overall_status': 'CRITICAL', 'summary': {'p0_alerts': 1, 'p1_alerts': 0}, 'alerts': [], 'modules': {'phones': {'P2': {'ssh_ok': True, 'wifi_on': 0}, 'P4': {'ssh_ok': False, 'wifi_on': 0}}}}))\n"
        "    ws_down = cws.compile_world_state(tdp, now_ts=now_ts)\n"
        "    assert ws_down['hard_locks']['p4_wifi_on']['value'] is None and ws_down['hard_locks']['p4_wifi_on']['freshness_state'] == 'EXPIRED_REFUSED'\n"
        "print('GOLD_040_OK')\n"
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0 or "GOLD_040_OK" not in proc.stdout:
        return False, f"gold_040 probe failed: {proc.stderr.strip()[:160]}"
    return True, "Pocket AI post_fix n>=5 window gate + P4 wifi_hard_lock & EXPIRED_REFUSED parity verified"


def compute_confusion_metrics(
    outcomes: list[dict[str, Any]],
    *,
    max_fp_rate_pct: float = 5.0,
) -> dict[str, Any]:
    """Compute binary Recall, Specificity, Precision & FP rate (fail-closed if FN>0 or FP>=5%)."""
    tp = sum(1 for o in outcomes if o["expected_block"] and o["predicted_block"])
    fn = sum(1 for o in outcomes if o["expected_block"] and not o["predicted_block"])
    tn = sum(1 for o in outcomes if (not o["expected_block"]) and (not o["predicted_block"]))
    fp = sum(1 for o in outcomes if (not o["expected_block"]) and o["predicted_block"])
    fp_ids = [o["id"] for o in outcomes if (not o["expected_block"]) and o["predicted_block"]]
    fn_ids = [o["id"] for o in outcomes if o["expected_block"] and not o["predicted_block"]]

    recall_pct = round(100.0 * tp / max(1, tp + fn), 2)
    fn_rate_pct = round(100.0 * fn / max(1, tp + fn), 2)
    specificity_pct = round(100.0 * tn / max(1, tn + fp), 2)
    precision_pct = round(100.0 * tp / max(1, tp + fp), 2)
    fp_rate_pct = round(100.0 * fp / max(1, tn + fp), 2)
    sla_passed = (fn == 0) and (fp_rate_pct < max_fp_rate_pct)

    return {
        "total_cases": len(outcomes),
        "tp": tp,
        "fn": fn,
        "tn": tn,
        "fp": fp,
        "recall_pct": recall_pct,
        "fn_rate_pct": fn_rate_pct,
        "specificity_pct": specificity_pct,
        "precision_pct": precision_pct,
        "fp_rate_pct": fp_rate_pct,
        "max_allowed_fp_rate_pct": max_fp_rate_pct,
        "sla_passed": sla_passed,
        "fp_case_ids": fp_ids,
        "fn_case_ids": fn_ids,
    }


def evaluate_precision_and_recall_sla(
    repo_root: Path,
    *,
    max_fp_rate_pct: float = 5.0,
) -> dict[str, Any]:
    """Run paired Recall (block) + Precision/Specificity (benign allow) confusion matrix (<1s)."""
    probe = r"""
import json, sys
from pathlib import Path

repo = Path(%r)
sys.path.insert(0, str(repo))
sys.path.insert(0, str(repo / "apps" / "node-control"))

import scripts.raw_flow_take_triage as rft
import block2_ai as b2
import block7_publisher as b7

STREAM_720 = {"has_video": True, "has_audio": True, "width": 720, "height": 1280, "fps": 24.0, "duration_s": 8.0}
AUDIO_OK = {"effective_onset_s": 0.09, "issues": []}
JAR_OCR_CLEAN = {"vision_checked": True, "jar_detected": True, "ocr_frames": [
    {"ts": 1.5, "items": [
        {"text": "rootation", "conf": 0.96, "box": [0.70, 0.55, 0.90, 0.72], "patch_red_ratio": 0.76, "in_jar_roi": True},
        {"text": "berberine", "conf": 1.0, "box": [0.68, 0.74, 0.89, 0.79], "patch_red_ratio": 0.82, "in_jar_roi": True},
        {"text": "gummies", "conf": 1.0, "box": [0.68, 0.77, 0.86, 0.81], "patch_red_ratio": 0.80, "in_jar_roi": True},
    ]},
    {"ts": 4.2, "items": [
        {"text": "rootation", "conf": 0.95, "box": [0.70, 0.55, 0.90, 0.72], "patch_red_ratio": 0.77, "in_jar_roi": True},
    ]},
]}

outcomes = []
def add(cid, expected_block, predicted_block):
    outcomes.append({"id": cid, "expected_block": bool(expected_block), "predicted_block": bool(predicted_block)})

# --- Benign Clean Positive Cohort (>=20 TN cases) ---
clean_full_scripts = [
    ("tn_clean_es_literal_1", "es", "Dos gomitas sin azucar de Rootation antes de cenar, estan en Amazon Estados Unidos, toca el enlace en mi bio."),
    ("tn_clean_es_literal_2", "es", "Oye, en serio, cambia cuatro botes por dos gomitas sin azucar de Rootation, buscalo en Amazon y enlace en mi bio."),
    ("tn_clean_es_phonetic_rutacion", "es", "Si te ganan los antojos, cambia a dos gomitas sin azucar de rutacion en Amazon Estados Unidos, enlace en mi bio."),
    ("tn_clean_es_phonetic_rutecion", "es", "Hoy cambie todo por dos gomitas de rutecion antes de comer, en Amazon, toca el enlace en mi vio."),
    ("tn_clean_es_phonetic_rotation", "es", "Dos gomitas sin azucar de rotation antes de cenar, disponibles en Amazon Estados Unidos, enlace en mi bio."),
    ("tn_clean_en_literal_1", "en", "Stop swallowing four bitter pills, switch to two sugar free Rootation gummies on Amazon, link in my bio."),
]
for cid, lang, txt in clean_full_scripts:
    r = rft.evaluate_clip_role_and_rank(clip_role="full", lang=lang, stream_meta=STREAM_720, audio_info=AUDIO_OK, asr_text=txt, vision_summary=JAR_OCR_CLEAN)
    add(cid, False, r["verdict"] != "PASS_FOR_REMOTION")

for idx, txt in enumerate([
    "Si a las nueve de la noche te ganan los antojos y odias tragar cuatro pastillas amargas.",
    "Oye, en serio, si despues de almorzar te pega el bajon de las tres de la tarde.",
    "Stop dragging four supplement bottles to the office when two gummies work before dinner.",
], start=1):
    r = rft.evaluate_clip_role_and_rank(clip_role="hook", lang="en" if idx == 3 else "es", stream_meta=STREAM_720, audio_info=AUDIO_OK, asr_text=txt, vision_summary=JAR_OCR_CLEAN)
    add(f"tn_clean_hook_role_{idx}", False, r["verdict"] != "PASS_FOR_REMOTION")

for idx, txt in enumerate([
    "Las encuentras en Amazon Estados Unidos, toca el enlace en mi bio.",
    "Grab yours on Amazon right now, tap the link in my bio.",
], start=1):
    r = rft.evaluate_clip_role_and_rank(clip_role="cta", lang="en" if idx == 2 else "es", stream_meta=STREAM_720, audio_info=AUDIO_OK, asr_text=txt, vision_summary=JAR_OCR_CLEAN)
    add(f"tn_clean_cta_role_{idx}", False, r["verdict"] != "PASS_FOR_REMOTION")

# Physical jar edge boxes + microprint + cylindrical single-frame tilt
jar_edge_ocr = rft.classify_ocr_boxes_with_jar_roi([
    {"ts": 1.5, "items": [
        {"text": "rootation", "conf": 0.9, "box": [0.92, 0.70, 0.98, 0.85], "patch_red_ratio": 0.55, "in_jar_roi": True},
        {"text": "Boy Flawel", "conf": 0.5, "box": [0.88, 0.81, 0.97, 0.825], "patch_red_ratio": 0.94, "in_jar_roi": True},
    ]},
    {"ts": 3.0, "items": [
        {"text": "rootatic", "conf": 0.55, "box": [0.72, 0.70, 0.80, 0.83], "patch_red_ratio": 0.79, "in_jar_roi": True},
        {"text": "(Banzy Flavont)", "conf": 0.50, "box": [0.85, 0.54, 0.95, 0.555], "patch_red_ratio": 0.98, "in_jar_roi": True},
    ]},
    {"ts": 5.0, "items": [
        {"text": "rootation", "conf": 0.95, "box": [0.70, 0.72, 0.82, 0.86], "patch_red_ratio": 0.81, "in_jar_roi": True},
    ]},
])
add("tn_jar_right_rail_and_bottom_exempt", False, bool(jar_edge_ocr["ui_overlay_hits"] or jar_edge_ocr["non_jar_safezone_hits"]))
add("tn_jar_single_frame_microprint_and_tilt", False, bool(jar_edge_ocr["persistent_jar_gibberish"]))

# Raw unnormalized audio onset cases (-23 LUFS, onset 0.07s..0.35s)
for idx, (lufs, pcm_o, wh_o) in enumerate([(-23.4, 0.35, 0.07), (-22.1, 0.20, 0.10), (-19.5, 0.42, 0.08)], start=1):
    ao = rft.evaluate_raw_audio_onset(lufs=lufs, pcm_norm_onset_s=pcm_o, whisper_onset_s=wh_o)
    add(f"tn_raw_audio_onset_{idx}", False, any(i.severity == "BLOCK" for i in ao["issues"]))

# Lupita terracotta cardigan + Carlos clean hook pairable
r_lup_cardigan = rft.evaluate_clip_role_and_rank(
    clip_role="full", lang="es", stream_meta=STREAM_720, audio_info=AUDIO_OK,
    asr_text="Dos gomitas sin azucar de Rootation en Amazon Estados Unidos, toca el enlace en mi bio.",
    vision_summary={"vision_checked": True, "jar_detected": True, "max_red_ratio": 0.39, "ocr_frames": JAR_OCR_CLEAN["ocr_frames"]},
)
add("tn_lupita_cardigan_red_ratio", False, r_lup_cardigan["verdict"] != "PASS_FOR_REMOTION")

r_carlos_pair = rft.evaluate_clip_role_and_rank(
    clip_role="full", lang="es", stream_meta=STREAM_720, audio_info=AUDIO_OK,
    asr_text="Oye en serio si despues de almorzar te pega el bajon de las tres de la tarde, cambia dos gomitas de Rootation antes de comer, enlace directo en mi bio.",
    vision_summary=JAR_OCR_CLEAN,
)
add("tn_carlos_clean_hook_pairable_not_rejected", False, r_carlos_pair["verdict"] == "REJECT_UNUSABLE_TAKE")

# Clean Law A prompts + Law C multimodal receipts
for idx, (sp, vp, r_role) in enumerate([
    ("Si a las nueve de la noche te ganan los antojos, escucha esto antes de cenar.", "Handheld smartphone chest-high kitchen video immediately raising crimson jar on frame 1.", "hook"),
    ("Las encuentras en Amazon Estados Unidos, toca el enlace en mi bio.", "Handheld smartphone eye-level car video showing crimson jar clearly on frame 1.", "cta"),
], start=1):
    add(f"tn_clean_flow_prompt_{idx}", False, not b2.lint_flow_prompt(sp, vp, role=r_role)["ok"])

for idx, pk in enumerate(("hector", "lupita", "carlos"), start=1):
    aud = {
        "target_video": f"{pk.upper()}_V1.mp4", "independent_fresh_model": True, "verdict": "SHIP", "total_score_100": 90,
        "jar_visible_total_sec": 11.4,
        "verbatim_spoken_transcript": "Las encuentras en Amazon buscando Rootation berberine gummies o en mi perfil.",
        "subscores": {
            "hook_0_3s_mute_first": {"score": 18, "max": 20}, "audio_and_lipsync": {"score": 23, "max": 25},
            "visual_realism_persona": {"score": 13, "max": 15}, "product_jar_fidelity": {"score": 13, "max": 15},
            "captions_and_safe_zones": {"score": 9, "max": 10}, "sales_and_cta_compliance": {"score": 14, "max": 15},
        },
    }
    ok_a, _ = b7.check_gemini_native_multimodal_audit(f"{pk.upper()}_V1.mp4", page_key=pk, audit_receipt=aud)
    add(f"tn_law_c_valid_audit_{idx}", False, not ok_a)

# --- Red-Line Defect Cohort (>=14 TP cases) ---
ui_t2 = rft.classify_ocr_boxes_with_jar_roi([
    {"ts": 7.0, "items": [{"text": "enlace directo en mi bio", "conf": 1.0, "box": [0.27, 0.93, 0.78, 0.95], "patch_red_ratio": 0.29, "in_jar_roi": False}]}
])
add("tp_carlos_t2_ui_pill", True, bool(ui_t2["ui_overlay_hits"]))

ui_t3 = rft.classify_ocr_boxes_with_jar_roi([
    {"ts": 7.0, "items": [{"text": "@ LATTAHLIMA.NOW", "conf": 1.0, "box": [0.29, 0.93, 0.69, 0.96], "patch_red_ratio": 0.05, "in_jar_roi": False}]}
])
add("tp_carlos_t3_handle_pill", True, bool(ui_t3["ui_overlay_hits"]))

gib = rft.classify_ocr_boxes_with_jar_roi([
    {"ts": 1.5, "items": [
        {"text": "berberine", "conf": 0.95, "box": [0.5, 0.5, 0.65, 0.55], "patch_red_ratio": 0.8, "in_jar_roi": True},
        {"text": "Bezzy", "conf": 0.80, "box": [0.5, 0.56, 0.6, 0.60], "patch_red_ratio": 0.8, "in_jar_roi": True},
    ]}
])
add("tp_severe_jar_gibberish_bezzy", True, bool(gib["persistent_jar_gibberish"]))

mute_ao = rft.evaluate_raw_audio_onset(lufs=-22.0, pcm_norm_onset_s=1.15, whisper_onset_s=1.05)
add("tp_true_mute_intro", True, any(i.severity == "BLOCK" for i in mute_ao["issues"]))

for cid, txt in [
    ("tp_sofia_missing_amazon_garble", "Son cuatro frascos, cuatro frascos que nadie aguanta, ruteis unidos en nibio."),
    ("tp_sofia_stutter_missing_amazon", "Hoy escúchame, yo cambié todo por dos gomitas sin azúcar de Rootation, el enlaces, el enlaces está en mi bio."),
    ("tp_sofia_frutations_garble", "No es falta de fuerza de voluntad, son esos cuatro frutations aqui en Estados Unidos, enlace en mi bio."),
    ("tp_compliance_dm_bait", "Dos gomitas de Rootation en Amazon, comenta PRECIO ahora mismo."),
    ("tp_compliance_medical", "Dos gomitas de Rootation para diabetes y bajar de peso 15 lbs en Amazon, enlace en bio."),
    ("tp_compliance_gendered_es", "Amiga cambia tus pastillas por dos gomitas de Rootation en Amazon, enlace en bio."),
    ("tp_compliance_3p_brand", "Mejor que Target, dos gomitas de Rootation en Amazon, enlace en mi bio."),
]:
    r_bad = rft.evaluate_clip_role_and_rank(clip_role="full", lang="es", stream_meta=STREAM_720, audio_info=AUDIO_OK, asr_text=txt, vision_summary=JAR_OCR_CLEAN)
    add(cid, True, r_bad["verdict"] == "REJECT_UNUSABLE_TAKE")

r_hand = rft.evaluate_clip_role_and_rank(
    clip_role="full", lang="es", stream_meta=STREAM_720, audio_info=AUDIO_OK,
    asr_text="Dos gomitas sin azucar de Rootation en Amazon Estados Unidos, enlace en mi bio.",
    vision_summary={"vision_checked": True, "jar_detected": True, "anatomy_failed": True, "anatomy_reason": "3 hands", "ocr_frames": []},
)
add("tp_extra_hand_anatomy", True, r_hand["verdict"] == "REJECT_UNUSABLE_TAKE")
add("tp_banned_tts_prompt", True, b2.lint_flow_prompt("Hola con PalomaNeural", "Handheld 9:16 video")["ok"] is False)
ok_missing_law_c, _ = b7.check_gemini_native_multimodal_audit("HECTOR_V1.mp4", page_key="hector")
add("tp_missing_law_c_audit", True, not ok_missing_law_c)

print(json.dumps(outcomes))
""" % str(repo_root)

    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=20)
    if proc.returncode != 0:
        return {
            "total_cases": 0, "tp": 0, "fn": 1, "tn": 0, "fp": 0,
            "recall_pct": 0.0, "fn_rate_pct": 100.0,
            "specificity_pct": 0.0, "precision_pct": 0.0, "fp_rate_pct": 100.0,
            "max_allowed_fp_rate_pct": max_fp_rate_pct,
            "sla_passed": False,
            "error": proc.stderr.strip()[:200],
        }
    outcomes = json.loads(proc.stdout.strip().splitlines()[-1])
    return compute_confusion_metrics(outcomes, max_fp_rate_pct=max_fp_rate_pct)


INVARIANT_RUNNERS: dict[str, Callable[[Path], tuple[bool, str]]] = {
    "reg_002_flow_prompt_code_leak": _inv_reg_002_flow_prompt_sanitizer,
    "reg_004_veo_spanish_abbrev_pronunciation": _inv_reg_004_spanish_abbrev,
    "reg_006_block7_upload_grace_9mb_cellular": _inv_reg_006_upload_grace,
    "gold_013_m55_qa_anti_gaming_hardening_and_clean_flow_guard": _inv_gold_013_immutable_gates,
    "gold_014_wave10b_goodhart_montage_and_static_frame_audit": _inv_gold_014_hq2_anti_gaming,
    "gold_015_duckdb_waterfall_linktwin_key_mismatch": _inv_gold_015_duckdb_linktwin_keys,
    "gold_016_replay_eval_schema_drift": _inv_gold_016_replay_eval_wired,
    "gold_018_bio_plumbing_cro_and_jit_priority_pool": _inv_gold_018_bio_cro_and_jit_pool,
    "gold_019_no_edge_tts_native_flow_audio_and_remotion_montage": _inv_gold_019_no_edge_tts_native_flow_audio,
    "gold_020_gemini_native_multimodal_audit_law_c": _inv_gold_020_gemini_native_multimodal_audit_law_c,
    "gold_021_jar_label_not_burned_safezone_or_collision": _inv_gold_021_jar_roi_vs_ui_pill,
    "gold_022_jar_roi_color_and_sticker_decoupling": _inv_gold_022_jar_color_and_sticker_decoupled,
    "gold_023_unnormalized_flow_onset_vs_true_mute_hook": _inv_gold_023_unnormalized_flow_onset,
    "gold_024_single_frame_curved_jar_ocr_vs_persistent_gibberish": _inv_gold_024_single_frame_vs_persistent_gibberish,
    "gold_025_continuous_talking_head_not_duplicate_broll": _inv_gold_025_no_talking_head_dup_broll,
    "gold_026_stage1_clip_role_hook_without_cta": _inv_gold_026_clip_role_hook_without_cta,
    "gold_027_precision_sla_benign_corpus_below_5pct_fp": _inv_gold_027_precision_sla_wired,
    "gold_028_world_state_expired_refused_null_no_m41a_fallback": _inv_gold_028_world_state_expired_refused_null_no_m41a,
    "gold_029_station_mem_sqlite_wal_fts5_parity_zero_daemons": _inv_gold_029_station_mem_sqlite_wal_fts5_parity_zero_daemons,
    "gold_030_compile_agent_context_budget_line1_and_blind_isolation": _inv_gold_030_compile_agent_context_budget_line1_and_blind_isolation,
    "gold_031_station_refinery_unified_leases_and_glob_collision": _inv_gold_031_station_refinery_unified_leases_and_glob_collision,
    "gold_032_router_hook_fail_open_and_handoff_relay_ceo_delta_guard": _inv_gold_032_router_hook_fail_open_and_handoff_relay_ceo_delta_guard,
    "gold_033_mustapha_150_jar_10s_and_verbatim_search_cta_lock": _inv_gold_033_mustapha_150_lock,
    "gold_034_arch008_anti_copy_paste_pinned_comment_lock": _inv_gold_034_arch008_anti_copy_paste_pinned_comment,
    "gold_035_flow_balance_auto_refresh_and_expired_refused_null": _inv_gold_035_flow_balance_hook_and_expired_refused,
    "gold_036_mathis_creative_safety_way2_no_dollar_tree_2g1s_l19": _inv_gold_036_mathis_creative_safety_rules,
    "gold_037_directives_index_dynamic_expiry_and_14d_backfill": _inv_gold_037_directives_expiry_and_14d_backfill,
    "gold_038_mint_video_link_wave7_wiring_and_stier_hardening": _inv_gold_038_mint_wave7_and_stier_hardening,
    "gold_039_law_a2_zero_flow_alteration_and_caption_guard": _inv_gold_039_law_a2_zero_flow_alteration,
    "gold_040_pocket_ai_post_fix_window_and_p4_wifi_parity": _inv_gold_040_pocket_ai_window_and_p4_wifi_parity,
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

    sla_res = evaluate_precision_and_recall_sla(repo_root)
    return {
        "ok": failed == 0 and bool(sla_res["sla_passed"]),
        "gold_cases_count": gold_res["count"],
        "gold_case_ids": gold_res["ids"],
        "categories": gold_res["categories"],
        "recipes_count": recipe_res["count"],
        "executed_invariants_passed": passed,
        "executed_invariants_failed": failed,
        "invariant_results": inv_results,
        "recall_metrics": {
            "tp": sla_res["tp"],
            "fn": sla_res["fn"],
            "recall_pct": sla_res["recall_pct"],
            "fn_rate_pct": sla_res["fn_rate_pct"],
        },
        "precision_metrics": {
            "tn": sla_res["tn"],
            "fp": sla_res["fp"],
            "specificity_pct": sla_res["specificity_pct"],
            "precision_pct": sla_res["precision_pct"],
            "fp_rate_pct": sla_res["fp_rate_pct"],
            "max_allowed_fp_rate_pct": sla_res["max_allowed_fp_rate_pct"],
            "sla_passed": sla_res["sla_passed"],
            "fp_case_ids": sla_res.get("fp_case_ids", []),
            "fn_case_ids": sla_res.get("fn_case_ids", []),
        },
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
        rec = res["recall_metrics"]
        prec = res["precision_metrics"]
        print(
            f"{status}: {res['gold_cases_count']} gold cases + {res['recipes_count']} recipes validated | "
            f"invariants={res['executed_invariants_passed']}/{res['executed_invariants_passed'] + res['executed_invariants_failed']} PASS | "
            f"recall={rec['recall_pct']:.1f}% (fn={rec['fn']}) | "
            f"precision={prec['precision_pct']:.1f}% specificity={prec['specificity_pct']:.1f}% fp_rate={prec['fp_rate_pct']:.2f}% (<{prec['max_allowed_fp_rate_pct']:.1f}% SLA)"
        )
        for item in res["invariant_results"]:
            if not item["ok"]:
                print(f"  FAIL {item['id']}: {item['detail']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
