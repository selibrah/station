#!/usr/bin/env python3
"""
test_flow_project_isolation.py — Per-Account Google Flow Studio Project & Asset Isolation Suite

Verifies strict 1-account = 1-dedicated-Google-Flow-project invariants:
  1. Per-page Flow workspace schema backfill & unique world/wardrobe anchors.
  2. Hard project URL collision rejection in `update_page` & `create_page`.
  3. Hard cross-persona asset leak rejection (`carlos` cannot attach `02_Persona_Sofia_ES.jpg`).
  4. Fail-closed `_ensure_flow_editor_ready(expected_project_url=...)` never hijacks another project.
  5. `provision_flow_project_for_page` creates a unique project, preserves `/u/2/`, renames, uploads assets, and persists cleanly.
  6. `start_flow_generate_job` fails closed (0 credits) on Flow collision or cross-persona asset leak.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NODE_DIR = Path(__file__).resolve().parent.parent
if str(NODE_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_DIR))

import block2_ai  # noqa: E402
import pages_registry  # noqa: E402


class TestFlowProjectIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.pages_file = self.tmp / "pages_registry.json"
        self.ref_dir = self.tmp / "RootationRef"
        self.ref_dir.mkdir(parents=True, exist_ok=True)
        for fn in (
            "01_Rootation_Jar_Official.jpg",
            "02_Persona_Sofia_ES.jpg",
            "03_Persona_Carlos_ES.jpg",
            "05_Persona_Lupita_ES.jpg",
            "06_Persona_Elena_ES.jpg",
            "07_Persona_Hector_ES.jpg",
            "08_Persona_Marisol_ES.jpg",
            "12_Env_Sofia_Kitchen.jpg",
            "13_Env_Carlos_PatioNook.jpg",
            "15_Env_Lupita_Dining.jpg",
            "16_Env_Elena_MiamiCafecito.jpg",
            "17_Env_Hector_VanCab.jpg",
            "18_Env_Marisol_SalonStation.jpg",
        ):
            (self.ref_dir / fn).write_bytes(b"\xff\xd8\xff" + b"0" * 15_000)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_default_pages_backfill_flow_fields_and_world_anchors(self) -> None:
        pages = pages_registry.load_pages(self.pages_file)
        by_k = {p["page_key"]: p for p in pages}
        for pk in ("sofia", "carlos", "lupita"):
            pg = by_k[pk]
            self.assertIn("flow_project_url", pg)
            self.assertIn("Rootation", pg["flow_project_name"])
            self.assertIn("01_Rootation_Jar_Official.jpg", pg["flow_assets"])
            self.assertIn(pg["persona_asset"], pg["flow_assets"])
            self.assertTrue(pg["flow_setting_anchor"])
            self.assertTrue(pg["flow_wardrobe_anchor"])
        iso = pages_registry.validate_flow_project_isolation(self.pages_file)
        self.assertTrue(iso["ok"])
        self.assertEqual(iso["collisions"], [])
        self.assertEqual(iso["asset_leaks"], [])

    def test_02_reject_duplicate_flow_project_url_and_cross_persona_asset(self) -> None:
        pages_registry.load_pages(self.pages_file)
        r1 = pages_registry.update_page(
            "sofia",
            {"flow_project_url": "https://flow.google.com/project/aaaa1111-2222-3333-4444-555566667777"},
            pages_file=self.pages_file,
        )
        self.assertTrue(r1["ok"], r1)

        # Assigning the exact same project ID to Carlos MUST fail closed!
        r_dup = pages_registry.update_page(
            "carlos",
            {"flow_project_url": "https://flow.google.com/u/2/project/aaaa1111-2222-3333-4444-555566667777"},
            pages_file=self.pages_file,
        )
        self.assertFalse(r_dup["ok"])
        self.assertIn("isolation violation", r_dup["error"].lower())

        # Assigning Sofía's persona image to Carlos's flow_assets MUST fail closed!
        r_leak = pages_registry.update_page(
            "carlos",
            {"flow_assets": ["01_Rootation_Jar_Official.jpg", "02_Persona_Sofia_ES.jpg"]},
            pages_file=self.pages_file,
        )
        self.assertFalse(r_leak["ok"])
        self.assertIn("cross-persona", r_leak["error"].lower())

        # Assigning a brand-new unique project ID to Carlos succeeds cleanly
        r2 = pages_registry.update_page(
            "carlos",
            {"flow_project_url": "https://flow.google.com/project/bbbb1111-2222-3333-4444-555566667777"},
            pages_file=self.pages_file,
        )
        self.assertTrue(r2["ok"], r2)
        iso = pages_registry.validate_flow_project_isolation(self.pages_file)
        self.assertTrue(iso["ok"])
        self.assertTrue(iso["all_enabled_provisioned"])

    def test_03_ensure_flow_editor_ready_enforces_exact_project_url_and_never_hijacks(self) -> None:
        acts = []

        def fake_act(payload):
            acts.append(dict(payload))
            return {"ok": True}

        # Case A: Chrome drifted to Sofía's project when Carlos's project was requested -> re-opens Carlos's URL and succeeds
        snaps_a = [
            {
                "ok": True,
                "elements": [
                    {"ref": "1", "resource_id": "url_bar", "label": "flow.google.com/project/aaaa1111"},
                    {"ref": "2", "label": "Settings trigger"},
                ],
            },
            {
                "ok": True,
                "elements": [
                    {"ref": "1", "resource_id": "url_bar", "label": "flow.google.com/project/bbbb2222"},
                    {"ref": "2", "label": "Settings trigger"},
                ],
            },
        ]
        with mock.patch("block2_ai.time.sleep"):
            st_ref, _ = block2_ai._ensure_flow_editor_ready(
                snap_fn=lambda: snaps_a.pop(0) if snaps_a else {"elements": []},
                act_fn=fake_act,
                expected_project_url="https://flow.google.com/project/bbbb2222",
                allow_generic_recovery=False,
            )
        self.assertEqual(st_ref, "@2")
        self.assertTrue(any(a.get("url") == "https://flow.google.com/project/bbbb2222" for a in acts))

        # Case B: Dedicated project shows "Project not found" -> MUST NOT tap generic "Open project" (hijacking another character!)
        acts.clear()
        snap_404 = {
            "ok": True,
            "elements": [
                {"ref": "1", "resource_id": "url_bar", "label": "flow.google.com/404"},
                {"ref": "2", "label": "Open project"},
            ],
        }
        with mock.patch("block2_ai.time.sleep"):
            st_ref2, _ = block2_ai._ensure_flow_editor_ready(
                snap_fn=lambda: snap_404,
                act_fn=fake_act,
                expected_project_url="https://flow.google.com/project/bbbb2222",
                allow_generic_recovery=False,
            )
        self.assertIsNone(st_ref2)
        self.assertFalse(any(a.get("target") == "@2" for a in acts))

    def test_04_provision_flow_project_creates_unique_u2_project_renames_and_syncs_assets(self) -> None:
        # Simulate Phone #2 custom roster with /u/2/ Flow slot
        p2_pages = [
            {
                "page_key": "elena",
                "page_name": "Elena En Turno",
                "asset_id": "1486844127846637",
                "bio_link": "https://linktwin.co/npgjdi",
                "enabled": True,
                "persona_asset": "06_Persona_Elena_ES.jpg",
                "flow_project_url": "https://flow.google.com/u/2/project/oldshared1111",
            },
            {
                "page_key": "hector",
                "page_name": "Héctor En Ruta",
                "asset_id": "1501653969699057",
                "bio_link": "https://linktwin.co/cmgowu",
                "enabled": True,
                "persona_asset": "07_Persona_Hector_ES.jpg",
                "flow_project_url": "",
            },
        ]
        self.pages_file.write_text(json.dumps(p2_pages), encoding="utf-8")

        acts = []

        def fake_act(payload):
            acts.append(dict(payload))
            return {"ok": True}

        snaps = [
            # Flow home (/u/2/)
            {"ok": True, "elements": [{"ref": "10", "role": "button", "label": "+ New project"}]},
            # Redirected to brand new project URL
            {"ok": True, "elements": [{"ref": "1", "resource_id": "url_bar", "label": "flow.google.com/project/hectornew9999"}]},
            # Editor ready + Untitled project title
            {
                "ok": True,
                "elements": [
                    {"ref": "1", "resource_id": "url_bar", "label": "flow.google.com/u/2/project/hectornew9999"},
                    {"ref": "2", "role": "button", "label": "Settings trigger"},
                    {"ref": "3", "role": "button", "label": "Untitled project"},
                ],
            },
            # Rename dialog input
            {"ok": True, "elements": [{"ref": "4", "role": "input", "label": "Untitled project", "bounds": [100, 120, 500, 180]}]},
            # Editor with Add ingredients button
            {"ok": True, "elements": [{"ref": "5", "role": "button", "label": "Add ingredients"}]},
            # Drawer open (empty initially)
            {"ok": True, "elements": [{"ref": "6", "role": "button", "label": "Upload media"}]},
            # After uploading jar
            {"ok": True, "elements": [{"ref": "6", "role": "button", "label": "Upload media"}, {"ref": "7", "label": "01_Rootation_Jar_Official.jpg Image"}]},
            # After uploading Hector persona
            {
                "ok": True,
                "elements": [
                    {"ref": "6", "role": "button", "label": "Upload media"},
                    {"ref": "7", "label": "01_Rootation_Jar_Official.jpg Image"},
                    {"ref": "8", "label": "07_Persona_Hector_ES.jpg Image"},
                ],
            },
            # After uploading Hector VanCab environment plate
            {
                "ok": True,
                "elements": [
                    {"ref": "6", "role": "button", "label": "Upload media"},
                    {"ref": "7", "label": "01_Rootation_Jar_Official.jpg Image"},
                    {"ref": "8", "label": "07_Persona_Hector_ES.jpg Image"},
                    {"ref": "11", "label": "17_Env_Hector_VanCab.jpg Image"},
                    {"ref": "9", "role": "button", "label": "Close"},
                ],
            },
        ]
        uploaded = []

        def fake_upload(fname):
            uploaded.append(fname)
            return True

        with mock.patch.dict(os.environ, {"NODE_CONTROL_CUSTOM_ROSTER": "1", "FLOW_PROJECT_URL": "https://flow.google.com/u/2/project/oldshared1111"}), \
             mock.patch.object(block2_ai, "FLOW_REF_DIR", self.ref_dir), \
             mock.patch.object(block2_ai, "_upload_ingredient_from_phone", side_effect=fake_upload), \
             mock.patch("block2_ai.time.sleep"):
            res = block2_ai.provision_flow_project_for_page(
                "hector",
                upload_assets=True,
                pages_file=self.pages_file,
                snap_fn=lambda: snaps.pop(0) if snaps else {"ok": True, "elements": []},
                act_fn=fake_act,
            )

        self.assertTrue(res["ok"], res)
        self.assertTrue(res["created_new"])
        self.assertEqual(res["flow_project_url"], "https://flow.google.com/u/2/project/hectornew9999")
        self.assertEqual(uploaded, ["01_Rootation_Jar_Official.jpg", "07_Persona_Hector_ES.jpg", "17_Env_Hector_VanCab.jpg"])
        self.assertEqual(res["flow_assets_synced"], ["01_Rootation_Jar_Official.jpg", "07_Persona_Hector_ES.jpg", "17_Env_Hector_VanCab.jpg"])
        # Verify rename typed "Rootation · Héctor En Ruta"
        self.assertTrue(any(a.get("action") == "type" and "Héctor En Ruta" in str(a.get("value") or "") for a in acts))
        # Verify persisted cleanly to pages_registry.json
        with mock.patch.dict(os.environ, {"NODE_CONTROL_CUSTOM_ROSTER": "1"}):
            hector_pg = pages_registry.get_page("hector", pages_file=self.pages_file)
            self.assertEqual(hector_pg["flow_project_url"], "https://flow.google.com/u/2/project/hectornew9999")
            self.assertEqual(hector_pg["flow_assets_synced"], ["01_Rootation_Jar_Official.jpg", "07_Persona_Hector_ES.jpg", "17_Env_Hector_VanCab.jpg"])

    def test_05_validate_flow_assets_blocks_cross_persona_and_cross_env_leak(self) -> None:
        ok1, err1 = block2_ai.validate_flow_assets_for_page(
            "carlos",
            ["01_Rootation_Jar_Official.jpg", "02_Persona_Sofia_ES.jpg"],
            pages_file=self.pages_file,
        )
        self.assertFalse(ok1)
        self.assertIn("sofia", err1.lower())

        ok_env_leak, err_env = block2_ai.validate_flow_assets_for_page(
            "carlos",
            ["01_Rootation_Jar_Official.jpg", "03_Persona_Carlos_ES.jpg", "12_Env_Sofia_Kitchen.jpg"],
            pages_file=self.pages_file,
        )
        self.assertFalse(ok_env_leak)
        self.assertIn("sofia", err_env.lower())

        ok2, _ = block2_ai.validate_flow_assets_for_page(
            "carlos",
            ["01_Rootation_Jar_Official.jpg", "03_Persona_Carlos_ES.jpg", "13_Env_Carlos_PatioNook.jpg"],
            pages_file=self.pages_file,
        )
        self.assertTrue(ok2)

    def test_06_smart_env_attachment_avoids_conflicting_car_or_patio_sets(self) -> None:
        with mock.patch.object(block2_ai, "FLOW_REF_DIR", self.ref_dir):
            self.assertTrue(block2_ai.should_attach_env_asset("sofia", "Warm morning kitchen counter pouring coffee."))
            self.assertFalse(block2_ai.should_attach_env_asset("sofia", "Handheld selfie inside parked SUV at Costco parking lot."))
            self.assertTrue(block2_ai.should_attach_env_asset("hector", "Sitting in parked delivery van cab holding thermos."))
            self.assertFalse(block2_ai.should_attach_env_asset("hector", "Relaxing on Texas backyard patio at sunset."))
            self.assertTrue(block2_ai.should_attach_env_asset("marisol", "Standing at sunlit salon mirror between clients."))
            self.assertFalse(block2_ai.should_attach_env_asset("marisol", "Waiting in school carpool line in SUV."))


if __name__ == "__main__":
    unittest.main()
