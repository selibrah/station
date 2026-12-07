#!/usr/bin/env python3
"""
Regression tests for LEGO Brick #4 ("Smart Priority Router + VIP/Complaint Shield + Multi-Turn Closer Memory"):
  1. test_01_p0_shield_catches_plural_complaint_bulk_10_and_medical_and_auto_mutes
  2. test_02_priority_router_orders_p1_before_p2_p3_p4_and_blocks_p0
  3. test_03_multi_turn_prompt_injects_recent_transcript_and_anti_repetition_rule
  4. test_04_expanded_us_states_extract_north_carolina_and_puerto_rico
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block3_closer
import buyer_memory


class TestBrick4PriorityShieldMemory(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.orig_db = block3_closer.STATE_DB
        self.orig_mem_db = buyer_memory.STATE_DB
        self.db_path = self.tmp_path / "brick4.db"
        block3_closer.STATE_DB = self.db_path
        buyer_memory.STATE_DB = self.db_path
        buyer_memory.init_memory_db(self.db_path).close()

    def tearDown(self) -> None:
        block3_closer.STATE_DB = self.orig_db
        buyer_memory.STATE_DB = self.orig_mem_db
        self.tmp.cleanup()

    def test_01_p0_shield_catches_plural_complaint_bulk_10_and_medical_and_auto_mutes(self) -> None:
        now = time.time()
        cases = [
            ("Elisa Saeinz", "Buenas tardes, hice mi pedido hace 2 semanas y no me llegaron", "complaint"),
            ("Juan Mayorista", "Quiero comprar 10 frascos para revender en mi tienda", "bulk"),
            ("Maria Embarazo", "Hola estoy embarazada y quiero saber si las puedo tomar", "medical"),
        ]
        leads: list[dict] = []
        for name, msg, expected_kind in cases:
            prof = buyer_memory.ingest_buyer_touchpoint(
                name,
                inbound_messages=[msg],
                page_key="sofia",
                db_path=self.db_path,
            )
            vip = prof["vip_alert"]
            self.assertTrue(vip, f"Expected vip_alert for {name}: {msg}")
            if expected_kind == "complaint":
                self.assertIn("Complaint", vip)
            elif expected_kind == "bulk":
                self.assertIn("Bulk", vip)
            else:
                self.assertIn("Medical", vip)
            self.assertTrue(prof["human_muted"], f"Expected 24h auto-mute for P0 buyer {name}")
            self.assertGreaterEqual(prof["human_muted_until"], now + 86000.0)
            self.assertTrue(buyer_memory.is_p0_human_hold_alert(vip, msg))

            # Build lead both WITH prof flags and WITHOUT human_muted (raw inbox double-safety belt check)
            leads.append({
                "buyer": name,
                "preview": msg,
                "needs_reply": True,
                "score": 96,
                "human_muted": False,
                "vip_alert": "",
            })

        # Double safety belt: even if human_muted=False and vip_alert="" on raw lead dict, P0_HOLD blocks all 3!
        for ld in leads:
            lane, rank = block3_closer.classify_priority_lane(ld)
            self.assertEqual(lane, "P0_HOLD")
            self.assertEqual(rank, 0)

        picked = block3_closer.select_auto_candidates(leads, min_score=65, max_per_sweep=3)
        self.assertEqual(picked, [])

        # Confirm 2-3 bottles (without wholesale) still triggers VIP alert but does NOT trigger 24h P0 auto-mute
        prof_3 = buyer_memory.ingest_buyer_touchpoint(
            "Rosa Familia",
            inbound_messages=["Quiero 3 frascos para mi casa"],
            page_key="sofia",
            db_path=self.db_path,
        )
        self.assertIn("Bulk", prof_3["vip_alert"])
        self.assertFalse(buyer_memory.is_p0_human_hold_alert(prof_3["vip_alert"], "Quiero 3 frascos para mi casa"))
        self.assertFalse(prof_3["human_muted"])

    def test_02_priority_router_orders_p1_before_p2_p3_p4_and_blocks_p0(self) -> None:
        leads = [
            {
                "buyer": "P0 Complaint",
                "preview": "Elisa dice que no me llegaron las gomitas",
                "needs_reply": True,
                "score": 99,
                "is_backlog": False,
            },
            {
                "buyer": "P4 Backlog",
                "preview": "Info por favor",
                "needs_reply": True,
                "score": 80,
                "is_backlog": True,
                "is_unread": True,
            },
            {
                "buyer": "P3 Peru",
                "preview": "Cuanto cuesta con envio a Lima Peru?",
                "needs_reply": True,
                "score": 89,
                "is_backlog": False,
            },
            {
                "buyer": "P2 Fresh",
                "preview": "Precio?",
                "needs_reply": True,
                "score": 82,
                "is_backlog": False,
            },
            {
                "buyer": "P1 North Carolina",
                "preview": "Hola soy de North Carolina quiero pedirlas",
                "needs_reply": True,
                "score": 84,
                "city_state": "North Carolina, US",
                "is_backlog": False,
            },
            {
                "buyer": "P1 Multi-Turn",
                "preview": "Y donde compro la tarjeta?",
                "needs_reply": True,
                "score": 78,
                "is_returning": True,
                "total_outbound": 1,
                "is_backlog": False,
            },
            {
                "buyer": "P5 Parked",
                "preview": "Sofía Bienestar: Aquí tienes el link",
                "needs_reply": False,
                "score": 10,
                "is_backlog": False,
            },
        ]

        lanes = {ld["buyer"]: block3_closer.classify_priority_lane(ld)[0] for ld in leads}
        self.assertEqual(lanes["P0 Complaint"], "P0_HOLD")
        self.assertEqual(lanes["P1 North Carolina"], "P1_HOT_US_OR_MULTITURN")
        self.assertEqual(lanes["P1 Multi-Turn"], "P1_HOT_US_OR_MULTITURN")
        self.assertEqual(lanes["P2 Fresh"], "P2_FRESH_INQUIRY")
        self.assertEqual(lanes["P3 Peru"], "P3_NON_US_LATAM")
        self.assertEqual(lanes["P4 Backlog"], "P4_BACKLOG_DRAIN")
        self.assertEqual(lanes["P5 Parked"], "P5_PARKED")

        picked = block3_closer.select_auto_candidates(
            leads,
            min_score=70,
            max_per_sweep=3,
            max_backlog_per_sweep=2,
        )
        self.assertEqual(
            [c["buyer"] for c in picked],
            ["P1 North Carolina", "P1 Multi-Turn", "P2 Fresh"],
        )

        # With wider sweep (6), P3 Peru comes before P4 Backlog, and P0/P5 remain blocked!
        picked_all = block3_closer.select_auto_candidates(
            leads,
            min_score=70,
            max_per_sweep=6,
            max_backlog_per_sweep=2,
        )
        self.assertEqual(
            [c["buyer"] for c in picked_all],
            ["P1 North Carolina", "P1 Multi-Turn", "P2 Fresh", "P3 Peru", "P4 Backlog"],
        )

    def test_03_multi_turn_prompt_injects_recent_transcript_and_anti_repetition_rule(self) -> None:
        buyer_memory.ingest_buyer_touchpoint(
            "Elena Morales",
            inbound_messages=["Hola cuanto cuesta el frasco en Texas?"],
            outbound_messages=["Hola Elena, cuesta alrededor de $32-$40 en Amazon EE. UU.: https://linktw.in/lpsneg"],
            page_key="sofia",
            db_path=self.db_path,
        )
        buyer_memory.ingest_buyer_touchpoint(
            "Elena Morales",
            inbound_messages=["No tengo tarjeta de credito, puedo pagar en efectivo?"],
            page_key="sofia",
            db_path=self.db_path,
        )

        prompt_block = buyer_memory.format_memory_and_persona_for_prompt("Elena Morales", db_path=self.db_path)
        self.assertIn("RECENT_CONVERSATION_TRANSCRIPT", prompt_block)
        self.assertIn("Hola cuanto cuesta el frasco en Texas?", prompt_block)
        self.assertIn("Hola Elena, cuesta alrededor de $32-$40", prompt_block)
        self.assertIn("No tengo tarjeta de credito", prompt_block)
        self.assertIn("MULTI-TURN RULE", prompt_block)
        self.assertIn("DO NOT repeat", prompt_block)

        turn1 = block3_closer.draft_deterministic_fallback(
            "Elena Morales",
            "No tengo tarjeta de credito, puedo pagar en efectivo?",
            page_key="sofia",
            dm_link="https://linktw.in/lpsneg",
            prior_outbound_count=0,
        )
        turn2 = block3_closer.draft_deterministic_fallback(
            "Elena Morales",
            "No tengo tarjeta de credito, puedo pagar en efectivo?",
            page_key="sofia",
            dm_link="https://linktw.in/lpsneg",
            prior_outbound_count=1,
        )
        self.assertTrue(turn1["lint_ok"])
        self.assertTrue(turn2["lint_ok"])
        self.assertFalse(turn1["multi_turn_followup"])
        self.assertTrue(turn2["multi_turn_followup"])
        self.assertNotEqual(turn1["draft_text"], turn2["draft_text"])
        self.assertFalse(turn2["draft_text"].startswith("Hola Elena,"))

        # Verify _generate_dm_draft wires prior_outbound_count into fallback when Pocket AI is offline
        with mock.patch.object(block3_closer, "_http_json", return_value=(False, 503, 5.0, {"ok": False})):
            gen = block3_closer._generate_dm_draft(
                buyer_name="Elena Morales",
                msgs=["No tengo tarjeta de credito, puedo pagar en efectivo?"],
                page_messages=["Hola Elena, cuesta alrededor de $32-$40"],
                page_name="Sofía Bienestar",
                page_key="sofia",
                dm_link="https://linktw.in/lpsneg",
                voice="warm",
                memory_block=prompt_block,
                steps=[],
                prior_outbound_count=1,
            )
        self.assertTrue(gen["lint_ok"])
        self.assertEqual(gen["draft_text"], turn2["draft_text"])

    def test_04_expanded_us_states_extract_north_carolina_and_puerto_rico(self) -> None:
        self.assertEqual(
            buyer_memory.extract_city_state("hola buenos dias soy de norte carolina"),
            "North Carolina, US",
        )
        self.assertEqual(
            buyer_memory.extract_city_state("escribo desde carolina del norte"),
            "North Carolina, US",
        )
        self.assertEqual(
            buyer_memory.extract_city_state("vivo en puerto rico y las quiero"),
            "Puerto Rico, US",
        )
        self.assertEqual(
            buyer_memory.extract_city_state("estoy en nuevo méxico"),
            "New Mexico, US",
        )
        self.assertEqual(
            buyer_memory.extract_city_state("estoy en kissimmee"),
            "Kissimmee, FL",
        )
        # New Mexico must NOT be misclassified as non-US LatAm ("mexico")
        self.assertEqual(block3_closer.detect_non_us_latam("vivo en nuevo mexico"), "")
        self.assertEqual(block3_closer.detect_non_us_latam("soy de norte carolina"), "")

        lead_nc = {
            "buyer": "Pedro NC",
            "preview": "hola buenos dias soy de norte carolina",
            "needs_reply": True,
            "score": 72,
            "is_backlog": False,
        }
        lane, rank = block3_closer.classify_priority_lane(lead_nc)
        self.assertEqual(lane, "P1_HOT_US_OR_MULTITURN")
        self.assertEqual(rank, 1)


if __name__ == "__main__":
    unittest.main()
