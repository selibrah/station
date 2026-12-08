#!/usr/bin/env python3
"""
Fault-injection & regression tests for LEGO Brick #5
("Safe 24h / 72h Ghosted-Buyer Recovery Nudge Engine"):
  1. test_01_eligibility_and_all_8_auto_cancel_rules
  2. test_02_rate_caps_4_per_hr_and_15_per_day_strictly_enforced
  3. test_03_6_thread_concurrent_race_guarantees_single_send_p_dup_0
  4. test_04_post_tap_crash_locks_unconfirmed_and_blocks_retry
  5. test_05_live_buyer_reply_pre_submit_aborts_nudge_cleanly
"""
from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block3_closer
import buyer_memory
import engagement_ledger
import pipeline_guardrails


def _seed_buyer(
    db_path: Path,
    name: str,
    *,
    page_key: str = "sofia",
    total_inbound: int = 1,
    total_outbound: int = 1,
    funnel_stage: str = "link_sent",
    stage_manual: int = 0,
    human_muted_until: float = 0.0,
    vip_alert: str = "",
    nudge_dismissed: int = 0,
    nudge_count: int = 0,
    last_inbound_at: float = 1000.0,
    last_outbound_at: float = 1100.0,
    link_sent_at: float = 1100.0,
    last_nudge_at: float = 0.0,
    inbound_text: str = "Hola cuanto cuesta para Texas?",
    outbound_text: str = "Hola! Aqui tienes el enlace de Amazon EE. UU.: https://linktw.in/lpsneg",
) -> None:
    conn = buyer_memory.init_memory_db(db_path)
    try:
        bkey = buyer_memory._key(name)
        conn.execute(
            """
            INSERT INTO buyer_profiles (
                buyer_key, page_key, display_name, first_name, persona_id, relationship_tier, funnel_stage,
                city_state, profile_bio, objections_json, notes_json, handling_guide, custom_tags_json,
                human_muted_until, vip_alert, total_inbound, total_outbound,
                first_seen_at, last_seen_at, last_inbound_at, last_outbound_at, link_sent_at,
                first_response_sec, nudge_count, last_nudge_at, nudge_dismissed, stage_updated_at, stage_manual, enriched_at
            ) VALUES (?, ?, ?, ?, 'ready_price_buyer', 'returning', ?, 'Texas, US', '', '[]', '[]', '', '[]',
                      ?, ?, ?, ?, ?, ?, ?, ?, ?, 60.0, ?, ?, ?, ?, ?, 0.0)
            """,
            (
                bkey, page_key, name, name.split()[0], funnel_stage,
                human_muted_until, vip_alert, total_inbound, total_outbound,
                last_inbound_at, max(last_inbound_at, last_outbound_at, last_nudge_at),
                last_inbound_at, last_outbound_at, link_sent_at,
                nudge_count, last_nudge_at, nudge_dismissed,
                max(last_outbound_at, last_nudge_at), stage_manual,
            ),
        )
        if inbound_text:
            conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'inbound', ?, ?)",
                (bkey, inbound_text, last_inbound_at),
            )
        if outbound_text:
            conn.execute(
                "INSERT OR IGNORE INTO buyer_messages(buyer_key, direction, body, ts) VALUES (?, 'outbound', ?, ?)",
                (bkey, outbound_text, last_outbound_at),
            )
        conn.commit()
    finally:
        conn.close()


