#!/usr/bin/env python3
"""Comprehensive TDD tests for Wave 1B-RootQA + Wave 2B deliverables.

Covers:
  (a) Surgical Root-Countersigned phonetic ASR aliases ('rotation', 'rutacion', 'rotacion',
      'rootasion', 'rotasion', 'rootation') PASS spoken-brand check ONLY when BOTH physical
      Rootation jar visual check AND literal on-screen OCR 'Rootation' match pass.
  (b) Phonetic ASR aliases FAIL-CLOSED ('MISSING_SPOKEN_ROOTATION') whenever jar fidelity
      OR on-screen OCR 'Rootation' fails/is absent, or for unauthorized aliases.
  (c) scripts/station_arch_linter.py passes with 0 violations, preflight_browser_guard.py
      SHA256 pin is untouched, and ARCH004 still blocks un-countersigned edits.
  (d) scripts/hq3/multi_platform_publisher.py enforces @SofiaBienestarUS YT lock, bans
      #higgsfield / Higgsfield OAuth on IG, blocks retired Maya, freezes Marisol, enforces
      Benny/Schneier zero-credential isolation + bundle signatures + (sha256, platform) dedupe,
      and requires SHIP_READY (BLIND_AUDIT_VERIFIED) QA receipts.
  (e) scripts/hq3/vampire_kill_and_revival.py accurately flags Carlos (3.14% ATC < 5%),
      preserves existing live scheduled posts safely, holds Marisol frozen (0 new AI Reels),
      generates 6 active Sofia Bio-First x Mathis 1x3 revival packs (18 2s pre-hooks),
      verifies morocco_dev_clicks == 280, and supports refinery-locked bead enqueue.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import pre_ship_media_qa_gate as qa  # noqa: E402
from scripts import station_arch_linter as linter  # noqa: E402
from scripts.hq3 import multi_platform_publisher as mpp  # noqa: E402
from scripts.hq3 import vampire_kill_and_revival as vkr  # noqa: E402


def _make_synthetic_mp4(out_mp4: Path, duration_s: float = 10.0) -> Path:
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    vf = (
        f"color=c=0x8B0000:s=1080x1920:r=30:d={duration_s},"
        "drawbox=x='mod(t*180,940)':y=400:w=120:h=120:color=white@0.85:t=fill"
    )
    af = f"sine=frequency=440:sample_rate=48000:duration={duration_s}"
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", vf,
        "-f", "lavfi", "-i", af,
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
        "-c:a", "aac", "-ar", "48000",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=30)
    return out_mp4


def _vision_bundle(
    *,
    jar_ok: bool = True,
    ocr_items: list[dict[str, Any]] | None = None,
    ocr_backend: str = "ocrmac",
    sticker_anomaly: bool = False,
) -> dict[str, Any]:
    default_items = [
        {"text": "Rootation Berberine Gummies", "conf": 0.98, "box": [0.12, 0.55, 0.80, 0.63]}
    ]
    items = default_items if ocr_items is None else ocr_items
    jm: dict[str, Any] = {
        "ref_exists": True,
        "max_red_ratio": 0.24 if jar_ok else 0.0005,
        "max_hist_corr": 0.72 if jar_ok else 0.01,
        "jar_visible_frames": 6 if jar_ok else 0,
    }
    if sticker_anomaly:
        jm["sticker_overlay_anomalies"] = [{"ts": 3.0, "max_h_run": 0.45, "max_v_run": 0.45}]
    return {
        "ocr_backend": ocr_backend,
        "ocr_frames": [{"ts": 2.0, "items": items}],
        "jar_metrics": jm,
        "identity": {"target_has_anchor": False, "face_events": []},
        "dup_pairs": [],
        "errors": [],
    }


def _make_asr(text: str, duration_s: float = 10.0) -> dict[str, Any]:
    return {
        "segments": [{"start": 0.05, "end": duration_s - 0.1, "text": text}],
        "full_text": text,
    }


class TestRootCountersignQAGate(unittest.TestCase):
    """Tests (a) and (b): Root-Countersigned phonetic ASR alias matching strictly gated by Jar + OCR."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._td = tempfile.TemporaryDirectory(prefix="wave2b_qa_")
        cls.mp4 = _make_synthetic_mp4(Path(cls._td.name) / "clean_9x16.mp4", duration_s=10.0)
        cls.gate = qa.PreShipMediaQAGate()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._td.cleanup()

    def test_a_phonetic_aliases_pass_when_both_jar_and_ocr_pass(self) -> None:
        self.assertEqual(
            qa.ROOTATION_PHONETIC_ASR_ALIASES,
            (
                "rotation",
                "rutacion",
                "rotacion",
                "rootasion",
                "rotasion",
                "rootation",
                "rutecion",
                "rutasion",
                "rutesion",
                "rurutacion",
                "rootacion",
            ),
        )
        self.assertNotIn("rutation", qa.ROOTATION_PHONETIC_ASR_ALIASES)
        # Test every authorized alias (including Spanish accented forms folded by fold_text)
        cases = [
            ("en", "Two zero sugar gummies with rotation before dinner on Amazon or tap the link in my bio."),
            ("es", "Tomo dos gomitas cero azucar de rutación antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de rotación antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de rootasion antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de rotasion antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de ruteción antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de rutasión antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de rutesion antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de rurutación antes de cenar en Amazon o en el enlace de mi bio."),
            ("es", "Tomo dos gomitas cero azucar de rootación antes de cenar en Amazon o en el enlace de mi bio."),
            ("en", "Two zero sugar gummies from Rootation before dinner on Amazon or tap the link in my bio."),
        ]
        for lang, transcript in cases:
            with self.subTest(lang=lang, transcript=transcript):
                spec = qa.QASpec(
                    mp4_path=self.mp4,
                    persona="sofia" if lang == "es" else "grace",
                    lang=lang,
                    required_keywords=("rootation", "amazon"),
                    require_jar_fidelity=True,
                    require_spoken_cta=True,
                )
                rep = self.gate.evaluate(
                    spec,
                    dry_run=True,
                    asr_override=_make_asr(transcript),
                    vision_override=_vision_bundle(jar_ok=True),
                )
                self.assertNotIn("MISSING_SPOKEN_ROOTATION", rep.failure_codes)
                self.assertTrue(rep.ok, f"Expected PASS for {transcript!r}, got {rep.failure_codes}")
                self.assertTrue(rep.metrics["jar_visual_passed"])
                self.assertTrue(rep.metrics["ocr_rootation_matched"])
                self.assertTrue(rep.metrics["rootation_phonetic_gate"]["satisfied"])

    def test_b_phonetic_alias_fails_closed_when_jar_or_ocr_missing_or_failed(self) -> None:
        alias_asr = _make_asr(
            "Tomo dos gomitas cero azucar de rotacion antes de cenar en Amazon o en el enlace de mi bio."
        )
        base_spec = qa.QASpec(
            mp4_path=self.mp4,
            persona="sofia",
            lang="es",
            required_keywords=("rootation", "amazon"),
            require_jar_fidelity=True,
            require_spoken_cta=True,
        )

        # Case 1: Jar fidelity FAILED (no red jar detected) even though OCR has "Rootation"
        rep_no_jar = self.gate.evaluate(
            base_spec,
            dry_run=True,
            asr_override=alias_asr,
            vision_override=_vision_bundle(jar_ok=False),
        )
        self.assertFalse(rep_no_jar.ok)
        self.assertIn("MISSING_SPOKEN_ROOTATION", rep_no_jar.failure_codes)
        self.assertFalse(rep_no_jar.metrics["jar_visual_passed"])
        self.assertFalse(rep_no_jar.metrics["rootation_phonetic_gate"]["phonetic_accepted"])

        # Case 2: RCS-4 decoupled FLOATING_2D_STICKER_OVERLAY still BLOCKS verdict (gate='visual_overlay')
        # without falsely poisoning jar_visual_passed into a secondary MISSING_SPOKEN_ROOTATION cascade.
        rep_sticker = self.gate.evaluate(
            base_spec,
            dry_run=True,
            asr_override=alias_asr,
            vision_override=_vision_bundle(jar_ok=True, sticker_anomaly=True),
        )
        self.assertFalse(rep_sticker.ok)
        self.assertIn("FLOATING_2D_STICKER_OVERLAY", rep_sticker.failure_codes)
        self.assertTrue(rep_sticker.metrics["jar_visual_passed"])

        # Case 3: --no-jar-check (require_jar_fidelity=False) MUST fail-closed for phonetic alias
        no_jar_spec = qa.QASpec(
            mp4_path=self.mp4,
            persona="sofia",
            lang="es",
            required_keywords=("rootation", "amazon"),
            require_jar_fidelity=False,
            require_spoken_cta=True,
        )
        rep_skip_jar = self.gate.evaluate(
            no_jar_spec,
            dry_run=True,
            asr_override=alias_asr,
            vision_override=_vision_bundle(jar_ok=True),
        )
        self.assertFalse(rep_skip_jar.ok)
        self.assertIn("MISSING_SPOKEN_ROOTATION", rep_skip_jar.failure_codes)
        self.assertFalse(rep_skip_jar.metrics["jar_visual_passed"])

        # Case 4: On-screen OCR missing "Rootation" (even when jar visual passes!)
        rep_no_ocr = self.gate.evaluate(
            base_spec,
            dry_run=True,
            asr_override=alias_asr,
            vision_override=_vision_bundle(
                jar_ok=True,
                ocr_items=[{"text": "Berberine Gummies Amazon", "conf": 0.99, "box": [0.15, 0.55, 0.80, 0.63]}],
            ),
        )
        self.assertFalse(rep_no_ocr.ok)
        self.assertIn("MISSING_SPOKEN_ROOTATION", rep_no_ocr.failure_codes)
        self.assertFalse(rep_no_ocr.metrics["ocr_rootation_matched"])

        # Case 5: On-screen OCR misspelled as "Rotation" (NOT literal "Rootation") -> fail-closed
        rep_ocr_typo = self.gate.evaluate(
            base_spec,
            dry_run=True,
            asr_override=alias_asr,
            vision_override=_vision_bundle(
                jar_ok=True,
                ocr_items=[{"text": "Rotation Berberine Gummies", "conf": 0.99, "box": [0.15, 0.55, 0.80, 0.63]}],
            ),
        )
        self.assertFalse(rep_ocr_typo.ok)
        self.assertIn("MISSING_SPOKEN_ROOTATION", rep_ocr_typo.failure_codes)

        # Case 6: Low-confidence OCR (< 0.45) -> fail-closed
        rep_low_conf = self.gate.evaluate(
            base_spec,
            dry_run=True,
            asr_override=alias_asr,
            vision_override=_vision_bundle(
                jar_ok=True,
                ocr_items=[{"text": "Rootation", "conf": 0.25, "box": [0.15, 0.55, 0.80, 0.63]}],
            ),
        )
        self.assertFalse(rep_low_conf.ok)
        self.assertIn("MISSING_SPOKEN_ROOTATION", rep_low_conf.failure_codes)

        # Case 7: OCR backend unavailable -> fail-closed
        rep_no_backend = self.gate.evaluate(
            base_spec,
            dry_run=True,
            asr_override=alias_asr,
            vision_override=_vision_bundle(jar_ok=True, ocr_backend="none"),
        )
        self.assertFalse(rep_no_backend.ok)
        self.assertIn("MISSING_SPOKEN_ROOTATION", rep_no_backend.failure_codes)

        # Case 8: Unauthorized alias ("radiation" or "routation") MUST remain fail-closed even with jar+OCR
        for bad_word in ("radiation", "routation", "rutation"):
            rep_unauth = self.gate.evaluate(
                base_spec,
                dry_run=True,
                asr_override=_make_asr(
                    f"Tomo dos gomitas cero azucar de {bad_word} antes de cenar en Amazon o en el enlace de mi bio."
                ),
                vision_override=_vision_bundle(jar_ok=True),
            )
            self.assertFalse(rep_unauth.ok)
            self.assertIn("MISSING_SPOKEN_ROOTATION", rep_unauth.failure_codes)


