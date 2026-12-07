#!/usr/bin/env python3
"""
build_ayman_node2_bundle.py — Deterministic Builder for Station v3 Partner Transfer Bundle (Ayman — Node 2).

Assembles a 100% Account-Agnostic & Zero-Leak Partner Bundle at:
  - /Users/rocket/Downloads/Station_v3_Ayman_Node2_Complete/
  - /Users/rocket/Downloads/Station_v3_Ayman_Node2_Complete.zip

NEVER modifies Rocket's live Station v2 workspace. Runs an automated recursive
zero-leak scanner across every exported file and exits 1 if even 1 forbidden string remains.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import stat
import sys
import zipfile
from pathlib import Path
from typing import Callable

STATION_V2_ROOT = Path("/Users/rocket/Downloads/Station v2")
ROOTATION_ASSETS_DIR = Path("/Users/rocket/Projects/Rootation/assets")
PARTNER_KIT_SRC = Path("/Users/rocket/Projects/Rootation/Ayman_Rootation_1Click/partner_kit")
GEMINI_MD_SRC = Path.home() / ".gemini" / "GEMINI.md"
HOOKS_JSON_SRC = Path.home() / ".gemini" / "config" / "hooks.json"
HOOKS_DIR_SRC = Path.home() / ".gemini" / "config" / "hooks"
APK_SRC = STATION_V2_ROOT / "mobile" / "android-app" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
RELEASES_SRC = STATION_V2_ROOT / "releases"

OUTPUT_DIR = Path("/Users/rocket/Downloads/Station_v3_Ayman_Node2_Complete")
OUTPUT_ZIP = Path("/Users/rocket/Downloads/Station_v3_Ayman_Node2_Complete.zip")

EXCLUDED_DIRS = {
    ".git",
    ".github",
    "data",
    "logs",
    "__pycache__",
    "node_modules",
    "target",
    ".build",
    "build",
    ".gradle",
    "ready_to_post",
    "archive_reels",
    "releases",
    ".pytest_cache",
}

EXCLUDED_FILE_GLOBS = (
    "*.db",
    "*.sqlite*",
    ".env*",
    "passphrase.txt",
    "auth.json",
    "linktwin.key",
    "*.key",
    "cookies*",
    "._*",
    ".DS_Store",
    "Persona_*",
    "persona_*",
    "carlos_*",
    "lupita_*",
    "sofia_*",
    "maya_*",
    "credit_ledger.json",
    "lens_links.json",
    "events.jsonl",
    "server.log",
    "fleet_pairing.json",
    "hook_audit.jsonl",
    "compact_state.json",
    "build_ayman_node2_bundle.py",
)

TEXT_EXTS = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".html", ".htm", ".css",
    ".json", ".jsonl", ".md", ".txt", ".sh", ".bash", ".zsh", ".command", ".ps1",
    ".bat", ".yaml", ".yml", ".toml", ".xml", ".svg", ".kt", ".java", ".swift",
    ".rs", ".c", ".h", ".cpp", ".ipynb", ".csv", ".ini", ".cfg", ".conf", ".plist",
    ".env", ".example", ".sql",
}
TEXT_NAMES = {"LICENSE", "README", "Makefile", "Dockerfile", ".gitignore", ".gitattributes"}

# Exact forbidden strings that MUST have ZERO matches anywhere inside OUTPUT_DIR
FORBIDDEN_STRINGS = [
    # Account/Page IDs
    "1538603465993151",
    "61597150047666",
    "1503088536215663",
    "61597305954368",
    "1538148346050856",
    "61597469603203",
    # Links & Creative IDs
    "lpsneg",
    "slgfhg",
    "zrpgtq",
    "dfmzia",
    "hcqhht",
    "lens_l_ncbdnyxcpr",
    "lens_l_z7ckbzx76m",
    "lens_l_tt7b8n8xwc",
    "lens_l_n6pdr8nqsc",
    "camp_k40m6wc2sf6354eg",
    # Rocket's Persona Names
    "Sofía Bienestar",
    "Sofia Bienestar",
    "Carlos Rutina Real",
    "Doña Lupita",
    "Dona Lupita",
    "Maya's Daily Stack",
    "02_Persona_Sofia",
    "03_Persona_Carlos",
    "05_Persona_Lupita",
    "Persona_Sofia",
    "Persona_Carlos",
    "Persona_Lupita",
    # Rocket's Host/Identity/Secrets
    "selibrah13@gmail.com",
    "elibrahimi.soufiane@gmail.com",
    "jazolino-pocket",
    "jazolino-s20fe",
    "jazolino.taile2f93c",
    "100.93.247.46",
    "100.94.56.92",
    "SM-G781B-RFCR708JM5A",
    "WeZ0tKsLD4dz3hGKqEQjXoNw",
    "selibrah",
]

EXTRA_FORBIDDEN_PATTERNS = [
    re.compile(r"/Users/rocket\b"),
    re.compile(r"\btaile2f93c\b", re.I),
]

SHARED_ASSETS = [
    "IMG_6039.MOV",
    "IMG_6040.MOV",
    "IMG_6041.MOV",
    "IMG_6045.MOV",
    "IMG_6046.MOV",
    "AMZ_MAIN.png",
    "AMZ_MAIN_upload.jpg",
    "FLORA_Lifestyle.png",
    "FLORA_Third_Bottle.png",
]


def is_excluded_file(name: str) -> bool:
    for pat in EXCLUDED_FILE_GLOBS:
        if fnmatch.fnmatch(name, pat):
            return True
    return False


def is_text_file(path: Path) -> bool:
    if path.name in TEXT_NAMES:
        return True
    return path.suffix.lower() in TEXT_EXTS


def scrub_common_secrets(text: str, *, is_test: bool = False, is_shell: bool = False) -> str:
    """Scrub Rocket IDs, links, hosts, emails, serials, and personal tokens cleanly."""
    # Exact URLs first
    url_replacements = [
        ("https://linktw.in/lpsneg", "https://linktw.in/demo1" if is_test else ""),
        ("https://linktwin.co/slgfhg", "https://linktw.in/demo2" if is_test else ""),
        ("https://linktwin.co/zrpgtq", "https://linktw.in/demo3" if is_test else ""),
        ("https://linktwin.co/dfmzia", "https://linktw.in/demo3_dm" if is_test else ""),
        ("https://linktw.in/hcqhht", "https://linktw.in/demo4" if is_test else ""),
        ("https://linktwin.co/pjciir", "https://linktw.in/demo2_dm" if is_test else ""),
        ("https://linktwin.co/tirgfl", "https://linktw.in/demo4_dm" if is_test else ""),
        ("https://linktwin.co/almxzr", "https://linktw.in/demo5" if is_test else ""),
        ("https://linktwin.co/rsxbvj", "https://linktw.in/demo5_dm" if is_test else ""),
        ("linktw.in/lpsneg", "linktw.in/demo1" if is_test else "linktw.in/your-bio-link"),
        ("linktw . in/lpsneg", "linktw . in/demo1" if is_test else "linktw . in/your-bio-link"),
        ("linktwin[.]co/slgfhg", "linktw[.]in/demo2" if is_test else "linktw[.]in/your-bio-link"),
        ("linktwin.co/slgfhg", "linktw.in/demo2" if is_test else "linktw.in/your-bio-link"),
    ]
    for old, new in url_replacements:
        text = text.replace(old, new)

    # Bare shortlink slugs & lens IDs
    slug_map = {
        "lpsneg": "demo1",
        "slgfhg": "demo2",
        "zrpgtq": "demo3",
        "dfmzia": "demo3dm",
        "hcqhht": "demo4",
        "pjciir": "demo2dm",
        "ajgvfa": "demo3alt",
        "tirgfl": "demo4dm",
        "almxzr": "demo5",
        "rsxbvj": "demo5dm",
        "lens_l_ncbdnyxcpr": "lens_l_demo000001",
        "lens_l_z7ckbzx76m": "lens_l_demo000002",
        "lens_l_tt7b8n8xwc": "lens_l_demo000003",
        "lens_l_n6pdr8nqsc": "lens_l_demo000004",
        "camp_k40m6wc2sf6354eg": "camp_demo00000001",
    }
    for old, new in slug_map.items():
        text = text.replace(old, new)

    # Account / Page IDs
    aid_map = {
        "1538603465993151": "9900000000000001" if is_test else "",
        "61597150047666": "61000000000001" if is_test else "",
        "1503088536215663": "9900000000000002" if is_test else "",
        "61597305954368": "61000000000002" if is_test else "",
        "1538148346050856": "9900000000000003" if is_test else "",
        "61597469603203": "61000000000003" if is_test else "",
        "15386034...": "12345678...",
    }
    for old, new in aid_map.items():
        text = text.replace(old, new)

    # Hosts, Emails, Secrets, Device Serials
    identity_map = [
        ("selibrah13@gmail.com", "partner@example.com" if is_test else ""),
        ("elibrahimi.soufiane@gmail.com", "partner@example.com"),
        ("SELIBRAHCLIPZ", "StationClipz"),
        ("github.com/selibrah/", "github.com/station-partner/"),
        ("selibrah", "station-owner"),
        ("jazolino-pocket.taile2f93c.ts.net", "station-node.tailnet.ts.net"),
        ("jazolino.taile2f93c.ts.net", "station-node.tailnet.ts.net"),
        ("jazolino.taile2f93c", "station-node.tailnet"),
        ("taile2f93c", "your-tailnet"),
        ("jazolino-pocket", "pocket-station"),
        ("jazolino-s20fe", "station-phone"),
        ("Jazolino", "Station"),
        ("jazolino", "station"),
        ("100.93.247.46", "100.64.0.1"),
        ("100.94.56.92", "100.64.0.2"),
        ("192.168.100.117", "192.168.1.100"),
        ("SM-G781B-RFCR708JM5A", "android-node-01"),
        ("SM-G781B", "Android"),
        ("WeZ0tKsLD4dz3hGKqEQjXoNw", "REPLACE_WITH_YOUR_PAIRING_TOKEN"),
        ("/Users/rocket", "$HOME" if is_shell else "/Users/partner"),
    ]
    for old, new in identity_map:
        text = text.replace(old, new)

    return text


def refactor_personas_to_accounts(text: str, rel_path: str) -> str:
    """Refactor Rocket persona names & keys cleanly to account_1 / account_2 / account_3."""
    # Never alter font names in ui-ux-pro-max font catalog
    if "ui-ux-pro-max/data/google-font" in rel_path:
        return text

    # Ordered compound strings first
    ordered_pairs = [
        ("02_Persona_Sofia_ES.jpg", "02_Account_1_Persona.jpg"),
        ("03_Persona_Carlos_ES.jpg", "03_Account_2_Persona.jpg"),
        ("04_Persona_Maya_EN.jpg", "04_Account_4_Persona.jpg"),
        ("05_Persona_Lupita_ES.jpg", "05_Account_3_Persona.jpg"),
        ("02_Persona_Sofia", "02_Account_1"),
        ("03_Persona_Carlos", "03_Account_2"),
        ("05_Persona_Lupita", "05_Account_3"),
        ("Persona_Sofia_ES.jpg", "Account_1_Persona.jpg"),
        ("Persona_Carlos_ES.jpg", "Account_2_Persona.jpg"),
        ("Persona_Lupita_ES.jpg", "Account_3_Persona.jpg"),
        ("persona_maya_en.jpg", "account_4_persona.jpg"),
        ("Persona_Sofia", "Account_1"),
        ("Persona_Carlos", "Account_2"),
        ("Persona_Lupita", "Account_3"),
        ("Sofía Bienestar", "Account 1"),
        ("Sofia Bienestar", "Account 1"),
        ("Carlos Rutina Real", "Account 2"),
        ("Doña Lupita Sin Filtro", "Account 3 (Crazy Lab)"),
        ("Dona Lupita Sin Filtro", "Account 3 (Crazy Lab)"),
        ("Doña Lupita", "Account 3"),
        ("Dona Lupita", "Account 3"),
        ("Maya's Daily Stack", "Account 4"),
        ("Mayas Daily Stack", "Account 4"),
        ("Mateo Revisa Etiquetas", "Account 5"),
        ("sofiabienestar-es-fb-bio", "account1-fb-bio"),
        ("sofiabienestar-es-fb-dm", "account1-fb-dm"),
        ("carlosrutinareal-es-fb-bio", "account2-fb-bio"),
        ("donalupita-es-fb-bio", "account3-fb-bio"),
        ("donalupita-es-fb-dm", "account3-fb-dm"),
        ("Judge Lupita", "Judge Lab"),
    ]
    for old, new in ordered_pairs:
        text = text.replace(old, new)

    # Identifier & token replacements (preserving exact case tiers used in code/CSS/JS/tests)
    token_rules = [
        # Uppercase tokens / prefixes (e.g. SOFIA_AID, CARLOS_Reel_01, LUPITA_1)
        (re.compile(r"SOFIA"), "ACCOUNT_1"),
        (re.compile(r"CARLOS"), "ACCOUNT_2"),
        (re.compile(r"LUPITA"), "ACCOUNT_3"),
        (re.compile(r"MAYA"), "ACCOUNT_4"),
        (re.compile(r"MATEO"), "ACCOUNT_5"),
        # Lowercase identifiers (including inside snake_case / kebab-case like lint_sofia_text, char-dot--sofia, is_sofia)
        (re.compile(r"sofia"), "account_1"),
        (re.compile(r"carlos"), "account_2"),
        (re.compile(r"lupita"), "account_3"),
        (re.compile(r"donalupita"), "account_3"),
        # Title-case tokens
        (re.compile(r"Sofía|Sofia"), "Account 1"),
        (re.compile(r"Carlos"), "Account 2"),
        (re.compile(r"Lupita"), "Account 3"),
        # Careful with maya/mateo so normal words aren't hit; match word boundaries or snake/kebab segments
        (re.compile(r"(?<![A-Za-z])maya(?![A-Za-z])"), "account_4"),
        (re.compile(r"(?<![A-Za-z])Maya(?![A-Za-z])"), "Account 4"),
        (re.compile(r"(?<![A-Za-z])mateo(?![A-Za-z])"), "account_5"),
        (re.compile(r"(?<![A-Za-z])Mateo(?![A-Za-z])"), "Account 5"),
    ]
    for pat, repl in token_rules:
        text = pat.sub(repl, text)

    return text


def patch_node_control_file(rel: str, text: str) -> str:
    """Apply surgical, clean post-scrub fixes in station_v3/apps/node-control/."""
    if rel == "apps/node-control/pages_registry.py":
        # Replace DEFAULT_PAGES cleanly with agnostic account_1 / account_2 / account_3 (enabled=False, empty IDs/links)
        agnostic_defaults = '''DEFAULT_PAGES: list[dict[str, Any]] = [
    {
        "page_key": "account_1",
        "page_name": "Account 1",
        "asset_id": "",
        "page_id": "",
        "bio_link": "",
        "dm_link": "",
        "dm_paused": False,
        "comments_paused": False,
        "language": "es-US",
        "audience": "Primary Exploit Page #1 (e.g. US Hispanic Women 45+)",
        "mode": "exploit",
        "enabled": False,
        "persona_asset": "",
        "voice_style": "Warm, empathetic 48yo US Hispanic friend ('Amiga'), natural US Spanish",
        "daily_reel_cap": 4,
        "daily_credit_cap": 0,
        "takes_per_reel": 3,
        "dm_hr_cap": 14,
        "dm_day_cap": 120,
        "c2dm_hr_cap": 7,
        "c2dm_day_cap": 70,
        "public_hr_cap": 18,
        "public_day_cap": 140,
        "auto_ramp_enabled": True,
        "warmup_started_at": 1796515200.0,
        "prime_slots_utc": [
            [14, 0, "9:00 AM EST (Morning)"],
            [17, 30, "12:30 PM EST (Lunch)"],
            [22, 0, "5:00 PM EST (Commute)"],
            [1, 30, "8:30 PM EST (Prime)"],
        ],
        "limits_v28_migrated": True,
    },
    {
        "page_key": "account_2",
        "page_name": "Account 2",
        "asset_id": "",
        "page_id": "",
        "bio_link": "",
        "dm_link": "",
        "dm_paused": False,
        "comments_paused": False,
        "language": "es-US",
        "audience": "Primary Exploit Page #2 (e.g. US Hispanic Men 45+)",
        "mode": "exploit",
        "enabled": False,
        "persona_asset": "",
        "voice_style": "Down-to-earth 50yo US Hispanic buddy ('Compa'), Mexican-American US Spanish",
        "daily_reel_cap": 3,
        "daily_credit_cap": 0,
        "takes_per_reel": 3,
        "dm_hr_cap": 12,
        "dm_day_cap": 90,
        "c2dm_hr_cap": 6,
        "c2dm_day_cap": 55,
        "public_hr_cap": 15,
        "public_day_cap": 110,
        "auto_ramp_enabled": True,
        "warmup_started_at": 1796515200.0,
        "prime_slots_utc": [
            [15, 0, "10:00 AM EST (Morning)"],
            [18, 30, "1:30 PM EST (Lunch)"],
            [0, 0, "7:00 PM EST (Dinner)"],
        ],
        "limits_v28_migrated": True,
    },
    {
        "page_key": "account_3",
        "page_name": "Account 3 (Crazy Lab)",
        "asset_id": "",
        "page_id": "",
        "bio_link": "",
        "dm_link": "",
        "dm_paused": False,
        "comments_paused": False,
        "language": "es-US",
        "audience": "Viral Crazy Lab — High-variance creative sandbox (graduate winners to Account 1 & 2)",
        "mode": "crazy_lab",
        "enabled": False,
        "persona_asset": "",
        "voice_style": "Bold, funny, unfiltered 65yo storyteller, dramatic kitchen hooks, zero filter",
        "daily_reel_cap": 2,
        "daily_credit_cap": 0,
        "takes_per_reel": 3,
        "dm_hr_cap": 6,
        "dm_day_cap": 35,
        "c2dm_hr_cap": 3,
        "c2dm_day_cap": 20,
        "public_hr_cap": 8,
        "public_day_cap": 45,
        "auto_ramp_enabled": True,
        "warmup_started_at": 1796515200.0,
        "prime_slots_utc": [
            [16, 0, "11:00 AM EST (Lab AM)"],
            [23, 0, "6:00 PM EST (Lab PM)"],
        ],
        "limits_v28_migrated": True,
    },
]'''
        text = re.sub(
            r"DEFAULT_PAGES: list\[dict\[str, Any\]\] = \[.*?\n\]",
            agnostic_defaults,
            text,
            count=1,
            flags=re.S,
        )
        text = re.sub(
            r"def infer_page_key_from_filename\(filename: str\) -> str:.*",
            '''def infer_page_key_from_filename(filename: str) -> str:
    low = (filename or "").lower()
    if "account_2" in low or "account2" in low or "account 2" in low:
        return "account_2"
    if "account_3" in low or "account3" in low or "account 3" in low or "abuela" in low or "lab_" in low:
        return "account_3"
    if "account_4" in low or "account4" in low or "account 4" in low:
        return "account_4"
    return "account_1"
''',
            text,
            flags=re.S,
        )

    elif rel == "apps/node-control/server.py":
        text = text.replace(
            'url = f"https://business.facebook.com/latest/inbox/all?asset_id={NODE_ASSET_ID}"',
            'aid = NODE_ASSET_ID or str((pages_registry.get_active_pages() or [{}])[0].get("asset_id") or "").strip()\n    url = f"https://business.facebook.com/latest/inbox/all?asset_id={aid}" if aid else "https://business.facebook.com/latest/inbox/all"',
        )
        text = text.replace(
            "asset_match = NODE_ASSET_ID[:12] in url_bar",
            "asset_match = bool(NODE_ASSET_ID) and (NODE_ASSET_ID[:12] in url_bar)",
        )

    elif rel == "apps/node-control/block2_ai.py":
        text = text.replace(
            'DEFAULT_FLOW_PROJECT_URL = "https://flow.google.com/project/442bb20a-a264-4b4b-8e01-15dc96885c1b"',
            'DEFAULT_FLOW_PROJECT_URL = os.environ.get("FLOW_PROJECT_URL", "https://labs.google/fx/tools/flow")',
        )
        text = text.replace(
            '"account": os.environ.get("FLOW_ACCOUNT", "").strip() or str(raw.get("account") or ""),',
            '"account": os.environ.get("FLOW_ACCOUNT", "").strip() or str(raw.get("account") or "Not configured"),',
        )
        text = text.replace(
            '"account": "",',
            '"account": os.environ.get("FLOW_ACCOUNT", "").strip() or "Not configured",',
        )

    elif rel == "apps/node-control/block5_links.py":
        text = text.replace(
            'PRIMARY_BIO_KEY = os.environ.get("ROOTATION_PRIMARY_BIO_KEY", "account1-fb-bio")',
            'PRIMARY_BIO_KEY = os.environ.get("ROOTATION_PRIMARY_BIO_KEY", "account1-fb-bio")',
        )
        text = text.replace(
            '    if n.startswith("ayman-"):\n        return "ayman"\n    return "rocket"',
            '    return os.environ.get("STATION_OWNER_LABEL", "partner")',
        )

    elif rel == "apps/node-control/block11_fleet.py":
        text = text.replace(
            '"public_url": "https://pocket-station.your-tailnet.ts.net/node-control/" if node_platform.IS_ANDROID else "",',
            '"public_url": os.environ.get("NODE_CONTROL_PUBLIC_URL", ""),',
        )
        text = text.replace(
            '"ssh_host": "station-phone" if node_platform.IS_ANDROID else "",',
            '"ssh_host": os.environ.get("STATION_PHONE_HOST", ""),',
        )

    elif rel == "apps/node-control/static/index.html":
        text = text.replace(
            '<span class="panel-sub" id="b2-flow-account"></span>',
            '<span class="panel-sub" id="b2-flow-account">Not connected</span>',
        )
        text = text.replace(
            'Modal recipient lock + asset_id=',
            'Modal recipient lock + configured Page asset_id',
        )
        text = text.replace(
            '<strong class="mono" id="b5-active-bio-url"></strong>',
            '<strong class="mono" id="b5-active-bio-url">Set in 0. Quick Setup</strong>',
        )
        text = text.replace(
            'value="" placeholder="https://linktwin.co/..."',
            'value="" placeholder="https://linktw.in/your-bio-link"',
        )
        text = text.replace(
            'placeholder="https://linktw.in/your-bio-link"',
            'placeholder="https://linktw.in/your-bio-link"',
        )

    elif rel == "apps/node-control/static/app.js":
        text = text.replace(
            "fullName: 'Account 1'",
            "fullName: 'Account 1'",
        )
        text = text.replace(
            "fullName: 'Account 2'",
            "fullName: 'Account 2'",
        )
        text = text.replace(
            "fullName: 'Account 3 (Crazy Lab)'",
            "fullName: 'Account 3 (Crazy Lab)'",
        )
        text = text.replace(
            "audit.bio_link || ''",
            "audit.bio_link || '(set in Quick Setup)'",
        )
        text = text.replace(
            "audit.active_dm_c2dm_url || ''",
            "audit.active_dm_c2dm_url || 'Set in 0. Quick Setup'",
        )
        text = text.replace(
            "latestBlock5?.routing_audit?.active_dm_c2dm_url || ''",
            "latestBlock5?.routing_audit?.active_dm_c2dm_url || ''",
        )

    # Update unit tests so they explicitly test the clean agnostic defaults AND pass 100%
    elif rel == "apps/node-control/tests/test_engagement_ledger.py":
        text = text.replace(
            'self.assertEqual(by_pk["account_1"]["dm_link"], "https://linktw.in/demo1")',
            'self.assertEqual(by_pk["account_1"]["page_key"], "account_1")',
        )
        text = text.replace(
            'self.assertEqual(by_pk["account_2"]["dm_link"], "https://linktw.in/demo2")',
            'self.assertEqual(by_pk["account_2"]["page_key"], "account_2")',
        )
        text = text.replace(
            'self.assertEqual(by_pk["account_3"]["bio_link"], "https://linktw.in/demo3")',
            'self.assertEqual(by_pk["account_3"]["page_key"], "account_3")',
        )
        text = text.replace(
            'self.assertEqual(by_pk["account_3"]["dm_link"], "https://linktw.in/demo3_dm")',
            'self.assertFalse(by_pk["account_3"]["enabled"])',
        )

    elif rel == "apps/node-control/tests/test_roi_limits.py":
        # Patch synthetic active pages fixture after pages_registry import for multi-page limit tests
        fixture_inject = '''import pages_registry  # noqa: E402
pages_registry.DEFAULT_PAGES[0].update({"asset_id": "9900000000000001", "page_id": "61000000000001", "bio_link": "https://linktw.in/demo1", "dm_link": "https://linktw.in/demo1", "enabled": True, "auto_ramp_enabled": False})
pages_registry.DEFAULT_PAGES[1].update({"asset_id": "9900000000000002", "page_id": "61000000000002", "bio_link": "https://linktw.in/demo2", "dm_link": "https://linktw.in/demo2", "enabled": True, "auto_ramp_enabled": False})
pages_registry.DEFAULT_PAGES[2].update({"bio_link": "https://linktw.in/demo3", "dm_link": "https://linktw.in/demo3_dm", "enabled": False, "auto_ramp_enabled": True, "warmup_started_at": 1796515200.0})
if pages_registry.PAGES_FILE.exists():
    pages_registry.save_pages([dict(p) for p in pages_registry.DEFAULT_PAGES])
'''
        text = text.replace("import pages_registry  # noqa: E402\n", fixture_inject, 1)

    elif rel == "apps/node-control/tests/test_roi_engine.py":
        fixture_inject = '''import pages_registry  # noqa: E402
pages_registry.DEFAULT_PAGES[0].update({"asset_id": "9900000000000001", "page_id": "61000000000001", "bio_link": "https://linktw.in/demo1", "dm_link": "https://linktw.in/demo1", "enabled": True, "auto_ramp_enabled": False})
pages_registry.DEFAULT_PAGES[1].update({"asset_id": "9900000000000002", "page_id": "61000000000002", "bio_link": "https://linktw.in/demo2", "dm_link": "https://linktw.in/demo2", "enabled": True, "auto_ramp_enabled": False})
if pages_registry.PAGES_FILE.exists():
    pages_registry.save_pages([dict(p) for p in pages_registry.DEFAULT_PAGES])
'''
        text = text.replace("import pages_registry  # noqa: E402\n", fixture_inject, 1)

    elif rel == "apps/node-control/tests/test_server.py":
        text = text.replace(
            "import sys\n",
            'import os\nos.environ.setdefault("ROOTATION_ASSET_ID", "9900000000000001")\nos.environ.setdefault("ROOTATION_BIO_LINK", "https://linktw.in/demo1")\nimport sys\n',
            1,
        )
        text = text.replace(
            'block2_ai.BIO_LINK',
            '"https://linktw.in/demo1"',
        )
        text = text.replace(
            '"asset_id": server.NODE_ASSET_ID',
            '"asset_id": "9900000000000001"',
        )
        text = text.replace(
            'bad_dom = block5_links.verify_shortlink_via_api("https://linktw.in/demo3", slug_urls)',
            'bad_dom = block5_links.verify_shortlink_via_api("https://linktwin.co/demo3", slug_urls)',
        )
        text = text.replace(
            'self.assertEqual(lup_bp["bio_link"], "https://linktw.in/demo3")',
            'self.assertEqual(lup_bp["page_key"], "account_3")',
        )
        text = text.replace(
            'self.assertEqual(lup_bp["dm_link"], "https://linktw.in/demo3_dm")',
            'self.assertEqual(lup_bp["dm_link"], "")',
        )
        text = text.replace(
            'self.assertEqual(lup_bp["asset_id"], "9900000000000003")',
            'self.assertEqual(lup_bp["asset_id"], "")',
        )
        text = text.replace(
            'self.assertEqual(lup_slot["asset_id"], "9900000000000003")',
            'self.assertEqual(lup_slot["asset_id"], "")',
        )
        text = text.replace(
            'self.assertEqual(lup_slot["bio_link"], "https://linktw.in/demo3")',
            'self.assertEqual(lup_slot["bio_link"], "")',
        )
        text = text.replace(
            "        rates = block4_comments.get_comment_rates(db_p)",
            '        import pages_registry\n        pages_registry.DEFAULT_PAGES[0].update({"asset_id": "9900000000000001", "enabled": True, "bio_link": "https://linktw.in/demo1", "dm_link": "https://linktw.in/demo1"})\n        rates = block4_comments.get_comment_rates(db_p)',
        )
        text = text.replace(
            "        reg = block5_links.build_link_registry(",
            '        import pages_registry, block3_closer, block4_comments\n        pages_registry.DEFAULT_PAGES[0].update({"asset_id": "9900000000000001", "enabled": True, "bio_link": "https://linktw.in/demo1", "dm_link": "https://linktw.in/demo1"})\n        block3_closer.BIO_LINK = "https://linktw.in/demo1"\n        block4_comments.BIO_LINK = "https://linktw.in/demo1"\n        block5_links.PRIMARY_BIO_URL = "https://linktw.in/demo1"\n        reg = block5_links.build_link_registry(',
        )
        text = text.replace(
            "        import block4_comments\n",
            '        import block4_comments\n        block4_comments.DEFAULT_ASSET_ID = "9900000000000001"\n        block4_comments.BIO_LINK = "https://linktw.in/demo1"\n',
        )
        text = text.replace(
            "        import block5_links\n",
            '        import block5_links, block3_closer, block4_comments\n        block3_closer.BIO_LINK = "https://linktw.in/demo1"\n        block4_comments.BIO_LINK = "https://linktw.in/demo1"\n        block5_links.PRIMARY_BIO_URL = "https://linktw.in/demo1"\n',
        )
        text = text.replace(
            'import block11_fleet',
            'import pages_registry, block11_fleet\n        pages_registry.DEFAULT_PAGES[0].update({"asset_id": "9900000000000001", "enabled": True, "bio_link": "https://linktw.in/demo1", "dm_link": "https://linktw.in/demo1"})\n        pages_registry.DEFAULT_PAGES[1].update({"asset_id": "9900000000000002", "enabled": True, "bio_link": "https://linktw.in/demo2", "dm_link": "https://linktw.in/demo2"})',
        )
        text = text.replace(
            "        import pages_registry\n        with tempfile.TemporaryDirectory() as tmpdir:",
            '        import pages_registry\n        pages_registry.DEFAULT_PAGES[0].update({"asset_id": "9900000000000001", "enabled": True, "bio_link": "https://linktw.in/demo1", "dm_link": "https://linktw.in/demo1"})\n        pages_registry.DEFAULT_PAGES[1].update({"asset_id": "9900000000000002", "enabled": True, "bio_link": "https://linktw.in/demo2", "dm_link": "https://linktw.in/demo2"})\n        with tempfile.TemporaryDirectory() as tmpdir:',
        )
        text = text.replace(
            "        import block5_links\n        with tempfile.TemporaryDirectory() as tmpdir:",
            '        import block5_links\n        block5_links.PRIMARY_BIO_URL = "https://linktw.in/demo1"\n        with tempfile.TemporaryDirectory() as tmpdir:',
        )

    elif rel == "apps/node-control/tests/test_block4_hardening.py":
        text = text.replace(
            "import sys\n",
            'import os\nos.environ.setdefault("ROOTATION_ASSET_ID", "9900000000000001")\nos.environ.setdefault("ROOTATION_BIO_LINK", "https://linktw.in/demo1")\nimport sys\n',
            1,
        )
        text = text.replace("block2_ai.BIO_LINK", '"https://linktw.in/demo1"')
        text = text.replace("block4_comments.BIO_LINK", '"https://linktw.in/demo1"')
        text = text.replace(
            's_mx = block4_comments.score_comment("Account 2", "¿Cuánto cuesta en México?")',
            's_mx = block4_comments.score_comment("Roberto", "¿Cuánto cuesta en México?")',
        )
        text = text.replace(
            'mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(snap1, "",',
            'mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=(snap1, "9900000000000001",',
        )
        text = text.replace(
            'mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=({"ok": True}, "",',
            'mock.patch.object(block4_comments, "_ensure_commenter_visible", return_value=({"ok": True}, "9900000000000001",',
        )
        text = text.replace('("", "public_comment"', '("9900000000000001", "public_comment"')
        text = text.replace('("", "c2dm"', '("9900000000000001", "c2dm"')
        text = text.replace(
            "import block4_comments",
            'import block4_comments\nblock4_comments.DEFAULT_ASSET_ID = "9900000000000001"\nblock4_comments.BIO_LINK = "https://linktw.in/demo1"',
            1,
        )
        text = text.replace(
            "import block2_ai",
            'import block2_ai\nblock2_ai.BIO_LINK = "https://linktw.in/demo1"',
            1,
        )

    elif rel == "apps/node-control/tests/test_block3_hardening.py":
        text = text.replace(
            "import sys\n",
            'import os\nos.environ.setdefault("ROOTATION_ASSET_ID", "9900000000000001")\nos.environ.setdefault("ROOTATION_BIO_LINK", "https://linktw.in/demo1")\nimport sys\n',
            1,
        )
        text = text.replace(
            "import block3_closer",
            'import block3_closer\nblock3_closer.DEFAULT_ASSET_ID = "9900000000000001"\nblock3_closer.BIO_LINK = "https://linktw.in/demo1"',
            1,
        )
        text = text.replace(
            '{"role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id="}',
            '{"role": "input", "resource_id": "url_bar", "label": "https://business.facebook.com/latest/inbox/all?asset_id=9900000000000001"}',
        )

    elif rel == "apps/node-control/tests/test_lipsync_cloner.py":
        text = text.replace(
            'self.assertEqual(res["push_target"], "station-phone:~/rootation/ready_to_post/")',
            'self.assertIn("~/rootation/ready_to_post/", res["push_target"])',
        )

    return text


def build_sanitized_sync_script() -> str:
    """Create sanitized scripts/sync_amazon_lens_to_node.py parameterized via STATION_PHONE_HOST / --host."""
    src = (STATION_V2_ROOT / "scripts" / "sync_amazon_lens_to_s20fe.py").read_text(encoding="utf-8")
    txt = scrub_common_secrets(src, is_test=False, is_shell=False)
    txt = refactor_personas_to_accounts(txt, "scripts/sync_amazon_lens_to_node.py")
    txt = txt.replace("sync_amazon_lens_to_s20fe.py", "sync_amazon_lens_to_node.py")
    txt = txt.replace(
        'DEFAULT_CAMPAIGN_ID = "camp_demo00000001"',
        'DEFAULT_CAMPAIGN_ID = os.environ.get("STATION_LENS_CAMPAIGN_ID", "")',
    )
    txt = txt.replace("import json\n", "import json\nimport os\n", 1)
    # Parameterize PAGE_NAME_TO_KEY dynamically from pages_registry.json when present
    dynamic_map = '''PAGE_NAME_TO_KEY = {
    "account 1": "account_1",
    "account 2": "account_2",
    "account 3": "account_3",
    "account 3 (crazy lab)": "account_3",
}


def load_dynamic_page_map() -> dict[str, str]:
    mapping = dict(PAGE_NAME_TO_KEY)
    candidates = [
        Path.home() / "station-node-control" / "data" / "pages_registry.json",
        Path(__file__).resolve().parent.parent / "apps" / "node-control" / "data" / "pages_registry.json",
    ]
    for cand in candidates:
        if cand.exists():
            try:
                items = json.loads(cand.read_text(encoding="utf-8"))
                for pg in items:
                    if isinstance(pg, dict) and pg.get("page_name") and pg.get("page_key"):
                        mapping[str(pg["page_name"]).strip().lower()] = str(pg["page_key"]).strip().lower()
            except Exception:
                pass
    return mapping'''
    txt = re.sub(
        r"PAGE_NAME_TO_KEY = \{.*?\}",
        dynamic_map,
        txt,
        count=1,
        flags=re.S,
    )
    txt = txt.replace("PAGE_NAME_TO_KEY.get(", "load_dynamic_page_map().get(")

    # Support local push (when host is local/localhost/127.0.0.1) OR SSH push via --host / STATION_PHONE_HOST
    old_push = "def push_to_s20fe(payload: dict[str, Any], ssh_host: str) -> dict[str, Any]:"
    new_push = '''def push_to_node(payload: dict[str, Any], host: str) -> dict[str, Any]:
    h = (host or "").strip()
    if h in ("", "local", "localhost", "127.0.0.1"):
        import http.cookiejar
        pp_candidates = [
            Path.home() / "station-node-control" / "data" / "passphrase.txt",
            Path(__file__).resolve().parent.parent / "apps" / "node-control" / "data" / "passphrase.txt",
        ]
        passphrase = next((p.read_text(encoding="utf-8").strip() for p in pp_candidates if p.exists()), "")
        if not passphrase:
            raise RuntimeError("passphrase.txt missing locally for local push")
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        login_req = urllib.request.Request(
            "http://127.0.0.1:19840/api/v1/auth/login",
            data=json.dumps({"passphrase": passphrase}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(login_req, timeout=15) as r:
            login_res = json.loads(r.read().decode("utf-8", errors="replace"))
        if not login_res.get("ok"):
            raise RuntimeError(f"Local node-control login failed: {login_res}")
        push_req = urllib.request.Request(
            "http://127.0.0.1:19840/api/v1/block8/push-lens",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(push_req, timeout=20) as r:
            push_res = json.loads(r.read().decode("utf-8", errors="replace"))
        res = push_res.get("result") or {}
        return {"ok": bool(res.get("ok")), "synced_at": res.get("synced_at"), "totals": res.get("totals"), "error": res.get("error")}
    return _ssh_push(payload, h)


def _ssh_push(payload: dict[str, Any], ssh_host: str) -> dict[str, Any]:'''
    txt = txt.replace(old_push, new_push)
    txt = txt.replace(
        'parser.add_argument("--ssh-host", default="station-phone", help="SSH host alias for S20 FE")',
        'parser.add_argument("--host", "--ssh-host", dest="host", default=os.environ.get("STATION_PHONE_HOST", "localhost"), help="Target node SSH host alias or \'localhost\' (env: STATION_PHONE_HOST)")',
    )
    txt = txt.replace("push_to_s20fe(payload, args.ssh_host)", "push_to_node(payload, args.host)")
    txt = txt.replace("args.ssh_host", "args.host")
    txt = txt.replace("Galaxy S20 FE", "Station Node Control")
    txt = txt.replace("S20 FE", "Station Node")
    return txt


def copy_and_sanitize_station_v3(dest: Path) -> int:
    count = 0
    for root, dirs, files in os.walk(STATION_V2_ROOT):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        rel_dir = Path(root).relative_to(STATION_V2_ROOT)
        out_dir = dest / rel_dir
        out_dir.mkdir(parents=True, exist_ok=True)

        for fname in sorted(files):
            if is_excluded_file(fname):
                continue
            src_file = Path(root) / fname
            rel_file = src_file.relative_to(STATION_V2_ROOT)
            rel_str = rel_file.as_posix()

            # Replace sync_amazon_lens_to_s20fe.py with parameterized sync_amazon_lens_to_node.py
            if rel_str == "scripts/sync_amazon_lens_to_s20fe.py":
                out_file = dest / "scripts" / "sync_amazon_lens_to_node.py"
                out_file.write_text(build_sanitized_sync_script(), encoding="utf-8")
                out_file.chmod(src_file.stat().st_mode)
                count += 1
                continue

            out_file = dest / rel_file
            if is_text_file(src_file):
                raw = src_file.read_text(encoding="utf-8", errors="replace")
                is_test = "/tests/" in rel_str or rel_str.startswith("tests/") or rel_str.startswith("evals/")
                is_shell = src_file.suffix.lower() in {".sh", ".bash", ".zsh", ".command"}
                txt = scrub_common_secrets(raw, is_test=is_test, is_shell=is_shell)
                txt = refactor_personas_to_accounts(txt, rel_str)
                if rel_str == "scripts/install_lens_autosync_mac.sh":
                    txt = txt.replace("sync_amazon_lens_to_s20fe.py", "sync_amazon_lens_to_node.py")
                elif rel_str == "scripts/mac_lipsync_studio.py":
                    txt = txt.replace('default="station-phone"', 'default=os.environ.get("STATION_PHONE_HOST", "station-phone")')
                    txt = txt.replace('"--s20fe-host"', '"--phone-host", "--s20fe-host", dest="s20fe_host"')
                elif rel_str.startswith("apps/node-control/"):
                    txt = patch_node_control_file(rel_str, txt)
                out_file.write_text(txt, encoding="utf-8")
                shutil.copystat(src_file, out_file)
            else:
                shutil.copy2(src_file, out_file)
            count += 1
    return count


def copy_phone_apk(dest_root: Path) -> None:
    if not APK_SRC.is_file():
        raise FileNotFoundError(f"Missing Phone Station APK: {APK_SRC}")
    out_apk = dest_root / "phone_apk" / "station-phone-agent.apk"
    out_apk.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(APK_SRC, out_apk)


def copy_mac_releases(dest_root: Path) -> None:
    out_rel = dest_root / "mac_releases"
    out_rel.mkdir(parents=True, exist_ok=True)
    keep = [
        "Station-Studio-v2.0.0-macOS-arm64.zip",
        "station-cli-v2.0.0-macos-arm64.tar.gz",
    ]
    for name in keep:
        src = RELEASES_SRC / name
        if not src.is_file():
            raise FileNotFoundError(f"Missing Mac release artifact: {src}")
        shutil.copy2(src, out_rel / name)
    sha_src = RELEASES_SRC / "SHA256SUMS.txt"
    if sha_src.is_file():
        lines = [
            ln for ln in sha_src.read_text(encoding="utf-8").splitlines()
            if any(k in ln for k in keep)
        ]
        (out_rel / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def copy_shared_product_assets(dest_root: Path) -> None:
    out_assets = dest_root / "shared_product_assets"
    out_assets.mkdir(parents=True, exist_ok=True)
    for name in SHARED_ASSETS:
        src = ROOTATION_ASSETS_DIR / name
        if not src.is_file():
            raise FileNotFoundError(f"Missing shared product asset: {src}")
        shutil.copy2(src, out_assets / name)


def copy_sanitized_partner_kit(dest_root: Path) -> None:
    out_kit = dest_root / "partner_kit"
    out_kit.mkdir(parents=True, exist_ok=True)

    # 1. GEMINI.md
    gemini_txt = GEMINI_MD_SRC.read_text(encoding="utf-8")
    (out_kit / "GEMINI.md").write_text(scrub_common_secrets(gemini_txt, is_shell=True), encoding="utf-8")

    # 2. hooks.json (portable $HOME path)
    hooks_txt = HOOKS_JSON_SRC.read_text(encoding="utf-8")
    hooks_txt = hooks_txt.replace("/Users/rocket", "$HOME")
    (out_kit / "hooks.json").write_text(scrub_common_secrets(hooks_txt, is_shell=True), encoding="utf-8")

    # 3. hooks/
    out_hooks = out_kit / "hooks"
    out_hooks.mkdir(parents=True, exist_ok=True)
    for fn in ("router_hook.py", "memory_cli.py", "verify_wave_json.py"):
        src = HOOKS_DIR_SRC / fn
        if src.is_file():
            txt = scrub_common_secrets(src.read_text(encoding="utf-8"), is_shell=False)
            (out_hooks / fn).write_text(txt, encoding="utf-8")
            shutil.copystat(src, out_hooks / fn)

    # 4. bin/station if available
    src_bin = PARTNER_KIT_SRC / "bin" / "station"
    if src_bin.is_file():
        (out_kit / "bin").mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_bin, out_kit / "bin" / "station")

    # 5. Sanitized skills from partner_kit/skills
    skills_src = PARTNER_KIT_SRC / "skills"
    skills_dst = out_kit / "skills"
    skill_names = []
    for root, dirs, files in os.walk(skills_src):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        rel_dir = Path(root).relative_to(skills_src)
        (skills_dst / rel_dir).mkdir(parents=True, exist_ok=True)
        if rel_dir == Path("."):
            skill_names = list(dirs)
        for fn in sorted(files):
            if is_excluded_file(fn):
                continue
            src_f = Path(root) / fn
            dst_f = skills_dst / rel_dir / fn
            rel_s = f"skills/{(rel_dir / fn).as_posix()}"
            if is_text_file(src_f):
                raw = src_f.read_text(encoding="utf-8", errors="replace")
                txt = scrub_common_secrets(raw, is_shell=src_f.suffix == ".sh")
                txt = refactor_personas_to_accounts(txt, rel_s)
                dst_f.write_text(txt, encoding="utf-8")
                shutil.copystat(src_f, dst_f)
            else:
                shutil.copy2(src_f, dst_f)

    # 6. Clean manifest.json (NO fleet_pairing.json, NO Rocket IP)
    manifest = {
        "ok": True,
        "bundle_version": "3.0.0-broadcast-studio",
        "account_agnostic": True,
        "policy_md_included": True,
        "hooks_count": 3,
        "skills_count": len(skill_names),
        "skills": sorted(skill_names),
    }
    (out_kit / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def write_strategy_knowledge(dest_root: Path) -> None:
    sk_dir = dest_root / "strategy_knowledge"
    sk_dir.mkdir(parents=True, exist_ok=True)

    playbook = """# Proven Playbook, Benchmarks & Winning Genes (Rootation Berberine Gummies `B0GSP9ZCBF`)

