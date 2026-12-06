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
        "language": "es-US",
        "audience": "US Hispanic Women 45+ (warm friend tone)",
        "mode": "exploit",
        "enabled": True,
        "persona_asset": "02_Persona_Sofia_ES.jpg",
        "voice_style": "Warm, empathetic 48yo US Hispanic friend ('Amiga'), Miami/US Spanish",
        "daily_reel_cap": 2,
    },
    {
        "page_key": "carlos",
        "page_name": "Carlos Rutina Real",
        "asset_id": "1503088536215663",
        "page_id": "61597305954368",
        "bio_link": "https://linktwin.co/slgfhg",
        "language": "es-US",
        "audience": "US Hispanic Men 45+ (Costco/Walmart receipt checker)",
        "mode": "exploit",
        "enabled": True,
        "persona_asset": "03_Persona_Carlos_ES.jpg",
        "voice_style": "Down-to-earth 50yo US Hispanic dad/buddy ('Compa'), Mexican-American US Spanish",
        "daily_reel_cap": 1,
    },
    {
        "page_key": "lupita",
        "page_name": "Doña Lupita Sin Filtro",
        "asset_id": "",
        "page_id": "",
        "bio_link": "https://linktwin.co/zrpgtq",
        "language": "es-US",
        "audience": "Viral Crazy Lab — 67yo Unfiltered Abuelita (all wild formats -> graduate winners)",
        "mode": "crazy_lab",
        "enabled": False,
        "persona_asset": "05_Persona_Lupita_ES.jpg",
        "voice_style": "Fiery, hilarious, brutally honest 67yo Mexican-American abuelita ('Mija'/'Hijo'), telenovela drama, zero filter",
        "daily_reel_cap": 2,
    },
]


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


def load_pages(pages_file: Path | None = None) -> list[dict[str, Any]]:
    p = pages_file or PAGES_FILE
    items = _read_json(p, None)
    if not isinstance(items, list) or not items:
        items = [dict(x) for x in DEFAULT_PAGES]
        _write_json(p, items)
        return items
    # Ensure all default pages exist if upgrading from an older list
    existing_keys = {x.get("page_key") for x in items if isinstance(x, dict)}
    changed = False
    for dp in DEFAULT_PAGES:
        if dp["page_key"] not in existing_keys:
            items.append(dict(dp))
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
            return dict(pg)
    return dict(pages[0])


def get_active_pages(pages_file: Path | None = None) -> list[dict[str, Any]]:
    """Return all enabled pages that have a valid numeric Meta Business Suite asset_id."""
    pages = load_pages(pages_file)
    active = [
        dict(pg)
        for pg in pages
        if pg.get("enabled") and re.fullmatch(r"\d{8,24}", str(pg.get("asset_id") or "").strip())
    ]
    if not active:
        return [dict(pages[0])]
    return active


def update_page(page_key: str, updates: dict[str, Any], pages_file: Path | None = None) -> dict[str, Any]:
    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or "").strip().lower())[:24]
    if not pk:
        return {"ok": False, "error": "page_key is required"}
    pages = load_pages(pages_file)
    target = next((pg for pg in pages if pg.get("page_key") == pk), None)
    if target is None:
        return {"ok": False, "error": f"Unknown page_key '{pk}'"}

    if "page_name" in updates and str(updates["page_name"]).strip():
        target["page_name"] = str(updates["page_name"]).strip()[:60]
    if "asset_id" in updates:
        aid = re.sub(r"[^0-9]", "", str(updates["asset_id"] or ""))[:24]
        target["asset_id"] = aid
        # Auto-enable Lupita / new page if owner just pasted a valid asset_id!
        if aid and len(aid) >= 8 and "enabled" not in updates:
            target["enabled"] = True
    if "bio_link" in updates and str(updates["bio_link"]).strip():
        target["bio_link"] = str(updates["bio_link"]).strip()[:140]
    if "persona_asset" in updates and str(updates["persona_asset"]).strip():
        target["persona_asset"] = str(updates["persona_asset"]).strip()[:80]
    if "mode" in updates and str(updates["mode"]) in ("exploit", "crazy_lab"):
        target["mode"] = str(updates["mode"])
    if "enabled" in updates:
        want_on = bool(updates["enabled"])
        if want_on and not re.fullmatch(r"\d{8,24}", str(target.get("asset_id") or "")):
            return {"ok": False, "error": f"Set Facebook Business Suite asset_id for '{target['page_name']}' before enabling live automation"}
        target["enabled"] = want_on
    if "daily_reel_cap" in updates:
        target["daily_reel_cap"] = max(1, min(3, int(updates["daily_reel_cap"])))
    target["updated_at"] = time.time()

    save_pages(pages, pages_file)
    return {"ok": True, "page": dict(target), "pages": pages}


def infer_page_key_from_filename(filename: str) -> str:
    low = (filename or "").lower()
    if "carlos" in low:
        return "carlos"
    if "lupita" in low or "abuela" in low or "lab_" in low:
        return "lupita"
    if "maya" in low:
        return "maya"
    return "sofia"