class TestStationArchLinterPinnedSHA(unittest.TestCase):
    """Test (c): station_arch_linter.py passes with 0 violations and preserves ARCH004 + preflight SHA."""

    def test_c_arch_linter_zero_violations_and_preflight_unchanged(self) -> None:
        expected_preflight_sha = "ab443ded84a53025d3fc73800eaa13f167e06e499aa4e0d97b39686406864667"
        actual_preflight_sha = hashlib.sha256(
            (REPO_ROOT / "scripts" / "preflight_browser_guard.py").read_bytes()
        ).hexdigest()
        self.assertEqual(actual_preflight_sha, expected_preflight_sha)
        self.assertEqual(
            linter.IMMUTABLE_PINNED_SHA256["scripts/preflight_browser_guard.py"],
            expected_preflight_sha,
        )

        res = linter.lint_targets(repo_root=REPO_ROOT)
        self.assertTrue(res["ok"], f"Arch linter violations: {res['violations']}")
        self.assertEqual(res["violation_count"], 0)

        # Confirm ARCH004 still blocks un-countersigned writes to immutable gates
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "tamper.py"
            bad.write_text("from pathlib import Path\nPath('scripts/pre_ship_media_qa_gate.py').write_text('x')\n")
            tamper_res = linter.lint_targets(repo_root=Path(td), paths=[bad])
            self.assertFalse(tamper_res["ok"])
            self.assertIn("ARCH004_IMMUTABLE_GATE_EDIT", {v["rule_id"] for v in tamper_res["violations"]})