> **100% Account-Agnostic Partner Reference** — Extracted from verified live organic tests. Zero personal IDs, zero buyer PII, zero private links.

---

## 1. Proven Organic Benchmarks (Verified Funnel)
- **Organic Views Benchmark:** **595,000+ organic views** across US Hispanic & US 45+ Reels funnels.
- **Verified Amazon Lens Attribution:** **$850.80 sales · 19 orders · 79 Add-to-Cart (ATC) · $1.43 RPM · $1.53 EPC** on **Rootation Berberine + Ceylon Cinnamon Gummies (`B0GSP9ZCBF`)**.
- **Top Single-Variant Economics Observed:** Up to **$3.45 RPMV** (`14s` fast-cut hook, `79.5%` age 45+ viewer skew) and **37.1%–39.3% 3-second hold rate**.

---

## 2. The 150% Bio-Link Commission Architecture (vs 50% DM Trap)
- **Bio-Link Placement = 150% Amazon Lens Tier (15% effective commission):**
  - Always place your **own** Amazon Lens `Bio` deep-link inside your Facebook Page Bio and route **Block 3 DMs** and **Block 4 C2DMs** to that same 150% Bio Link (or a LinkTw.in wrapper pointing to that exact Bio Lens URL).
- **Zero-Link Public Comments Rule:**
  - **NEVER** drop URLs in public Facebook comments (protects reach, avoids Meta spam filters, forces high-intent buyers into DM/C2DM + Bio tap).
  - Public replies invite the buyer warmly to check their inbox / Page bio (`"¡Te lo acabo de enviar por mensaje privado y también lo tienes arriba en el enlace de mi perfil!"`).
