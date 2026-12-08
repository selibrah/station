#!/usr/bin/env python3
"""Unit & HTTP security isolation tests for Block 14 (Isolated Client Portal)."""
from __future__ import annotations

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import block14_client_portal as cp
import server as nc_server


def _sample_phone1_b8() -> dict:
    return {
        "ok": True,
        "meta": {
            "date_range": "Last 30 days: 8 Nov 2026 - 7 Dec 2026",
            "synced_at_human": "12-08 13:40",
            "interactions": 8854,
            "follows": 1933,
            "watch_time": "54d 17h",
        },
        "funnel": {
            "views": 731667,
            "viewers": 362230,
            "views_3s": 271550,
            "hold_3s_pct": 37.1,
            "visits": 7930,
            "linktwin_clicks": 587,
            "lens_clicks": 687,
            "us_pct": 72.4,
            "atc": 108,
            "orders": 18,
            "sales_usd": 807.81,
            "rpm_usd": 1.1,
            "bio150_share_pct": 100.0,
        },
        "per_account": [
            {
                "page_key": "sofia",
                "page_name": "Sofía Bienestar",
                "enabled": True,
                "mode": "exploit",
                "audience": "US Hispanic Women 45+ (warm friend tone)",
                "bio_link": "https://linktw.in/lpsneg",
                "views": 696700,
                "viewers": 338876,
                "views_3s": 258800,
                "hold_3s_pct": 37.1,
                "watch_time": "54d 17h",
                "follows": 1800,
                "visits": 7200,
                "interactions": 8500,
                "engagement_rate_pct": 1.22,
                "linktwin_clicks": 543,
                "lens_clicks": 646,
                "atc": 108,
                "orders": 18,
                "sales_usd": 807.81,
                "rpm_usd": 1.16,
                "epc_usd": 1.25,
                "bio150_share_pct": 100.0,
                "status_chip": "Cash Cow",
                "diagnosis": "Internal operator note",
                "next_action": "Internal action",
            },
            {
                "page_key": "carlos",
                "page_name": "Carlos Rutina Real",
                "enabled": True,
                "views": 24832,
                "viewers": 18000,
                "views_3s": 8900,
                "hold_3s_pct": 35.8,
                "interactions": 320,
                "linktwin_clicks": 44,
                "lens_clicks": 41,
                "atc": 0,
                "orders": 0,
                "sales_usd": 0.0,
                "status_chip": "Watch",
            },
        ],
        "top_reels": [
            {
                "page": "Sofía Bienestar",
                "page_key": "sofia",
                "caption": "2 gomitas cero azúcar con mi cena y adiós antojos nocturnos",
                "published": "1 December 14:06",
                "views": 244720,
                "viewers": 147016,
                "hold_3s_pct": 39.2,
                "avg_watch_sec": 10.0,
                "likes": 2060,
                "comments": 38,
                "shares": 158,
                "saves": 555,
                "engagement_rate_pct": 1.15,
                "est_revenue_usd": 275.44,
                "is_estimated": True,
            }
        ],
        "trend_points": [
            {"label": "12-07 12:00", "views": 710000, "clicks": 560, "atc": 102, "orders": 17, "sales_usd": 762.93},
            {"label": "12-08 13:40", "views": 731667, "clicks": 587, "atc": 108, "orders": 18, "sales_usd": 807.81},
        ],
    }


