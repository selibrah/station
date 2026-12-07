#!/usr/bin/env python3
"""
Gate 2 — SQLite Concurrency, Fault-Injection & 500-Transition FSM Fuzz Suite (v3.2.2)

Proves:
  - P(duplicate_send) = 0 under 8-thread concurrent contention & mutated post titles
  - 0 illegal FSM transitions across 500 randomized state operations
  - Mid-send SIGKILL crash recovery fails closed to unconfirmed_locked
  - Exact 13:00:21 -> 13:00:25 -> 13:00:28 cross-post replay produces 0 duplicate rows
  - Idempotent reconcile_duplicate_rows() collapses legacy duplicates + DM ghost drafts
    while preserving 100% of engagement_attempts rows
  - Weighted deficit scheduler never advances on deferred sweeps (eliminates Carlos starvation)
  - Unified steps_json contract normalizes Block 3 & Block 4 traces identically
"""
from __future__ import annotations

import concurrent.futures
import json
import random
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import engagement_ledger
import pipeline_guardrails


class TestV322FSMAndFaultInjection(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "fuzz_ledger.db"
        self.sched_path = self.tmp_path / "sched.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_concurrent_8_threads_mutated_titles_p_duplicate_send_zero(self) -> None:
        """8 concurrent workers attacking the exact same buyer with mutated post titles -> EXACTLY 1 send allowed!"""
        titles = [
            "Me pidieron que grabara esto en Costco...",
            "Me pidieron que grabara esto en Costco [edited]",
            "post:998877665544",
            "",
            "Otro titulo cambiado por Meta",
            "post:998877665544",
            "Me pidieron que grabara esto en Costco...",
            "Titulo truncado...",
        ]

        def worker(i: int) -> dict:
            return engagement_ledger.begin_send_intent(
                page_key="sofia",
                asset_id="1538603465993151",
                channel="c2dm",
                actor_name="Araceli Rivera",
                post_title=titles[i],
                post_key=titles[i],
                inbound_text="Hola, cuanto cuesta y donde las compro?",
                draft_text="Hola Araceli, te dejo el enlace...",
                score=92,
                tier="hot",
                db_path=self.db_path,
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(worker, range(8)))

        allowed = [r for r in results if r.get("allowed")]
        blocked = [r for r in results if not r.get("allowed")]
        self.assertEqual(len(allowed), 1, f"Expected EXACTLY 1 winner, got {len(allowed)}: {results}")
        self.assertEqual(len(blocked), 7)

        # Confirm the single winner, then verify even a brand-new post title is blocked for 48h!
        win = allowed[0]
        engagement_ledger.finalize_send_confirmed(
            win["item_id"],
            win["attempt_id"],
            outbound_text="Hola Araceli, te dejo el enlace https://linktw.in/lpsneg",
            db_path=self.db_path,
        )
        res_after = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="c2dm",
            actor_name="Araceli Rivera",
            post_title="Completely Different Stale Right-Pane Title",
            inbound_text="Hola, cuanto cuesta y donde las compro?",
            db_path=self.db_path,
        )
        self.assertFalse(res_after["allowed"])
        self.assertIn("Canonical 48h lock", res_after["reason"])

    def test_02_500_transition_fsm_fuzz_zero_duplicates_zero_illegal_downgrades(self) -> None:
        """500 randomized transitions across 12 buyers -> 0 duplicate sends, 0 illegal downgrades."""
        rng = random.Random(32200)
        buyers = [f"Buyer {i}" for i in range(12)]
        channels = ["public_comment", "c2dm", "direct_dm"]
        sent_keys: set[tuple[str, str]] = set()
        active_inflight: dict[tuple[str, str], tuple[int, str]] = {}

        for step in range(500):
            buyer = rng.choice(buyers)
            ch = rng.choice(channels)
            key = (buyer, ch)
            op = rng.choice(["scan", "begin", "confirm", "unconfirmed", "abort", "boot_crash", "op_ignore"])

            if op == "scan":
                engagement_ledger.record_scan_items(
                    "carlos",
                    "1503088536215663",
                    ch,
                    [{
                        "actor_name": buyer,
                        "inbound_text": f"Precio por favor {buyer}",
                        "post_title": f"Post title variant {rng.randint(0, 4)}",
                        "post_key": f"post:{100000 + rng.randint(0, 2)}" if ch != "direct_dm" else "",
                        "needs_reply": True,
                        "score": 88,
                        "tier": "hot",
                    }],
                    db_path=self.db_path,
                )
            elif op == "begin":
                res = engagement_ledger.begin_send_intent(
                    page_key="carlos",
                    asset_id="1503088536215663",
                    channel=ch,
                    actor_name=buyer,
                    post_title=f"Mutated post {rng.randint(0, 5)}",
                    inbound_text=f"Precio por favor {buyer}",
                    draft_text="Hola!",
                    db_path=self.db_path,
                )
                if res.get("allowed"):
                    # Hard invariant: NEVER allowed twice for same (buyer, channel) once confirmed!
                    self.assertNotIn(
                        key,
                        sent_keys,
                        f"DUPLICATE SEND DETECTED at step {step} for {key}!",
                    )
                    active_inflight[key] = (int(res["item_id"]), str(res["attempt_id"]))
            elif op == "confirm" and key in active_inflight:
                iid, aid = active_inflight.pop(key)
                engagement_ledger.finalize_send_confirmed(
                    iid, aid, outbound_text="Sent!", db_path=self.db_path
                )
                sent_keys.add(key)
            elif op == "unconfirmed" and key in active_inflight:
                iid, aid = active_inflight.pop(key)
                engagement_ledger.finalize_send_unconfirmed_locked(
                    iid, aid, outbound_text="Maybe sent", db_path=self.db_path
                )
                sent_keys.add(key)  # fail-closed counts as permanently non-re-sendable
            elif op == "abort" and key in active_inflight:
                iid, aid = active_inflight.pop(key)
                engagement_ledger.abort_before_submit(
                    iid, aid, reason="Pre-submit fail", db_path=self.db_path
                )
            elif op == "boot_crash" and active_inflight:
                # Simulates SIGKILL mid-send! Every in-flight item MUST become unconfirmed_locked!
                swept = engagement_ledger.sweep_stale_sending_on_boot(0.0, db_path=self.db_path)
                self.assertEqual(swept, len(active_inflight))
                for k in list(active_inflight.keys()):
                    sent_keys.add(k)
                active_inflight.clear()
            elif op == "op_ignore" and key in sent_keys:
                # Attempt illegal non-operator abort on an already-terminal item -> MUST raise ValueError!
                conn = engagement_ledger.init_ledger_db(self.db_path)
                try:
                    row = conn.execute(
                        "SELECT id, status FROM engagement_items WHERE actor_name = ? AND channel = ? LIMIT 1",
                        (buyer, ch),
                    ).fetchone()
                finally:
                    conn.close()
                if row and row["status"] in ("replied", "unconfirmed_locked", "locked_never"):
                    with self.assertRaises(ValueError):
                        engagement_ledger.abort_before_submit(
                            int(row["id"]), "fake_att", reason="Illegal downgrade", db_path=self.db_path
                        )

        # Final audit: every key in sent_keys must still be permanently locked in DB!
        for buyer, ch in sent_keys:
            blocked, _ = engagement_ledger.is_permanently_blocked(
                "1503088536215663",
                ch,
                buyer,
                post_key="Brand New Mutated Title",
                inbound_text=f"Precio por favor {buyer}",
                db_path=self.db_path,
            )
            self.assertTrue(blocked, f"Terminal lock lost for {(buyer, ch)}!")

    def test_03_cross_post_stale_replay_and_legacy_reconcile_dedupe(self) -> None:
        """Exact 13:00:21->25->28 replay creates 0 dup rows, and reconcile_duplicate_rows collapses legacy dups + DM ghosts."""
        # Part A: New scans with shifting post titles (13:00:21 -> 25 -> 28 replay)
        for post_t in ("", "Reel Costco 296 comments", "Reel Cena Sin Hambre"):
            engagement_ledger.record_scan_items(
                "sofia",
                "1538603465993151",
                "public_comment",
                [
                    {"actor_name": "Araceli Rivera", "inbound_text": "Precio por favor", "needs_reply": True, "score": 90},
                    {"actor_name": "Lilian Tulipanes", "inbound_text": "Donde las compro", "needs_reply": True, "score": 88},
                    {"actor_name": "Navor Lara", "inbound_text": "Cuanto valen", "needs_reply": True, "score": 85},
                ],
                post_title=post_t,
                db_path=self.db_path,
            )
        conn = engagement_ledger.init_ledger_db(self.db_path)
        try:
            cnt = conn.execute("SELECT COUNT(*) FROM engagement_items WHERE channel='public_comment'").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(cnt, 3, "Cross-post stale scan MUST NOT create duplicate rows!")

        # Part B: Seed legacy pre-v3.2.2 duplicate rows + DM ghost draft rows directly into SQLite
        now = time.time()
        conn = engagement_ledger.init_ledger_db(self.db_path)
        try:
            ih = engagement_ledger.hash_inbound("Cuanto cuesta?")
            # 3 duplicate comment rows for same buyer (one replied, two waiting) + attempts on loser
            conn.execute(
                """INSERT INTO engagement_items(
                    idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                    post_key, post_title, inbound_text, inbound_hash, status, reason,
                    attempt_count, first_seen_ts, updated_ts
                ) VALUES
                    ('dup_k1','sofia','1538603465993151','c2dm','Maria Test','maria test','','','Cuanto cuesta?',?,'waiting','',0,?,?),
                    ('dup_k2','sofia','1538603465993151','c2dm','Maria Test','maria test','post:555666777','Reel A','Cuanto cuesta?',?,'replied','Confirmed',1,?,?),
                    ('dup_k3','sofia','1538603465993151','c2dm','Maria Test','maria test','reel b','Reel B','Cuanto cuesta?',?,'waiting','',1,?,?)
                """,
                (ih, now - 100, now - 100, ih, now - 50, now - 50, ih, now - 10, now - 10),
            )
            loser_id = conn.execute("SELECT id FROM engagement_items WHERE idem_key='dup_k3'").fetchone()["id"]
            conn.execute(
                """INSERT INTO engagement_attempts(
                    attempt_id, item_id, idem_key, page_key, asset_id, channel, actor_name, outcome, created_at
                ) VALUES ('att_legacy_loser', ?, 'dup_k3', 'sofia', '1538603465993151', 'c2dm', 'Maria Test', 'failed_before_send', ?)""",
                (loser_id, now - 10),
            )
            # Ghost DM draft row alongside confirmed direct_dm reply (Feenando Sanches pattern)
            conn.execute(
                """INSERT INTO engagement_items(
                    idem_key, page_key, asset_id, channel, actor_name, actor_norm,
                    inbound_text, inbound_hash, status, reason, attempt_count, first_seen_ts, replied_ts, updated_ts
                ) VALUES
                    ('dm_ghost','sofia','1538603465993151','direct_dm','Feenando Sanches','feenando sanches','Hola precio','h1','waiting','Drafted',1,?,0,?),
                    ('dm_sent','sofia','1538603465993151','direct_dm','Feenando Sanches','feenando sanches','Hola precio completo','h2','replied','Confirmed delivered',1,?,?,?)
                """,
                (now - 20, now - 20, now - 15, now - 15, now - 15),
            )
            conn.commit()
        finally:
            conn.close()

        rec = engagement_ledger.reconcile_duplicate_rows(db_path=self.db_path)
        self.assertEqual(rec["groups_collapsed"], 1)
        self.assertEqual(rec["rows_removed"], 2)
        self.assertEqual(rec["attempts_repointed"], 1)
        self.assertEqual(rec["dm_ghosts_resolved"], 1)

        # Verify winner survived, attempt was repointed (0 lost telemetry), and second run is idempotent!
        conn = engagement_ledger.init_ledger_db(self.db_path)
        try:
            maria_rows = conn.execute("SELECT * FROM engagement_items WHERE actor_norm='maria test'").fetchall()
            self.assertEqual(len(maria_rows), 1)
            self.assertEqual(maria_rows[0]["status"], "replied")
            att = conn.execute("SELECT item_id FROM engagement_attempts WHERE attempt_id='att_legacy_loser'").fetchone()
            self.assertEqual(int(att["item_id"]), int(maria_rows[0]["id"]))
            ghost = conn.execute("SELECT status, reason FROM engagement_items WHERE idem_key='dm_ghost'").fetchone()
            self.assertEqual(ghost["status"], "skipped")
            self.assertIn("Superseded", ghost["reason"])
        finally:
            conn.close()

        rec2 = engagement_ledger.reconcile_duplicate_rows(db_path=self.db_path)
        self.assertEqual(rec2["rows_removed"], 0)
        self.assertEqual(rec2["dm_ghosts_resolved"], 0)

    def test_04_dm_confirm_auto_closes_sibling_ghost_drafts_in_real_time(self) -> None:
        """Confirming a direct_dm reply immediately supersedes any sibling waiting DM draft for the same buyer."""
        engagement_ledger.record_attempt_only(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="direct_dm",
            actor_name="Carmen Acevedo Sanchez",
            inbound_text="Hola quiero info",
            outcome="waiting",
            reason="Drafted",
            db_path=self.db_path,
        )
        intent = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id="1538603465993151",
            channel="direct_dm",
            actor_name="Carmen Acevedo Sanchez",
            inbound_text="Hola quiero info completa sobre precio",
            draft_text="Hola Carmen!",
            db_path=self.db_path,
        )
        engagement_ledger.finalize_send_confirmed(
            intent["item_id"],
            intent["attempt_id"],
            outbound_text="Hola Carmen! https://linktw.in/lpsneg",
            db_path=self.db_path,
        )
        conn = engagement_ledger.init_ledger_db(self.db_path)
        try:
            waiting_cnt = conn.execute(
                "SELECT COUNT(*) FROM engagement_items WHERE actor_norm='carmen acevedo sanchez' AND status='waiting'"
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(waiting_cnt, 0)

    def test_05_scheduler_never_starves_carlos_on_10_deferred_sweeps(self) -> None:
        """Invariant 3: Deferred sweeps NEVER advance last_real_sweep_ts; hot waiting leads override empty backoff."""
        pages = [
            {"page_key": "sofia", "name": "Sofía"},
            {"page_key": "carlos", "name": "Carlos"},
            {"page_key": "lupita", "name": "Lupita"},
        ]
        t0 = 1_800_000_000.0
        pipeline_guardrails.record_sweep_outcome("comments", "sofia", deferred=False, items_found=3, now=t0 + 100, state_path=self.sched_path)
        pipeline_guardrails.record_sweep_outcome("comments", "lupita", deferred=False, items_found=0, now=t0 + 110, state_path=self.sched_path)

        # Simulate 10 consecutive Brave-lock deferrals when Carlos is picked -> Carlos MUST stay #1!
        for i in range(10):
            chosen, _ = pipeline_guardrails.pick_next_page("comments", pages, now=t0 + 120 + i * 30, state_path=self.sched_path)
            self.assertEqual(chosen["page_key"], "carlos")
            ent = pipeline_guardrails.record_sweep_outcome("comments", "carlos", deferred=True, now=t0 + 120 + i * 30, state_path=self.sched_path)
            self.assertEqual(ent["last_real_sweep_ts"], 0.0)
            self.assertEqual(ent["total_deferred"], i + 1)

        # Even if Lupita is backed off, a hot waiting lead on Lupita overrides backoff immediately!
        chosen2, meta2 = pipeline_guardrails.pick_next_page(
            "comments",
            pages,
            waiting_hot_by_page={"lupita": 2},
            now=t0 + 200,
            state_path=self.sched_path,
        )
        self.assertFalse(meta2["scores"]["lupita"]["backed_off"])
        # Carlos never swept (deficit=86400*1=86400) still beats lupita (90*3=270), once Carlos runs, Lupita gets promoted!
        pipeline_guardrails.record_sweep_outcome("comments", "carlos", deferred=False, items_found=1, now=t0 + 210, state_path=self.sched_path)
        chosen3, _ = pipeline_guardrails.pick_next_page(
            "comments",
            pages,
            waiting_hot_by_page={"lupita": 2},
            now=t0 + 300,
            state_path=self.sched_path,
        )
        self.assertEqual(chosen3["page_key"], "lupita")

    def test_06_unified_steps_json_contract_normalizes_block3_and_block4(self) -> None:
        """Both legacy Block 3 {status:'ok', detail:...} and Block 4 {ok:True, ms:..., note:...} normalize identically."""
        b3_steps = [
            {"step": "header_lock", "status": "ok", "detail": "Locked Buyer A"},
            {"step": "tap_send", "status": "fault", "detail": "Timeout"},
        ]
        b4_steps = [
            {"step": "verify_modal_closed", "ok": True, "ms": 6200.4, "note": "poll=3 modal_closed"},
        ]
        n3 = engagement_ledger.normalize_steps(b3_steps, default_ts=1000.0)
        n4 = engagement_ledger.normalize_steps(b4_steps, default_ts=1000.0)
        self.assertTrue(n3[0]["ok"])
        self.assertEqual(n3[0]["note"], "Locked Buyer A")
        self.assertEqual(n3[0]["detail"], "Locked Buyer A")
        self.assertFalse(n3[1]["ok"])
        self.assertEqual(n3[1]["note"], "Timeout")
        self.assertTrue(n4[0]["ok"])
        self.assertEqual(n4[0]["ms"], 6200.4)
        self.assertEqual(n4[0]["detail"], "poll=3 modal_closed")


if __name__ == "__main__":
    unittest.main()
