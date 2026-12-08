"""Regression test: Phone #2 custom-roster isolation via data/node.env even when shell omits env vars."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import pages_registry  # noqa: E402


class TestPhone2CustomRosterLock(unittest.TestCase):
    def test_01_sibling_node_env_blocks_default_page_injection(self):
        """Even without NODE_CONTROL_CUSTOM_ROSTER in os.environ, sibling data/node.env protects Phone #2 roster."""
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            (data_dir / "node.env").write_text(
                'export NODE_CONTROL_NODE_ID="phone2-redmi13c"\nexport NODE_CONTROL_CUSTOM_ROSTER="1"\n',
                encoding="utf-8",
            )
            pf = data_dir / "pages_registry.json"
            pf.write_text(
                json.dumps([
                    {"page_key": "elena", "page_name": "Elena En Turno", "asset_id": "1486844127846637", "enabled": True, "limits_v28_migrated": True},
                    {"page_key": "hector", "page_name": "Héctor En Ruta", "asset_id": "1501653969699057", "enabled": True, "limits_v28_migrated": True},
                    {"page_key": "marisol", "page_name": "Marisol Al Día", "asset_id": "1411160392088530", "enabled": True, "limits_v28_migrated": True},
                ]),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NODE_CONTROL_CUSTOM_ROSTER", None)
                pages = pages_registry.load_pages(pf)
            keys = [p["page_key"] for p in pages]
            self.assertEqual(keys, ["elena", "hector", "marisol"])
            # Also confirm disk JSON wasn't polluted
            disk_keys = [p["page_key"] for p in json.loads(pf.read_text(encoding="utf-8"))]
            self.assertEqual(disk_keys, ["elena", "hector", "marisol"])

    def test_02_standard_node_without_node_env_still_backfills_defaults(self):
        """Phone #1 without NODE_CONTROL_CUSTOM_ROSTER keeps normal default backfill behavior."""
        with tempfile.TemporaryDirectory() as td:
            pf = Path(td) / "pages_registry.json"
            pf.write_text(
                json.dumps([{"page_key": "sofia", "page_name": "Sofía Bienestar", "asset_id": "1538603465993151", "enabled": True}]),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NODE_CONTROL_CUSTOM_ROSTER", None)
                pages = pages_registry.load_pages(pf)
            keys = [p["page_key"] for p in pages]
            self.assertEqual(keys, ["sofia", "carlos", "lupita"])


if __name__ == "__main__":
    unittest.main()
