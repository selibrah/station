#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("NODE_CONTROL_DISABLE_WATCHDOG", "1")

import server  # noqa: E402


class TestInstantTranslator(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cache_file = Path(self.tmp.name) / "translation_cache.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_empty_text_rejected(self) -> None:
        res1 = server.translate_text_local("", "en", cache_file=self.cache_file)
        res2 = server.translate_text_local("   \n\t ", "darija", cache_file=self.cache_file)
        self.assertFalse(res1["ok"])
        self.assertFalse(res2["ok"])
        self.assertIn("empty", res1["error"].lower())

    def test_unsupported_language_rejected(self) -> None:
        res = server.translate_text_local("Hola", "fr", cache_file=self.cache_file)
        self.assertFalse(res["ok"])
        self.assertIn("Unsupported", res["error"])

    def test_translate_en_and_darija_with_disk_cache_hit(self) -> None:
        calls: list[dict] = []

        def fake_http(method: str, url: str, body: dict | None = None, timeout: float = 4.0):
            calls.append({"method": method, "url": url, "body": body, "timeout": timeout})
            prompt = str((body or {}).get("prompt") or "")
            if "Moroccan Darija" in prompt:
                return True, 200, 310.0, {
                    "ok": True,
                    "text": "واش هاد Rootation كاينة فـ Amazon؟",
                    "latency_ms": 310,
                }
            return True, 200, 220.0, {
                "ok": True,
                "text": "Is this Rootation available on Amazon?",
                "latency_ms": 220,
            }

        src = "¿Este producto de Rootation está disponible en Amazon?"
        with mock.patch.object(server, "http_json", side_effect=fake_http):
            en_first = server.translate_text_local(src, "en", cache_file=self.cache_file)
            self.assertTrue(en_first["ok"])
            self.assertEqual(en_first["target_lang"], "en")
            self.assertFalse(en_first["cached"])
            self.assertEqual(en_first["translation"], "Is this Rootation available on Amazon?")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["url"], f"{server.POCKET_AI_URL}/generate")
            self.assertEqual(calls[0]["timeout"], 20.0)

            # Second call for same text & language MUST hit disk cache with 0 Pocket AI calls
            en_cached = server.translate_text_local(src, "en", cache_file=self.cache_file)
            self.assertTrue(en_cached["ok"])
            self.assertTrue(en_cached["cached"])
            self.assertEqual(en_cached["latency_ms"], 0)
            self.assertEqual(en_cached["translation"], "Is this Rootation available on Amazon?")
            self.assertEqual(len(calls), 1)

            # Normalized language aliases ("ar", "ma", "moroccan") -> "darija"
            dar_first = server.translate_text_local(src, "ma", cache_file=self.cache_file)
            self.assertTrue(dar_first["ok"])
            self.assertEqual(dar_first["target_lang"], "darija")
            self.assertFalse(dar_first["cached"])
            self.assertIn("Rootation", dar_first["translation"])
            self.assertIn("Amazon", dar_first["translation"])
            self.assertEqual(len(calls), 2)

            dar_cached = server.translate_text_local(src, "darija", cache_file=self.cache_file)
            self.assertTrue(dar_cached["ok"])
            self.assertTrue(dar_cached["cached"])
            self.assertEqual(dar_cached["target_lang"], "darija")
            self.assertEqual(len(calls), 2)

        raw_cache = json.loads(self.cache_file.read_text(encoding="utf-8"))
        self.assertEqual(len(raw_cache), 2)

    def test_pocket_ai_unreachable_fails_gracefully(self) -> None:
        with mock.patch.object(server, "http_json", return_value=(False, 0, 12.0, "Connection refused")):
            res = server.translate_text_local("Hola ¿precio?", "en", cache_file=self.cache_file)
        self.assertFalse(res["ok"])
        self.assertIn("Pocket AI", res["error"])

    def test_route_and_ui_assets_present(self) -> None:
        self.assertEqual(server.APP_VERSION, "2.9.2-translator-darija-en")
        srv_src = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn('path == "/api/v1/translate"', srv_src)

        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("static/app.css?v=294", html)
        self.assertIn("static/app.js?v=294", html)
        self.assertIn('id="open-translator-btn"', html)
        self.assertIn('id="translator-dialog"', html)
        self.assertIn('class="block-explainer-darija"', html)

        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("renderTranslateBar", js)
        self.assertIn("api/v1/translate", js)
        self.assertIn("eng-review-banner", js)


if __name__ == "__main__":
    unittest.main()
