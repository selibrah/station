"""Wave 1D unit tests: CEO Law A.2 (ZERO_FLOW_ALTERATION) + Pocket AI post_fix window + P4 wifi_on parity."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
if str(REPO_ROOT / "apps" / "node-control") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "apps" / "node-control"))

import block7_publisher as b7  # noqa: E402
import fleet_immune_system as fis  # noqa: E402
from scripts import compile_directives_index as cdi  # noqa: E402
from scripts import compile_world_state as cws  # noqa: E402
from scripts import station_arch_linter as sal  # noqa: E402


def _valid_law_c_audit(target_video: str = "CARLOS_W7_OPTB_01.mp4", **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "target_video": target_video,
        "independent_fresh_model": True,
        "verdict": "SHIP",
        "total_score_100": 92,
        "jar_visible_total_sec": 14.0,
        "transcript": "Lo encuentras en Amazon buscando Rootation berberine gummies, enlace directo en mi bio.",
        "zero_flow_alteration_pass": True,
        "speed_warp_or_atempo_detected": False,
        "frankenstein_audio_splice_detected": False,
        "subscores": {
            "hook_0_3s_mute_first": {"score": 19, "max": 20},
            "audio_and_lipsync": {"score": 24, "max": 25},
            "visual_realism_persona": {"score": 14, "max": 15},
            "product_jar_fidelity": {"score": 14, "max": 15},
            "captions_and_safe_zones": {"score": 9, "max": 10},
            "sales_and_cta_compliance": {"score": 12, "max": 15},
        },
    }
    base.update(overrides)
    return base


# ── 1. ARCH009_ZERO_FLOW_ALTERATION (station_arch_linter.py) ─────────────────


def test_arch009_blocks_atempo_setpts_frankenstein_and_0g_azucar(tmp_path: Path) -> None:
    atempo_py = tmp_path / "wave7_grace_warp.py"
    atempo_py.write_text('HOOK_TEMPO = 0.81\ncmd = ["ffmpeg", "-af", "atempo=0.81"]\n', encoding="utf-8")
    r_at = sal.lint_targets(repo_root=REPO_ROOT, paths=[atempo_py])
    assert not r_at["ok"]
    assert "ARCH009_ZERO_FLOW_ALTERATION" in r_at["by_rule"]

    dyn_atempo = tmp_path / "wave7_dyn_atempo.py"
    dyn_atempo.write_text('cmd = ["ffmpeg", "-af", f"atempo={HOOK_TEMPO:.4f}"]\n', encoding="utf-8")
    r_dyn = sal.lint_targets(repo_root=REPO_ROOT, paths=[dyn_atempo])
    assert not r_dyn["ok"]
    assert "ARCH009_ZERO_FLOW_ALTERATION" in r_dyn["by_rule"]

    setpts_py = tmp_path / "wave7_setpts.py"
    setpts_py.write_text('vf = "setpts=1.234568*PTS,fps=30"\n', encoding="utf-8")
    r_sp = sal.lint_targets(repo_root=REPO_ROOT, paths=[setpts_py])
    assert not r_sp["ok"]
    assert "ARCH009_ZERO_FLOW_ALTERATION" in r_sp["by_rule"]

    frank_py = tmp_path / "wave7_frankenstein.py"
    frank_py.write_text(
        'TAKE1 = "raw/take_1.mp4"\n'
        'TAKE4 = "raw/take_4.mp4"\n'
        'fc = "[0:a]atrim=6.12:7.97[a1];[1:a]atrim=0.20:1.60[a2];[a1][a2]acrossfade=d=0.02[aout]"\n',
        encoding="utf-8",
    )
    r_fr = sal.lint_targets(repo_root=REPO_ROOT, paths=[frank_py])
    assert not r_fr["ok"]
    assert "ARCH009_ZERO_FLOW_ALTERATION" in r_fr["by_rule"]

    typo_tsx = tmp_path / "Wave7Overlay.tsx"
    typo_tsx.write_text('export const BADGE = "0G AZÚCAR · BIO LINK USA";\n', encoding="utf-8")
    r_cap = sal.lint_targets(repo_root=REPO_ROOT, paths=[typo_tsx])
    assert not r_cap["ok"]
    assert "ARCH009_ZERO_FLOW_ALTERATION" in r_cap["by_rule"]

    bad_json = tmp_path / "wave7_audit_fail.json"
    bad_json.write_text(
        json.dumps({"speed_warp_or_atempo_detected": True, "zero_flow_alteration_pass": False}),
        encoding="utf-8",
    )
    r_js = sal.lint_targets(repo_root=REPO_ROOT, paths=[bad_json])
    assert not r_js["ok"]
    assert "ARCH009_ZERO_FLOW_ALTERATION" in r_js["by_rule"]


def test_arch009_catches_historical_grace_v3_culprit_script() -> None:
    grace_script = REPO_ROOT / "scratch" / "grace_v3_work" / "build_grace_v3_assets.py"
    if not grace_script.is_file():
        pytest.skip("historical grace_v3_work script not present")
    res = sal.lint_targets(repo_root=REPO_ROOT, paths=[grace_script])
    assert not res["ok"]
    assert res["by_rule"].get("ARCH009_ZERO_FLOW_ALTERATION", 0) >= 3


def test_arch009_allows_clean_option_b_3clip_100pct_flow_puzzle(tmp_path: Path) -> None:
    clean_py = tmp_path / "build_wave7_option_b_puzzle.py"
    clean_py.write_text(
        'CLIP_A = "prehook_A_100x.mp4"\n'
        'CLIP_B = "body_B_100x.mp4"\n'
        'CLIP_C = "cta_C_100x.mp4"\n'
        'BADGE_ES = "SIN AZÚCAR · AMAZON EE. UU."\n'
        'BADGE_EN = "ZERO SUGAR · AMAZON USA"\n'
        'VF = "setpts=PTS-STARTPTS,fps=30,scale=1080:1920"\n'
        'AF = "atrim=start=0.14,asetpts=PTS-STARTPTS,loudnorm=I=-14:TP=-1.0:LRA=7"\n',
        encoding="utf-8",
    )
    res = sal.lint_targets(repo_root=REPO_ROOT, paths=[clean_py])
    assert res["ok"], res["violations"]


# ── 2. block7_publisher Law A.2 fail-closed enforcement ──────────────────────


@pytest.mark.parametrize(
    "bad_override",
    [
        {"speed_warp_or_atempo_detected": True},
        {"frankenstein_audio_splice_detected": True},
        {"zero_flow_alteration_pass": False},
        {"atempo": 0.81},
        {"setpts_factor": 1.25},
        {"law_a2": {"speed_warp_or_atempo_detected": True}},
        {"law_a2": {"zero_flow_alteration_pass": False}},
        {"mute_hook_banner": "VOLTEA LA ETIQUETA · 0G AZÚCAR"},
    ],
)
def test_block7_rejects_law_a2_violations(bad_override: dict[str, Any]) -> None:
    audit = _valid_law_c_audit(**bad_override)
    ok, errs = b7.check_gemini_native_multimodal_audit(
        "CARLOS_W7_OPTB_01.mp4",
        page_key="carlos",
        audit_receipt=audit,
    )
    assert not ok
    assert any("BLOCKED_LAW_A2_ZERO_FLOW_ALTERATION" in e or "speed_warp_or_atempo_detected" in e or "frankenstein_audio_splice_detected" in e for e in errs), errs


def test_block7_passes_clean_law_a2_and_marisol_grandfather_only() -> None:
    ok_clean, errs_clean = b7.check_gemini_native_multimodal_audit(
        "CARLOS_W7_OPTB_01.mp4",
        page_key="carlos",
        audit_receipt=_valid_law_c_audit(),
    )
    assert ok_clean, errs_clean

    # Grandfathered Marisol freeze allowed ONLY for Marisol
    ok_mar, errs_mar = b7.check_gemini_native_multimodal_audit(
        "MARISOL_FROZEN_V1.mp4",
        page_key="marisol",
        freeze_experiment_id="ab_es_pdp_marisol_20261214",
    )
    assert ok_mar, errs_mar

    # Non-Marisol attempting Marisol freeze ID MUST be rejected
    ok_spoof, _ = b7.check_law_a2_zero_flow_alteration(
        _valid_law_c_audit(zero_flow_alteration_pass=False),
        filename="CARLOS_W7_OPTB_01.mp4",
        page_key="carlos",
        freeze_experiment_id="ab_es_pdp_marisol_20261214",
    )
    assert not ok_spoof


# ── 3. Pocket AI post_fix n>=5 window gate (fleet_immune_system.py) ──────────


def test_pocket_ai_post_fix_passes_1_of_9_and_fails_3_of_9(tmp_path: Path) -> None:
    ab_path = tmp_path / "ab_hormozi_voss_status.json"

    # Case A: PASS (1/9 = 11.1% <= 25%, 3863ms <= 5000ms) despite stale all-time 11/34 = 32.4%
    ab_path.write_text(
        json.dumps(
            {
                "telemetry": {
                    "pocket_ai": 23,
                    "fallback": 11,
                    "median_ai_latency_ms": 3863.0,
                    "rolling_24h": {"pocket_ai": 6, "fallback": 1, "median_ai_latency_ms": 3863.0},
                    "post_fix": {"pocket_ai": 8, "fallback": 1, "median_ai_latency_ms": 3863.0},
                }
            }
        ),
        encoding="utf-8",
    )
    cfg = fis.ImmuneConfig(root_dir=tmp_path, ab_status_json_path=ab_path)
    imm_pass = fis.FleetImmuneSystem(cfg)
    res_pass = imm_pass.check_pocket_ai_telemetry()
    assert res_pass["window_source"] == "post_fix"
    assert res_pass["fallback_count"] == 1
    assert res_pass["pocket_ai_count"] == 8
    assert res_pass["fallback_pct"] == pytest.approx(11.11, abs=0.05)
    assert res_pass["degraded"] is False
    assert not any(a["code"] == "POCKET_AI_FALLBACK_FLOOD" for a in imm_pass.alerts)

    # Case B: FAIL CLOSED (3/9 = 33.3% > 25%) even when all-time looks healthy
    ab_path.write_text(
        json.dumps(
            {
                "telemetry": {
                    "pocket_ai": 50,
                    "fallback": 2,
                    "median_ai_latency_ms": 2000.0,
                    "post_fix": {"pocket_ai": 6, "fallback": 3, "median_ai_latency_ms": 3200.0},
                }
            }
        ),
        encoding="utf-8",
    )
    imm_fail = fis.FleetImmuneSystem(cfg)
    res_fail = imm_fail.check_pocket_ai_telemetry()
    assert res_fail["window_source"] == "post_fix"
    assert res_fail["fallback_pct"] == pytest.approx(33.33, abs=0.05)
    assert res_fail["degraded"] is True
    assert any(a["severity"] == "P0" and a["code"] == "POCKET_AI_FALLBACK_FLOOD" for a in imm_fail.alerts)

    # Case C: FAIL CLOSED on latency > 5000ms in post_fix
    ab_path.write_text(
        json.dumps(
            {
                "telemetry": {
                    "pocket_ai": 50,
                    "fallback": 0,
                    "median_ai_latency_ms": 2000.0,
                    "post_fix": {"pocket_ai": 8, "fallback": 1, "median_ai_latency_ms": 5800.0},
                }
            }
        ),
        encoding="utf-8",
    )
    imm_lat = fis.FleetImmuneSystem(cfg)
    res_lat = imm_lat.check_pocket_ai_telemetry()
    assert res_lat["window_source"] == "post_fix"
    assert res_lat["degraded"] is True
    assert any(a["severity"] == "P0" and a["code"] == "POCKET_AI_FALLBACK_FLOOD" for a in imm_lat.alerts)


# ── 4. P4 wifi_hard_lock & compile_world_state.py EXPIRED_REFUSED parity ─────


def test_fleet_immune_probes_p4_wifi_on_and_alerts_p4_wifi_breach(tmp_path: Path) -> None:
    p4_spec = next(s for s in fis.PHONE_SPECS if s["label"] == "P4")
    assert p4_spec["wifi_hard_lock"] is True

    def _make_runner(p4_wifi_val: str):
        def _fake_run(cmd: list[str], *, input_text: str | None = None, timeout: int = 15) -> subprocess.CompletedProcess[str]:
            if cmd[:2] == ["adb", "devices"]:
                return subprocess.CompletedProcess(
                    cmd, 0, stdout="List of devices attached\nXOPBNJS4LZNB6LIV\tdevice\n1575037617061741\tdevice\n", stderr=""
                )
            if cmd[0] == "adb" and "wifi_on" in cmd:
                val = p4_wifi_val if "1575037617061741" in cmd else "0"
                return subprocess.CompletedProcess(cmd, 0, stdout=f"{val}\n", stderr="")
            if cmd[0] == "ssh":
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps({"ssh_ok": True, "nc": True, "ai": True, "gv": True, "gv_version": "3.1.7"}) + "\n", stderr=""
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return _fake_run

    cfg = fis.ImmuneConfig(root_dir=tmp_path, ssh_state_path=tmp_path / "ssh_state.json")
    sys_ok = fis.FleetImmuneSystem(cfg, run_cmd=_make_runner("0"), sleep_fn=lambda _: None)
    phones_ok = sys_ok.check_and_heal_phones(dry_run=True)
    assert phones_ok["P4"]["wifi_on"] == 0
    assert not any(a["code"] == "P4_WIFI_BREACH" for a in sys_ok.alerts)

    sys_breach = fis.FleetImmuneSystem(cfg, run_cmd=_make_runner("1"), sleep_fn=lambda _: None)
    phones_breach = sys_breach.check_and_heal_phones(dry_run=True)
    assert phones_breach["P4"]["wifi_on"] == 1
    assert any(a["severity"] == "P0" and a["component"] == "P4" and a["code"] == "P4_WIFI_BREACH" for a in sys_breach.alerts)


def test_compile_world_state_p4_wifi_live_and_expired_refused(tmp_path: Path) -> None:
    now_ts = 1797576600.0
    plans = tmp_path / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    imm_p = plans / "immune_status.json"

    # 1. Live reachable P4 with wifi_on == 0 -> FRESH, value=0
    imm_p.write_text(
        json.dumps(
            {
                "ts": now_ts - 60,
                "overall_status": "HEALTHY",
                "summary": {"p0_alerts": 0, "p1_alerts": 0},
                "alerts": [],
                "modules": {"phones": {"P2": {"ssh_ok": True, "wifi_on": 0}, "P4": {"ssh_ok": True, "wifi_on": 0}}},
            }
        ),
        encoding="utf-8",
    )
    ws_live = cws.compile_world_state(tmp_path, now_ts=now_ts)
    assert ws_live["hard_locks"]["p4_wifi_on"]["value"] == 0
    assert ws_live["hard_locks"]["p4_wifi_on"]["freshness_state"] == "FRESH"
    assert "hard_locks.p4_wifi_on" not in ws_live["expired_refused_fields"]

    # 2. Reachable P4 with wifi_on_adb == 0 -> FRESH, value=0
    imm_p.write_text(
        json.dumps(
            {
                "ts": now_ts - 60,
                "overall_status": "HEALTHY",
                "summary": {"p0_alerts": 0, "p1_alerts": 0},
                "alerts": [],
                "modules": {"phones": {"P2": {"ssh_ok": True, "wifi_on": 0}, "P4": {"ssh_ok": True, "wifi_on_adb": 0}}},
            }
        ),
        encoding="utf-8",
    )
    ws_adb = cws.compile_world_state(tmp_path, now_ts=now_ts)
    assert ws_adb["hard_locks"]["p4_wifi_on"]["value"] == 0
    assert ws_adb["hard_locks"]["p4_wifi_on"]["freshness_state"] == "FRESH"

    # 3. Unreachable P4 (ssh_ok=False) -> EXPIRED_REFUSED, value=None
    imm_p.write_text(
        json.dumps(
            {
                "ts": now_ts - 60,
                "overall_status": "CRITICAL",
                "summary": {"p0_alerts": 1, "p1_alerts": 0},
                "alerts": [],
                "modules": {"phones": {"P2": {"ssh_ok": True, "wifi_on": 0}, "P4": {"ssh_ok": False, "wifi_on": 0}}},
            }
        ),
        encoding="utf-8",
    )
    ws_down = cws.compile_world_state(tmp_path, now_ts=now_ts)
    assert ws_down["hard_locks"]["p4_wifi_on"]["value"] is None
    assert ws_down["hard_locks"]["p4_wifi_on"]["freshness_state"] == "EXPIRED_REFUSED"
    assert "hard_locks.p4_wifi_on" in ws_down["expired_refused_fields"]

    # 4. Stale immune_status (>2x MAX_AGE_IMMUNE_S) -> EXPIRED_REFUSED, value=None (gold_028)
    imm_p.write_text(
        json.dumps(
            {
                "ts": now_ts - 3600,
                "overall_status": "HEALTHY",
                "summary": {"p0_alerts": 0, "p1_alerts": 0},
                "alerts": [],
                "modules": {"phones": {"P2": {"ssh_ok": True, "wifi_on": 0}, "P4": {"ssh_ok": True, "wifi_on": 0}}},
            }
        ),
        encoding="utf-8",
    )
    ws_stale = cws.compile_world_state(tmp_path, now_ts=now_ts)
    assert ws_stale["hard_locks"]["p4_wifi_on"]["value"] is None
    assert ws_stale["hard_locks"]["p4_wifi_on"]["freshness_state"] == "EXPIRED_REFUSED"


def test_directives_index_includes_law_a2_directive_active() -> None:
    idx = cdi.compile_directives_index(repo_root=REPO_ROOT, now_ts=1797576600.0)
    assert "2026-12-18_zero_flow_alteration_and_modular_3clip_puzzle_law" in idx["active_ids"]
