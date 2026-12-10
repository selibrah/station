"""Brick #17 tests: Mobile Reels Inspector (/reels), Meta noise filtering, peer aggregation, and zero-XSS check."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

NODE_CTRL = Path(__file__).resolve().parents[1]
if str(NODE_CTRL) not in sys.path:
    sys.path.insert(0, str(NODE_CTRL))

import block13_profiles  # noqa: E402
import block15_account_qa  # noqa: E402


class TestBrick17ReelsInspector(unittest.TestCase):
    def test_01_meta_noise_and_loading_prefix_cleanup(self):
        self.assertTrue(block13_profiles._is_noise_meta_row("Billing & payments"))
        self.assertTrue(block13_profiles._is_noise_meta_row("Edit sidebar navigation"))
        self.assertTrue(block13_profiles._is_noise_meta_row("Creator Marketing"))
        self.assertTrue(block13_profiles._is_noise_meta_row("Sofía Bienestar updated their profile picture."))
        self.assertEqual(
            block13_profiles._clean_meta_caption("Loading... Facebook 2 gomitas cero azúcar con mi cena"),
            "2 gomitas cero azúcar con mi cena",
        )
        self.assertFalse(block13_profiles._is_noise_meta_row("2 gomitas cero azúcar con mi cena"))

    def test_02_collect_profile_videos_dedupes_loading_facebook_and_drops_ui_chrome(self):
        fake_b8 = {
            "top_reels": [
                {"page_key": "sofia", "caption": "2 gomitas cero azúcar con mi cena", "views": 246000, "comments": 120},
                {"page_key": "sofia", "caption": "Loading... Facebook 2 gomitas cero azúcar con mi cena", "views": 245980, "comments": 0},
                {"page_key": "sofia", "caption": "Sofía Bienestar updated their cover photo.", "views": 111},
                {"page_key": "sofia", "caption": "Creator Marketing", "views": 4},
                {"page_key": "carlos", "caption": "Edit sidebar navigation", "views": 33579},
            ],
            "per_account": [
                {"page_key": "sofia", "lens_clicks": 450, "sales_usd": 807.81},
                {"page_key": "carlos", "lens_clicks": 37, "sales_usd": 0.0},
            ],
        }
        with (
            mock.patch.object(block13_profiles.block8_insights, "collect_block8_status", return_value=fake_b8),
            mock.patch.object(block13_profiles, "_load_published_rows", return_value=[]),
            mock.patch.object(block13_profiles.block7_publisher, "load_schedule", return_value=[]),
            mock.patch.object(block13_profiles, "_scan_playable_media_index", return_value=[]),
            mock.patch.object(block13_profiles, "engagement_ledger", None),
        ):
            res_sofia = block13_profiles.collect_profile_videos("sofia")
            res_carlos = block13_profiles.collect_profile_videos("carlos")

        self.assertEqual(len(res_sofia["videos"]), 1)
        self.assertEqual(res_sofia["videos"][0]["views"], 246000)
        self.assertEqual(res_sofia["videos"][0]["est_clicks"], 450)
        self.assertEqual(res_sofia["videos"][0]["est_revenue_usd"], 807.81)
        # High-view Carlos viral Reel kept with clean fallback title instead of "Edit sidebar navigation"
        self.assertEqual(len(res_carlos["videos"]), 1)
        self.assertEqual(res_carlos["videos"][0]["views"], 33579)
        self.assertIn("Top Viral Reel", res_carlos["videos"][0]["caption"])

    def test_03_fleet_reels_bundle_merges_peer_and_rewrites_video_urls(self):
        local_stub = {
            "ok": True,
            "ts": 100.0,
            "node_id": "phone1",
            "node_label": "Phone #1 · S20 FE",
            "meta_synced_at": "12-09 01:00",
            "accounts": [
                {
                    "node_id": "phone1",
                    "node_label": "Phone #1 · S20 FE",
                    "peer_endpoint": "",
                    "page_key": "sofia",
                    "page_name": "Sofía Bienestar",
                    "summary": {"total_videos": 1, "total_views": 1000, "page_views_30d": 1000, "linktwin_clicks": 10, "total_comments_ledger": 2, "sales_usd_30d": 44.88},
                    "videos": [{"caption": "Reel 1", "views": 1000, "video_url": "/api/v1/block6/video?file=a.mp4"}],
                    "unmatched_comments": [],
                }
            ],
        }
        peer_payload = {
            "ok": True,
            "node_id": "phone2",
            "node_label": "Phone #2",
            "accounts": [
                {
                    "node_id": "phone2",
                    "node_label": "Phone #2",
                    "page_key": "elena",
                    "page_name": "Elena En Turno",
                    "summary": {"total_videos": 1, "total_views": 50, "page_views_30d": 50, "linktwin_clicks": 0, "total_comments_ledger": 0, "sales_usd_30d": 0.0},
                    "videos": [{"caption": "Elena Reel", "views": 50, "playable_file": "ELENA.mp4", "playable_folder": "ready", "video_url": "/api/v1/block6/video?file=ELENA.mp4", "thumb_url": "/api/v1/block6/thumb?file=ELENA.mp4"}],
                    "unmatched_comments": [],
                }
            ],
        }

        class _FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(peer_payload).encode("utf-8")

        with (
            mock.patch.object(block13_profiles, "collect_local_reels_bundle", return_value=local_stub),
            mock.patch.object(block15_account_qa, "_safe_peer_endpoints", return_value=[{"label": "Phone #2 · Redmi 13C", "endpoint": "https://peer.example/node-control"}]),
            mock.patch.object(block15_account_qa, "ensure_qa_peer_key", return_value="testkey"),
            mock.patch("urllib.request.urlopen", return_value=_FakeResp()),
        ):
            fleet = block13_profiles.collect_fleet_reels_bundle()

        self.assertTrue(fleet["ok"])
        self.assertEqual(fleet["totals"]["accounts"], 2)
        self.assertEqual(fleet["totals"]["videos"], 2)
        self.assertEqual(fleet["totals"]["views"], 1050)
        elena = next(a for a in fleet["accounts"] if a["page_key"] == "elena")
        self.assertTrue(elena["videos"][0]["video_url"].startswith("/api/v1/reels/peer-video?"))
        self.assertTrue(elena["videos"][0]["thumb_url"].startswith("/api/v1/reels/peer-thumb?"))

    def test_04_collect_local_reels_bundle_uses_real_node_identity(self):
        with (
            mock.patch.object(block13_profiles.block8_insights, "collect_block8_status", return_value={"top_reels": [], "per_account": []}),
            mock.patch.object(block13_profiles.block5_links, "collect_block5_status", return_value={"slug_clicks": {}}),
            mock.patch.object(block13_profiles, "_load_published_rows", return_value=[]),
            mock.patch.object(block13_profiles.block7_publisher, "load_schedule", return_value=[]),
            mock.patch.object(block13_profiles, "_scan_playable_media_index", return_value=[]),
            mock.patch.object(block13_profiles, "engagement_ledger", None),
        ):
            local = block13_profiles.collect_local_reels_bundle()
        self.assertTrue(local["ok"])
        self.assertTrue(bool(local["node_id"]))
        self.assertTrue(bool(local["node_label"]))
        self.assertGreaterEqual(len(local["accounts"]), 1)

    def test_05_reels_frontend_assets_exist_and_zero_xss_sinks(self):
        rdir = NODE_CTRL / "static" / "reels"
        for fn in ("index.html", "reels.css", "reels.js"):
            self.assertTrue((rdir / fn).is_file(), f"Missing {fn}")
        js_src = (rdir / "reels.js").read_text(encoding="utf-8")
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(sink, js_src)
        html_src = (rdir / "index.html").read_text(encoding="utf-8")
        self.assertIn('closedby="any"', html_src)
        self.assertIn('name="color-scheme"', html_src)

    def test_06_fleet_reels_bundle_dedupes_self_federation_alias_peer(self):
        """Phone #2 self-federating under alias node_id (phone2 vs phone2-redmi13c) must NOT duplicate accounts or nodes."""
        local_stub = {
            "ok": True,
            "ts": 100.0,
            "node_id": "phone2",
            "node_label": "Phone #2 · Redmi 13C (4G)",
            "meta_synced_at": "12-10 05:28",
            "telemetry": {"linktwin": {}, "runtime": {"p2_401_24h": 0, "recent_warnings": []}},
            "accounts": [
                {"node_id": "phone2", "node_label": "Phone #2", "peer_endpoint": "", "page_key": pk, "page_name": pk.title(),
                 "summary": {"total_videos": 2, "total_views": 100, "page_views_30d": 100, "linktwin_clicks": 0, "total_comments_ledger": 0, "sales_usd_30d": 0.0},
                 "videos": [{"caption": f"{pk} v1", "views": 100}], "unmatched_comments": []}
                for pk in ("elena", "hector", "marisol")
            ],
        }
        self_echo_peer = {
            "ok": True,
            "node_id": "phone2-redmi13c",
            "node_label": "Phone #2 · Redmi 13C (4G)",
            "accounts": [
                {"node_id": "phone2-redmi13c", "page_key": pk, "page_name": pk.title(),
                 "summary": {"total_videos": 2, "total_views": 100, "page_views_30d": 100, "linktwin_clicks": 0, "total_comments_ledger": 0, "sales_usd_30d": 0.0},
                 "videos": [{"caption": f"{pk} v1", "views": 100}], "unmatched_comments": []}
                for pk in ("elena", "hector", "marisol")
            ],
        }

        class _FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(self_echo_peer).encode("utf-8")

        with (
            mock.patch.object(block13_profiles, "collect_local_reels_bundle", return_value=local_stub),
            mock.patch.object(block15_account_qa, "_safe_peer_endpoints", return_value=[{"label": "Phone #2 · Redmi 13C (4G)", "endpoint": "https://phone2.example/node-control"}]),
            mock.patch.object(block15_account_qa, "ensure_qa_peer_key", return_value="testkey"),
            mock.patch("urllib.request.urlopen", return_value=_FakeResp()),
        ):
            fleet = block13_profiles.collect_fleet_reels_bundle()

        self.assertTrue(fleet["ok"])
        self.assertEqual(fleet["totals"]["accounts"], 3)
        self.assertEqual(len(fleet["accounts"]), 3)
        self.assertEqual(len(fleet["nodes"]), 1)

    def test_07_comment_rate_pct_and_dm_reply_breakdown_in_summary(self):
        import sqlite3
        import tempfile
        import time
        import types

        now = time.time()
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "ledger.db"
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                """
                CREATE TABLE engagement_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    page_key TEXT, asset_id TEXT, actor_name TEXT, channel TEXT, status TEXT,
                    inbound_text TEXT, outbound_text TEXT, post_title TEXT,
                    first_seen_ts REAL, updated_ts REAL, score INTEGER, tier TEXT, reason TEXT
                )
                """
            )
            seed = [
                ("carlos", "", "Ana", "public_comment", "replied", "precio?", "Te mande DM!", "Rutina real 2 gomitas", now - 300, now - 200, 90, "A", ""),
                ("carlos", "", "Ana", "c2dm", "replied", "precio?", "Aqui tienes el link", "Rutina real 2 gomitas", now - 290, now - 190, 90, "A", ""),
                ("carlos", "", "Luz", "direct_dm", "replied", "donde compro?", "Link Amazon EE.UU.", "", now - 180, now - 120, 95, "A", ""),
                ("carlos", "", "Pedro", "direct_dm_nudge", "replied", "", "Pudiste ver el link?", "", now - 100, now - 60, 80, "B", ""),
                ("carlos", "", "Mario", "direct_dm", "waiting", "info", "", "", now - 50, now - 50, 70, "B", ""),
                ("carlos", "", "Bot", "direct_dm", "skipped", "spam", "", "", now - 40, now - 40, 10, "D", "low_intent"),
            ]
            conn.executemany(
                "INSERT INTO engagement_items (page_key, asset_id, actor_name, channel, status, inbound_text, outbound_text, post_title, first_seen_ts, updated_ts, score, tier, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                seed,
            )
            conn.commit()
            conn.close()

            def _open_ro():
                c = sqlite3.connect(str(db_path))
                c.row_factory = sqlite3.Row
                return c

            fake_ledger = types.SimpleNamespace(init_ledger_db=_open_ro, explain_skip_reason=None)
            fake_b8 = {
                "top_reels": [
                    {"page_key": "carlos", "caption": "Rutina real 2 gomitas", "views": 1000, "comments": 5},
                ],
                "per_account": [{"page_key": "carlos", "lens_clicks": 20, "sales_usd": 44.88}],
            }
            with (
                mock.patch.object(block13_profiles.block8_insights, "collect_block8_status", return_value=fake_b8),
                mock.patch.object(block13_profiles, "_load_published_rows", return_value=[]),
                mock.patch.object(block13_profiles.block7_publisher, "load_schedule", return_value=[]),
                mock.patch.object(block13_profiles, "_scan_playable_media_index", return_value=[]),
                mock.patch.object(block13_profiles, "engagement_ledger", fake_ledger),
            ):
                res = block13_profiles.collect_profile_videos("carlos")

        self.assertEqual(res["videos"][0]["comment_rate_pct"], 0.5)
        s = res["summary"]
        self.assertEqual(s["public_replied_count"], 1)
        self.assertEqual(s["c2dm_replied_count"], 1)
        self.assertEqual(s["dm_count"], 3)
        self.assertEqual(s["dm_replied_count"], 1)
        self.assertEqual(s["dm_nudge_count"], 1)
        self.assertEqual(s["total_replies_sent"], 4)
        self.assertEqual(s["replied_24h"], 4)
        self.assertEqual(s["dm_replied_24h"], 2)

    def test_08_reels_v2_frontend_charts_tabs_and_dom_ids_integrity(self):
        import re

        rdir = NODE_CTRL / "static" / "reels"
        html_src = (rdir / "index.html").read_text(encoding="utf-8")
        js_src = (rdir / "reels.js").read_text(encoding="utf-8")
        css_src = (rdir / "reels.css").read_text(encoding="utf-8")

        for token in (
            'focusgroup="tablist nomemory"',
            'hidden="until-found"',
            'value="comment_rate"',
            'id="chartAccountBars"',
            'id="chartScatter"',
            'id="chartFunnel"',
            'id="chartGeo"',
            'id="opsGrid"',
            'reels.js?v=2',
            'reels.css?v=2',
        ):
            self.assertIn(token, html_src)

        self.assertIn("beforematch", js_src)
        self.assertIn("dedupeFleetPayload", js_src)
        self.assertIn("view-tab[aria-selected=\"true\"]::after", css_src)

        ids_defined = set(re.findall(r'\bid=["\']([^"\']+)["\']', html_src))
        ids_used = set(re.findall(r"\$\(\s*['\"]([^'\"]+)['\"]\s*\)", js_src))
        self.assertEqual(sorted(ids_used - ids_defined), [])


if __name__ == "__main__":
    unittest.main()