def _sample_phone2_b8() -> dict:
    return {
        "ok": True,
        "meta": {
            "date_range": "Last 30 days: 8 Nov 2026 - 7 Dec 2026",
            "synced_at_human": "12-08 13:42",
            "interactions": 12,
            "follows": 4,
            "watch_time": "2m",
        },
        "funnel": {
            "views": 1200,
            "viewers": 900,
            "views_3s": 480,
            "hold_3s_pct": 40.0,
            "visits": 40,
            "linktwin_clicks": 9,
            "lens_clicks": 11,
            "us_pct": 78.0,
            "atc": 2,
            "orders": 1,
            "sales_usd": 44.88,
        },
        "per_account": [
            {
                "page_key": "elena",
                "page_name": "Elena En Turno",
                "enabled": True,
                "audience": "US Hispanic Women 45+ shift-workers",
                "views": 1200,
                "viewers": 900,
                "views_3s": 480,
                "hold_3s_pct": 40.0,
                "interactions": 12,
                "linktwin_clicks": 9,
                "lens_clicks": 11,
                "atc": 2,
                "orders": 1,
                "sales_usd": 44.88,
            },
            {
                "page_key": "marisol",
                "page_name": "Marisol Al Día",
                "enabled": True,
                "audience": "US Hispanic Beauty & Wellness",
                "views": 0,
                "viewers": 0,
                "views_3s": 0,
                "interactions": 0,
                "linktwin_clicks": 0,
                "lens_clicks": 0,
                "atc": 0,
                "orders": 0,
                "sales_usd": 0.0,
            },
        ],
        "top_reels": [
            {
                "page": "Elena En Turno",
                "page_key": "elena",
                "caption": "10 minutos en el carro antes de entrar a casa después del turno",
                "published": "8 December 12:15",
                "views": 1200,
                "viewers": 900,
                "hold_3s_pct": 40.0,
                "avg_watch_sec": 9.5,
                "likes": 42,
                "comments": 5,
                "shares": 3,
                "saves": 11,
                "engagement_rate_pct": 5.08,
            }
        ],
        "trend_points": [],
    }


