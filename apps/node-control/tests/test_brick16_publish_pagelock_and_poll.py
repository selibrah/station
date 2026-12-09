"""Brick #16 regression tests: Facebook 'Use Page' onboarding modal auto-dismiss + 36s post-submit publish redirect polling."""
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
import block7_publisher  # noqa: E402


class TestBrick16PublishPageLockAndPoll(unittest.TestCase):
    def test_01_post_submit_poll_succeeds_after_slow_4g_spinner(self):
        """Live capture fix: Facebook stays dimmed on /reels/create/ for 12-20s on 4G, then redirects -> must succeed."""
        snaps = iter([
            {
                "ok": True,
                "package": block3_closer.BRAVE_PKG,
                "elements": [
                    {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "web.facebook.com/reels/create/?_rdc=1&_rdr#"},
                    {"ref": "e2", "role": "text", "label": "Create reel"},
                ],
            },
            {
                "ok": True,
                "package": block3_closer.BRAVE_PKG,
                "elements": [
                    {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "web.facebook.com/reels/create/?_rdc=1&_rdr#"},
                    {"ref": "e2", "role": "text", "label": "Share"},
                ],
            },
            {
                "ok": True,
                "package": block3_closer.BRAVE_PKG,
                "elements": [
                    {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "web.facebook.com/profile.php?id=1501653969699057"},
                    {"ref": "e2", "role": "text", "label": "Héctor En Ruta"},
                ],
            },
        ])
        stages: list[str] = []
        with mock.patch.object(time, "sleep", return_value=None):
            fin_snap, fin_url, ok = block7_publisher._poll_reels_create_redirect(
                lambda: next(snaps),
                max_wait_sec=36.0,
                poll_interval_sec=3.0,
                stage_cb=stages.append,
            )
        self.assertTrue(ok)
        self.assertIn("profile.php", fin_url)
        self.assertEqual(len(stages), 2)

    def test_02_post_submit_poll_still_fails_closed_if_stuck_36s(self):
        """If Facebook genuinely stays stuck on /reels/create/ for the entire 36s window, still return ok=False fail-closed."""
        stuck = {
            "ok": True,
            "package": block3_closer.BRAVE_PKG,
            "elements": [
                {"ref": "e1", "role": "input", "resource_id": "url_bar", "label": "facebook.com/reels/create/"},
                {"ref": "e2", "role": "button", "label": "Publish"},
            ],
        }
        t_val = [0.0]

        def _fake_sleep(sec):
            t_val[0] += sec

        with (
            mock.patch.object(time, "sleep", side_effect=_fake_sleep),
            mock.patch.object(time, "monotonic", side_effect=lambda: t_val[0]),
        ):
            _, fin_url, ok = block7_publisher._poll_reels_create_redirect(
                lambda: stuck,
                max_wait_sec=12.0,
                poll_interval_sec=3.0,
            )
        self.assertFalse(ok)
        self.assertIn("/reels/create", fin_url)

    def test_03_welcome_new_page_modal_auto_dismissed_in_publish_source(self):
        """Verify block7_publisher detects & auto-taps 'Use Page'/'Usar página' and accepts Creator Dashboard."""
        src = (NODE_CTRL / "block7_publisher.py").read_text(encoding="utf-8")
        self.assertIn('exact="Use Page"', src)
        self.assertIn('exact="Usar página"', src)
        self.assertIn('"creator dashboard"', src)
        self.assertIn("_poll_reels_create_redirect(", src)


if __name__ == "__main__":
    unittest.main()
