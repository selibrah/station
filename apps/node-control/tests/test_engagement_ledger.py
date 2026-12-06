import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import block3_closer  # noqa: E402
import engagement_ledger  # noqa: E402
import pages_registry  # noqa: E402


SOFIA_AID = "1538603465993151"
CARLOS_AID = "1503088536215663"
LUPITA_AID = "1538148346050856"


class TestEngagementLedgerAndRegistry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.db_path = self.tmp_dir / "ledger_test.db"
        self.pages_file = self.tmp_dir / "pages_registry.json"
        pages_registry.load_pages(self.pages_file)
        pages_registry.update_page("lupita", {"asset_id": LUPITA_AID}, pages_file=self.pages_file)

    def tearDown(self):
        self.tmp.cleanup()

    def test_normalization_helpers_and_idem_keys(self):
        self.assertEqual(engagement_ledger.normalize_actor("José"), "jose")
        self.assertEqual(engagement_ledger.normalize_actor("José\u200b  Pérez\ufeff..."), "jose perez")
        self.assertEqual(engagement_ledger.normalize_actor("Sandra…"), "sandra")
        self.assertEqual(engagement_ledger.normalize_actor("Sandra..."), "sandra")

        long_title = "Árbol   de  Gomitas " + ("x" * 80)
        pk = engagement_ledger.normalize_post_key(long_title)
        self.assertEqual(len(pk), 64)
        self.assertTrue(pk.startswith("arbol de gomitas"))

        self.assertEqual(engagement_ledger.hash_inbound(""), "")
        self.assertEqual(engagement_ledger.hash_inbound("   \u200b "), "")
        h1 = engagement_ledger.hash_inbound("Hola José, cuánto cuesta?")
        h2 = engagement_ledger.hash_inbound("hola  jose, cuanto cuesta?")
        self.assertEqual(len(h1), 16)
        self.assertEqual(h1, h2)

        # Public comment / c2dm keys include post_key; direct_dm ignores post_key
        k_c1 = engagement_ledger.make_idem_key(SOFIA_AID, "public_comment", "José...", "Reel A", "Precio")
        k_c2 = engagement_ledger.make_idem_key(SOFIA_AID, "public_comment", "jose", "Reel A", "precio")
        k_c3 = engagement_ledger.make_idem_key(SOFIA_AID, "public_comment", "jose", "Reel B", "precio")
        self.assertEqual(k_c1, k_c2)
        self.assertNotEqual(k_c1, k_c3)

        k_dm1 = engagement_ledger.make_idem_key(SOFIA_AID, "direct_dm", "Sandra...", "Ignored1", "Hola")
        k_dm2 = engagement_ledger.make_idem_key(SOFIA_AID, "direct_dm", "sandra", "Ignored2", "hola")
        self.assertEqual(k_dm1, k_dm2)

    def test_write_ahead_locks_and_cross_post_rules(self):
        with mock.patch.object(pages_registry, "PAGES_FILE", self.pages_file):
            # 1. public_comment: lock -> confirmed -> blocked even after 48h, allowed on different post
            intent1 = engagement_ledger.begin_send_intent(
                page_key="sofia",
                asset_id=SOFIA_AID,
                channel="public_comment",
                actor_name="José López...",
                post_title="Reel 1 — Cena Ligera",
                inbound_text="Quiero info",
                draft_text="Te escribí por mensaje privado!",
                score=85,
                tier="HOT",
                db_path=self.db_path,
            )
            self.assertTrue(intent1["allowed"])

            # While 'sending', duplicate intent is blocked immediately
            dup_inflight = engagement_ledger.begin_send_intent(
                page_key="sofia",
                asset_id=SOFIA_AID,
                channel="public_comment",
                actor_name="Jose Lopez",
                post_title="Reel 1 — Cena Ligera",
                inbound_text="Quiero info",
                db_path=self.db_path,
            )
            self.assertFalse(dup_inflight["allowed"])
            self.assertIn("sending", dup_inflight["reason"])

            engagement_ledger.finalize_send_confirmed(
                intent1["item_id"],
                intent1["attempt_id"],
                outbound_text="Te escribí por mensaje privado!",
                steps=[{"step": "submit_reply", "status": "ok"}],
                total_ms=420.5,
                db_path=self.db_path,
            )

            # Simulate >24h elapsed — STILL permanently blocked on same post!
            conn = engagement_ledger.init_ledger_db(self.db_path)
            old_ts = time.time() - 50 * 3600
            conn.execute(
                "UPDATE engagement_items SET replied_ts=?, updated_ts=? WHERE id=?",
                (old_ts, old_ts, intent1["item_id"]),
            )
            conn.commit()
            conn.close()

            blocked_same, reason_same = engagement_ledger.is_permanently_blocked(
                SOFIA_AID,
                "public_comment",
                "jose lopez",
                post_key="Reel 1 — Cena Ligera",
                inbound_text="Quiero info",
                db_path=self.db_path,
            )
            self.assertTrue(blocked_same)
            self.assertIn("replied", reason_same)

            # Different post/Reel is ALLOWED for the same commenter
            blocked_diff, _ = engagement_ledger.is_permanently_blocked(
                SOFIA_AID,
                "public_comment",
                "jose lopez",
                post_key="Reel 2 — Desayuno",
                inbound_text="Info por favor",
                db_path=self.db_path,
            )
            self.assertFalse(blocked_diff)

            # 2. c2dm: Elvia Ruiz no 'Send message' button skip prevents looping
            elvia = engagement_ledger.begin_send_intent(
                page_key="sofia",
                asset_id=SOFIA_AID,
                channel="c2dm",
                actor_name="Elvia Ruiz",
                post_title="Reel 1 — Cena Ligera",
                inbound_text="Me interesa",
                db_path=self.db_path,
            )
            self.assertTrue(elvia["allowed"])
            engagement_ledger.abort_before_submit(
                elvia["item_id"],
                elvia["attempt_id"],
                reason="No 'Send message' button on comment",
                mark_skipped=True,
                db_path=self.db_path,
            )
            # Even if scanner re-scans Elvia Ruiz with needs_reply=True, skip lock is preserved!
            engagement_ledger.record_scan_items(
                "sofia",
                SOFIA_AID,
                "c2dm",
                [{"actor_name": "Elvia Ruiz", "post_title": "Reel 1 — Cena Ligera", "inbound_text": "Me interesa", "needs_reply": True}],
                db_path=self.db_path,
            )
            elvia_blk, elvia_rsn = engagement_ledger.is_permanently_blocked(
                SOFIA_AID,
                "c2dm",
                "Elvia Ruiz",
                post_key="Reel 1 — Cena Ligera",
                inbound_text="Me interesa",
                db_path=self.db_path,
            )
            self.assertTrue(elvia_blk)
            self.assertIn("no Send message", elvia_rsn)

            # 3. direct_dm: same inbound blocked after replied; genuinely NEW message allowed; unconfirmed_locked blocks all
            dm1 = engagement_ledger.begin_send_intent(
                page_key="carlos",
                asset_id=CARLOS_AID,
                channel="direct_dm",
                actor_name="María García",
                inbound_text="Cuánto vale?",
                db_path=self.db_path,
            )
            self.assertTrue(dm1["allowed"])
            engagement_ledger.finalize_send_confirmed(
                dm1["item_id"], dm1["attempt_id"], outbound_text="Aquí tienes el enlace", db_path=self.db_path
            )
            # Same message blocked
            blk_dm_same, _ = engagement_ledger.is_permanently_blocked(
                CARLOS_AID, "direct_dm", "Maria Garcia...", inbound_text="Cuánto vale?", db_path=self.db_path
            )
            self.assertTrue(blk_dm_same)
            # New question allowed while previous was cleanly 'replied'
            blk_dm_new, _ = engagement_ledger.is_permanently_blocked(
                CARLOS_AID, "direct_dm", "Maria Garcia", inbound_text="Ya compré, cómo las tomo?", db_path=self.db_path
            )
            self.assertFalse(blk_dm_new)

            # Unconfirmed locked blocks even new messages
            dm2 = engagement_ledger.begin_send_intent(
                page_key="carlos",
                asset_id=CARLOS_AID,
                channel="direct_dm",
                actor_name="Maria Garcia",
                inbound_text="Ya compré, cómo las tomo?",
                db_path=self.db_path,
            )
            self.assertTrue(dm2["allowed"])
            engagement_ledger.finalize_send_unconfirmed_locked(
                dm2["item_id"], dm2["attempt_id"], outbound_text="2 gomitas al día", db_path=self.db_path
            )
            blk_dm_unconf, rsn_unconf = engagement_ledger.is_permanently_blocked(
                CARLOS_AID, "direct_dm", "Maria Garcia", inbound_text="Otra pregunta", db_path=self.db_path
            )
            self.assertTrue(blk_dm_unconf)
            self.assertIn("unconfirmed_locked", rsn_unconf)

    def test_boot_sweep_stale_sending_and_scan_never_downgrades(self):
        with mock.patch.object(pages_registry, "PAGES_FILE", self.pages_file):
            intent = engagement_ledger.begin_send_intent(
                page_key="lupita",
                asset_id=LUPITA_AID,
                channel="public_comment",
                actor_name="Rosa Morales",
                post_title="Reel Abuela",
                inbound_text="Jajaja yo quiero",
                db_path=self.db_path,
            )
            self.assertTrue(intent["allowed"])

            # Make it stale (>120s old)
            conn = engagement_ledger.init_ledger_db(self.db_path)
            stale_ts = time.time() - 300.0
            conn.execute(
                "UPDATE engagement_items SET last_attempt_ts=?, updated_ts=? WHERE id=?",
                (stale_ts, stale_ts, intent["item_id"]),
            )
            conn.commit()
            conn.close()

            swept = engagement_ledger.sweep_stale_sending_on_boot(max_age_sec=120.0, db_path=self.db_path)
            self.assertEqual(swept, 1)

            blk, rsn = engagement_ledger.is_permanently_blocked(
                LUPITA_AID,
                "public_comment",
                "Rosa Morales",
                post_key="Reel Abuela",
                inbound_text="Jajaja yo quiero",
                db_path=self.db_path,
            )
            self.assertTrue(blk)
            self.assertIn("unconfirmed_locked", rsn)

            # record_scan_items must NEVER downgrade unconfirmed_locked back to waiting
            engagement_ledger.record_scan_items(
                "lupita",
                LUPITA_AID,
                "public_comment",
                [{"actor_name": "Rosa Morales", "post_title": "Reel Abuela", "inbound_text": "Jajaja yo quiero", "needs_reply": True}],
                db_path=self.db_path,
            )
            ov = engagement_ledger.get_engagement_overview(page_key="lupita", db_path=self.db_path)
            self.assertEqual(ov["counts"]["locked"], 1)
            self.assertEqual(ov["counts"]["waiting"], 0)

    def test_historical_brave_sends_backfill(self):
        hist_db = self.tmp_dir / "historical.db"
        conn = block3_closer.init_db(hist_db)
        now = time.time() - 72 * 3600
        conn.execute(
            "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
            (now, "public_comment", SOFIA_AID, "Claudia Méndez", "¡Te mandé info!"),
        )
        conn.execute(
            "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
            (now, "c2dm", CARLOS_AID, "Pedro Ramírez", "Hola compa"),
        )
        conn.execute(
            "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,0)",
            (now, "public_comment", SOFIA_AID, "Unverified User", "never sent"),
        )
        conn.commit()
        conn.close()

        with mock.patch.object(pages_registry, "PAGES_FILE", self.pages_file):
            # First ledger init triggers one-time backfill
            engagement_ledger.init_ledger_db(hist_db).close()

            # Historical verified=1 actors are permanently blocked even with accent folding & any post_key
            b1, r1 = engagement_ledger.is_permanently_blocked(
                SOFIA_AID, "public_comment", "claudia mendez...", post_key="Any New Reel", db_path=hist_db
            )
            self.assertTrue(b1)
            self.assertIn("replied", r1)

            b2, _ = engagement_ledger.is_permanently_blocked(
                CARLOS_AID, "c2dm", "pedro ramirez", post_key="Any Reel", db_path=hist_db
            )
            self.assertTrue(b2)

            # verified=0 row was NOT migrated
            b3, _ = engagement_ledger.is_permanently_blocked(
                SOFIA_AID, "public_comment", "Unverified User", post_key="Any Reel", db_path=hist_db
            )
            self.assertFalse(b3)

    def test_overview_per_account_traces_and_operator_actions(self):
        with mock.patch.object(pages_registry, "PAGES_FILE", self.pages_file):
            # Sofia: 1 replied DM, 1 skipped evaluation
            i_sof = engagement_ledger.begin_send_intent(
                page_key="sofia",
                asset_id=SOFIA_AID,
                channel="direct_dm",
                actor_name="Ana Sofía",
                inbound_text="Info",
                db_path=self.db_path,
            )
            engagement_ledger.finalize_send_confirmed(
                i_sof["item_id"],
                i_sof["attempt_id"],
                outbound_text="Hola Ana!",
                steps=[{"step": "open_thread", "ms": 120}, {"step": "send", "ms": 300}],
                total_ms=420.0,
                db_path=self.db_path,
            )
            engagement_ledger.record_attempt_only(
                page_key="sofia",
                asset_id=SOFIA_AID,
                channel="public_comment",
                actor_name="Spam Bot",
                post_title="Reel 1",
                outcome="skipped",
                reason="Low intent spam",
                db_path=self.db_path,
            )

            # Carlos: 1 waiting scan item, 1 unconfirmed_locked
            engagement_ledger.record_scan_items(
                "carlos",
                CARLOS_AID,
                "direct_dm",
                [{"actor_name": "Roberto", "inbound_text": "Precio?", "needs_reply": True, "score": 80}],
                db_path=self.db_path,
            )
            i_car = engagement_ledger.begin_send_intent(
                page_key="carlos",
                asset_id=CARLOS_AID,
                channel="c2dm",
                actor_name="Luis",
                post_title="Reel Carlos",
                inbound_text="Envía link",
                db_path=self.db_path,
            )
            engagement_ledger.finalize_send_unconfirmed_locked(
                i_car["item_id"], i_car["attempt_id"], outbound_text="Listo", total_ms=800.0, db_path=self.db_path
            )

            # Lupita: 1 aborted failed_before_send
            i_lup = engagement_ledger.begin_send_intent(
                page_key="lupita",
                asset_id=LUPITA_AID,
                channel="public_comment",
                actor_name="Marta",
                post_title="Reel Lupita",
                inbound_text="Donde compro",
                db_path=self.db_path,
            )
            engagement_ledger.abort_before_submit(
                i_lup["item_id"], i_lup["attempt_id"], reason="ADB disconnected", db_path=self.db_path
            )

            ov = engagement_ledger.get_engagement_overview(db_path=self.db_path)
            self.assertTrue(ov["ok"])
            by_pk = {r["page_key"]: r for r in ov["per_account"]}
            self.assertEqual(set(by_pk.keys()), {"sofia", "carlos", "lupita"})
            self.assertEqual(by_pk["sofia"]["replied_dm_24h"], 1)
            self.assertEqual(by_pk["sofia"]["skipped_count"], 1)
            self.assertEqual(by_pk["sofia"]["avg_latency_ms"], 420.0)
            self.assertEqual(by_pk["carlos"]["waiting_dm"], 1)
            self.assertEqual(by_pk["carlos"]["locked_review_count"], 1)
            self.assertEqual(by_pk["lupita"]["failed_count"], 1)

            # Operator actions: unlock -> mark_confirmed -> lock_never
            unlock_res = engagement_ledger.operator_item_action(
                i_car["item_id"], "unlock", reason="Verified not sent", db_path=self.db_path
            )
            self.assertTrue(unlock_res["ok"])
            self.assertEqual(unlock_res["item"]["status"], "waiting")
            self.assertFalse(
                engagement_ledger.is_permanently_blocked(
                    CARLOS_AID, "c2dm", "Luis", post_key="Reel Carlos", inbound_text="Envía link", db_path=self.db_path
                )[0]
            )

            conf_res = engagement_ledger.operator_item_action(
                i_car["item_id"], "mark_confirmed", db_path=self.db_path
            )
            self.assertTrue(conf_res["ok"])
            self.assertEqual(conf_res["item"]["status"], "replied")

            lock_res = engagement_ledger.operator_item_action(
                i_car["item_id"], "lock_never", reason="Do not contact again", db_path=self.db_path
            )
            self.assertTrue(lock_res["ok"])
            self.assertEqual(lock_res["item"]["status"], "locked_never")
            # locked_never blocks across ALL posts for that actor+channel
            blk_all, _ = engagement_ledger.is_permanently_blocked(
                CARLOS_AID, "c2dm", "Luis", post_key="Totally Different Reel", db_path=self.db_path
            )
            self.assertTrue(blk_all)

            traces = engagement_ledger.get_item_traces(i_car["item_id"], db_path=self.db_path)
            self.assertGreaterEqual(len(traces), 4)
            self.assertEqual(traces[0]["trigger"], "operator")

            # Prune old attempts (>14 days) while keeping latest
            conn = engagement_ledger.init_ledger_db(self.db_path)
            old_ts = time.time() - 20 * 86400
            conn.execute(
                """
                INSERT INTO engagement_attempts(
                    attempt_id, item_id, idem_key, page_key, asset_id,
                    channel, actor_name, outcome, created_at
                ) VALUES ('att_old_1', 1, 'k1', 'sofia', ?, 'direct_dm', 'Old', 'skipped', ?)
                """,
                (SOFIA_AID, old_ts),
            )
            conn.commit()
            conn.close()
            pruned = engagement_ledger.prune_old_attempts(max_age_days=14.0, keep_latest=5, db_path=self.db_path)
            self.assertEqual(pruned, 1)

    def test_pages_registry_pause_dm_link_and_fail_closed_unknown_asset(self):
        pf = self.tmp_dir / "reg_v29.json"
        pages = pages_registry.load_pages(pf)
        by_pk = {p["page_key"]: p for p in pages}

        self.assertEqual(by_pk["sofia"]["dm_link"], "https://linktw.in/lpsneg")
        self.assertEqual(by_pk["carlos"]["dm_link"], "https://linktwin.co/slgfhg")
        self.assertEqual(by_pk["lupita"]["bio_link"], "https://linktwin.co/zrpgtq")
        self.assertEqual(by_pk["lupita"]["dm_link"], "https://linktwin.co/dfmzia")
        self.assertFalse(by_pk["sofia"]["dm_paused"])
        self.assertFalse(by_pk["sofia"]["comments_paused"])

        # Pause DM only for Carlos
        res_dm = pages_registry.set_page_block_pause("carlos", "dm", True, pages_file=pf)
        self.assertTrue(res_dm["ok"])
        self.assertTrue(pages_registry.is_page_block_paused("carlos", "dm", pages_file=pf))
        self.assertFalse(pages_registry.is_page_block_paused("carlos", "comments", pages_file=pf))
        self.assertFalse(pages_registry.is_page_block_paused("sofia", "dm", pages_file=pf))

        # Pause both for Sofia, then resume comments only
        pages_registry.set_page_block_pause("sofia", "both", True, pages_file=pf)
        self.assertTrue(pages_registry.is_page_block_paused("sofia", "both", pages_file=pf))
        pages_registry.set_page_block_pause("sofia", "comments", False, pages_file=pf)
        self.assertTrue(pages_registry.is_page_block_paused("sofia", "dm", pages_file=pf))
        self.assertFalse(pages_registry.is_page_block_paused("sofia", "comments", pages_file=pf))

        # Enabling disabled auto_ramp page without warmup_started_at sets warmup_started_at = time.time()
        raw = json.loads(pf.read_text(encoding="utf-8"))
        for item in raw:
            if item["page_key"] == "lupita":
                item.pop("warmup_started_at", None)
                item["enabled"] = False
                item["asset_id"] = LUPITA_AID
        pf.write_text(json.dumps(raw), encoding="utf-8")
        # Direct update_page sets warmup_started_at when enabling first time
        raw2 = json.loads(pf.read_text(encoding="utf-8"))
        for item in raw2:
            if item["page_key"] == "lupita":
                item["warmup_started_at"] = 0
                item["enabled"] = False
        pf.write_text(json.dumps(raw2), encoding="utf-8")
        upd = pages_registry.update_page("lupita", {"enabled": True, "dm_link": "https://linktwin.co/new"}, pages_file=pf)
        self.assertTrue(upd["ok"])
        self.assertGreater(upd["page"]["warmup_started_at"], 1700000000.0)
        self.assertEqual(upd["page"]["dm_link"], "https://linktwin.co/new")

        # Fail-closed unknown asset_id -> conservative Warmup caps instead of Sofia's Mature caps
        unk = pages_registry.get_effective_page_limits_by_asset("999999999999999", pages_file=pf)
        self.assertEqual(unk["daily_reel_cap"], 2)
        self.assertEqual((unk["dm_hr_cap"], unk["dm_day_cap"]), (6, 35))
        self.assertEqual((unk["c2dm_hr_cap"], unk["c2dm_day_cap"]), (3, 20))
        self.assertEqual((unk["public_hr_cap"], unk["public_day_cap"]), (8, 45))
        self.assertEqual(unk["ramp_label"], "Unknown (Fail-Closed)")

        empty_aid = pages_registry.get_effective_page_limits_by_asset("", pages_file=pf)
        self.assertEqual(empty_aid["ramp_label"], "Unknown (Fail-Closed)")


if __name__ == "__main__":
    unittest.main()
