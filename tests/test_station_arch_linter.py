#!/usr/bin/env python3
"""TDD unit tests for scripts/station_arch_linter.py (all 6 rules: adversarial FAIL + clean PASS)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LINTER = REPO_ROOT / "scripts" / "station_arch_linter.py"


def _run_linter(*args: str, cwd: Path | None = None) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(LINTER), "--json", *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    self_payload = json.loads(proc.stdout)
    return proc.returncode, self_payload


class TestStationArchLinter(unittest.TestCase):
    def test_rule1_zero_click_blocks_direct_http_and_passes_clean_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bad_py = td_p / "bad_click.py"
            bad_py.write_text(
                "import requests\n"
                "url = 'https://linktw.in/lpsneg'\n"
                "requests.get(url, timeout=5)\n",
                encoding="utf-8",
            )
            bad_amz = td_p / "bad_amz.py"
            bad_amz.write_text(
                "import urllib.request\n"
                "urllib.request.urlopen('https://www.amazon.com/dp/B0DF65H21K?tag=rootation-20')\n",
                encoding="utf-8",
            )
            bad_sh = td_p / "bad_curl.sh"
            bad_sh.write_text("#!/usr/bin/env bash\ncurl -I https://linktwin.co/wrkpfe\n", encoding="utf-8")

            for fp in (bad_py, bad_amz, bad_sh):
                rc, res = _run_linter("--paths", str(fp))
                self.assertNotEqual(rc, 0, msg=f"Expected BLOCK on {fp.name}: {res}")
                rules = {v["rule_id"] for v in res["violations"]}
                self.assertIn("ARCH001_ZERO_CLICK_VIOLATION", rules)
                self.assertTrue(all(v.get("remediation") for v in res["violations"]))

            good_py = td_p / "good_reader.py"
            good_py.write_text(
                '"""NEVER curl linktw.in or amazon.com URLs."""\n'
                "import json\n"
                "from pathlib import Path\n"
                "data = json.loads(Path('duckdb_waterfall_report.json').read_text())\n",
                encoding="utf-8",
            )
            rc, res = _run_linter("--paths", str(good_py))
            self.assertEqual(rc, 0, msg=f"Unexpected violation on valid code: {res}")
            self.assertEqual(res["violations"], [])

    def test_rule2_retired_maya_blocks_active_dispatch_and_passes_active_personas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bad_asset = td_p / "dispatch_maya.py"
            bad_asset.write_text(
                "REF_IMG = 'assets/04_Persona_Maya_EN.jpg'\n"
                "schedule_reel(page_key='maya', ref=REF_IMG)\n",
                encoding="utf-8",
            )
            rc, res = _run_linter("--paths", str(bad_asset))
            self.assertNotEqual(rc, 0, msg=f"Expected BLOCK on Maya dispatch: {res}")
            rules = {v["rule_id"] for v in res["violations"]}
            self.assertIn("ARCH002_RETIRED_MAYA_PERSONA", rules)

            bad_json = td_p / "maya_job.json"
            bad_json.write_text(json.dumps({"page_key": "maya", "persona": "Maya", "ref": "04_Persona_Maya_EN.jpg"}), encoding="utf-8")
            rc2, res2 = _run_linter("--paths", str(bad_json))
            self.assertNotEqual(rc2, 0)
            self.assertIn("ARCH002_RETIRED_MAYA_PERSONA", {v["rule_id"] for v in res2["violations"]})

            good_py = td_p / "dispatch_sofia.py"
            good_py.write_text("schedule_reel(page_key='sofia', ref='assets/01_Persona_Sofia_ES.jpg')\n", encoding="utf-8")
            rc3, res3 = _run_linter("--paths", str(good_py))
            self.assertEqual(rc3, 0, msg=res3)

    def test_rule3_p2_p4_wifi_enable_blocks_and_disable_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bad_sh = td_p / "bad_wifi.sh"
            bad_sh.write_text("#!/usr/bin/env bash\nadb shell svc wifi enable\n", encoding="utf-8")
            bad_py = td_p / "bad_wifi.py"
            bad_py.write_text("import subprocess\nsubprocess.run(['adb', 'shell', 'settings', 'put', 'global', 'wifi_on', '1'])\n", encoding="utf-8")

            for fp in (bad_sh, bad_py):
                rc, res = _run_linter("--paths", str(fp))
                self.assertNotEqual(rc, 0, msg=f"Expected BLOCK on {fp.name}: {res}")
                self.assertIn("ARCH003_P2_P4_WIFI_ENABLE", {v["rule_id"] for v in res["violations"]})

            good_sh = td_p / "good_wifi.sh"
            good_sh.write_text("#!/usr/bin/env bash\nadb shell svc wifi disable\nadb shell settings put global wifi_on 0\n", encoding="utf-8")
            rc, res = _run_linter("--paths", str(good_sh))
            self.assertEqual(rc, 0, msg=res)

    def test_rule4_immutable_gate_edits_blocked_without_countersign(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            # Case A: programmatic write attempt against immutable file
            bad_writer = td_p / "tamper.py"
            bad_writer.write_text(
                "from pathlib import Path\n"
                "Path('scripts/pre_ship_media_qa_gate.py').write_text('# relaxed')\n",
                encoding="utf-8",
            )
            rc, res = _run_linter("--paths", str(bad_writer))
            self.assertNotEqual(rc, 0, msg=res)
            self.assertIn("ARCH004_IMMUTABLE_GATE_EDIT", {v["rule_id"] for v in res["violations"]})

            # Case B: staged edit in a temp git repo
            git_repo = td_p / "repo"
            (git_repo / "scripts").mkdir(parents=True)
            guard = git_repo / "scripts" / "preflight_browser_guard.py"
            guard.write_text("# v1\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=str(git_repo), check=True)
            subprocess.run(["git", "config", "user.email", "test@local"], cwd=str(git_repo), check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=str(git_repo), check=True)
            subprocess.run(["git", "add", "."], cwd=str(git_repo), check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(git_repo), check=True)

            guard.write_text("# v2 modified without countersign\n", encoding="utf-8")
            subprocess.run(["git", "add", "scripts/preflight_browser_guard.py"], cwd=str(git_repo), check=True)

            rc_staged, res_staged = _run_linter("--repo-root", str(git_repo), "--staged", cwd=git_repo)
            self.assertNotEqual(rc_staged, 0, msg=res_staged)
            self.assertIn("ARCH004_IMMUTABLE_GATE_EDIT", {v["rule_id"] for v in res_staged["violations"]})

            # With explicit root countersign token, Rule 4 allows the audited change
            rc_cs, res_cs = _run_linter(
                "--repo-root", str(git_repo), "--staged", "--countersign-token", "ROOT-COUNTERSIGN-SOUFIANE-001", cwd=git_repo
            )
            self.assertEqual(rc_cs, 0, msg=res_cs)

    def test_rule5_unprotected_pbcopy_blocked_and_guarded_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bad_py = td_p / "bad_clip.py"
            bad_py.write_text("import subprocess\nsubprocess.run(['pbcopy'], input=b'hello')\n", encoding="utf-8")
            rc, res = _run_linter("--paths", str(bad_py))
            self.assertNotEqual(rc, 0, msg=res)
            self.assertIn("ARCH005_UNPROTECTED_PBCOPY", {v["rule_id"] for v in res["violations"]})

            good_py = td_p / "good_clip.py"
            good_py.write_text(
                "import os, subprocess\n"
                "if not os.environ.get('ELEMENTAL_NO_CLIPBOARD'):\n"
                "    subprocess.run(['pbcopy'], input=b'hello')\n",
                encoding="utf-8",
            )
            rc2, res2 = _run_linter("--paths", str(good_py))
            self.assertEqual(rc2, 0, msg=res2)

    def test_rule6_retired_model_strings_blocked_and_elemental_v4_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            for idx, snippet in enumerate(
                [
                    "MODEL = 'flash_lite'\n",
                    "MODEL = 'gemini-3.5-flash'\n",
                    "MODEL = 'gemini-3.8-flash'\n",
                    "MODEL = 'gemini-4-argon'\n",
                    "MODEL = 'claude-opus-4-6'\n",
                    "MODEL = 'claude-sonnet-4-6'\n",
                ]
            ):
                fp = td_p / f"bad_model_{idx}.py"
                fp.write_text(snippet, encoding="utf-8")
                rc, res = _run_linter("--paths", str(fp))
                self.assertNotEqual(rc, 0, msg=f"Expected BLOCK on {snippet.strip()}: {res}")
                self.assertIn("ARCH006_RETIRED_MODEL_STRING", {v["rule_id"] for v in res["violations"]})

            good_py = td_p / "good_models.py"
            good_py.write_text(
                "ARCHITECT = 'gemini-4-neon-xhigh'\n"
                "WORKER = 'gemini-4-hydrogen-xhigh'\n",
                encoding="utf-8",
            )
            rc, res = _run_linter("--paths", str(good_py))
            self.assertEqual(rc, 0, msg=res)

    def test_adversarial_evasion_vectors_all_20_blocked(self) -> None:
        evasions = [
            ("e1a.py", "import requests as req\nreq.get('https://linktw.in/sofia-bio')\n", "ARCH001_ZERO_CLICK_VIOLATION"),
            ("e1b.py", "from requests import get\nget('https://amazon.com/dp/B0DF65H21K')\n", "ARCH001_ZERO_CLICK_VIOLATION"),
            ("e1c.py", "import httpx\nhttpx.Client().get('https://linktwin.co/sofia')\n", "ARCH001_ZERO_CLICK_VIOLATION"),
            ("e1d.py", "import requests\nrequests.get(''.join(['https://amazo', 'n.com/dp/B0DF65H21K']))\n", "ARCH001_ZERO_CLICK_VIOLATION"),
            ("e1e.py", "import requests\nrequests.get('https://%s/%s' % ('linktw.in', 'abc'))\n", "ARCH001_ZERO_CLICK_VIOLATION"),
            ("e2a.py", "persona: str = 'maya'\n", "ARCH002_RETIRED_MAYA_PERSONA"),
            ("e2b.py", "img = '04_Persona_' + 'Maya_EN.jpg'\n", "ARCH002_RETIRED_MAYA_PERSONA"),
            ("e2c.py", "submit_flow(persona='maya')\n", "ARCH002_RETIRED_MAYA_PERSONA"),
            ("e2d.py", "job = {'account': 'maya'}\n", "ARCH002_RETIRED_MAYA_PERSONA"),
            ("e3a.py", "import subprocess\nsubprocess.run(['adb', 'shell', 'cmd', 'wifi', 'set-wifi-enabled', 'enabled'])\n", "ARCH003_P2_P4_WIFI_ENABLE"),
            ("e3b.py", "import subprocess\nsubprocess.run(['adb', 'shell', 'svc', 'wifi'] + ['enable'])\n", "ARCH003_P2_P4_WIFI_ENABLE"),
            ("e3c.py", "import subprocess\nsubprocess.run(['adb', 'shell', 'settings', 'put', 'global', 'wifi_on', str(1)])\n", "ARCH003_P2_P4_WIFI_ENABLE"),
            ("e4a.py", "from pathlib import Path\nPath('scripts/preflight_browser_guard.py').open('w').write('x')\n", "ARCH004_IMMUTABLE_GATE_EDIT"),
            ("e4b.py", "open('scripts/pre_ship_media_qa_gate.py', 'wb+').write(b'x')\n", "ARCH004_IMMUTABLE_GATE_EDIT"),
            ("e4c.py", "import os\nos.rename('/tmp/evil.py', 'scripts/preflight_browser_guard.py')\n", "ARCH004_IMMUTABLE_GATE_EDIT"),
            ("e5a.py", "# NOTE: remember ELEMENTAL_NO_CLIPBOARD\nimport subprocess\nsubprocess.run(['pbcopy'], input=b'pwned')\n", "ARCH005_UNPROTECTED_PBCOPY"),
            ("e5b.sh", "#!/usr/bin/env bash\n# TODO: add ELEMENTAL_NO_CLIPBOARD guard later\necho hi | pbcopy\n", "ARCH005_UNPROTECTED_PBCOPY"),
            ("e6a.py", "MODEL: str = 'argon'\n", "ARCH006_RETIRED_MODEL_STRING"),
            ("e6b.py", "m = 'flash_' + 'lite'\n", "ARCH006_RETIRED_MODEL_STRING"),
            ("e6c.py", "m = 'gemini-4-flash-lite'\n", "ARCH006_RETIRED_MODEL_STRING"),
        ]
        with tempfile.TemporaryDirectory() as td:
            for fname, code, expected_rule in evasions:
                fp = Path(td) / fname
                fp.write_text(code, encoding="utf-8")
                rc, res = _run_linter("--paths", str(fp))
                rules = {v["rule_id"] for v in res["violations"]}
                self.assertNotEqual(rc, 0, msg=f"Evasion {fname} was NOT blocked! res={res}")
                self.assertIn(expected_rule, rules, msg=f"Evasion {fname} missed {expected_rule}: {rules}")

    def test_default_repo_lint_passes_cleanly(self) -> None:
        rc, res = _run_linter()
        self.assertEqual(rc, 0, msg=f"Default repo lint failed: {res}")
        self.assertTrue(res["ok"])
        self.assertGreater(res["files_scanned"], 10)


if __name__ == "__main__":
    unittest.main()