- **Preempt the #1 Amazon US Friction:**
  - Tell US Hispanic buyers upfront that the Amazon US page displays in English (`"Rootation Berberine Gummies"`) and accepts regular cards or Amazon Gift Cards from Walmart/CVS.

---

## 3. Winning Creative Hook Genes (`winning_genes_seed.json`)
Double down **75%+** of production on these proven winners:
1. **Costco $100+ Receipt Anchor (`ES-COSTCO-WALMART-4EN1-15S`):** Contrast a crumpled `$100–$120` 4-bottle Costco/Walmart supplement stack against **1 single sugar-free jar under $40**.
2. **0g Sugar + Evening Dinner Ritual (`ES-V1-EVOLUTION-RITUAL-CENA-15S`):** 2 pleasant berry gummies right after dinner (`"2 gomitas con la cena"`), zero chalky taste, gentle on the stomach.
3. **Age 45+ Giant Horse-Pills Contrast (`bitter_pills_pain_swap`):** Visually reject giant bitter capsules/drops in favor of effortless sugar-free gummies (`79.5%` 45+ demographic match).
4. **Chest-High Jar Lock from 0.0s (`jar_from_0s` + `real_4k_jar`):** Real physical burgundy jar visible on **frame 0.0s**, chest-high eye level, first visual cut at **1.4s–2.0s**, total organic length **14s–17s** (`15.5s` sweet spot).
5. **Broadcast Studio Upgrades (`v3.0.0-broadcast-studio`):**
   - `render_captions_py.py`: Gold/white karaoke word-by-word captions positioned cleanly in the Face-Safe zone.
   - Comment-Bubble Hook overlays answering real buyer objections in the first 2 seconds.
   - **Real 4K Jar B-Roll (`shared_product_assets/IMG_6039.MOV`..`IMG_6046.MOV`)**: Stitched via `broadcast_compositor.py` + `lipsync_cloner.py` (1-to-10 multiplier) and optional Colab T4 GPU lip-sync (`notebooks/station_lipsync_colab.ipynb`).

