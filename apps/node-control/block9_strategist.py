#!/usr/bin/env python3
"""
block9_strategist.py — Block 9: On-Phone Growth Strategist, Gene Memory & A/B Experiments

Runs 100% standalone on the Galaxy S20 FE. Combines:
  - Empirical A/B database (~/rootation/experiments.json: 10+ experiments, 22+ variants, 81 creative genes)
  - Live Block 8 Conversion Funnel (Views, 3s Hold %, US %, Click->ATC, ATC->Order, RPM, AOV)
  - Live Block 3 Clientele DNA (34+ Buyer Memory profiles, recurring personas & real objections)
  - $0 Pocket Station AI (:19830) to generate compliant Next-Experiment A/B Briefs (Arm A vs Arm B)
    that strictly enforce WINNING genes, block BLACKLISTED anti-patterns, and pipe 1-tap into Block 2 Flow!
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import shutil
import sqlite3
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import block2_ai
import block3_closer
import block4_comments
import block6_factory
import block7_publisher
import block8_insights
import buyer_memory
import pages_registry

ROOTATION_DIR = Path(os.environ.get("ROOTATION_DIR", str(Path.home() / "rootation")))
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
EXPERIMENTS_FILE = ROOTATION_DIR / "experiments.json"
CUSTOM_EXPS_FILE = DATA_DIR / "block9_experiments.json"
GENE_OVERRIDES_FILE = DATA_DIR / "block9_gene_overrides.json"
LAST_BRIEF_FILE = DATA_DIR / "block9_last_brief.json"
LAST_LAB_BRIEF_FILE = DATA_DIR / "block9_last_lab_brief.json"
AUTOPILOT_CFG_FILE = DATA_DIR / "block9_autopilot.json"
AUTOPILOT_LOG_FILE = DATA_DIR / "block9_autopilot_log.json"
AUTOPILOT_PAGE_IDX_FILE = DATA_DIR / "block9_autopilot_page_idx.txt"
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")

CRAZY_LAB_ARCHETYPES: list[dict[str, str]] = [
    {
        "id": "telenovela_drama",
        "label": "Telenovela Slap-Drama",
        "vibe": "Over-the-top 8s Mexican telenovela dramatic shock, gasping and tossing giant chalky pill bottles into the trash while revealing the burgundy Rootation jar like a secret weapon.",
    },
    {
        "id": "midnight_fridge_ambush",
        "label": "10 PM Fridge Ambush",
        "vibe": "Catching someone sneaking pan dulce at 10 PM with a flashlight like a funny abuelita detective, teasing them mercilessly and handing over 2 berry gummies instead.",
    },
    {
        "id": "supplement_courtroom",
        "label": "Judge Lupita Courtroom",
        "vibe": "Doña Lupita slamming a wooden spoon like a courtroom gavel sentencing $100 Costco bitter horse-pills to life in the trash can, holding up the burgundy Rootation jar.",
    },
    {
        "id": "talking_object_clash",
        "label": "Arguing With Costco Receipt",
        "vibe": "Hilarious kitchen argument where Doña Lupita shakes a long crumpled $120 Costco receipt and roasts it to its face before holding up the single burgundy Rootation jar.",
    },
    {
        "id": "costco_aisle_ambush",
        "label": "Store Aisle Intervention",
        "vibe": "Chaotic candid handheld supermarket intervention — Doña Lupita grabbing the camera like hidden footage warning '¡Mija, suelta ese bote!' while raising the burgundy Rootation jar.",
    },
    {
        "id": "abuela_energy_flex",
        "label": "67yo Abuela Dance Flex",
        "vibe": "Joyful high-energy 67-year-old abuelita doing a cheeky little post-dinner kitchen dance step showing off her real burgundy Rootation jar (9.9M-view joyful senior energy looper).",
    },
]

FLOW_CLIP_COST = 24
FLOW_HARD_FLOOR = 500
NIGHT_FACTORY_POLL_SEC = 900

DEFAULT_AUTOPILOT_CFG: dict[str, Any] = {
    "enabled": True,
    "max_reels_per_day": 0,          # 0 = auto-sum of active pages' effective daily_reel_cap
    "max_credits_per_day": 0,        # 0 = UNCAPPED / ROI-governed (guarded by FLOW_HARD_FLOOR = 500)
    "takes_per_reel": 3,             # Best-of-N Creative Tournament (clamped 1..4)
    "night_factory_enabled": True,   # 01:00-07:00 America/New_York = 07:00-13:00 Morocco (900s turbo poll)
    "smart_ready_first": True,       # Schedule matching READY PASS reel at 0 cr before Flow generation
    "auto_publish_mode": "schedule_prime",  # 'schedule_prime' | 'ready_only'
    "check_interval_sec": 3600,
    "broll_sec": 3.5,
}

TOURNAMENT_CAMERA_CUES: tuple[str, ...] = (
    "Camera cue: intimate close-up with warm direct eye contact holding the burgundy Rootation jar clearly beside face.",
    "Camera cue: dynamic waist-up mid-shot holding the burgundy Rootation jar upright clearly in foreground with natural hand gesture.",
    "Camera cue: authentic US home kitchen table angle with natural daylight and the burgundy Rootation jar prominent in hand.",
    "Camera cue: candid morning kitchen counter framing with crisp label visibility on the burgundy Rootation jar.",
)

HOOK_GENE_CATALOG: list[dict[str, Any]] = [
    {
        "gene_id": "hook::costco_4in1",
        "hook_label": "Costco $100 4-in-1 Switch",
        "title_suffix": "Costco 4-in-1 Switch",
        "templates": {
            "sofia": "Oye amiga, ¿sigues gastando cien dólares aquí en Estados Unidos? Mira estas dos gomitas sin azúcar.",
            "carlos": "Oye compa, ¿sigues gastando cien dólares en Walgreens o Costco aquí en USA? Mira dos gomitas sin azúcar.",
            "lupita": "Oye mija, ¿sigues gastando cien dólares en farmacias aquí en USA? Mira estas dos gomitas sin azúcar.",
            "elena": "Después de doce horas paradas no quiero cuatro frascos, dos gomitas ricas y listo. ¿Las conocías?",
            "hector": "En la calle no cargo polvos ni seis botes, dos gomitas en mi lonchera y sigo firme.",
            "marisol": "Antes tenía seis frascos gigantes ocupando la cocina, ahora dejo uno chiquito que sí termino.",
        },
    },
    {
        "gene_id": "hook::9pm_craving",
        "hook_label": "9 PM Antojo / Cena",
        "title_suffix": "9PM Kitchen Craving",
        "templates": {
            "sofia": "Si a las nueve te da antojo dulce amiga, prueba dos gomitas con la cena.",
            "carlos": "Si a las nueve te da antojo dulce compa, prueba dos gomitas con la cena.",
            "lupita": "Si a las nueve te da antojo dulce mija, prueba dos gomitas con la cena.",
            "elena": "Si sales del turno a las siete con antojo dulce, prueba estas dos gomitas sin azúcar.",
            "hector": "Si a las tres en la ruta te pegan las ganas de donas, prueba estas dos gomitas.",
            "marisol": "Si entre clientas y cena te da antojo dulce, mira estas dos gomitas sabor mora en Amazon.",
        },
    },
    {
        "gene_id": "hook::bitter_drops",
        "hook_label": "Gotas Amargas vs Gomitas",
        "title_suffix": "No More Bitter Drops",
        "templates": {
            "sofia": "Dejé las gotas amargas amiga, ahora tomo dos gomitas de berberina en Amazon USA.",
            "carlos": "Dejé las gotas amargas compa, ahora tomo dos gomitas de berberina en Amazon USA.",
            "lupita": "Dejé las gotas amargas mija, ahora tomo dos gomitas de berberina en Amazon USA.",
            "elena": "Cansada de polvos amargos en el break, ahora llevo dos gomitas de berberina de Amazon USA.",
            "hector": "Nada de mezclar polvos en la camioneta, mejor dos gomitas de berberina que pedí en Amazon.",
            "marisol": "Mi clienta vio este frasquito en mi estación y me pidió el enlace de Amazon USA.",
        },
    },
    {
        "gene_id": "hook::age_45_reset",
        "hook_label": "Después de los 45",
        "title_suffix": "45+ Routine Reset",
        "templates": {
            "sofia": "Después de los cuarenta y cinco amiga, estas dos gomitas sin azúcar cambian tu rutina.",
            "carlos": "Después de los cuarenta y cinco compa, estas dos gomitas sin azúcar cambian tu rutina.",
            "lupita": "Después de los cuarenta y cinco mija, estas dos gomitas sin azúcar cambian tu rutina.",
        },
    },
    {
        "gene_id": "hook::walmart_4in1",
        "hook_label": "Walmart / Amazon EE. UU.",
        "title_suffix": "Walmart vs Gummies",
        "templates": {
            "sofia": "Mira amiga, cuatro ingredientes juntos en dos gomitas de mora disponibles en Amazon Estados Unidos.",
            "carlos": "Mira compa, cuatro ingredientes juntos en dos gomitas de mora disponibles en Amazon Estados Unidos.",
            "lupita": "Mira mija, cuatro ingredientes juntos en dos gomitas de mora disponibles en Amazon Estados Unidos.",
        },
    },
    {
        "gene_id": "hook::sugar_free_berry",
        "hook_label": "0g Azúcar Sabor Mora",
        "title_suffix": "0g Sugar Berry Gummies",
        "templates": {
            "sofia": "Cero azúcar añadida amiga, solo dos gomitas sabor mora antes de dormir en tu rutina.",
            "carlos": "Cero azúcar añadida compa, solo dos gomitas sabor mora antes de dormir en tu rutina.",
            "lupita": "Cero azúcar añadida mija, solo dos gomitas sabor mora antes de dormir en tu rutina.",
        },
    },
    {
        "gene_id": "hook::abuela_kitchen_flex",
        "hook_label": "Rutina Abuela Cocina",
        "title_suffix": "Kitchen Routine Flex",
        "templates": {
            "sofia": "Así empiezo mi tarde en la cocina amiga, dos gomitas suaves sin pastillas gigantes.",
            "carlos": "Así empiezo mi tarde en la cocina compa, dos gomitas suaves sin pastillas gigantes.",
            "lupita": "Así empiezo mi tarde en la cocina mija, dos gomitas suaves sin pastillas gigantes.",
        },
    },
    {
        "gene_id": "hook::morning_cafe_pair",
        "hook_label": "Mañana con Café",
        "title_suffix": "Morning Coffee Routine",
        "templates": {
            "sofia": "Antes del café de la mañana amiga, mira por qué cambié las cápsulas por gomitas.",
            "carlos": "Antes del café de la mañana compa, mira por qué cambié las cápsulas por gomitas.",
            "lupita": "Antes del café de la mañana mija, mira por qué cambié las cápsulas por gomitas.",
        },
    },
    # -----------------------------------------------------------------------
    # S-TIER CREATOR-STOLEN TECHNIQUE GENES (Zero-Royalty Reverse-Engineered
    # from Top 10 US Creators: @bobbyparrish, @katloya, @nourished_by_anne,
    # @recetaslily, @latina.dietitian, @darrylpostelnick, @tata2fit, @costcokitchen)
    # Every persona template is voice-unique (Jaccard < 0.55), has a proof token,
    # ends with a binary debate/protective trigger, and passes zero-claim QA.
    # -----------------------------------------------------------------------
    {
        "gene_id": "hook::label_flip_0g",
        "hook_label": "Back-Label Flip 0g Azúcar (@bobbyparrish / RD)",
        "title_suffix": "Back-Label Flip 0g",
        "comment_engine_tier": "S",
        "stolen_from": ["@bobbyparrish", "@the.bloodsugar.nutritionist", "@nourished_by_anne"],
        "broll_cue": "flip_jar_to_supplement_facts_0g_ceylon_zoom",
        "templates": {
            "sofia": "Voltea el frasco: cero azúcar y canela de Ceilán en etiqueta. ¿Miras primero el azúcar o el precio?",
            "carlos": "Revisa la tabla nutricional detrás del bote: sin azúcar y canela de Ceilán. ¿Lees etiquetas antes de comprar?",
            "lupita": "Ojo mija, muchísimas gomitas traen jarabe; esta etiqueta marca cero azúcar real. ¿Ya checaste las tuyas?",
            "elena": "Siempre giro la botella primero: cero azúcar añadida con canela de Ceilán. ¿Qué ingrediente te hace devolverlo?",
            "hector": "Mi esposa revisó la tabla nutricional en Amazon: sin azúcar ni trucos. ¿Alguien más revisa el reverso?",
            "marisol": "Mira la etiqueta real atrás: sin azúcar añadida y canela de Ceilán. ¿Prefieres sabor mora o cápsulas?",
        },
    },
    {
        "gene_id": "hook::cultural_cena_no_diet",
        "hook_label": "Cena Latina Sin Dietas + Nunca en Ayunas (@katloya / @recetaslily)",
        "title_suffix": "Cultural Cena Ritual",
        "comment_engine_tier": "S",
        "stolen_from": ["@katloya", "@latina.dietitian", "@recetaslily", "Sofia #5 (0.93% cmt)"],
        "broll_cue": "authentic_latin_dinner_plate_plus_2_gummies",
        "templates": {
            "sofia": "Nunca tomes berberina en ayunas: dos gomitas sin azúcar con tu cena. ¿Mañana o noche para ti?",
            "carlos": "Con estómago vacío muchos abandonan; disfruto mi carne asada y dos gomitas sin azúcar. ¿Desayuno o comida fuerte?",
            "lupita": "Nadie me quita mis frijolitos, pero nunca sin comida: dos gomitas con canela de Ceilán. ¿Odias dietas tristes?",
            "elena": "Mantengo mi plato colombiano normal y nunca en ayunas: dos gomitas sin azúcar. ¿Cuál horario te cuesta menos?",
            "hector": "Al volver de ruta ceno comida casera, nunca en ayunas: dos gomitas sin azúcar. ¿Team cena o desayuno?",
            "marisol": "Las dietas extremas fallan; jamás en ayunas, solo dos gomitas con canela de Ceilán. ¿Recuerdas tu dosis nocturna?",
        },
    },
    {
        "gene_id": "hook::costco_skip_amazon_swap",
        "hook_label": "Skip en Costco -> 1 Swap Amazon (@nourished_by_anne / @costcokitchen)",
        "title_suffix": "Costco Skip Amazon Swap",
        "comment_engine_tier": "S",
        "stolen_from": ["@nourished_by_anne", "@costcokitchen", "Sofia #7 (0.41% cmt)"],
        "broll_cue": "costco_receipt_4_bottles_vs_single_rootation_jar",
        "templates": {
            "sofia": "Dejé cuatro botes caros en dólares aquí en USA por sesenta gomitas sin azúcar en Amazon. ¿Cuántos olvidas?",
            "carlos": "Saqué cuenta en dólares aquí en USA: mejor un bote con canela de Ceilán en Amazon. ¿Tienda o línea?",
            "lupita": "Mi alacena de botes caros en Walgreens acabó; ahora un frasco sin azúcar en Amazon. ¿Terminas tus frascos?",
            "elena": "En Target saco básicos, pero mis gomitas sin azúcar llegan directo por Amazon EE. UU. ¿Qué pides en línea?",
            "hector": "Pagar cien dólares por cuatro tarros en Costco USA sobra; prefiero sesenta gomitas sin azúcar. ¿Cuántos acumulas?",
            "marisol": "Dejé botes jumbo en Costco USA por sesenta gomitas con canela de Ceilán en Amazon. ¿Jumbo o mensual?",
        },
    },
    {
        "gene_id": "hook::horse_pills_vs_gummies",
        "hook_label": "4 Pastillas Gigantes vs 2 Gomitas (@darrylpostelnick / @tata2fit)",
        "title_suffix": "4 Horse Pills vs 2 Gummies",
        "comment_engine_tier": "S",
        "stolen_from": ["@darrylpostelnick", "@tata2fit", "@tinamargaris"],
        "broll_cue": "counter_drop_4_giant_capsules_sweep_to_2_gummies",
        "templates": {
            "sofia": "Me cansé de tragar cuatro cápsulas enormes; cambié a dos gomitas sin azúcar. ¿Te cuestan las pastillas grandes?",
            "carlos": "A los cincuenta ya dejé esas cuatro pastillas amargas por dos gomitas sin azúcar. ¿Cápsulas o gomitas suaves?",
            "lupita": "Esas tabletas viejas parecen piedras mija; mejor dos gomitas con canela de Ceilán. ¿Dejaste frascos por tamaño?",
            "elena": "Si la cápsula raspa la garganta uno abandona; con gomitas sin azúcar sí cumplo. ¿Eres constante con pastillas?",
            "hector": "En el camión tragar tabletas gigantes es tortura; llevo gomitas con canela de Ceilán. ¿Pastillas amargas o gomitas?",
            "marisol": "Mis amigas mayores odian cápsulas polvosas; cambiar a gomitas sin azúcar facilita todo. ¿Qué formato prefieres cada noche?",
        },
    },
    {
        "gene_id": "hook::binary_state_debate",
        "hook_label": "US State Geo-Signal + Timing Debate (ManyChat Turbo)",
        "title_suffix": "US Geo Binary Debate",
        "comment_engine_tier": "S",
        "stolen_from": ["High-Velocity US Comment Creators", "Sofia #5 Geo Filter"],
        "broll_cue": "us_prime_box_unboxing_with_jar_closeup",
        "templates": {
            "sofia": "Pregunta para Estados Unidos: sesenta gomitas sin azúcar con canela de Ceilán en Amazon. ¿Desde qué estado nos ves?",
            "carlos": "En Texas y California buscan gomitas sin azúcar de canela de Ceilán en Amazon. ¿De qué ciudad escribes compa?",
            "lupita": "Me encanta leer desde dónde saludan aquí: mi rutina de gomitas sin azúcar. ¿Ya probaste la berberina allá?",
            "elena": "De Florida hasta Nueva York preguntan por etiqueta sin azúcar en Amazon. ¿Desde qué estado nos acompañas hoy?",
            "hector": "Recorriendo Texas aprendí que lo simple gana: gomitas con canela de Ceilán en Amazon. ¿Desde qué estado saludas?",
            "marisol": "Saludos a nuestra gente latina: sesenta gomitas sin azúcar con canela de Ceilán. ¿Nos ves desde Texas o California?",
        },
    },
    {
        "gene_id": "hook::english_amazon_inoculation",
        "hook_label": "Pre-Click English Amazon Inoculation (@katloya / @teresa_hurtado)",
        "title_suffix": "English Amazon Guide",
        "comment_engine_tier": "S",
        "stolen_from": ["@katloya", "@teresa_hurtado", "84.7% Click->ATC Fix"],
        "broll_cue": "amazon_en_page_add_to_cart_visual_guide",
        "templates": {
            "sofia": "Ojo en Amazon: la página abre en inglés con cero azúcar, toca Add to Cart. ¿Te confunde pedir así?",
            "carlos": "No está en Walmart, solo Amazon con ficha en inglés y sin azúcar. ¿Prefieres pedir en línea o tienda?",
            "lupita": "No te asustes si sale en inglés mija: busca el frasco vino sin azúcar. ¿Necesitas ayuda para ubicarla?",
            "elena": "Tip rápido contra copias: las sesenta gomitas sin azúcar salen en inglés en Amazon. ¿Revisas etiqueta antes?",
            "hector": "Para no confundirte en el teléfono: en Amazon sale en inglés con canela de Ceilán. ¿Compras seguido allí?",
            "marisol": "La ficha aparece en inglés porque es marca local con cero azúcar y etiqueta clara. ¿Reconoces el frasco oficial?",
        },
    },
]

_GENE_CATALOG_BY_ID: dict[str, dict[str, Any]] = {g["gene_id"]: g for g in HOOK_GENE_CATALOG}

CREATOR_STOLEN_GENE_IDS: tuple[str, ...] = (
    "hook::label_flip_0g",
    "hook::cultural_cena_no_diet",
    "hook::costco_skip_amazon_swap",
    "hook::horse_pills_vs_gummies",
    "hook::binary_state_debate",
    "hook::english_amazon_inoculation",
)

_COMMENT_TRIGGER_RE = re.compile(
    r"(\?|¿|\bnunca\b|\bjam[aá]s\b|\bojo\b|\berror\b|\bvs\.?\b|\bprefieres\b|\bcu[aá]nt[oa]s?\b|\bdesde\s+qu[eé]\b|\bteam\b)",
    re.I,
)
_PROOF_TOKEN_RE = re.compile(
    r"(\b0g\b|sin\s+az[uú]car|cero\s+az[uú]car|canela\s+de\s+ceil[aá]n|etiqueta|tabla\s+nutricional|\bamazon\b|en\s+ingl[eé]s|add\s+to\s+cart|\bcostco\b|\b(?:60|sesenta)\s+gomitas\b)",
    re.I,
)
_MEDICAL_CURE_BAN_RE = re.compile(
    r"(\bcura\b|\bcurar\b|\bsana\s+la\s+diabetes\b|\bozempic\b|\breemplaza\s+(?:tu|la)\s+(?:insulina|metformina|medicina)\b|\btrata\s+la\s+diabetes\b|\bguarantee[ds]?\s+weight\s+loss\b)",
    re.I,
)


def compute_script_jaccard(text_a: str, text_b: str) -> float:
    """Compute normalized word-set Jaccard similarity between two scripts (anti-clone uniqueness check)."""
    stop = {"de", "la", "el", "en", "y", "a", "los", "las", "un", "una", "por", "con", "para", "que", "es", "se", "tu", "mi", "me", "te", "lo", "al", "del"}
    toks_a = {w for w in re.findall(r"[a-z0-9áéíóúüñ]+", (text_a or "").lower()) if len(w) >= 2 and w not in stop}
    toks_b = {w for w in re.findall(r"[a-z0-9áéíóúüñ]+", (text_b or "").lower()) if len(w) >= 2 and w not in stop}
    if not toks_a or not toks_b:
        return 0.0
    return round(len(toks_a & toks_b) / len(toks_a | toks_b), 3)


def lint_comment_engine_script(
    script_text: str,
    *,
    sibling_scripts: list[str] | None = None,
    require_binary_trigger: bool = True,
    max_sibling_jaccard: float = 0.55,
) -> dict[str, Any]:
    """Deterministic pre-render Comment-Engine & Anti-Clone Linter (0 LLM tokens).

    Enforces the 4 hard lessons stolen from Top 10 US Creators & Sofia #5/#7:
      1. Zero medical-cure / Ozempic ban violations (fail-closed)
      2. Forced Comment Trigger (binary question or protective ritual rule)
      3. Concrete Proof Token (0g sugar, Ceylon Cinnamon, label flip, Costco/Amazon EN cue)
      4. Sibling Persona Uniqueness (Jaccard < 0.55 across Sofia/Carlos/Lupita/Elena/Hector/Marisol)
    """
    txt = (script_text or "").strip()
    errors: list[str] = []
    warnings: list[str] = []
    score = 0

    if len(txt) < 35:
        errors.append("Script too short (<35 chars)")

    med_hits = [m.group(0) for m in _MEDICAL_CURE_BAN_RE.finditer(txt)]
    if med_hits:
        errors.append(f"Banned medical/Ozempic claim detected: {med_hits}")
    else:
        score += 25

    has_trigger = bool(_COMMENT_TRIGGER_RE.search(txt))
    if has_trigger:
        score += 30
    elif require_binary_trigger:
        errors.append("Missing Comment-Engine trigger (add binary question '?' or protective rule like 'nunca en ayunas')")
    else:
        warnings.append("Passive statement without debate trigger")

    proof_matches = list(_PROOF_TOKEN_RE.finditer(txt))
    has_proof = len(proof_matches) >= 1
    if len(proof_matches) >= 2:
        score += 25
    elif len(proof_matches) == 1:
        score += 18
        warnings.append("Only 1 proof token; consider pairing 0g sugar/Ceilán with Amazon EE. UU. cue")
    else:
        errors.append("Missing concrete proof token (0g azúcar, canela de Ceilán, etiqueta, or Amazon EE. UU.)")

    max_jacc = 0.0
    for sib in (sibling_scripts or []):
        j = compute_script_jaccard(txt, sib)
        if j > max_jacc:
            max_jacc = j
    if sibling_scripts:
        if max_jacc >= float(max_sibling_jaccard):
            errors.append(f"Sibling copy-paste clone rejected (Jaccard={max_jacc:.2f} >= {max_sibling_jaccard:.2f})")
        else:
            score += 20
    else:
        score += 20

    return {
        "passed": len(errors) == 0 and score >= 75,
        "score": min(100, score),
        "has_comment_trigger": has_trigger,
        "has_proof_token": has_proof,
        "proof_count": len(proof_matches),
        "medical_violations": med_hits,
        "max_sibling_jaccard": max_jacc,
        "errors": errors,
        "warnings": warnings,
    }


def get_creator_stolen_genes() -> list[dict[str, Any]]:
    """Return the 6 S-tier Creator-Stolen technique genes ready for autopilot / Factory selection."""
    return [_GENE_CATALOG_BY_ID[gid] for gid in CREATOR_STOLEN_GENE_IDS if gid in _GENE_CATALOG_BY_ID]

# Hollywood Daily-Life Sitcom & Soft-Bridge Episode Bank (0% medical claims, 14-18w, Andromeda Set-tagged)
DAILY_LIFE_EPISODES: dict[str, list[dict[str, Any]]] = {
    "elena": [
        {
            "episode_id": "elena_ep1_car_silence",
            "episode_type": "daily_life",
            "set_id": "set_c_car_dusk",
            "title": "10 Minutos de Silencio Post-Turno",
            "spoken_line": "Salir de un turno de doce horas y quedarte muda diez minutos en el carro. ¿Terapia gratis?",
            "visual_prompt": "Handheld 9:16 vertical eye-level selfie video inside a parked compact sedan in a dimly lit Miami parking garage at dusk, taking off tortoiseshell eyeglasses and leaning her head back with a relieved half-laugh at the camera, matte teal scrubs, authentic smartphone lighting.",
            "caption": "Salir de un turno de 12 horas y quedarte en silencio 10 minutos en el carro antes de entrar a casa… ¿terapia gratis o solo me pasa a mí? 🩺🚗😅 #TurnosDe12Horas #VidaReal #Miami",
        },
        {
            "episode_id": "elena_ep2_pastelitos_3pm",
            "episode_type": "daily_life",
            "set_id": "set_a_breakroom",
            "title": "Pastelitos a las 3 PM",
            "spoken_line": "Camila trajo pastelitos de guayaba a las tres de la tarde… díganme cómo sobrevivo este turno.",
            "visual_prompt": "Handheld 9:16 vertical eye-level smartphone video sitting in a bright plain clinic breakroom holding a big stainless insulated tumbler, leaning slightly closer to camera with wide amused eyes and a playful whisper grin, matte teal scrubs, natural overhead and window light.",
            "caption": "Siempre hay una compañera que trae pastelitos calientitos a las 3 de la tarde y nos destruye la disciplina 😂🥐 ¿En su trabajo pasa igual? #EnElBreak #LatinaEnUSA #VidaDeTurno",
        },
        {
            "episode_id": "elena_ep3_mama_llamadas",
            "episode_type": "daily_life",
            "set_id": "set_b_morning_cafecito",
            "title": "Mi Mamá y el Almuerzo",
            "spoken_line": "Mi mamá me llama cuatro veces por turno solo para preguntar si ya almorcé. ¿Las suyas igual?",
            "visual_prompt": "Handheld 9:16 vertical eye-level morning video in a sunlit Miami kitchen wearing a soft coral linen blouse, pouring dark espresso from a silver aluminum stovetop greca moka pot into a tiny white ceramic cup, shaking her head laughing affectionately at the camera.",
            "caption": "Tengo 52 años y mi mamá todavía me llama cuatro veces al día para revisar si ya almorcé ☕❤️ ¿Las mamás latinas jamás cambian verdad? #Cafecito #MamaLatina #Miami",
        },
        {
            "episode_id": "elena_ep4_ritual_break",
            "episode_type": "soft_bridge",
            "set_id": "set_a_breakroom",
            "title": "Adiós Máquina de Dulces",
            "spoken_line": "Antes a las tres de la tarde arrasaba con la máquina de dulces… hoy ya tengo mi ritual.",
            "visual_prompt": "Handheld 9:16 vertical eye-level candid video in matte teal scrubs unzipping a canvas work tote on a plain breakroom table, setting down an insulated water bottle calmly and smiling knowingly at the camera, authentic natural daylight.",
            "caption": "Antes a las 3 PM caía directo en la máquina de dulces del trabajo 😅 Ahora cargo mi ritual sencillo en el bolso y llego entera a casa. ¿Qué llevan ustedes en su lonchera? 👇",
        },
    ],
    "hector": [
        {
            "episode_id": "hector_ep1_nota_gps",
            "episode_type": "daily_life",
            "set_id": "set_a_van_cab",
            "title": "La Nota de Mi Esposa en la Lonchera",
            "spoken_line": "Mi esposa me empacó lonche sano con una nota: no pases por tacos, veo tu GPS. ¿Es legal?",
            "visual_prompt": "Handheld 9:16 vertical eye-level smartphone selfie video sitting inside the cab of a parked white delivery van in bright Texas daylight, holding up a yellow folded sticky note from a blue insulated lunch cooler on the passenger seat and laughing in disbelief at the camera.",
            "caption": "Mi esposa me manda lonche sano con advertencia de GPS incluida 😂🚚 Etiqueta a la persona que también te vigila los tacos 👇 #EnLaRuta #Dallas #VidaDeChofer",
        },
        {
            "episode_id": "hector_ep2_cafe_5am",
            "episode_type": "daily_life",
            "set_id": "set_b_garage_dawn",
            "title": "5:30 AM en Texas",
            "spoken_line": "A las cinco en Texas o tomas café negro o no arrancas. ¿Quién ya salió?",
            "visual_prompt": "Handheld 9:16 vertical eye-level early-morning video in a home garage with cool dawn blue sky through the open garage door behind him, screwing the lid onto a rugged stainless coffee thermos and giving an energetic nod to the camera.",
            "caption": "5:30 AM en Dallas y ya arrancando ruta ☕🚚 ¿A qué hora salen a trabajar ustedes hoy mi gente? Reportense abajo 👇 #Madrugadores #Texas #TrabajoReal",
        },
        {
            "episode_id": "hector_ep3_recibo_gasolinera",
            "episode_type": "daily_life",
            "set_id": "set_a_van_cab",
            "title": "Solo Entré por Gasolina",
            "spoken_line": "Solo entré a echar gasolina y salí con café, galletas y agua por veintidós dólares. ¿Pasa igual?",
            "visual_prompt": "Handheld 9:16 vertical eye-level smartphone video inside a parked delivery van seat shaking a crinkled paper receipt in one hand while grinning wryly at the camera, bright windshield daylight, authentic candid footage.",
            "caption": "Entras a la gasolinera solo a echar combustible y sales con recibo de 22 dólares 😭⛽ ¿A quién más le pasa en la carretera? #Gasolinera #EnLaRuta #VidaReal",
        },
        {
            "episode_id": "hector_ep4_patio_atardecer",
            "episode_type": "soft_bridge",
            "set_id": "set_c_backyard_sunset",
            "title": "Dejé las Latas de Energía",
            "spoken_line": "Antes a las tres me bajaba dos latas de energía… ahora guardo algo más práctico en el carro.",
            "visual_prompt": "Handheld 9:16 vertical eye-level golden-hour video with cap off in a heather-gray cotton tee sitting on a Texas backyard patio chair after work, leaning forward talking honestly to the camera like a buddy, warm amber sunset light.",
            "caption": "Antes vivía a pura lata de energía en la tarde y llegaba fundido a la casa 😅 Cambié por un hábito de 10 segundos que cabe en la guantera. ¿Qué hacen ustedes para aguantar el día? 👇",
        },
    ],
    "marisol": [
        {
            "episode_id": "marisol_ep1_cafe_galletas",
            "episode_type": "daily_life",
            "set_id": "set_a_salon_mirror",
            "title": "Café Helado y Tres Galletas",
            "spoken_line": "Entre clienta y clienta me di cuenta que solo tomé café helado y tres galletas. ¿Quién más vive así?",
            "visual_prompt": "Handheld 9:16 vertical eye-level selfie video standing by a bright warm Orlando hair salon mirror in her matte black stylist apron over a warm terracotta knit top, holding a hairbrush in one hand and an iced cafe con leche in the other, laughing dramatically at herself into camera.",
            "caption": "9 horas parada en el salón y a las 4 PM me acuerdo que solo tomé café helado 😂💇‍♀️ ¿Quién más trabaja sin parar y se olvida de comer? 👇 #Estilista #Orlando #VidaReal",
        },
        {
            "episode_id": "marisol_ep2_cartulina_domingo",
            "episode_type": "daily_life",
            "set_id": "set_b_carpool_line",
            "title": "Cartulina Verde el Domingo",
            "spoken_line": "Domingo a las nueve de la noche y mi hijo dice: mami necesito cartulina verde mañana. ¿Les pasa?",
            "visual_prompt": "Handheld 9:16 vertical eye-level selfie video in a casual denim jacket sitting in her parked SUV in the sunny afternoon school pickup line holding an iced coffee, wide eyes of hilarious mom disbelief into camera, bright Florida daylight.",
            "caption": "El clásico infarto de domingo a las 9:15 PM: 'mami necesito cartulina verde para mañana' 😭🚗 Mamás, digan presente abajo 👇 #VidaDeMama #Carpool #Florida",
        },
        {
            "episode_id": "marisol_ep3_tjmaxx_velas",
            "episode_type": "daily_life",
            "set_id": "set_d_store_lot",
            "title": "Solo Fui por una Toalla",
            "spoken_line": "Entré a TJ Maxx solo por una toalla… y salí con tres velas que ni necesitaba. ¿Me entienden?",
            "visual_prompt": "Handheld 9:16 vertical eye-level candid video walking across a sunny Orlando store parking lot holding a reusable shopping tote bag, covering her mouth laughing guiltily at camera, natural bright daylight movement.",
            "caption": "Prometí que solo iba por una toalla y terminé adoptando tres velas y una taza 😂🛍️ ¿Qué tienda tiene ese efecto mágico en ustedes? 👇 #TJMaxx #VidaReal #LatinaEnUSA",
        },
        {
            "episode_id": "marisol_ep4_alacena_frascos",
            "episode_type": "soft_bridge",
            "set_id": "set_c_kitchen_island",
            "title": "Un Solo Frasco que Sí Termino",
            "spoken_line": "Antes tenía seis frascos gigantes ocupando media cocina… ahora dejé uno chiquito que sí termino. ¿Y tú?",
            "visual_prompt": "Handheld 9:16 vertical eye-level video at a bright clean kitchen island sliding three plain oversized white bottles aside with an amused grimace, leaving a tidy counter space with a warm smile to camera, natural kitchen daylight.",
            "caption": "Si una rutina toma más de 30 segundos entre el salón y los niños, no la voy a hacer 😅 Por fin dejé solo lo práctico. ¿Cuántos frascos olvidados tienen en la cocina? 👇",
        },
    ],
    "sofia": [
        {
            "episode_id": "sofia_ep1_unas_9pm",
            "episode_type": "daily_life",
            "set_id": "set_b_evening_couch",
            "title": "El Truco de las Uñas a las 9 PM",
            "spoken_line": "Pintarme las uñas a las nueve es mi truco secreto… con uñas frescas no puedo abrir galletas. ¿Funciona?",
            "visual_prompt": "Handheld 9:16 vertical eye-level selfie video in a cozy olive cardigan on her living room couch at night, carefully brushing rose-red nail polish onto her fingernails, looking up at the camera with a mischievous laugh, warm home lamp lighting.",
            "caption": "Mi truco secreto de las 9 PM: pintarme las uñas para no poder abrir el paquete de galletas 💅😂 ¿Genio o locura? Cuéntenme abajo 👇 #VidaReal #RutinaNocturna #Houston",
        },
        {
            "episode_id": "sofia_ep2_pollo_costco",
            "episode_type": "daily_life",
            "set_id": "set_c_suv_parking",
            "title": "El Pollo de 5 Dólares en Costco",
            "spoken_line": "Entré a Costco solo por el pollo de cinco dólares… y salí con ciento ochenta. ¿A quién más?",
            "visual_prompt": "Handheld 9:16 eye-level smartphone video inside a parked SUV in daylight holding a long white store receipt and shaking her head laughing in disbelief, gold hoop earrings, natural windshield daylight.",
            "caption": "Entré a Costco 'solo por el pollo de 5 dólares' y salí con el recibo más largo que una novela 😂🛒 ¿Cuál fue su último total en Costco? 👇 #Costco #LatinaEnUSA",
        },
    ],
}


def pick_daily_life_episode(
    page_key: str,
    *,
    recent_episode_ids: list[str] | None = None,
    recent_set_ids: list[str] | None = None,
) -> dict[str, Any] | None:
    """Pick the next Andromeda-diverse Daily-Life or Soft-Bridge episode (never repeating the last set back-to-back)."""
    pk = (page_key or "sofia").strip().lower()
    bank = DAILY_LIFE_EPISODES.get(pk) or []
    if not bank:
        return None
    recent_eps = set(recent_episode_ids or [])
    last_set = (recent_set_ids or [""])[-1] if recent_set_ids else ""
    # Prefer unseen episodes in a DIFFERENT visual set from the last clip (Andromeda Entity-ID rule)
    fresh_diff_set = [ep for ep in bank if ep["episode_id"] not in recent_eps and ep["set_id"] != last_set]
    if fresh_diff_set:
        return dict(fresh_diff_set[0])
    diff_set = [ep for ep in bank if ep["set_id"] != last_set]
    if diff_set:
        return dict(diff_set[len(recent_eps) % len(diff_set)])
    return dict(bank[len(recent_eps) % len(bank)])


def _recent_autopilot_history(page_key: str, limit: int = 12) -> tuple[list[str], list[str], list[str]]:
    """Return (recent_episode_ids, recent_set_ids, recent_episode_types) for a page from tournament log."""
    pk = (page_key or "").strip().lower()
    tlog = _read_json(DATA_DIR / "block9_tournament_log.json", [])
    if not isinstance(tlog, list):
        return [], [], []
    eps: list[str] = []
    sets: list[str] = []
    types: list[str] = []
    # Tournament log stores newest entries first (index 0); iterate oldest->newest over the recent window
    for entry in reversed(tlog[:60]):
        if not isinstance(entry, dict) or str(entry.get("page_key") or "").lower() != pk:
            continue
        if entry.get("episode_id"):
            eps.append(str(entry["episode_id"]))
        if entry.get("set_id"):
            sets.append(str(entry["set_id"]))
        types.append(str(entry.get("episode_type") or "direct_closer"))
    return eps[-limit:], sets[-limit:], types[-limit:]


def should_pick_daily_life_slot(page_key: str, daily_life_ratio: float) -> bool:
    """Deterministic Trojan-Horse slot mixer: maintains target daily_life_ratio without random drift."""
    ratio = max(0.0, min(1.0, float(daily_life_ratio or 0.0)))
    if ratio <= 0.0:
        return False
    if ratio >= 1.0:
        return True
    _, _, recent_types = _recent_autopilot_history(page_key, limit=6)
    if not recent_types:
        return True  # Always open fresh/warmup pages with a pure Daily Life creator clip first!
    dl_count = sum(1 for t in recent_types if t in ("daily_life", "soft_bridge"))
    actual_ratio = dl_count / float(len(recent_types))
    return actual_ratio < ratio
_GRADE_SELECTION_WEIGHTS: dict[str, float] = {
    "WINNER": 2.2,
    "SCALE": 1.4,
    "TEST": 1.0,
    "PRUNE": 0.25,
}
_MONOCULTURE_MAX_PROB = 0.45


def compute_gene_selection_weights(
    attribution: dict[str, Any] | None = None,
    *,
    page_key: str = "",
    recent_gene_ids: list[str] | None = None,
    overrides_file: Path | None = None,
    feedback_file: Path | None = None,
) -> dict[str, Any]:
    """Compute anti-fatigue, QA-feedback-adjusted, monoculture-capped selection weights across hook genes."""
    pk = (page_key or "").strip().lower()
    attr_genes: dict[str, dict[str, Any]] = {}
    if isinstance(attribution, dict):
        for g in attribution.get("genes") or []:
            if isinstance(g, dict) and g.get("gene_id") and g.get("gene_id") != "hook::legacy_untagged":
                attr_genes[str(g["gene_id"])] = g

    candidates: list[str] = [g["gene_id"] for g in HOOK_GENE_CATALOG]
    for gid in attr_genes:
        if gid not in candidates:
            candidates.append(gid)

    # Phase 3 Closed-Loop: apply per-page/global gene overrides + structured QA feedback modifiers
    qa_mods: dict[str, float] = {}
    qa_statuses: dict[str, str] = {}
    try:
        import qa_closed_loop as _qcl
        mod_info = _qcl.compute_qa_gene_modifiers(
            page_key=pk,
            feedback_file=feedback_file,
            overrides_file=overrides_file if overrides_file is not None else GENE_OVERRIDES_FILE,
        )
        qa_mods = mod_info.get("multipliers") or {}
        qa_statuses = mod_info.get("statuses") or {}
    except Exception:
        qa_mods = {}
        qa_statuses = {}

    recent_tail = [str(x) for x in (recent_gene_ids or [])[-2:] if x]
    weights: dict[str, float] = {}
    grades: dict[str, str] = {}
    blacklisted: list[str] = []
    for gid in candidates:
        g_info = attr_genes.get(gid) or {}
        grade = str(g_info.get("grade") or "TEST").upper()
        if grade not in _GRADE_SELECTION_WEIGHTS:
            grade = "TEST"
        w = float(g_info.get("selection_weight") or _GRADE_SELECTION_WEIGHTS[grade])
        if gid in recent_tail:
            w *= 0.5
        if gid in qa_mods:
            mult = float(qa_mods[gid])
            if mult <= 0.0:
                blacklisted.append(gid)
                weights[gid] = 0.0
                grades[gid] = "BLACKLISTED"
                continue
            w *= mult
        weights[gid] = round(max(0.01, w), 6)
        grades[gid] = grade

    sharpened = {k: (0.0 if v <= 0.0 else pow(v, 1.35)) for k, v in weights.items()}
    total_w = sum(sharpened.values()) or 1.0
    probs: dict[str, float] = {k: v / total_w for k, v in sharpened.items()}
    active_keys = [k for k, v in weights.items() if v > 0.0]
    if len(active_keys) >= 3:
        for _ in range(12):
            excess = sum(max(0.0, probs[k] - _MONOCULTURE_MAX_PROB) for k in active_keys)
            if excess <= 1e-9:
                break
            uncapped = [k for k in active_keys if probs[k] < _MONOCULTURE_MAX_PROB - 1e-9]
            if not uncapped:
                break
            uncapped_sum = sum(probs[k] for k in uncapped)
            for k in active_keys:
                if probs[k] > _MONOCULTURE_MAX_PROB:
                    probs[k] = _MONOCULTURE_MAX_PROB
                elif uncapped_sum > 0:
                    probs[k] += excess * (probs[k] / uncapped_sum)
                else:
                    probs[k] += excess / len(uncapped)

    return {
        "ok": True,
        "page_key": pk,
        "weights": weights,
        "probabilities": {k: round(v, 6) for k, v in probs.items()},
        "grades": grades,
        "penalized_recent": recent_tail,
        "blacklisted": blacklisted,
        "qa_modifiers": qa_statuses,
    }


def select_weighted_hook_gene(
    page_key: str,
    *,
    attribution: dict[str, Any] | None = None,
    recent_gene_ids: list[str] | None = None,
    rng: Any = None,
) -> dict[str, Any]:
    """Select a hook gene using Auto-Winner weights, recency penalty, and monoculture cap."""
    computed = compute_gene_selection_weights(attribution, page_key=page_key, recent_gene_ids=recent_gene_ids)
    probs_map: dict[str, float] = computed["probabilities"]
    gene_ids = list(probs_map.keys())
    prob_vals = [probs_map[g] for g in gene_ids]
    r = rng if rng is not None else random.Random()
    chosen_gid = r.choices(gene_ids, weights=prob_vals, k=1)[0]
    grade = computed["grades"].get(chosen_gid, "TEST")
    weight = computed["weights"].get(chosen_gid, 1.0)
    prob = probs_map.get(chosen_gid, 0.0)
    cat = _GENE_CATALOG_BY_ID.get(chosen_gid) or {}
    label = str(cat.get("hook_label") or chosen_gid)
    penalized = chosen_gid in (computed.get("penalized_recent") or [])
    reason = f"Grade={grade} (w={weight:.2f}, p={prob * 100:.1f}%)" + (" [recency-cooled 0.5x]" if penalized else "")
    return {
        "gene_id": chosen_gid,
        "hook_label": label,
        "grade": grade,
        "weight": round(weight, 4),
        "probability": round(prob, 4),
        "reason": reason,
    }

_AP_LOCK = threading.Lock()
_AP_STATE: dict[str, Any] = {
    "running": False,
    "stage": "idle",
    "stage_detail": "Standing by — will produce next winning Reel automatically within your daily cap",
    "current_title": "",
    "last_run_ts": 0.0,
    "next_check_ts": 0.0,
    "last_output_file": "",
    "last_scheduled_for": "",
    "last_error": "",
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


def diagnose_bottleneck(funnel: dict[str, Any]) -> dict[str, Any]:
    """Deterministic Theory-of-Constraints bottleneck diagnosis from live funnel telemetry."""
    hold = funnel.get("hold_3s_pct")
    us_pct = funnel.get("us_pct")
    c2atc = funnel.get("click_to_atc_pct")
    atc2ord = funnel.get("atc_to_order_pct")
    views = int(funnel.get("views") or 0)

    if views > 0 and hold is not None and hold < 34.0:
        return {
            "id": "hook_hold_3s",
            "severity": "warn",
            "label": f"3-Second Hook Hold ({hold}% < 35% target)",
            "action": "Test faster 0.0s–1.8s visual pattern interrupts with the physical bottle in frame #1 (never static talking head).",
        }
    if us_pct is not None and us_pct < 75.0:
        return {
            "id": "us_geo_share",
            "severity": "warn",
            "label": f"US Buyer Geo Share ({us_pct}% < 75% target)",
            "action": "Anchor spoken hooks & captions explicitly in US stores & cities ('en Costco/Walmart de EE. UU.', 'Amazon Estados Unidos') to push US share above 80%.",
        }
    if c2atc is not None and c2atc < 10.0:
        return {
            "id": "click_to_atc",
            "severity": "warn",
            "label": f"Amazon Click-to-ATC ({c2atc}% < 10% target)",
            "action": "Pre-frame the English Amazon listing ('Rootation Berberine Gummies', ~$32-$40 for 60 gummies) in video & DMs so buyers don't bounce on Amazon.",
        }
    if atc2ord is not None and atc2ord < 18.0:
        return {
            "id": "atc_to_order",
            "severity": "warn",
            "label": f"Cart-to-Order Checkout ({atc2ord}% < 18% target)",
            "action": "Address 'no credit card' (Walmart Amazon Gift Card) and skeptic objections proactively in Reels & Block 3/4 replies.",
        }
    return {
        "id": "scale_winning_volume",
        "severity": "ok",
        "label": "Volume Scaling (75/25 Rule on Winning Genes)",
        "action": "Funnel ratios are healthy — double down 75% on proven WINNING hooks (Costco/Walmart 4-in-1, 9PM sugar cravings, Age 45+) and 25% on #1 Clientele DNA objection tests.",
    }


def load_strategy_state(
    *,
    experiments_file: Path | None = None,
    custom_exps_file: Path | None = None,
    gene_overrides_file: Path | None = None,
) -> dict[str, Any]:
    raw = _read_json(experiments_file or EXPERIMENTS_FILE, {})
    exps_raw = raw.get("experiments") or []
    vars_raw = raw.get("variants") or []
    snaps_raw = raw.get("telemetry_snapshots") or []
    decs_raw = raw.get("decision_log") or []
    genes_raw = raw.get("gene_memory") or []

    overrides = _read_json(gene_overrides_file or GENE_OVERRIDES_FILE, {})
    if not isinstance(overrides, dict):
        overrides = {}

    # Apply phone-side gene status overrides cleanly
    genes: list[dict[str, Any]] = []
    for g in genes_raw:
        if not isinstance(g, dict):
            continue
        item = dict(g)
        gid = f"{item.get('gene_key', '')}::{item.get('gene_value', '')}"
        item["gene_id"] = gid
        if gid in overrides:
            item["status"] = overrides[gid]
        item["status"] = str(item.get("status") or "ACTIVE").upper()
        genes.append(item)

    winning = [g for g in genes if g["status"] in ("WINNING", "VALIDATED")]
    blacklisted = [g for g in genes if g["status"] in ("BLACKLISTED", "KILLED")]
    active_genes = [g for g in genes if g["status"] == "ACTIVE"]

    winning.sort(key=lambda g: (-(int(g.get("wins") or 0)), -(float(g.get("avg_hold_3s_pct") or 0))))
    blacklisted.sort(key=lambda g: (-(int(g.get("kills") or 0)), str(g.get("gene_key") or "")))

    # Index latest snapshot & latest decision per variant_id
    latest_snap: dict[str, dict[str, Any]] = {}
    for s in snaps_raw:
        vid = s.get("variant_id")
        if vid:
            latest_snap[vid] = s

    latest_dec: dict[str, dict[str, Any]] = {}
    for d in decs_raw:
        vid = d.get("variant_id")
        if vid:
            latest_dec[vid] = d

    variants_by_exp: dict[str, list[dict[str, Any]]] = {}
    for v in vars_raw:
        vid = str(v.get("variant_id") or "")
        eid = str(v.get("exp_id") or "")
        sn = latest_snap.get(vid) or {}
        dc = latest_dec.get(vid) or {}
        rec = {
            "variant_id": vid,
            "exp_id": eid,
            "channel": v.get("channel") or v.get("platform") or "",
            "lens_link_name": v.get("lens_link_name") or "",
            "views": int(sn.get("views") or 0),
            "hold_3s_pct": sn.get("hold_3s_pct"),
            "avg_watch_sec": sn.get("avg_watch_sec"),
            "lens_clicks": int(sn.get("lens_clicks") or 0),
            "atc": int(sn.get("added_to_cart") or 0),
            "verdict": dc.get("verdict") or "TRACKING",
            "rationale": (dc.get("rationale") or "")[:140],
        }
        variants_by_exp.setdefault(eid, []).append(rec)

    experiments: list[dict[str, Any]] = []
    for e in exps_raw:
        eid = str(e.get("exp_id") or "")
        vlist = sorted(variants_by_exp.get(eid) or [], key=lambda x: -x["views"])
        experiments.append({
            "exp_id": eid,
            "status": str(e.get("status") or "RUNNING").upper(),
            "created_at": str(e.get("created_at") or "")[:10],
            "target_bottleneck": str(e.get("target_bottleneck") or ""),
            "isolated_variable": str(e.get("isolated_variable") or ""),
            "prediction": str(e.get("falsifiable_prediction") or ""),
            "credits_spent": int(e.get("credits_spent") or 0),
            "variants_count": len(vlist),
            "top_views": max((x["views"] for x in vlist), default=0),
            "variants": vlist[:6],
            "source": "ledger",
        })

    custom_exps = _read_json(custom_exps_file or CUSTOM_EXPS_FILE, [])
    if isinstance(custom_exps, list):
        for ce in custom_exps:
            if isinstance(ce, dict):
                experiments.insert(0, ce)

    experiments.reverse()  # Newest / custom first (keep custom at top)
    # Put custom first, then newest ledger experiments
    custom_only = [e for e in experiments if e.get("source") == "phone"]
    ledger_only = [e for e in experiments if e.get("source") != "phone"]
    experiments = list(reversed(custom_only)) + ledger_only

    return {
        "experiments": experiments,
        "genes": {
            "total": len(genes),
            "winning": winning,
            "blacklisted": blacklisted,
            "active": active_genes,
        },
        "counts": {
            "experiments": len(experiments),
            "running": sum(1 for e in experiments if e.get("status") == "RUNNING"),
            "variants": len(vars_raw),
            "snapshots": len(snaps_raw),
            "decisions": len(decs_raw),
            "winning_genes": len(winning),
            "blacklisted_genes": len(blacklisted),
        },
    }


def update_gene_status(
    gene_id: str,
    status: str,
    *,
    page_key: str = "",
    gene_overrides_file: Path | None = None,
) -> dict[str, Any]:
    st = (status or "").strip().upper()
    if st not in ("WINNING", "BLACKLISTED", "ACTIVE"):
        return {"ok": False, "error": "status must be WINNING, BLACKLISTED, or ACTIVE"}
    if not gene_id or "::" not in gene_id:
        return {"ok": False, "error": "Invalid gene_id"}
    p = gene_overrides_file or GENE_OVERRIDES_FILE
    cur = _read_json(p, {})
    if not isinstance(cur, dict):
        cur = {}
    pk = str(page_key or "").strip().lower()
    store_key = f"{pk}::{gene_id}" if pk and not gene_id.startswith(f"{pk}::") else gene_id
    cur[store_key] = st
    _write_json(p, cur)
    return {"ok": True, "gene_id": gene_id, "store_key": store_key, "page_key": pk, "status": st}


def create_phone_experiment(
    *,
    title: str,
    target_bottleneck: str,
    isolated_variable: str,
    arm_a_hook: str,
    arm_b_hook: str = "",
    visual_prompt: str = "",
    prediction: str = "",
    custom_exps_file: Path | None = None,
) -> dict[str, Any]:
    t = (title or "").strip()
    if not t or not (arm_a_hook or "").strip():
        return {"ok": False, "error": "Experiment title and Arm A hook are required"}
    p = custom_exps_file or CUSTOM_EXPS_FILE
    items = _read_json(p, [])
    if not isinstance(items, list):
        items = []
    exp_id = f"EXP-P{len(items) + 1:02d}"
    rec = {
        "exp_id": exp_id,
        "title": t[:90],
        "status": "RUNNING",
        "created_at": time.strftime("%Y-%m-%d", time.localtime()),
        "target_bottleneck": (target_bottleneck or "US Geo % + 150% Bio Conversion").strip()[:120],
        "isolated_variable": (isolated_variable or t).strip()[:160],
        "prediction": (prediction or "Beat 37.4% 3s hold and push US click share > 80%").strip()[:180],
        "arm_a_hook": arm_a_hook.strip(),
        "arm_b_hook": arm_b_hook.strip(),
        "visual_prompt": visual_prompt.strip(),
        "credits_spent": 0,
        "variants_count": 2 if arm_b_hook.strip() else 1,
        "top_views": 0,
        "variants": [],
        "source": "phone",
    }
    items.append(rec)
    _write_json(p, items)
    return {"ok": True, "experiment": rec}


def _hook_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9áéíóúüñ]+", " ", (text or "").lower())
    stop = {"para", "como", "pero", "este", "esta", "esto", "aqui", "solo", "mas", "con", "sin", "por", "las", "los", "una", "que", "del"}
    return {w for w in cleaned.split() if len(w) >= 4 and w not in stop}


def reconcile_phone_experiments(
    *,
    custom_exps_file: Path | None = None,
    meta_cache_file: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Closed-loop telemetry hydrator: joins block9_experiments.json against block8_meta_cache.json
    and published_reels so EXP-P01/EXP-P02 record real top_views, top_comments, comment_rate_pct, and variants."""
    exp_path = custom_exps_file or CUSTOM_EXPS_FILE
    items = _read_json(exp_path, [])
    if not isinstance(items, list) or not items:
        return {"ok": True, "updated": 0, "experiments": []}

    mcache = _read_json(meta_cache_file or block8_insights.META_CACHE_FILE, {})
    meta_reels = list(mcache.get("reels") or mcache.get("top_reels") or []) if isinstance(mcache, dict) else []

    pub_rows: list[dict[str, Any]] = []
    p_db = Path(db_path) if db_path else block7_publisher.STATE_DB
    if p_db.exists():
        try:
            conn = sqlite3.connect(str(p_db), timeout=10.0)
            try:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "published_reels" in tables:
                    for fn, cap, pname, ts_val in conn.execute(
                        "SELECT filename, caption, page_name, ts FROM published_reels ORDER BY ts DESC LIMIT 200"
                    ).fetchall():
                        pub_rows.append({"filename": fn or "", "caption": cap or "", "page_name": pname or "", "ts": float(ts_val or 0.0)})
            finally:
                conn.close()
        except Exception:
            pass

    updated = 0
    for exp in items:
        if not isinstance(exp, dict):
            continue
        eid = str(exp.get("exp_id") or "").lower()
        arm_a_toks = _hook_tokens(str(exp.get("arm_a_hook") or ""))
        arm_b_toks = _hook_tokens(str(exp.get("arm_b_hook") or ""))
        title_toks = _hook_tokens(str(exp.get("title") or ""))
        all_toks = arm_a_toks | arm_b_toks | title_toks

        matched_variants: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for r in meta_reels:
            if not isinstance(r, dict):
                continue
            cap = str(r.get("caption") or "")
            fn = str(r.get("filename") or "")
            hay = f"{cap} {fn}".lower()
            cap_toks = _hook_tokens(hay)
            overlap_a = len(arm_a_toks & cap_toks)
            overlap_b = len(arm_b_toks & cap_toks)
            direct_id = bool(eid and eid in hay)
            if not (direct_id or overlap_a >= 2 or overlap_b >= 2 or len(all_toks & cap_toks) >= 3):
                continue
            vkey = f"{str(r.get('page_key') or '').lower()}:{cap[:48].lower()}"
            if vkey in seen_keys:
                continue
            seen_keys.add(vkey)
            views_i = int(r.get("views") or 0)
            cmts_i = int(r.get("comments") or 0)
            arm_label = "A" if overlap_a >= overlap_b else "B"
            matched_variants.append({
                "arm": arm_label,
                "page_key": str(r.get("page_key") or ""),
                "caption": cap[:90],
                "filename": fn,
                "views": views_i,
                "comments": cmts_i,
                "comment_rate_pct": round(100.0 * cmts_i / views_i, 3) if views_i > 0 else 0.0,
                "hold_3s_pct": r.get("hold_3s_pct"),
            })

        # Fallback: record published_reels filenames matching exp_id even before Meta Insights syncs views
        for pr in pub_rows:
            hay = f"{pr['filename']} {pr['caption']}".lower()
            if eid and eid in hay:
                vkey = f"pub:{pr['filename'].lower()}"
                if vkey not in seen_keys:
                    seen_keys.add(vkey)
                    matched_variants.append({
                        "arm": "A",
                        "page_key": str(pr["page_name"]).lower(),
                        "caption": str(pr["caption"])[:90],
                        "filename": pr["filename"],
                        "views": 0,
                        "comments": 0,
                        "comment_rate_pct": 0.0,
                        "hold_3s_pct": None,
                    })

        if matched_variants:
            matched_variants.sort(key=lambda x: (-x["comment_rate_pct"], -x["views"]))
            exp["variants"] = matched_variants[:12]
            exp["variants_count"] = len(matched_variants)
            exp["top_views"] = max(v["views"] for v in matched_variants)
            exp["top_comments"] = max(v["comments"] for v in matched_variants)
            exp["best_comment_rate_pct"] = max(v["comment_rate_pct"] for v in matched_variants)
            exp["reconciled_at"] = time.time()
            updated += 1

    if updated > 0:
        _write_json(exp_path, items)
    return {"ok": True, "updated": updated, "experiments": items}


