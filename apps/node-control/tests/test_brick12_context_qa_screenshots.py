"""Unit tests for Brick #12: Context-Aware Visual QA Screenshot Recorder (qa_screenshots.py)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import qa_screenshots


FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + (b"X" * 120) + b"\xff\xd9"


def _fake_fetcher(_timeout: float) -> dict:
    return {
        "bytes": FAKE_JPEG,
        "width": 480,
        "height": 1066,
        "mime": "image/jpeg",
        "latency_ms": 142.5,
    }


class TestBrick12ContextQAScreenshots(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.edir = Path(self.tmp.name) / "qa_evidence"
        qa_screenshots._LAST_CAPTURE_TS_BY_KEY.clear()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_01_paired_context_capture_and_filtering(self) -> None:
        rec = qa_screenshots.capture_qa_evidence(
            channel="direct_dm",
            page_key="carlos",
            asset_id="1503088536215663",
            page_name="Carlos Rutina Real",
            actor_name="Carol Velasco",
            stage="post_send_verified",
            outcome="ok",
            inbound_text="Okey grasias",
            outbound_text="¡Con mucho gusto, Carol! Aquí ando al pendiente.",
            draft_source="deterministic_polite_close",
            allow_no_link=True,
            is_non_us_latam=False,
            captured_while_locked=True,
            evidence_dir=self.edir,
            min_interval_sec=0.0,
            screenshot_fetcher=_fake_fetcher,
        )
        self.assertTrue(rec["ok"])
        self.assertTrue(rec["screenshot_ok"])
        self.assertEqual(rec["actor_name"], "Carol Velasco")
        self.assertEqual(rec["page_key"], "carlos")
        self.assertEqual(rec["inbound_text"], "Okey grasias")
        self.assertEqual(rec["draft_source"], "deterministic_polite_close")
        self.assertTrue(rec["allow_no_link"])
        self.assertTrue((self.edir / rec["image_file"]).exists())
        self.assertTrue((self.edir / rec["meta_file"]).exists())

        # Sidecar JSON matches index entry
        sidecar = json.loads((self.edir / rec["meta_file"]).read_text(encoding="utf-8"))
        self.assertEqual(sidecar["actor_name"], "Carol Velasco")
        self.assertEqual(sidecar["image_sha256"], rec["image_sha256"])

        # Filtered listing works
        lst = qa_screenshots.list_qa_evidence(channel="direct_dm", page_key="carlos", actor_query="carol", evidence_dir=self.edir)
        self.assertEqual(lst["matched"], 1)
        self.assertEqual(lst["items"][0]["capture_id"], rec["capture_id"])

    def test_02_ring_buffer_prunes_oldest_images_and_sidecars(self) -> None:
        created = []
        for i in range(6):
            rec = qa_screenshots.capture_qa_evidence(
                channel="direct_dm",
                page_key="sofia",
                actor_name=f"Buyer {i}",
                stage="post_send_verified",
                outcome="ok",
                evidence_dir=self.edir,
                min_interval_sec=0.0,
                max_items=3,
                screenshot_fetcher=_fake_fetcher,
            )
            created.append(rec)

        lst = qa_screenshots.list_qa_evidence(limit=20, evidence_dir=self.edir)
        self.assertEqual(lst["total_stored"], 3)
        kept_actors = [it["actor_name"] for it in lst["items"]]
        self.assertEqual(kept_actors, ["Buyer 5", "Buyer 4", "Buyer 3"])
        # Oldest 3 files must be deleted from disk
        for old in created[:3]:
            self.assertFalse((self.edir / old["image_file"]).exists())
            self.assertFalse((self.edir / old["meta_file"]).exists())

    def test_03_failsafe_when_phone_station_down_and_secret_scrubbing(self) -> None:
        def _boom(_timeout: float) -> dict:
            raise ConnectionRefusedError("Phone Station :19827 offline")

        rec = qa_screenshots.capture_qa_evidence(
            channel="public_comment",
            page_key="sofia",
            actor_name="Gladys Alvarez",
            stage="unconfirmed_locked",
            outcome="fail",
            error_code="UNCONFIRMED_SEND",
            reason="Error with Bearer secretToken12345678 and cookie=c_user=9999999; xs=abc1234567",
            evidence_dir=self.edir,
            min_interval_sec=0.0,
            screenshot_fetcher=_boom,
        )
        # Must NEVER raise, still records full forensic context with secrets scrubbed
        self.assertTrue(rec["ok"])
        self.assertFalse(rec["screenshot_ok"])
        self.assertEqual(rec["image_file"], "")
        self.assertIn("offline", rec["screenshot_error"].lower())
        self.assertNotIn("secretToken12345678", rec["reason"])
        self.assertNotIn("abc1234567", rec["reason"])
        self.assertIn("[REDACTED]", rec["reason"])

    def test_04_strict_path_traversal_block_on_image_resolution(self) -> None:
        rec = qa_screenshots.capture_qa_evidence(
            channel="direct_dm",
            page_key="sofia",
            actor_name="Maria Lopez",
            evidence_dir=self.edir,
            min_interval_sec=0.0,
            screenshot_fetcher=_fake_fetcher,
        )
        ok_path = qa_screenshots.resolve_qa_image_path(rec["image_file"], evidence_dir=self.edir)
        self.assertIsNotNone(ok_path)
        self.assertIsNone(qa_screenshots.resolve_qa_image_path("../passphrase.txt", evidence_dir=self.edir))
        self.assertIsNone(qa_screenshots.resolve_qa_image_path("/etc/passwd", evidence_dir=self.edir))
        self.assertIsNone(qa_screenshots.resolve_qa_image_path("qa_123_evil.json", evidence_dir=self.edir))

    def test_05_live_context_snapshot_parses_page_and_open_buyer_before_snapping(self) -> None:
        fake_snap = {
            "ok": True,
            "elements": [
                {"ref": "e1", "resource_id": "com.brave.browser:id/url_bar", "label": "business.facebook.com/latest/inbox/all?asset_id=1503088536215663", "bounds": [100, 100, 900, 200]},
                {"ref": "e10", "role": "text", "label": "Carol Velasco", "bounds": [420, 260, 720, 310]},
                {"ref": "e11", "role": "text", "label": "Okey grasias", "bounds": [460, 620, 640, 660]},
                {"ref": "e12", "role": "text", "label": "¡Con mucho gusto, Carol! Aquí ando al pendiente.", "bounds": [640, 700, 880, 760]},
            ],
        }
        rec = qa_screenshots.capture_live_context_snapshot(
            note="Manual QA check on Carlos inbox",
            evidence_dir=self.edir,
            snapshot_fetcher=lambda: fake_snap,
            screenshot_fetcher=_fake_fetcher,
        )
        self.assertTrue(rec["ok"])
        self.assertTrue(rec["screenshot_ok"])
        self.assertEqual(rec["channel"], "live_audit")
        self.assertEqual(rec["asset_id"], "1503088536215663")
        self.assertEqual(rec["extra"]["screen_mode"], "block3_messenger_inbox")
        self.assertIn("asset_id=1503088536215663", rec["url_hint"])
        self.assertEqual(rec["extra"]["note"], "Manual QA check on Carlos inbox")

    def test_06_live_context_handles_late_truncated_brave_url_bar(self) -> None:
        # Matches real Galaxy S20 FE Brave snapshot where url_bar appears after 100+ WebView nodes and is truncated
        els = [{"ref": f"e{i}", "role": "text", "label": f"node {i}", "bounds": [10, 10, 50, 30]} for i in range(1, 35)]
        els.extend([
            {"ref": "e40", "role": "text", "label": "All messages", "bounds": [78, 235, 190, 265]},
            {"ref": "e41", "role": "text", "label": "Messenger", "bounds": [196, 235, 298, 265]},
            {"ref": "e55", "role": "text", "label": "Maritza Perez", "bounds": [420, 260, 720, 310]},
            {"ref": "e56", "role": "text", "label": "Aqui lo consigues: https://linktw.in/lpsneg", "bounds": [640, 480, 880, 540]},
            {"ref": "e135", "resource_id": "com.brave.browser:id/url_bar", "label": "business.facebook.com/latest/inbox/a", "bounds": [100, 100, 900, 200]},
        ])
        rec = qa_screenshots.capture_live_context_snapshot(
            note="Real S20 FE late url_bar test",
            evidence_dir=self.edir,
            snapshot_fetcher=lambda: {"ok": True, "elements": els},
            screenshot_fetcher=_fake_fetcher,
        )
        self.assertTrue(rec["ok"])
        self.assertEqual(rec["page_key"], "sofia")
        self.assertEqual(rec["extra"]["screen_mode"], "block3_messenger_inbox")
        self.assertEqual(rec["url_hint"], "business.facebook.com/latest/inbox/a")


if __name__ == "__main__":
    unittest.main()