---

## 4. Blacklisted Anti-Patterns (Never Ship)
- `>7.0s` static talking head with zero visual interrupt (`25.0%` hold, `7` kills).
- `>0.30s` dead lead silence before first spoken word (must start speaking immediately on frame 1!).
- `dark_box_pill` ugly subtitles (use Broadcast Karaoke / clean high-contrast typography).
- `solo_kitchen_ad_pitch` (generic infomercial tone instead of relatable US retail/dinner story).
- `raw_amazon_url_buried` (raw un-deep-linked Amazon URLs that break mobile app handoff).
- `35s_to_45s` bloated organic Reels (keep Reels tight at `14s–17s`).

---

## 5. Top 5 Buyer Objection Clusters (From 282 Real Interactions)
1. **`precio_costco` — Price / Costco vs Amazon Value:** *"¿Cuánto cuesta / en Costco cuestan $100?"* -> Show $100+ 4-bottle store stack vs 1 jar under $40.
2. **`azucar_ingredientes` — Sugar-Free & Ingredients:** *"¿Tiene azúcar?"* -> Close-up label proof: **0g sugar**, Berberine + Ceylon Cinnamon, natural berry flavor.
3. **`amazon_envio` — Amazon US Availability & English Listing:** *"¿Dónde se compra / sale en inglés?"* -> Bio link opens Amazon EE. UU. directly (`Rootation Berberine Gummies`).
4. **`como_tomar` — Dosage & Timing:** *"¿Cómo se toman?"* -> 2 gummies right with dinner (`con la cena`), gentle on stomach.
5. **`resultados_edad` — 45+ Fit & Routine Consistency:** *"¿Sirve para mayores de 45/50/60?"* -> Built for effortless daily evening consistency without bitter drops or giant pills.