class TestMultiPlatformPublisher(unittest.TestCase):
    """Test (d): Multi-Platform Publisher Hard Locks, QA gate validation, credential isolation & dedupe."""

    def _make_receipt(
        self,
        mp4: Path,
        *,
        persona: str = "sofia",
        lang: str = "es",
        ok: bool = True,
        verdict: str = "PASS",
        release_status: str = "BLIND_AUDIT_VERIFIED",
        independent_blind_verified: bool = True,
        independent_auditor: str = "blind-neon-xhigh-v1",
        failure_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "ok": ok,
            "verdict": verdict,
            "release_status": release_status,
            "independent_blind_verified": independent_blind_verified,
            "independent_auditor": independent_auditor,
            "score": 10.0 if ok else 4.0,
            "mp4_path": str(mp4),
            "failure_codes": list(failure_codes or []),
            "failures": [],
            "metrics": {
                "persona": persona,
                "lang": lang,
                "asr_transcript": "Dos gomitas cero azucar Rootation en Amazon o en el enlace de mi bio.",
            },
        }

    def test_d_valid_ship_ready_emits_signed_3_platform_bundles_and_dedupes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "sofia_verified.mp4"
            mp4.write_bytes(b"FAKE_VALID_MP4_PAYLOAD_WAVE2B_SOFIA")
            receipt = self._make_receipt(mp4, persona="sofia", lang="es")

            seen: set[str] = set()
            res = mpp.build_multiplatform_bundles(receipt, repo_root=REPO_ROOT, seen_dedupe_keys=seen)
            self.assertTrue(res["ok"])
            self.assertEqual(res["reach_multiplier"], 3)
            self.assertEqual(
                [b["platform"] for b in res["bundles"]],
                ["facebook_reels", "youtube_shorts", "instagram_reels"],
            )
            for b in res["bundles"]:
                self.assertTrue(mpp.verify_bundle_signature(b))
                self.assertFalse(b["credential_isolation"]["raw_credentials_present"])
                self.assertEqual(b["credential_isolation"]["mode"], "BENNY_SCHNEIER_ZERO_CREDENTIALS")

            fb = res["bundles"][0]["channel_spec"]
            yt = res["bundles"][1]["channel_spec"]
            ig = res["bundles"][2]["channel_spec"]

            self.assertEqual(fb["page_key"], "sofia")
            self.assertEqual(fb["cta_strategy"], "BIO_150_FIRST_PRODUCT_INTENT")
            self.assertEqual(fb["bio_vs_dm_prior"]["bio_share_pct"], 97.4)
            self.assertEqual(yt["channel_handle"], "@SofiaBienestarUS")
            self.assertEqual(yt["channel_id"], "UCrqvOByQIe73Xt2sx6OCTVw")
            self.assertEqual(yt["language"], "es")
            self.assertFalse(ig["oauth_allowed"])
            self.assertFalse(ig["higgsfield_earn_oauth"])
            self.assertTrue(ig["higgsfield_tag_banned"])

            # Submitting the exact same MP4 bytes again MUST dedupe all 3 platforms
            res2 = mpp.build_multiplatform_bundles(receipt, repo_root=REPO_ROOT, seen_dedupe_keys=seen)
            self.assertEqual(res2["reach_multiplier"], 0)
            self.assertEqual(len(res2["dedupe_skipped"]), 3)

    def test_d_enforces_yt_lock_blocks_higgsfield_maya_marisol_creds_and_unverified_qa(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "sofia_asset.mp4"
            mp4.write_bytes(b"MP4_BYTES_LOCK_TESTS")
            good_receipt = self._make_receipt(mp4, persona="sofia", lang="es")

            # 1. YT channel override away from @SofiaBienestarUS -> BLOCKED
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(
                    good_receipt,
                    yt_metadata_override={"channel_handle": "@OtherChannel"},
                )
            self.assertEqual(ctx.exception.code, "YT_CHANNEL_LOCK_VIOLATION")

            # 2. Instagram #higgsfield tag -> BLOCKED
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(
                    good_receipt,
                    ig_metadata_override={"caption": "Mi rutina diaria #higgsfield #ad"},
                )
            self.assertEqual(ctx.exception.code, "IG_HIGGSFIELD_FORBIDDEN")

            # 3. Instagram Higgsfield OAuth -> BLOCKED
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(
                    good_receipt,
                    ig_metadata_override={"connect_higgsfield_oauth": True},
                )
            self.assertEqual(ctx.exception.code, "IG_HIGGSFIELD_FORBIDDEN")

            # 4. Retired persona Maya -> BLOCKED
            maya_receipt = self._make_receipt(mp4, persona="maya", lang="en")
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(maya_receipt)
            self.assertEqual(ctx.exception.code, "NO_MAYA_LOCK_VIOLATION")

            # 5. Frozen page Marisol -> BLOCKED (0 new AI Reels)
            marisol_receipt = self._make_receipt(mp4, persona="marisol", lang="es")
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(marisol_receipt)
            self.assertEqual(ctx.exception.code, "MARISOL_STEP2_3_FREEZE_ACTIVE")

            # 6. Pending independent audit (NOT SHIP_READY) -> BLOCKED
            pending_receipt = self._make_receipt(
                mp4,
                release_status="PENDING_BLIND_CARBON_AUDIT",
                independent_blind_verified=False,
                independent_auditor="",
            )
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(pending_receipt)
            self.assertEqual(ctx.exception.code, "QA_NOT_SHIP_READY_INDEPENDENT_AUDIT")

            # 7. Rejected QA receipt -> BLOCKED
            rejected_receipt = self._make_receipt(
                mp4,
                ok=False,
                verdict="REJECT",
                release_status="REJECTED",
                failure_codes=["MISSING_SPOKEN_ROOTATION"],
            )
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(rejected_receipt)
            self.assertEqual(ctx.exception.code, "QA_GATE_NOT_PASSED")

            # 8. Raw credentials / session cookie leak -> BLOCKED
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(
                    good_receipt,
                    extra_metadata={"session_token": "secret_value"},
                )
            self.assertEqual(ctx.exception.code, "CREDENTIAL_LEAK_BLOCKED")

            # 9. DM bait in FB caption -> BLOCKED (Bio-150% 97.4% vs 2.56% rule)
            with self.assertRaises(mpp.DispatchPolicyError) as ctx:
                mpp.build_multiplatform_bundles(
                    good_receipt,
                    fb_caption="Comenta PRECIO para recibir el enlace #ad",
                )
            self.assertEqual(ctx.exception.code, "FORBIDDEN_DM_BAIT")


class TestVampireKillAndRevivalEngine(unittest.TestCase):
    """Test (e): Vampire Kill-Switch (Carlos) + 7/9 Zero-US-Click Revival holding Marisol frozen."""

    def test_e_live_telemetry_flags_carlos_holds_marisol_and_emits_6_revival_packs(self) -> None:
        plan = vkr.evaluate_vampire_kill_and_revival(REPO_ROOT)

        # Hard Locks
        self.assertTrue(plan["hard_locks"]["morocco_dev_clicks_lock_ok"])
        self.assertEqual(plan["hard_locks"]["morocco_dev_clicks_observed"]["duckdb_waterfall"], 280)
        self.assertEqual(plan["hard_locks"]["morocco_dev_clicks_observed"]["company_os_gate"], 280)
        self.assertTrue(plan["hard_locks"]["no_maya_verified"])
        self.assertTrue(plan["hard_locks"]["marisol_frozen"])
        self.assertEqual(plan["hard_locks"]["marisol_new_ai_reels_queued"], 0)
        self.assertEqual(plan["hard_locks"]["experiment_protected"], "ab_es_pdp_marisol_20261214")

        # Carlos Vampire Kill-Switch (< 5% ATC; specifically 3.14%)
        self.assertEqual(plan["summary"]["vampire_pages_flagged"], ["carlos"])
        carlos_act = plan["vampire_kill_switch"][0]
        self.assertEqual(carlos_act["page_key"], "carlos")
        self.assertLess(carlos_act["metrics"]["atc_pct"], 5.0)
        self.assertAlmostEqual(carlos_act["metrics"]["atc_pct"], 3.14, places=2)
        self.assertEqual(carlos_act["action"], "THROTTLE_AND_REPLACE_HOOKS")
        self.assertTrue(carlos_act["preserve_existing_scheduled_posts"])
        self.assertGreater(carlos_act["existing_future_scheduled_count"], 0)

        # 7/9 Zero-US-Click Partition: Marisol frozen + 6 active revival packs
        self.assertEqual(plan["summary"]["zero_us_click_total"], 7)
        self.assertEqual(plan["summary"]["frozen_pages"], ["marisol"])
        self.assertEqual(
            set(plan["summary"]["active_revival_pages"]),
            {"denise", "elena", "grace", "hector", "lupita", "ray"},
        )
        self.assertEqual(plan["summary"]["active_revival_count"], 6)
        self.assertEqual(plan["summary"]["total_pre_hooks_generated"], 18)
        self.assertNotIn("marisol", plan["summary"]["active_revival_pages"])
        self.assertNotIn("maya", plan["summary"]["active_revival_pages"])

        for bead in plan["revival_beads"]:
            spec = bead["revival_spec"]
            self.assertEqual(spec["template"], "SOFIA_BIO_FIRST_PRODUCT_INTENT_X_MATHIS_1X3")
            m13 = spec["mathis_1x3"]
            self.assertEqual(m13["pre_hook_count"], 3)
            self.assertEqual(len(m13["pre_hooks"]), 3)
            for h in m13["pre_hooks"]:
                self.assertEqual(h["duration_s"], 2.0)
                self.assertTrue(h["spoken_line"])
                self.assertTrue(h["visual_action"])
            self.assertEqual(spec["bio_150_lock"]["bio_share_pct"], 97.4)
            self.assertTrue(spec["bio_150_lock"]["dm_bait_forbidden"])
            if spec["phone"] in ("P2", "P4"):
                self.assertTrue(spec["cellular_only_wifi_on_zero"])

    def test_e_refinery_locked_enqueue_is_idempotent_and_blocks_marisol_maya(self) -> None:
        plan = vkr.evaluate_vampire_kill_and_revival(REPO_ROOT)
        with tempfile.TemporaryDirectory() as td:
            beads_path = Path(td) / "test_beads.jsonl"
            lock_dir = Path(td) / "locks"
            beads_with_poison = list(plan["revival_beads"]) + [
                {"id": "poison_marisol", "revival_spec": {"page_key": "marisol"}},
                {"id": "poison_maya", "revival_spec": {"page_key": "maya"}},
            ]
            r1 = vkr.enqueue_revival_beads_with_refinery_lock(
                beads_with_poison,
                beads_jsonl_path=beads_path,
                lock_dir=lock_dir,
                owner="test_wave2b",
            )
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["appended_count"], 6)
            lines = [json.loads(l) for l in beads_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(len(lines), 6)
            pks = {row["revival_spec"]["page_key"] for row in lines}
            self.assertEqual(pks, {"denise", "elena", "grace", "hector", "lupita", "ray"})

            # Second enqueue is idempotent (0 new rows)
            r2 = vkr.enqueue_revival_beads_with_refinery_lock(
                plan["revival_beads"],
                beads_jsonl_path=beads_path,
                lock_dir=lock_dir,
                owner="test_wave2b",
            )
            self.assertTrue(r2["ok"])
            self.assertEqual(r2["appended_count"], 0)


if __name__ == "__main__":
    unittest.main()
