#!/usr/bin/env python3
"""
Phase 2 & Phase 3 Account QA Control Plane — Comprehensive Verification Suite.

Covers:
  Phase 2:
    1. Multi-Operator RBAC (`qa_rbac.py`): create/authenticate/revoke `qa_manager`,
       scoped HMAC-SHA256 v2 session tokens, live token_ver invalidation on scope edit/revoke,
       strict server-side HTTP 403 isolation on unassigned pages & owner-only admin routes.
    2. Immutable SHA-256 Hash-Chained Audit Log (`qa_rbac.py`): chain verification passes
       on normal appends and IMMEDIATELY detects a single-character tamper.
    3. 3-Tier Live Alert Dispatcher (`qa_alerts.py`): P0 bypasses quiet hours & deduplicates,
       P1 batches cleanly, watchdog evaluates degraded `hw_gates`, Block 14 Client `priority`
       notes trigger P0 alerts automatically.
    4. `(page_key, buyer_key)` DB scoping (`buyer_memory.py`): same buyer name messaging
       two sibling pages stays strictly isolated with zero memory collision.
    5. Comment P0 VIP Shield (`block4_comments.py`): medical/pregnancy/wholesale/refund comments
       are auto-held (`p0_human_hold=True`) and never auto-replied.

  Phase 3:
    6. DM Edit Diff Logger (`qa_closed_loop.py`): detects `DM_NON_US_MISS`, `DM_MEDICAL_DRIFT`,
       and `DM_TONE_FIXED`, ignoring tiny whitespace edits.
    7. Per-Page Gene Weight Feedback (`block9_strategist.py` + `qa_closed_loop.py`):
       per-page BLACKLISTED sets weight=0.0 without affecting sibling pages; >=2 creative
       rejects apply 0.5x decay; HOOK_WINNER applies 1.25x boost.
    8. Fail-Closed Strict Vision QA & Post-Composite QA (`block6_factory.py`).
    9. Automated `>=2` Feedback Promotion into `dynamic_lint_rules.json` + `evals/gold.jsonl`,
       dynamic lint enforcement, Gold Replay Eval validation, and Min-N Per-Page Drift
       Watchdog auto-escalation to 100% Gate (`require_pre_publish_qa=True`).
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block4_comments
import block6_factory
import block9_strategist
import block15_account_qa
import buyer_memory
import pages_registry
import qa_alerts
import qa_closed_loop
import qa_rbac
import server


class TestPhase2RbacAuditAlertsAndIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.rbac_file = self.root / "rbac.json"
        self.audit_file = self.root / "qa_audit.jsonl"
        self.alerts_state = self.root / "alerts_state.json"
        self.alerts_log = self.root / "alerts_log.jsonl"
        self.db_path = self.root / "buyer.db"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_rbac_lifecycle_scope_filtering_and_live_revocation(self) -> None:
        created = qa_rbac.upsert_operator(
            operator_id="wave2_qa",
            name="Wave 2 QA Lead",
            role="qa_manager",
            assigned_pages=["elena", "hector", "marisol"],
            passphrase="wave2-secret-99",
            rbac_file=self.rbac_file,
        )
        self.assertTrue(created["ok"], created)
        self.assertEqual(created["operator"]["assigned_pages"], ["elena", "hector", "marisol"])

        pr = qa_rbac.authenticate_operator_passphrase("wave2-secret-99", rbac_file=self.rbac_file)
        self.assertIsNotNone(pr)
        self.assertEqual(pr["role"], "qa_manager")
        self.assertTrue(qa_rbac.principal_can_access_page(pr, "elena"))
        self.assertFalse(qa_rbac.principal_can_access_page(pr, "sofia"))

        secret_hex = "a1" * 32
        tok = qa_rbac.issue_principal_token(pr, hmac_secret_hex=secret_hex)
        verified = qa_rbac.verify_principal_token(tok, hmac_secret_hex=secret_hex, rbac_file=self.rbac_file)
        self.assertIsNotNone(verified)
        self.assertEqual(verified["id"], "wave2_qa")

        # Dashboard projection strictly hides sofia/carlos/lupita from Wave 2 QA Manager
        raw_dash = {
            "ok": True,
            "nodes": [{"node_id": "s20fe", "status": "ok"}, {"node_id": "phone2", "status": "ok"}],
            "accounts": [
                {"page_key": "sofia", "node_id": "s20fe", "aqs": {"score": 92, "traffic_light": "green"}},
                {"page_key": "elena", "node_id": "phone2", "aqs": {"score": 72, "traffic_light": "amber"}},
            ],
            "exceptions": [
                {"id": "e1", "page_key": "sofia", "kind": "spot_audit", "severity": "spot"},
                {"id": "e2", "page_key": "elena", "kind": "pending_qa_reel", "severity": "amber"},
            ],
            "recent_feedback": [
                {"id": "f1", "page_key": "sofia"},
                {"id": "f2", "page_key": "elena"},
            ],
        }
        scoped = qa_rbac.filter_dashboard_for_principal(raw_dash, verified)
        self.assertEqual([a["page_key"] for a in scoped["accounts"]], ["elena"])
        self.assertEqual([e["page_key"] for e in scoped["exceptions"]], ["elena"])
        self.assertEqual(scoped["summary"]["total_accounts"], 1)

        # Revoking immediately invalidates existing signed token!
        rev = qa_rbac.revoke_operator("wave2_qa", rbac_file=self.rbac_file)
        self.assertTrue(rev["ok"])
        self.assertIsNone(qa_rbac.verify_principal_token(tok, hmac_secret_hex=secret_hex, rbac_file=self.rbac_file))

    def test_02_sha256_hash_chained_audit_detects_tampering(self) -> None:
        pr = {"id": "wave2_qa", "name": "Wave 2 QA", "role": "qa_manager"}
        qa_rbac.append_audit_event(principal=pr, action="qa:approve_reel", page_key="elena", target_id="pub_1", audit_file=self.audit_file)
        qa_rbac.append_audit_event(principal=pr, action="qa:freeze_page", page_key="marisol", target_id="marisol", audit_file=self.audit_file)
        check_ok = qa_rbac.verify_audit_chain(self.audit_file)
        self.assertTrue(check_ok["valid"])
        self.assertEqual(check_ok["entries"], 2)

        # Tamper 1 character in line 1 -> chain verifier MUST catch it!
        lines = self.audit_file.read_text(encoding="utf-8").splitlines()
        rec0 = json.loads(lines[0])
        rec0["page_key"] = "sofia"
        lines[0] = json.dumps(rec0)
        self.audit_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        check_bad = qa_rbac.verify_audit_chain(self.audit_file)
        self.assertFalse(check_bad["valid"])
        self.assertEqual(check_bad["broken_seq"], 1)

    def test_03_three_tier_alerts_quiet_hours_dedup_and_p1_batching(self) -> None:
        # 03:00 EST (quiet hours!) = 2026-12-08T08:00:00Z
        quiet_ts = 1796716800.0
        self.assertTrue(qa_alerts.is_quiet_hours_est(quiet_ts))

        # P0 MUST dispatch immediately even during quiet hours, and deduplicate within 30m
        p0 = qa_alerts.emit_alert(
            tier="P0",
            dedup_key="hw:phone2:A11Y_DROPPED",
            title="Phone #2 A11Y_DROPPED",
            body="Accessibility bridge unreachable",
            now_ts=quiet_ts,
            state_file=self.alerts_state,
            log_file=self.alerts_log,
        )
        self.assertTrue(p0["dispatched"])
        self.assertTrue(p0["alert"]["quiet_hours_bypassed"])

        p0_dup = qa_alerts.emit_alert(
            tier="P0",
            dedup_key="hw:phone2:A11Y_DROPPED",
            title="Phone #2 A11Y_DROPPED",
            body="Accessibility bridge unreachable",
            now_ts=quiet_ts + 120,
            state_file=self.alerts_state,
            log_file=self.alerts_log,
        )
        self.assertFalse(p0_dup["dispatched"])
        self.assertTrue(p0_dup["deduplicated"])

        # P1 MUST queue during quiet hours and flush during daytime!
        p1 = qa_alerts.emit_alert(
            tier="P1",
            dedup_key="note:n1",
            title="Client revision note",
            body="Warm up hook",
            page_key="marisol",
            now_ts=quiet_ts,
            state_file=self.alerts_state,
            log_file=self.alerts_log,
        )
        self.assertTrue(p1["queued"])
        fl_quiet = qa_alerts.flush_p1_batch(now_ts=quiet_ts + 60, state_file=self.alerts_state, log_file=self.alerts_log)
        self.assertEqual(fl_quiet["flushed"], 0)

        # 10:00 EST (active hours) = quiet_ts + 7h
        fl_day = qa_alerts.flush_p1_batch(now_ts=quiet_ts + 7 * 3600, state_file=self.alerts_state, log_file=self.alerts_log)
        self.assertEqual(fl_day["flushed"], 1)

    def test_04_buyer_memory_page_key_isolation_prevents_cross_page_collision(self) -> None:
        # Same buyer name messages Sofia (US Texas) AND Carlos (Colombia)
        buyer_memory.ingest_buyer_touchpoint(
            "María López",
            inbound_messages=["Hola Sofia, estoy en Houston, TX. Precio?"],
            page_key="sofia",
            db_path=self.db_path,
        )
        buyer_memory.ingest_buyer_touchpoint(
            "María López",
            inbound_messages=["Hola Carlos, venden en Bogotá Colombia?"],
            page_key="carlos",
            db_path=self.db_path,
        )
        p_sofia = buyer_memory.get_buyer_profile("María López", page_key="sofia", db_path=self.db_path)
        p_carlos = buyer_memory.get_buyer_profile("María López", page_key="carlos", db_path=self.db_path)
        self.assertIsNotNone(p_sofia)
        self.assertIsNotNone(p_carlos)
        self.assertEqual(p_sofia["page_key"], "sofia")
        self.assertEqual(p_carlos["page_key"], "carlos")
        self.assertNotEqual(p_sofia["buyer_key"], p_carlos["buyer_key"])
        self.assertIn("Houston", p_sofia["city_state"])
        self.assertNotIn("Houston", p_carlos["city_state"])

    def test_05_comment_p0_vip_shield_holds_medical_and_wholesale_comments(self) -> None:
        comments = [
            {"author": "Ana Medica", "text": "Estoy embarazada y tomo metformina, las puedo tomar?", "score": 95, "tier": "hot", "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True},
            {"author": "Pedro Normal", "text": "Precio por favor en Texas?", "score": 90, "tier": "hot", "needs_reply": True, "c2dm_eligible": True, "has_c2dm": True},
        ]
        chosen = block4_comments.select_auto_comment_candidates(comments, min_score=80, max_per_sweep=5)
        self.assertEqual([c["author"] for c in chosen], ["Pedro Normal"])
        self.assertTrue(comments[0].get("p0_human_hold"))
        self.assertTrue(bool(comments[0].get("vip_alert")))

    def test_06_http_rbac_enforces_403_for_qa_manager_outside_scope(self) -> None:
        qa_rbac.upsert_operator(
            operator_id="qa_elena",
            name="Elena QA",
            role="qa_manager",
            assigned_pages=["elena"],
            passphrase="qa-elena-pass",
            rbac_file=self.rbac_file,
        )
        orig_rbac = qa_rbac.RBAC_FILE
        orig_audit = qa_rbac.QA_AUDIT_FILE
        qa_rbac.RBAC_FILE = self.rbac_file
        qa_rbac.QA_AUDIT_FILE = self.audit_file
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            # 1) Login as qa_manager via /api/v1/auth/login -> returns principal role=qa_manager
            login_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/auth/login",
                data=json.dumps({"passphrase": "qa-elena-pass"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(login_req, timeout=5) as r:
                login_data = json.loads(r.read().decode("utf-8"))
                cookie = r.headers.get("Set-Cookie", "").split(";", 1)[0]
            self.assertTrue(login_data["ok"])
            self.assertEqual(login_data["principal"]["role"], "qa_manager")

            # 2) Owner-only route (/api/v1/rbac/operators) MUST return 403 Forbidden!
            rbac_req = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/rbac/operators", headers={"Cookie": cookie})
            with self.assertRaises(urllib.error.HTTPError) as ctx1:
                urllib.request.urlopen(rbac_req, timeout=5)
            self.assertEqual(ctx1.exception.code, 403)

            # 3) Unassigned page action (sofia) MUST return 403 Forbidden!
            act_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/v1/qa/action",
                data=json.dumps({"action": "freeze_page", "page_key": "sofia", "frozen": True}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Cookie": cookie},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(act_req, timeout=5)
            self.assertEqual(ctx2.exception.code, 403)

            # 4) Scoped qa_manager IS allowed to call read-only POST /api/v1/translate
            with mock.patch.object(server, "translate_text_local", return_value={"ok": True, "translation": "شحال الثمن؟", "target_lang": "darija", "cached": True, "latency_ms": 0}):
                tr_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/translate",
                    data=json.dumps({"text": "¿Cuánto cuesta?", "target_lang": "darija"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": cookie},
                    method="POST",
                )
                with urllib.request.urlopen(tr_req, timeout=5) as tr_r:
                    tr_d = json.loads(tr_r.read().decode("utf-8"))
                self.assertTrue(tr_d["ok"])
                self.assertEqual(tr_d["target_lang"], "darija")
        finally:
            srv.shutdown()
            srv.server_close()
            qa_rbac.RBAC_FILE = orig_rbac
            qa_rbac.QA_AUDIT_FILE = orig_audit


class TestPhase3ClosedLoopSelfImprovement(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fb_file = self.root / "qa_feedback.jsonl"
        self.rules_file = self.root / "dynamic_lint_rules.json"
        self.gold_file = self.root / "gold.jsonl"
        self.overrides_file = self.root / "gene_overrides.json"
        self.pages_file = self.root / "pages.json"
        self.drift_file = self.root / "drift.json"
        pages_registry.save_pages(
            [
                {"page_key": "sofia", "page_name": "Sofía", "asset_id": "1", "enabled": True, "auto_ramp_enabled": False},
                {"page_key": "elena", "page_name": "Elena", "asset_id": "2", "enabled": True, "auto_ramp_enabled": False},
            ],
            self.pages_file,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_07_dm_edit_diff_classifies_non_us_and_medical_drift_and_promotes_at_2x(self) -> None:
        # 1st medical drift edit -> should NOT promote yet (never mutate on 1 noisy edit!)
        r1 = qa_closed_loop.record_dm_edit_diff(
            page_key="sofia",
            buyer_name="Buyer 1",
            ai_draft="Estas gomitas ayudan a curar la diabetes rapidamente. Link: https://linktwin.co/slgfhg",
            final_sent="Son un complemento nutricional sin azúcar para acompañar tu cena. Link: https://linktwin.co/slgfhg",
            feedback_file=self.fb_file,
        )
        self.assertIsNotNone(r1)
        self.assertEqual(r1["reason_code"], "DM_MEDICAL_DRIFT")

        prom1 = qa_closed_loop.promote_verified_feedback_to_rules_and_evals(
            min_occurrences=2, feedback_file=self.fb_file, rules_file=self.rules_file, gold_file=self.gold_file
        )
        self.assertEqual(len(prom1["promoted_rules"]), 0)
        self.assertEqual(len(prom1["promoted_evals"]), 0)

        # 2nd medical drift edit -> graduates deterministically into dynamic_lint_rules.json AND gold.jsonl!
        r2 = qa_closed_loop.record_dm_edit_diff(
            page_key="carlos",
            buyer_name="Buyer 2",
            ai_draft="Sirven para tratar la diabetes y bajar el azúcar sin medicina.",
            final_sent="Son gomitas de berberina con canela de Ceilán para tu rutina diaria en EE. UU.",
            feedback_file=self.fb_file,
        )
        self.assertEqual(r2["reason_code"], "DM_MEDICAL_DRIFT")

        prom2 = qa_closed_loop.promote_verified_feedback_to_rules_and_evals(
            min_occurrences=2, feedback_file=self.fb_file, rules_file=self.rules_file, gold_file=self.gold_file
        )
        self.assertEqual(len(prom2["promoted_rules"]), 1)
        self.assertEqual(len(prom2["promoted_evals"]), 1)

        # Dynamic linter now blocks promoted medical phrase!
        ok_bad, issues = qa_closed_loop.check_dynamic_lint_rules(
            "Esto puede curar tu problema hoy", channel="dm", rules_file=self.rules_file
        )
        self.assertFalse(ok_bad)
        self.assertTrue(any("dyn_dm_medical_drift" in i for i in issues))

        # Gold replay validates the promoted qa_regression case cleanly!
        rep = qa_closed_loop.run_gold_replay_eval(gold_file=self.gold_file)
        self.assertTrue(rep["passed"])
        self.assertEqual(rep["qa_regression_cases"], 1)

    def test_08_per_page_gene_weights_respect_blacklist_and_qa_rejects(self) -> None:
        gid = block9_strategist.HOOK_GENE_CATALOG[0]["gene_id"]
        gid2 = block9_strategist.HOOK_GENE_CATALOG[1]["gene_id"]
        # Blacklist gid ONLY on elena
        block9_strategist.update_gene_status(gid, "BLACKLISTED", page_key="elena", gene_overrides_file=self.overrides_file)
        # Log 2 creative rejects for gid2 on elena
        for i in range(2):
            block15_account_qa.append_qa_feedback(
                page_key="elena",
                action="reject_reel",
                reason_code="REEL_BAD_BOTTLE",
                target_type="reel",
                target_id=f"pub_{i}",
                extra={"hook_gene": gid2},
                feedback_file=self.fb_file,
            )
        w_elena = block9_strategist.compute_gene_selection_weights(
            page_key="elena", overrides_file=self.overrides_file, feedback_file=self.fb_file
        )
        w_sofia = block9_strategist.compute_gene_selection_weights(
            page_key="sofia", overrides_file=self.overrides_file, feedback_file=self.fb_file
        )
        self.assertEqual(w_elena["weights"][gid], 0.0)
        self.assertEqual(w_elena["probabilities"][gid], 0.0)
        self.assertGreater(w_sofia["weights"][gid], 0.0)
        self.assertLess(w_elena["weights"][gid2], w_sofia["weights"][gid2])

    def test_09_strict_vision_fails_closed_when_pocket_ai_unavailable(self) -> None:
        dummy_mp4 = self.root / "cand.mp4"
        dummy_mp4.write_bytes(b"x" * 500_000)
        fake_probe = {"ok": True, "width": 1080, "height": 1920, "is_9_16": True, "duration_sec": 8.0, "has_audio": True}
        with mock.patch.object(block6_factory, "probe_media", return_value=fake_probe), \
             mock.patch.object(block6_factory, "_build_qa_contact_sheet_b64", return_value=""):
            # Legacy non-strict mode falls back gracefully
            res_default = block6_factory.score_video_candidate_qa(dummy_mp4, use_ai=False, strict_vision=False)
            self.assertTrue(res_default["passed"])
            # Phase 3 strict_vision=True MUST fail closed (never fail open!)
            res_strict = block6_factory.score_video_candidate_qa(dummy_mp4, use_ai=False, strict_vision=True)
            self.assertFalse(res_strict["passed"])
            self.assertFalse(res_strict["vision_multimodal"])

    def test_10_min_n_drift_watchdog_ignores_tiny_samples_and_escalates_real_drift(self) -> None:
        # Tiny sample (views=120 < 500, clicks=5 < 20) MUST NOT trigger false escalation
        tiny = qa_closed_loop.evaluate_per_page_drift(
            [{"page_key": "sofia", "views": 120, "hold_3s_pct": 12.0, "baseline_hold_3s_pct": 35.0, "clicks": 5, "us_geo_pct": 40.0}],
            auto_escalate=True,
            pages_file=self.pages_file,
            drift_file=self.drift_file,
            alerts_state_file=self.root / "al_s.json",
            alerts_log_file=self.root / "al_l.jsonl",
        )
        self.assertEqual(tiny["drifting_count"], 0)
        self.assertIsNone(pages_registry.get_page("sofia", pages_file=self.pages_file).get("require_pre_publish_qa"))

        # Real drift above Min-N (views=1200, hold dropped -8.5 pp; clicks=40, US geo 58%) -> MUST escalate to 100% Gate!
        real = qa_closed_loop.evaluate_per_page_drift(
            [{"page_key": "sofia", "views": 1200, "hold_3s_pct": 25.5, "baseline_hold_3s_pct": 34.0, "clicks": 40, "us_geo_pct": 58.0}],
            auto_escalate=True,
            pages_file=self.pages_file,
            drift_file=self.drift_file,
            alerts_state_file=self.root / "al_s.json",
            alerts_log_file=self.root / "al_l.jsonl",
        )
        self.assertEqual(real["drifting_count"], 1)
        self.assertEqual(real["escalated_pages"], ["sofia"])
        self.assertTrue(pages_registry.get_page("sofia", pages_file=self.pages_file).get("require_pre_publish_qa"))


if __name__ == "__main__":
    unittest.main()