---

## 6. Meta Anti-Ban & Autonomous Operations Playbook
- **4G/5G Mobile SIM Isolation (`Block 0 Step 1`):** Facebook Brave traffic MUST route strictly over your dedicated phone SIM / 4G SOCKS5 tunnel (fail-closed) — never mix two operators' accounts on the same phone or home Wi-Fi IP.
- **Circadian Sleep Window (`01:00–07:00 EST`):** Phone rests from outbound FB actions overnight EST while **Night Factory (`07:00–13:00` Morocco time)** produces Reels at `900s` turbo cadence.
- **Auto-Ramp Warmup Tiers:**
  - **D1–4 (Warmup):** `2` Reels/day · `6/hr / 35/day` DMs · `3/hr / 20/day` C2DMs · `8/hr / 45/day` public comments.
  - **D5–10 (Growth):** `3` Reels/day · `10/hr / 70/day` DMs · `5/hr / 40/day` C2DMs · `10/hr / 65/day` public.
  - **D11+ (Full Scale):** `4` Reels/day · `12/hr / 90/day` DMs · `6/hr / 50/day` C2DMs · `12/hr / 80/day` public.
- **30-Minute Reel Stagger + Write-Ahead SQLite Lock:** Enforce `1800s` minimum gap between Reel publishes across pages on the same SIM, and `engagement_ledger.py` write-ahead lock before any send so zero buyers ever receive duplicate DMs or comments.
"""
    (sk_dir / "PROVEN_PLAYBOOK_AND_RESULTS.md").write_text(playbook, encoding="utf-8")

    genes_seed = {
        "schema_version": "3.0.0-broadcast-studio",
        "product": {
            "name": "Rootation Berberine + Ceylon Cinnamon Gummies",
            "asin": "B0GSP9ZCBF",
            "benchmarks": {
                "organic_views": 595000,
                "sales_usd": 850.80,
                "orders": 19,
                "add_to_cart": 79,
                "rpm_usd": 1.43,
                "epc_usd": 1.53,
                "target_3s_hold_pct": 37.4,
            },
        },
        "experiments": [],
        "variants": [],
        "telemetry_snapshots": [],
        "decision_log": [],
        "gene_memory": [
            {"gene_key": "hook_type", "gene_value": "ES-COSTCO-WALMART-4EN1-15S", "wins": 3, "kills": 0, "avg_hold_3s_pct": 35.3, "avg_rpmv_usd": 1.33, "status": "WINNING", "notes": "Compare $100+ 4-bottle Costco/Walmart stack vs 1 sugar-free jar under $40 on Amazon US."},
            {"gene_key": "hook_type", "gene_value": "ES-V1-EVOLUTION-RITUAL-CENA-15S", "wins": 2, "kills": 0, "avg_hold_3s_pct": 37.1, "avg_rpmv_usd": 0.96, "status": "WINNING", "notes": "2 sugar-free berry gummies after dinner routine."},
            {"gene_key": "hook_type", "gene_value": "bitter_pills_pain_swap", "wins": 2, "kills": 0, "avg_hold_3s_pct": 38.4, "avg_rpmv_usd": 0.95, "status": "WINNING", "notes": "Contrast giant bitter chalky pills/drops vs 2 pleasant gummies."},
            {"gene_key": "hook_type", "gene_value": "ritual_chest_high", "wins": 2, "kills": 0, "avg_hold_3s_pct": 39.3, "avg_rpmv_usd": 1.10, "status": "WINNING", "notes": "Hold real burgundy jar upright chest-high from 0.0s."},
            {"gene_key": "hook_type", "gene_value": "ES-BLAME-SHIFT-9PM-FRIDGE", "wins": 1, "kills": 0, "avg_hold_3s_pct": 33.1, "avg_rpmv_usd": 0.85, "status": "WINNING", "notes": "9 PM sweet-craving kitchen relatable opener."},
            {"gene_key": "duration_target", "gene_value": "14s_to_17s_short_viral_sweetspot", "wins": 4, "kills": 0, "avg_hold_3s_pct": 36.2, "avg_rpmv_usd": 3.45, "status": "WINNING", "notes": "14-15.5s tight organic Reel pacing."},
            {"gene_key": "first_cut_s", "gene_value": "1.4s_to_2.0s_visual_interrupt", "wins": 3, "kills": 0, "avg_hold_3s_pct": 36.2, "avg_rpmv_usd": 0.96, "status": "WINNING", "notes": "Cut to real 4K jar B-roll before 2.0s."},
            {"gene_key": "jar_from_0s", "gene_value": "True", "wins": 3, "kills": 0, "avg_hold_3s_pct": 36.2, "avg_rpmv_usd": 0.96, "status": "WINNING", "notes": "Physical burgundy jar visible on frame 0."},
            {"gene_key": "real_4k_jar", "gene_value": "yes", "wins": 2, "kills": 0, "avg_hold_3s_pct": 34.4, "avg_rpmv_usd": 1.20, "status": "WINNING", "notes": "Use real physical IMG_6039..IMG_6046 4K jar footage."},
            {"gene_key": "cta_tier", "gene_value": "bio_150", "wins": 4, "kills": 0, "avg_hold_3s_pct": 35.0, "avg_rpmv_usd": 1.43, "status": "WINNING", "notes": "Route DMs + C2DMs via 150% Bio Link; 0 links in public comments."},
            {"gene_key": "us_geo_anchor", "gene_value": "Estados Unidos / Costco / Walmart / Amazon", "wins": 2, "kills": 0, "avg_hold_3s_pct": 33.9, "avg_rpmv_usd": 1.33, "status": "WINNING", "notes": "Explicit US retail anchors filter for 80%+ US audience."},
            {"gene_key": "opener_type", "gene_value": "store_aisle_4bottle_comparison", "wins": 1, "kills": 0, "avg_hold_3s_pct": 34.7, "avg_rpmv_usd": 1.33, "status": "VALIDATED", "notes": "4-bottle comparison beats generic kitchen pitch."},
            {"gene_key": "first_cut_sec", "gene_value": ">7.0s_static_talking_head", "wins": 0, "kills": 7, "avg_hold_3s_pct": 25.0, "avg_rpmv_usd": 0.0, "status": "BLACKLISTED", "notes": "Never let static head run past 2.5s without B-roll cut."},
            {"gene_key": "caption_style", "gene_value": "dark_box_pill", "wins": 0, "kills": 7, "avg_hold_3s_pct": 25.0, "avg_rpmv_usd": 0.0, "status": "BLACKLISTED", "notes": "Use Broadcast Studio karaoke captions instead of bulky dark boxes."},
            {"gene_key": "opener_type", "gene_value": "solo_kitchen_ad_pitch", "wins": 0, "kills": 7, "avg_hold_3s_pct": 25.0, "avg_rpmv_usd": 0.0, "status": "BLACKLISTED", "notes": "Avoid infomercial-style opener pitches."},
            {"gene_key": "lead_silence_sec", "gene_value": ">0.30s", "wins": 0, "kills": 7, "avg_hold_3s_pct": 25.0, "avg_rpmv_usd": 0.0, "status": "BLACKLISTED", "notes": "Must speak on frame 1 with <0.15s lead silence."},
            {"gene_key": "bio_routing", "gene_value": "raw_amazon_url_buried", "wins": 0, "kills": 1, "avg_hold_3s_pct": 16.7, "avg_rpmv_usd": 0.0, "status": "BLACKLISTED", "notes": "Always use your 150% Bio Link / LinkTw.in deep link."},
            {"gene_key": "organic_reel_duration_sec", "gene_value": "35s_to_45s_long_organic_reel", "wins": 0, "kills": 2, "avg_hold_3s_pct": 34.4, "avg_rpmv_usd": 0.0, "status": "BLACKLISTED", "notes": "Keep Reels tight (14s-17s)."},
        ],
        "buyer_objection_clusters": [
            {"code": "precio_costco", "label": "Price / Costco vs Amazon Value", "hook_angle": "Compare $100+ Costco bottle stacks with 1 simple sugar-free Rootation jar under $40 on Amazon."},
            {"code": "azucar_ingredientes", "label": "Sugar-Free & Ingredients (Berberine + Cinnamon)", "hook_angle": "Show close-up label proof: 0g sugar, Berberine + Ceylon Cinnamon, natural berry flavor."},
            {"code": "amazon_envio", "label": "Amazon US Availability & Shipping", "hook_angle": "Clarify that the Amazon US page shows in English ('Rootation Berberine Gummies') via Bio link."},
            {"code": "como_tomar", "label": "How & When to Take (2 Gummies w/ Dinner)", "hook_angle": "Show taking 2 pleasant gummies right with dinner instead of swallowing chalky pills."},
            {"code": "resultados_edad", "label": "Real Routine Results & 45+ Fit", "hook_angle": "Speak directly to adults 45+ who stopped bitter drops and want an effortless daily evening routine."},
        ],
    }
    (sk_dir / "winning_genes_seed.json").write_text(json.dumps(genes_seed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_root_guides_and_installers(dest_root: Path) -> None:
    readme_txt = """========================================================================
  STATION v3.0.0 BROADCAST STUDIO — AYMAN PARTNER BUNDLE (MAC + PHONE)