def _default_visual_for_page(page_key: str) -> str:
    pk = (page_key or "sofia").strip().lower()
    if pk == "carlos":
        return (
            "Handheld smartphone video in warm US home kitchen, 50yo US Hispanic man with salt-and-pepper beard "
            "in navy henley holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level, "
            "natural window light, slight handheld sway."
        )
    if pk == "lupita":
        return (
            "Handheld smartphone selfie in home kitchen, lively 67yo Mexican-American grandmother "
            "holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level, "
            "natural window light, slight handheld sway."
        )
    if pk == "elena":
        return (
            "Handheld smartphone selfie in sunlit Miami kitchen, warm 52yo Colombian-American woman with tortoiseshell glasses "
            "and dark curly low bun in soft coral blouse holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level, "
            "natural Florida morning window light, slight handheld sway."
        )
    if pk == "hector":
        return (
            "Handheld smartphone video inside a parked white Texas delivery van cab in daylight, 44yo Salvadoran-American man "
            "in plain navy cap and charcoal polo holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level next to his blue lunch cooler, "
            "bright windshield daylight, slight handheld sway."
        )
    if pk == "marisol":
        return (
            "Handheld smartphone selfie at a bright Orlando hair-stylist station, lively 41yo Puerto Rican-American woman "
            "with voluminous chestnut-auburn curls in matte black stylist apron over terracotta top holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level, "
            "warm natural daylight, slight handheld sway."
        )
    return (
        "Handheld smartphone selfie in bright US home kitchen, 48yo US Hispanic woman "
        "holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level, "
        "natural window light, slight handheld sway."
    )


