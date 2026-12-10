#!/usr/bin/env python3
"""
pages_registry.py — Multi-Page Roster & Barbell Exploit/Explore Config (Single Phone)

Manages up to 3 Facebook Pages running cleanly under the same Meta Business Suite
account on one Android phone (Galaxy S20 FE):
  - Page #1 (Exploit): Sofía Bienestar — es-US Women 45+ (asset_id=1538603465993151)
  - Page #2 (Exploit): Carlos Rutina Real — es-US Men 45+ (asset_id=1503088536215663)
  - Page #3 (Explore / Crazy Lab): Doña Lupita Sin Filtro — 67yo Unfiltered Abuelita
    viral creative sandbox. Winning Lab hooks/genes graduate directly to Sofía & Carlos!
"""
from __future__ import annotations

import copy
import json
import os
import re
import time
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
PAGES_FILE = DATA_DIR / "pages_registry.json"

DEFAULT_PAGES: list[dict[str, Any]] = [
    {
        "page_key": "sofia",
        "page_name": "Sofía Bienestar",
        "asset_id": "1538603465993151",
        "page_id": "61597150047666",
        "bio_link": "https://linktw.in/lpsneg",
        "dm_link": "https://linktw.in/lpsneg",
        "dm_paused": False,
        "comments_paused": False,
        "manychat_managed": False,
        "language": "es-US",
        "audience": "US Hispanic Women 45+ (warm friend tone)",
        "mode": "exploit",
        "enabled": True,
        "persona_asset": "02_Persona_Sofia_ES.jpg",
        "env_asset": "12_Env_Sofia_Kitchen.jpg",
        "flow_project_url": "",
        "flow_project_name": "Rootation · Sofía Bienestar",
        "flow_assets": ["01_Rootation_Jar_Official.jpg", "02_Persona_Sofia_ES.jpg", "12_Env_Sofia_Kitchen.jpg"],
        "flow_assets_synced": [],
        "flow_setting_anchor": "bright sunlit Miami home kitchen counter with warm ceramic backsplash and morning window light",
        "flow_wardrobe_anchor": "soft sage or cream knit casual home sweater, minimal gold studs",
        "voice_style": "Warm, empathetic 48yo US Hispanic friend ('Amiga'), Miami/US Spanish",
        "daily_reel_cap": 4,
        "daily_credit_cap": 0,
        "takes_per_reel": 3,
        "dm_hr_cap": 14,
        "dm_day_cap": 120,
        "c2dm_hr_cap": 7,
        "c2dm_day_cap": 70,
        "public_hr_cap": 18,
        "public_day_cap": 140,
        "auto_ramp_enabled": False,
        "prime_slots_utc": [
            [14, 0, "9:00 AM EST (Morning)"],
            [17, 30, "12:30 PM EST (Lunch)"],
            [22, 0, "5:00 PM EST (Commute)"],
            [1, 30, "8:30 PM EST (Prime)"],
        ],
        "limits_v28_migrated": True,
    },
    {
        "page_key": "carlos",
        "page_name": "Carlos Rutina Real",
        "asset_id": "1503088536215663",
        "page_id": "61597305954368",
        "bio_link": "https://linktwin.co/slgfhg",
        "dm_link": "https://linktwin.co/slgfhg",
        "dm_paused": False,
        "comments_paused": False,
        "manychat_managed": False,
        "language": "es-US",
        "audience": "US Hispanic Men 45+ (Costco/Walmart receipt checker)",
        "mode": "exploit",
        "enabled": True,
        "persona_asset": "03_Persona_Carlos_ES.jpg",
        "env_asset": "13_Env_Carlos_PatioNook.jpg",
        "flow_project_url": "",
        "flow_project_name": "Rootation · Carlos Rutina Real",
        "flow_assets": ["01_Rootation_Jar_Official.jpg", "03_Persona_Carlos_ES.jpg", "13_Env_Carlos_PatioNook.jpg"],
        "flow_assets_synced": [],
        "flow_setting_anchor": "clean suburban Texas kitchen table or sunlit garage workbench with Costco coffee mug",
        "flow_wardrobe_anchor": "navy or charcoal cotton crew-neck tee / casual short-sleeve polo",
        "voice_style": "Down-to-earth 50yo US Hispanic dad/buddy ('Compa'), Mexican-American US Spanish",
        "daily_reel_cap": 3,
        "daily_credit_cap": 0,
        "takes_per_reel": 3,
        "dm_hr_cap": 12,
        "dm_day_cap": 90,
        "c2dm_hr_cap": 6,
        "c2dm_day_cap": 55,
        "public_hr_cap": 15,
        "public_day_cap": 110,
        "auto_ramp_enabled": False,
        "prime_slots_utc": [
            [15, 0, "10:00 AM EST (Morning)"],
            [18, 30, "1:30 PM EST (Lunch)"],
            [0, 0, "7:00 PM EST (Dinner)"],
        ],
        "limits_v28_migrated": True,
    },
    {
        "page_key": "lupita",
        "page_name": "Doña Lupita Sin Filtro",
        "asset_id": "",
        "page_id": "",
        "bio_link": "https://linktwin.co/zrpgtq",
        "dm_link": "https://linktwin.co/zrpgtq",
        "dm_paused": False,
        "comments_paused": False,
        "manychat_managed": False,
        "language": "es-US",
        "audience": "Viral Crazy Lab — 67yo Unfiltered Abuelita (all wild formats -> graduate winners)",
        "mode": "crazy_lab",
        "enabled": False,
        "persona_asset": "05_Persona_Lupita_ES.jpg",
        "env_asset": "15_Env_Lupita_Dining.jpg",
        "flow_project_url": "",
        "flow_project_name": "Rootation · Doña Lupita Sin Filtro",
        "flow_assets": ["01_Rootation_Jar_Official.jpg", "05_Persona_Lupita_ES.jpg", "15_Env_Lupita_Dining.jpg"],
        "flow_assets_synced": [],
        "flow_setting_anchor": "lively colorful Mexican-American dining room with Talavera pottery and warm embroidered tablecloth",
        "flow_wardrobe_anchor": "bright patterned embroidered blouse with reading glasses on chain",
        "voice_style": "Fiery, hilarious, brutally honest 67yo Mexican-American abuelita ('Mija'/'Hijo'), telenovela drama, zero filter",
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
]

_DEFAULT_BY_KEY: dict[str, dict[str, Any]] = {dp["page_key"]: dp for dp in DEFAULT_PAGES}

DEFAULT_FLOW_JAR_ASSET = os.environ.get("ROOTATION_FLOW_JAR_ASSET", "01_Rootation_Jar_Official.jpg")
KNOWN_PERSONA_WORLD_ANCHORS: dict[str, tuple[str, str]] = {
    "sofia": (
        "bright sunlit Miami home kitchen counter with warm ceramic backsplash and morning window light",
        "soft sage or cream knit casual home sweater, minimal gold studs",
    ),
    "carlos": (
        "clean suburban Texas kitchen table or sunlit garage workbench with Costco coffee mug",
        "navy or charcoal cotton crew-neck tee or casual short-sleeve polo",
    ),
    "lupita": (
        "lively colorful Mexican-American dining room with Talavera pottery and warm embroidered tablecloth",
        "bright patterned embroidered blouse with reading glasses on chain",
    ),
    "elena": (
        "quiet Miami home breakfast nook or parked sedan interior at shift change with nurse badge lanyard",
        "teal or lavender nursing scrubs / soft post-shift cardigan with tortoiseshell glasses",
    ),
    "hector": (
        "sunlit Texas pickup truck cab or shaded backyard patio with thermos and work notebook",
        "navy cap, faded olive or slate work henley shirt, short trimmed beard",
    ),
    "marisol": (
        "bright lively Orlando home kitchen island / cafecito corner with warm pastel accents",
        "vibrant coral or mustard casual top, voluminous chestnut-auburn curls, gold hoops",
    ),
}
KNOWN_PERSONA_ASSETS_BY_KEY: dict[str, str] = {
    "sofia": "02_Persona_Sofia_ES.jpg",
    "carlos": "03_Persona_Carlos_ES.jpg",
    "maya": "04_Persona_Maya_EN.jpg",
    "lupita": "05_Persona_Lupita_ES.jpg",
    "elena": "06_Persona_Elena_ES.jpg",
    "hector": "07_Persona_Hector_ES.jpg",
    "marisol": "08_Persona_Marisol_ES.jpg",
}
KNOWN_ENV_ASSETS_BY_KEY: dict[str, str] = {
    "sofia": "12_Env_Sofia_Kitchen.jpg",
    "carlos": "13_Env_Carlos_PatioNook.jpg",
    "lupita": "15_Env_Lupita_Dining.jpg",
    "elena": "16_Env_Elena_MiamiCafecito.jpg",
    "hector": "17_Env_Hector_VanCab.jpg",
    "marisol": "18_Env_Marisol_SalonStation.jpg",
}


def extract_flow_project_id(url: str) -> str:
    """Extract canonical Google Flow project ID from a flow.google.com/.../project/<id> URL."""
    s = str(url or "").strip()
    if not s:
        return ""
    m = re.search(r"/project/([A-Za-z0-9_-]{6,80})", s, re.I)
    return m.group(1).strip().lower() if m else ""


def _default_flow_assets_for_page(pg: dict[str, Any]) -> list[str]:
    pk = str(pg.get("page_key") or "").strip().lower()
    pa = str(pg.get("persona_asset") or KNOWN_PERSONA_ASSETS_BY_KEY.get(pk) or "").strip()
    ea = str(pg.get("env_asset") or KNOWN_ENV_ASSETS_BY_KEY.get(pk) or "").strip()
    out: list[str] = [DEFAULT_FLOW_JAR_ASSET]
    if pa and pa not in out:
        out.append(pa)
    if ea and ea not in out:
        out.append(ea)
    return out


def _other_persona_assets_for(pk: str, pages: list[dict[str, Any]]) -> dict[str, str]:
    """Return {asset_filename_lower: owner_page_key} for every persona or environment asset owned by ANOTHER page."""
    owners: dict[str, str] = {}
    for k, fn in KNOWN_PERSONA_ASSETS_BY_KEY.items():
        if k != pk and fn:
            owners[fn.strip().lower()] = k
    for k, fn in KNOWN_ENV_ASSETS_BY_KEY.items():
        if k != pk and fn:
            owners[fn.strip().lower()] = k
    for p in pages:
        opk = str(p.get("page_key") or "").strip().lower()
        if not opk or opk == pk:
            continue
        for field in ("persona_asset", "env_asset"):
            ofa = str(p.get(field) or "").strip().lower()
            if ofa:
                owners[ofa] = opk
    return owners


def validate_flow_project_isolation(pages_file: Path | None = None) -> dict[str, Any]:
    """Verify strict 1-account = 1-dedicated-Flow-project + zero cross-persona asset bleed."""
    pages = load_pages(pages_file)
    by_pid: dict[str, list[str]] = {}
    collisions: list[dict[str, Any]] = []
    asset_leaks: list[dict[str, Any]] = []
    unprovisioned: list[str] = []
    projects: list[dict[str, Any]] = []

    for pg in pages:
        pk = str(pg.get("page_key") or "").strip().lower()
        if not pk:
            continue
        url = str(pg.get("flow_project_url") or "").strip()
        pid = extract_flow_project_id(url)
        if pid:
            by_pid.setdefault(pid, []).append(pk)
        elif pg.get("enabled"):
            unprovisioned.append(pk)

        other_personas = _other_persona_assets_for(pk, pages)
        assets = [str(a).strip() for a in (pg.get("flow_assets") or []) if str(a).strip()]
        for a in assets:
            owner = other_personas.get(a.lower())
            if owner:
                asset_leaks.append({"page_key": pk, "asset": a, "belongs_to": owner})

        projects.append({
            "page_key": pk,
            "page_name": str(pg.get("page_name") or pk),
            "enabled": bool(pg.get("enabled")),
            "flow_project_url": url,
            "flow_project_id": pid,
            "flow_project_name": str(pg.get("flow_project_name") or f"Rootation · {pg.get('page_name') or pk}"),
            "persona_asset": str(pg.get("persona_asset") or ""),
            "env_asset": str(pg.get("env_asset") or KNOWN_ENV_ASSETS_BY_KEY.get(pk) or ""),
            "flow_assets": assets,
            "flow_assets_synced": [str(a).strip() for a in (pg.get("flow_assets_synced") or []) if str(a).strip()],
            "flow_setting_anchor": str(pg.get("flow_setting_anchor") or ""),
            "flow_wardrobe_anchor": str(pg.get("flow_wardrobe_anchor") or ""),
        })

    for pid, owners in by_pid.items():
        if len(owners) > 1:
            collisions.append({"project_id": pid, "pages": owners})

    return {
        "ok": (len(collisions) == 0) and (len(asset_leaks) == 0),
        "all_enabled_provisioned": len(unprovisioned) == 0,
        "collisions": collisions,
        "asset_leaks": asset_leaks,
        "unprovisioned_pages": unprovisioned,
        "projects": projects,
    }

SIM_FLEET_LIMITS: dict[str, int] = {
    "max_dm_hr": 22,
    "max_c2dm_hr": 12,
    "max_public_hr": 30,
    "min_reel_stagger_sec": 1800,
    "min_page_publish_gap_sec": 14400,
    "hard_max_reels_day": 14,
}


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _backfill_page_v28(pg: dict[str, Any]) -> bool:
    """Backfill v2.8 ROI quota fields cleanly while preserving live asset_id/enabled."""
    changed = False
    pk = str(pg.get("page_key") or "").strip().lower()
    dp = _DEFAULT_BY_KEY.get(pk)
    fallback = dp or DEFAULT_PAGES[0]

    already_migrated = bool(pg.get("limits_v28_migrated"))
    missing_v28_core = ("dm_hr_cap" not in pg) or ("prime_slots_utc" not in pg)
    if not already_migrated:
        if missing_v28_core and dp is not None:
            if pg.get("daily_reel_cap") != dp["daily_reel_cap"]:
                pg["daily_reel_cap"] = dp["daily_reel_cap"]
                changed = True
        pg["limits_v28_migrated"] = True
        changed = True

    quota_keys = (
        "daily_reel_cap",
        "daily_credit_cap",
        "takes_per_reel",
        "dm_hr_cap",
        "dm_day_cap",
        "c2dm_hr_cap",
        "c2dm_day_cap",
        "public_hr_cap",
        "public_day_cap",
        "auto_ramp_enabled",
        "prime_slots_utc",
    )
    for k in quota_keys:
        if k not in pg or pg[k] is None:
            pg[k] = copy.deepcopy(fallback[k])
            changed = True

    if pg.get("auto_ramp_enabled") and "warmup_started_at" not in pg:
        pg["warmup_started_at"] = float(
            (dp or {}).get("warmup_started_at") or time.time()
        )
        changed = True

    if "dm_paused" not in pg or pg["dm_paused"] is None:
        pg["dm_paused"] = bool((dp or {}).get("dm_paused", False))
        changed = True
    if "comments_paused" not in pg or pg["comments_paused"] is None:
        pg["comments_paused"] = bool((dp or {}).get("comments_paused", False))
        changed = True
    if "publish_paused" not in pg or pg["publish_paused"] is None:
        pg["publish_paused"] = bool((dp or {}).get("publish_paused", False))
        changed = True
    if "autopilot_paused" not in pg or pg["autopilot_paused"] is None:
        pg["autopilot_paused"] = bool((dp or {}).get("autopilot_paused", False))
        changed = True
    if "qa_frozen" not in pg or pg["qa_frozen"] is None:
        pg["qa_frozen"] = False
        changed = True
    if "qa_freeze_reason" not in pg or pg["qa_freeze_reason"] is None:
        pg["qa_freeze_reason"] = ""
        changed = True
    if "qa_freeze_at" not in pg or pg["qa_freeze_at"] is None:
        pg["qa_freeze_at"] = 0.0
        changed = True
    if "qa_freeze_by" not in pg or pg["qa_freeze_by"] is None:
        pg["qa_freeze_by"] = ""
        changed = True
    if "require_pre_publish_qa" not in pg:
        pg["require_pre_publish_qa"] = None
        changed = True
    if "manychat_managed" not in pg or pg["manychat_managed"] is None:
        pg["manychat_managed"] = bool((dp or {}).get("manychat_managed", False))
        changed = True
    if "manychat_yield_mode" not in pg or str(pg.get("manychat_yield_mode") or "").strip().lower() not in ("c2dm_only", "full"):
        pg["manychat_yield_mode"] = str((dp or {}).get("manychat_yield_mode") or "c2dm_only").strip().lower()
        changed = True
    if "dm_link" not in pg or not str(pg.get("dm_link") or "").strip():
        pg["dm_link"] = str(
            (dp or {}).get("dm_link")
            or pg.get("bio_link")
            or fallback.get("dm_link")
            or fallback.get("bio_link")
            or ""
        )
        changed = True
    elif pk == "lupita" and str(pg.get("dm_link") or "").strip().rstrip("/").lower() == "https://linktwin.co/dfmzia":
        pg["dm_link"] = "https://linktwin.co/zrpgtq"
        changed = True
    if "flow_project_url" not in pg or pg["flow_project_url"] is None:
        pg["flow_project_url"] = ""
        changed = True
    if "flow_project_name" not in pg or not str(pg.get("flow_project_name") or "").strip():
        pg["flow_project_name"] = f"Rootation · {str(pg.get('page_name') or pk).strip()}"
        changed = True
    if "env_asset" not in pg or (not str(pg.get("env_asset") or "").strip() and KNOWN_ENV_ASSETS_BY_KEY.get(pk)):
        pg["env_asset"] = KNOWN_ENV_ASSETS_BY_KEY.get(pk, "")
        changed = True
    if "flow_assets" not in pg or not isinstance(pg.get("flow_assets"), list) or not pg["flow_assets"]:
        pg["flow_assets"] = _default_flow_assets_for_page(pg)
        changed = True
    elif pg.get("env_asset") and pg["env_asset"] not in pg["flow_assets"]:
        pg["flow_assets"].append(str(pg["env_asset"]))
        changed = True
    if "flow_assets_synced" not in pg or not isinstance(pg.get("flow_assets_synced"), list):
        pg["flow_assets_synced"] = []
        changed = True
    s_anc, w_anc = KNOWN_PERSONA_WORLD_ANCHORS.get(pk, ("", ""))
    if "flow_setting_anchor" not in pg or (not str(pg.get("flow_setting_anchor") or "").strip() and s_anc):
        pg["flow_setting_anchor"] = s_anc
        changed = True
    if "flow_wardrobe_anchor" not in pg or (not str(pg.get("flow_wardrobe_anchor") or "").strip() and w_anc):
        pg["flow_wardrobe_anchor"] = w_anc
        changed = True
    return changed


def _is_custom_roster_node(pages_file: Path) -> bool:
    """Return True if NODE_CONTROL_CUSTOM_ROSTER is enabled in env or sibling data/node.env."""
    if os.environ.get("NODE_CONTROL_CUSTOM_ROSTER", "").strip().lower() in ("1", "true", "yes"):
        return True
    env_file = pages_file.parent / "node.env"
    if env_file.is_file():
        try:
            for raw_line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = raw_line.strip()
                if s.startswith("export "):
                    s = s[7:].strip()
                if s.startswith("NODE_CONTROL_CUSTOM_ROSTER="):
                    val = s.split("=", 1)[1].strip().strip('"').strip("'").lower()
                    if val in ("1", "true", "yes"):
                        return True
        except Exception:
            pass
    return False


def load_pages(pages_file: Path | None = None) -> list[dict[str, Any]]:
    p = pages_file or PAGES_FILE
    items = _read_json(p, None)
    if not isinstance(items, list) or not items:
        items = [copy.deepcopy(x) for x in DEFAULT_PAGES]
        _write_json(p, items)
        return items
    # Ensure all default pages exist if upgrading from an older list (skipped on isolated custom-roster nodes like Phone #2)
    custom_roster = _is_custom_roster_node(p)
    existing_keys = {x.get("page_key") for x in items if isinstance(x, dict)}
    changed = False
    if not custom_roster:
        for dp in DEFAULT_PAGES:
            if dp["page_key"] not in existing_keys:
                items.append(copy.deepcopy(dp))
                changed = True
    for pg in items:
        if isinstance(pg, dict) and _backfill_page_v28(pg):
            changed = True
    if changed:
        _write_json(p, items)
    return items


def save_pages(pages: list[dict[str, Any]], pages_file: Path | None = None) -> None:
    _write_json(pages_file or PAGES_FILE, pages)


def get_page(page_key: str, pages_file: Path | None = None) -> dict[str, Any]:
    pk = (page_key or "sofia").strip().lower()
    pages = load_pages(pages_file)
    for pg in pages:
        if pg.get("page_key") == pk:
            return copy.deepcopy(pg)
    return copy.deepcopy(pages[0])


def get_page_by_asset_id(asset_id: str, pages_file: Path | None = None) -> dict[str, Any] | None:
    """Return the matching page dict for a numeric Meta Business Suite asset_id, or None."""
    aid = str(asset_id or "").strip()
    if not aid:
        return None
    for pg in load_pages(pages_file):
        if str(pg.get("asset_id") or "").strip() == aid:
            return copy.deepcopy(pg)
    return None


def get_active_pages(pages_file: Path | None = None) -> list[dict[str, Any]]:
    """Return all enabled pages that have a valid numeric Meta Business Suite asset_id."""
    pages = load_pages(pages_file)
    active = [
        copy.deepcopy(pg)
        for pg in pages
        if pg.get("enabled") and re.fullmatch(r"\d{8,24}", str(pg.get("asset_id") or "").strip())
    ]
    if not active:
        return [copy.deepcopy(pages[0])]
    return active


def get_effective_page_limits(
    page_key: str,
    *,
    views_total: int = 0,
    now_ts: float | None = None,
    pages_file: Path | None = None,
) -> dict[str, Any]:
    """Compute effective per-page rate limits, applying Auto-Ramp tiers when enabled."""
    pg = get_page(page_key, pages_file)
    now = time.time() if now_ts is None else float(now_ts)
    views = max(0, int(views_total or 0))
    auto_ramp = bool(pg.get("auto_ramp_enabled", False))
    takes_per_reel = max(1, min(4, int(pg.get("takes_per_reel") or 3)))
    daily_credit_cap = max(0, int(pg.get("daily_credit_cap") or 0))

    if auto_ramp:
        started_at = float(pg.get("warmup_started_at") or now)
        age_days = max(0.0, (now - started_at) / 86400.0)
        if age_days >= 11.0 or views >= 25000:
            daily_reel_cap = 4
            dm_hr, dm_day = 12, 90
            c2dm_hr, c2dm_day = 6, 50
            pub_hr, pub_day = 12, 80
            slots = [
                [16, 0, "11:00 AM EST"],
                [19, 30, "2:30 PM EST"],
                [23, 0, "6:00 PM EST"],
                [2, 30, "9:30 PM EST"],
            ]
            ramp_stage, ramp_label = "full", "Full Scale"
        elif (4.0 <= age_days < 11.0) or (5000 <= views < 25000):
            daily_reel_cap = 3
            dm_hr, dm_day = 10, 70
            c2dm_hr, c2dm_day = 5, 40
            pub_hr, pub_day = 10, 65
            slots = [
                [16, 0, "11:00 AM EST"],
                [20, 0, "3:00 PM EST"],
                [23, 0, "6:00 PM EST"],
            ]
            ramp_stage, ramp_label = "growth", "Growth D5-10"
        else:
            daily_reel_cap = 2
            dm_hr, dm_day = 6, 35
            c2dm_hr, c2dm_day = 3, 20
            pub_hr, pub_day = 8, 45
            slots = [
                [16, 0, "11:00 AM EST"],
                [23, 0, "6:00 PM EST"],
            ]
            ramp_stage, ramp_label = "warmup", "Warmup D1-4"
    else:
        age_days = None
        daily_reel_cap = max(1, min(6, int(pg.get("daily_reel_cap") or 2)))
        dm_hr = max(2, min(25, int(pg.get("dm_hr_cap") or 12)))
        dm_day = max(10, min(200, int(pg.get("dm_day_cap") or 100)))
        c2dm_hr = max(1, min(15, int(pg.get("c2dm_hr_cap") or 6)))
        c2dm_day = max(5, min(120, int(pg.get("c2dm_day_cap") or 60)))
        pub_hr = max(2, min(30, int(pg.get("public_hr_cap") or 15)))
        pub_day = max(10, min(250, int(pg.get("public_day_cap") or 120)))
        slots = copy.deepcopy(
            pg.get("prime_slots_utc")
            or [[17, 0, "12:00 PM EST (Lunch Prime)"], [0, 30, "7:30 PM EST (Dinner Prime)"]]
        )
        ramp_stage, ramp_label = "steady", "Mature"

    return {
        "page_key": str(pg.get("page_key") or "sofia"),
        "page_name": str(pg.get("page_name") or ""),
        "asset_id": str(pg.get("asset_id") or ""),
        "enabled": bool(pg.get("enabled", False)),
        "mode": str(pg.get("mode") or "exploit"),
        "daily_reel_cap": daily_reel_cap,
        "daily_credit_cap": daily_credit_cap,
        "takes_per_reel": takes_per_reel,
        "dm_hr_cap": dm_hr,
        "dm_day_cap": dm_day,
        "c2dm_hr_cap": c2dm_hr,
        "c2dm_day_cap": c2dm_day,
        "public_hr_cap": pub_hr,
        "public_day_cap": pub_day,
        "auto_ramp_enabled": auto_ramp,
        "ramp_stage": ramp_stage,
        "ramp_label": ramp_label,
        "age_days": round(age_days, 2) if age_days is not None else None,
        "views_total": views,
        "prime_slots_utc": slots,
    }


def get_effective_page_limits_by_asset(
    asset_id: str,
    *,
    views_total: int = 0,
    now_ts: float | None = None,
    pages_file: Path | None = None,
) -> dict[str, Any]:
    """Resolve effective page limits for a Meta Business Suite asset_id."""
    aid = str(asset_id or "").strip()
    pages = load_pages(pages_file)
    matched_key: str | None = None
    if aid:
        for pg in pages:
            if str(pg.get("asset_id") or "").strip() == aid:
                matched_key = str(pg.get("page_key") or "sofia")
                break
    if matched_key is None:
        return {
            "page_key": "unknown",
            "page_name": "Unknown Page",
            "asset_id": aid,
            "enabled": False,
            "mode": "warmup",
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
            "ramp_stage": "warmup",
            "ramp_label": "Unknown (Fail-Closed)",
            "age_days": 0.0,
            "views_total": max(0, int(views_total or 0)),
            "prime_slots_utc": [
                [16, 0, "11:00 AM EST"],
                [23, 0, "6:00 PM EST"],
            ],
        }
    return get_effective_page_limits(
        matched_key,
        views_total=views_total,
        now_ts=now_ts,
        pages_file=pages_file,
    )


def get_fleet_sim_limits(
    pages_file: Path | None = None,
    views_by_page: dict[str, int] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Return shared-SIM single-phone anti-ban guardrails and active per-page effective limits."""
    active = get_active_pages(pages_file)
    vmap = views_by_page or {}
    per_page: dict[str, dict[str, Any]] = {}
    for pg in active:
        pk = str(pg.get("page_key") or "sofia")
        per_page[pk] = get_effective_page_limits(
            pk,
            views_total=int(vmap.get(pk) or 0),
            now_ts=now_ts,
            pages_file=pages_file,
        )
    fleet_max_reels_day = min(
        SIM_FLEET_LIMITS["hard_max_reels_day"],
        sum(int(lim["daily_reel_cap"]) for lim in per_page.values()),
    )
    return {
        "max_dm_hr": SIM_FLEET_LIMITS["max_dm_hr"],
        "max_c2dm_hr": SIM_FLEET_LIMITS["max_c2dm_hr"],
        "max_public_hr": SIM_FLEET_LIMITS["max_public_hr"],
        "min_reel_stagger_sec": SIM_FLEET_LIMITS["min_reel_stagger_sec"],
        "min_page_publish_gap_sec": SIM_FLEET_LIMITS["min_page_publish_gap_sec"],
        "fleet_max_reels_day": fleet_max_reels_day,
        "active_page_count": len(active),
        "per_page": per_page,
    }


def update_page(page_key: str, updates: dict[str, Any], pages_file: Path | None = None) -> dict[str, Any]:
    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or "").strip().lower())[:24]
    if not pk:
        return {"ok": False, "error": "page_key is required"}
    pages = load_pages(pages_file)
    target = next((pg for pg in pages if pg.get("page_key") == pk), None)
    if target is None:
        return {"ok": False, "error": f"Unknown page_key '{pk}'"}

    was_enabled = bool(target.get("enabled", False))

    if "page_name" in updates and str(updates["page_name"]).strip():
        target["page_name"] = str(updates["page_name"]).strip()[:60]
    if "asset_id" in updates:
        aid = re.sub(r"[^0-9]", "", str(updates["asset_id"] or ""))[:24]
        target["asset_id"] = aid
        # Auto-enable Lupita / new page if owner just pasted a valid asset_id!
        if aid and len(aid) >= 8 and "enabled" not in updates:
            target["enabled"] = True
    if "page_id" in updates:
        target["page_id"] = re.sub(r"[^0-9]", "", str(updates["page_id"] or ""))[:24]
    if "bio_link" in updates and str(updates["bio_link"]).strip():
        target["bio_link"] = str(updates["bio_link"]).strip()[:140]
    if "dm_link" in updates and str(updates["dm_link"]).strip():
        target["dm_link"] = str(updates["dm_link"]).strip()[:140]
    if "voice_style" in updates and updates["voice_style"] is not None:
        target["voice_style"] = str(updates["voice_style"]).strip()[:240]
    if "audience" in updates and updates["audience"] is not None:
        target["audience"] = str(updates["audience"]).strip()[:240]
    if "language" in updates and str(updates["language"]).strip():
        target["language"] = str(updates["language"]).strip()[:20]
    if "dm_paused" in updates and updates["dm_paused"] is not None:
        target["dm_paused"] = bool(updates["dm_paused"])
    if "comments_paused" in updates and updates["comments_paused"] is not None:
        target["comments_paused"] = bool(updates["comments_paused"])
    if "manychat_managed" in updates and updates["manychat_managed"] is not None:
        target["manychat_managed"] = bool(updates["manychat_managed"])
    if "manychat_yield_mode" in updates and updates["manychat_yield_mode"] is not None:
        ym = str(updates["manychat_yield_mode"]).strip().lower()
        if ym in ("c2dm_only", "full"):
            target["manychat_yield_mode"] = ym
    if "persona_asset" in updates and str(updates["persona_asset"]).strip():
        target["persona_asset"] = str(updates["persona_asset"]).strip()[:80]
    if "env_asset" in updates and updates["env_asset"] is not None:
        ea = str(updates["env_asset"]).strip()[:80]
        if ea:
            owner = _other_persona_assets_for(pk, pages).get(ea.lower())
            if owner:
                return {"ok": False, "error": f"Cross-persona env_asset leak blocked: '{ea}' belongs to '{owner}', not '{pk}'"}
        target["env_asset"] = ea
    if "flow_project_url" in updates:
        new_furl = str(updates.get("flow_project_url") or "").strip()[:240]
        new_pid = extract_flow_project_id(new_furl)
        if new_furl and not new_pid:
            return {"ok": False, "error": f"Invalid flow_project_url '{new_furl}' (expected flow.google.com/.../project/<id>)"}
        if new_pid:
            for other in pages:
                opk = str(other.get("page_key") or "").strip().lower()
                if opk != pk and extract_flow_project_id(str(other.get("flow_project_url") or "")) == new_pid:
                    return {
                        "ok": False,
                        "error": f"Flow project isolation violation: project '{new_pid}' is already assigned to '{opk}'",
                    }
        target["flow_project_url"] = new_furl
    if "flow_project_name" in updates and str(updates.get("flow_project_name") or "").strip():
        target["flow_project_name"] = str(updates["flow_project_name"]).strip()[:80]
    if "flow_assets" in updates and isinstance(updates["flow_assets"], list):
        clean_assets = list(dict.fromkeys(str(a).strip()[:120] for a in updates["flow_assets"] if str(a).strip()))
        other_personas = _other_persona_assets_for(pk, pages)
        for a in clean_assets:
            owner = other_personas.get(a.lower())
            if owner:
                return {
                    "ok": False,
                    "error": f"Cross-persona asset leak blocked: '{a}' belongs to '{owner}', not '{pk}'",
                }
        if clean_assets:
            target["flow_assets"] = clean_assets
    if "flow_assets_synced" in updates and isinstance(updates["flow_assets_synced"], list):
        target["flow_assets_synced"] = list(
            dict.fromkeys(str(a).strip()[:120] for a in updates["flow_assets_synced"] if str(a).strip())
        )
    if "flow_setting_anchor" in updates and updates["flow_setting_anchor"] is not None:
        target["flow_setting_anchor"] = str(updates["flow_setting_anchor"]).strip()[:240]
    if "flow_wardrobe_anchor" in updates and updates["flow_wardrobe_anchor"] is not None:
        target["flow_wardrobe_anchor"] = str(updates["flow_wardrobe_anchor"]).strip()[:200]
    if "mode" in updates and str(updates["mode"]) in ("exploit", "crazy_lab"):
        target["mode"] = str(updates["mode"])
    if "enabled" in updates:
        want_on = bool(updates["enabled"])
        if want_on and not re.fullmatch(r"\d{8,24}", str(target.get("asset_id") or "")):
            return {"ok": False, "error": f"Set Facebook Business Suite asset_id for '{target['page_name']}' before enabling live automation"}
        target["enabled"] = want_on

    if "experiment_arm" in updates:
        arm_val = str(updates.get("experiment_arm") or "").strip().lower()[:24]
        if arm_val in ("", "control", "moderate", "aggressive", "protected"):
            target["experiment_arm"] = arm_val
    if "daily_life_ratio" in updates and updates["daily_life_ratio"] is not None:
        try:
            target["daily_life_ratio"] = round(max(0.0, min(1.0, float(updates["daily_life_ratio"]))), 2)
        except Exception:
            pass

    max_reel_hi = 12 if str(target.get("experiment_arm") or "").lower() == "aggressive" else 6
    clamp_fields: dict[str, tuple[int, int]] = {
        "daily_reel_cap": (1, max_reel_hi),
        "daily_credit_cap": (0, 5000),
        "takes_per_reel": (1, 4),
        "dm_hr_cap": (2, 25),
        "dm_day_cap": (10, 200),
        "c2dm_hr_cap": (1, 15),
        "c2dm_day_cap": (5, 120),
        "public_hr_cap": (2, 30),
        "public_day_cap": (10, 250),
    }
    for field, (lo, hi) in clamp_fields.items():
        if field in updates and updates[field] is not None:
            target[field] = max(lo, min(hi, int(updates[field])))

    if "auto_ramp_enabled" in updates:
        ramp_on = bool(updates["auto_ramp_enabled"])
        target["auto_ramp_enabled"] = ramp_on
        if ramp_on and not target.get("warmup_started_at"):
            target["warmup_started_at"] = time.time()

    if (
        target.get("enabled")
        and not was_enabled
        and target.get("auto_ramp_enabled")
        and not target.get("warmup_started_at")
    ):
        target["warmup_started_at"] = time.time()

    target["limits_v28_migrated"] = True
    target["updated_at"] = time.time()

    save_pages(pages, pages_file)
    return {"ok": True, "page": copy.deepcopy(target), "pages": pages}


def update_page_fields(page_key: str, updates: dict[str, Any], pages_file: Path | None = None) -> dict[str, Any]:
    """Alias for update_page supporting all editable page profile & quota fields."""
    return update_page(page_key, updates, pages_file=pages_file)


def create_page(payload: dict[str, Any], pages_file: Path | None = None) -> dict[str, Any]:
    """Validate and create a new managed Facebook Page entry in pages_registry."""
    if not isinstance(payload, dict):
        return {"ok": False, "error": "Invalid payload"}
    raw_name = str(payload.get("page_name") or "").strip()[:60]
    raw_key = str(payload.get("page_key") or "").strip() or raw_name
    pk = re.sub(r"[^a-z0-9_]+", "_", raw_key.lower()).strip("_")[:24]
    if not pk or not re.fullmatch(r"[a-z0-9_]{1,24}", pk):
        return {"ok": False, "error": "page_key is required (lowercase a-z, 0-9, _)"}
    if not raw_name:
        return {"ok": False, "error": "page_name is required"}

    pages = load_pages(pages_file)
    if any(str(pg.get("page_key") or "").strip().lower() == pk for pg in pages):
        return {"ok": False, "error": f"Page '{pk}' already exists"}

    asset_id = re.sub(r"[^0-9]", "", str(payload.get("asset_id") or ""))[:24]
    page_id = re.sub(r"[^0-9]", "", str(payload.get("page_id") or ""))[:24]
    bio_link = str(payload.get("bio_link") or "").strip()[:140]
    dm_link = str(payload.get("dm_link") or "").strip()[:140] or bio_link
    voice_style = str(payload.get("voice_style") or "").strip()[:240]
    audience = str(payload.get("audience") or "").strip()[:240]
    mode = str(payload.get("mode") or "exploit").strip()
    if mode not in ("exploit", "crazy_lab"):
        mode = "exploit"
    exp_arm = str(payload.get("experiment_arm") or "").strip().lower()[:24]
    max_reel_hi = 12 if exp_arm == "aggressive" else 6
    try:
        daily_reel_cap = max(1, min(max_reel_hi, int(payload.get("daily_reel_cap") or 2)))
    except Exception:
        daily_reel_cap = 2
    enabled = bool(payload.get("enabled", True))
    now = time.time()

    new_pg: dict[str, Any] = {
        "page_key": pk,
        "page_name": raw_name,
        "asset_id": asset_id,
        "page_id": page_id,
        "bio_link": bio_link,
        "dm_link": dm_link,
        "dm_paused": bool(payload.get("dm_paused", False)),
        "comments_paused": bool(payload.get("comments_paused", False)),
        "manychat_managed": bool(payload.get("manychat_managed", False)),
        "manychat_yield_mode": (
            str(payload.get("manychat_yield_mode") or "c2dm_only").strip().lower()
            if str(payload.get("manychat_yield_mode") or "c2dm_only").strip().lower() in ("c2dm_only", "full")
            else "c2dm_only"
        ),
        "language": str(payload.get("language") or "es-US").strip()[:20] or "es-US",
        "audience": audience,
        "mode": mode,
        "enabled": enabled,
        "persona_asset": str(payload.get("persona_asset") or "").strip()[:80],
        "flow_project_url": str(payload.get("flow_project_url") or "").strip()[:240],
        "flow_project_name": str(payload.get("flow_project_name") or f"Rootation · {raw_name}").strip()[:80],
        "flow_assets": list(payload["flow_assets"]) if isinstance(payload.get("flow_assets"), list) else [],
        "flow_assets_synced": [],
        "flow_setting_anchor": str(payload.get("flow_setting_anchor") or "").strip()[:240],
        "flow_wardrobe_anchor": str(payload.get("flow_wardrobe_anchor") or "").strip()[:200],
        "voice_style": voice_style,
        "daily_reel_cap": daily_reel_cap,
        "limits_v28_migrated": True,
        "created_at": now,
        "updated_at": now,
    }
    new_pid = extract_flow_project_id(new_pg["flow_project_url"])
    if new_pg["flow_project_url"] and not new_pid:
        return {"ok": False, "error": "Invalid flow_project_url (expected flow.google.com/.../project/<id>)"}
    if new_pid:
        for other in pages:
            opk = str(other.get("page_key") or "").strip().lower()
            if extract_flow_project_id(str(other.get("flow_project_url") or "")) == new_pid:
                return {"ok": False, "error": f"Flow project isolation violation: project '{new_pid}' already belongs to '{opk}'"}
    _backfill_page_v28(new_pg)
    pages.append(new_pg)
    save_pages(pages, pages_file)
    return {"ok": True, "page": copy.deepcopy(new_pg), "pages": pages}


def set_page_block_pause(
    page_key: str,
    block: str,
    paused: bool,
    pages_file: Path | None = None,
    *,
    reason: str = "",
    actor: str = "operator",
) -> dict[str, Any]:
    """Pause or resume automation loops ('dm', 'comments', 'both', 'publish', 'autopilot', or 'all') for a single page."""
    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or "").strip().lower())[:24]
    blk = (block or "").strip().lower()
    if blk not in ("dm", "comments", "both", "publish", "autopilot", "all"):
        return {
            "ok": False,
            "error": f"Invalid block '{block}' (expected dm, comments, both, publish, autopilot, or all)",
        }
    if not pk:
        return {"ok": False, "error": "page_key is required"}
    pages = load_pages(pages_file)
    target = next((pg for pg in pages if pg.get("page_key") == pk), None)
    if target is None:
        return {"ok": False, "error": f"Unknown page_key '{pk}'"}

    val = bool(paused)
    now = time.time()
    if blk in ("dm", "both", "all"):
        target["dm_paused"] = val
    if blk in ("comments", "both", "all"):
        target["comments_paused"] = val
    if blk in ("publish", "all"):
        target["publish_paused"] = val
    if blk in ("autopilot", "all"):
        target["autopilot_paused"] = val
    if blk == "all":
        target["qa_frozen"] = val
        target["qa_freeze_reason"] = str(reason or "").strip()[:240] if val else ""
        target["qa_freeze_at"] = now if val else 0.0
        target["qa_freeze_by"] = str(actor or "operator").strip()[:60] if val else ""
    elif not val and target.get("qa_frozen"):
        # Resuming any individual loop clears the atomic qa_frozen lock so that loop can run
        target["qa_frozen"] = False
        target["qa_freeze_reason"] = ""
    target["updated_at"] = now
    save_pages(pages, pages_file)
    return {"ok": True, "page": copy.deepcopy(target), "pages": pages}


def freeze_page_all_loops(
    page_key: str,
    *,
    frozen: bool = True,
    reason: str = "",
    actor: str = "qa_operator",
    pages_file: Path | None = None,
) -> dict[str, Any]:
    """Atomically freeze or unfreeze all 4 automation loops (dm, comments, publish, autopilot) for a single page."""
    return set_page_block_pause(
        page_key,
        "all",
        bool(frozen),
        pages_file=pages_file,
        reason=reason,
        actor=actor,
    )


def is_page_frozen(
    page_key: str,
    pages_file: Path | None = None,
) -> bool:
    """Return True if the page is atomically frozen across all loops."""
    pk = (page_key or "").strip().lower()
    pages = load_pages(pages_file)
    pg = next((p for p in pages if str(p.get("page_key") or "").strip().lower() == pk), None)
    if pg is None:
        return False
    return bool(pg.get("qa_frozen", False))


def is_page_block_paused(
    page_key: str,
    block: str,
    pages_file: Path | None = None,
) -> bool:
    """Return True if the specified automation block ('dm', 'comments', 'both', 'publish', 'autopilot', or 'all') is paused."""
    pk = (page_key or "").strip().lower()
    blk = (block or "").strip().lower()
    pages = load_pages(pages_file)
    pg = next((p for p in pages if str(p.get("page_key") or "").strip().lower() == pk), None)
    if pg is None:
        return False
    if bool(pg.get("qa_frozen", False)):
        return True
    if blk == "dm":
        return bool(pg.get("dm_paused", False))
    if blk in ("comments", "comment", "c2dm", "public_comment"):
        return bool(pg.get("comments_paused", False))
    if blk in ("publish", "publisher", "reels"):
        return bool(pg.get("publish_paused", False))
    if blk in ("autopilot", "factory", "strategy"):
        return bool(pg.get("autopilot_paused", False))
    if blk == "both":
        return bool(pg.get("dm_paused", False)) and bool(pg.get("comments_paused", False))
    if blk == "all":
        return (
            bool(pg.get("dm_paused", False))
            and bool(pg.get("comments_paused", False))
            and bool(pg.get("publish_paused", False))
            and bool(pg.get("autopilot_paused", False))
        )
    return False


def is_manychat_managed(
    page_key_or_asset_id: str,
    pages_file: Path | None = None,
) -> bool:
    """Return True if a page is configured as ManyChat-managed (auto-DM/C2DM yield)."""
    key = (page_key_or_asset_id or "").strip().lower()
    if not key:
        return False
    pages = load_pages(pages_file)
    for pg in pages:
        if not isinstance(pg, dict):
            continue
        pk = str(pg.get("page_key") or "").strip().lower()
        aid = str(pg.get("asset_id") or "").strip().lower()
        if key == pk or (aid and key == aid):
            return bool(pg.get("manychat_managed", False))
    return False


def infer_page_key_from_filename(filename: str) -> str:
    low = (filename or "").lower()
    if "carlos" in low:
        return "carlos"
    if "lupita" in low or "abuela" in low or "lab_" in low:
        return "lupita"
    if "maya" in low:
        return "maya"
    return "sofia"