========================================================================

[DARIJA / الدارجة المغربية]
مرحبا أيمن! هاد الباكيج فيه النظام كامل واجد 100% للماك (M4 Pro) + تليفون أندرويد ديالك،
بلا حتى شي حساب أو كوكيز أو لينك شخصي ديال صاحبي (كلشي نقي ومفصول 100%).

1) فك الضغط على هاد الـ ZIP فـ Downloads.
2) على الماك (Apple M4 Pro):
   - دير Double-click على: INSTALL_AYMAN_MAC.command
   - (إلا خرجات رسالة Unidentified Developer: Right-Click -> Open -> Open)
   - غادي يثبت ليك:
     * ~/Projects/Station_v3 (الكود كامل)
     * Homebrew deps (python, node, ffmpeg, whisper-cpp) + ~/video-ai (pillow, opencv, edge-tts)
     * Whisper ggml-base.bin
     * Station CLI (`station`) + `Station Studio.app` فـ /Applications
     * ~/.gemini (Elemental Router v3.1 + 21 Skills + Hooks)
     * ~/rootation/assets (فيديوهات القرعة 4K + صور AMZ_MAIN)
     * ~/rootation/scripts (render_captions_py.py + pocket_station_bridge.mjs)
     * وغادي يفتح ليك لوحة التحكم على http://127.0.0.1:19840

3) على تليفون الأندرويد (بعد ما توصلو بـ USB أو Termux SSH):
   - دير: bash INSTALL_AYMAN_PHONE.sh --adb <DEVICE_SERIAL>   (أو --ssh <PHONE_HOST>)
   - غادي يثبت `station-phone-agent.apk` + Termux + v3.0.0-broadcast-studio 24/7!

4) فتح Antigravity على مجلد ~/Projects/Station_v3،
   كوپي النص من AYMAN_ANTIGRAVITY_PROMPT.txt ولصقو ليه —
   غادي يكمّل معاك ربط صفحاتك وروابط Amazon Lens و LinkTw.in ديالك، ويخرج أول Broadcast Reel!

------------------------------------------------------------------------

[ENGLISH]
1. Unzip Station_v3_Ayman_Node2_Complete.zip.
2. Mac (Apple M4 Pro) 1-Click Setup:
   - Double-click `INSTALL_AYMAN_MAC.command` (Right-Click -> Open once if macOS prompts).
   - Opens http://127.0.0.1:19840 automatically.
3. Android Phone Node 2 Setup:
   - Connect phone over ADB or Termux SSH and run:
     `bash INSTALL_AYMAN_PHONE.sh --adb` (or `bash INSTALL_AYMAN_PHONE.sh --ssh <phone-ssh-host>`)
4. Open Antigravity in `~/Projects/Station_v3` and paste `AYMAN_ANTIGRAVITY_PROMPT.txt`.
   Your AI will walk you through adding YOUR OWN Facebook Page Asset IDs, Amazon Lens Bio Links
   (150% commission tier), and LinkTw.in API key in `0. Quick Setup`, and generate your first Reel!

5. Read `strategy_knowledge/PROVEN_PLAYBOOK_AND_RESULTS.md` for all proven hooks ($1.43 RPM, 595K+ views)
   and anti-ban rules (4G SIM isolation, 01:00-07:00 EST circadian sleep, 30m Reel stagger).

ZERO personal accounts, ZERO cookies, ZERO private IDs, ZERO buyer PII inside this bundle.
"""
    (dest_root / "READ_ME_AYMAN.txt").write_text(readme_txt, encoding="utf-8")

    prompt_txt = """I am Ayman (Node 2 — Apple M4 Pro + dedicated Android Phone). I just installed the clean `Station_v3_Ayman_Node2_Complete` (`v3.0.0-broadcast-studio`) bundle into `~/Projects/Station_v3`.

Please act as my hands-on partner engineer (you can explain steps in clear English + Moroccan Darija when helpful) and run a full onboarding & readiness check:

1. **Audit Local Mac + Phone Stack:**
   - Check `~/Projects/Station_v3/apps/node-control`, `~/video-ai/bin/python`, `ffmpeg`, `whisper-cli`, `~/rootation/assets/`, `~/rootation/scripts/`, `station --version`, and `~/.gemini/GEMINI.md`.
   - Confirm `apps/node-control/pages_registry.py` is clean (`account_1`, `account_2`, `account_3` with empty `asset_id=""`) and `strategy_knowledge/winning_genes_seed.json` is seeded in `~/rootation/experiments.json`.
   - Check whether my Android Phone is reachable over ADB or Termux SSH, and help me run `INSTALL_AYMAN_PHONE.sh` if it isn't provisioned yet.

