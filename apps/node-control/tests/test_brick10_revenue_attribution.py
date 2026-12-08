#!/usr/bin/env python3
"""
Unit & integration tests for LEGO Brick #10:
End-to-End Revenue Attribution & Auto-Winner Cloning Loop
  1. test_01_subslug_reuse_and_offline_fallback
  2. test_02_hook_attribution_conservation_and_grading
  3. test_03_auto_winner_selection_weights_and_anti_fatigue
  4. test_04_stage1_closed_loop_integration_and_compliance
  5. test_05_server_route_and_block8_status_exposure
"""
from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

NODE_CONTROL_DIR = Path(__file__).resolve().parent.parent
if str(NODE_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(NODE_CONTROL_DIR))

import block2_ai  # noqa: E402
import block5_links  # noqa: E402
import block8_insights  # noqa: E402
import block9_strategist  # noqa: E402
import server  # noqa: E402


class TestBrick10RevenueAttribution(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.data_dir = self.tmp_dir / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        block8_insights.invalidate_block8_cache()
        block9_strategist._FALLBACK_STAGE1_ROTATION.clear()

    def tearDown(self):
        block8_insights.invalidate_block8_cache()
        self.tmp.cleanup()

    def test_01_subslug_reuse_and_offline_fallback(self):
        subslugs_f = self.data_dir / "block5_subslugs.json"
        lt_cache_f = self.data_dir / "block5_linktwin_cache.json"
        links_f = self.data_dir / "lens_links.json"
        links_f.write_text(
            json.dumps({
                "created": {
                    "sofiabienestar-es-fb-bio": "https://www.amazon.com/dp/B0GSP9ZCBF?aa_creativeid=bio150_sofia",
                    "carlos-fb-bio": "https://www.amazon.com/dp/B0GSP9ZCBF?aa_creativeid=bio150_carlos",
                },
                "deeplinks": {
                    "sofiabienestar-es-fb-bio": "https://linktw.in/lpsneg",
                    "carlos-fb-bio": "https://linktwin.co/slgfhg",
                },
            }),
            encoding="utf-8",
        )

        # 1. Offline fallback must never call network and must bind canonical page bio slug
        with mock.patch.object(block5_links, "_lt_request", side_effect=AssertionError("No network allowed offline")):
            fb_sofia = block5_links.ensure_hook_attribution_slug(
                "sofia", "hook::costco_4in1", "Costco 4-in-1", subslugs_file=subslugs_f, allow_network=False
            )
            fb_carlos = block5_links.ensure_hook_attribution_slug(
                "carlos", "hook::9pm_craving", "9PM Craving", subslugs_file=subslugs_f, allow_network=False
            )
            fb_lupita = block5_links.ensure_hook_attribution_slug(
                "lupita", "hook::abuela_kitchen_flex", "Abuela Kitchen", subslugs_file=subslugs_f, allow_network=False
            )
        self.assertEqual(fb_sofia["slug"], "lpsneg")
        self.assertEqual(fb_carlos["slug"], "slgfhg")
        self.assertEqual(fb_lupita["slug"], "zrpgtq")
        self.assertEqual(fb_sofia["attribution_mode"], "page_bio_fallback")
        self.assertTrue(fb_sofia["reused"])

        # 2. allow_network=True mints once, then reuses with 0 duplicate mints
        with mock.patch.object(
            block5_links,
            "_lt_request",
            return_value={"id": 901, "shorturl": "https://linktw.in/hkcos1"},
        ) as m_lt:
            mint1 = block5_links.ensure_hook_attribution_slug(
                "sofia",
                "hook::costco_4in1",
                "Costco $100 4-in-1 Switch",
                subslugs_file=subslugs_f,
                allow_network=True,
                api_key="test-key",
                links_file=links_f,
            )
            mint2 = block5_links.ensure_hook_attribution_slug(
                "sofia",
                "hook::costco_4in1",
                "Costco $100 4-in-1 Switch",
                subslugs_file=subslugs_f,
                allow_network=True,
                api_key="test-key",
                links_file=links_f,
            )
        self.assertEqual(m_lt.call_count, 1)
        self.assertFalse(mint1["reused"])
        self.assertTrue(mint2["reused"])
        self.assertEqual(mint1["slug"], "hkcos1")
        self.assertEqual(mint2["slug"], "hkcos1")

        # 3. Attribution map offline lookup (supports both list and dict schemas)
        lt_cache_f.write_text(
            json.dumps({"ok": True, "slug_clicks": {"hkcos1": 42, "lpsneg": 115}}),
            encoding="utf-8",
        )
        amap = block5_links.get_hook_attribution_map(subslugs_file=subslugs_f, linktwin_cache_file=lt_cache_f)
        self.assertEqual(amap["by_gene"][("sofia", "hook::costco_4in1")], "hkcos1")
        self.assertEqual(amap["by_slug"]["hkcos1"]["clicks"], 42)
        self.assertEqual(amap["by_slug"]["lpsneg"]["clicks"], 115)

        dict_subslugs_f = self.data_dir / "dict_subslugs.json"
        dict_subslugs_f.write_text(
            json.dumps({
                "items": [
                    {
                        "page_key": "carlos",
                        "gene_id": "hook::9pm_craving",
                        "hook_label": "9 PM Antojo",
                        "shorturl": "https://linktw.in/hk9pm1",
                    }
                ]
            }),
            encoding="utf-8",
        )
        amap2 = block5_links.get_hook_attribution_map(subslugs_file=dict_subslugs_f, linktwin_cache_file=lt_cache_f)
        self.assertEqual(amap2["by_gene"][("carlos", "hook::9pm_craving")], "hk9pm1")

    def test_02_hook_attribution_conservation_and_grading(self):
        meta_f = self.data_dir / "meta.json"
        lt_f = self.data_dir / "lt.json"
        sub_f = self.data_dir / "subslugs.json"
        tlog_f = self.data_dir / "tlog.json"
        sched_f = self.data_dir / "sched.json"
        sync_f = self.data_dir / "last_sync.json"

        meta_f.write_text(
            json.dumps({
                "ok": True,
                "views": 66000,
                "by_page": {
                    "sofia": {"views": 40000, "hold_3s_pct": 38.0},
                    "carlos": {"views": 18000, "hold_3s_pct": 33.0},
                    "lupita": {"views": 8000, "hold_3s_pct": 21.0},
                },
            }),
            encoding="utf-8",
        )
        sub_f.write_text(
            json.dumps([
                {
                    "page_key": "sofia",
                    "gene_id": "hook::costco_4in1",
                    "hook_label": "Costco $100 4-in-1 Switch",
                    "shorturl": "https://linktw.in/hkwin1",
                    "alias": "hkwin1",
                    "attribution_mode": "subslug",
                }
            ]),
            encoding="utf-8",
        )
        lt_f.write_text(
            json.dumps({
                "ok": True,
                "slug_clicks": {
                    "hkwin1": 240,
                    "lpsneg": 60,
                    "slgfhg": 45,
                    "zrpgtq": 0,
                },
            }),
            encoding="utf-8",
        )
        tlog_f.write_text(
            json.dumps([
                # WINNER (direct subslug, high clicks + high RPM)
                {"page_key": "sofia", "gene_id": "hook::costco_4in1", "hook_label": "Costco $100 4-in-1 Switch", "views": 25000, "hold_3s_pct": 43.5, "reels_count": 3, "output_file": "s1.mp4"},
                # SCALE (bio fallback on Sofia, strong 3s hold + clicks)
                {"page_key": "sofia", "gene_id": "hook::sugar_free_berry", "hook_label": "0g Azúcar Sabor Mora", "views": 15000, "hold_3s_pct": 34.0, "reels_count": 2, "output_file": "s2.mp4"},
                # TEST (low sample on Carlos, 1 reel, modest clicks)
                {"page_key": "carlos", "title": "Carlos: 9PM Kitchen Craving", "views": 18000, "hold_3s_pct": 33.0, "reels_count": 1, "output_file": "c1.mp4"},
                # PRUNE (Lupita, >= 3 reels, low hold < 24%, 0 clicks, low RPM)
                {"page_key": "lupita", "gene_id": "hook::bitter_drops", "hook_label": "Gotas Amargas vs Gomitas", "views": 8000, "hold_3s_pct": 19.5, "reels_count": 3, "output_file": "l1.mp4"},
            ]),
            encoding="utf-8",
        )
        # Add a fresh TEST gene with 0 views / 1 reel so TEST bucket is also exercised cleanly
        sched_f.write_text(
            json.dumps([
                {"page_key": "carlos", "gene_id": "hook::morning_cafe_pair", "hook_label": "Mañana con Café", "views": 0, "hold_3s_pct": 25.0, "reels_count": 1, "filename": "c2.mp4"},
            ]),
            encoding="utf-8",
        )
        # Total exact Amazon revenue = $600.00 + $180.00 + $27.81 = $807.81
        sync_f.write_text(
            json.dumps({
                "lens_earnings": {
                    "sofiabienestar-es-fb-bio": {"sales_usd": 600.00, "purchases": 18},
                    "carlos-fb-bio": {"sales_usd": 180.00, "purchases": 5},
                    "lupita-fb-bio": {"sales_usd": 0.00, "purchases": 0},
                }
            }),
            encoding="utf-8",
        )

        attr = block8_insights.build_hook_revenue_attribution(
            meta_cache_file=meta_f,
            linktwin_cache_file=lt_f,
            subslugs_file=sub_f,
            tournament_log_file=tlog_f,
            schedule_file=sched_f,
            sync_file=sync_f,
        )
        self.assertTrue(attr["ok"])
        s = attr["summary"]
        self.assertEqual(s["total_revenue_usd"], 780.00)
        self.assertLessEqual(abs(s["attributed_revenue_usd"] - s["total_revenue_usd"]), 0.05)
        self.assertEqual(s["total_clicks"], 345)

        by_id = {g["gene_id"]: g for g in attr["genes"]}
        self.assertEqual(by_id["hook::costco_4in1"]["grade"], "WINNER")
        self.assertEqual(by_id["hook::costco_4in1"]["selection_weight"], 2.2)
        self.assertEqual(by_id["hook::costco_4in1"]["clicks"], 240)
        self.assertEqual(by_id["hook::costco_4in1"]["attribution_mode"], "direct_subslug")
        self.assertEqual(by_id["hook::sugar_free_berry"]["clicks"], 60)
        self.assertEqual(by_id["hook::sugar_free_berry"]["attribution_mode"], "page_bio_fallback")
        self.assertEqual(by_id["hook::bitter_drops"]["grade"], "PRUNE")
        self.assertEqual(by_id["hook::bitter_drops"]["selection_weight"], 0.25)
        self.assertEqual(by_id["hook::morning_cafe_pair"]["grade"], "TEST")
        self.assertIn(by_id["hook::9pm_craving"]["grade"], ("WINNER", "SCALE"))

    def test_03_auto_winner_selection_weights_and_anti_fatigue(self):
        attr = {
            "ok": True,
            "genes": [
                {"gene_id": "hook::costco_4in1", "grade": "WINNER", "selection_weight": 2.2},
                {"gene_id": "hook::9pm_craving", "grade": "SCALE", "selection_weight": 1.4},
                {"gene_id": "hook::bitter_drops", "grade": "PRUNE", "selection_weight": 0.25},
                {"gene_id": "hook::age_45_reset", "grade": "TEST", "selection_weight": 1.0},
            ],
        }
        w_res = block9_strategist.compute_gene_selection_weights(attr, page_key="sofia")
        self.assertLessEqual(max(w_res["probabilities"].values()), 0.45 + 1e-6)
        self.assertAlmostEqual(sum(w_res["probabilities"].values()), 1.0, places=4)

        # Anti-fatigue recency penalty: 0.5x on last 2 recent genes
        w_recent = block9_strategist.compute_gene_selection_weights(
            attr,
            page_key="sofia",
            recent_gene_ids=["hook::age_45_reset", "hook::costco_4in1", "hook::9pm_craving"],
        )
        self.assertAlmostEqual(w_recent["weights"]["hook::costco_4in1"], 1.1, places=3)
        self.assertAlmostEqual(w_recent["weights"]["hook::9pm_craving"], 0.7, places=3)
        # age_45_reset was NOT in last 2 -> unpenalized
        self.assertAlmostEqual(w_recent["weights"]["hook::age_45_reset"], 1.0, places=3)

        # 1,000 seeded draws: WINNER beats PRUNE by >5x, max single gene <= 45%
        rng = random.Random(42)
        counts: dict[str, int] = {}
        for _ in range(1000):
            pick = block9_strategist.select_weighted_hook_gene("sofia", attribution=attr, rng=rng)
            counts[pick["gene_id"]] = counts.get(pick["gene_id"], 0) + 1
        self.assertGreater(counts["hook::costco_4in1"] / max(1, counts["hook::bitter_drops"]), 5.0)
        self.assertLessEqual(max(counts.values()) / 1000.0, 0.45)

    def test_04_stage1_closed_loop_integration_and_compliance(self):
        attr = {
            "ok": True,
            "genes": [
                {"gene_id": "hook::costco_4in1", "hook_label": "Costco $100 4-in-1 Switch", "grade": "WINNER", "selection_weight": 2.2, "est_revenue_usd": 480.0, "rpm_per_1k_views": 12.0, "hold_3s_pct": 44.0},
                {"gene_id": "hook::bitter_drops", "hook_label": "Gotas Amargas vs Gomitas", "grade": "PRUNE", "selection_weight": 0.25, "est_revenue_usd": 0.0, "rpm_per_1k_views": 0.0, "hold_3s_pct": 18.0},
            ],
        }
        # 1-arg backward-compatible call works cleanly
        with mock.patch.object(block8_insights, "collect_block8_status", return_value={"top_reels": [], "funnel": {}, "hook_attribution": attr}):
            b_compat = block9_strategist.build_deterministic_stage1_brief_fallback("carlos")
        self.assertTrue(b_compat["ok"])
        self.assertTrue(b_compat["lint_a"]["ok"])
        self.assertIn("attribution_grade", b_compat)
        self.assertIn("selection_weight", b_compat)

        # 100 seeded draws: picks winners strongly, avoids prunes, 0 medical claims
        rng = random.Random(123)
        winner_hits = 0
        prune_hits = 0
        for _ in range(100):
            brief = block9_strategist.build_deterministic_stage1_brief_fallback(
                "carlos", attribution=attr, rng=rng
            )
            self.assertTrue(brief["lint_a"]["ok"], msg=brief["lint_a"])
            self.assertIsNone(block2_ai.FORBIDDEN_MEDICAL_RE.search(brief["arm_a_hook"]))
            if brief["gene_id"] == "hook::costco_4in1":
                winner_hits += 1
            if brief["gene_id"] == "hook::bitter_drops":
                prune_hits += 1
        self.assertGreater(winner_hits, prune_hits * 3)

        # generate_ai_growth_brief injects REVENUE ATTRIBUTION DIRECTIVE cleanly
        captured_prompts: list[str] = []

        class _FakeResp:
            def __init__(self, payload: dict):
                self._raw = json.dumps(payload).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=45.0):
            body = json.loads(req.data.decode("utf-8"))
            captured_prompts.append(body["prompt"])
            return _FakeResp({
                "ok": True,
                "latency_ms": 120,
                "text": (
                    "TITLE: Costco 4-in-1 Gummy Switch\n"
                    "HYPOTHESIS: Price anchor boosts 3s hold.\n"
                    "VARIABLE: Costco price anchor\n"
                    "ARM_A: Oye compa, ¿sigues gastando cien dólares en Costco? Mira estas dos gomitas sin azúcar.\n"
                    "ARM_B: Si a las nueve te da antojo dulce compa, prueba dos gomitas con la cena.\n"
                    "VISUAL: Handheld smartphone video in warm US home kitchen, 50yo US Hispanic man holding jar chest-high eye-level."
                ),
            })

        with mock.patch.object(
            block8_insights,
            "collect_block8_status",
            return_value={
                "funnel": {"views": 10000, "hold_3s_pct": 38.0, "us_pct": 92.0, "atc": 12, "orders": 4, "sales_usd": 160.0},
                "hook_attribution": attr,
            },
        ), mock.patch.object(
            block9_strategist,
            "load_strategy_state",
            return_value={"genes": {"winning": [], "blacklisted": [], "active": []}},
        ), mock.patch.object(
            block9_strategist,
            "mine_live_objections",
            return_value={"top_objections": []},
        ), mock.patch.object(
            block9_strategist.urllib.request,
            "urlopen",
            side_effect=_fake_urlopen,
        ):
            ai_brief = block9_strategist.generate_ai_growth_brief(
                page_key="carlos",
                brief_file=self.data_dir / "last_brief.json",
            )
        self.assertTrue(ai_brief["ok"])
        self.assertEqual(len(captured_prompts), 1)
        self.assertIn("REVENUE ATTRIBUTION DIRECTIVE:", captured_prompts[0])
        self.assertIn("hook::costco_4in1", captured_prompts[0])
        self.assertIn("hook::bitter_drops", captured_prompts[0])

    def test_05_server_route_and_block8_status_exposure(self):
        # 1. collect_block8_status exposes hook_attribution cleanly
        meta_f = self.data_dir / "b8_meta.json"
        sync_f = self.data_dir / "b8_sync.json"
        db_f = self.data_dir / "b8.db"
        meta_f.write_text(json.dumps({"ok": True, "views": 25000, "by_page": {"sofia": {"views": 25000, "hold_3s_pct": 39.0}}}), encoding="utf-8")
        sync_f.write_text(
            json.dumps({
                "lens_earnings": {"sofiabienestar-es-fb-bio": {"sales_usd": 125.50, "purchases": 4}},
                "linktwin_clicks": {"lpsneg": 95},
            }),
            encoding="utf-8",
        )
        with mock.patch.object(block8_insights, "DATA_DIR", self.data_dir), \
             mock.patch.object(block5_links, "DATA_DIR", self.data_dir), \
             mock.patch.object(block5_links, "SUBSLUGS_FILE", self.data_dir / "subslugs.json"), \
             mock.patch.object(block5_links, "LINKTWIN_CACHE_FILE", self.data_dir / "lt.json"), \
             mock.patch.object(block8_insights, "LAST_SYNC_FILE", sync_f), \
             mock.patch.object(block8_insights, "META_CACHE_FILE", meta_f):
            b8 = block8_insights.collect_block8_status(meta_cache_file=meta_f, sync_file=sync_f, db_path=db_f)
        self.assertIn("hook_attribution", b8)
        self.assertTrue(b8["hook_attribution"]["ok"])
        self.assertEqual(b8["hook_attribution"]["summary"]["total_revenue_usd"], 125.50)

        # 2. GET /api/v1/block8/attribution returns HTTP 200 JSON
        with mock.patch.object(server, "DATA_DIR", self.data_dir), \
             mock.patch.object(server, "CONFIG_FILE", self.data_dir / "config.json"), \
             mock.patch.object(server, "EVENTS_FILE", self.data_dir / "events.jsonl"), \
             mock.patch.object(server, "AUTH_FILE", self.data_dir / "auth.json"), \
             mock.patch.object(server, "PASS_HINT_FILE", self.data_dir / "passphrase.txt"):
            server.ensure_auth_config()
            tok = server.issue_session_token()

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.NodeControlHandler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                with mock.patch.object(
                    block8_insights,
                    "build_hook_revenue_attribution",
                    return_value=b8["hook_attribution"],
                ):
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/v1/block8/attribution",
                        headers={"Cookie": f"{server.SESSION_COOKIE}={tok}"},
                    )
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        self.assertEqual(resp.status, 200)
                        payload = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["summary"]["attributed_revenue_usd"], 125.50)
            finally:
                httpd.shutdown()
                httpd.server_close()

        # 3. Verify static/app.js syntax & XSS safety on new Hook Revenue UI code
        app_js = (NODE_CONTROL_DIR / "static" / "app.js").read_text(encoding="utf-8")
        node_bin = Path("/Users/rocket/.nvm/versions/node/v22.23.4/bin/node")
        node_cmd = str(node_bin) if node_bin.is_file() else (shutil.which("node") or "")
        if node_cmd:
            proc = subprocess.run([node_cmd, "--check", str(NODE_CONTROL_DIR / "static" / "app.js")], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        m = re.search(r"// Hook Revenue & Auto-Winner Loop Card.*?// Top Performing Reels Table", app_js, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("innerHTML", m.group(0))

    def test_06_merge_content_reel_rows_dedupes_facebook_prefix_and_ui_chrome(self):
        """Live S20 FE catch: fresh 'Facebook <caption...>' and legacy '<caption...>' must dedupe to 1 row (no 2x views inflation)."""
        legacy = [
            {"page_key": "sofia", "caption": "2 gomitas cero azúcar con mi cena y adiós antojos nocturnos", "views": 201832},
            {"page_key": "sofia", "caption": '"Amiga, ¿esas gomitas para qué son?" La rutina de 2 gomitas', "views": 60870},
        ]
        fresh = [
            {"page_key": "sofia", "caption": "Facebook 2 gomitas cero azúcar con mi cena y adiós antojos", "views": 243882},
            {"page_key": "sofia", "caption": 'Facebook "Amiga, ¿esas gomitas para qué son?" La rutina', "views": 72783},
            {"page_key": "carlos", "caption": "Open Drop-down \u200b", "views": 33012},
        ]
        merged = block8_insights.merge_content_reel_rows(legacy, fresh)
        self.assertEqual(len(merged), 2, f"Expected 2 deduped Reels (UI chrome dropped), got {merged}")
        total = sum(int(r["views"]) for r in merged)
        self.assertEqual(total, 243882 + 72783)
        self.assertFalse(any(r["caption"].lower().startswith("facebook ") for r in merged))


if __name__ == "__main__":
    unittest.main()
