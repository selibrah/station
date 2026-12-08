"""Regression test: Google Flow self-heals from Frames (Start/End) mode back to Ingredients mode."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block2_ai  # noqa: E402


class TestFlowFramesToIngredientsHeal(unittest.TestCase):
    def test_01_switches_frames_mode_to_ingredients_before_attaching(self):
        """When Flow opens in Frames mode (Start/End, no 'Add ingredients'), auto-toggle Settings -> Video -> Ingredients."""
        acts: list[dict] = []

        def _fake_act(payload):
            acts.append(payload)
            return {"ok": True}

        snaps = iter([
            # Initial snap: Frames mode (exact live S20 FE capture!)
            {
                "elements": [
                    {"ref": "e35", "role": "button", "label": "Start"},
                    {"ref": "e37", "role": "button", "label": "End"},
                    {"ref": "e39", "role": "button", "label": "Settings trigger"},
                ]
            },
            # After tapping Settings trigger: settings popover open
            {
                "elements": [
                    {"ref": "e50", "role": "button", "label": "Video"},
                    {"ref": "e51", "role": "button", "label": "Ingredients"},
                    {"ref": "e39", "role": "button", "label": "Settings trigger"},
                ]
            },
            # After closing Settings trigger: 'Add ingredients' is now visible!
            {
                "elements": [
                    {"ref": "e41", "role": "button", "label": "Add ingredients"},
                    {"ref": "e39", "role": "button", "label": "Settings trigger"},
                ]
            },
            # After tapping 'Add ingredients': drawer shows required jar asset
            {
                "elements": [
                    {"ref": "e60", "role": "button", "label": "Upload media"},
                    {"ref": "e61", "role": "button", "label": "01_Rootation_Jar_Official.jpg · Image"},
                ]
            },
            # After tapping asset: drawer shows active Ingredient chip
            {
                "elements": [
                    {"ref": "e62", "role": "button", "label": "Ingredient"},
                    {"ref": "e60", "role": "button", "label": "Upload media"},
                ]
            },
        ])

        with (
            mock.patch.object(block2_ai, "_phone_act", side_effect=_fake_act),
            mock.patch.object(block2_ai, "_phone_snap", side_effect=lambda: next(snaps)),
            mock.patch.object(time, "sleep", return_value=None),
        ):
            cnt = block2_ai._ensure_flow_ingredients_attached(["01_Rootation_Jar_Official.jpg"])

        self.assertEqual(cnt, 1)
        targets = [a.get("target") for a in acts]
        # Settings trigger -> Video -> Ingredients -> close Settings -> Add ingredients -> jar asset
        self.assertEqual(targets[:6], ["@e39", "@e50", "@e51", "@e39", "@e41", "@e61"])

    def test_02_still_fails_closed_if_add_ingredients_missing_after_toggle(self):
        """Must still raise fail-closed PRODUCT LOCK error if 'Add ingredients' never appears."""
        snaps = iter([
            {"elements": [{"ref": "e39", "role": "button", "label": "Settings trigger"}]},
            {"elements": [{"ref": "e50", "role": "button", "label": "Video"}, {"ref": "e39", "role": "button", "label": "Settings trigger"}]},
            {"elements": [{"ref": "e35", "role": "button", "label": "Start"}]},
        ])
        with (
            mock.patch.object(block2_ai, "_phone_act", return_value={"ok": True}),
            mock.patch.object(block2_ai, "_phone_snap", side_effect=lambda: next(snaps)),
            mock.patch.object(time, "sleep", return_value=None),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                block2_ai._ensure_flow_ingredients_attached(["01_Rootation_Jar_Official.jpg"])
        self.assertIn("Add ingredients", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
