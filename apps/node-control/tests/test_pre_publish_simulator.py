"""Unit tests for Mac-only 4-Stage Pre-Publish Video & 6-Family Audience Simulator."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

NODE_CTRL = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = NODE_CTRL / "scripts"
for p in (str(NODE_CTRL), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import pre_publish_simulator as sim  # noqa: E402
import simulator_studio  # noqa: E402


class TestPrePublishSimulator(unittest.TestCase):
    def test_01_frozen_anchor_ordering_law_holds(self):
        gold = sim.simulate_reel(
            caption=sim.FROZEN_ANCHORS["gold_sofia_5"]["caption"],
            script=sim.FROZEN_ANCHORS["gold_sofia_5"]["script"],
            page_key="sofia",
            include_tournament=False,
        )
        silver = sim.simulate_reel(
            caption=sim.FROZEN_ANCHORS["silver_sofia_7"]["caption"],
            script=sim.FROZEN_ANCHORS["silver_sofia_7"]["script"],
            page_key="sofia",
            include_tournament=False,
        )
        trap = sim.simulate_reel(
            caption=sim.FROZEN_ANCHORS["trap_sofia_1"]["caption"],
            script=sim.FROZEN_ANCHORS["trap_sofia_1"]["script"],
            page_key="sofia",
            include_tournament=False,
        )
        self.assertEqual(gold["verdict"], "SHIP")
        self.assertEqual(silver["verdict"], "SHIP")
        self.assertNotEqual(trap["verdict"], "SHIP")
        self.assertGreater(gold["comment_intent_index"], silver["comment_intent_index"])
        self.assertGreater(silver["comment_intent_index"], trap["comment_intent_index"] + 30.0)
        self.assertEqual(len(gold["stage3_families"]), 6)

    def test_02_mateo_catches_carlos_mexico_spillover_and_passes_us_locked_version(self):
        mx_trap = sim.simulate_reel(
            caption=sim.FROZEN_ANCHORS["spillover_carlos_111k"]["caption"],
            script=sim.FROZEN_ANCHORS["spillover_carlos_111k"]["script"],
            page_key="carlos",
            include_tournament=False,
        )
        self.assertGreaterEqual(mx_trap["mexico_spillover_risk_pct"], 50.0)
        self.assertNotEqual(mx_trap["verdict"], "SHIP")

        us_fixed = sim.simulate_reel(
            caption='¿$120 dólares en Walgreens o Costco USA por 4 frascos distintos? 🇺🇸 Cambié a 2 gomitas sin azúcar con canela de Ceilán solo en Amazon EE. UU. Toca el enlace azul en mi bio 👇 #ad #LatinosEnUSA #AmazonUSA',
            script="Saqué cuenta en dólares aquí en USA: mejor un bote con canela de Ceilán en Amazon. ¿Tienda o línea?",
            page_key="carlos",
            include_tournament=False,
        )
        self.assertLessEqual(us_fixed["mexico_spillover_risk_pct"], 25.0)
        self.assertEqual(us_fixed["verdict"], "SHIP")

    def test_03_meta_redteamer_hard_vetoes_medical_links_long_script_and_clones(self):
        med = sim.simulate_reel(
            caption="Cura la diabetes con 2 gomitas sin azúcar en Amazon EE. UU. 🇺🇸 #ad #LatinosEnUSA",
            page_key="sofia",
            include_tournament=False,
        )
        self.assertFalse(med["compliance_ok"])
        self.assertEqual(med["verdict"], "REJECT")

        url_cap = sim.simulate_reel(
            caption="Compra en https://linktw.in/lpsneg solo en Amazon EE. UU. 🇺🇸 #ad #LatinosEnUSA",
            page_key="sofia",
            include_tournament=False,
        )
        self.assertFalse(url_cap["compliance_ok"])
        self.assertEqual(url_cap["verdict"], "REJECT")

        long_script = " ".join(["palabra"] * 22)
        rush = sim.simulate_reel(
            caption="Lo único que sí mantuve cada noche con mi cena 🇺🇸 #ad #LatinosEnUSA #AmazonUSA",
            script=long_script,
            page_key="sofia",
            include_tournament=False,
        )
        self.assertFalse(rush["compliance_ok"])
        self.assertEqual(rush["verdict"], "REJECT")

        dup_cap = 'Lo único que sí mantuve cada noche con mi cena (nunca en ayunas) 🍓🇺🇸 #ad #LatinosEnUSA #AmazonUSA'
        clone = sim.simulate_reel(
            caption=dup_cap,
            page_key="sofia",
            existing_captions=[dup_cap],
            include_tournament=False,
        )
        self.assertFalse(clone["compliance_ok"])
        self.assertEqual(clone["verdict"], "REJECT")

    def test_04_best_of_3_tournament_crowns_highest_ev_take(self):
        tourn = sim.compare_takes([
            {
                "id": "passive_spoiler",
                "page_key": "carlos",
                "caption": "2 gomitas cero azúcar con mi cena. Enlace en bio #ad #bienestar",
            },
            {
                "id": "us_ritual_winner",
                "page_key": "carlos",
                "caption": 'Lo único que sí mantuve cada noche con mi cena (nunca en ayunas) 🇺🇸 0g azúcar con canela de Ceilán solo en Amazon EE. UU. 👇 Comenta "PRECIO" #ad #LatinosEnUSA #AmazonUSA',
            },
            {
                "id": "mexico_trap",
                "page_key": "carlos",
                "caption": sim.FROZEN_ANCHORS["spillover_carlos_111k"]["caption"],
            },
        ])
        self.assertTrue(tourn["ok"])
        self.assertEqual(tourn["winner_id"], "us_ritual_winner")
        self.assertEqual(tourn["winner_verdict"], "SHIP")

    def test_05_spearman_rho_and_studio_ui_zero_xss_and_js_syntax(self):
        self.assertEqual(sim.spearman_rho([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]), 1.0)
        self.assertEqual(sim.spearman_rho([1, 2, 3, 4, 5], [50, 40, 30, 20, 10]), -1.0)

        html = simulator_studio.HTML_PAGE
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(sink, html)
        scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.S | re.I)
        self.assertEqual(len(scripts), 1)
        ids_defined = set(re.findall(r'\bid=["\']([^"\']+)["\']', html))
        ids_used = set(re.findall(r"\$\(\s*['\"]([^'\"]+)['\"]\s*\)", scripts[0]))
        self.assertEqual(sorted(ids_used - ids_defined), [])

        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
            tf.write(scripts[0])
            tpath = Path(tf.name)
        try:
            res = subprocess.run(["node", "--check", str(tpath)], capture_output=True, text=True, timeout=10)
            self.assertEqual(res.returncode, 0, f"Studio JS syntax error: {res.stderr}")
        finally:
            tpath.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