def parse_ab_brief_output(raw: str, *, page_key: str = "sofia") -> dict[str, str]:
    txt = (raw or "").strip()
    def grab(tag: str) -> str:
        m = re.search(rf"{tag}\s*:\s*(.+?)(?=\n\s*[A-Z_]+\s*:|\Z)", txt, re.I | re.S)
        return block2_ai.sanitize_plain_text(m.group(1)) if m else ""
    pg = pages_registry.get_page(page_key or "sofia") or {}
    pk = str(pg.get("page_key") or page_key or "sofia").strip().lower()
    pg_name = str(pg.get("page_name") or pk.title())
    return {
        "title": grab("TITLE") or f"Next {pg_name} A/B Hook Test",
        "hypothesis": grab("HYPOTHESIS"),
        "isolated_variable": grab("VARIABLE"),
        "arm_a_hook": grab("ARM_A"),
        "arm_b_hook": grab("ARM_B"),
        "visual_prompt": grab("VISUAL") or _default_visual_for_page(pk),
    }


def generate_ai_growth_brief(*, page_key: str = "", brief_file: Path | None = None) -> dict[str, Any]:
    """Use $0 Pocket Station AI grounded in WINNING/BLACKLISTED genes + live funnel + Clientele DNA to design the next A/B test."""
    pg = pages_registry.get_page(page_key or "sofia") or {}
    pk = str(pg.get("page_key") or page_key or "sofia").strip().lower()
    pg_name = str(pg.get("page_name") or pk.title())
    pg_audience = str(pg.get("audience") or "US Latino wellness buyers")
    pg_voice = str(pg.get("voice_style") or "warm authentic US Spanish")
    b8 = block8_insights.collect_block8_status()
    funnel = b8["funnel"]
    bneck = diagnose_bottleneck(funnel)
    strat = load_strategy_state()
    dna = buyer_memory.build_clientele_dna()

    wins_txt = ", ".join(f"{g['gene_key']}={g['gene_value']}" for g in strat["genes"]["winning"][:6])
    kills_txt = ", ".join(f"{g['gene_key']}={g['gene_value']}" for g in strat["genes"]["blacklisted"][:6])
    top_obj = (dna.get("top_objections") or [{}])[0].get("label", "Asking price / how to order on Amazon US") if dna.get("top_objections") else "Asking price / Amazon US"
    mined = mine_live_objections(limit=5)
    top3_live = [c for c in (mined.get("top_objections") or []) if int(c.get("count") or 0) > 0][:3]
    live_obj_txt = "; ".join(
        f"{c['label']} ({c['count']}x, ex: \"{c['examples'][0][:70]}\")" if c.get("examples") else f"{c['label']} ({c['count']}x)"
        for c in top3_live
    ) or top_obj

    persona_visual_cue = (
        "50yo US Hispanic man with salt-and-pepper beard in navy henley"
        if pk == "carlos"
        else ("67yo Mexican-American grandmother" if pk == "lupita" else "48yo US Hispanic woman")
    )

    attr_directive = ""
    try:
        attr = b8.get("hook_attribution") if isinstance(b8, dict) else None
        if isinstance(attr, dict) and attr.get("genes"):
            wins_attr = [
                f"{g['gene_id']} (${g.get('est_revenue_usd', 0):.2f}, RPM ${g.get('rpm_per_1k_views', 0):.2f}, {g.get('hold_3s_pct', 0)}% 3s)"
                for g in attr["genes"]
                if g.get("grade") in ("WINNER", "SCALE") and g.get("gene_id") != "hook::legacy_untagged"
            ][:3]
            prunes_attr = [
                str(g["gene_id"])
                for g in attr["genes"]
                if g.get("grade") == "PRUNE" and g.get("gene_id") != "hook::legacy_untagged"
            ][:3]
            parts = []
            if wins_attr:
                parts.append(f"CLONE WINNERS: {'; '.join(wins_attr)}")
            if prunes_attr:
                parts.append(f"AVOID PRUNED: {', '.join(prunes_attr)}")
            if parts:
                attr_directive = f"REVENUE ATTRIBUTION DIRECTIVE: {' | '.join(parts)}\n"
    except Exception:
        attr_directive = ""

    prompt = (
        f"You are Rootation's Chief Growth Strategist for {pg_name} ({pg_audience} — {pg_voice}, selling sugar-free Berberine + Ceylon Cinnamon gummies on Amazon EE. UU., 150% Bio commission).\n"
        f"LIVE FUNNEL: {funnel['views']:,} views, {funnel.get('hold_3s_pct')}% 3s hold, {funnel.get('us_pct')}% US clicks, {funnel['atc']} ATC, {funnel['orders']} orders (${funnel['sales_usd']:.2f}).\n"
        f"TIGHTEST BOTTLENECK: {bneck['label']} — {bneck['action']}\n"
        f"TOP REAL CLIENTELE DNA OBJECTION: {top_obj}\n"
        f"TOP 3 LIVE BUYER OBJECTIONS TO ANSWER: {live_obj_txt}\n"
        f"PROVEN WINNING GENES TO KEEP: {wins_txt}\n"
        f"BLACKLISTED ANTI-PATTERNS (STRICTLY FORBIDDEN): {kills_txt}\n"
        f"{attr_directive}\n"
        "Design ONE high-leverage A/B Reel Hook Experiment (Arm A vs Arm B) in this EXACT 6-line format:\n"
        "TITLE: <short 4-7 word experiment title>\n"
        "HYPOTHESIS: <1 crisp falsifiable sentence>\n"
        "VARIABLE: <exact single isolated variable tested>\n"
        "ARM_A: <ONE punchy spoken US Spanish 8s hook, STRICTLY 12-16 words MAX (NEVER over 17 words!), anchors Costco/Walmart/Amazon EE. UU., ZERO medical words>\n"
        "ARM_B: <ONE contrasting spoken US Spanish 8s hook, STRICTLY 12-16 words MAX (NEVER over 17 words!), testing the alternate angle, ZERO medical words>\n"
        f"VISUAL: <1-sentence handheld smartphone English Flow visual prompt referencing the exact {persona_visual_cue} from the attached persona ingredient holding the exact matte burgundy Rootation Berberine Gummies jar from the attached jar ingredient upright at chest-high eye-level, natural window light, NO glossy/cinematic words>\n"
        "Output ONLY those 6 tagged lines."
    )
    t0 = time.monotonic()
    req = urllib.request.Request(
        f"{POCKET_AI_URL}/generate",
        data=json.dumps({"prompt": prompt, "max_tokens": 300}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=45.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as e:
        return {"ok": False, "error": f"Pocket AI error: {str(e)[:180]}"}

    if not data.get("ok"):
        return {"ok": False, "error": f"Pocket AI returned error: {data}"}

    parsed = parse_ab_brief_output(str(data.get("text") or ""), page_key=pk)
    if not parsed["arm_a_hook"]:
        return {"ok": False, "error": "AI brief did not include ARM_A spoken hook"}

    lint_a = block2_ai.lint_flow_prompt(parsed["arm_a_hook"], parsed["visual_prompt"], "hook")
    lint_b = block2_ai.lint_flow_prompt(parsed["arm_b_hook"], parsed["visual_prompt"], "hook") if parsed["arm_b_hook"] else {"ok": True, "errors": [], "word_count": 0, "est_spoken_sec": 0}

    brief = {
        "ok": True,
        "page_key": pk,
        "page_name": pg_name,
        "generated_at": time.time(),
        "generated_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        "latency_ms": int(data.get("latency_ms") or round((time.monotonic() - t0) * 1000)),
        "bottleneck": bneck["label"],
        **parsed,
        "lint_a": lint_a,
        "lint_b": lint_b,
    }
    _write_json(brief_file or LAST_BRIEF_FILE, brief)
    return brief


_FALLBACK_STAGE1_ROTATION: dict[str, int] = {}


def build_deterministic_stage1_brief_fallback(
    page_key: str = "sofia",
    *,
    attribution: dict[str, Any] | None = None,
    recent_gene_ids: list[str] | None = None,
    rng: Any = None,
) -> dict[str, Any]:
    """Deterministic $0 Stage-1 brief fallback using Auto-Winner attribution weights + persona clone templates (100% Flow Pre-Flight PASS)."""
    pg = pages_registry.get_page(page_key or "sofia") or {}
    pk = str(pg.get("page_key") or page_key or "sofia").strip().lower()
    pg_name = str(pg.get("page_name") or pk.title())

    try:
        strat = load_strategy_state()
    except Exception:
        strat = {}
    win_genes = (strat.get("genes") or {}).get("winning") or []
    source_winners: list[dict[str, Any]] = []
    target_bottleneck = "Volume Scaling (75/25 Rule on Winning Genes)"
    b8_attr: dict[str, Any] | None = None
    try:
        b8 = block8_insights.collect_block8_status()
        top_reels = b8.get("top_reels") or []
        source_winners = [
            r for r in top_reels
            if (float(r.get("hold_3s_pct") or 0) >= 38.0 or float(r.get("engagement_rate_pct") or 0) >= 1.3)
        ] or top_reels[:3]
        if b8.get("funnel"):
            target_bottleneck = diagnose_bottleneck(b8["funnel"]).get("label") or target_bottleneck
        ha = b8.get("hook_attribution")
        if isinstance(ha, dict) and ha.get("genes"):
            b8_attr = ha
    except Exception:
        pass

    eff_attr = attribution if attribution is not None else b8_attr
    rot = _FALLBACK_STAGE1_ROTATION.get(pk, 0)
    _FALLBACK_STAGE1_ROTATION[pk] = rot + 1

    visual = _default_visual_for_page(pk)
    if eff_attr is not None or rng is not None:
        sel = select_weighted_hook_gene(pk, attribution=eff_attr, recent_gene_ids=recent_gene_ids, rng=rng)
    else:
        cat_entry = HOOK_GENE_CATALOG[rot % len(HOOK_GENE_CATALOG)]
        weights_meta = compute_gene_selection_weights(None, page_key=pk, recent_gene_ids=recent_gene_ids)
        gid0 = cat_entry["gene_id"]
        sel = {
            "gene_id": gid0,
            "hook_label": cat_entry["hook_label"],
            "grade": weights_meta["grades"].get(gid0, "TEST"),
            "weight": round(weights_meta["weights"].get(gid0, 1.0), 4),
            "probability": round(weights_meta["probabilities"].get(gid0, 1.0 / len(HOOK_GENE_CATALOG)), 4),
            "reason": "Deterministic cold-start rotation across hook gene catalog",
        }

    chosen_gid = sel["gene_id"]
    cat_item = _GENE_CATALOG_BY_ID.get(chosen_gid)
    if cat_item:
        arm_a = str((cat_item.get("templates") or {}).get(pk) or (cat_item.get("templates") or {}).get("sofia") or "")
        title_str = f"{pg_name}: {cat_item['title_suffix']}"
    else:
        pool = _fallback_clone_hooks(pk, pg_name, win_genes, source_winners, count=len(HOOK_GENE_CATALOG))
        passing = [item for item in pool if (item.get("lint") or {}).get("ok")]
        picked = passing[rot % len(passing)] if passing else None
        arm_a = str(picked["arm_a_hook"]) if picked else ""
        title_str = str(picked["title"]) if picked else f"{pg_name}: {sel['hook_label']}"

    if not arm_a:
        voc = "compa" if pk == "carlos" else ("mija" if pk == "lupita" else "amiga")
        arm_a = f"Oye {voc}, ¿sigues gastando cien dólares en Costco? Mira estas dos gomitas sin azúcar."

    alt_candidates = [g for g in HOOK_GENE_CATALOG if g["gene_id"] != chosen_gid]
    alt_cat = alt_candidates[rot % len(alt_candidates)] if alt_candidates else HOOK_GENE_CATALOG[0]
    arm_b = str((alt_cat.get("templates") or {}).get(pk) or (alt_cat.get("templates") or {}).get("sofia") or "")
    if arm_b == arm_a:
        arm_b = ""

    lint_a = block2_ai.lint_flow_prompt(arm_a, visual, role="hook")
    lint_b = block2_ai.lint_flow_prompt(arm_b, visual, role="hook") if arm_b else {"ok": True, "errors": [], "word_count": 0, "est_spoken_sec": 0}

    return {
        "ok": True,
        "page_key": pk,
        "page_name": pg_name,
        "generated_at": time.time(),
        "generated_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        "latency_ms": 0,
        "bottleneck": target_bottleneck,
        "target_bottleneck": target_bottleneck,
        "gene_id": chosen_gid,
        "hook_label": sel["hook_label"],
        "attribution_grade": sel["grade"],
        "selection_weight": sel["weight"],
        "selection_probability": sel["probability"],
        "selection_reason": sel["reason"],
        "draft_source": "deterministic_fallback",
        "title": title_str,
        "hypothesis": f"Weighted hook gene ({chosen_gid}, grade={sel['grade']}) improves 3s hold and LinkTw.in conversion.",
        "isolated_variable": f"Closed-loop hook gene ({chosen_gid})",
        "arm_a_hook": arm_a,
        "arm_b_hook": arm_b,
        "visual_prompt": visual,
        "lint_a": lint_a,
        "lint_b": lint_b,
    }


def _page_views_total(page_key: str) -> int:
    pk = (page_key or "sofia").strip().lower()
    try:
        meta_cache = _read_json(block8_insights.META_CACHE_FILE, {})
        meta_by_page = meta_cache.get("by_page") if isinstance(meta_cache.get("by_page"), dict) else {}
        pm = meta_by_page.get(pk) or ({} if meta_by_page else (meta_cache if pk == "sofia" else {}))
        p_meta_views = int(pm.get("views") or 0)
        if p_meta_views > 0:
            return p_meta_views
        last_sync = _read_json(block8_insights.LAST_SYNC_FILE, {})
        lens_accounts = last_sync.get("lens_accounts") if isinstance(last_sync.get("lens_accounts"), dict) else {}
        la = lens_accounts.get(pk) if isinstance(lens_accounts.get(pk), dict) else {}
        return int(la.get("views_30d") or 0)
    except Exception:
        return 0


def _pick_callout_badge(brief: dict[str, Any], pk: str) -> str:
    txt = " ".join([
        str(brief.get("title") or ""),
        str(brief.get("arm_a_hook") or ""),
        str(brief.get("isolated_variable") or ""),
        str(brief.get("bottleneck") or ""),
    ]).lower()
    if any(k in txt for k in ("costco", "precio", "caro", "100", "pastilla")):
        return "$100 Costco ❌ → 2 Gomitas ✅"
    if any(k in txt for k in ("9pm", "9 pm", "noche", "antojo", "pan dulce", "cena")):
        return "Antojo 9 PM ❌ → 0g Azúcar ✅"
    if any(k in txt for k in ("azúcar", "azucar", "canela", "ceylan", "berberina")):
        return "0g Azúcar · Berberina + Canela ✅"
    if any(k in txt for k in ("amazon", "envío", "envio", "walmart")):
        return "2 Gomitas · Amazon EE. UU. ✅"
    return "0g Azúcar · Berberina + Canela ✅"


def _get_effective_page_limits(page_key: str) -> dict[str, Any]:
    pk = (page_key or "sofia").strip().lower()
    fn = getattr(pages_registry, "get_effective_page_limits", None)
    if callable(fn):
        try:
            res = fn(pk, views_total=_page_views_total(pk))
            if isinstance(res, dict) and "daily_reel_cap" in res:
                return res
        except Exception as e:
            logging.warning("block9 _get_effective_page_limits(%s) error: %s", pk, e)
    pg = pages_registry.get_page(pk)
    default_cap = 4 if pk == "sofia" else (3 if pk == "carlos" else 2)
    return {
        "daily_reel_cap": max(1, int(pg.get("daily_reel_cap") or default_cap)),
        "daily_credit_cap": int(pg.get("daily_credit_cap") or 0),
        "takes_per_reel": max(1, min(4, int(pg.get("takes_per_reel") or 3))),
        "ramp_stage": 1,
        "ramp_label": "Warmup D1-4 -> 4/day" if pk == "lupita" else "Full",
        "prime_slots_utc": [],
    }


def _get_effective_fleet_reel_cap(cfg: dict[str, Any] | None = None) -> int:
    c = cfg or load_autopilot_config()
    explicit = int(c.get("max_reels_per_day") or 0)
    if explicit > 0:
        return explicit
    total = 0
    for pg in pages_registry.get_active_pages():
        pk = str(pg.get("page_key") or "sofia").strip().lower()
        total += max(1, int(_get_effective_page_limits(pk).get("daily_reel_cap") or pg.get("daily_reel_cap") or 1))
    return max(1, total)


def load_autopilot_config(cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_AUTOPILOT_CFG)
    raw = _read_json(cfg_file or AUTOPILOT_CFG_FILE, {})
    if isinstance(raw, dict):
        cfg.update(raw)
    cfg["enabled"] = bool(cfg.get("enabled", True))
    raw_reels = int(cfg.get("max_reels_per_day", 0) or 0)
    cfg["max_reels_per_day"] = 0 if raw_reels <= 0 else max(1, min(14, raw_reels))
    raw_cr = int(cfg.get("max_credits_per_day", 0) or 0)
    cfg["max_credits_per_day"] = 0 if raw_cr <= 0 else max(FLOW_CLIP_COST, min(3000, raw_cr))
    cfg["takes_per_reel"] = max(1, min(4, int(cfg.get("takes_per_reel", 3) or 3)))
    cfg["night_factory_enabled"] = bool(cfg.get("night_factory_enabled", True))
    cfg["smart_ready_first"] = bool(cfg.get("smart_ready_first", True))
    mode = str(cfg.get("auto_publish_mode") or "schedule_prime")
    cfg["auto_publish_mode"] = mode if mode in ("schedule_prime", "ready_only") else "schedule_prime"
    cfg["check_interval_sec"] = max(900, min(21600, int(cfg.get("check_interval_sec", 3600) or 3600)))
    cfg["broll_sec"] = max(2.5, min(5.0, float(cfg.get("broll_sec", 3.5) or 3.5)))
    return cfg


def save_autopilot_config(updates: dict[str, Any], cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = load_autopilot_config(cfg_file)
    if "enabled" in updates:
        cfg["enabled"] = bool(updates["enabled"])
    if "max_reels_per_day" in updates:
        v_reels = int(updates["max_reels_per_day"] or 0)
        cfg["max_reels_per_day"] = 0 if v_reels <= 0 else max(1, min(14, v_reels))
    if "max_credits_per_day" in updates:
        v_cr = int(updates["max_credits_per_day"] or 0)
        cfg["max_credits_per_day"] = 0 if v_cr <= 0 else max(FLOW_CLIP_COST, min(3000, v_cr))
    if "takes_per_reel" in updates:
        cfg["takes_per_reel"] = max(1, min(4, int(updates["takes_per_reel"] or 3)))
    if "night_factory_enabled" in updates:
        cfg["night_factory_enabled"] = bool(updates["night_factory_enabled"])
    if "smart_ready_first" in updates:
        cfg["smart_ready_first"] = bool(updates["smart_ready_first"])
    if "auto_publish_mode" in updates and str(updates["auto_publish_mode"]) in ("schedule_prime", "ready_only"):
        cfg["auto_publish_mode"] = str(updates["auto_publish_mode"])
    if "check_interval_sec" in updates:
        cfg["check_interval_sec"] = max(900, min(21600, int(updates["check_interval_sec"] or 3600)))
    if "broll_sec" in updates:
        cfg["broll_sec"] = max(2.5, min(5.0, float(updates["broll_sec"] or 3.5)))
    _write_json(cfg_file or AUTOPILOT_CFG_FILE, cfg)
    return cfg


def _append_autopilot_log(
    level: str,
    stage: str,
    message: str,
    *,
    credits_used: int = 0,
    reel_built: bool = False,
    file_name: str = "",
    scheduled_for: str = "",
    page_key: str = "",
    log_file: Path | None = None,
) -> None:
    p = log_file or AUTOPILOT_LOG_FILE
    items = _read_json(p, [])
    if not isinstance(items, list):
        items = []
    pk = (page_key or "").strip().lower()
    if not pk and file_name:
        pk = pages_registry.infer_page_key_from_filename(file_name)
    items.insert(0, {
        "ts": time.time(),
        "time": time.strftime("%m-%d %H:%M", time.localtime()),
        "level": level,
        "stage": stage,
        "message": message[:220],
        "credits_used": int(credits_used),
        "reel_built": bool(reel_built),
        "file": file_name,
        "scheduled_for": scheduled_for,
        "page_key": pk,
    })
    _write_json(p, items[:80])


def get_autopilot_log(limit: int = 20, log_file: Path | None = None) -> list[dict[str, Any]]:
    items = _read_json(log_file or AUTOPILOT_LOG_FILE, [])
    return items[:limit] if isinstance(items, list) else []


def get_autopilot_today_usage(log_file: Path | None = None, now: float | None = None) -> dict[str, Any]:
    t_now = time.time() if now is None else now
    items = _read_json(log_file or AUTOPILOT_LOG_FILE, [])
    if not isinstance(items, list):
        return {"reels_24h": 0, "credits_24h": 0, "by_page": {}}
    reels = 0
    credits = 0
    by_page: dict[str, dict[str, int]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        if (t_now - float(it.get("ts") or 0)) <= 86400.0:
            pk = str(it.get("page_key") or "").strip().lower()
            if not pk and it.get("file"):
                pk = pages_registry.infer_page_key_from_filename(str(it.get("file")))
            if it.get("reel_built"):
                reels += 1
                if pk:
                    b = by_page.setdefault(pk, {"reels_24h": 0, "credits_24h": 0})
                    b["reels_24h"] += 1
            cr = int(it.get("credits_used") or 0)
            credits += cr
            if cr and pk:
                b = by_page.setdefault(pk, {"reels_24h": 0, "credits_24h": 0})
                b["credits_24h"] += cr
    return {"reels_24h": reels, "credits_24h": credits, "by_page": by_page}


def can_run_autopilot_now(
    cfg: dict[str, Any],
    usage: dict[str, Any],
    ledger: dict[str, Any],
    page_key: str = "",
    page_effective_cap: int | None = None,
) -> tuple[bool, str]:
    """Fail-closed fleet/page Reel cap, optional credit cap (0=uncapped ROI), and 500 cr emergency floor guard."""
    eff_fleet_cap = int(cfg.get("max_reels_per_day") or 0)
    if eff_fleet_cap <= 0:
        eff_fleet_cap = _get_effective_fleet_reel_cap(cfg)
    if int(usage.get("reels_24h") or 0) >= eff_fleet_cap:
        return False, f"Daily Reel cap reached ({usage['reels_24h']}/{eff_fleet_cap} Reels today)"

    max_cr = int(cfg.get("max_credits_per_day") or 0)
    if max_cr > 0 and (int(usage.get("credits_24h") or 0) + FLOW_CLIP_COST) > max_cr:
        return False, f"Daily credit cap reached ({usage['credits_24h']}/{max_cr} cr today)"

    bal = int(ledger.get("live_balance") or 0)
    # In ROI Uncapped mode (max_credits_per_day == 0), govern ONLY by FLOW_HARD_FLOOR (500 cr),
    # ignoring legacy conservative ledger budget floors (e.g. 20,000 cr).
    floor = FLOW_HARD_FLOOR if max_cr == 0 else max(FLOW_HARD_FLOOR, int(ledger.get("hard_floor_balance") or 0))
    if bal > 0 and (bal - FLOW_CLIP_COST) < floor:
        return False, f"Flow hard credit floor guard ({bal} cr <= floor {floor} cr)"

    pk = (page_key or "").strip().lower()
    if pk:
        p_cap = int(page_effective_cap) if page_effective_cap is not None else int(_get_effective_page_limits(pk).get("daily_reel_cap") or 2)
        p_used = int(((usage.get("by_page") or {}).get(pk) or {}).get("reels_24h") or 0)
        if p_cap > 0 and p_used >= p_cap:
            return False, f"Page '{pk}' daily Reel cap reached ({p_used}/{p_cap} Reels today)"

    return True, "Within ROI & safety limits"


def get_autopilot_status(cfg_file: Path | None = None, log_file: Path | None = None) -> dict[str, Any]:
    cfg = load_autopilot_config(cfg_file)
    usage = get_autopilot_today_usage(log_file)
    now = time.time()
    next_in = max(0, int(_AP_STATE["next_check_ts"] - now)) if (_AP_STATE["next_check_ts"] > now and cfg["enabled"]) else 0
    return {
        "enabled": cfg["enabled"],
        "running": bool(_AP_STATE["running"]),
        "stage": _AP_STATE["stage"],
        "stage_detail": _AP_STATE["stage_detail"],
        "current_title": _AP_STATE["current_title"],
        "last_run_ts": _AP_STATE["last_run_ts"],
        "next_check_in_sec": next_in,
        "last_output_file": _AP_STATE["last_output_file"],
        "last_scheduled_for": _AP_STATE["last_scheduled_for"],
        "last_error": _AP_STATE["last_error"],
        "usage": usage,
        "config": cfg,
        "feed": get_autopilot_log(15, log_file),
    }


def _count_page_published_24h(now_ts: float | None = None) -> dict[str, int]:
    t_now = time.time() if now_ts is None else now_ts
    counts: dict[str, int] = {}
    try:
        conn = block7_publisher.init_publish_db()
        try:
            rows = conn.execute(
                "SELECT asset_id, page_name, filename FROM published_reels WHERE verified=1 AND ts>=?",
                (t_now - 86400.0,),
            ).fetchall()
            pages = pages_registry.load_pages()
            aid_map = {str(p.get("asset_id") or "").strip(): str(p.get("page_key") or "").lower() for p in pages if p.get("asset_id")}
            name_map = {str(p.get("page_name") or "").strip().lower(): str(p.get("page_key") or "").lower() for p in pages if p.get("page_name")}
            for aid, pname, fname in rows:
                pk = aid_map.get(str(aid or "").strip()) or name_map.get(str(pname or "").strip().lower()) or pages_registry.infer_page_key_from_filename(str(fname or ""))
                if pk:
                    counts[pk] = counts.get(pk, 0) + 1
        finally:
            conn.close()
    except Exception as e:
        logging.warning("block9 _count_page_published_24h failed: %s", e)
    return counts


def _count_page_scheduled_next_24h(now_ts: float | None = None) -> dict[str, int]:
    t_now = time.time() if now_ts is None else now_ts
    counts: dict[str, int] = {}
    try:
        for it in block7_publisher.load_schedule() or []:
            if not isinstance(it, dict) or it.get("status") != "scheduled":
                continue
            sts = float(it.get("scheduled_ts") or 0.0)
            if (t_now - 60.0) <= sts <= (t_now + 90000.0):
                pk = str(it.get("page_key") or "").strip().lower() or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
                if pk:
                    counts[pk] = counts.get(pk, 0) + 1
    except Exception as e:
        logging.warning("block9 _count_page_scheduled_next_24h failed: %s", e)
    return counts


def _next_autopilot_page(page_key: str = "") -> dict[str, Any]:
    if (page_key or "").strip():
        return pages_registry.get_page(page_key)
    active_pages = pages_registry.get_active_pages()
    now_ts = time.time()
    usage = get_autopilot_today_usage(now=now_ts)
    by_page_usage = usage.get("by_page") or {}
    pub_24h = _count_page_published_24h(now_ts)
    sched_24h = _count_page_scheduled_next_24h(now_ts)
    uncapped_ranked: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    capped_ranked: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    for idx, pg in enumerate(active_pages):
        pk = str(pg.get("page_key") or "sofia").strip().lower()
        if pages_registry.is_page_block_paused(pk, "autopilot"):
            continue
        eff_cap = int(_get_effective_page_limits(pk).get("daily_reel_cap") or pg.get("daily_reel_cap") or 2)
        built_24h = int((by_page_usage.get(pk) or {}).get("reels_24h") or 0)
        sc = int(sched_24h.get(pk, 0))
        pb = int(pub_24h.get(pk, 0))
        gap = eff_cap - max(built_24h, pb + sc)
        # Largest remaining gap first; break ties by pages with 0 scheduled Reels first so Lupita/Carlos never starve
        sort_key = (-gap, 0 if sc == 0 else 1, sc, idx)
        if built_24h >= eff_cap:
            capped_ranked.append((sort_key, pg))
        else:
            uncapped_ranked.append((sort_key, pg))
    if uncapped_ranked:
        uncapped_ranked.sort(key=lambda pair: pair[0])
        return uncapped_ranked[0][1]
    if capped_ranked:
        capped_ranked.sort(key=lambda pair: pair[0])
        return capped_ranked[0][1]
    return pages_registry.get_page("sofia")


def _next_slot_for_page(page_key: str) -> dict[str, Any] | None:
    pk = (page_key or "sofia").strip().lower()
    fn = getattr(block7_publisher, "next_staggered_prime_slot_for_page", None)
    if callable(fn):
        try:
            slot = fn(pk)
            if isinstance(slot, dict) and slot.get("ts"):
                return slot
        except Exception:
            pass
    slots = block7_publisher.next_us_prime_slots()
    existing_sched = block7_publisher.load_schedule()
    used_ts = {round(float(x.get("scheduled_ts") or 0)) for x in existing_sched if x.get("status") == "scheduled"}
    return next((s for s in slots if round(s["ts"]) not in used_ts), slots[0] if slots else None)


def _get_published_filenames() -> set[str]:
    fn = getattr(block7_publisher, "get_published_filenames", None)
    if callable(fn):
        try:
            return {str(x) for x in (fn() or set()) if x}
        except Exception:
            pass
    try:
        conn = block7_publisher.init_publish_db()
        try:
            rows = conn.execute("SELECT DISTINCT filename FROM published_reels WHERE verified=1").fetchall()
            return {str(r[0]) for r in rows if r and r[0]}
        finally:
            conn.close()
    except Exception:
        return set()


def is_night_factory_active(cfg: dict[str, Any] | None = None, now_ts: float | None = None) -> bool:
    c = cfg or load_autopilot_config()
    if not c.get("night_factory_enabled", True):
        return False
    try:
        return bool(block3_closer.is_us_sleep_window(now_ts=now_ts))
    except Exception:
        return False


def has_urgent_empty_slots() -> bool:
    """True if any active page has 0 scheduled Reels and still has remaining daily gap."""
    now_ts = time.time()
    pub_24h = _count_page_published_24h(now_ts)
    sched_24h = _count_page_scheduled_next_24h(now_ts)
    for pg in pages_registry.get_active_pages():
        pk = str(pg.get("page_key") or "sofia").strip().lower()
        eff_cap = int(_get_effective_page_limits(pk).get("daily_reel_cap") or pg.get("daily_reel_cap") or 2)
        sc = int(sched_24h.get(pk, 0))
        pb = int(pub_24h.get(pk, 0))
        if sc == 0 and (pb + sc) < eff_cap:
            return True
    return False


def _pick_smart_ready_reel(page_key: str) -> dict[str, Any] | None:
    pk = (page_key or "sofia").strip().lower()
    ready_reels = block6_factory.list_ready_reels()
    published = _get_published_filenames()
    active_sched = {
        str(it.get("filename") or "")
        for it in (block7_publisher.load_schedule() or [])
        if isinstance(it, dict) and it.get("status") == "scheduled"
    }
    for r in ready_reels:
        fname = str(r.get("name") or "")
        if not fname:
            continue
        r_pk = str(r.get("page_key") or pages_registry.infer_page_key_from_filename(fname)).strip().lower()
        if r_pk != pk:
            continue
        if not (r.get("qa") or {}).get("passed"):
            continue
        badge = str(r.get("status_badge") or "").upper()
        if badge in ("LIVE", "SCHEDULED") or fname in published or fname in active_sched:
            continue
        return r
    return None


def _append_tournament_log(entry: dict[str, Any], log_file: Path | None = None) -> None:
    p = log_file or (DATA_DIR / "block9_tournament_log.json")
    items = _read_json(p, [])
    if not isinstance(items, list):
        items = []
    items.insert(0, entry)
    _write_json(p, items[:50])


_BROADCAST_BUBBLE_DEFAULTS: dict[str, tuple[str, str]] = {
    "sofia": ("María G.", "¿En Costco cuestan $100?"),
    "carlos": ("Jorge R.", "¿Sirven sin azúcar?"),
    "lupita": ("Elena M.", "¿Dónde las consigo en EE. UU.?"),
}

_OBJECTION_CODE_QUESTIONS: dict[str, str] = {
    "precio_costco": "¿En Costco cuestan $100?",
    "azucar_ingredientes": "¿Sirven sin azúcar?",
    "amazon_envio": "¿Dónde las consigo en EE. UU.?",
    "como_tomar": "¿Cómo se toman las gomitas?",
    "resultados_edad": "¿Sí funcionan con la cena?",
}


def _pick_broadcast_comment_bubble(page_key: str) -> tuple[str, str]:
    """Select a crisp Spanish buyer comment bubble from live objections or persona defaults."""
    pk = (page_key or "sofia").strip().lower()
    default_author, default_q = _BROADCAST_BUBBLE_DEFAULTS.get(pk, ("María G.", "¿En Costco cuestan $100?"))
    try:
        mined = mine_live_objections(limit=5)
        top_objs = (mined or {}).get("top_objections") or []
        if top_objs:
            top0 = top_objs[0]
            for ex in (top0.get("examples") or []):
                q = re.sub(r"\s+", " ", str(ex or "")).strip()
                if ("?" in q or "¿" in q) and 8 <= len(q) <= 90:
                    return default_author, q
            code_q = _OBJECTION_CODE_QUESTIONS.get(str(top0.get("code") or ""))
            if code_q:
                return default_author, code_q
    except Exception:
        pass
    return default_author, default_q


def run_autopilot_cycle(on_event: Any = None, *, force: bool = False, dry_run: bool = False, page_key: str = "") -> dict[str, Any]:
    """Closed-Loop ROI Autopilot: Smart Ready-First (0 cr) -> Best-of-N Tournament -> Video Factory -> Staggered Prime Schedule."""
    def emit(lvl: str, stage: str, msg: str, **kw: Any) -> None:
        _AP_STATE["stage"] = stage
        _AP_STATE["stage_detail"] = msg
        _append_autopilot_log(lvl, stage, msg, **kw)
        if callable(on_event):
            try:
                on_event(lvl, f"[Autopilot] {msg}")
            except Exception:
                pass

    cfg = load_autopilot_config()
    if not cfg["enabled"] and not force:
        return {"ok": True, "skipped": True, "reason": "Autopilot paused"}

    usage = get_autopilot_today_usage()
    ledger = block2_ai.inspect_flow_ledger()
    pg = _next_autopilot_page(page_key=page_key) or {}
    pk = str(pg.get("page_key") or "sofia").strip().lower()
    if pages_registry.is_page_block_paused(pk, "autopilot") and not force:
        reason = f"Page '{pk}' autopilot is frozen/paused"
        _AP_STATE["stage_detail"] = reason
        return {"ok": True, "skipped": True, "reason": reason, "page_key": pk}
    pg_name = str(pg.get("page_name") or pk.title())
    pg_limits = _get_effective_page_limits(pk)

    if not dry_run:
        busy, busy_reason = block3_closer._is_phone_busy_with_chrome_or_locked()
        if busy:
            _AP_STATE["stage_detail"] = f"Deferred: {busy_reason}"
            return {"ok": True, "skipped": True, "reason": busy_reason}
        if block3_closer.get_auto_status().get("running_sweep") or block4_comments.get_auto_status().get("running_sweep"):
            _AP_STATE["stage_detail"] = "Deferred: Block 3/4 sweep active"
            return {"ok": True, "skipped": True, "reason": "Block 3/4 active"}

    if not _AP_LOCK.acquire(blocking=False):
        return {"ok": True, "skipped": True, "reason": "Autopilot cycle already running"}

    try:
        _AP_STATE["running"] = True
        _AP_STATE["last_error"] = ""
        _AP_STATE["current_title"] = ""

        # Step A (Smart Ready-First): check matching READY PASS reel before spending Flow credits
        ready_pick = _pick_smart_ready_reel(pk) if cfg.get("smart_ready_first", True) else None
        if ready_pick:
            # Verify reel cap (0 cr needed, so check reel cap with dummy zero-credit ledger/cap)
            eff_fleet_cap = int(cfg.get("max_reels_per_day") or 0) or _get_effective_fleet_reel_cap(cfg)
            p_used = int(((usage.get("by_page") or {}).get(pk) or {}).get("reels_24h") or 0)
            if not dry_run and (int(usage.get("reels_24h") or 0) >= eff_fleet_cap or p_used >= int(pg_limits["daily_reel_cap"])):
                cap_reason = f"Daily Reel cap reached for {pg_name} ({usage['reels_24h']}/{eff_fleet_cap})"
                _AP_STATE["stage"] = "capped"
                _AP_STATE["stage_detail"] = cap_reason
                return {"ok": True, "skipped": True, "reason": cap_reason}

            open_slot = _next_slot_for_page(pk)
            if dry_run:
                plan_msg = f"Dry-Run PASS ({pg_name}, 0 cr Smart Ready-First): Would schedule '{ready_pick['name']}' -> {open_slot['label'] if open_slot else 'ready_to_post/'}"
                emit("ok", "dry_run_done", plan_msg, page_key=pk)
                return {"ok": True, "dry_run": True, "mode": "smart_ready_first", "credits_used": 0, "page_key": pk, "file": ready_pick["name"], "slot": open_slot}

            emit("ok", "smart_ready_first", f"Smart Ready-First ({pg_name}, 0 cr): Drafting #ad caption for existing PASS Reel {ready_pick['name']}...", page_key=pk)
            cap_res = block7_publisher.draft_reel_caption_ai(ready_pick["name"], angle="Smart Ready-First", page_key=pk)
            caption = cap_res.get("caption") if (cap_res.get("ok") and cap_res.get("lint_ok")) else "Descubre la rutina diaria con Rootation solo en Amazon EE. UU. 🇺🇸 Mira el enlace en mi bio #ad #LatinosEnUSA #AmazonUSA"
            sched_label = "ready_to_post/ (Ready Only)"
            sched_err = ""
            if cfg["auto_publish_mode"] == "schedule_prime" and open_slot:
                sch = block7_publisher.enqueue_scheduled_reel(ready_pick["name"], caption, open_slot["ts"], page_key=pk, auto_gate=True)
                if sch.get("ok"):
                    sched_label = open_slot["label"]
                    _AP_STATE["last_scheduled_for"] = sched_label
                else:
                    sched_err = str(sch.get("error") or "Schedule enqueue failed")[:180]
            _AP_STATE["last_output_file"] = ready_pick["name"]
            if sched_err:
                emit(
                    "warn",
                    "schedule_failed",
                    f"Smart Ready-First ({pg_name}): {ready_pick['name']} ready, schedule failed: {sched_err}",
                    credits_used=0,
                    reel_built=True,
                    file_name=ready_pick["name"],
                    scheduled_for=sched_label,
                    page_key=pk,
                )
            else:
                emit(
                    "ok",
                    "completed",
                    f"Smart Ready-First COMPLETE ({pg_name}, 0 cr): Scheduled {ready_pick['name']} -> {sched_label}",
                    credits_used=0,
                    reel_built=True,
                    file_name=ready_pick["name"],
                    scheduled_for=sched_label,
                    page_key=pk,
                )
            return {"ok": not bool(sched_err), "mode": "smart_ready_first", "credits_used": 0, "page_key": pk, "file": ready_pick["name"], "scheduled_for": sched_label, **({"error": sched_err} if sched_err else {})}

        if not dry_run:
            ok_cap, cap_reason = can_run_autopilot_now(cfg, usage, ledger, page_key=pk, page_effective_cap=pg_limits["daily_reel_cap"])
            if not ok_cap:
                _AP_STATE["stage"] = "capped"
                _AP_STATE["stage_detail"] = cap_reason
                return {"ok": True, "skipped": True, "reason": cap_reason}

        # Stage 1: Check Trojan-Horse Daily-Life ratio first; otherwise $0 AI Strategist Brief + winning-gene fallback
        pg_dl_ratio = float(pg.get("daily_life_ratio") or 0.0)
        brief = None
        if pg_dl_ratio > 0.0 and should_pick_daily_life_slot(pk, pg_dl_ratio):
            rec_eps, rec_sets, _ = _recent_autopilot_history(pk, limit=12)
            ep = pick_daily_life_episode(pk, recent_episode_ids=rec_eps, recent_set_ids=rec_sets)
            if ep:
                ep_lint = block2_ai.lint_flow_prompt(spoken_line=ep["spoken_line"], visual_prompt=ep["visual_prompt"], role="hook")
                if ep_lint.get("ok"):
                    brief = {
                        "ok": True,
                        "title": ep["title"],
                        "arm_a_hook": ep["spoken_line"],
                        "arm_b_hook": "",
                        "visual_prompt": ep["visual_prompt"],
                        "caption": ep.get("caption") or "",
                        "episode_id": ep["episode_id"],
                        "episode_type": ep["episode_type"],
                        "set_id": ep["set_id"],
                        "gene_id": f"daily::{ep['episode_id']}",
                        "hook_label": f"Daily Life: {ep['title']}",
                        "attribution_grade": "CREATOR",
                        "draft_source": "daily_life_bible",
                        "lint_a": ep_lint,
                    }
                    emit("ok", "strategizing", f"Stage 1/5 ({pg_name}): Selected Trojan-Horse {ep['episode_type']} episode '{ep['title']}' ({ep['set_id']})...", page_key=pk)

        if not brief:
            emit("ok", "strategizing", f"Stage 1/5 ({pg_name}): Designing next winning A/B Reel hook from live objections & winning genes ($0)...", page_key=pk)
            for _ in range(2):
                cand = generate_ai_growth_brief(page_key=pk)
                if cand.get("ok") and (cand.get("lint_a") or {}).get("ok"):
                    brief = cand
                    break
                time.sleep(1.0)
            if not brief:
                brief = build_deterministic_stage1_brief_fallback(pk)
                if not brief.get("ok") or not (brief.get("lint_a") or {}).get("ok"):
                    raise RuntimeError("Strategist could not produce a Flow Pre-Flight PASS hook — 0 credits spent")

        is_daily_life = str(brief.get("episode_type") or "") == "daily_life"
        is_soft_bridge = str(brief.get("episode_type") or "") == "soft_bridge"
        include_jar_in_flow = not (is_daily_life or is_soft_bridge)

        title = brief["title"]
        arm_a = brief["arm_a_hook"]
        visual = brief["visual_prompt"]
        _AP_STATE["current_title"] = title
        if brief.get("draft_source") == "deterministic_fallback":
            emit("ok", "brief_ready", f"Stage 1 FALLBACK PASS ({pg_name}) — 0 credits wasted on AI stall!", page_key=pk)
        else:
            emit("ok", "brief_ready", f"Stage 1 PASS ({pg_name}): '{title}' — Hook ({brief['lint_a']['word_count']}w): \"{arm_a}\"", page_key=pk)

        # Pick rotated 4K physical jar B-roll + next staggered US Prime-Time slot
        srcs = block6_factory.list_source_clips()
        broll_list = srcs.get("broll") or []
        broll_pick = broll_list[int(time.time() // 3600) % len(broll_list)] if broll_list else None
        open_slot = _next_slot_for_page(pk)
        n_takes = max(1, min(4, int(cfg.get("takes_per_reel") or pg_limits.get("takes_per_reel") or 3)))

        if dry_run:
            plan_msg = (
                f"Dry-Run PASS ({pg_name}, Best-of-{n_takes} Tournament): Would generate '{title}' ({n_takes} takes) in Flow -> Vision QA Gate -> splice 4K B-roll "
                f"({broll_pick['name'] if broll_pick else 'none'}) -> {cfg['auto_publish_mode']} "
                f"({open_slot['label'] if open_slot else 'ready_to_post/'})"
            )
            emit("ok", "dry_run_done", plan_msg, page_key=pk)
            return {"ok": True, "dry_run": True, "mode": "tournament", "takes_planned": n_takes, "page_key": pk, "brief": brief, "broll": broll_pick["name"] if broll_pick else "", "slot": open_slot}

        # Step B: Best-of-N Creative Tournament in Google Flow + Vision QA Gate
        candidates: list[dict[str, Any]] = []
        failed_takes: list[dict[str, Any]] = []
        takes_attempted = 0
        credits_spent_cycle = 0
        credits_rescued = 0
        bal = int(ledger.get("live_balance") or 0)
        max_cr = int(cfg.get("max_credits_per_day") or 0)
        floor = FLOW_HARD_FLOOR if max_cr == 0 else max(FLOW_HARD_FLOOR, int(ledger.get("hard_floor_balance") or 0))

        for take_idx in range(1, n_takes + 1):
            if bal > 0 and (bal - credits_spent_cycle - FLOW_CLIP_COST) < floor:
                break
            if max_cr > 0 and (int(usage.get("credits_24h") or 0) + credits_spent_cycle + FLOW_CLIP_COST) > max_cr:
                break
            takes_attempted += 1
            if include_jar_in_flow:
                cue = TOURNAMENT_CAMERA_CUES[(take_idx - 1) % len(TOURNAMENT_CAMERA_CUES)]
                take_visual = f"{visual.rstrip('. ')}. {cue}"
            else:
                cue = "Authentic candid handheld smartphone selfie framing, natural real-life lighting, zero product pitch."
                take_visual = f"{visual.rstrip('. ')}. {cue}"
            emit("ok", "generating_flow", f"Stage 2/5 ({pg_name} Take {take_idx}/{n_takes}): Generating 8s 9:16 video in Google Flow ({FLOW_CLIP_COST} cr)...", page_key=pk)
            if include_jar_in_flow:
                fl_start = block2_ai.start_flow_generate_job(
                    spoken_line=arm_a,
                    visual_prompt=take_visual,
                    role="hook",
                    on_event=on_event,
                    page_key=pk,
                )
            else:
                fl_start = block2_ai.start_flow_generate_job(
                    spoken_line=arm_a,
                    visual_prompt=take_visual,
                    role="hook",
                    on_event=on_event,
                    page_key=pk,
                    include_jar=False,
                )
            if not fl_start.get("ok"):
                err_msg = str(fl_start.get("error") or "Flow start blocked")
                failed_takes.append({"take_idx": take_idx, "reason": err_msg})
                emit("warn", "flow_take_failed", f"Take {take_idx}/{n_takes} start skipped ({err_msg}) — continuing tournament", page_key=pk)
                continue

            flow_mp4 = ""
            take_err = ""
            rescued_take = False
            for _ in range(125):
                time.sleep(2.0)
                fj = block2_ai.get_flow_job()
                _AP_STATE["stage_detail"] = f"Stage 2/5 (Take {take_idx}/{n_takes}): {fj.get('stage') or 'Rendering...'}"
                if not fj.get("running"):
                    if fj.get("state") != "done" or not fj.get("file_path"):
                        take_err = str(fj.get("error") or fj.get("stage") or "Flow generation did not download MP4")
                        break
                    flow_mp4 = str(fj["file_path"])
                    rescued_take = bool(fj.get("rescued_paid_credit"))
                    break
            if not flow_mp4:
                reason = take_err or "Flow generation timed out after 250s"
                failed_takes.append({"take_idx": take_idx, "reason": reason})
                take_cr = 0 if "0 credits spent" in reason.lower() else FLOW_CLIP_COST
                credits_spent_cycle += take_cr
                emit("warn", "flow_take_failed", f"Take {take_idx}/{n_takes} failed ({reason}) — continuing tournament", credits_used=take_cr, page_key=pk)
                continue

            credits_spent_cycle += FLOW_CLIP_COST
            if rescued_take:
                credits_rescued += FLOW_CLIP_COST
            emit("ok", "flow_done", f"Take {take_idx}/{n_takes} DONE (-{FLOW_CLIP_COST} cr): {Path(flow_mp4).name}", credits_used=FLOW_CLIP_COST, page_key=pk)
            qa_cand = block6_factory.score_video_candidate_qa(Path(flow_mp4), page_key=pk, hook_text=arm_a, use_ai=True)
            candidates.append({
                "take_idx": take_idx,
                "file_path": flow_mp4,
                "file_name": Path(flow_mp4).name,
                "score": int(qa_cand.get("score") or 0),
                "passed": bool(qa_cand.get("passed")),
                "reasons": qa_cand.get("reasons") or [],
                "camera_cue": cue,
                "rescued_paid_credit": rescued_take,
            })

        if not candidates:
            raise RuntimeError(f"Best-of-{n_takes} Tournament produced 0 valid takes ({len(failed_takes)} failed)")

        winner = max(candidates, key=lambda c: (1 if c["passed"] else 0, c["score"], -c["take_idx"]))
        discarded_files: list[str] = []
        discard_dir = block6_factory.DISCARDED_TAKES_DIR
        for c in candidates:
            if c["file_path"] != winner["file_path"]:
                src_p = Path(c["file_path"])
                if src_p.exists():
                    try:
                        discard_dir.mkdir(parents=True, exist_ok=True)
                        dest_p = discard_dir / src_p.name
                        if dest_p.exists():
                            dest_p = discard_dir / f"{src_p.stem}_{int(time.time())}{src_p.suffix}"
                        shutil.move(str(src_p), str(dest_p))
                        discarded_files.append(dest_p.name)
                    except Exception:
                        pass

        _append_tournament_log({
            "ts": time.time(),
            "time": time.strftime("%m-%d %H:%M", time.localtime()),
            "page_key": pk,
            "page_name": pg_name,
            "title": title,
            "episode_id": str(brief.get("episode_id") or ""),
            "episode_type": str(brief.get("episode_type") or "direct_closer"),
            "set_id": str(brief.get("set_id") or ""),
            "gene_id": str(brief.get("gene_id") or ""),
            "hook_label": str(brief.get("hook_label") or title),
            "attribution_grade": str(brief.get("attribution_grade") or "TEST"),
            "draft_source": brief.get("draft_source") or "pocket_ai",
            "takes_count": len(candidates),
            "takes_attempted": takes_attempted,
            "takes_succeeded": len(candidates),
            "takes_failed": len(failed_takes),
            "failed_takes": failed_takes,
            "credits_rescued": credits_rescued,
            "winner_file": winner["file_name"],
            "winner_score": winner["score"],
            "discarded": discarded_files,
            "candidates": candidates,
        })
        emit("ok", "tournament_winner", f"Tournament Winner ({pg_name}): Take #{winner['take_idx']} ({winner['score']}/100) beat {len(discarded_files)} take(s)", page_key=pk)

        # Stage 3: Block 6 Broadcast Studio 9:16 Reels Factory (pure creator polish for Daily Life; 4K Jar B-roll + badge for Direct Closers)
        out_tag = "DailyLife" if (is_daily_life or is_soft_bridge) else "Bio150"
        out_stem = f"{pk.upper()}_Auto_{time.strftime('%m%d_%H%M')}_{out_tag}"
        if is_daily_life or is_soft_bridge:
            c_author, c_question = "", ""
            use_broll_path = ""
            use_broll_sec = 0.0
            use_badge = ""
            emit("ok", "assembling_reel", f"Stage 3/5 ({pg_name}): Polishing pure {brief.get('episode_type')} 1080x1920 Reel (Karaoke + -14 LUFS, zero product B-roll)...", page_key=pk)
        else:
            c_author, c_question = _pick_broadcast_comment_bubble(pk)
            use_broll_path = broll_pick["path"] if broll_pick else ""
            use_broll_sec = cfg["broll_sec"]
            use_badge = _pick_callout_badge(brief, pk)
            emit("ok", "assembling_reel", f"Stage 3/5 ({pg_name}): Assembling Broadcast Studio 1080x1920 Reel + Karaoke + 4K Jar ({broll_pick['name'] if broll_pick else 'none'})...", page_key=pk)
        bld = block6_factory.start_build_reel_job(
            hook_path=winner["file_path"],
            broll_path=use_broll_path,
            broll_sec=use_broll_sec,
            script_text=arm_a,
            output_name=out_stem,
            page_key=pk,
            normalize_audio=True,
            broadcast_mode=True,
            comment_author=c_author,
            comment_question=c_question,
            callout_badge=use_badge,
            enable_karaoke=True,
            enable_face_safe=True,
            enable_dynamic_zoom=True,
            enable_antidup=True,
            on_event=on_event,
        )
        if not bld.get("started"):
            raise RuntimeError(f"Video Factory blocked: {bld.get('error')}")

        final_file = ""
        for _ in range(90):
            time.sleep(2.0)
            bj = block6_factory.collect_block6_status().get("build_job") or {}
            _AP_STATE["stage_detail"] = f"Stage 3/5 (Factory): {bj.get('stage') or 'Encoding...'}"
            if not bj.get("running"):
                if bj.get("state") != "done" or not bj.get("output_file"):
                    raise RuntimeError(f"Video Factory failed: {bj.get('error')}")
                if not (bj.get("qa") or {}).get("passed"):
                    raise RuntimeError(f"Sentinel QA did not pass on {bj.get('output_file')}")
                final_file = str(bj["output_file"])
                break
        if not final_file:
            raise RuntimeError("Video Factory timed out")
        _AP_STATE["last_output_file"] = final_file

        # Log experiment in Block 9 ledger
        create_phone_experiment(
            title=f"[{pg_name}] {title}",
            target_bottleneck=brief.get("bottleneck") or "Autopilot",
            isolated_variable=brief.get("isolated_variable") or title,
            arm_a_hook=arm_a,
            arm_b_hook=brief.get("arm_b_hook") or "",
            visual_prompt=visual,
            prediction=brief.get("hypothesis") or "",
        )

        # Stage 4: Pure creator engagement caption for Daily Life; compliant #ad 0-link caption for Direct Closers
        if is_daily_life or is_soft_bridge:
            caption = str(brief.get("caption") or "").strip() or f"{arm_a} ¿A quién más le pasa? Cuéntame abajo 👇"
            emit("ok", "drafting_caption", f"Stage 4/5 ({pg_name}): Using organic creator engagement caption for {final_file} (0% pitch)...", page_key=pk)
        else:
            emit("ok", "drafting_caption", f"Stage 4/5 ({pg_name}): Drafting compliant #ad caption for {final_file} ($0)...", page_key=pk)
            cap_res = block7_publisher.draft_reel_caption_ai(final_file, angle=title, page_key=pk)
            caption = cap_res.get("caption") if (cap_res.get("ok") and cap_res.get("lint_ok")) else f"{arm_a} Solo en Amazon EE. UU. 🇺🇸 Mira el enlace en mi bio #ad #LatinosEnUSA #AmazonUSA"

        # Stage 5: Schedule for next staggered US Prime Time (or leave ready_only)
        sched_label = "ready_to_post/ (Ready Only)"
        sched_err = ""
        if cfg["auto_publish_mode"] == "schedule_prime" and open_slot:
            sch = block7_publisher.enqueue_scheduled_reel(final_file, caption, open_slot["ts"], page_key=pk, auto_gate=True)
            if sch.get("ok"):
                sched_label = open_slot["label"]
                _AP_STATE["last_scheduled_for"] = sched_label
            else:
                sched_err = str(sch.get("error") or "Schedule enqueue failed")[:180]

        if sched_err:
            emit(
                "warn",
                "schedule_failed",
                f"Autopilot built {final_file} ({pg_name}), but schedule failed: {sched_err}",
                reel_built=True,
                file_name=final_file,
                scheduled_for=sched_label,
                page_key=pk,
            )
        else:
            emit(
                "ok",
                "completed",
                f"Autopilot COMPLETE ({pg_name}, Best-of-{len(candidates)}): {final_file} ({winner['score']}/100 QA) -> {sched_label}",
                reel_built=True,
                file_name=final_file,
                scheduled_for=sched_label,
                page_key=pk,
            )
        return {
            "ok": not bool(sched_err),
            "mode": "tournament",
            "page_key": pk,
            "file": final_file,
            "scheduled_for": sched_label,
            "title": title,
            "winner_score": winner["score"],
            "takes_count": len(candidates),
            "takes_attempted": takes_attempted,
            "takes_succeeded": len(candidates),
            "takes_failed": len(failed_takes),
            "credits_rescued": credits_rescued,
            "credits_used": credits_spent_cycle,
            "draft_source": brief.get("draft_source") or "pocket_ai",
            **({"error": sched_err} if sched_err else {}),
        }
    except Exception as e:
        msg = str(e)[:220]
        _AP_STATE["last_error"] = msg
        emit("warn", "error", f"Autopilot stopped safely: {msg}", page_key=pk)
        return {"ok": False, "error": msg}
    finally:
        _AP_STATE["running"] = False
        _AP_STATE["last_run_ts"] = time.time()
        _AP_LOCK.release()


def autopilot_daemon_loop(on_event: Any = None) -> None:
    """24/7 ROI Autopilot daemon: Night Factory 15m turbo during US sleep (07:00-13:00 MA), urgent-slot backfill during day."""
    for _ in range(90):  # 180s staggered boot delay so Blocks 3/4/8 stabilize first
        time.sleep(2.0)
    while True:
        try:
            cfg = load_autopilot_config()
            night_active = is_night_factory_active(cfg)
            if cfg["enabled"]:
                if night_active or has_urgent_empty_slots():
                    run_autopilot_cycle(on_event=on_event, force=False, dry_run=False)
                else:
                    _AP_STATE["stage_detail"] = "Daytime standby — all prime slots filled across active pages"
            interval = NIGHT_FACTORY_POLL_SEC if night_active else max(3600, int(cfg.get("check_interval_sec") or 3600))
            _AP_STATE["next_check_ts"] = time.time() + interval
            waited = 0
            while waited < interval:
                time.sleep(5.0)
                waited += 5
                if not load_autopilot_config()["enabled"]:
                    _AP_STATE["next_check_ts"] = 0.0
                    break
            while not load_autopilot_config()["enabled"]:
                time.sleep(5.0)
        except Exception as e:
            _AP_STATE["last_error"] = str(e)[:220]
            if callable(on_event):
                try:
                    on_event("fault", f"[Autopilot] Daemon loop fault: {str(e)[:160]}")
                except Exception:
                    pass
            time.sleep(30.0)


def build_block9_humanized(bneck: dict[str, Any], strat: dict[str, Any], brief: dict[str, Any] | None, ap: dict[str, Any]) -> dict[str, Any]:
    cnt = strat["counts"]
    ap_cfg = ap["config"]
    ap_use = ap["usage"]
    c_bn = {
        "chip": "Actionable" if bneck["severity"] == "warn" else "Scaling",
        "level": bneck["severity"],
        "headline": bneck["label"],
        "detail": bneck["action"],
    }
    c_genes = {
        "chip": f"{cnt['winning_genes']} wins · {cnt['blacklisted_genes']} killed",
        "level": "ok",
        "headline": f"{cnt['winning_genes']} proven WINNING genes locked in, {cnt['blacklisted_genes']} BLACKLISTED anti-patterns blocked.",
        "detail": f"Built from {cnt['snapshots']} empirical snapshots and {cnt['decisions']} recorded verdicts.",
    }
    c_exps = {
        "chip": f"{cnt['running']} running",
        "level": "ok",
        "headline": f"{cnt['experiments']} A/B experiments tracking {cnt['variants']} video variants.",
        "detail": "Follows the 75/25 scale-vs-explore rule using real Amazon Lens & Meta retention data.",
    }
    eff_reels = int(ap_cfg.get("max_reels_per_day") or 0) or _get_effective_fleet_reel_cap(ap_cfg)
    max_cr = int(ap_cfg.get("max_credits_per_day") or 0)
    cr_label = f"{ap_use['credits_24h']}/{max_cr} cr" if max_cr > 0 else f"{ap_use['credits_24h']} cr (ROI Uncapped · {FLOW_HARD_FLOOR} cr floor)"
    takes_n = int(ap_cfg.get("takes_per_reel") or 3)
    night_on = is_night_factory_active(ap_cfg)
    if ap["running"]:
        c_ai = {
            "chip": "Working now",
            "level": "warn",
            "headline": f"Autopilot running ({ap['stage']}): {ap['current_title'] or 'Next Reel'}",
            "detail": ap["stage_detail"],
        }
    elif ap["enabled"]:
        c_ai = {
            "chip": f"ON · {ap_use['reels_24h']}/{eff_reels} Reel",
            "level": "ok",
            "headline": f"ROI Autopilot ACTIVE ({ap_use['reels_24h']}/{eff_reels} Reels · {cr_label} · Best-of-{takes_n}).",
            "detail": ap["stage_detail"] or f"Night Factory {'ACTIVE (15m)' if night_on else 'armed'} · Smart Ready-First {'ON' if ap_cfg.get('smart_ready_first', True) else 'OFF'}.",
        }
    else:
        c_ai = {
            "chip": "Paused",
            "level": "warn",
            "headline": "Full Autopilot paused — manual Strategist mode.",
            "detail": "Tap Start Full Autopilot to run Smart Ready-First + Best-of-3 Tournament automatically.",
        }

    if ap["running"]:
        level, badge = "warn", "Autopilot Building Reel..."
        verdict = f"Autopilot active: {ap['stage_detail']}"
        explain = f"Fleet target: {ap_use['reels_24h']}/{eff_reels} Reels · {cr_label} · Best-of-{takes_n} Tournament."
    elif ap["enabled"]:
        level, badge = "ok", f"ROI Autopilot ON ({ap_use['reels_24h']}/{eff_reels} today)"
        verdict = f"ROI Autopilot ON — {'Night Factory 15m Turbo' if night_active_label(night_on) else bneck['label']}"
        explain = f"Best-of-{takes_n} Tournament · Smart Ready-First (0 cr) · {cr_label} · Mode: {'US Prime-Time Schedule' if ap_cfg['auto_publish_mode'] == 'schedule_prime' else 'Ready Queue Only'}."
    else:
        level, badge = bneck["severity"], f"{cnt['winning_genes']} Winning Genes"
        verdict = f"#1 Growth Lever right now: {bneck['label']}"
        explain = bneck["action"]

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"bottleneck": c_bn, "genes": c_genes, "experiments": c_exps, "brief": c_ai},
        "footer": f"Autopilot {'ON' if ap['enabled'] else 'PAUSED'} · Today {ap_use['reels_24h']}/{eff_reels} Reels ({cr_label}) · Best-of-{takes_n} · {cnt['winning_genes']} Winning Genes",
    }


def night_active_label(flag: bool) -> bool:
    return bool(flag)


def generate_crazy_lab_brief(
    *,
    wild_format: str = "auto",
    custom_idea: str = "",
    page_key: str = "lupita",
    lab_brief_file: Path | None = None,
) -> dict[str, Any]:
    """Generate a wild, pattern-interrupting Creative Sandbox Reel brief for Doña Lupita Sin Filtro ($0 Pocket AI)."""
    pg = pages_registry.get_page(page_key or "lupita") or {}
    pk = str(pg.get("page_key") or page_key or "lupita").strip().lower()
    pg_name = str(pg.get("page_name") or pk.title())
    pg_voice = str(pg.get("voice_style") or "warm authentic US Spanish")
    pg_persona = str(pg.get("persona_asset") or pg.get("reference_photo") or "")
    fmt_pick = next((a for a in CRAZY_LAB_ARCHETYPES if a["id"] == wild_format), None)
    if not fmt_pick:
        fmt_pick = CRAZY_LAB_ARCHETYPES[int(time.time() // 60) % len(CRAZY_LAB_ARCHETYPES)]

    idea_line = f"OWNER CUSTOM WILD IDEA TO INCORPORATE: {custom_idea.strip()[:220]}\n" if (custom_idea or "").strip() else ""
    prompt = (
        f"You are the Crazy Creative Director for '{pg_name}' ({pg_voice}).\n"
        "This is our WILD VIRAL LAB PAGE on US Hispanic Facebook Reels — we test hilarious, unforgettable, zero-filter 8-second micro-scenarios!\n"
        f"SELECTED WILD ARCHETYPE: {fmt_pick['label']} — {fmt_pick['vibe']}\n"
        f"{idea_line}\n"
        "Create ONE hilarious, viral, pattern-interrupting 8-second Doña Lupita scenario in this EXACT 5-line format:\n"
        "TITLE: <catchy 4-6 word title>\n"
        "ANGLE: <1 short phrase naming the crazy viral mechanic>\n"
        "HOOK: <ONE hilarious punchy US Spanish 8s spoken line by Doña Lupita ('Mija'/'Hijo'), STRICTLY 12-16 words MAX (NEVER over 17 words!), ZERO medical words (no medicina/cura/diabetes/insulina), high shareability!>\n"
        "VISUAL: <1-sentence candid handheld iPhone English Google Flow prompt referencing the exact fiery 67-year-old Mexican-American grandmother from the attached persona ingredient holding the exact matte burgundy Rootation Berberine Gummies jar from the attached jar ingredient upright at chest-high eye-level, natural lighting, NO glossy/cinematic words>\n"
        "WHY_VIRAL: <1 crisp sentence explaining why US Latino viewers will share/tag their mom/aunt>\n"
        "Output ONLY those 5 tagged lines."
    )
    t0 = time.monotonic()
    req = urllib.request.Request(
        f"{POCKET_AI_URL}/generate",
        data=json.dumps({"prompt": prompt, "max_tokens": 260}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=45.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as e:
        return {"ok": False, "error": f"Pocket AI unreachable: {e}"}
    if not isinstance(data, dict) or not data.get("ok"):
        return {"ok": False, "error": f"Pocket AI error: {data}"}

    raw_txt = str(data.get("text") or "")
    out = {"title": "", "angle": "", "hook": "", "visual": "", "why_viral": ""}
    for line in raw_txt.splitlines():
        up = line.strip()
        for k in ("TITLE", "ANGLE", "HOOK", "VISUAL", "WHY_VIRAL"):
            if up.upper().startswith(k + ":"):
                out[k.lower()] = block2_ai.sanitize_plain_text(up.split(":", 1)[1].strip().strip('"'))
                break

    if not out["hook"]:
        return {"ok": False, "error": "Pocket AI did not return a valid HOOK line", "raw": raw_txt[:220]}

    lint = block2_ai.lint_flow_prompt(spoken_line=out["hook"], visual_prompt=out["visual"], role="hook")
    brief = {
        "ok": True,
        "page_key": pk,
        "page_name": pg_name,
        "persona_asset": pg_persona,
        "archetype_id": fmt_pick["id"],
        "archetype_label": fmt_pick["label"],
        "title": out["title"] or f"Lupita Lab: {fmt_pick['label']}",
        "angle": out["angle"] or fmt_pick["label"],
        "hook": out["hook"],
        "visual_prompt": out["visual"],
        "why_viral": out["why_viral"] or "Unfiltered abuelita humor drives mass family sharing on US Hispanic Facebook.",
        "lint": lint,
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        "created_at": time.time(),
    }
    _write_json(lab_brief_file or LAST_LAB_BRIEF_FILE, brief)
    return brief


def _adapt_lupita_hook_fallback(hook: str, vocative: str) -> str:
    s = re.sub(r"\b(mija|mijo|hijo|hija|abuelita|abuela)\b", vocative, (hook or "").strip(), flags=re.I)
    return block2_ai.sanitize_plain_text(s)


def graduate_lab_winner(
    *,
    title: str,
    hook: str,
    angle: str = "",
    visual_prompt: str = "",
    gene_overrides_file: Path | None = None,
    custom_exps_file: Path | None = None,
) -> dict[str, Any]:
    """
    Graduate a validated Crazy Lab winner (Doña Lupita) directly into BOTH
    Sofía Bienestar (warm friend voice) and Carlos Rutina Real (buddy dad voice)
    + lock it as a WINNING gene in Block 9 Gene Memory!
    """
    t = (title or "").strip()
    h = (hook or "").strip()
    if not t or not h:
        return {"ok": False, "error": "title and hook are required to graduate a Lab winner"}

    # 1. Lock winning gene in Gene Memory
    slug = re.sub(r"[^a-z0-9]+", "_", (angle or t).lower()).strip("_")[:36] or "lupita_hook"
    gene_id = f"lab_graduated::{slug}"
    update_gene_status(gene_id, "WINNING", gene_overrides_file=gene_overrides_file)

    # 2. Adapt the winning viral angle into Sofía (Amiga) & Carlos (Compa) voices at $0 (with clean deterministic fallback)
    sofia_hook = _adapt_lupita_hook_fallback(h, "amiga")
    carlos_hook = _adapt_lupita_hook_fallback(h, "compa")
    try:
        adapt_prompt = (
            f"A wild viral Reel hook just WON on our test page Doña Lupita Sin Filtro:\n"
            f"WINNING HOOK: \"{h}\"\nANGLE: {angle or t}\n\n"
            "Adapt this EXACT winning emotional hook into two brand-consistent 8s US Spanish hooks (STRICTLY 12-16 words MAX each, ZERO medical words):\n"
            "SOFIA: <Warm 48yo best-friend tone ('Amiga'), natural Miami/US Spanish>\n"
            "CARLOS: <Down-to-earth 50yo dad/buddy tone ('Compa'), Mexican-American US Spanish>\n"
            "Output ONLY the SOFIA: and CARLOS: lines."
        )
        req = urllib.request.Request(
            f"{POCKET_AI_URL}/generate",
            data=json.dumps({"prompt": adapt_prompt, "max_tokens": 160}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            adata = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(adata, dict) and adata.get("ok"):
                for line in str(adata.get("text") or "").splitlines():
                    up = line.strip()
                    if up.upper().startswith("SOFIA:"):
                        cand_s = block2_ai.sanitize_plain_text(up.split(":", 1)[1].strip().strip('"'))
                        if cand_s:
                            sofia_hook = _adapt_lupita_hook_fallback(cand_s, "amiga")
                    elif up.upper().startswith("CARLOS:"):
                        cand_c = block2_ai.sanitize_plain_text(up.split(":", 1)[1].strip().strip('"'))
                        if cand_c:
                            carlos_hook = _adapt_lupita_hook_fallback(cand_c, "compa")
    except Exception:
        pass

    # Rebuild visual prompts cleanly per target persona (never leak Lupita's 67yo visual prompt)
    sofia_visual = (
        "Handheld smartphone selfie in bright US kitchen, 48yo US Hispanic woman "
        "holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level, "
        "natural window light, slight handheld sway."
    )
    carlos_visual = (
        "Handheld smartphone video in warm US kitchen, 50yo US Hispanic man with salt-and-pepper beard "
        "in navy henley holding the matte-burgundy Rootation Berberine Gummies jar upright at chest-high eye-level, "
        "natural window light, slight handheld sway."
    )

    sofia_lint = block2_ai.lint_flow_prompt(spoken_line=sofia_hook, visual_prompt=sofia_visual, role="hook")
    carlos_lint = block2_ai.lint_flow_prompt(spoken_line=carlos_hook, visual_prompt=carlos_visual, role="hook")

    # 3. Create ready-to-run experiments for Sofía & Carlos in Block 9 ledger (never copy raw 'Mija' arm_b_hook)
    exp_s = create_phone_experiment(
        title=f"[Graduated -> Sofía] {t}",
        target_bottleneck="Graduated from Doña Lupita Lab",
        isolated_variable=angle or t,
        arm_a_hook=sofia_hook,
        arm_b_hook="",
        visual_prompt=sofia_visual,
        prediction="Graduated Lab viral mechanic adapted to Sofía Bienestar warm voice.",
        custom_exps_file=custom_exps_file,
    )
    exp_c = create_phone_experiment(
        title=f"[Graduated -> Carlos] {t}",
        target_bottleneck="Graduated from Doña Lupita Lab",
        isolated_variable=angle or t,
        arm_a_hook=carlos_hook,
        arm_b_hook="",
        visual_prompt=carlos_visual,
        prediction="Graduated Lab viral mechanic adapted to Carlos Rutina Real buddy voice.",
        custom_exps_file=custom_exps_file,
    )
    return {
        "ok": True,
        "gene_id": gene_id,
        "sofia_hook": sofia_hook,
        "carlos_hook": carlos_hook,
        "sofia_lint": sofia_lint,
        "carlos_lint": carlos_lint,
        "sofia_exp": exp_s.get("experiment"),
        "carlos_exp": exp_c.get("experiment"),
    }


OBJECTION_CLUSTERS: list[tuple[str, str, str, re.Pattern[str]]] = [
    (
        "precio_costco",
        "Price / Costco vs Amazon Value",
        "Compare $100+ Costco bottle stacks with 1 simple sugar-free Rootation jar under $40 on Amazon.",
        re.compile(r"\b(precio|cu[aá]nto|cuesta|vale|costco|walmart|tienda|barato|caro|d[oó]lares|tarjeta)\b|\$\s*\d+", re.I),
    ),
    (
        "azucar_ingredientes",
        "Sugar-Free & Ingredients (Berberine + Cinnamon)",
        "Show the bottle label close-up highlighting 0g sugar, Berberine + Ceylon Cinnamon, and berry taste.",
        re.compile(r"\b(az[uú]car|sugar|sin\s+az[uú]car|ingrediente|berberin\w*|canela|ceyl[aá]n|sabor|natural|stevia|glucosa)\b", re.I),
    ),
    (
        "amazon_envio",
        "Amazon US Availability & Shipping",
        "Clarify that the listing shows in English on Amazon EE. UU. ('Rootation Berberine Gummies') via bio link.",
        re.compile(r"\b(amazon|env[ií]o|shipping|llega|d[oó]nde\s+compr\w*|enlace|link|p[aá]gina|ingl[eé]s|estados\s+unidos|ee\.?\s*uu\.?)\b", re.I),
    ),
    (
        "como_tomar",
        "How & When to Take (2 Gummies w/ Dinner)",
        "Demonstrate taking 2 pleasant gummies right with dinner instead of swallowing chalky pills.",
        re.compile(r"\b(c[oó]mo\s+se\s+toma|cu[aá]ntas|dosis|ma[nñ]ana|noche|cena|antes|despu[eé]s|gomitas|agua|ayunas)\b", re.I),
    ),
    (
        "resultados_edad",
        "Real Routine Results & 45+ Fit",
        "Speak directly to adults 45+ who stopped bitter drops and want an effortless daily evening routine.",
        re.compile(r"\b(funciona|resultado\w*|sirve|tiempo|d[ií]as|semanas|edad|mayores|45|50|60|energ[ií]a|antojos?|pesadez|cansancio)\b", re.I),
    ),
]


def mine_live_objections(db_path: Path | None = None, limit: int = 8) -> dict[str, Any]:
    """Mine real Spanish buyer questions/objections from state.db + Block 4 comments into categorized clusters."""
    dbp = Path(db_path) if db_path else buyer_memory.STATE_DB
    corpus: list[str] = []

    if dbp.exists():
        try:
            conn = sqlite3.connect(str(dbp), timeout=10.0)
            try:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "buyer_messages" in tables:
                    # Strictly inbound buyer messages ONLY — never mine our own outbound replies!
                    for (body,) in conn.execute(
                        "SELECT body FROM buyer_messages "
                        "WHERE LOWER(COALESCE(direction, 'in')) IN ('in', 'inbound', 'buyer') "
                        "ORDER BY ts DESC LIMIT 300"
                    ).fetchall():
                        if body and str(body).strip():
                            corpus.append(str(body).strip())
                if "buyer_profiles" in tables:
                    for (objs_j, notes_j) in conn.execute("SELECT objections_json, notes_json FROM buyer_profiles LIMIT 200").fetchall():
                        for raw_j in (objs_j, notes_j):
                            try:
                                vals = json.loads(raw_j or "[]")
                                if isinstance(vals, list):
                                    corpus.extend(str(v).strip() for v in vals if str(v).strip())
                            except Exception:
                                pass
                # NOTE: Deliberately do NOT scan outbound `brave_sends.reply_text` — scanning our own
                # outbound LinkTwin replies previously polluted `amazon_envio` buyer objection counts!
            finally:
                conn.close()
        except Exception:
            pass

    # Include live Block 4 comments cache if populated
    try:
        for cm in (block4_comments._COMMENTS_CACHE.get("comments") or []):
            if isinstance(cm, dict):
                txt = str(cm.get("text") or cm.get("comment") or cm.get("body") or "").strip()
                if txt:
                    corpus.append(txt)
    except Exception:
        pass

    clusters_map: dict[str, dict[str, Any]] = {
        code: {"code": code, "label": label, "hook_angle": angle, "count": 0, "examples": []}
        for code, label, angle, _ in OBJECTION_CLUSTERS
    }
    for text in corpus:
        clean_t = re.sub(r"\s+", " ", text).strip()
        if not clean_t:
            continue
        for code, _, _, pat in OBJECTION_CLUSTERS:
            if pat.search(clean_t):
                entry = clusters_map[code]
                entry["count"] += 1
                if len(entry["examples"]) < 3 and clean_t[:140] not in entry["examples"]:
                    entry["examples"].append(clean_t[:140])

    ranked = sorted(clusters_map.values(), key=lambda c: (-c["count"], c["code"]))
    lim = max(1, min(10, int(limit or 8)))
    res = {
        "ok": True,
        "total_scanned": len(corpus),
        "clusters": ranked[:lim],
        "top_objections": [c for c in ranked if c["count"] > 0][:3],
        "updated_at": time.time(),
        "updated_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
    }
    _write_json(DATA_DIR / "block9_live_objections.json", res)
    return res


def _fallback_clone_hooks(pk: str, pg_name: str, win_genes: list[dict[str, Any]], source_winners: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    voc = "compa" if pk == "carlos" else ("mija" if pk == "lupita" else "amiga")
    templates = [
        (
            "Costco 4-in-1 Switch",
            f"Oye {voc}, ¿sigues gastando cien dólares en Costco? Mira estas dos gomitas sin azúcar.",
        ),
        (
            "9PM Kitchen Craving",
            f"Si a las nueve te da antojo dulce {voc}, prueba dos gomitas con la cena.",
        ),
        (
            "No More Bitter Drops",
            f"Dejé las gotas amargas {voc}, ahora tomo dos gomitas de berberina en Amazon USA.",
        ),
        (
            "45+ Routine Reset",
            f"Después de los cuarenta y cinco {voc}, estas dos gomitas sin azúcar cambian tu rutina.",
        ),
        (
            "Walmart vs Rootation",
            f"Mira {voc}, cuatro ingredientes juntos en dos gomitas de mora disponibles en Amazon Estados Unidos.",
        ),
    ]
    out: list[dict[str, Any]] = []
    visual = _default_visual_for_page(pk)
    for idx in range(count):
        t_label, hook_txt = templates[idx % len(templates)]
        src_hint = source_winners[idx % len(source_winners)]["caption"] if source_winners else (
            f"{win_genes[idx % len(win_genes)]['gene_key']}={win_genes[idx % len(win_genes)]['gene_value']}" if win_genes else "Winning gene template"
        )
        lint = block2_ai.lint_flow_prompt(spoken_line=hook_txt, visual_prompt=visual, role="hook")
        out.append({
            "clone_id": f"CLN-{pk.upper()}-{idx + 1}",
            "title": f"{pg_name}: {t_label}",
            "source_winner": str(src_hint)[:100],
            "arm_a_hook": hook_txt,
            "visual_prompt": visual,
            "lint": lint,
            "status": "READY",
        })
    return out


def build_winner_clones(page_key: str = "sofia", count: int = 3) -> dict[str, Any]:
    """Build 1..5 pre-flight-linted Spanish A/B hook clone briefs from Block 8 winners, winning genes & graduated Lab hooks."""
    pk = (page_key or "sofia").strip().lower()
    pg = pages_registry.get_page(pk) or {}
    pg_name = str(pg.get("page_name") or pk.title())
    pg_voice = str(pg.get("voice_style") or "warm authentic US Spanish")
    n = max(1, min(5, int(count or 3)))

    b8 = block8_insights.collect_block8_status()
    strat = load_strategy_state()
    top_reels = b8.get("top_reels") or []
    winners = [
        r for r in top_reels
        if (float(r.get("hold_3s_pct") or 0) >= 38.0 or float(r.get("engagement_rate_pct") or 0) >= 1.3)
    ]
    if not winners:
        winners = top_reels[:3]

    win_genes = strat.get("genes", {}).get("winning") or []
    graduated = [e for e in (strat.get("experiments") or []) if "[Graduated" in str(e.get("title") or "")]

    clones: list[dict[str, Any]] = []
    # Try Pocket AI (:19830) first when reachable, then backfill/fallback cleanly
    try:
        wins_txt = ", ".join(f"{g['gene_key']}={g['gene_value']}" for g in win_genes[:5]) or "costco_4in1, 9pm_craving, sugar_free_gummies"
        reels_txt = "; ".join(f"{r.get('caption', '')[:60]} (hold={r.get('hold_3s_pct')}%, eng={r.get('engagement_rate_pct')}%)" for r in winners[:3]) or "Top Rootation Reels"
        grad_txt = "; ".join(f"{e.get('arm_a_hook', '')[:60]}" for e in graduated[:2]) or "none"
        prompt = (
            f"Create {n} fresh US Spanish 8s Reel hook clones for {pg_name} ({pg_voice}).\n"
            f"TOP WINNERS: {reels_txt}\nWINNING GENES: {wins_txt}\nGRADUATED LAB HOOKS: {grad_txt}\n"
            "STRICT RULES: Each hook 12-16 words MAX, anchor Costco/Walmart/Amazon EE. UU., ZERO medical words (no medicina/cura/diabetes/insulina).\n"
            f"Output {n} lines strictly as: CLONE_1: <title> | <hook>\n...\nCLONE_{n}: <title> | <hook>"
        )
        req = urllib.request.Request(
            f"{POCKET_AI_URL}/generate",
            data=json.dumps({"prompt": prompt, "max_tokens": 260}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            adata = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(adata, dict) and adata.get("ok"):
            visual = _default_visual_for_page(pk)
            for idx, line in enumerate(str(adata.get("text") or "").splitlines()):
                m = re.match(r"CLONE_\d+\s*:\s*(.+?)\s*\|\s*(.+)$", line.strip(), re.I)
                if m:
                    c_title = block2_ai.sanitize_plain_text(m.group(1))[:70]
                    c_hook = block2_ai.sanitize_plain_text(m.group(2).strip('"'))
                    lint = block2_ai.lint_flow_prompt(spoken_line=c_hook, visual_prompt=visual, role="hook")
                    if lint.get("ok"):
                        clones.append({
                            "clone_id": f"CLN-{pk.upper()}-{len(clones) + 1}",
                            "title": c_title or f"{pg_name} Winner Clone #{len(clones) + 1}",
                            "source_winner": (winners[0].get("caption") if winners else "AI Winner Clone")[:100],
                            "arm_a_hook": c_hook,
                            "visual_prompt": visual,
                            "lint": lint,
                            "status": "READY",
                        })
                        if len(clones) >= n:
                            break
    except Exception:
        pass

    if len(clones) < n:
        fb = _fallback_clone_hooks(pk, pg_name, win_genes, winners, n)
        for item in fb:
            if len(clones) >= n:
                break
            item["clone_id"] = f"CLN-{pk.upper()}-{len(clones) + 1}"
            clones.append(item)

    payload = {
        "ok": True,
        "page_key": pk,
        "page_name": pg_name,
        "count": len(clones),
        "created_at": time.time(),
        "created_at_human": time.strftime("%m-%d %H:%M", time.localtime()),
        "source_winners": [{"caption": r.get("caption", "")[:80], "hold_3s_pct": r.get("hold_3s_pct"), "engagement_rate_pct": r.get("engagement_rate_pct")} for r in winners[:3]],
        "clones": clones[:n],
    }
    _write_json(DATA_DIR / "block9_winner_clones.json", payload)
    return payload


def collect_block9_status() -> dict[str, Any]:
    b8 = block8_insights.collect_block8_status()
    bneck = diagnose_bottleneck(b8["funnel"])
    strat = load_strategy_state()
    brief = _read_json(LAST_BRIEF_FILE, None)
    lab_brief = _read_json(LAST_LAB_BRIEF_FILE, None)
    ap = get_autopilot_status()
    pages = pages_registry.load_pages()
    tournament_log = _read_json(DATA_DIR / "block9_tournament_log.json", [])
    live_objections = _read_json(DATA_DIR / "block9_live_objections.json", None)
    if live_objections is None:
        try:
            live_objections = mine_live_objections(limit=8)
        except Exception:
            live_objections = None
    winner_clones = _read_json(DATA_DIR / "block9_winner_clones.json", None)
    t_list = tournament_log[:15] if isinstance(tournament_log, list) else []
    objs_list = (live_objections or {}).get("top_objections") or (live_objections or {}).get("clusters") or []
    return {
        "ok": True,
        "block": 9,
        "timestamp": time.time(),
        "bottleneck": bneck,
        "counts": strat["counts"],
        "genes": strat["genes"],
        "experiments": strat["experiments"][:15],
        "last_brief": brief,
        "autopilot": ap,
        "pages": pages,
        "tournament_log": t_list,
        "tournament_recent": t_list[:10],
        "live_objections": live_objections,
        "objections": objs_list,
        "winner_clones": winner_clones,
        "night_factory_active": is_night_factory_active(ap.get("config")),
        "effective_fleet_reel_cap": _get_effective_fleet_reel_cap(ap.get("config")),
        "crazy_lab": {
            "archetypes": CRAZY_LAB_ARCHETYPES,
            "last_brief": lab_brief,
            "graduated_genes": sum(1 for g in strat["genes"]["winning"] if str(g.get("gene_id") or "").startswith("lab_graduated::")),
        },
        "humanized": build_block9_humanized(bneck, strat, brief, ap),
    }
