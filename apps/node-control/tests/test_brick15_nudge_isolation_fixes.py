"""Brick #15 regression tests: Auto-Nudge Header-Lock isolation, viewport-first targeting, and Search dropdown trailing-dot fix."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block3_closer  # noqa: E402


class TestBrick15NudgeIsolationFixes(unittest.TestCase):
    def setUp(self):
        block3_closer._AUTO_STATE["recent_fail_buyers"] = {}

    def test_01_auto_nudge_catches_header_lock_and_cools_down_buyer(self):
        """Header-Lock abort inside send_followup_nudge must be isolated and add 60m cooldown instead of crashing sweep."""
        logs: list[tuple[str, str]] = []
        cfg = {"auto_nudge_enabled": True, "circadian_sleep_enabled": False}
        fake_cands = {"candidates": [{"display_name": "Eliada Cruz", "round": 1}]}

        with (
            mock.patch.object(block3_closer, "is_closer_paused", return_value=False),
            mock.patch.object(block3_closer, "_is_page_dm_paused", return_value=False),
            mock.patch.object(block3_closer.pipeline_guardrails, "is_channel_open", return_value=(False, {})),
            mock.patch.object(block3_closer, "get_rate_stats", return_value={"allowed": True}),
            mock.patch.object(block3_closer.buyer_memory, "list_nudge_candidates", return_value=fake_cands),
            mock.patch.object(
                block3_closer,
                "send_followup_nudge",
                side_effect=block3_closer.CloserSafetyAbort("HEADER-LOCK ABORT: Could not verify 'Eliada Cruz'"),
            ),
        ):
            res = block3_closer._maybe_run_auto_nudge_slot("sofia", cfg, lambda lvl, m: logs.append((lvl, m)))

        self.assertTrue(res["ran"])
        self.assertFalse(res["sent"])
        self.assertTrue(res.get("skipped_header_lock"))
        self.assertEqual(res["buyer"], "Eliada Cruz")
        self.assertIn("nudge:eliada cruz", block3_closer._AUTO_STATE["recent_fail_buyers"])
        self.assertTrue(any(lvl == "warn" and "inbound DMs unaffected" in m for lvl, m in logs))

    def test_02_auto_nudge_reraises_meta_checkpoint_fail_closed(self):
        """Meta checkpoint walls must STILL propagate fail-closed to halt the closer."""
        cfg = {"auto_nudge_enabled": True, "circadian_sleep_enabled": False}
        fake_cands = {"candidates": [{"display_name": "Eliada Cruz", "round": 1}]}

        with (
            mock.patch.object(block3_closer, "is_closer_paused", return_value=False),
            mock.patch.object(block3_closer, "_is_page_dm_paused", return_value=False),
            mock.patch.object(block3_closer.pipeline_guardrails, "is_channel_open", return_value=(False, {})),
            mock.patch.object(block3_closer, "get_rate_stats", return_value={"allowed": True}),
            mock.patch.object(block3_closer.buyer_memory, "list_nudge_candidates", return_value=fake_cands),
            mock.patch.object(
                block3_closer,
                "send_followup_nudge",
                side_effect=block3_closer.CloserSafetyAbort("Meta checkpoint wall detected"),
            ),
        ):
            with self.assertRaises(block3_closer.CloserSafetyAbort):
                block3_closer._maybe_run_auto_nudge_slot("sofia", cfg, lambda *_: None)

    def test_03_auto_nudge_prioritizes_visible_viewport_buyer_first(self):
        """When multiple warm buyers are eligible, pick the one already visible in the live inbox viewport."""
        cfg = {"auto_nudge_enabled": True, "circadian_sleep_enabled": False}
        fake_cands = {
            "candidates": [
                {"display_name": "Eliada Cruz", "round": 1},
                {"display_name": "Rosa Paulino", "round": 1},
            ]
        }
        picked_buyers: list[str] = []

        def _fake_send(bname, **kwargs):
            picked_buyers.append(bname)
            return {"ok": True, "sent": True, "latency_ms": 120}

        with (
            mock.patch.object(block3_closer, "is_closer_paused", return_value=False),
            mock.patch.object(block3_closer, "_is_page_dm_paused", return_value=False),
            mock.patch.object(block3_closer.pipeline_guardrails, "is_channel_open", return_value=(False, {})),
            mock.patch.object(block3_closer, "get_rate_stats", return_value={"allowed": True}),
            mock.patch.object(block3_closer.buyer_memory, "list_nudge_candidates", return_value=fake_cands),
            mock.patch.object(block3_closer, "send_followup_nudge", side_effect=_fake_send),
        ):
            res = block3_closer._maybe_run_auto_nudge_slot(
                "sofia",
                cfg,
                lambda *_: None,
                visible_buyers={"rosa paulino"},
            )

        self.assertTrue(res["sent"])
        self.assertEqual(picked_buyers, ["Rosa Paulino"])

    def test_04_search_dropdown_matches_trailing_dot_truncation(self):
        """Live S20 FE capture: '... · PEOPLE · Messenger · Eliada ·' (trailing middot) must match 'Eliada Cruz'."""
        snap_dd = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e10", "role": "input", "label": "Eliada", "bounds": [238, 510, 713, 550]},
                {
                    "ref": "e23",
                    "role": "button",
                    "label": "Search in Messenger and Instagram conversations · PEOPLE · Messenger · Eliada ·",
                    "bounds": [146, 1040, 974, 1224],
                },
                {
                    "ref": "e24",
                    "role": "button",
                    "label": "Search in Messenger and Instagram conversations",
                    "bounds": [146, 1040, 974, 1167],
                },
            ],
        }
        m = block3_closer._find_search_dropdown_match(snap_dd, "Eliada Cruz")
        self.assertIsNotNone(m)
        self.assertEqual(m["ref"], "@e23")
        self.assertIsNone(block3_closer._find_search_dropdown_match(snap_dd, "Manuel Rodriguez"))

    def test_05_search_dismisses_instagram_banner_even_when_full_name_false(self):
        """open_and_draft_buyer calls _search_inbox_for_buyer(full_name=False); it must still tap 'Not now'."""
        acts: list[dict] = []

        def _fake_http(method, url, payload=None, timeout=8.0):
            acts.append(payload or {})
            return True, 200, "", {}

        snap_before = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e10", "role": "input", "label": "Search", "bounds": [238, 510, 713, 550]},
                {"ref": "e21", "role": "button", "label": "Not now", "bounds": [248, 923, 415, 993]},
            ],
        }
        snap_after = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e10", "role": "input", "label": "Search", "bounds": [238, 510, 713, 550]},
            ],
        }
        with (
            mock.patch.object(block3_closer, "_http_json", side_effect=_fake_http),
            mock.patch.object(block3_closer, "_snap_brave", return_value=snap_after),
            mock.patch.object(time, "sleep", return_value=None),
        ):
            block3_closer._search_inbox_for_buyer(snap_before, "Eliada Cruz", full_name=False)

        self.assertGreaterEqual(len(acts), 3)
        self.assertEqual(acts[0], {"action": "tap", "target": "@e21"})
        self.assertEqual(acts[1]["action"], "tap")
        self.assertEqual(acts[2]["action"], "type")


if __name__ == "__main__":
    unittest.main()
