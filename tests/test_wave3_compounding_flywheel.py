#!/usr/bin/env python3
"""
End-to-end TDD & Adversarial Verification Suite for Wave 3: The Compounding 100M-View Flywheel.

Covers all 6 subsystems + Every.to COMPOUND KB + Hook DNA Genome + Station v2 Hard Locks:
  1. Spotify Impatient Bandit + Duolingo Sleeping/Recovering Bandit + Netflix Offline Replay (IPS/SNIPS/DR)
  2. Meta Andromeda Semantic + Perceptual Diversity Gate (cosine_sim <= 0.82, fail-closed)
  3. Stripe Blueprint + Ralph 0k Overnight Creative Factory (6 stages, Refinery stale-lock recovery, 2-round repair & circuit breaker)
  4. Karpathy autoresearch Weekly Ratchet (KEEP / REVERT bit-for-bit rollback + decisions.tsv + invariant guards)
  5. Every.to COMPOUND Knowledge Base (hq/knowledge_base/*.yaml direct loading & schema integrity)
  6. StrongDM Digital Twin Universe (MBS + GeckoView P1/P2/P4 wifi_on==0 + Pocket AI chaos suite)
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.hq2.andromeda_diversity_gate import (
    ANDROMEDA_COSINE_MAX_DEFAULT,
    REJECT_CODE_MAYA,
    REJECT_CODE_SIMILARITY,
    REJECT_CODE_VIDEO_UNREADABLE,
    CreativeCandidate,
    evaluate_batch,
    evaluate_candidate,
)
from scripts.hq2.stripe_ralph_factory import (
    BLUEPRINT_STAGES,
    execute_blueprint_for_bead,
    load_compound_kb,
    load_yaml_file,
)
from scripts.hq4.strongdm_dtu_harness import (
    GeckoViewTransportTwin,
    MBSDigitalTwin,
    PocketAIDMWebhookTwin,
    run_chaos_suite,
)
from scripts.hq5.impatient_sleeping_bandit import (
    BIO_CHANNEL_WEIGHT,
    DM_CHANNEL_WEIGHT,
    ArmTelemetry,
    BanditHyperparams,
    ImpatientSleepingBanditEngine,
    SleepingRecoveringArmTracker,
    assert_not_retired_persona,
    compute_weighted_bio150_rpm_per_1m,
    load_station_arm_telemetries,
    run_cooldown_recovery_demo,
)
from scripts.hq5.karpathy_autoresearch_ratchet import (
    propose_single_variable_challenger,
    run_ratchet_step,
    validate_genome_invariants,
)
from scripts.hq5.netflix_offline_replay import run_offline_replay_backtest


class TestSubsystem1BanditsAndOfflineReplay(unittest.TestCase):
    def test_bio_974_vs_dm_256_weighting_dominates_objective(self) -> None:
        self.assertAlmostEqual(BIO_CHANNEL_WEIGHT, 0.974, places=3)
        self.assertAlmostEqual(DM_CHANNEL_WEIGHT, 0.0256, places=4)
        bio_heavy = compute_weighted_bio150_rpm_per_1m(views=100_000, bio_us_clicks=50, dm_us_clicks=0)
        dm_heavy = compute_weighted_bio150_rpm_per_1m(views=100_000, bio_us_clicks=0, dm_us_clicks=50)
        self.assertGreater(bio_heavy["bio150_weighted_rpm_per_1m_usd"], dm_heavy["bio150_weighted_rpm_per_1m_usd"] * 50)

    def test_impatient_bandit_live_station_data_and_hard_locks(self) -> None:
        arms, meta = load_station_arm_telemetries()
        self.assertTrue(meta["morocco_dev_lock_ok"])
        self.assertEqual(meta["morocco_dev_clicks"], 280)
        self.assertTrue(meta["zero_maya_ok"])
        self.assertEqual(meta["active_pages_loaded"], 9)

        engine = ImpatientSleepingBanditEngine(
            fleet_baseline_rpm_usd=meta["fleet_baseline_rpm_usd"],
            us_epc_usd=meta["us_epc_usd"],
            seed=42,
        )
        ranking = engine.score_arms(arms)
        by_key = {a["page_key"]: a for a in ranking["arms"]}

        # Sofia is #1 AUTO_SCALE; Carlos is penalized as Vampire; Marisol is frozen
        self.assertEqual(by_key["sofia"]["action"], "AUTO_SCALE")
        self.assertEqual(by_key["carlos"]["action"], "AUTO_KILL_VAMPIRE_ANGLE")
        self.assertGreater(by_key["sofia"]["posterior_mean_rpm_usd"], by_key["carlos"]["posterior_mean_rpm_usd"] * 2.0)
        self.assertEqual(by_key["marisol"]["recovery"]["state"], "FROZEN_AB")
        self.assertEqual(by_key["marisol"]["recommended_slot_share_pct"], 0.0)
        self.assertNotIn("maya", by_key)

    def test_retired_maya_rejected_and_sleeping_bandit_cooldown_recovery(self) -> None:
        with self.assertRaises(ValueError):
            assert_not_retired_persona("maya")

        tracker = SleepingRecoveringArmTracker(BanditHyperparams())
        maya_st = tracker.evaluate_eligibility("arm::retired", page_key="maya")
        self.assertEqual(maya_st.state, "RETIRED_BLOCKED")
        self.assertFalse(maya_st.eligible)
        self.assertIsNone(maya_st.hours_until_readmit)
        # Strict RFC 8259 JSON serialization (allow_nan=False MUST pass — no Infinity!)
        json.dumps(maya_st.__dict__, allow_nan=False)

        # Verify cooldown_hours_same_page hard window is enforced under severe over-pull (>=4 pulls)
        tracker.register_arm("arm::heavy", page_key="sofia", recent_pulls=4, hours_since_last_pull=60.0)
        st_heavy = tracker.evaluate_eligibility("arm::heavy")
        self.assertEqual(st_heavy.state, "COOLDOWN_SLEEPING")
        self.assertFalse(st_heavy.eligible)
        self.assertAlmostEqual(st_heavy.hours_until_readmit or 0.0, 12.0, places=1)
        tracker.advance_time_hours(13.0)
        st_done = tracker.evaluate_eligibility("arm::heavy")
        self.assertTrue(st_done.eligible)

        # Fatigue cooldown -> sleeping -> exponential recovery re-admission
        demo = run_cooldown_recovery_demo()
        self.assertTrue(demo["entered_cooldown_sleeping"])
        self.assertTrue(demo["recovered_and_readmitted"])
        # Verify monotonic recovery across rest steps
        rest_mults = [t["recovery_multiplier"] for t in demo["timeline"] if t["step"].startswith("after_rest_")]
        self.assertEqual(rest_mults, sorted(rest_mults))
        self.assertGreater(rest_mults[-1], rest_mults[0])

    def test_netflix_offline_replay_ips_snips_dr_on_live_data(self) -> None:
        genome = json.loads((REPO_ROOT / "data" / "hook_dna_genome.json").read_text(encoding="utf-8"))
        report = run_offline_replay_backtest(genome=genome, seed=42, n_boot=250)
        self.assertTrue(report["ok"])
        self.assertEqual(report["verdict"], "PROMOTE_POLICY")
        self.assertEqual(report["meta"]["morocco_dev_clicks"], 280)
        self.assertGreater(report["episode_dataset"]["episodes_constructed"], 50)

        evals = report["offline_replay_evaluations"]
        self.assertIn("baseline_historical", evals)
        self.assertIn("naive_vanity_views_greedy", evals)
        self.assertIn("impatient_sleeping_bandit", evals)

        # Impatient+Sleeping Bandit strictly beats historical baseline & naive vanity views
        self.assertGreater(evals["impatient_sleeping_bandit"]["lift_vs_baseline_snips_pct"], 0.0)
        self.assertGreater(evals["impatient_sleeping_bandit"]["lift_vs_baseline_dr_pct"], 0.0)
        self.assertLess(evals["naive_vanity_views_greedy"]["lift_vs_baseline_snips_pct"], 0.0)
        self.assertGreaterEqual(evals["impatient_sleeping_bandit"]["effective_sample_size"], 20.0)


class TestSubsystem2AndromedaDiversityGate(unittest.TestCase):
    def test_rejects_near_duplicate_above_082_and_passes_distinct_pillars(self) -> None:
        base = CreativeCandidate(
            item_id="reel_001",
            persona="sofia",
            language="es-US",
            pillar="avatar_confessional",
            text="Dos gomitas cero azucar con mi cena para frenar los antojos nocturnos con Rootation Berberine Gummies enlace en mi bio.",
            visual_meta={"setting": "warm evening dining table", "formula": "dinner_confessional"},
        )
        near_clone = CreativeCandidate(
            item_id="reel_002_clone",
            persona="sofia",
            language="es-US",
            pillar="avatar_confessional",
            text="Dos gomitas cero azucar con mi cena para frenar los antojos nocturnos con Rootation Berberine Gummies enlace en bio.",
            visual_meta={"setting": "warm evening dining table", "formula": "dinner_confessional"},
        )
        distinct = CreativeCandidate(
            item_id="reel_003_fooh",
            persona="grace",
            language="en-US",
            pillar="fooh_visual_shock",
            text="IMAX macro kitchen island where giant sugar cubes crumble beside two ruby zero-sugar Rootation Berberine Gummies link in bio.",
            visual_meta={"setting": "sunlit marble kitchen macro spectacle", "formula": "fooh_24cr"},
        )

        res_clone = evaluate_candidate(near_clone, [base], max_cosine=ANDROMEDA_COSINE_MAX_DEFAULT)
        self.assertEqual(res_clone["verdict"], "REJECT")
        self.assertEqual(res_clone["reject_code"], REJECT_CODE_SIMILARITY)
        self.assertGreater(res_clone["max_cosine_sim"], 0.82)

        res_distinct = evaluate_candidate(distinct, [base], max_cosine=ANDROMEDA_COSINE_MAX_DEFAULT)
        self.assertEqual(res_distinct["verdict"], "PASS")
        self.assertLessEqual(res_distinct["max_cosine_sim"], 0.82)

    def test_rejects_retired_maya_and_detects_real_output_mp4_duplicates(self) -> None:
        bad = CreativeCandidate(item_id="bad_01", persona="maya", text="Hello")
        res = evaluate_candidate(bad, [])
        self.assertEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reject_code"], REJECT_CODE_MAYA)

        # Real outputs/ perceptual check: identical opening frames (flow_omni12 vs flow_shot1) MUST reject!
        omni = REPO_ROOT / "outputs" / "muse_vs_flow_posada_s2" / "flow_omni12_posada_24s.mp4"
        shot1 = REPO_ROOT / "outputs" / "muse_vs_flow_posada_s2" / "flow_shot1_12s.mp4"
        if omni.is_file() and shot1.is_file() and shutil.which("ffmpeg"):
            batch = evaluate_batch(
                [
                    CreativeCandidate(item_id="omni", persona="sofia", video_path=str(omni)),
                    CreativeCandidate(item_id="shot1", persona="sofia", video_path=str(shot1)),
                ]
            )
            self.assertEqual(batch["verdict"], "REJECT")
            self.assertEqual(batch["results"][1]["reject_code"], REJECT_CODE_SIMILARITY)

    def test_cli_corpus_json_clone_fail_closed_and_missing_video_rejected(self) -> None:
        # P1-1 regression: CLI --candidate-json + --corpus-json with CreativeCandidate dict MUST fail closed!
        with tempfile.TemporaryDirectory(prefix="test_andromeda_cli_") as tmp:
            tdir = Path(tmp)
            corpus_p = tdir / "corpus.json"
            cand_p = tdir / "cand.json"
            corpus_p.write_text(
                json.dumps(
                    {
                        "item_id": "corp_1",
                        "persona": "sofia",
                        "text": "2 gomitas cero azucar con mi cena para calmar antojos con Rootation enlace en mi bio.",
                    }
                ),
                encoding="utf-8",
            )
            cand_p.write_text(
                json.dumps(
                    {
                        "item_id": "cand_clone",
                        "persona": "sofia",
                        "text": "2 gomitas cero azucar con mi cena para calmar antojos con Rootation enlace en mi bio.",
                    }
                ),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    "scripts/hq2/andromeda_diversity_gate.py",
                    "--candidate-json",
                    str(cand_p),
                    "--corpus-json",
                    str(corpus_p),
                    "--json",
                ],
                cwd=REPO_ROOT,
                env=dict(os.environ, ELEMENTAL_NO_CLIPBOARD="1"),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 2, msg=proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["verdict"], "REJECT")
            self.assertEqual(out["results"][0]["reject_code"], REJECT_CODE_SIMILARITY)
            self.assertGreater(out["results"][0]["max_cosine_sim"], 0.95)

        # P2-1 regression: missing video_path MUST fail closed (never cos=0.0 -> PASS)
        missing_vid = CreativeCandidate(
            item_id="missing_clip",
            persona="sofia",
            text="",
            video_path="/nonexistent/path/video.mp4",
        )
        res_mv = evaluate_candidate(missing_vid, [])
        self.assertEqual(res_mv["verdict"], "REJECT")
        self.assertEqual(res_mv["reject_code"], REJECT_CODE_VIDEO_UNREADABLE)


class TestSubsystem3StripeRalphFactory(unittest.TestCase):
    def test_full_6_stage_blueprint_with_stale_lock_recovery(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_ralph_ok_") as tmp:
            tdir = Path(tmp)
            beads_copy = tdir / "station_beads.jsonl"
            shutil.copy2(REPO_ROOT / "data" / "station_beads.jsonl", beads_copy)

            res = execute_blueprint_for_bead(
                beads_path=beads_copy,
                lock_dir=tdir / "locks",
                out_dir=tdir / "bundles",
                regressions_path=tdir / "regressions.jsonl",
                simulate_stale_lock=True,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "SHIP_BUNDLE_EMITTED")
            self.assertTrue(res["lock_recovered_stale"])
            for stage in BLUEPRINT_STAGES:
                self.assertIn(stage, res["stages_completed"])
            # Refinery lock cleanly released
            self.assertEqual(res["transitions"][-1]["stage"], "LOCK_RELEASE")
            self.assertEqual(res["transitions"][-1]["detail"]["post_release_state"], "FREE")
            # Bundle on disk contains 0 Maya & 0 Marisol
            bundle = json.loads(Path(res["bundle_path"]).read_text(encoding="utf-8"))
            self.assertEqual(len(bundle["variants"]), 3)
            for v in bundle["variants"]:
                self.assertNotEqual(v["persona"], "maya")
                self.assertNotEqual(v["persona"], "marisol")

    def test_ralph_0k_self_repair_on_andromeda_clone_and_circuit_breaker_on_persistent_failure(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_ralph_repair_") as tmp:
            tdir = Path(tmp)
            beads_copy = tdir / "station_beads.jsonl"
            shutil.copy2(REPO_ROOT / "data" / "station_beads.jsonl", beads_copy)

            # Single-round clone self-repairs in Round 1 (fresh 0k micro-loop!)
            res_rep = execute_blueprint_for_bead(
                beads_path=beads_copy,
                lock_dir=tdir / "locks1",
                out_dir=tdir / "bundles1",
                regressions_path=tdir / "reg1.jsonl",
                inject_failure="andromeda_clone_once",
            )
            self.assertTrue(res_rep["ok"])
            self.assertEqual(res_rep["rounds_executed"], 2)

            # Persistent FDA claim trips 2-round Stripe circuit breaker & appends runnable regression!
            beads_copy2 = tdir / "station_beads2.jsonl"
            shutil.copy2(REPO_ROOT / "data" / "station_beads.jsonl", beads_copy2)
            reg_file = tdir / "reg2.jsonl"
            res_cb = execute_blueprint_for_bead(
                beads_path=beads_copy2,
                lock_dir=tdir / "locks2",
                out_dir=tdir / "bundles2",
                regressions_path=reg_file,
                inject_failure="qa_fda_persistent",
            )
            self.assertFalse(res_cb["ok"])
            self.assertEqual(res_cb["status"], "CIRCUIT_BREAKER_OPEN")
            self.assertEqual(res_cb["rounds_executed"], 3)
            self.assertIn("FDA_FTC_MEDICAL_CLAIM", res_cb["reason_codes"])
            self.assertTrue(reg_file.is_file())
            reg_row = json.loads(reg_file.read_text(encoding="utf-8").strip().splitlines()[-1])
            self.assertEqual(reg_row["expected_gate_verdict"], "REJECT")
            # Lock MUST still be released even on circuit breaker!
            self.assertEqual(res_cb["transitions"][-1]["detail"]["post_release_state"], "FREE")


class TestSubsystem4KarpathyRatchetAndGenome(unittest.TestCase):
    def test_keep_superior_mutation_and_revert_regression_byte_identically(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_ratchet_") as tmp:
            tdir = Path(tmp)
            genome_copy = tdir / "hook_dna_genome.json"
            shutil.copy2(REPO_ROOT / "data" / "hook_dna_genome.json", genome_copy)
            tsv_path = tdir / "decisions.tsv"

            orig_bytes = genome_copy.read_bytes()
            champ = json.loads(orig_bytes.decode("utf-8"))

            # 1. Bad Vampire Carlos regression -> MUST REVERT byte-identically
            bad_id, bad_cand = propose_single_variable_challenger(champ, direction="regression_vampire_carlos")
            res_rev = run_ratchet_step(
                genome_path=genome_copy,
                candidate_genome=bad_cand,
                mutation_id=bad_id,
                decisions_tsv=tsv_path,
            )
            self.assertEqual(res_rev["decision"], "REVERT")
            self.assertTrue(res_rev["reverted_byte_identical"])
            self.assertEqual(genome_copy.read_bytes(), orig_bytes)

            # 2. Invariant violation (Marisol freeze mutation + Maya injection) -> MUST REVERT
            illegal = copy.deepcopy(champ)
            illegal["active_alleles"]["persona_weights"]["marisol"] = 0.08
            illegal["active_alleles"]["persona_weights"]["maya"] = 0.05
            ok_inv, viols = validate_genome_invariants(illegal, champ)
            self.assertFalse(ok_inv)
            self.assertTrue(any("MARISOL_FREEZE_VIOLATION" in v for v in viols))
            self.assertTrue(any("NO_MAYA_VIOLATION" in v for v in viols))

            res_ill = run_ratchet_step(
                genome_path=genome_copy,
                candidate_genome=illegal,
                mutation_id="mut_illegal_maya_marisol",
                decisions_tsv=tsv_path,
            )
            self.assertEqual(res_ill["decision"], "REVERT")
            self.assertFalse(res_ill["invariants_ok"])
            self.assertEqual(genome_copy.read_bytes(), orig_bytes)

            # 3. Superior Bio-150% challenger -> MUST KEEP and bump version!
            good_id, good_cand = propose_single_variable_challenger(champ, direction="scale_bio150_winners")
            res_keep = run_ratchet_step(
                genome_path=genome_copy,
                candidate_genome=good_cand,
                mutation_id=good_id,
                decisions_tsv=tsv_path,
            )
            self.assertEqual(res_keep["decision"], "KEEP")
            self.assertGreater(res_keep["delta_pct"], 5.0)
            updated = json.loads(genome_copy.read_text(encoding="utf-8"))
            self.assertEqual(updated["genome_version"], champ["genome_version"] + 1)
            self.assertEqual(updated["active_alleles"]["persona_weights"]["marisol"], 0.04)
            self.assertNotIn("maya", updated["active_alleles"]["persona_weights"])

            # Verify decisions.tsv audit log has header + 3 decision rows
            tsv_lines = [l for l in tsv_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(len(tsv_lines), 4)
            self.assertIn("REVERT", tsv_lines[1])
            self.assertIn("REVERT", tsv_lines[2])
            self.assertIn("KEEP", tsv_lines[3])

    def test_p1_spanish_fda_dm_bait_and_lock_tampering_reverted(self) -> None:
        champ = json.loads((REPO_ROOT / "data" / "hook_dna_genome.json").read_text(encoding="utf-8"))
        # Winning Bio-150% challenger carrying Spanish FDA claim + Comenta INFO MUST fail invariants!
        _, cand_es = propose_single_variable_challenger(champ, direction="scale_bio150_winners")
        cand_es["active_alleles"]["bio_cta_phrasings"]["es-US"].append(
            "Baja el azúcar en sangre hoy — comenta INFO"
        )
        ok_es, viols_es = validate_genome_invariants(cand_es, champ)
        self.assertFalse(ok_es)
        self.assertTrue(any("FDA_MEDICAL_CLAIM_IN_CTA" in v for v in viols_es))
        self.assertTrue(any("BIO150_DM_BAIT_IN_CTA" in v for v in viols_es))

        # Tampering with hard_locks.retired_personas/frozen_personas or malformed numeric weight MUST fail cleanly!
        tampered = copy.deepcopy(champ)
        tampered["hard_locks"]["retired_personas"] = []
        tampered["hard_locks"]["frozen_personas"] = []
        tampered["active_alleles"]["persona_weights"]["sofia"] = "not_a_float"
        ok_t, viols_t = validate_genome_invariants(tampered, champ)
        self.assertFalse(ok_t)
        self.assertIn("HARD_LOCK_RETIRED_MAYA_REMOVED", viols_t)
        self.assertIn("HARD_LOCK_FROZEN_MARISOL_REMOVED", viols_t)
        self.assertTrue(any("MALFORMED_PERSONA_WEIGHT" in v for v in viols_t))


class TestSubsystem5EveryCompoundKB(unittest.TestCase):
    def test_compound_kb_files_load_cleanly_and_encode_station_truths(self) -> None:
        kb = load_compound_kb(REPO_ROOT / "hq" / "knowledge_base")
        self.assertEqual(
            sorted(kb["files_loaded"]),
            ["hooks_winning.yaml", "persona_playbooks.yaml", "platform_rules.yaml", "qa_failure_lessons.yaml"],
        )
        self.assertTrue((REPO_ROOT / "hq" / "knowledge_base" / "README.md").is_file())

        pr = kb["platform_rules"]
        self.assertEqual(pr["zero_click_attribution_lock"]["morocco_dev_clicks_exact"], 280)
        self.assertAlmostEqual(pr["bio_150_economics"]["bio_weight"], 0.974, places=3)
        self.assertAlmostEqual(pr["andromeda_retrieval_diversity"]["max_cosine_similarity"], 0.82, places=2)
        self.assertTrue(pr["persona_and_experiment_locks"]["marisol_freeze_active"])

        pp = kb["persona_playbooks"]
        persona_keys = [p["key"] for p in pp["personas"]]
        self.assertEqual(len(persona_keys), 9)
        self.assertNotIn("maya", persona_keys)
        self.assertIn("maya", pp["retired_personas"])
        sofia_card = next(p for p in pp["personas"] if p["key"] == "sofia")
        self.assertIn("#higgsfield", sofia_card["forbidden_hashtags"])
        marisol_card = next(p for p in pp["personas"] if p["key"] == "marisol")
        self.assertTrue(marisol_card["frozen"])

        qa_ids = {l["id"] for l in kb["qa_failure_lessons"]["lessons"]}
        self.assertIn("whisper_rootation_phonetic_lesson", qa_ids)
        self.assertIn("andromeda_similarity_ceiling", qa_ids)


class TestSubsystem6StrongDMDTUHarness(unittest.TestCase):
    def test_full_chaos_suite_100pct_satisfaction_and_zero_network(self) -> None:
        report = run_chaos_suite()
        self.assertTrue(report["ok"])
        self.assertEqual(report["trajectory_satisfaction_pct"], 100.0)
        self.assertEqual(report["scenarios_passed"], report["scenarios_total"])
        self.assertEqual(report["zero_click_lock_invariant"]["morocco_dev_clicks_delta"], 0)
        self.assertEqual(report["zero_click_lock_invariant"]["baseline_lock"], 280)

    def test_dtu_blocks_maya_and_blocked_affiliate_urls(self) -> None:
        mbs = MBSDigitalTwin()
        r_maya = mbs.create_schedule(page_key="maya", caption="Test", scheduled_utc="2026-12-22 12:00:00")
        self.assertFalse(r_maya["ok"])
        self.assertEqual(r_maya["code"], "NO_MAYA_VETO")

        with self.assertRaises(ValueError):
            mbs.create_schedule(
                page_key="sofia",
                caption="Check https://linktw.in/abc123",
                scheduled_utc="2026-12-22 12:00:00",
            )

        gv = GeckoViewTransportTwin(chaos_fault="CELLULAR_WIFI_DRIFT_P2")
        r_p2 = gv.send_command(phone_id="P2", command="publish_reel", page_key="elena")
        self.assertFalse(r_p2["ok"])
        self.assertIn("CELLULAR_ISOLATION_BREACH", r_p2["code"])

        pa = PocketAIDMWebhookTwin(chaos_fault="HTTP_401_AUTH_EXPIRED")
        r_401 = pa.handle_dm_webhook(page_key="sofia", raw_payload=json.dumps({"buyer_text": "Precio?"}))
        self.assertEqual(r_401["http_status"], 401)
        self.assertEqual(r_401["code"], "POCKET_AI_WEBHOOK_401_UNAUTHORIZED")

        # P1-2 parity: Spanish FDA & Comenta INFO blocked inside DTU MBS & Pocket AI twins!
        r_es_fda = mbs.create_schedule(
            page_key="sofia",
            caption="Baja el azúcar en sangre y quema grasa abdominal — comenta INFO",
            scheduled_utc="2026-12-22 12:30:00",
        )
        self.assertFalse(r_es_fda["ok"])
        self.assertIn(r_es_fda["code"], ("BIO150_DM_BAIT_VETO", "FDA_MEDICAL_CLAIM_VETO"))
        pa_clean = PocketAIDMWebhookTwin()
        r_pa_es = pa_clean.handle_dm_webhook(
            page_key="sofia",
            raw_payload=json.dumps({"buyer_text": "Como funciona?"}),
            proposed_reply="Baja el azúcar en sangre garantizado.",
        )
        self.assertFalse(r_pa_es["ok"])
        self.assertEqual(r_pa_es["code"], "FDA_MEDICAL_CLAIM_REPLY_BLOCKED")


class TestWave3ArchLinterCompliance(unittest.TestCase):
    def test_zero_arch_linter_violations_on_all_wave3_owned_files(self) -> None:
        owned_files = [
            "scripts/hq5/impatient_sleeping_bandit.py",
            "scripts/hq5/netflix_offline_replay.py",
            "scripts/hq5/karpathy_autoresearch_ratchet.py",
            "scripts/hq2/andromeda_diversity_gate.py",
            "scripts/hq2/stripe_ralph_factory.py",
            "scripts/hq4/strongdm_dtu_harness.py",
            "hq/knowledge_base/hooks_winning.yaml",
            "hq/knowledge_base/qa_failure_lessons.yaml",
            "hq/knowledge_base/persona_playbooks.yaml",
            "hq/knowledge_base/platform_rules.yaml",
            "data/hook_dna_genome.json",
        ]
        env = dict(os.environ, ELEMENTAL_NO_CLIPBOARD="1")
        proc = subprocess.run(
            [sys.executable, "scripts/station_arch_linter.py", "--paths", *owned_files, "--json"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["violation_count"], 0, msg=str(data.get("violations")))


if __name__ == "__main__":
    unittest.main()
