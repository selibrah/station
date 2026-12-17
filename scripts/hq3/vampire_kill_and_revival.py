#!/usr/bin/env python3
"""HQ-3 Vampire Kill-Switch (Carlos) & 7/9 Zero-US-Click Page Revival Engine.

Tier-0 deterministic actuator ($0.00 cash, zero external network fetches, zero clipboard).
Reads live telemetry from:
  - fleet-performance-viewer/data/duckdb_waterfall_report.json
  - scripts/company_os_gate.py (JSON evaluation)
  - scratch/hq1_daily_scorecard.json (per-page Click->ATC Lens metrics)
  - local Block 7 schedule snapshots (read-only)

Actions:
  1. Mechanically flags vampire pages (Click->ATC < 5.0% with high clicks/spend —
     specifically Carlos at 3.14% ATC) and emits an executable throttle + hook-replacement
     plan while preserving existing live scheduled posts unless explicitly killed.
  2. Partitions the 7/9 zero-US-click pages:
       - Explicitly holds `marisol` FROZEN (0 new AI Reels; protects ab_es_pdp_marisol_20261214
         until FB Step 2/3 review clears).
       - Generates 6 concrete Sofia Bio-First Product-Intent x Mathis (1 Winning Body x 3 2s Pre-Hooks)
         revival bead payloads for (`elena`, `hector`, `lupita`, `denise`, `grace`, `ray`).
  3. Defaults to dry-run export (`scratch/lauren_tan_upgrade/page_revival_beads.json`) with ZERO
     mutation of `data/station_beads.jsonl` (optional refinery-locked enqueue helper available
     for isolated callers via `scripts/station_refinery.py`).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import (
    ACTIVE_FB_PAGES,
    MOROCCO_DEV_CLICKS_LOCK,
    P1_PAGES,
    P2_PAGES,
    P4_PAGES,
    REPO_ROOT,
    RETIRED_PERSONAS,
    check_morocco_dev_clicks_lock,
    read_json,
)

VAMPIRE_ATC_THRESHOLD_PCT = 5.0
VAMPIRE_MIN_CLICKS = 50
MIN_MATURE_AGE_HOURS = 48.0
ORDERS_ATTRIBUTION_LAG_HOURS = 48
FORENSIC_STALE_MAX_HOURS = 24.0
PROTECTED_MARISOL_EXPERIMENT = "ab_es_pdp_marisol_20261214"
FROZEN_ZERO_CLICK_PAGES: frozenset[str] = frozenset({"marisol"})
BIO_VS_DM_PRIOR: dict[str, float] = {"bio_share_pct": 97.4, "dm_share_pct": 2.56}
LOCKED_YT_HANDLE = "@SofiaBienestarUS"

# Persona-tailored Sofia Bio-First Product-Intent x Mathis (1 Winning Body x 3 2s Pre-Hooks)
# Strictly 100% gender-neutral ES for ES pages; zero medical/weight-loss claims; zero DM bait.
REVIVAL_BLUEPRINTS: dict[str, dict[str, Any]] = {
    "elena": {
        "language": "es",
        "phone": "P2",
        "device_key": "phone2",
        "is_partner_50_50": False,
        "setting": "Hospital break room / shift check-in (US Hispanic audience)",
        "winning_body": {
            "body_id": "sofia_bio_first_es_body_v1",
            "duration_s": 12.0,
            "jar_ref": "plans/flow_refs/01_Rootation_Jar_Official.jpg",
            "product_visible_s": "0.0-12.0",
            "spoken_brand_literal": "Rootation",
            "core_script": (
                "En lugar de terminar el turno buscando dulces en la máquina, ahora mantengo mi rutina simple "
                "de 2 gomitas cero azúcar de Rootation con berberina, canela de Ceilán y vinagre de manzana "
                "antes de la comida fuerte. Encuéntralas en Amazon EE. UU. como Rootation Berberine Gummies "
                "o toca el enlace azul en mi bio."
            ),
            "cta_mode": "BIO_150_FIRST_PLUS_AMAZON_US_SEARCH",
            "caption_safe_zone_y_bottom_max": 0.76,
            "hashtags": ["#ad", "#Rootation", "#BienestarUSA"],
        },
        "pre_hooks": [
            {
                "hook_id": "elena_h1_shift_vending_2s",
                "duration_s": 2.0,
                "visual_action": "Elena holds red Rootation jar beside hospital break-room vending machine and shakes head smiling",
                "spoken_line": "3 PM en turno largo y la máquina de dulces llamando...",
                "on_screen_text": "3 PM EN TURNO LARGO 🇺🇸",
                "intent_angle": "shift_afternoon_craving_product_first",
            },
            {
                "hook_id": "elena_h2_bag_check_2s",
                "duration_s": 2.0,
                "visual_action": "Close-up pulling physical Rootation jar out of scrub tote next to water bottle",
                "spoken_line": "Lo único que sí llevo en la bolsa cada turno en EE. UU.",
                "on_screen_text": "MI RUTINA EN EL TURNO 🍓",
                "intent_angle": "daily_ritual_social_proof",
            },
            {
                "hook_id": "elena_h3_no_bitter_pills_2s",
                "duration_s": 2.0,
                "visual_action": "Side-by-side pushing away bulky capsule bottle and tapping Rootation gummy jar lid",
                "spoken_line": "¿Cápsulas gigantes y amargas en el trabajo? Mejor 2 gomitas cero azúcar.",
                "on_screen_text": "CERO AZÚCAR · SIN CÁPSULAS",
                "intent_angle": "format_upgrade_gummy_vs_capsule",
            },
        ],
    },
    "hector": {
        "language": "es",
        "phone": "P2",
        "device_key": "phone2",
        "is_partner_50_50": False,
        "setting": "Delivery van cab / lunch stop (US Hispanic audience)",
        "winning_body": {
            "body_id": "sofia_bio_first_es_body_v1",
            "duration_s": 12.0,
            "jar_ref": "plans/flow_refs/01_Rootation_Jar_Official.jpg",
            "product_visible_s": "0.0-12.0",
            "spoken_brand_literal": "Rootation",
            "core_script": (
                "En ruta por EE. UU. es fácil caer en snacks dulces de gasolinera después de comer. "
                "Por eso llevo este frasco rojo de Rootation: 2 gomitas cero azúcar con berberina, canela de Ceilán "
                "y vinagre de manzana antes del almuerzo. Búscalas en Amazon EE. UU. como Rootation Berberine Gummies "
                "o toca el enlace azul en mi perfil."
            ),
            "cta_mode": "BIO_150_FIRST_PLUS_AMAZON_US_SEARCH",
            "caption_safe_zone_y_bottom_max": 0.76,
            "hashtags": ["#ad", "#Rootation", "#RutinaUSA"],
        },
        "pre_hooks": [
            {
                "hook_id": "hector_h1_gas_station_2s",
                "duration_s": 2.0,
                "visual_action": "Hector sets red Rootation jar on van dashboard looking past gas-station pastry bag",
                "spoken_line": "Parada de ruta en EE. UU. y el antojo dulce pega fuerte...",
                "on_screen_text": "EN RUTA SIN ANTOJOS 🇺🇸",
                "intent_angle": "on_the_road_craving_interrupt",
            },
            {
                "hook_id": "hector_h2_lunchbox_upgrade_2s",
                "duration_s": 2.0,
                "visual_action": "Opening lunch cooler to reveal red Rootation jar right beside meal container",
                "spoken_line": "Antes de abrir la lonchera, siempre van estas 2 gomitas cero azúcar.",
                "on_screen_text": "2 GOMITAS ANTES DE COMER",
                "intent_angle": "pre_meal_trigger_habit",
            },
            {
                "hook_id": "hector_h3_one_jar_vs_four_2s",
                "duration_s": 2.0,
                "visual_action": "Holding single red Rootation jar cleanly in frame in daylight van cab",
                "spoken_line": "Berberina, canela de Ceilán y vinagre de manzana en un solo frasco.",
                "on_screen_text": "1 FRASCO · CERO AZÚCAR",
                "intent_angle": "ingredient_stack_value",
            },
        ],
    },
    "lupita": {
        "language": "es",
        "phone": "P1",
        "device_key": "phone1",
        "is_partner_50_50": False,
        "setting": "Home kitchen counter / evening pan dulce moment (US Hispanic audience)",
        "winning_body": {
            "body_id": "sofia_bio_first_es_body_v1",
            "duration_s": 12.0,
            "jar_ref": "plans/flow_refs/01_Rootation_Jar_Official.jpg",
            "product_visible_s": "0.0-12.0",
            "spoken_brand_literal": "Rootation",
            "core_script": (
                "Sin historias complicadas ni cuatro botes caros en la alacena: 2 gomitas cero azúcar de Rootation "
                "con berberina, canela de Ceilán y vinagre de manzana antes de la cena y listo. "
                "En Amazon EE. UU. aparecen como Rootation Berberine Gummies o en el enlace azul de mi bio."
            ),
            "cta_mode": "BIO_150_FIRST_PLUS_AMAZON_US_SEARCH",
            "caption_safe_zone_y_bottom_max": 0.76,
            "hashtags": ["#ad", "#Rootation", "#BienestarUSA"],
        },
        "pre_hooks": [
            {
                "hook_id": "lupita_h1_four_bottles_2s",
                "duration_s": 2.0,
                "visual_action": "Lupita slides clutter aside and places the single red Rootation jar front-and-center",
                "spoken_line": "¿Para qué llenar la cocina de cuatro frascos si con uno basta?",
                "on_screen_text": "1 SOLO FRASCO EN CASA 🇺🇸",
                "intent_angle": "no_nonsense_cost_consolidation",
            },
            {
                "hook_id": "lupita_h2_pan_dulce_table_2s",
                "duration_s": 2.0,
                "visual_action": "Kitchen counter with pan dulce plate in background, red Rootation jar sharp in foreground",
                "spoken_line": "Pasé tres veces frente al pan dulce hoy y ni se me antojó.",
                "on_screen_text": "SIN ANTOJOS EN LA NOCHE",
                "intent_angle": "sofia_proven_3x_pass_pattern",
            },
            {
                "hook_id": "lupita_h3_label_check_2s",
                "duration_s": 2.0,
                "visual_action": "Lupita tilts red Rootation jar toward camera pointing clearly at Rootation front label",
                "spoken_line": "Cuando reviso etiquetas en Amazon EE. UU., busco cero azúcar de verdad.",
                "on_screen_text": "0g AZÚCAR · AMAZON EE. UU.",
                "intent_angle": "label_skeptic_trust_builder",
            },
        ],
    },
    "denise": {
        "language": "en",
        "phone": "P4",
        "device_key": "phone4",
        "is_partner_50_50": True,
        "setting": "Nurse / office shift check-in desk (US English audience)",
        "winning_body": {
            "body_id": "sofia_bio_first_en_body_v1",
            "duration_s": 12.0,
            "jar_ref": "plans/flow_refs/01_Rootation_Jar_Official.jpg",
            "product_visible_s": "0.0-12.0",
            "spoken_brand_literal": "Rootation",
            "core_script": (
                "Instead of raiding the break-room snacks at 3 PM, I stick to two zero-sugar Rootation gummies "
                "with berberine, Ceylon cinnamon, and apple cider vinegar right before my biggest meal. "
                "Search Rootation Berberine Gummies on Amazon US or tap the blue link in my bio."
            ),
            "cta_mode": "BIO_150_FIRST_PLUS_AMAZON_US_SEARCH",
            "caption_safe_zone_y_bottom_max": 0.76,
            "hashtags": ["#ad", "#Rootation", "#BerberineGummies"],
        },
        "pre_hooks": [
            {
                "hook_id": "denise_h1_3pm_breakroom_2s",
                "duration_s": 2.0,
                "visual_action": "Denise holds red Rootation jar cleanly beside coffee mug during afternoon shift check-in",
                "spoken_line": "If 3 PM snacks keep wrecking your afternoon routine, watch this.",
                "on_screen_text": "3 PM BREAK-ROOM FIX 🇺🇸",
                "intent_angle": "afternoon_craving_interrupt",
            },
            {
                "hook_id": "denise_h2_ditch_chalky_pills_2s",
                "duration_s": 2.0,
                "visual_action": "Tapping red Rootation jar lid next to unopened oversized supplement bottle",
                "spoken_line": "I quit bitter berberine capsules the day I tried these zero-sugar gummies.",
                "on_screen_text": "NO MORE BITTER PILLS",
                "intent_angle": "capsule_fatigue_switch",
            },
            {
                "hook_id": "denise_h3_amazon_stack_2s",
                "duration_s": 2.0,
                "visual_action": "Close-up of red Rootation jar showing berry gummies and clean front label",
                "spoken_line": "Berberine, Ceylon cinnamon, and ACV in one zero-sugar gummy jar.",
                "on_screen_text": "3-IN-1 ZERO SUGAR JAR",
                "intent_angle": "product_intent_ingredient_hook",
            },
        ],
    },
    "grace": {
        "language": "en",
        "phone": "P4",
        "device_key": "phone4",
        "is_partner_50_50": True,
        "setting": "Kitchen table unfiltered talk (US English audience)",
        "winning_body": {
            "body_id": "sofia_bio_first_en_body_v1",
            "duration_s": 12.0,
            "jar_ref": "plans/flow_refs/01_Rootation_Jar_Official.jpg",
            "product_visible_s": "0.0-12.0",
            "spoken_brand_literal": "Rootation",
            "core_script": (
                "No four overpriced bottles cluttering my pantry — just two zero-sugar Rootation gummies "
                "with berberine, Ceylon cinnamon, and apple cider vinegar before dinner. "
                "Find Rootation Berberine Gummies on Amazon US or tap the blue link in my bio."
            ),
            "cta_mode": "BIO_150_FIRST_PLUS_AMAZON_US_SEARCH",
            "caption_safe_zone_y_bottom_max": 0.76,
            "hashtags": ["#ad", "#Rootation", "#BerberineGummies"],
        },
        "pre_hooks": [
            {
                "hook_id": "grace_h1_pantry_night_2s",
                "duration_s": 2.0,
                "visual_action": "Grace holds red Rootation jar in bright evening kitchen with pantry door closed behind her",
                "spoken_line": "Walked past the pantry cookies three times tonight without grabbing one.",
                "on_screen_text": "NO 9 PM PANTRY RAIDS",
                "intent_angle": "sofia_proven_3x_pass_pattern",
            },
            {
                "hook_id": "grace_h2_overpriced_bottles_2s",
                "duration_s": 2.0,
                "visual_action": "Grace pushes clutter aside and places red Rootation jar squarely in frame",
                "spoken_line": "Stop buying four separate supplement jars when one zero-sugar jar covers it.",
                "on_screen_text": "1 JAR INSTEAD OF 4",
                "intent_angle": "value_consolidation_skeptic",
            },
            {
                "hook_id": "grace_h3_taste_test_2s",
                "duration_s": 2.0,
                "visual_action": "Unscrewing red Rootation jar cap and showing berry-flavored gummy up close",
                "spoken_line": "Zero sugar berry gummies that actually taste good before dinner.",
                "on_screen_text": "ZERO SUGAR BERRY ROUTINE",
                "intent_angle": "sensory_product_intent",
            },
        ],
    },
    "ray": {
        "language": "en",
        "phone": "P4",
        "device_key": "phone4",
        "is_partner_50_50": True,
        "setting": "Workshop / garage workbench break (US English audience)",
        "winning_body": {
            "body_id": "sofia_bio_first_en_body_v1",
            "duration_s": 12.0,
            "jar_ref": "plans/flow_refs/01_Rootation_Jar_Official.jpg",
            "product_visible_s": "0.0-12.0",
            "spoken_brand_literal": "Rootation",
            "core_script": (
                "Long days in the shop used to mean heavy snacks right after lunch. "
                "Now I keep one jar of Rootation on the bench: two zero-sugar gummies with berberine, "
                "Ceylon cinnamon, and apple cider vinegar before my main meal. "
                "Search Rootation Berberine Gummies on Amazon US or tap the blue link in my bio."
            ),
            "cta_mode": "BIO_150_FIRST_PLUS_AMAZON_US_SEARCH",
            "caption_safe_zone_y_bottom_max": 0.76,
            "hashtags": ["#ad", "#Rootation", "#ShopRoutine"],
        },
        "pre_hooks": [
            {
                "hook_id": "ray_h1_workbench_jar_2s",
                "duration_s": 2.0,
                "visual_action": "Ray sets red Rootation jar on clean shop workbench beside insulated thermos",
                "spoken_line": "Everybody in the shop keeps asking what this red jar on my bench is.",
                "on_screen_text": "WHAT'S IN THE RED JAR?",
                "intent_angle": "curiosity_product_first",
            },
            {
                "hook_id": "ray_h2_post_lunch_slump_2s",
                "duration_s": 2.0,
                "visual_action": "Ray holds two berry gummies above open Rootation jar before lunch break",
                "spoken_line": "Two zero-sugar gummies before lunch changed my afternoon shop routine.",
                "on_screen_text": "BEFORE-LUNCH SHOP HABIT",
                "intent_angle": "pre_meal_routine_clarity",
            },
            {
                "hook_id": "ray_h3_no_nonsense_stack_2s",
                "duration_s": 2.0,
                "visual_action": "Clear front-label view of red Rootation jar in natural garage doorway light",
                "spoken_line": "Zero sugar, no giant pills — berberine, cinnamon, and ACV in one jar.",
                "on_screen_text": "SIMPLE 2-GUMMY STACK",
                "intent_angle": "direct_ingredient_intent",
            },
        ],
    },
}


def _load_company_os_snapshot(repo_root: Path, company_os_override: dict[str, Any] | None = None) -> dict[str, Any]:
    if company_os_override is not None:
        return company_os_override
    from scripts.company_os_gate import evaluate_company_os

    return evaluate_company_os(repo_root)


def _compute_forensic_snapshot_staleness(
    forensic: dict[str, Any],
    forensic_path: Path,
    *,
    loaded_from_disk: bool,
    now_ts: float,
) -> tuple[float | None, bool]:
    """Surface age (hours) & staleness flag when reading plans/m43b_carlos_forensic_data.json."""
    ts: float | None = None
    for key in ("generated_at_utc", "captured_at_utc", "ts_utc"):
        raw = forensic.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                ts = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
                break
            except ValueError:
                pass
    if ts is None:
        nc = forensic.get("nexus_cache") or {}
        for key in ("nexus_updated_ts", "updated_ts", "linktwin_updated_ts"):
            val = nc.get(key)
            if isinstance(val, (int, float)) and float(val) > 0:
                ts = float(val)
                break
    if ts is None and loaded_from_disk and forensic_path.is_file():
        ts = float(forensic_path.stat().st_mtime)
    if ts is None:
        return None, False
    age_h = round(max(0.0, (now_ts - ts) / 3600.0), 2)
    return age_h, age_h > FORENSIC_STALE_MAX_HOURS


def _extract_cohort_age_hours(a_row: dict[str, Any], p_row: dict[str, Any] | None = None) -> float | None:
    for src in (a_row, p_row or {}):
        for k in ("cohort_age_hours", "click_window_age_hours", "mature_age_hours"):
            v = src.get(k)
            if v is not None and not isinstance(v, bool):
                try:
                    return float(v)
                except (TypeError, ValueError):
                    pass
    return None


def _extract_page_atc_metrics(
    waterfall: dict[str, Any],
    hq1_scorecard: dict[str, Any],
    atc_overrides: dict[str, dict[str, Any]] | None = None,
    forensic: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Collect per-page Click->ATC metrics from waterfall, HQ1 Hormozi scorecard, forensic Lens, and overrides."""
    out: dict[str, dict[str, Any]] = {}

    for row in waterfall.get("per_page") or []:
        if not isinstance(row, dict):
            continue
        pk = str(row.get("page_key") or "").strip().lower()
        if not pk or pk in RETIRED_PERSONAS:
            continue
        entry = out.setdefault(pk, {})
        if row.get("atc_pct") is not None:
            entry["atc_pct"] = float(row["atc_pct"])
        if row.get("lens_clicks") is not None:
            entry["clicks"] = int(row["lens_clicks"])
        if row.get("added_to_cart") is not None:
            entry["added_to_cart"] = int(row["added_to_cart"])
        if row.get("lens_page_views") is not None:
            entry["page_views"] = int(row["lens_page_views"])
        for k in ("cohort_age_hours", "click_window_age_hours", "mature_age_hours", "mature_lens_backed", "pending_48h_lag"):
            if row.get(k) is not None:
                entry[k] = row[k]

    for gate in hq1_scorecard.get("gates") or []:
        if not isinstance(gate, dict) or gate.get("agent") != "Hormozi":
            continue
        for v in (gate.get("metrics") or {}).get("vampire_videos") or []:
            if not isinstance(v, dict):
                continue
            pk = str(v.get("page_key") or "").strip().lower()
            if not pk or pk in RETIRED_PERSONAS:
                continue
            entry = out.setdefault(pk, {})
            entry.setdefault("clicks", int(v.get("clicks") or 0))
            entry.setdefault("added_to_cart", int(v.get("added_to_cart") or 0))
            if v.get("atc_pct") is not None:
                entry.setdefault("atc_pct", float(v["atc_pct"]))
            if v.get("mature_lens_backed") is not None:
                entry.setdefault("mature_lens_backed", bool(v["mature_lens_backed"]))

    if isinstance(forensic, dict):
        for pk in ACTIVE_FB_PAGES:
            block = forensic.get(pk)
            if not isinstance(block, dict):
                continue
            totals = (block.get("amazon_lens") or {}).get("totals") or {}
            clicks = int(totals.get("clicks") or 0)
            dpv = int(totals.get("page_views") or 0)
            atc = int(totals.get("added_to_cart") or 0)
            if clicks > 0 or dpv > 0 or atc > 0:
                entry = out.setdefault(pk, {})
                entry.setdefault("clicks", clicks)
                entry.setdefault("page_views", dpv)
                entry.setdefault("added_to_cart", atc)
                if clicks > 0:
                    entry.setdefault("atc_pct", round(100.0 * atc / clicks, 2))
                if dpv > 0 and atc > 0:
                    entry.setdefault("mature_lens_backed", True)

    if atc_overrides:
        for pk_raw, vals in atc_overrides.items():
            pk = str(pk_raw).strip().lower()
            if pk and pk not in RETIRED_PERSONAS and isinstance(vals, dict):
                merged = dict(out.get(pk, {}), **vals)
                if any(k in vals for k in ("cohort_age_hours", "click_window_age_hours", "mature_age_hours")) and "mature_lens_backed" not in vals:
                    merged["mature_lens_backed"] = False
                out[pk] = merged
    return out


