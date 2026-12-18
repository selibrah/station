#!/usr/bin/env python3
"""Wave 1C Structural Hardening, Memory OS Backfill & Pipeline Wiring Tests (G-01, G-06, G-10, G-14, G-16, G-17)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
NODE_CONTROL = REPO_ROOT / "apps" / "node-control"
if str(NODE_CONTROL) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL))

import block7_publisher  # noqa: E402
from scripts import (  # noqa: E402
    compile_directives_index as cdi,
    compile_world_state as cws,
    flow_balance_hook as fbh,
    mint_video_link as mvl,
    mint_video_linktwin as mvlt,
    pc2_render,
    station_arch_linter as sal,
    station_mem as sm,
    wave7_linktwin_dispatch as w7d,
)
from scripts.hq2 import mathis_creative_rules as mcr, validate_preflight_flow_job as vpf  # noqa: E402
from scripts.hq4 import strongdm_dtu_harness as dtu  # noqa: E402
from scripts.hq6 import immune_actuators  # noqa: E402


def _make_ship_audit(
    *,
    target_video: str = "GRACE_W7_01.mp4",
    jar_sec: float = 11.4,
    transcript: str = "You can find it on Amazon by searching Rootation berberine gummies, link in my bio.",
) -> dict:
    return {
        "audit_id": "test_wave1c_audit_01",
        "audited_at_utc": "2026-12-18T06:40:00Z",
        "auditor": "independent-zero-trust-gemini-multimodal-verifier",
        "independent_fresh_model": True,
        "target_video": target_video,
        "total_score_100": 86,
        "verdict": "SHIP",
        "jar_visible_total_sec": jar_sec,
        "verbatim_spoken_transcript": transcript,
        "subscores": {
            "hook_0_3s_mute_first": {"score": 17, "max": 20, "rationale": "Strong L20 opening motion."},
            "audio_and_lipsync": {"score": 22, "max": 25, "rationale": "100% native Google Flow voice (zero robot TTS)."},
            "visual_realism_persona": {"score": 12, "max": 15, "rationale": "Natural lighting."},
            "product_jar_fidelity": {"score": 13, "max": 15, "rationale": f"Jar cleanly visible across {jar_sec}s."},
            "captions_and_safe_zones": {"score": 8, "max": 10, "rationale": "Inside safe zone."},
            "sales_and_cta_compliance": {"score": 14, "max": 15, "rationale": "Mustapha 150% verbatim Amazon search CTA."},
        },
        "remaining_flaws": [],
    }


# ---------------------------------------------------------------------------
# G-01: Mustapha 150% Structural Lock (Block7 + Linter + Marisol Freeze Only)
# ---------------------------------------------------------------------------

def test_g01_mustapha_150_lock_en_es_pass_and_fail_closed_cases() -> None:
    # EN compliant -> PASS
    ok_en, errs_en = block7_publisher.check_gemini_native_multimodal_audit(
        "GRACE_W7_01.mp4", page_key="grace", audit_receipt=_make_ship_audit()
    )
    assert ok_en and not errs_en

    # ES compliant -> PASS
    es_audit = _make_ship_audit(
        target_video="ELENA_W7_01.mp4",
        jar_sec=10.5,
        transcript="Lo encuentras en Amazon buscando Rootation berberine gummies, enlace en mi bio.",
    )
    ok_es, errs_es = block7_publisher.check_gemini_native_multimodal_audit(
        "ELENA_W7_01.mp4", page_key="elena", audit_receipt=es_audit
    )
    assert ok_es and not errs_es

    # <10.0s jar visibility -> FAIL CLOSED
    ok_jar, errs_jar = block7_publisher.check_gemini_native_multimodal_audit(
        "GRACE_W7_01.mp4", page_key="grace", audit_receipt=_make_ship_audit(jar_sec=8.9)
    )
    assert not ok_jar
    assert any("BLOCKED_MUSTAPHA_150_LOCK" in e for e in errs_jar)

    # Missing verbatim Amazon search CTA -> FAIL CLOSED
    ok_cta, errs_cta = block7_publisher.check_gemini_native_multimodal_audit(
        "GRACE_W7_01.mp4",
        page_key="grace",
        audit_receipt=_make_ship_audit(transcript="They are on Amazon, link is in my bio."),
    )
    assert not ok_cta
    assert any("BLOCKED_MUSTAPHA_150_LOCK" in e for e in errs_cta)

    # Missing jar_visible_total_sec entirely -> FAIL CLOSED
    no_jar = _make_ship_audit()
    del no_jar["jar_visible_total_sec"]
    no_jar["subscores"]["product_jar_fidelity"]["rationale"] = "Jar visible cleanly."
    ok_nj, errs_nj = block7_publisher.check_gemini_native_multimodal_audit(
        "GRACE_W7_01.mp4", page_key="grace", audit_receipt=no_jar
    )
    assert not ok_nj
    assert any("BLOCKED_MUSTAPHA_150_LOCK" in e for e in errs_nj)

    # Grandfathered freeze ONLY for Marisol (anti-spoof rejects non-Marisol)
    ok_mar, _ = block7_publisher.check_gemini_native_multimodal_audit(
        "MARISOL_PDP_01.mp4", page_key="marisol", freeze_experiment_id="ab_es_pdp_marisol_20261214"
    )
    assert ok_mar
    ok_spoof, _ = block7_publisher.check_gemini_native_multimodal_audit(
        "GRACE_W7_01.mp4", page_key="marisol", freeze_experiment_id="ab_es_pdp_marisol_20261214"
    )
    assert not ok_spoof


def test_g01_linter_blocks_mustapha_bypass_and_bad_wave7_spec(tmp_path: Path) -> None:
    bad_py = tmp_path / "bypass_mustapha.py"
    bad_py.write_text("enforce_mustapha_150 = False\n", encoding="utf-8")
    r_py = sal.lint_targets(repo_root=REPO_ROOT, paths=[bad_py])
    assert not r_py["ok"]
    assert "MUSTAPHA_150_LOCK_REQUIRED" in r_py["by_rule"]

    bad_spec = tmp_path / "wave7_bad_specs.json"
    bad_spec.write_text(
        json.dumps(
            {
                "plan_id": "wave7_test_batch",
                "specs": [
                    {
                        "clip_id": "w7_grace_01",
                        "persona": "grace",
                        "jar_visible_target_sec": 7.8,
                        "expected_spoken_script": "Find them on Amazon, link in bio.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    r_spec = sal.lint_targets(repo_root=REPO_ROOT, paths=[bad_spec])
    assert not r_spec["ok"]
    assert r_spec["by_rule"].get("MUSTAPHA_150_LOCK_REQUIRED", 0) >= 2

    good_spec = tmp_path / "wave7_good_specs.json"
    good_spec.write_text(
        json.dumps(
            {
                "plan_id": "wave7_test_batch",
                "specs": [
                    {
                        "clip_id": "w7_grace_01",
                        "persona": "grace",
                        "jar_visible_target_sec": 11.5,
                        "expected_spoken_script": "You can find it on Amazon by searching Rootation berberine gummies, link in bio.",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    r_good = sal.lint_targets(repo_root=REPO_ROOT, paths=[good_spec])
    assert r_good["ok"], r_good


# ---------------------------------------------------------------------------
# G-06: ARCH008 Anti-Copy-Paste Pinned Comment Linter + Block7 Dedupe
# ---------------------------------------------------------------------------

def test_g06_arch008_blocks_duplicate_and_url_pinned_comments(tmp_path: Path) -> None:
    dup_json = tmp_path / "schedule_dup_pinned.json"
    dup_json.write_text(
        json.dumps(
            {
                "queue": [
                    {"video_id": "v1", "pinned_comment": "Enlace azul en mi bio para Amazon EE. UU."},
                    {"video_id": "v2", "pinned_comment": "enlace azul en mi bio para amazon ee. uu."},
                ]
            }
        ),
        encoding="utf-8",
    )
    r_dup = sal.lint_targets(repo_root=REPO_ROOT, paths=[dup_json])
    assert not r_dup["ok"]
    assert "ARCH008_PINNED_COMMENT_COPY_PASTE" in r_dup["by_rule"]

    url_json = tmp_path / "schedule_url_pinned.json"
    url_json.write_text(
        json.dumps(
            {
                "queue": [
                    {"video_id": "v1", "pinned_comment": "Consiguelo aqui https://linktwin.co/oicijc"},
                ]
            }
        ),
        encoding="utf-8",
    )
    r_url = sal.lint_targets(repo_root=REPO_ROOT, paths=[url_json])
    assert not r_url["ok"]
    assert "ARCH008_PINNED_COMMENT_COPY_PASTE" in r_url["by_rule"]

    uniq_json = tmp_path / "schedule_unique_pinned.json"
    uniq_json.write_text(
        json.dumps(
            {
                "queue": [
                    {"video_id": "v1", "pinned_comment": "Si odias las capsulas amargas, el enlace azul esta en mi bio."},
                    {"video_id": "v2", "pinned_comment": "Dos gomitas sin azucar en mi perfil para Amazon EE. UU."},
                ]
            }
        ),
        encoding="utf-8",
    )
    r_ok = sal.lint_targets(repo_root=REPO_ROOT, paths=[uniq_json])
    assert r_ok["ok"], r_ok

    # Block7 prepare_post_publish_pinned_faq rotates away from recent duplicates
    p1 = block7_publisher.prepare_post_publish_pinned_faq("sofia", seed="post_100")
    assert p1["ok"]
    p2 = block7_publisher.prepare_post_publish_pinned_faq(
        "sofia", seed="post_100", recent_pinned_texts=[p1["pinned_faq_text"]]
    )
    assert p2["ok"]
    assert p2["pinned_faq_text"] != p1["pinned_faq_text"]


# ---------------------------------------------------------------------------
# G-10: Auto-Refresh Hook for live_flow_balance + EXPIRED_REFUSED=null Preserved
# ---------------------------------------------------------------------------

def test_g10_flow_balance_hook_atomic_write_and_expired_refused(tmp_path: Path) -> None:
    assert fbh.extract_flow_credits_from_text("You have 11,604 AI credits remaining") == 11604
    assert fbh.extract_flow_credits_from_text("Credits: 9850") == 9850
    assert fbh.extract_flow_credits_from_text("No balance shown here") is None

    t0 = 1797576000.0
    hook_res = immune_actuators.refresh_flow_balance_hook(
        lambda: {"credits_remaining": 10840},
        repo_root=tmp_path,
        now_ts=t0,
    )
    assert hook_res["ok"] and hook_res["updated"]
    bal_file = tmp_path / "state" / "flow_balance_latest.json"
    assert bal_file.is_file()

    # Fresh balance -> published in world_state
    ws_fresh = cws.compile_world_state(repo_root=tmp_path, now_ts=t0 + 120.0)
    assert ws_fresh["kpis"]["flow_credits_remaining"]["value"] == 10840
    assert ws_fresh["kpis"]["flow_credits_remaining"]["freshness_state"] == "FRESH"

    # Stale >12h -> EXPIRED_REFUSED with value=None (never violates gold_028)
    ws_stale = cws.compile_world_state(repo_root=tmp_path, now_ts=t0 + 44000.0)
    assert ws_stale["kpis"]["flow_credits_remaining"]["value"] is None
    assert ws_stale["kpis"]["flow_credits_remaining"]["freshness_state"] == "EXPIRED_REFUSED"

    # Failed probe must NOT fabricate or overwrite file
    bad_probe = immune_actuators.refresh_flow_balance_hook(
        lambda: (_ for _ in ()).throw(RuntimeError("tab offline")),
        repo_root=tmp_path,
        now_ts=t0 + 44000.0,
    )
    assert not bad_probe["ok"] and not bad_probe["updated"]


# ---------------------------------------------------------------------------
# G-14: Mathis Creative/Safety Rules into W7/W8 Generator & Preflight Validator
# ---------------------------------------------------------------------------

def test_g14_mathis_rules_way2_no_dollar_tree_2g1s_l19() -> None:
    spec = mcr.build_wave7_mathis_spec(
        mission_id="W7-MATHIS-GRACE-01",
        persona="grace",
        language="en-US",
        pre_hook="Wait, be honest: still buying four bottles at Vitamin Shoppe?",
        locked_body="Two zero-sugar Rootation gummies replaced that whole shelf before dinner.",
        store_anchor="Vitamin Shoppe",
    )
    res_ok = vpf.validate_preflight_flow_job(spec)
    assert res_ok["ok"], res_ok

    # Dollar Tree blocked
    bad_dt = json.loads(json.dumps(spec))
    bad_dt["store_anchor"] = "Dollar Tree"
    res_dt = vpf.validate_preflight_flow_job(bad_dt)
    assert not res_dt["ok"]
    assert "FAIL_MATHIS_DOLLAR_TREE_STORE" in res_dt["failure_codes"]

    # Stale Way 1 (>5 days) blocked
    bad_w1 = json.loads(json.dumps(spec))
    bad_w1["hook_source_way"] = "way_1"
    bad_w1["trend_age_days"] = 7
    res_w1 = vpf.validate_preflight_flow_job(bad_w1)
    assert not res_w1["ok"]
    assert "FAIL_MATHIS_STALE_WAY1_TREND" in res_w1["failure_codes"]

    # Premature US geo-restriction (<2k followers) blocked
    bad_geo = json.loads(json.dumps(spec))
    bad_geo["enable_us_geo_restriction"] = True
    bad_geo["account_followers"] = 350
    res_geo = vpf.validate_preflight_flow_job(bad_geo)
    assert not res_geo["ok"]
    assert "FAIL_L19_PREMATURE_US_GEO_LIMIT" in res_geo["failure_codes"]

    # Static opening prompt blocked
    bad_static = json.loads(json.dumps(spec))
    bad_static["clips"][0]["flow_prompt"] = 'Static camera, person stands still and speaks: "Wait, be honest..."'
    res_st = vpf.validate_preflight_flow_job(bad_static)
    assert not res_st["ok"]
    assert "FAIL_L19_STATIC_OPENING_NO_MOTION" in res_st["failure_codes"]

    # 2G:1S cadence & missed upload day detection
    cad_good = mcr.validate_2g1s_cadence(
        [
            {"slot_type": "growth", "publish_date": "2026-12-18"},
            {"slot_type": "growth", "publish_date": "2026-12-19"},
            {"slot_type": "sales", "publish_date": "2026-12-20"},
        ]
    )
    assert cad_good["ok"] and cad_good["ratio_growth_to_sales"] == 2.0

    cad_bad = mcr.validate_2g1s_cadence(
        [
            {"slot_type": "sales", "publish_date": "2026-12-18"},
            {"slot_type": "sales", "publish_date": "2026-12-20"},
        ]
    )
    assert not cad_bad["ok"]
    assert "2026-12-19" in cad_bad["missed_upload_days"]

    # Content Puzzle duplicate first-3s pre-hook detection
    puz_bad = mcr.validate_content_puzzle_batch(
        [
            {"clip_id": "v1", "pre_hook": "Wait, be honest: still buying four bottles?"},
            {"clip_id": "v2", "pre_hook": "wait be honest still buying four bottles"},
        ]
    )
    assert not puz_bad["ok"] and len(puz_bad["duplicate_first_3s_hooks"]) == 1

    # L19 burn & replace diagnostic
    l19 = mcr.evaluate_l19_account_health(us_audience_pct=6.5, days_active=9, avg_views=140, followers=500)
    assert l19["action"] == "BURN_REPLACE"
    assert not l19["allow_us_geo_restriction"]


# ---------------------------------------------------------------------------
# G-16: Directives Expiry Bug Fix + 14-Day Backfill Parity
# ---------------------------------------------------------------------------

def test_g16_directives_expiry_dynamic_and_ledger_backfill(tmp_path: Path) -> None:
    ddir = tmp_path / "ops" / "ceo_directives"
    ddir.mkdir(parents=True)
    (ddir / "2026-12-17_expiring_line.md").write_text(
        "# Temp Rule\n**Issued:** `2026-12-17T10:00Z`\n**Expires:** `2026-12-17T23:50Z`\nBody.\n",
        encoding="utf-8",
    )
    idx_live = cdi.compile_directives_index(tmp_path, now_ts=1797576000.0)
    assert idx_live["expired_count"] == 1
    assert "2026-12-17_expiring_line" in idx_live["expired_ids"]
    assert "2026-12-17_expiring_line" not in idx_live["active_ids"]

    # Live repo ops/directives_index.json marks 6h window EXPIRED and activates Mustapha/Mathis
    live_idx = cdi.load_live_directives_index(REPO_ROOT, now_ts=1797576000.0)
    by_id = {d["id"]: d for d in live_idx["directives"]}
    assert by_id["2026-12-17_6h_full_auto_authorization"]["status"] == "EXPIRED"
    assert "2026-12-17_6h_full_auto_authorization" not in live_idx["active_ids"]
    assert "2026-12-18_mustapha_150_cta_and_jar_lock" in live_idx["active_ids"]
    assert "2026-12-18_mathis_creative_and_safety_rules" in live_idx["active_ids"]

    # Ledger exact parity + pre-Dec-17 backfill records present without forged VERIFIED_SHIP
    ver = sm.verify_ledger(REPO_ROOT)
    assert ver["ok"], ver
    recs = sm.load_decisions_jsonl(REPO_ROOT / "state" / "decisions.jsonl")
    pre17 = [r for r in recs if str(r.get("ts_utc", "")) < "2026-12-17T00:00:00Z"]
    assert len(pre17) >= 8
    assert all(r["kind"] != "VERIFIED_SHIP" for r in pre17)


# ---------------------------------------------------------------------------
# G-17: Wave 7 LinkTwin Wiring (Zero-Click, Bio/DM Isolated) + Top 3 S-Tier Bugs
# ---------------------------------------------------------------------------

def test_g17_wave7_linktwin_wiring_and_stier_fixes(tmp_path: Path) -> None:
    reg_path = tmp_path / "attribution_master_registry.json"
    reg = {
        "schema_version": "1.0",
        "accounts": {
            "grace": {
                "account_key": "grace",
                "platform": "facebook",
                "placements": {
                    "bio_150": {
                        "lens_key": "grace-en-fb-bio",
                        "aa_creativeid": "cid_grace_bio",
                    },
                    "dm_50_canonical_unused": {
                        "lens_key": "grace-en-fb-dm",
                        "aa_creativeid": "cid_grace_dm",
                    },
                },
            },
            "confounded_page": {
                "account_key": "confounded_page",
                "platform": "facebook",
                "placements": {
                    "bio_150": {
                        "lens_key": "conf-bio",
                        "aa_creativeid": "cid_same",
                    },
                    "dm_bio150_subslug": {
                        "lens_key": "conf-dm",
                        "aa_creativeid": "cid_same",
                    },
                },
            },
        },
        "nexus_live_inventory": {
            "links": [
                {
                    "label": "grace-en-fb-bio",
                    "aa_creativeid": "cid_grace_bio",
                    "share_url": "https://www.amazon.com/dp/B0GSP9ZCBF?aa_creativeid=cid_grace_bio",
                },
                {
                    "label": "grace-en-fb-dm",
                    "aa_creativeid": "cid_grace_dm",
                    "share_url": "https://www.amazon.com/dp/B0GSP9ZCBF?aa_creativeid=cid_grace_dm",
                },
                {
                    "label": "conf-bio",
                    "aa_creativeid": "cid_same",
                    "share_url": "https://www.amazon.com/dp/B0GSP9ZCBF?aa_creativeid=cid_same",
                },
            ]
        },
    }
    reg_path.write_text(json.dumps(reg), encoding="utf-8")

    manifest_path = tmp_path / "wave7_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "plan_id": "wave7_dispatch_test",
                "specs": [
                    {"clip_id": "w7_grace_bio_01", "page_key": "grace", "platform": "fb", "placement": "bio"},
                    {"clip_id": "w7_grace_dm_01", "page_key": "grace", "platform": "fb", "placement": "dm"},
                ],
            }
        ),
        encoding="utf-8",
    )

    # Zero network calls in dry-run + Bio/DM isolated + compatibility alias works
    with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Zero-click lock breached!")):
        out = w7d.mint_wave7_manifest_links(manifest_path, registry_path=reg_path, dry_run=True, isolate_bio_dm=True)
        assert out["ok"] and out["minted_or_reused"] == 2
        assert out["results"][0]["aa_creativeid"] == "cid_grace_bio"
        assert out["results"][1]["aa_creativeid"] == "cid_grace_dm"
        assert all(r["bio_dm_isolated"] for r in out["results"])

        # Block7 attach_video_attribution_link delegates cleanly
        b7_res = block7_publisher.attach_video_attribution_link(
            "w7_grace_b7_01", page_key="grace", platform="fb", placement="bio", registry_path=reg_path, dry_run=True
        )
        assert b7_res["ok"] and b7_res["record"]["aa_creativeid"] == "cid_grace_bio"

        # Compatibility alias mint_video_linktwin exposes same zero-click guard
        with pytest.raises(mvlt.ZeroClickGuardError):
            mvlt.assert_linktwin_api_endpoint_only("https://linktwin.co/oicijc")

        # Confounded Bio/DM fails closed when isolate_bio_dm=True
        with pytest.raises(ValueError, match="Isolated DM aa_creativeid missing"):
            mvl.mint_video_link(
                video_id="conf_dm_01",
                account="confounded_page",
                platform="fb",
                placement="dm",
                registry_path=reg_path,
                dry_run=True,
                isolate_bio_dm=True,
            )

    # S-Tier Bug #1: pc2_render blocks synthetic TTS sidecars before remote offload
    bad_mp4 = tmp_path / "BAD_TTS_REEL.mp4"
    bad_mp4.write_bytes(b"fake")
    (tmp_path / "BAD_TTS_REEL.json").write_text(json.dumps({"tts_engine": "edge-tts"}), encoding="utf-8")
    ok_prov, errs_prov = pc2_render.verify_native_audio_provenance(bad_mp4)
    assert not ok_prov and any("BLOCKED_NO_EDGE_TTS_OVERDUB" in e for e in errs_prov)

    # S-Tier Bug #2: strongdm_dtu_harness offline chaos suite passes 100%
    chaos = dtu.run_chaos_suite()
    assert chaos["ok"] and chaos["scenarios_passed"] == chaos["scenarios_total"]

    # S-Tier Bug #3: block7 cross-page profile burst cooldown blocks 3rd consecutive post within 2h
    sched_p = tmp_path / "sched.json"
    t_now = 1797576000.0
    sched_p.write_text(
        json.dumps(
            [
                {"page_key": "sofia", "status": "published", "published_at": t_now - 900},
                {"page_key": "carlos", "status": "published", "published_at": t_now - 300},
            ]
        ),
        encoding="utf-8",
    )
    ok_burst, errs_burst = block7_publisher.check_cross_page_profile_burst("lupita", sched_file=sched_p, now_ts=t_now)
    assert not ok_burst and any("BLOCKED_PROFILE_BURST_COOLDOWN" in e for e in errs_burst)
    ok_p2, _ = block7_publisher.check_cross_page_profile_burst("elena", sched_file=sched_p, now_ts=t_now)
    assert ok_p2