class TestBrick5RecoveryNudge(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "brick5.db"
        self.breakers_path = self.tmp_path / "breakers.json"
        self.auto_cfg_path = self.tmp_path / "closer_auto.json"

        self.orig_b3_db = block3_closer.STATE_DB
        self.orig_mem_db = buyer_memory.STATE_DB
        self.orig_led_db = engagement_ledger.DEFAULT_DB_PATH
        self.orig_breakers = pipeline_guardrails.BREAKERS_PATH
        self.orig_auto_cfg = block3_closer.AUTO_CFG_FILE

        block3_closer.STATE_DB = self.db_path
        buyer_memory.STATE_DB = self.db_path
        engagement_ledger.DEFAULT_DB_PATH = self.db_path
        pipeline_guardrails.BREAKERS_PATH = self.breakers_path
        block3_closer.AUTO_CFG_FILE = self.auto_cfg_path

        buyer_memory.init_memory_db(self.db_path).close()
        engagement_ledger.init_ledger_db(self.db_path).close()

    def tearDown(self) -> None:
        block3_closer.STATE_DB = self.orig_b3_db
        buyer_memory.STATE_DB = self.orig_mem_db
        engagement_ledger.DEFAULT_DB_PATH = self.orig_led_db
        pipeline_guardrails.BREAKERS_PATH = self.orig_breakers
        block3_closer.AUTO_CFG_FILE = self.orig_auto_cfg
        self.tmp.cleanup()

    def test_01_eligibility_and_all_8_auto_cancel_rules(self) -> None:
        base = 1_800_000_000.0
        now = base + 80.0 * 3600.0  # 80h after initial inbound/outbound

        # Verify manual 1-tap default is strictly OFF
        cfg = block3_closer.load_auto_config()
        self.assertIs(cfg.get("auto_nudge_enabled"), False)
        self.assertIn("direct_dm_nudge", pipeline_guardrails.CHANNELS)

        # 8 exclusions (all silent >= 25h, but MUST be excluded!)
        _seed_buyer(self.db_path, "Ex1 ZeroInbound", total_inbound=0, last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex2 EmptyPage", page_key="", last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex2 UnknownPage", page_key="unknown", last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex3 Purchased", funnel_stage="purchased", stage_manual=1, last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex3 Closed", funnel_stage="closed", stage_manual=1, last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex4 HumanMuted", human_muted_until=now + 600.0, last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex5 VipHold", vip_alert="VIP Bulk / Multi-bottle buyer", last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex6 Dismissed", nudge_dismissed=1, last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex7 Max2", nudge_count=2, last_outbound_at=now - 80 * 3600, link_sent_at=now - 80 * 3600, last_nudge_at=now - 50 * 3600)
        _seed_buyer(self.db_path, "Ex8a BuyerReplied", last_inbound_at=now - 25 * 3600, last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)
        _seed_buyer(self.db_path, "Ex8b NoLink", last_outbound_at=now - 30 * 3600, link_sent_at=0.0, outbound_text="Hola!")
        _seed_buyer(self.db_path, "Ex8c LatAm", inbound_text="Envian a Bogota Colombia?", last_inbound_at=now - 31 * 3600, last_outbound_at=now - 30 * 3600, link_sent_at=now - 30 * 3600)

        # Cadence boundary checks
        _seed_buyer(self.db_path, "TooEarly R1", last_inbound_at=now - 20 * 3600, last_outbound_at=now - 19.5 * 3600, link_sent_at=now - 19.5 * 3600)
        _seed_buyer(self.db_path, "TooEarly R2PostR1", nudge_count=1, last_inbound_at=now - 76 * 3600, last_outbound_at=now - 75 * 3600, link_sent_at=now - 75 * 3600, last_nudge_at=now - 47.0 * 3600)

        # Eligible R1 (>=20h) and R2 (>=72h & >=48h post-R1)
        _seed_buyer(self.db_path, "Ana Eligible R1", page_key="sofia", last_inbound_at=now - 22 * 3600, last_outbound_at=now - 20.5 * 3600, link_sent_at=now - 20.5 * 3600)
        _seed_buyer(self.db_path, "Beto Eligible R2", page_key="carlos", nudge_count=1, last_inbound_at=now - 75 * 3600, last_outbound_at=now - 73.0 * 3600, link_sent_at=now - 73.0 * 3600, last_nudge_at=now - 49.0 * 3600)

        # Stats tracking rows (nudged & replied after nudge; nudged & won)
        _seed_buyer(self.db_path, "Clara WonNudge", page_key="sofia", funnel_stage="purchased", stage_manual=1, nudge_count=1, last_inbound_at=now - 2 * 3600, last_outbound_at=now - 40 * 3600, link_sent_at=now - 40 * 3600, last_nudge_at=now - 10 * 3600)

        res = buyer_memory.list_nudge_candidates("all", now=now, db_path=self.db_path)
        self.assertTrue(res["ok"])
        names = {c["display_name"]: c["round"] for c in res["candidates"]}
        self.assertEqual(names, {"Ana Eligible R1": 1, "Beto Eligible R2": 2})
        self.assertEqual(res["stats"]["eligible"], 2)
        self.assertEqual(res["stats"]["r1_eligible"], 1)
        self.assertEqual(res["stats"]["r2_eligible"], 1)
        self.assertEqual(res["stats"]["nudged_total"], 4)  # Ex7 Max2 + TooEarly R2PostR1 + Beto + Clara
        self.assertEqual(res["stats"]["replied_after_nudge"], 1)  # Clara
        self.assertEqual(res["stats"]["won_after_nudge"], 1)  # Clara
        self.assertEqual(res["stats"]["dismissed"], 1)  # Ex6 Dismissed

        # Draft R1 & R2 and verify compliance lint + 0 medical words + 0-link anti-spam contract
        d1 = block3_closer.draft_followup_nudge("Ana Eligible R1", round_num=1, page_key="sofia", now=now, db_path=self.db_path)
        self.assertTrue(d1["ok"])
        self.assertTrue(d1["lint_ok"])
        self.assertTrue(d1.get("allow_no_link"))
        self.assertNotIn("http", d1["reply_text"].lower())
        self.assertIn("enlace de arriba", d1["reply_text"].lower())
        self.assertNotIn("gift card", d1["reply_text"].lower())

        d2 = block3_closer.draft_followup_nudge("Beto Eligible R2", round_num=2, page_key="carlos", now=now, db_path=self.db_path)
        self.assertTrue(d2["ok"])
        self.assertTrue(d2["lint_ok"])
        self.assertTrue(d2.get("allow_no_link"))
        self.assertNotIn("http", d2["reply_text"].lower())
        self.assertIn("enlace de", d2["reply_text"].lower())

        # Dismissing Ana removes her immediately from candidates
        dis = buyer_memory.dismiss_nudge("Ana Eligible R1", note="Not interested", db_path=self.db_path)
        self.assertTrue(dis["ok"])
        res_after = buyer_memory.list_nudge_candidates("all", now=now, db_path=self.db_path)
        self.assertEqual([c["display_name"] for c in res_after["candidates"]], ["Beto Eligible R2"])

    def test_02_rate_caps_4_per_hr_and_15_per_day_strictly_enforced(self) -> None:
        now = 1_800_100_000.0
        aid = "1538603465993151"

        # Insert 4 nudges in the last hour -> 5th nudge in 1h MUST be blocked!
        for i in range(4):
            block3_closer.record_send(
                f"Buyer Hr {i}",
                "Hola linktw.in/lpsneg",
                kind="direct_dm_nudge",
                asset_id=aid,
                ts=now - (i + 1) * 300.0,
                db_path=self.db_path,
            )
        st_hr = block3_closer.get_rate_stats("direct_dm_nudge", db_path=self.db_path, asset_id=aid, now=now)
        self.assertFalse(st_hr["allowed"])
        self.assertEqual(st_hr["max_hr"], 4)
        self.assertEqual(st_hr["hr_count"], 4)
        self.assertIn("4/4", st_hr["reason"])

        # Fresh DB: spread 15 nudges across 24h (<=3/hr) -> 16th nudge in 24h MUST be blocked!
        db2 = self.tmp_path / "brick5_day.db"
        buyer_memory.init_memory_db(db2).close()
        for i in range(15):
            # Place 3 nudges per hour starting 2h..10h ago so hr_count == 0 at `now`
            hrs_ago = 2.0 + (i // 3) * 2.0
            block3_closer.record_send(
                f"Buyer Day {i}",
                "Hola linktw.in/lpsneg",
                kind="direct_dm_nudge",
                asset_id=aid,
                ts=now - hrs_ago * 3600.0 - (i % 3) * 60.0,
                db_path=db2,
            )
        st_day = block3_closer.get_rate_stats("direct_dm_nudge", db_path=db2, asset_id=aid, now=now)
        self.assertFalse(st_day["allowed"])
        self.assertEqual(st_day["max_day"], 15)
        self.assertEqual(st_day["day_count"], 15)
        self.assertIn("15/15", st_day["reason"])

    def test_03_6_thread_concurrent_race_guarantees_single_send_p_dup_0(self) -> None:
        aid = "1538603465993151"
        results: list[dict] = []
        lock = threading.Lock()
        barrier = threading.Barrier(6)

        def _worker(idx: int) -> None:
            barrier.wait()
            res = engagement_ledger.begin_send_intent(
                page_key="sofia",
                asset_id=aid,
                channel="direct_dm_nudge",
                actor_name="Lucia Morales",
                post_key="nudge:r1",
                inbound_text="Precio?",
                draft_text="Hola Lucia https://linktw.in/lpsneg",
                trigger="manual",
                db_path=self.db_path,
            )
            with lock:
                results.append(res)

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        winners = [r for r in results if r.get("allowed")]
        blocked = [r for r in results if not r.get("allowed")]
        self.assertEqual(len(winners), 1, f"Expected exactly 1 winner, got {results}")
        self.assertEqual(len(blocked), 5)

        # Also verify cross-channel safety: an active direct_dm sending/unconfirmed_locked blocks nudge R2!
        dm_intent = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id=aid,
            channel="direct_dm",
            actor_name="Rosa CrossLock",
            inbound_text="Hola info",
            draft_text="Hola Rosa https://linktw.in/lpsneg",
            db_path=self.db_path,
        )
        self.assertTrue(dm_intent["allowed"])
        cross_blk = engagement_ledger.begin_send_intent(
            page_key="sofia",
            asset_id=aid,
            channel="direct_dm_nudge",
            actor_name="Rosa CrossLock",
            post_key="nudge:r1",
            inbound_text="Hola info",
            draft_text="Hola Rosa nudge",
            db_path=self.db_path,
        )
        self.assertFalse(cross_blk["allowed"])
        self.assertIn("Cross-channel direct_dm lock", cross_blk["reason"])

    def test_04_post_tap_crash_locks_unconfirmed_and_blocks_retry(self) -> None:
        now = 1_800_200_000.0
        _seed_buyer(
            self.db_path,
            "Elena Crash",
            page_key="sofia",
            last_inbound_at=now - 26 * 3600,
            last_outbound_at=now - 24 * 3600,
            link_sent_at=now - 24 * 3600,
        )
        snap_thread = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1538603465993151"},
                {"ref": "e5", "role": "heading", "label": "Elena Crash", "bounds": [450, 180, 750, 230]},
                {"ref": "e10", "role": "text", "label": "Hola cuanto cuesta para Texas?", "bounds": [460, 420, 760, 480]},
                {"ref": "e11", "role": "text", "label": "Hola! Aqui tienes el enlace de Amazon EE. UU.: https://linktw.in/lpsneg", "bounds": [680, 560, 1010, 650]},
                {"ref": "e39", "role": "input", "label": "Reply in Messenger...", "bounds": [450, 1900, 950, 1980]},
            ],
        }
        snap_mid = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": snap_thread["elements"] + [
                {"ref": "e40", "role": "button", "label": "Send", "bounds": [960, 1900, 1040, 1980]},
            ],
        }

        def _fake_http(method: str, url: str, body=None, timeout: float = 10.0):
            if url.endswith("/snapshot"):
                return True, 200, 5.0, snap_thread
            if isinstance(body, dict) and body.get("action") == "type":
                return True, 200, 5.0, {"ok": True}
            if isinstance(body, dict) and body.get("action") == "tap" and body.get("target") == "@e40":
                # Simulate transport timeout right on Send tap -> ambiguous!
                return False, 0, 5.0, "Connection reset by peer"
            return True, 200, 5.0, {"ok": True}

        with mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http), \
             mock.patch.object(block3_closer, "_snap_brave", side_effect=[snap_thread, snap_mid]), \
             mock.patch("time.sleep", return_value=None):
            res1 = block3_closer.send_followup_nudge("Elena Crash", round_num=1, page_key="sofia", now=now, db_path=self.db_path)

        self.assertFalse(res1["ok"])
        self.assertFalse(res1["sent"])
        self.assertTrue(res1.get("unconfirmed_locked"))

        # Retry MUST be permanently blocked by engagement_ledger!
        blk, rsn = engagement_ledger.is_already_replied_or_locked(
            "1538603465993151", "direct_dm_nudge", "Elena Crash", post_key="nudge:r1", db_path=self.db_path
        )
        self.assertTrue(blk)
        self.assertIn("unconfirmed_locked", rsn)

        with mock.patch.object(block3_closer, "_snap_brave", return_value=snap_thread), \
             mock.patch("time.sleep", return_value=None):
            res2 = block3_closer.send_followup_nudge("Elena Crash", round_num=1, page_key="sofia", now=now + 60.0, db_path=self.db_path)
        self.assertFalse(res2["ok"])
        self.assertFalse(res2["sent"])
        self.assertTrue(res2.get("blocked"))

    def test_05_live_buyer_reply_pre_submit_aborts_nudge_cleanly(self) -> None:
        now = 1_800_300_000.0
        _seed_buyer(
            self.db_path,
            "Sofia LiveReply",
            page_key="sofia",
            last_inbound_at=now - 26 * 3600,
            last_outbound_at=now - 24 * 3600,
            link_sent_at=now - 24 * 3600,
        )
        # Live DOM shows a NEW inbound bubble from buyer BELOW our page bubble!
        snap_live_replied = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1538603465993151"},
                {"ref": "e5", "role": "heading", "label": "Sofia LiveReply", "bounds": [450, 180, 750, 230]},
                {"ref": "e10", "role": "text", "label": "Hola cuanto cuesta para Texas?", "bounds": [460, 420, 760, 480]},
                {"ref": "e11", "role": "text", "label": "Hola! Aqui tienes el enlace de Amazon EE. UU.: https://linktw.in/lpsneg", "bounds": [680, 560, 1010, 650]},
                {"ref": "e12", "role": "text", "label": "Perdon ya las ordene hoy en Amazon gracias!", "bounds": [460, 720, 780, 790]},
                {"ref": "e39", "role": "input", "label": "Reply in Messenger...", "bounds": [450, 1900, 950, 1980]},
            ],
        }

        act_calls: list[dict] = []

        def _track_http(method: str, url: str, body=None, timeout: float = 10.0):
            if method == "POST" and isinstance(body, dict):
                act_calls.append(body)
            return True, 200, 5.0, snap_live_replied

        with mock.patch.object(block3_closer, "_http_json", side_effect=_track_http), \
             mock.patch.object(block3_closer, "_snap_brave", return_value=snap_live_replied), \
             mock.patch("time.sleep", return_value=None):
            res = block3_closer.send_followup_nudge("Sofia LiveReply", round_num=1, page_key="sofia", now=now, db_path=self.db_path)

        self.assertFalse(res["ok"])
        self.assertFalse(res["sent"])
        self.assertTrue(res.get("nudge_cancelled_replied"))
        self.assertIn("Buyer already replied live", res.get("reason", ""))
        self.assertEqual(act_calls, [], "ZERO paste/send actions allowed when buyer replied live!")

        # Verify 0 sends recorded in brave_sends
        st = block3_closer.get_rate_stats("direct_dm_nudge", db_path=self.db_path, asset_id="1538603465993151", now=now)
        self.assertEqual(st["day_count"], 0)

    def test_06_nudge_auto_navigates_wrong_page_and_detects_oaxaca(self):
        """Live S20 FE catch: auto-navigate when Brave sits on Carlos Luhn-redacted page, and reject Oaxaca/Mexico."""
        self.assertEqual(block3_closer.detect_non_us_latam("Soy de Oaxaca a donde lo puedo conseguir"), "oaxaca")
        self.assertEqual(block3_closer.detect_non_us_latam("Saludos desde Tijuana"), "tijuana")
        self.assertEqual(block3_closer.detect_non_us_latam("Estoy en Santa Clara California"), "")

        snap_carlos_luhn = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=[REDACTED_CARD]"},
            ],
        }
        snap_sofia_ready = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1538603465993151"},
                {"ref": "e5", "role": "heading", "label": "Ramona Mendozca", "bounds": [450, 180, 750, 230]},
                {"ref": "e10", "role": "text", "label": "Cuanto cuestan", "bounds": [460, 420, 760, 480]},
                {"ref": "e11", "role": "text", "label": "Hola Ramona! Aqui tienes Amazon EE. UU.: https://linktw.in/lpsneg", "bounds": [680, 560, 1010, 650]},
                {"ref": "e39", "role": "input", "label": "Reply in Messenger...", "bounds": [450, 1900, 950, 1980]},
            ],
        }
        nav_calls: list[bool] = []

        def _fake_snap(ensure_open: bool = False, navigate_inbox: bool = False):
            nav_calls.append(bool(navigate_inbox))
            return snap_sofia_ready if navigate_inbox or any(nav_calls) else snap_carlos_luhn

        with mock.patch.object(block3_closer, "_snap_brave", side_effect=_fake_snap), \
             mock.patch("time.sleep", return_value=None):
            snap, active, aid, locked = block3_closer._open_verified_thread_for_nudge(
                "Ramona Mendozca",
                aid="1538603465993151",
                pname="Sofía Bienestar",
                pk="sofia",
            )
        self.assertIn(True, nav_calls, "Must auto-navigate Brave to target page inbox when on wrong page!")
        self.assertEqual(aid, "1538603465993151")
        self.assertEqual(locked, "Ramona Mendozca")

    def test_07_search_inbox_reanchors_ref_after_tap_zoom(self):
        """Live S20 FE catch: tapping Search (#js_26) shifts ref e17 -> e9 in tap snapshot_text; must type into @e9!"""
        snap_before = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e17", "role": "input", "resource_id": "js_26", "label": "Search", "bounds": [105, 362, 414, 381]},
            ],
        }
        snap_after_type = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e9", "role": "input", "resource_id": "js_26", "label": "Ramona Mendozca", "bounds": [238, 523, 934, 565]},
                {"ref": "e24", "role": "text", "label": "Ramona Mendozca", "bounds": [288, 660, 520, 700]},
            ],
        }
        calls: list[dict] = []

        def _fake_http(method: str, url: str, body=None, timeout: float = 10.0):
            calls.append(dict(body or {}))
            if (body or {}).get("action") == "tap":
                return True, 200, 4.0, {
                    "ok": True,
                    "snapshot_text": 'Pkg:com.brave.browser\n@e8 v "Search"\n@e9 i "Search" #js_26 [edit] [foc]\n',
                }
            return True, 200, 4.0, {"ok": True}

        with mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http), \
             mock.patch.object(block3_closer, "_snap_brave", return_value=snap_after_type), \
             mock.patch("time.sleep", return_value=None):
            out = block3_closer._search_inbox_for_buyer(snap_before, "Ramona Mendozca", full_name=True)

        self.assertEqual(calls[0]["action"], "tap")
        self.assertEqual(calls[0]["target"], "@e17")
        self.assertEqual(calls[1]["action"], "type")
        self.assertEqual(calls[1]["target"], "@e9")
        self.assertEqual(calls[1]["value"], "Ramona Mendozca")
        self.assertEqual(out["elements"][1]["label"], "Ramona Mendozca")

    def test_08_search_dropdown_people_messenger_match(self):
        """Live S20 FE catch: Meta renders Search match as composite PEOPLE · Messenger · <Prefix> button e23."""
        snap_dd = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e10", "role": "input", "label": "Lupe Heredia", "bounds": [238, 510, 713, 550]},
                {"ref": "e23", "role": "button", "label": "Search in Messenger and Instagram conversations · PEOPLE · Messenger · Lupe Here", "bounds": [146, 1038, 974, 1224]},
                {"ref": "e24", "role": "button", "label": "Search in Messenger and Instagram conversations", "bounds": [146, 1038, 974, 1162]},
            ],
        }
        m = block3_closer._find_search_dropdown_match(snap_dd, "Lupe Heredia")
        self.assertIsNotNone(m)
        self.assertEqual(m["tap_xy"], (560, 1193))
        self.assertEqual(m["search_all_ref"], "@e24")
        # Must NOT match a completely different buyer
        self.assertIsNone(block3_closer._find_search_dropdown_match(snap_dd, "Victor Menera"))

    def test_09_direct_left_pane_buyer_match_without_messenger_icon(self):
        """Live S20 FE catch: Rosa Paulino (e121) appears at x=127, y=1192..1210 without a Messenger icon."""
        snap_list = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e121", "role": "text", "label": "Rosa Paulino", "bounds": [127, 1192, 198, 1210]},
                {"ref": "e102", "role": "text", "label": "Maria Ambrosio", "bounds": [288, 2148, 482, 2148]},
            ],
        }
        m_vis = block3_closer._find_direct_left_pane_buyer_el(snap_list, "Rosa Paulino", require_visible=True)
        self.assertIsNotNone(m_vis)
        self.assertEqual(m_vis["ref"], "@e121")
        self.assertTrue(m_vis["visible"])
        # Clipped row (height 0 at y=2148) skipped when require_visible=True, matched when require_visible=False
        self.assertIsNone(block3_closer._find_direct_left_pane_buyer_el(snap_list, "Maria Ambrosio", require_visible=True))
        m_clip = block3_closer._find_direct_left_pane_buyer_el(snap_list, "Maria Ambrosio", require_visible=False)
        self.assertIsNotNone(m_clip)
        self.assertEqual(m_clip["ref"], "@e102")

    def test_10_medium_split_pane_x323_header_and_link_classification(self):
        """Live S20 FE catch: when reply input is at x=323, buyer header at x=340, y=235 must lock & linktw.in must be page_messages."""
        snap_med = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e96", "role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=1538603465993151&mailbox_id=1538603465993151"},
                {"ref": "e61", "role": "text", "label": "Rosa Paulino", "bounds": [340, 235, 510, 235]},
                {"ref": "e66", "role": "button", "label": "https://linktw.in/lpsneg", "bounds": [611, 235, 922, 235]},
                {"ref": "e67", "role": "image", "label": "Seen by Sofía Bienestar at Sun 23:56", "bounds": [947, 235, 977, 235]},
                {"ref": "e68", "role": "input", "label": "", "bounds": [323, 1179, 947, 1222]},
            ],
        }
        act = block3_closer.parse_active_thread(snap_med, "Sofía Bienestar")
        self.assertIn("Rosa Paulino", act["header_candidates"])
        self.assertNotIn("Rosa Paulino", act["buyer_messages"])
        self.assertIn("https://linktw.in/lpsneg", act["page_messages"])
        self.assertEqual(act["reply_ref"], "@e68")
        self.assertEqual(block3_closer.verify_header_lock(act, "Rosa Paulino"), "Rosa Paulino")

    def test_11_auto_nudge_daemon_slot_respects_toggle_and_fires_max_one(self):
        """Auto-Nudge slot sends 0 when auto_nudge_enabled=False, and at most 1 safe R1 nudge when True."""
        block3_closer._AUTO_STATE["recent_fail_buyers"] = {}
        fake_cands = {
            "candidates": [
                {"display_name": "Elena Morales", "page_key": "sofia", "round": 1},
                {"display_name": "Carmen Diaz", "page_key": "sofia", "round": 1},
            ]
        }
        with mock.patch.object(block3_closer.buyer_memory, "list_nudge_candidates", return_value=fake_cands), \
             mock.patch.object(block3_closer, "get_rate_stats", return_value={"allowed": True, "reason": "ok"}), \
             mock.patch.object(block3_closer, "is_closer_paused", return_value=False), \
             mock.patch.object(block3_closer, "_is_page_dm_paused", return_value=False), \
             mock.patch.object(block3_closer, "is_us_sleep_window", return_value=False), \
             mock.patch.object(block3_closer.pipeline_guardrails, "is_channel_open", return_value=(False, {})), \
             mock.patch.object(block3_closer, "send_followup_nudge", return_value={"ok": True, "sent": True, "latency_ms": 210.0}) as m_send:
            off_res = block3_closer._maybe_run_auto_nudge_slot("sofia", {"auto_nudge_enabled": False}, lambda *_a: None)
            self.assertFalse(off_res["ran"])
            m_send.assert_not_called()

            on_res = block3_closer._maybe_run_auto_nudge_slot("sofia", {"auto_nudge_enabled": True, "circadian_sleep_enabled": True}, lambda *_a: None)
            self.assertTrue(on_res["ran"])
            self.assertTrue(on_res["sent"])
            self.assertEqual(on_res["buyer"], "Elena Morales")
            m_send.assert_called_once_with("Elena Morales", round_num=1, page_key="sofia", trigger="auto")


if __name__ == "__main__":
    unittest.main()