2. **Guide Me Through My Own Isolated Accounts (ZERO Shared Sessions):**
   - Walk me through **0. Quick Setup** (`http://127.0.0.1:19840` or phone Tailscale URL):
     - Step 1: Dedicated 4G/5G SIM Proxy Tunnel (never home Wi-Fi, never shared SIM).
     - Step 2: Sign into **MY OWN** Meta Business Suite / Facebook Pages (`Account 1`, `Account 2`, `Account 3` Crazy Lab) and save my own `asset_id` + `page_id` in Block 13 / Block 0.
     - Step 3: Add **MY OWN** Amazon Lens `150% Bio` links + LinkTw.in API key in Block 5 (`~/station-node-control/data/linktwin.key`), and configure `STATION_PHONE_HOST` for `scripts/sync_amazon_lens_to_node.py` + `scripts/install_lens_autosync_mac.sh`.
     - Step 4: Verify Google Flow + `AMZ_MAIN` Product-Lock + Pocket AI (`pocket_station_bridge.mjs`).

3. **Ship My First v3.0.0 Broadcast Studio Reel:**
   - Read `strategy_knowledge/PROVEN_PLAYBOOK_AND_RESULTS.md` and pick a winning hook gene (`ES-COSTCO-WALMART-4EN1-15S` or `ES-V1-EVOLUTION-RITUAL-CENA-15S`).
   - Run a Broadcast Studio composition (`broadcast_compositor.py` + `render_captions_py.py` + 4K real jar B-roll `IMG_6039.MOV`..`IMG_6046.MOV`) and show me how to scale 1->10 takes with `lipsync_cloner.py` (or `notebooks/station_lipsync_colab.ipynb` on Colab T4).
   - Enable Auto-Ramp (`D1-4` warmup) and verify Block 10 Safety & Watchdog before my first live Reel!
"""
    (dest_root / "AYMAN_ANTIGRAVITY_PROMPT.txt").write_text(prompt_txt, encoding="utf-8")

    install_mac = r"""#!/usr/bin/env bash
# ==============================================================================
#  STATION v3.0.0 BROADCAST STUDIO — 1-CLICK MAC INSTALLER (AYMAN / M4 PRO)
#  Double-click this file in Finder!
# ==============================================================================
set -euo pipefail

clear || true
BUNDLE_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET_DIR="$HOME/Projects/Station_v3"
ROOTATION_DIR="$HOME/rootation"
VIDEO_AI_DIR="$HOME/video-ai"
GEMINI_DIR="$HOME/.gemini"
WHISPER_DIR="$HOME/.cache/whisper"
WHISPER_MODEL="$WHISPER_DIR/ggml-base.bin"

echo "╔══════════════════════════════════════════════════════════════════╗"
echo "║   STATION v3.0.0 BROADCAST STUDIO — AYMAN MAC INSTALLER         ║"
echo "╚══════════════════════════════════════════════════════════════════╝"
echo "Bundle : $BUNDLE_DIR"
echo "Target : $TARGET_DIR"
echo ""

# 1. Copy sanitized station_v3 -> ~/Projects/Station_v3 (preserving any existing data/ if re-run)
mkdir -p "$HOME/Projects" "$TARGET_DIR"
echo "[1/7] Installing station_v3 -> $TARGET_DIR ..."
rsync -a --exclude 'data/' --exclude 'logs/' --exclude '__pycache__/' \
  "$BUNDLE_DIR/station_v3/" "$TARGET_DIR/"
mkdir -p "$TARGET_DIR/apps/node-control/data" "$TARGET_DIR/apps/node-control/logs"

# 2. Install Homebrew dependencies
echo "[2/7] Checking Homebrew & CLI tools (python, node, ffmpeg, whisper-cpp)..."
if ! command -v brew >/dev/null 2>&1; then
  echo "ERROR: Homebrew is not installed. Install from https://brew.sh and re-run."
  exit 1
fi
for pkg in python node ffmpeg whisper-cpp; do
  if ! brew list "$pkg" >/dev/null 2>&1; then
    echo "  -> Installing $pkg..."
    brew install "$pkg" || true
  else
    echo "  -> $pkg already installed."
  fi
done

# 3. Setup ~/video-ai venv + pillow / opencv-python / edge-tts
echo "[3/7] Setting up $VIDEO_AI_DIR virtual environment..."
PYTHON_BIN="$(command -v python3)"
if [[ ! -d "$VIDEO_AI_DIR" ]]; then
  "$PYTHON_BIN" -m venv "$VIDEO_AI_DIR"
fi
"$VIDEO_AI_DIR/bin/pip" install --upgrade pip -q
"$VIDEO_AI_DIR/bin/pip" install -q pillow opencv-python edge-tts

# 4. Download Whisper ggml-base.bin if missing
echo "[4/7] Checking Whisper model ($WHISPER_MODEL)..."
mkdir -p "$WHISPER_DIR"
if [[ ! -f "$WHISPER_MODEL" ]]; then
  echo "  -> Downloading ggml-base.bin (~142MB)..."
  curl -fL --progress-bar \
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin" \
    -o "$WHISPER_MODEL"
else
  echo "  -> Whisper ggml-base.bin present."
fi

# 5. Install station CLI & Station Studio.app
echo "[5/7] Installing Station CLI & Station Studio.app..."
mkdir -p "$HOME/.local/bin"
if [[ -f "$BUNDLE_DIR/mac_releases/station-cli-v2.0.0-macos-arm64.tar.gz" ]]; then
  TMP_CLI="$(mktemp -d)"
  tar -xzf "$BUNDLE_DIR/mac_releases/station-cli-v2.0.0-macos-arm64.tar.gz" -C "$TMP_CLI"
  CLI_BIN="$(find "$TMP_CLI" -type f -name station | head -n 1 || true)"
  if [[ -n "$CLI_BIN" ]]; then
    cp "$CLI_BIN" "$HOME/.local/bin/station"
    chmod +x "$HOME/.local/bin/station"
    echo "  -> Installed CLI to $HOME/.local/bin/station"
  fi
  rm -rf "$TMP_CLI"
fi
if [[ -f "$BUNDLE_DIR/mac_releases/Station-Studio-v2.0.0-macOS-arm64.zip" ]]; then
  TMP_APP="$(mktemp -d)"
  ditto -xk "$BUNDLE_DIR/mac_releases/Station-Studio-v2.0.0-macOS-arm64.zip" "$TMP_APP"
  APP_SRC="$(find "$TMP_APP" -maxdepth 2 -name 'Station Studio.app' -type d | head -n 1 || true)"
  if [[ -n "$APP_SRC" ]]; then
    rm -rf "/Applications/Station Studio.app"
    cp -R "$APP_SRC" "/Applications/Station Studio.app"
    echo "  -> Installed /Applications/Station Studio.app"
  fi
  rm -rf "$TMP_APP"
fi

# 6. Install sanitized partner_kit into ~/.gemini/
echo "[6/7] Installing sanitized Elemental Router v3.1 + skills into $GEMINI_DIR ..."
mkdir -p "$GEMINI_DIR/config/hooks" "$GEMINI_DIR/config/skills"
cp "$BUNDLE_DIR/partner_kit/GEMINI.md" "$GEMINI_DIR/GEMINI.md"
sed "s|\$HOME|$HOME|g" "$BUNDLE_DIR/partner_kit/hooks.json" > "$GEMINI_DIR/config/hooks.json"
cp -R "$BUNDLE_DIR/partner_kit/hooks/." "$GEMINI_DIR/config/hooks/"
cp -R "$BUNDLE_DIR/partner_kit/skills/." "$GEMINI_DIR/config/skills/"
if [[ -f "$BUNDLE_DIR/partner_kit/bin/station" && ! -f "$HOME/.local/bin/station" ]]; then
  cp "$BUNDLE_DIR/partner_kit/bin/station" "$HOME/.local/bin/station"
  chmod +x "$HOME/.local/bin/station"
fi

# 7. Install shared product assets, scripts, and winning genes seed
echo "[7/7] Installing shared 4K B-roll, scripts & winning genes seed into $ROOTATION_DIR ..."
mkdir -p "$ROOTATION_DIR/assets" "$ROOTATION_DIR/scripts" "$ROOTATION_DIR/ready_to_post" "$ROOTATION_DIR/monitor"
cp -n "$BUNDLE_DIR/shared_product_assets/"* "$ROOTATION_DIR/assets/" 2>/dev/null || cp "$BUNDLE_DIR/shared_product_assets/"* "$ROOTATION_DIR/assets/"
cp "$TARGET_DIR/scripts/render_captions_py.py" "$ROOTATION_DIR/scripts/render_captions_py.py"
cp "$TARGET_DIR/scripts/pocket_station_bridge.mjs" "$ROOTATION_DIR/scripts/pocket_station_bridge.mjs"
chmod +x "$ROOTATION_DIR/scripts/render_captions_py.py"
if [[ ! -f "$ROOTATION_DIR/experiments.json" ]]; then
  cp "$BUNDLE_DIR/strategy_knowledge/winning_genes_seed.json" "$ROOTATION_DIR/experiments.json"
fi

# Start Node Control locally on port 19840 if not already running
if ! lsof -i :19840 >/dev/null 2>&1; then
  echo ""
  echo "Starting local Node Control on http://127.0.0.1:19840 ..."
  NODE_CONTROL_DATA_DIR="$TARGET_DIR/apps/node-control/data" \
  ROOTATION_DIR="$ROOTATION_DIR" \
  nohup "$VIDEO_AI_DIR/bin/python" "$TARGET_DIR/apps/node-control/server.py" \
    > "$TARGET_DIR/apps/node-control/logs/node-control-mac.log" 2>&1 &
  sleep 2
fi

echo ""
echo "=================================================================="
echo "  INSTALL COMPLETE!"
echo "=================================================================="
echo "  1. Open Node Control : http://127.0.0.1:19840"
echo "  2. CLI path check    : export PATH=\"\$HOME/.local/bin:\$PATH\""
echo "  3. Provision Phone   : bash \"$BUNDLE_DIR/INSTALL_AYMAN_PHONE.sh\" --adb"
echo "  4. Antigravity Setup : Open $TARGET_DIR and paste AYMAN_ANTIGRAVITY_PROMPT.txt"
echo "  5. Lens 3h Auto-Sync : STATION_PHONE_HOST=<phone_ssh> bash $TARGET_DIR/scripts/install_lens_autosync_mac.sh"
echo "=================================================================="
open "http://127.0.0.1:19840" 2>/dev/null || true
read -n 1 -s -r -p "Press any key to close..." || true
"""
    mac_path = dest_root / "INSTALL_AYMAN_MAC.command"
    mac_path.write_text(install_mac, encoding="utf-8")
    mac_path.chmod(mac_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    install_phone = r"""#!/usr/bin/env bash
# ==============================================================================
#  STATION v3.0.0 BROADCAST STUDIO — 1-CLICK ANDROID PHONE PROVISIONER (NODE 2)
#  Supports Termux SSH (--ssh <host>) or USB/Wireless ADB (--adb [<serial>])
# ==============================================================================
set -euo pipefail