def _load_future_scheduled_by_page(repo_root: Path, company_os: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Inspect existing future scheduled posts per page so vampire kill-switch preserves them safely."""
    by_page: dict[str, dict[str, Any]] = {}
    runway_by_page = ((company_os.get("kpis") or {}).get("scheduled_runway_days") or {}).get("by_page") or {}
    for pk, info in runway_by_page.items():
        if isinstance(info, dict):
            by_page[str(pk).lower()] = {
                "future_count": int(info.get("future_count") or 0),
                "runway_days": float(info.get("runway_days") or 0.0),
                "preserved_post_ids": [],
            }

    schedule_files = (
        repo_root / "scratch" / "live_p1_block7_schedule.json",
        repo_root / "scratch" / "live_p2_block7_schedule.json",
        repo_root / "scratch" / "m41a" / "p4" / "block7_schedule.json",
    )
    now_ts = datetime.now(timezone.utc).timestamp()
    for sf in schedule_files:
        rows = read_json(sf, [])
        if not isinstance(rows, list):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            pk = str(r.get("page_key") or r.get("persona") or "").strip().lower()
            status = str(r.get("status") or "").strip().lower()
            if not pk or status not in ("scheduled", "mbs_scheduled"):
                continue
            sched_ts = float(r.get("scheduled_ts") or r.get("publish_ts") or 0.0)
            if sched_ts == 0.0 or sched_ts > now_ts:
                rec = by_page.setdefault(pk, {"future_count": 0, "runway_days": 0.0, "preserved_post_ids": []})
                pid = str(r.get("id") or r.get("filename") or "")
                if pid and pid not in rec["preserved_post_ids"]:
                    rec["preserved_post_ids"].append(pid)
    return by_page


def evaluate_vampire_kill_and_revival(
    repo_root: Path = REPO_ROOT,
    *,
    waterfall_override: dict[str, Any] | None = None,
    company_os_override: dict[str, Any] | None = None,
    hq1_scorecard_override: dict[str, Any] | None = None,
    forensic_override: dict[str, Any] | None = None,
    atc_overrides: dict[str, dict[str, Any]] | None = None,
    vampire_atc_threshold_pct: float = VAMPIRE_ATC_THRESHOLD_PCT,
    vampire_min_clicks: int = VAMPIRE_MIN_CLICKS,
    min_mature_age_hours: float = MIN_MATURE_AGE_HOURS,
    explicit_kill_scheduled: bool = False,
    marisol_step2_3_cleared: bool = False,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Compute mechanical Vampire Kill-Switch plan + 7/9 Zero-US-Click Page Revival Beads."""
    now_epoch = float(now_ts) if now_ts is not None else datetime.now(timezone.utc).timestamp()
    wf = (
        waterfall_override
        if waterfall_override is not None
        else read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    )
    cos = _load_company_os_snapshot(repo_root, company_os_override)
    hq1 = (
        hq1_scorecard_override
        if hq1_scorecard_override is not None
        else read_json(repo_root / "scratch" / "hq1_daily_scorecard.json", {})
    )
    forensic_path = repo_root / "plans" / "m43b_carlos_forensic_data.json"
    forensic = forensic_override if forensic_override is not None else read_json(forensic_path, {})
    forensic_age_h, forensic_stale = _compute_forensic_snapshot_staleness(
        forensic, forensic_path, loaded_from_disk=(forensic_override is None), now_ts=now_epoch
    )

    ma_lock_ok, ma_obs = check_morocco_dev_clicks_lock(waterfall=wf)
    cos_clicks_kpi = (cos.get("kpis") or {}).get("verified_us_clicks_by_page") or {}
    cos_ma = cos_clicks_kpi.get("morocco_dev_clicks")
    if cos_ma is not None:
        ma_obs["company_os_gate"] = int(cos_ma)
        ma_lock_ok = ma_lock_ok and (int(cos_ma) == MOROCCO_DEV_CLICKS_LOCK)

    per_page_map: dict[str, dict[str, Any]] = {}
    for row in wf.get("per_page") or []:
        if isinstance(row, dict) and row.get("page_key"):
            pk = str(row["page_key"]).strip().lower()
            if pk not in RETIRED_PERSONAS:
                per_page_map[pk] = dict(row)

    atc_map = _extract_page_atc_metrics(wf, hq1, atc_overrides=atc_overrides, forensic=forensic)
    sched_by_page = _load_future_scheduled_by_page(repo_root, cos)

    # 1. Mechanical Vampire Detection (ATC < 5.0% with high clicks/spend + MIN_MATURE_AGE_HOURS=48 guard)
    vampire_actions: list[dict[str, Any]] = []
    vampire_holds_pending_48h_lag: list[dict[str, Any]] = []
    for pk in ACTIVE_FB_PAGES:
        p_row = per_page_map.get(pk) or {}
        a_row = atc_map.get(pk) or {}
        atc_pct = a_row.get("atc_pct")
        clicks = int(a_row.get("clicks") or p_row.get("bio_ext_clicks") or 0)
        added_to_cart = int(a_row.get("added_to_cart") or 0)
        page_views = int(a_row.get("page_views") or 0)
        views = int(p_row.get("views") or 0)
        us_share_pct = float(p_row.get("us_bio_share_pct") or 0.0)
        bio_ctr_pct = float(p_row.get("bio_ctr_pct") or 0.0)
        age_h = _extract_cohort_age_hours(a_row, p_row)
        if "mature_lens_backed" in a_row:
            mature_lens = bool(a_row["mature_lens_backed"])
        else:
            mature_lens = bool(age_h is None and page_views > 0 and added_to_cart > 0)

        low_atc_candidate = (
            atc_pct is not None and float(atc_pct) < vampire_atc_threshold_pct and clicks >= vampire_min_clicks
        )
        immature_zero_order_candidate = (
            atc_pct is None
            and a_row.get("orders") == 0
            and clicks >= vampire_min_clicks
            and age_h is not None
            and age_h < min_mature_age_hours
            and not mature_lens
        )
        if low_atc_candidate or immature_zero_order_candidate:
            is_immature_hold = (
                (age_h is not None and age_h < min_mature_age_hours and not mature_lens)
                or bool(a_row.get("pending_48h_lag"))
            )
            if is_immature_hold:
                vampire_holds_pending_48h_lag.append(
                    {
                        "page_key": pk,
                        "phone": str(p_row.get("phone") or ("phone1" if pk in P1_PAGES else ("phone2" if pk in P2_PAGES else "phone4"))),
                        "status": "HOLD_PENDING_48H_LAG",
                        "flag_code": "HOLD_PENDING_48H_LAG",
                        "action": "HOLD_PENDING_48H_LAG",
                        "cohort_age_hours": age_h,
                        "min_mature_age_hours": min_mature_age_hours,
                        "mature_lens_backed": mature_lens,
                        "metrics": {
                            "clicks": clicks,
                            "added_to_cart": added_to_cart,
                            "atc_pct": round(float(atc_pct), 2) if atc_pct is not None else None,
                            "views": views,
                        },
                        "reason": (
                            f"Refused VAMPIRE_KILL for {pk}: click window age "
                            f"{age_h}h < MIN_MATURE_AGE_HOURS ({min_mature_age_hours}h) and not backed by mature Lens DPV+ATC."
                        ),
                    }
                )
                continue
            sched_info = sched_by_page.get(pk) or {"future_count": 0, "runway_days": 0.0, "preserved_post_ids": []}
            preserve_live = not explicit_kill_scheduled
            vampire_actions.append(
                {
                    "page_key": pk,
                    "phone": str(p_row.get("phone") or ("phone1" if pk in P1_PAGES else ("phone2" if pk in P2_PAGES else "phone4"))),
                    "flag_code": "VAMPIRE_LOW_ATC_HIGH_CLICKS",
                    "action": "KILL_SCHEDULED_AND_REPLACE_HOOKS" if explicit_kill_scheduled else "THROTTLE_AND_REPLACE_HOOKS",
                    "maturity_guard": {
                        "min_mature_age_hours": min_mature_age_hours,
                        "cohort_age_hours": age_h,
                        "mature_lens_backed": mature_lens,
                        "status": "MATURE_ELIGIBLE",
                    },
                    "metrics": {
                        "clicks": clicks,
                        "added_to_cart": added_to_cart,
                        "atc_pct": round(float(atc_pct), 2),
                        "atc_threshold_pct": vampire_atc_threshold_pct,
                        "views": views,
                        "bio_ctr_pct": bio_ctr_pct,
                        "us_bio_share_pct": us_share_pct,
                        "non_us_leakage_pct": round(max(0.0, 100.0 - us_share_pct), 2),
                    },
                    "preserve_existing_scheduled_posts": preserve_live,
                    "explicit_kill_scheduled_requested": explicit_kill_scheduled,
                    "existing_future_scheduled_count": int(sched_info.get("future_count") or 0),
                    "preserved_post_ids": list(sched_info.get("preserved_post_ids") or []) if preserve_live else [],
                    "slot_reallocation": {
                        "previous_daily_slot_cap": 3,
                        "throttled_daily_slot_cap": 1,
                        "freed_daily_slots": 2,
                        "shift_future_slots_to": ["sofia", "elena", "lupita"],
                        "rationale": (
                            f"{pk} converts at {float(atc_pct):.2f}% ATC (<{vampire_atc_threshold_pct:.1f}%) "
                            f"with {max(0.0, 100.0 - us_share_pct):.1f}% non-US leakage; shift growth slots to "
                            "high-intent Sofia Bio-150% winners and top-3s-hold revival pages."
                        ),
                    },
                    "creative_replacement": {
                        "retired_hook_patterns": [
                            "generic_receipt_lifestyle_broad_latam_tof",
                            "gendered_slang_hooks_compa_amigo",
                            "non_product_entertainment_bait",
                        ],
                        "replacement_template": "SOFIA_BIO_FIRST_PRODUCT_INTENT_X_MATHIS_1X3",
                        "mandatory_rules": [
                            "Physical Rootation red jar visible in 0-2s",
                            "Explicit US routine framing (EE. UU. / Amazon EE. UU.)",
                            "100% gender-neutral Spanish",
                            "Bio-150% CTA (97.4% Bio vs 2.56% DM); zero DM bait",
                        ],
                        "exit_criteria_to_unthrottle": "Click->ATC >= 6.0% over >= 50 US clicks AND us_bio_share_pct >= 75.0%",
                    },
                }
            )

    # 2. Identify Zero-US-Click Pages (7/9) from company_os_gate + waterfall cross-check
    cos_zero_pages = [
        str(p).strip().lower()
        for p in (cos_clicks_kpi.get("zero_us_click_pages") or [])
        if str(p).strip().lower() in ACTIVE_FB_PAGES and str(p).strip().lower() not in RETIRED_PERSONAS
    ]
    if not cos_zero_pages:
        for pk in ACTIVE_FB_PAGES:
            row = per_page_map.get(pk) or {}
            total_us = int(row.get("bio_us_clicks") or 0) + int(row.get("dm_us_clicks") or 0)
            if total_us == 0:
                cos_zero_pages.append(pk)

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    frozen_pages: list[dict[str, Any]] = []
    active_zero_pages: list[str] = []

    for pk in sorted(set(cos_zero_pages)):
        if pk in FROZEN_ZERO_CLICK_PAGES and not marisol_step2_3_cleared:
            p_row = per_page_map.get(pk) or {}
            frozen_pages.append(
                {
                    "page_key": pk,
                    "phone": str(p_row.get("phone") or "phone2"),
                    "status": "FROZEN_HOLD",
                    "new_ai_reels_scheduled": 0,
                    "experiment_protected": PROTECTED_MARISOL_EXPERIMENT,
                    "views": int(p_row.get("views") or 0),
                    "us_clicks": 0,
                    "reason": (
                        f"Hold {pk} frozen (0 new AI Reels) until FB Step 2/3 review clears "
                        f"and protect active experiment {PROTECTED_MARISOL_EXPERIMENT}."
                    ),
                }
            )
        elif pk in REVIVAL_BLUEPRINTS:
            active_zero_pages.append(pk)

    # Sort active revival pages by highest quick-win upside (owned P1/P2 + high 3s-hold first, then P4 partner)
    def _revival_sort_key(pk: str) -> tuple[int, float, int, str]:
        p_row = per_page_map.get(pk) or {}
        bp = REVIVAL_BLUEPRINTS[pk]
        is_partner = 1 if bp["is_partner_50_50"] else 0
        hold_3s = float(p_row.get("hold_3s_pct") or 0.0)
        views = int(p_row.get("views") or 0)
        return (is_partner, -hold_3s, -views, pk)

    active_zero_pages.sort(key=_revival_sort_key)

    revival_beads: list[dict[str, Any]] = []
    for idx, pk in enumerate(active_zero_pages, start=1):
        bp = REVIVAL_BLUEPRINTS[pk]
        p_row = per_page_map.get(pk) or {}
        views = int(p_row.get("views") or 0)
        hold_3s = float(p_row.get("hold_3s_pct") or 0.0)
        visits = int(p_row.get("visits") or 0)
        is_partner = bool(bp["is_partner_50_50"])
        lang = str(bp["language"])
        phone = str(bp["phone"])
        priority = "P1" if not is_partner else "P2"

        bead: dict[str, Any] = {
            "id": f"bead_revival_wave2b_{idx:02d}_{pk}",
            "priority": priority,
            "status": "open",
            "owner_hq": "HQ3",
            "resource": "block7-schedule",
            "title": (
                f"Revive zero-US-click page '{pk}' ({phone}/{lang.upper()}) with Sofia Bio-First "
                f"Product-Intent x Mathis 1x3 pack (baseline: {views} views, {hold_3s:.1f}% 3s-hold, 0 US clicks)"
            ),
            "trigger_condition": (
                f"company_os_gate.py zero_us_click_pages includes '{pk}' (us_clicks == 0; "
                f"morocco_dev_clicks == {MOROCCO_DEV_CLICKS_LOCK})"
            ),
            "finish_predicate": (
                f"{pk} verified bio_us_clicks >= 10 within 7d AND PreShipMediaQAGate PASS + "
                f"independent verifier PASS AND morocco_dev_clicks == {MOROCCO_DEV_CLICKS_LOCK}"
            ),
            "created_at_utc": now_utc,
            "revival_spec": {
                "page_key": pk,
                "phone": phone,
                "device_key": bp["device_key"],
                "language": lang,
                "cellular_only_wifi_on_zero": phone in ("P2", "P4"),
                "is_partner_50_50": is_partner,
                "partner_credit_cap_rule": "95_5_ROCKET_PARTNER_DISCIPLINE" if is_partner else "100_PCT_OWNED_ROCKET",
                "baseline": {
                    "views": views,
                    "visits": visits,
                    "hold_3s_pct": hold_3s,
                    "us_clicks": 0,
                },
                "template": "SOFIA_BIO_FIRST_PRODUCT_INTENT_X_MATHIS_1X3",
                "bio_150_lock": {
                    "bio_share_pct": BIO_VS_DM_PRIOR["bio_share_pct"],
                    "dm_share_pct": BIO_VS_DM_PRIOR["dm_share_pct"],
                    "dm_bait_forbidden": True,
                    "medical_claims_forbidden": True,
                    "gender_neutral_es_enforced": lang == "es",
                },
                "mathis_1x3": {
                    "winning_body": bp["winning_body"],
                    "pre_hooks": bp["pre_hooks"],
                    "pre_hook_count": len(bp["pre_hooks"]),
                    "pre_hook_duration_s": 2.0,
                },
                "qa_and_distribution": {
                    "qa_gate": "scripts/pre_ship_media_qa_gate.py",
                    "andromeda_max_similarity": 0.82,
                    "publisher_engine": "scripts/hq3/multi_platform_publisher.py",
                    "yt_shorts_channel": LOCKED_YT_HANDLE if lang == "es" else None,
                    "ig_higgsfield_banned": True,
                },
            },
        }
        revival_beads.append(bead)

    return {
        "schema_version": "hq3_vampire_kill_and_revival.v1",
        "generated_at_utc": now_utc,
        "budget_cash_usd": 0.0,
        "hard_locks": {
            "morocco_dev_clicks_expected": MOROCCO_DEV_CLICKS_LOCK,
            "morocco_dev_clicks_observed": ma_obs,
            "morocco_dev_clicks_lock_ok": ma_lock_ok,
            "no_maya_verified": True,
            "marisol_frozen": not marisol_step2_3_cleared,
            "marisol_new_ai_reels_queued": 0,
            "experiment_protected": PROTECTED_MARISOL_EXPERIMENT,
            "p2_p4_cellular_only_wifi_on_zero": True,
            "no_clipboard": True,
        },
        "attribution_lag_guard": {
            "orders_attribution_lag_hours": ORDERS_ATTRIBUTION_LAG_HOURS,
            "min_mature_age_hours": min_mature_age_hours,
            "forensic_snapshot_path": "plans/m43b_carlos_forensic_data.json",
            "forensic_snapshot_age_hours": forensic_age_h,
            "forensic_snapshot_stale": forensic_stale,
            "forensic_snapshot_stale_threshold_hours": FORENSIC_STALE_MAX_HOURS,
        },
        "summary": {
            "vampire_pages_flagged": [v["page_key"] for v in vampire_actions],
            "vampire_count": len(vampire_actions),
            "vampire_holds_pending_48h_lag_pages": [h["page_key"] for h in vampire_holds_pending_48h_lag],
            "vampire_holds_pending_48h_lag_count": len(vampire_holds_pending_48h_lag),
            "forensic_snapshot_age_hours": forensic_age_h,
            "forensic_snapshot_stale": forensic_stale,
            "zero_us_click_total": len(frozen_pages) + len(revival_beads),
            "frozen_pages": [f["page_key"] for f in frozen_pages],
            "frozen_count": len(frozen_pages),
            "active_revival_pages": [b["revival_spec"]["page_key"] for b in revival_beads],
            "active_revival_count": len(revival_beads),
            "total_pre_hooks_generated": sum(len(b["revival_spec"]["mathis_1x3"]["pre_hooks"]) for b in revival_beads),
            "vampire_existing_scheduled_preserved": all(v["preserve_existing_scheduled_posts"] for v in vampire_actions),
        },
        "vampire_kill_switch": vampire_actions,
        "vampire_holds_pending_48h_lag": vampire_holds_pending_48h_lag,
        "frozen_pages": frozen_pages,
        "revival_beads": revival_beads,
    }


def enqueue_revival_beads_with_refinery_lock(
    beads: list[dict[str, Any]],
    *,
    beads_jsonl_path: Path,
    lock_dir: Path,
    owner: str = "hq3_vampire_kill_and_revival",
    ttl_sec: float = 120.0,
) -> dict[str, Any]:
    """Atomically enqueue revival beads into a JSONL beads queue under Station Refinery flock lock."""
    from scripts.station_refinery import acquire_lock, release_lock

    rc, acq = acquire_lock(
        lock_dir,
        "block7-schedule",
        owner=owner,
        ttl_sec=ttl_sec,
        purpose="enqueue_hq3_page_revival_beads",
    )
    if rc != 0:
        return {"ok": False, "error": "REFINERY_LOCK_FAILED", "detail": acq}

    try:
        beads_jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        existing_ids: set[str] = set()
        if beads_jsonl_path.is_file():
            for line in beads_jsonl_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("id"):
                        existing_ids.add(str(row["id"]))
                except Exception:
                    continue

        appended: list[str] = []
        skipped_existing: list[str] = []
        with beads_jsonl_path.open("a", encoding="utf-8") as fh:
            for b in beads:
                bid = str(b.get("id") or "")
                if not bid or bid in existing_ids:
                    skipped_existing.append(bid)
                    continue
                # Hard guard: never enqueue Maya or Marisol
                pk = str((b.get("revival_spec") or {}).get("page_key") or "").lower()
                if pk in RETIRED_PERSONAS or pk in FROZEN_ZERO_CLICK_PAGES:
                    skipped_existing.append(bid)
                    continue
                fh.write(json.dumps(b, ensure_ascii=False) + "\n")
                existing_ids.add(bid)
                appended.append(bid)

        return {
            "ok": True,
            "beads_jsonl_path": str(beads_jsonl_path),
            "appended_count": len(appended),
            "appended_ids": appended,
            "skipped_existing_ids": skipped_existing,
        }
    finally:
        release_lock(lock_dir, "block7-schedule", owner=owner)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="HQ-3 Vampire Kill-Switch (Carlos) & 7/9 Zero-US-Click Page Revival Engine"
    )
    ap.add_argument(
        "--out-beads",
        type=Path,
        default=REPO_ROOT / "scratch" / "lauren_tan_upgrade" / "page_revival_beads.json",
        help="Dry-run export path for revival beads + vampire kill-switch plan (zero collision with station_beads.jsonl).",
    )
    ap.add_argument(
        "--atc-threshold",
        type=float,
        default=VAMPIRE_ATC_THRESHOLD_PCT,
        help="Vampire Click->ATC threshold percentage (default: 5.0).",
    )
    ap.add_argument(
        "--min-clicks",
        type=int,
        default=VAMPIRE_MIN_CLICKS,
        help="Minimum clicks before flagging a page as a Vampire (default: 50).",
    )
    ap.add_argument(
        "--kill-scheduled",
        action="store_true",
        default=False,
        help="Explicit operator flag to kill existing live scheduled vampire posts (default preserves safely).",
    )
    ap.add_argument(
        "--enqueue-to",
        type=Path,
        default=None,
        help="Optional JSONL path to enqueue revival beads via station_refinery.py lock (omit for dry-run export only).",
    )
    ap.add_argument("--no-clipboard", action="store_true", default=True, help="Mandatory no-clipboard lock.")
    ap.add_argument("--json", action="store_true", help="Print compact JSON summary.")
    return ap


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")
    args = build_parser().parse_args(argv)
    plan = evaluate_vampire_kill_and_revival(
        REPO_ROOT,
        vampire_atc_threshold_pct=args.atc_threshold,
        vampire_min_clicks=args.min_clicks,
        explicit_kill_scheduled=args.kill_scheduled,
    )
    args.out_beads.parent.mkdir(parents=True, exist_ok=True)
    args.out_beads.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    enqueue_res = None
    if args.enqueue_to is not None:
        enqueue_res = enqueue_revival_beads_with_refinery_lock(
            plan["revival_beads"],
            beads_jsonl_path=args.enqueue_to,
            lock_dir=REPO_ROOT / "scratch" / "refinery_locks",
        )

    compact = {
        "ok": plan["hard_locks"]["morocco_dev_clicks_lock_ok"],
        "out_beads": str(args.out_beads),
        "summary": plan["summary"],
        "hard_locks": plan["hard_locks"],
        "enqueue_result": enqueue_res,
    }
    print(json.dumps(compact, indent=2, ensure_ascii=False))
    return 0 if compact["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