class TestClientPortal(unittest.TestCase):
    def test_01_sanitizer_strips_internal_fields_and_merges_nodes(self) -> None:
        snap1 = cp.collect_local_client_snapshot(b8_override=_sample_phone1_b8(), pages_override=[])
        snap2 = cp.collect_local_client_snapshot(b8_override=_sample_phone2_b8(), pages_override=[])

        dumped = json.dumps({"s1": snap1, "s2": snap2})
        for forbidden in (
            "Cash Cow",
            "rpm_usd",
            "epc_usd",
            "bio150_share_pct",
            "diagnosis",
            "next_action",
            "est_revenue_usd",
            "is_estimated",
            "exploit",
        ):
            self.assertNotIn(forbidden, dumped, f"Internal field leaked: {forbidden}")

        merged = cp.merge_client_snapshots([snap1, snap2, snap1])  # duplicate must NOT double-count
        self.assertEqual(merged["summary"]["active_accounts"], 4)
        self.assertEqual(merged["summary"]["total_reels"], 2)
        self.assertEqual(merged["summary"]["orders"], 19)
        self.assertAlmostEqual(merged["summary"]["sales_usd"], 852.69, places=2)
        self.assertGreaterEqual(merged["summary"]["clicks"], 698)
        self.assertEqual(merged["accounts"][0]["page_key"], "sofia")
        self.assertEqual(merged["accounts"][0]["stage"], "Leading")
        self.assertEqual(merged["accounts"][0]["avatar_path"], "static/client/avatars/sofia.jpg")
        self.assertEqual(merged["accounts"][-1]["stage"], "New Launch")

    def test_02_workspace_token_and_slug_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wf = Path(td) / "workspaces.json"
            bad = cp.upsert_workspace(slug="../etc/passwd", brand_name="Evil", workspaces_file=wf)
            self.assertFalse(bad["ok"])

            res = cp.upsert_workspace(slug="acme-health", brand_name="Acme Health", niche="Supplements", workspaces_file=wf)
            self.assertTrue(res["ok"])
            tok = res["token"]
            self.assertGreaterEqual(len(tok), 24)

            self.assertIsNotNone(cp.verify_client_token("acme-health", tok, workspaces_file=wf))
            self.assertIsNone(cp.verify_client_token("acme-health", tok + "x", workspaces_file=wf))
            self.assertIsNone(cp.verify_client_token("acme-health", "", workspaces_file=wf))
            self.assertIsNone(cp.verify_client_token("../bad", tok, workspaces_file=wf))

    def test_03_notes_crud_threading_and_bookmarks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            created = cp.create_note(
                slug="rootation",
                author_name="Sarah (Rootation)",
                category="revision",
                target_type="reel",
                target_id="reel_abc123",
                target_label="2 gomitas cero azúcar",
                target_url="https://www.youtube.com/shorts/w_FgafXauN0",
                body="Can we make the opening caption slightly larger in the next edit?",
                data_dir=d,
            )
            self.assertTrue(created["ok"])
            nid = created["note"]["id"]
            self.assertEqual(created["note"]["status"], "open")

            bad_url_note = cp.create_note(
                slug="rootation",
                body="Testing safe URL sanitization",
                target_url="javascript:alert(1)",
                data_dir=d,
            )
            self.assertTrue(bad_url_note["ok"])
            self.assertEqual(bad_url_note["note"]["target_url"], "")

            r1 = cp.add_note_reply(slug="rootation", note_id=nid, body="Yes, updating template now.", author_name="Rocket", role="studio", data_dir=d)
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["reply"]["role"], "studio")

            st = cp.update_note_status(slug="rootation", note_id=nid, status="in_progress", data_dir=d)
            self.assertTrue(st["ok"])
            self.assertEqual(st["note"]["status"], "in_progress")

            bad_st = cp.update_note_status(slug="rootation", note_id=nid, status="deleted", data_dir=d)
            self.assertFalse(bad_st["ok"])

            bm1 = cp.toggle_bookmark("rootation", "yt-w_FgafXauN0", data_dir=d)
            self.assertTrue(bm1["saved"])
            bm2 = cp.toggle_bookmark("rootation", "yt-w_FgafXauN0", data_dir=d)
            self.assertFalse(bm2["saved"])

    def test_04_100_verified_niche_buzz_videos_asset(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            ws = {"slug": "rootation", "brand_name": "Rootation", "niche": "Wellness", "inspiration_file": "inspiration_rootation.json"}
            feed = cp.load_inspiration_feed(ws, data_dir=d)
            self.assertTrue(feed["ok"])
            self.assertEqual(feed["total_count"], 100)
            self.assertEqual(feed["filtered_count"], 100)
            ids = set()
            for v in feed["videos"]:
                self.assertNotIn(v["video_id"], ids)
                ids.add(v["video_id"])
                self.assertGreaterEqual(v["views"], 10_000)
                self.assertTrue(v["embed_url"].startswith("https://www.youtube-nocookie.com/embed/"))
                self.assertTrue(v["thumbnail_url"].startswith("https://i.ytimg.com/vi/"))
                self.assertTrue(bool(v["hook"]))

            es_feed = cp.load_inspiration_feed(ws, lang="ES", data_dir=d)
            self.assertGreaterEqual(es_feed["filtered_count"], 10)
            self.assertTrue(all(v["language"] == "ES" for v in es_feed["videos"]))

            cp.toggle_bookmark("rootation", feed["videos"][0]["id"], data_dir=d)
            saved_feed = cp.load_inspiration_feed(ws, saved_only=True, data_dir=d)
            self.assertEqual(saved_feed["filtered_count"], 1)
            self.assertTrue(saved_feed["videos"][0]["saved"])

    def test_05_http_client_portal_strict_isolation(self) -> None:
        tok = "test_client_secret_token_987654"
        fake_snap = {
            "ok": True,
            "captured_at": 1.0,
            "summary": {"date_range": "Last 30 days", "synced_at_human": "12-08 13:45", "views": 1000, "clicks": 10, "atc": 2, "orders": 1, "sales_usd": 44.88, "views_3s": 400, "interactions": 25},
            "accounts": [{"page_key": "sofia", "name": "Sofía Bienestar", "avatar_path": "static/client/avatars/sofia.jpg", "audience": "US Hispanic Women 45+", "stage": "Active", "active": True, "views": 1000, "viewers": 800, "views_3s": 400, "hold_3s_pct": 40.0, "watch_time": "1h", "follows": 10, "visits": 20, "interactions": 25, "engagement_rate_pct": 2.5, "clicks": 10, "atc": 2, "orders": 1, "sales_usd": 44.88, "reels_count": 1, "bio_link": "https://linktw.in/lpsneg"}],
            "reels": [{"reel_id": "reel_test1", "page_key": "sofia", "account_name": "Sofía Bienestar", "avatar_path": "static/client/avatars/sofia.jpg", "caption": "Test reel", "published": "Today", "views": 1000, "viewers": 800, "hold_3s_pct": 40.0, "avg_watch_sec": 10.0, "likes": 20, "comments": 3, "shares": 2, "saves": 5, "engagement_rate_pct": 3.0}],
            "trend": [],
        }
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            wf = d / "client_workspaces.json"
            with (
                mock.patch.object(cp, "DATA_DIR", d),
                mock.patch.object(cp, "WORKSPACES_FILE", wf),
                mock.patch.object(cp, "PEER_CACHE_FILE", d / "client_peer_cache.json"),
                mock.patch.object(cp, "_default_peer_nodes_for_host", return_value=[]),
                mock.patch.object(cp, "collect_local_client_snapshot", return_value=fake_snap),
                mock.patch.dict(os.environ, {"NODE_CONTROL_NO_AUTH": "0", "NODE_CONTROL_TRUST_LOOPBACK": "0", "CLIENT_PORTAL_ROOTATION_TOKEN": tok}),
            ):
                cp.upsert_workspace(slug="rootation", brand_name="Rootation", token=tok, peer_nodes=[], include_local=True, workspaces_file=wf)
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), nc_server.NodeControlHandler)
                port = httpd.server_address[1]
                th = threading.Thread(target=httpd.serve_forever, daemon=True)
                th.start()
                try:
                    def req(method: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        hdrs = {"Host": f"127.0.0.1:{port}"}
                        if headers:
                            hdrs.update(headers)
                        raw = None
                        if body is not None:
                            raw = json.dumps(body).encode("utf-8")
                            hdrs["Content-Type"] = "application/json"
                        conn.request(method, path, body=raw, headers=hdrs)
                        resp = conn.getresponse()
                        txt = resp.read().decode("utf-8", errors="replace")
                        conn.close()
                        try:
                            return resp.status, json.loads(txt)
                        except Exception:
                            return resp.status, {"raw": txt}

                    # 1. Missing or wrong token rejected
                    self.assertEqual(req("GET", "/api/v1/client/bootstrap?slug=rootation")[0], 401)
                    self.assertEqual(req("GET", "/api/v1/client/bootstrap?slug=rootation&token=wrong")[0], 401)

                    # 2. Valid client token works on client routes
                    st, data = req("GET", "/api/v1/client/bootstrap?slug=rootation", headers={"X-Client-Token": tok})
                    self.assertEqual(st, 200)
                    self.assertTrue(data["ok"])
                    self.assertEqual(data["session"]["summary"]["views"], 1000)
                    self.assertEqual(data["inspiration_meta"]["total_count"], 100)

                    # 3. Client token CANNOT reach ANY operator route
                    for op_path in ("/api/v1/runtime", "/api/v1/block8/status", "/api/v1/block14/status"):
                        st_op, _ = req("GET", op_path, headers={"X-Client-Token": tok, "Authorization": f"Bearer {tok}"})
                        self.assertEqual(st_op, 401, f"Client token bypassed auth on {op_path}")

                    st_post_op, _ = req(
                        "POST",
                        "/api/v1/block14/notes/reply",
                        body={"slug": "rootation", "note_id": "x", "body": "hack"},
                        headers={"X-Client-Token": tok},
                    )
                    self.assertEqual(st_post_op, 401)

                    # 4. Client reply ALWAYS forces role='client' (never spoofs 'studio')
                    st_c, created = req(
                        "POST",
                        "/api/v1/client/notes",
                        body={"slug": "rootation", "author_name": "Client", "category": "revision", "target_type": "reel", "target_id": "reel_test1", "body": "Please adjust text size"},
                        headers={"X-Client-Token": tok},
                    )
                    self.assertEqual(st_c, 200)
                    nid = created["note"]["id"]
                    st_r, rep = req(
                        "POST",
                        "/api/v1/client/notes/reply",
                        body={"slug": "rootation", "note_id": nid, "author_name": "Client", "role": "studio", "body": "Trying spoof"},
                        headers={"X-Client-Token": tok},
                    )
                    self.assertEqual(st_r, 200)
                    self.assertEqual(rep["reply"]["role"], "client")
                finally:
                    httpd.shutdown()
                    httpd.server_close()


if __name__ == "__main__":
    unittest.main()