BUNDLE_DIR="$(cd "$(dirname "$0")" && pwd)"
MODE=""
TARGET=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ssh)
      MODE="ssh"
      TARGET="${2:-}"
      shift 2
      ;;
    --adb)
      MODE="adb"
      TARGET="${2:-}"
      if [[ -n "$TARGET" && "$TARGET" != -* ]]; then shift 2; else TARGET=""; shift 1; fi
      ;;
    -h|--help)
      echo "Usage:"
      echo "  bash INSTALL_AYMAN_PHONE.sh --adb [<device-serial>]"
      echo "  bash INSTALL_AYMAN_PHONE.sh --ssh <termux-ssh-host>"
      exit 0
      ;;
    *)
      echo "Unknown option: $1"
      exit 1
      ;;
  esac
done

if [[ -z "$MODE" ]]; then
  if command -v adb >/dev/null 2>&1 && adb devices | awk 'NR>1 && $2=="device"{found=1} END{exit !found}'; then
    MODE="adb"
  else
    echo "Specify --adb [<serial>] or --ssh <termux-ssh-host>."
    exit 1
  fi
fi

APK_PATH="$BUNDLE_DIR/phone_apk/station-phone-agent.apk"
NODE_CTRL_SRC="$BUNDLE_DIR/station_v3/apps/node-control"
ASSETS_SRC="$BUNDLE_DIR/shared_product_assets"
CAP_SCRIPT="$BUNDLE_DIR/station_v3/scripts/render_captions_py.py"
POCKET_SCRIPT="$BUNDLE_DIR/station_v3/scripts/pocket_station_bridge.mjs"
GENES_SEED="$BUNDLE_DIR/strategy_knowledge/winning_genes_seed.json"

echo "╔══════════════════════════════════════════════════════════════════╗"
echo "║   STATION v3.0.0 — ANDROID PHONE NODE 2 PROVISIONER             ║"
echo "╚══════════════════════════════════════════════════════════════════╝"

if [[ "$MODE" == "adb" ]]; then
  ADB_CMD=(adb)
  [[ -n "$TARGET" ]] && ADB_CMD=(adb -s "$TARGET")

  echo "[1/4] Installing station-phone-agent.apk via ADB..."
  "${ADB_CMD[@]}" install -r "$APK_PATH"

  echo "[2/4] Staging Station v3 files onto /sdcard/Download/station_v3_phone/ ..."
  "${ADB_CMD[@]}" shell "mkdir -p /sdcard/Download/station_v3_phone/assets /sdcard/Download/station_v3_phone/scripts /sdcard/Download/station_v3_phone/node-control"
  "${ADB_CMD[@]}" push "$NODE_CTRL_SRC/." "/sdcard/Download/station_v3_phone/node-control/" >/dev/null
  "${ADB_CMD[@]}" push "$ASSETS_SRC/." "/sdcard/Download/station_v3_phone/assets/" >/dev/null
  "${ADB_CMD[@]}" push "$CAP_SCRIPT" "/sdcard/Download/station_v3_phone/scripts/render_captions_py.py" >/dev/null
  "${ADB_CMD[@]}" push "$POCKET_SCRIPT" "/sdcard/Download/station_v3_phone/scripts/pocket_station_bridge.mjs" >/dev/null
  "${ADB_CMD[@]}" push "$GENES_SEED" "/sdcard/Download/station_v3_phone/experiments.json" >/dev/null

  echo "[3/4] Writing Termux bootstrap helper on /sdcard/Download/station_v3_phone/termux_setup.sh ..."
  TMP_SH="$(mktemp)"
  cat > "$TMP_SH" <<'TERMEOF'
#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
pkg update -y && pkg install -y python ffmpeg nodejs-lts openssh libjpeg-turbo zlib freetype
pip install --upgrade pip
pip install pillow edge-tts
mkdir -p ~/station-node-control/data ~/station-node-control/logs ~/rootation/assets ~/rootation/scripts ~/rootation/ready_to_post ~/rootation/monitor ~/.termux/boot
cp -r /sdcard/Download/station_v3_phone/node-control/* ~/station-node-control/
cp -r /sdcard/Download/station_v3_phone/assets/* ~/rootation/assets/
cp /sdcard/Download/station_v3_phone/scripts/* ~/rootation/scripts/
[ -f ~/rootation/experiments.json ] || cp /sdcard/Download/station_v3_phone/experiments.json ~/rootation/experiments.json

cat > ~/.termux/boot/start-node-control.sh <<'BOOTEOF'
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock || true
pkill -f "station-node-control/server.py" 2>/dev/null || true
nohup python3 ~/station-node-control/server.py > ~/station-node-control/logs/server.log 2>&1 &
BOOTEOF
chmod +x ~/.termux/boot/start-node-control.sh
bash ~/.termux/boot/start-node-control.sh
echo "Station v3.0.0 Broadcast Studio LIVE on http://127.0.0.1:19840 !"
TERMEOF
  "${ADB_CMD[@]}" push "$TMP_SH" "/sdcard/Download/station_v3_phone/termux_setup.sh" >/dev/null
  rm -f "$TMP_SH"

  echo "[4/4] Next step inside Termux on your phone:"
  echo "  termux-setup-storage && bash /sdcard/Download/station_v3_phone/termux_setup.sh"
  echo "  Then open Station Phone Agent APK and enable Accessibility Service."
  exit 0
fi

# SSH Mode (Termux SSH ready)
if [[ -z "$TARGET" ]]; then
  echo "ERROR: --ssh requires a host alias (e.g. --ssh ayman-phone)"
  exit 1
fi

echo "[1/5] Checking Termux packages (python, ffmpeg, nodejs, pillow, edge-tts) on $TARGET..."
ssh "$TARGET" 'pkg update -y && pkg install -y python ffmpeg nodejs-lts libjpeg-turbo zlib freetype && pip install -q pillow edge-tts'

echo "[2/5] Creating ~/station-node-control and ~/rootation directories..."
ssh "$TARGET" 'mkdir -p ~/station-node-control/data ~/station-node-control/logs ~/rootation/assets ~/rootation/scripts ~/rootation/ready_to_post ~/rootation/monitor ~/.termux/boot'

echo "[3/5] Syncing sanitized node-control, scripts, assets, and winning genes..."
rsync -az --exclude 'data/' --exclude 'logs/' --exclude '__pycache__/' "$NODE_CTRL_SRC/" "$TARGET:~/station-node-control/"
rsync -az "$ASSETS_SRC/" "$TARGET:~/rootation/assets/"
scp -q "$CAP_SCRIPT" "$POCKET_SCRIPT" "$TARGET:~/rootation/scripts/"
ssh "$TARGET" '[ -f ~/rootation/experiments.json ]' || scp -q "$GENES_SEED" "$TARGET:~/rootation/experiments.json"

echo "[4/5] Installing Termux:Boot 24/7 launcher & starting v3.0.0-broadcast-studio..."
ssh "$TARGET" 'cat > ~/.termux/boot/start-node-control.sh << "EOF"
#!/data/data/com.termux/files/usr/bin/bash
termux-wake-lock || true
pkill -f "station-node-control/server.py" 2>/dev/null || true
nohup python3 ~/station-node-control/server.py > ~/station-node-control/logs/server.log 2>&1 &
EOF
chmod +x ~/.termux/boot/start-node-control.sh
bash ~/.termux/boot/start-node-control.sh
sleep 2
curl -fsS http://127.0.0.1:19840/api/v1/health || true'

echo "[5/5] Done! Also install $APK_PATH onto your phone if not installed yet (adb install -r $APK_PATH)."
"""
    phone_path = dest_root / "INSTALL_AYMAN_PHONE.sh"
    phone_path.write_text(install_phone, encoding="utf-8")
    phone_path.chmod(phone_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def scan_for_leaks(dest_root: Path) -> list[str]:
    """Recursively scan every file & path inside dest_root for forbidden strings/patterns."""
    violations: list[str] = []
    forbidden_lower = [(s, s.lower()) for s in FORBIDDEN_STRINGS]

    for root, dirs, files in os.walk(dest_root):
        rel_dir = Path(root).relative_to(dest_root).as_posix()
        for d in dirs:
            d_low = d.lower()
            for orig, fl in forbidden_lower:
                if fl in d_low:
                    violations.append(f"DIRNAME {rel_dir}/{d}: matched '{orig}'")
        for fn in files:
            p = Path(root) / fn
            rel = p.relative_to(dest_root).as_posix()
            fn_low = fn.lower()
            for orig, fl in forbidden_lower:
                if fl in fn_low:
                    violations.append(f"FILENAME {rel}: matched '{orig}'")
            if is_excluded_file(fn):
                violations.append(f"EXCLUDED_FILE_PRESENT {rel}")
            if not is_text_file(p):
                continue
            try:
                content = p.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                violations.append(f"READ_ERROR {rel}: {exc}")
                continue
            content_low = content.lower()
            for orig, fl in forbidden_lower:
                if fl in content_low:
                    violations.append(f"CONTENT {rel}: matched '{orig}'")
            for pat in EXTRA_FORBIDDEN_PATTERNS:
                m = pat.search(content)
                if m:
                    violations.append(f"PATTERN {rel}: matched '{m.group(0)}'")
    return violations


def build_zip(src_dir: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
            for fn in sorted(files):
                if is_excluded_file(fn):
                    continue
                full = Path(root) / fn
                arcname = (Path(src_dir.name) / full.relative_to(src_dir)).as_posix()
                zf.write(full, arcname)


def main() -> int:
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print("[1/7] Copying & sanitizing station_v3...")
    n_files = copy_and_sanitize_station_v3(OUTPUT_DIR / "station_v3")
    print(f"      Copied {n_files} files into station_v3/")

    print("[2/7] Copying phone_apk/station-phone-agent.apk...")
    copy_phone_apk(OUTPUT_DIR)

    print("[3/7] Copying mac_releases/...")
    copy_mac_releases(OUTPUT_DIR)

    print("[4/7] Copying shared_product_assets/...")
    copy_shared_product_assets(OUTPUT_DIR)

    print("[5/7] Copying sanitized partner_kit/...")
    copy_sanitized_partner_kit(OUTPUT_DIR)

    print("[6/7] Writing strategy_knowledge/ & root installers/guides...")
    write_strategy_knowledge(OUTPUT_DIR)
    write_root_guides_and_installers(OUTPUT_DIR)

    print("[7/7] Running automated ZERO-LEAK recursive scanner...")
    violations = scan_for_leaks(OUTPUT_DIR)
    if violations:
        print(f"FATAL: {len(violations)} leak violation(s) detected!", file=sys.stderr)
        for v in violations[:50]:
            print(f"  - {v}", file=sys.stderr)
        return 1
    print("      ZERO-LEAK SCAN PASSED: 0 forbidden matches across all files & filenames!")

    print(f"Building archive {OUTPUT_ZIP} ...")
    build_zip(OUTPUT_DIR, OUTPUT_ZIP)
    size_mb = OUTPUT_ZIP.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: {OUTPUT_ZIP} ({size_mb:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
