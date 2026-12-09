#!/usr/bin/env python3
"""Unit tests for Block 13 multi-phone profile federation and Block 11 remote hosted_pages probing."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import block11_fleet  # noqa: E402
import block13_profiles  # noqa: E402


class _FakeResp:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class Block13FleetFederationTest(unittest.TestCase):
    def test_collect_profiles_overview_federates_remote_phone_and_rewrites_assets(self) -> None:
        local_stub = {
            "ok": True,
            "node_id": "s20fe",
            "node_label": "Phone #1 · Galaxy S20 FE",
            "nodes": [
                {
                    "node_id": "s20fe",
                    "node_label": "Phone #1 · Galaxy S20 FE",
                    "endpoint": "",
                    "is_local": True,
                    "ok": True,
                    "profiles_count": 1,
                    "active_count": 1,
                }
            ],
            "summary": {
                "total_profiles": 1,
                "active_profiles": 1,
                "total_ready_reels": 3,
                "total_scheduled": 1,
                "total_dms_today": 4,
                "dms_today": 4,
                "total_c2dm_today": 2,
                "c2dms_today": 2,
                "total_public_today": 5,
                "public_today": 5,
                "total_pub_today": 1,
                "nodes_online": 1,
                "nodes_total": 1,
            },
            "profiles": [
                {
                    "node_id": "s20fe",
                    "node_label": "Phone #1 · Galaxy S20 FE",
                    "is_remote": False,
                    "peer_endpoint": "",
                    "page_key": "sofia",
                    "page_name": "Sofía Bienestar",
                    "enabled": True,
                    "avatar_url": "api/v1/profiles/asset?key=sofia&kind=avatar",
                    "reels": [],
                }
            ],
        }
        peer_payload = {
            "ok": True,
            "node_id": "phone2-redmi13c",
            "node_label": "Phone #2 · Redmi 13C (4G)",
            "summary": {
                "total_profiles": 2,
                "active_profiles": 2,
                "total_ready_reels": 5,
                "total_scheduled": 2,
                "total_dms_today": 3,
                "total_c2dm_today": 1,
                "total_public_today": 4,
                "total_pub_today": 2,
            },
            "profiles": [
                {
                    "page_key": "elena",
                    "page_name": "Elena En Turno",
                    "enabled": True,
                    "avatar_url": "api/v1/profiles/asset?key=elena&kind=avatar",
                    "persona_url": "api/v1/profiles/asset?key=elena&kind=persona",
                    "jar_url": "api/v1/profiles/asset?key=jar&kind=jar",
                    "reels": [{"name": "elena_hook1.mp4", "thumb_url": "api/v1/block6/thumb?name=elena_hook1.mp4"}],
                },
                {
                    "page_key": "hector",
                    "page_name": "Héctor En Ruta",
                    "enabled": True,
                    "avatar_url": "api/v1/profiles/asset?key=hector&kind=avatar",
                    "persona_url": "api/v1/profiles/asset?key=hector&kind=persona",
                    "jar_url": "api/v1/profiles/asset?key=jar&kind=jar",
                    "reels": [],
                },
            ],
        }
        peers = [{"label": "Phone #2 · Redmi 13C (4G)", "endpoint": "https://jazolino-phone2.taile2f93c.ts.net/node-control"}]

        with mock.patch.object(block13_profiles, "collect_local_profiles_overview", return_value=local_stub), \
             mock.patch("block15_account_qa._safe_peer_endpoints", return_value=peers), \
             mock.patch("block15_account_qa.ensure_qa_peer_key", return_value="test-key"), \
             mock.patch("urllib.request.urlopen", return_value=_FakeResp(peer_payload)):
            ov = block13_profiles.collect_profiles_overview(include_peers=True)

        self.assertTrue(ov["ok"])
        self.assertEqual(ov["summary"]["total_profiles"], 3)
        self.assertEqual(ov["summary"]["active_profiles"], 3)
        self.assertEqual(ov["summary"]["total_ready_reels"], 8)
        self.assertEqual(ov["summary"]["total_scheduled"], 3)
        self.assertEqual(ov["summary"]["dms_today"], 7)
        self.assertEqual(ov["summary"]["c2dms_today"], 3)
        self.assertEqual(ov["summary"]["nodes_online"], 2)
        self.assertEqual(ov["summary"]["nodes_total"], 2)
        self.assertEqual(len(ov["nodes"]), 2)
        elena = next(p for p in ov["profiles"] if p["page_key"] == "elena")
        self.assertTrue(elena["is_remote"])
        self.assertEqual(elena["node_label"], "Phone #2 · Redmi 13C (4G)")
        self.assertIn("api/v1/profiles/peer-asset?endpoint=", elena["avatar_url"])
        self.assertIn("api/v1/reels/peer-thumb?endpoint=", elena["reels"][0]["thumb_url"])

    def test_collect_profiles_overview_gracefully_handles_offline_peer(self) -> None:
        local_stub = {
            "ok": True,
            "node_id": "s20fe",
            "node_label": "Phone #1 · Galaxy S20 FE",
            "nodes": [{"node_id": "s20fe", "node_label": "Phone #1 · Galaxy S20 FE", "ok": True, "profiles_count": 1, "active_count": 1}],
            "summary": {"total_profiles": 1, "active_profiles": 1, "total_ready_reels": 0, "total_scheduled": 0, "total_dms_today": 0, "total_c2dm_today": 0, "total_public_today": 0, "total_pub_today": 0},
            "profiles": [{"node_id": "s20fe", "page_key": "sofia", "enabled": True}],
        }
        peers = [{"label": "Phone #2 · Redmi 13C (4G)", "endpoint": "https://jazolino-phone2.taile2f93c.ts.net/node-control"}]
        with mock.patch.object(block13_profiles, "collect_local_profiles_overview", return_value=local_stub), \
             mock.patch("block15_account_qa._safe_peer_endpoints", return_value=peers), \
             mock.patch("block15_account_qa.ensure_qa_peer_key", return_value="test-key"), \
             mock.patch("urllib.request.urlopen", side_effect=OSError("unreachable")):
            ov = block13_profiles.collect_profiles_overview(include_peers=True)

        self.assertEqual(ov["summary"]["nodes_online"], 1)
        self.assertEqual(ov["summary"]["nodes_total"], 2)
        self.assertFalse(ov["nodes"][1]["ok"])
        self.assertEqual(len(ov["profiles"]), 1)

    def test_collect_federated_profile_videos_proxies_remote_page(self) -> None:
        ep = "https://jazolino-phone2.taile2f93c.ts.net/node-control"
        remote_vid_resp = {
            "ok": True,
            "page": {"page_key": "elena", "page_name": "Elena En Turno", "avatar_url": "api/v1/profiles/asset?key=elena&kind=avatar"},
            "videos": [{"filename": "elena_01.mp4", "playable_file": "elena_01.mp4", "playable_folder": "ready", "thumb_url": "api/v1/block6/thumb?name=elena_01.mp4"}],
        }
        with mock.patch.object(block13_profiles.pages_registry, "load_pages", return_value=[{"page_key": "sofia"}]), \
             mock.patch("block15_account_qa._safe_peer_endpoints", return_value=[{"label": "Phone #2", "endpoint": ep}]), \
             mock.patch("block15_account_qa.ensure_qa_peer_key", return_value="test-key"), \
             mock.patch("block15_account_qa.is_registered_peer_endpoint", return_value=True), \
             mock.patch("urllib.request.urlopen", return_value=_FakeResp(remote_vid_resp)):
            res = block13_profiles.collect_federated_profile_videos("elena", peer_endpoint=ep)

        self.assertTrue(res["ok"])
        self.assertTrue(res["is_remote"])
        self.assertIn("api/v1/reels/peer-video?endpoint=", res["videos"][0]["video_url"])
        self.assertIn("api/v1/reels/peer-thumb?endpoint=", res["videos"][0]["thumb_url"])
        self.assertIn("api/v1/profiles/peer-asset?endpoint=", res["page"]["avatar_url"])

    def test_block11_humanized_counts_hosted_pages_across_all_online_phones(self) -> None:
        nodes = [
            {
                "node_id": "s20fe-sofia",
                "name": "Galaxy S20 FE",
                "page_name": "Sofía Bienestar",
                "status": "online",
                "is_local": True,
                "device_type": "android",
                "blocks_count": 16,
                "hosted_pages": [
                    {"page_key": "sofia", "page_name": "Sofía Bienestar"},
                    {"page_key": "carlos", "page_name": "Carlos Rutina Real"},
                    {"page_key": "lupita", "page_name": "Doña Lupita Sin Filtro"},
                ],
            },
            {
                "node_id": "phone2-redmi13c",
                "name": "Phone #2 · Redmi 13C (4G)",
                "page_name": "Elena En Turno",
                "status": "online",
                "is_local": False,
                "device_type": "android",
                "blocks_count": 16,
                "hosted_pages": [
                    {"page_key": "elena", "page_name": "Elena En Turno"},
                    {"page_key": "hector", "page_name": "Héctor En Ruta"},
                    {"page_key": "marisol", "page_name": "Marisol Al Día"},
                ],
            },
        ]
        hum = block11_fleet.build_block11_humanized(nodes)
        self.assertEqual(hum["level"], "ok")
        self.assertIn("2 live nodes", hum["verdict"])
        self.assertIn("Hosting 6 active pages", hum["verdict"])
        self.assertIn("Elena", hum["verdict"])
        self.assertIn("all 16 blocks", hum["verdict"])


if __name__ == "__main__":
    unittest.main()
