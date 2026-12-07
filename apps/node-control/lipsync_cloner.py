#!/usr/bin/env python3
"""
lipsync_cloner.py — Module 2: 1-to-10 Voice-Clone & Lip-Sync Cloner Engine (v3.0.0)

Multiplies one winning 9:16 Reel into up to 10 distinct, Sentinel-compliant persona
clones across Sofía, Carlos, and Doña Lupita (both es-US and en-US), using $0 local
or open neural TTS, zero-GPU Hook-Reaction + 4K Jar B-Roll remastering (or Colab T4
MuseTalk / Wav2Lip-HD when configured), and Workstream 1's broadcast_compositor.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import block2_ai
import block6_factory
import block7_publisher
import block9_strategist
import node_platform
import pages_registry

try:
    import broadcast_compositor  # type: ignore
except Exception:
    broadcast_compositor = None  # type: ignore

ROOTATION_DIR: Path = block6_factory.ROOTATION_DIR
READY_DIR: Path = block6_factory.READY_DIR
ARCHIVE_DIR: Path = block6_factory.ARCHIVE_DIR
GENERATED_DIR: Path = block6_factory.GENERATED_DIR
ASSETS_DIR: Path = block6_factory.ASSETS_DIR
DOWNLOADS_DIR: Path = block6_factory.DOWNLOADS_DIR
POCKET_AI_URL: str = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")

PERSONA_VOICES: dict[str, dict[str, Any]] = {
    "sofia": {
        "es-US": "es-US-PalomaNeural",
        "es-US_fallback": "es-MX-DaliaNeural",
        "en-US": "en-US-JennyNeural",
        "en-US_fallback": "en-US-AriaNeural",
        "rate": "+4%",
        "pitch": "+0Hz",
        "voice_style": "Warm 48yo US Hispanic friend ('Amiga')",
        "mac_voices": {"es-US": "Paulina", "en-US": "Samantha"},
    },
    "carlos": {
        "es-US": "es-US-AlonsoNeural",
        "es-US_fallback": "es-MX-JorgeNeural",
        "en-US": "en-US-GuyNeural",
        "en-US_fallback": "en-US-AndrewNeural",
        "rate": "+2%",
        "pitch": "-2Hz",
        "voice_style": "Down-to-earth 50yo US Hispanic buddy ('Compa')",
        "mac_voices": {"es-US": "Juan", "en-US": "Alex"},
    },
    "lupita": {
        "es-US": "es-MX-CarlotaNeural",
        "es-US_fallback": "es-MX-BeatrizNeural",
        "en-US": "en-US-AriaNeural",
        "en-US_fallback": "en-US-JennyNeural",
        "rate": "+6%",
        "pitch": "-4Hz",
        "voice_style": "Fiery, hilarious 67yo Mexican-American abuelita ('Mija')",
        "mac_voices": {"es-US": "Paulina", "en-US": "Samantha"},
    },
}

FORBIDDEN_EN_MEDICAL_RE = re.compile(
    r"\b(medicine|medication|cure|cures|curing|heal|heals|treat|treats|treatment|"
    r"diabetes|diabetic|insulin|metformin|ozempic|disease|hypertension|"
    r"blood\s+pressure|high\s+cholesterol|blood\s+sugar|glucose)\b",
    re.I,
)
FORBIDDEN_EN_DM_RE = re.compile(
    r"(comment\s+[«\"']?(?:link|price|info|routine)|dm\s+me|send\s+you\s+the\s+link|message\s+me\s+for)",
    re.I,
)
FORBIDDEN_URL_RE = re.compile(
    r"(https?://|www\.|linktw\.in|linktwin\.co|bit\.ly|amzn\.to)",
    re.I,
)

_CLONE_LOCK = threading.Lock()
_CLONE_JOB: dict[str, Any] = {
    "running": False,
    "state": "idle",
    "stage": "",
    "source_file": "",
    "page_key": "sofia",
    "target_lang": "es-US",
    "mode": "auto",
    "completed_count": 0,
    "total_count": 0,
    "outputs": [],
    "voice_ref": "",
    "started_at": 0.0,
    "finished_at": 0.0,
    "error": "",
}


# Curated 10-variant compliant template banks per persona & language.
# Every spoken_script is 14-19 words, zero medical claims, zero DM CTAs, 100% Bio CTA.
_CURATED_BANK: dict[tuple[str, str], list[dict[str, str]]] = {
    ("sofia", "es-US"): [
        {
            "angle": "Costco $100 Swap",
            "spoken_script": "Amiga, ¿sigues gastando cien dólares en Costco por cuatro botes? Cambié todo por estas dos gomitas, link en bio.",
            "comment_author": "Elena R.",
            "comment_question": "¿De verdad reemplaza cuatro botes de Costco?",
            "callout_badge": "COSTCO SWAP 4-EN-1",
            "caption": "Amiga, dejé de llenar la despensa con cuatro botes caros en Costco. Ahora solo dos gomitas Rootation al día sin azúcar. Enlace en mi bio #ad",
        },
        {
            "angle": "Walmart 4-in-1",
            "spoken_script": "En Walmart casi compro tres frascos caros amiga, hasta que vi esta fórmula cuatro en uno en mi bio.",
            "comment_author": "Marisol G.",
            "comment_question": "¿La venden en Walmart o en Amazon?",
            "callout_badge": "FÓRMULA 4-EN-1",
            "caption": "Comparé etiquetas en Walmart y terminé eligiendo Rootation cuatro en uno por Amazon EE. UU. Cero azúcar añadida y sabor rico. Link en mi bio #ad",
        },
        {
            "angle": "0g Sugar / No Bitter Pills",
            "spoken_script": "Amiga, cero azúcar y cero pastillas gigantes, solo dos gomitas suaves de berberina con canela, enlace en mi bio.",
            "comment_author": "Claudia M.",
            "comment_question": "¿Saben amargas o tienen azúcar?",
            "callout_badge": "0g AZÚCAR · SIN PASTILLAS",
            "caption": "Adiós cápsulas enormes y gotas amargas. Estas gomitas de berberina con canela saben rico y tienen cero gramos de azúcar. Enlace en mi bio #ad",
        },
        {
            "angle": "After-45 Dinner Ritual",
            "spoken_script": "Después de los cuarenta y cinco amiga, mi ritual tras cenar son dos gomitas Rootation, enlace en mi bio.",
            "comment_author": "Paty V.",
            "comment_question": "¿A qué hora te las tomas tú?",
            "callout_badge": "RITUAL +45 DESPUÉS DE CENAR",
            "caption": "Después de los 45 la constancia lo cambia todo. Mi rutina sencilla después de la cena son dos gomitas Rootation cada noche. Link en mi bio #ad",
        },
        {
            "angle": "Amazon US Delivery",
            "spoken_script": "Amiga, mi frasco original de Rootation me llegó directo desde Amazon USA en dos días, enlace en mi bio.",
            "comment_author": "Rosa L.",
            "comment_question": "¿Cuánto tarda en llegar en Estados Unidos?",
            "callout_badge": "ENVÍO RÁPIDO AMAZON USA",
            "caption": "Me preguntan dónde consigo el frasco guinda original de Rootation: llega directo por Amazon Estados Unidos rapidísimo. Enlace en mi bio #ad",
        },
        {
            "angle": "Real Buyer Comment Reply",
            "spoken_script": "Respondiendo tu duda amiga, traen berberina y canela de Ceilán en cada porción diaria, toca el enlace en bio.",
            "comment_author": "Lucía D.",
            "comment_question": "¿Sí trae canela de Ceilán y cromo?",
            "callout_badge": "BERBERINA + CANELA CEILÁN",
            "caption": "Gracias por preguntar en comentarios. Cada porción une berberina, canela de Ceilán, cromo y vinagre de manzana en dos gomitas. Link en mi bio #ad",
        },
        {
            "angle": "9PM Kitchen Craving",
            "spoken_script": "Cuando a las nueve llega el antojo amiga, tengo mis dos gomitas listas en cocina, enlace en mi bio.",
            "comment_author": "Verónica T.",
            "comment_question": "¿Cómo le haces con los antojos nocturnos?",
            "callout_badge": "RUTINA 9PM EN COCINA",
            "caption": "Dejé el frasco junto a la tetera para no olvidarlo a las 9 PM. Dos gomitas fáciles cada noche y sigo firme. Enlace en mi bio #ad",
        },
        {
            "angle": "Pantry Receipt Audit",
            "spoken_script": "Revisé mi recibo del súper amiga y gastaba mucho en botes sueltos, ahora todo viene junto, mira mi bio.",
            "comment_author": "Carmen S.",
            "comment_question": "¿Cuánto ahorras al mes con estas?",
            "callout_badge": "AHORRO EN TU RECIBO",
            "caption": "Hice cuentas con mis recibos del mes y simplificar cuatro botes en un solo frasco Rootation valió cada centavo. Link en mi bio #ad",
        },
        {
            "angle": "Purse & Travel Habit",
            "spoken_script": "Me encanta llevar este frasco en la bolsa sin agua ni cucharitas amiga, todo está en mi bio.",
            "comment_author": "Gaby P.",
            "comment_question": "¿Se derriten si las llevo al trabajo?",
            "callout_badge": "PRÁCTICAS EN TU BOLSA",
            "caption": "Sin polvo, sin vasos y sin pastillero gigante. Dos gomitas listas para tu día ocupado en la oficina o viajando. Enlace en mi bio #ad",
        },
        {
            "angle": "Weekend Fresh Reset",
            "spoken_script": "Este domingo empiezo mi semana organizada amiga con mis dos gomitas Rootation sobre la mesa, encuentra todo en bio.",
            "comment_author": "Norma C.",
            "comment_question": "¿Cuántas gomitas trae cada frasco?",
            "callout_badge": "MES COMPLETO · 60 GOMITAS",
            "caption": "Cada frasco trae 60 gomitas para un mes completo de rutina constante y cero excusas. Si quieres ver la etiqueta completa, link en mi bio #ad",
        },
    ],
    ("carlos", "es-US"): [
        {
            "angle": "Costco $100 Swap",
            "spoken_script": "Compa, ¿otra vez dejando cien dólares en Costco? Simplifiqué cuatro botes con estas dos gomitas, enlace en mi bio.",
            "comment_author": "Miguel A.",
            "comment_question": "¿En serio reemplaza los cuatro botes?",
            "callout_badge": "COSTCO SWAP 4-EN-1",
            "caption": "Compa, revisé mi ticket de Costco y dejé de comprar cuatro suplementos por separado. Ahora solo dos gomitas Rootation al día. Enlace en mi bio #ad",
        },
        {
            "angle": "Walmart 4-in-1",
            "spoken_script": "En Walmart casi agarro tres frascos distintos compa, mejor pedí esta fórmula cuatro en uno, enlace en mi bio.",
            "comment_author": "Héctor R.",
            "comment_question": "¿La conseguiste en Walmart o Amazon?",
            "callout_badge": "4 INGREDIENTES EN 1",
            "caption": "Pasé veinte minutos leyendo etiquetas en Walmart y salí con las manos vacías. Pedí Rootation cuatro en uno por Amazon USA. Link en mi bio #ad",
        },
        {
            "angle": "0g Sugar / No Bitter Pills",
            "spoken_script": "Cero azúcar compa y nada de tragar cápsulas gigantes, dos gomitas al día y listo, enlace en mi bio.",
            "comment_author": "Jorge M.",
            "comment_question": "¿Son muy dulces o sin azúcar?",
            "callout_badge": "0g AZÚCAR · FÁCIL RUTINA",
            "caption": "Si odias las pastillas gigantes igual que yo, estas gomitas de berberina sin azúcar son otra historia. Dos al día y listo. Link en mi bio #ad",
        },
        {
            "angle": "After-45 Dinner Ritual",
            "spoken_script": "Pasando los cincuenta compa buscas rutinas simples tras cenar, estas dos gomitas ya son fijas, enlace en mi bio.",
            "comment_author": "Raúl G.",
            "comment_question": "¿Cómo las metes en tu rutina?",
            "callout_badge": "RUTINA +45 CON CENA",
            "caption": "A los 50 no quiero rutinas complicadas de diez pasos. Dos gomitas Rootation después de la cena y a descansar tranquilo. Enlace en mi bio #ad",
        },
        {
            "angle": "Amazon US Delivery",
            "spoken_script": "Compa, el frasco guinda original de Rootation me llegó rápido por Amazon USA hasta casa, enlace en mi bio.",
            "comment_author": "Luis F.",
            "comment_question": "¿Cuál es el frasco original?",
            "callout_badge": "ORIGINAL AMAZON USA",
            "caption": "Ojo con copias raras compa: el original es el frasco guinda de Rootation con envío directo de Amazon Estados Unidos. Link en mi bio #ad",
        },
        {
            "angle": "Real Buyer Comment Reply",
            "spoken_script": "Buena pregunta compa, cada porción combina berberina, canela de Ceilán, cromo y vinagre en dos gomitas, mira mi bio.",
            "comment_author": "Óscar P.",
            "comment_question": "¿Qué trae exactamente la etiqueta?",
            "callout_badge": "ETIQUETA TRANSPARENTE",
            "caption": "Respondiendo comentarios: berberina, canela de Ceilán, cromo y vinagre de manzana en un solo frasco sin azúcar. Enlace en mi bio #ad",
        },
        {
            "angle": "9PM Kitchen Craving",
            "spoken_script": "Antes abría el refri a las nueve compa por costumbre, ahora cierro el día con dos gomitas, mira bio.",
            "comment_author": "Arturo V.",
            "comment_question": "¿Las tomas antes o después de cenar?",
            "callout_badge": "CIERRE DE DÍA 9PM",
            "caption": "Pequeños hábitos cambian la semana entera. Dejo el frasco en la barra de la cocina para tomar dos gomitas tras cenar. Link en mi bio #ad",
        },
        {
            "angle": "Work Truck & Lunchbox",
            "spoken_script": "Compa, traigo el frasco en mi mochila del trabajo sin agua ni mezclas raras, enlace en mi bio.",
            "comment_author": "Fernando C.",
            "comment_question": "¿Las puedo llevar en la lonchera?",
            "callout_badge": "LISTAS PARA EL JALE",
            "caption": "Para los que andamos en la calle o en la troca todo el día: cero vasos, cero polvos, solo dos gomitas diarias. Enlace en mi bio #ad",
        },
        {
            "angle": "Receipt Check Reality",
            "spoken_script": "Hice cuentas compa: cuatro botes sueltos salían carísimos cada mes y aquí viene todo junto en un frasco, bio.",
            "comment_author": "Diego N.",
            "comment_question": "¿Rinde todo el mes el bote?",
            "callout_badge": "60 GOMITAS · 30 DÍAS",
            "caption": "Un frasco de 60 gomitas rinde todo el mes por mucho menos que comprar cuatro ingredientes aparte. Chécalo en el link en mi bio #ad",
        },
        {
            "angle": "Weekend Grill Balance",
            "spoken_script": "Después de la carne asada del domingo compa no fallo con mis dos gomitas Rootation, enlace en mi bio.",
            "comment_author": "Ramiro B.",
            "comment_question": "¿Se toman todos los días?",
            "callout_badge": "CONSTANCIA DIARIA",
            "caption": "Fines de semana o entre semana, la clave es no perder el ritmo. Dos gomitas Rootation diarias sin complicaciones. Enlace en mi bio #ad",
        },
    ],
    ("lupita", "es-US"): [
        {
            "angle": "Costco $100 Swap",
            "spoken_script": "¡Mija! ¿Cien dólares en Costco por cuatro botes feos? ¡Ni loca! Mejor estas dos gomitas sin azúcar, mira bio.",
            "comment_author": "Tere H.",
            "comment_question": "¿De verdad ahorras tanto Doña Lupita?",
            "callout_badge": "ABUELITA ANTI-GASTO",
            "caption": "¡Mija, abre los ojos! Deja de regalar cien dólares en Costco por cuatro botes aparte. Aquí viene todo junto en dos gomitas. Enlace en mi bio #ad",
        },
        {
            "angle": "Walmart 4-in-1",
            "spoken_script": "Fui a Walmart mija y vi tres frascos carísimos, mejor pedí este cuatro en uno, enlace en mi bio.",
            "comment_author": "Silvia R.",
            "comment_question": "¿Cómo se llama el frasco Doña Lupita?",
            "callout_badge": "4-EN-1 SIN ENREDOS",
            "caption": "En Walmart querían cobrarme triple por ingredientes sueltos. Yo no nací ayer mija, pedí Rootation cuatro en uno en Amazon USA. Link en mi bio #ad",
        },
        {
            "angle": "0g Sugar / No Bitter Pills",
            "spoken_script": "Yo ya no trago pastillas gigantes mija, estas dos gomitas saben rico y traen cero azúcar, enlace en bio.",
            "comment_author": "Bea M.",
            "comment_question": "¿No están duras para masticar?",
            "callout_badge": "SUAVES · 0g AZÚCAR",
            "caption": "A mis 67 años nadie me hace tragar cápsulas gigantes ni brebajes amargos. Dos gomitas suavecitas sin azúcar y a vivir feliz. Link en mi bio #ad",
        },
        {
            "angle": "After-45 Dinner Ritual",
            "spoken_script": "Después de mi cenita mija nunca faltan mis dos gomitas Rootation junto al té, enlace en mi bio.",
            "comment_author": "Lolita G.",
            "comment_question": "¿Las toma con su té en la noche?",
            "callout_badge": "RITUAL DE ABUELITA",
            "caption": "Cenita ligera, mi taza de té calientito y mis dos gomitas Rootation sin azúcar. Así de fácil es cuidarse con alegría mija. Enlace en mi bio #ad",
        },
        {
            "angle": "Amazon US Delivery",
            "spoken_script": "Mija, ni salí de casa porque el frasco guinda original llegó directo de Amazon USA, enlace en bio.",
            "comment_author": "Lupis C.",
            "comment_question": "¿Cuál frasco pido en Amazon?",
            "callout_badge": "FRASCO GUINDA ORIGINAL",
            "caption": "Que no te vendan gato por liebre mija: busca el frasco guinda original de Rootation en Amazon Estados Unidos. Link en mi bio #ad",
        },
        {
            "angle": "Real Buyer Comment Reply",
            "spoken_script": "Mira mija, trae berberina, canela de Ceilán, cromo y vinagre todo en dos gomitas diarias, toca el enlace bio.",
            "comment_author": "Chayo V.",
            "comment_question": "¿Qué trae adentro ese frasco?",
            "callout_badge": "4 CLÁSICOS JUNTOS",
            "caption": "Para las preguntonas lindas del chat: berberina, canela de Ceilán, cromo y vinagre de manzana juntos en dos gomitas. Enlace en mi bio #ad",
        },
        {
            "angle": "9PM Kitchen Craving",
            "spoken_script": "Cuando me ronda el antojo dulce de noche mija, agarro mis dos gomitas y cierro la cocina, mira bio.",
            "comment_author": "Pilar F.",
            "comment_question": "¿Sí quita la tentación del pan dulce?",
            "callout_badge": "ADIÓS PAN DE LAS 9PM",
            "caption": "El pan dulce de las nueve ya no manda en esta casa mija. Dos gomitas Rootation sin azúcar y se acabó la novela. Link en mi bio #ad",
        },
        {
            "angle": "Pantry Declutter",
            "spoken_script": "Tiré cinco botes caducados de mi alacena mija y dejé solo este frasco guinda, enlace en mi bio.",
            "comment_author": "Yoli D.",
            "comment_question": "¿Con un solo frasco basta?",
            "callout_badge": "ALACENA LIMPIA",
            "caption": "Tenía la alacena llena de botes a medias que nadie se tomaba. Con Rootation son dos gomitas al día y cero desorden. Enlace en mi bio #ad",
        },
        {
            "angle": "Purse & Bingo Night",
            "spoken_script": "Hasta con mis nietos me llevo este frasco en la bolsa mija, facilísimo, mira el enlace en bio.",
            "comment_author": "Chela K.",
            "comment_question": "¿Se las lleva cuando sale de viaje?",
            "callout_badge": "EN LA BOLSA SIEMPRE",
            "caption": "Ni con los nietos corriendo pierdo mi rutina mija. Dos gomitas en la bolsa y cero drama. Mira los detalles en el link en mi bio #ad",
        },
        {
            "angle": "Sunday Real Talk",
            "spoken_script": "Hazle caso a tu abuelita mija y deja las excusas, empieza hoy con dos gomitas, enlace en bio.",
            "comment_author": "Nora P.",
            "comment_question": "¿Cuántos días dura el frasco?",
            "callout_badge": "SIN EXCUSAS MIJA",
            "caption": "Sesenta gomitas para todo el mes y ni un gramo de azúcar mija. Empieza hoy mismo viendo el frasco en el enlace en mi bio #ad",
        },
    ],
    ("sofia", "en-US"): [
        {
            "angle": "Costco $100 Swap",
            "spoken_script": "Girl, still spending a hundred bucks at Costco on four jars? I swapped to these gummies, link bio.",
            "comment_author": "Monica R.",
            "comment_question": "Does it really replace four Costco bottles?",
            "callout_badge": "COSTCO $100 SWAP",
            "caption": "I stopped buying four separate supplement jars at Costco and simplified everything into two sugar-free Rootation gummies daily. Link in my bio #ad",
        },
        {
            "angle": "Walmart 4-in-1",
            "spoken_script": "I almost grabbed three pricey bottles at Walmart today until I found this four in one gummy, link bio.",
            "comment_author": "Jessica M.",
            "comment_question": "Is this at Walmart or Amazon?",
            "callout_badge": "4-IN-1 SMART FORMULA",
            "caption": "Checked Walmart shelves for twenty minutes and ordered Rootation 4-in-1 Berberine Gummies from Amazon US instead. Zero sugar added. Link in my bio #ad",
        },
        {
            "angle": "0g Sugar / No Bitter Pills",
            "spoken_script": "Zero sugar and zero horse pills to choke down, just two tasty berberine cinnamon gummies daily, link in bio.",
            "comment_author": "Vanessa T.",
            "comment_question": "Do they taste bitter or have sugar?",
            "callout_badge": "0g SUGAR · NO PILLS",
            "caption": "No bitter drops and no giant capsules. Two berry-cinnamon Rootation gummies a day with zero grams of sugar. Link in my bio #ad",
        },
        {
            "angle": "After-45 Dinner Ritual",
            "spoken_script": "After forty five my favorite evening habit right after dinner is two simple Rootation gummies, link in my bio.",
            "comment_author": "Sandra L.",
            "comment_question": "What time of day do you take them?",
            "callout_badge": "45+ DINNER RITUAL",
            "caption": "In your forties, consistency beats complicated ten-step routines. Two Rootation gummies right after dinner every night. Link in my bio #ad",
        },
        {
            "angle": "Amazon US Delivery",
            "spoken_script": "My burgundy Rootation jar arrived straight from Amazon US in two days flat, tap the link in my bio.",
            "comment_author": "Brenda K.",
            "comment_question": "How fast does Amazon US ship it?",
            "callout_badge": "FAST AMAZON US SHIP",
            "caption": "People keep asking where to grab the real burgundy Rootation bottle—ships fast straight from Amazon US. Link in my bio #ad",
        },
        {
            "angle": "Real Buyer Comment Reply",
            "spoken_script": "Great question friend, each serving packs berberine, Ceylon cinnamon, chromium, and apple cider vinegar, link in my bio.",
            "comment_author": "Diana P.",
            "comment_question": "What four ingredients are inside?",
            "callout_badge": "CEYLON + BERBERINE",
            "caption": "Answering your comment: berberine, Ceylon cinnamon, chromium, and apple cider vinegar all combined in two daily gummies. Link in my bio #ad",
        },
        {
            "angle": "9PM Kitchen Craving",
            "spoken_script": "When nine PM kitchen cravings hit hard, I keep my two sugar free gummies right by the kettle, bio.",
            "comment_author": "Carla H.",
            "comment_question": "Does it help with late-night snacking?",
            "callout_badge": "9PM KITCHEN HABIT",
            "caption": "Leaving the jar next to my evening tea keeps my 9 PM routine effortless and consistent every night. Link in my bio #ad",
        },
        {
            "angle": "Pantry Receipt Audit",
            "spoken_script": "I checked my grocery receipt and quit buying four separate jars when one bottle covers it all, link bio.",
            "comment_author": "Laura N.",
            "comment_question": "How much does one bottle last?",
            "callout_badge": "60 GUMMIES · 30 DAYS",
            "caption": "One bottle gives you 60 gummies for a full month without cluttering your pantry or stretching your budget. Link in my bio #ad",
        },
        {
            "angle": "Purse & Workday Carry",
            "spoken_script": "Love tossing this bottle in my work tote because you need zero water and zero messy powders, link bio.",
            "comment_author": "Ashley V.",
            "comment_question": "Easy to take on busy workdays?",
            "callout_badge": "ZERO WATER NEEDED",
            "caption": "No shakers, no giant pill organizers, no mess at your desk. Two quick gummies anywhere your day takes you. Link in my bio #ad",
        },
        {
            "angle": "Sunday Reset Routine",
            "spoken_script": "Starting the week organized this Sunday with two daily Rootation gummies already on my counter, link in my bio.",
            "comment_author": "Teresa G.",
            "comment_question": "Are they vegan and sugar free?",
            "callout_badge": "SUNDAY RESET STACK",
            "caption": "Clean label, sugar-free, and effortless to stick with all month long. Check the full bottle details in the link in my bio #ad",
        },
    ],
    ("carlos", "en-US"): [
        {
            "angle": "Costco $100 Swap",
            "spoken_script": "Buddy, still dropping a hundred bucks at Costco on four jars? I swapped to these gummies, link in bio.",
            "comment_author": "Mark D.",
            "comment_question": "Do these replace all four bottles?",
            "callout_badge": "COSTCO $100 SWAP",
            "caption": "Looked at my Costco receipt and ditched four separate jars for two daily Rootation gummies. Cleaner counter, smaller bill. Link in my bio #ad",
        },
        {
            "angle": "Walmart 4-in-1",
            "spoken_script": "Almost bought three bottles in the Walmart aisle until I spotted this four in one gummy stack, link bio.",
            "comment_author": "David S.",
            "comment_question": "Better value than Walmart singles?",
            "callout_badge": "4-IN-1 DAILY STACK",
            "caption": "Instead of juggling three separate bottles from Walmart, I switched to one 4-in-1 Rootation jar from Amazon US. Link in my bio #ad",
        },
        {
            "angle": "0g Sugar / No Bitter Pills",
            "spoken_script": "Zero sugar bro and no giant chalky pills to swallow dry, just two quick gummies every day, link bio.",
            "comment_author": "Kevin L.",
            "comment_question": "Any weird chalky aftertaste?",
            "callout_badge": "0g SUGAR · NO PILLS",
            "caption": "If you hate swallowing huge capsules like I do, these zero-sugar berberine gummies are a game changer. Link in my bio #ad",
        },
        {
            "angle": "After-45 Dinner Ritual",
            "spoken_script": "Past forty five you want a simple dinner routine, two Rootation gummies every evening gets it done, link bio.",
            "comment_author": "Anthony R.",
            "comment_question": "Do you take them after dinner?",
            "callout_badge": "45+ EVENING ROUTINE",
            "caption": "No ten-step supplement spreadsheets needed after 45. Two Rootation gummies right after dinner and done. Link in my bio #ad",
        },
        {
            "angle": "Amazon US Delivery",
            "spoken_script": "Grabbed the real burgundy Rootation jar straight from Amazon US with fast porch delivery, check link in my bio.",
            "comment_author": "Brian P.",
            "comment_question": "Which bottle is the real one?",
            "callout_badge": "REAL AMAZON US JAR",
            "caption": "Skip lookalikes—the authentic burgundy Rootation bottle ships fast straight from Amazon US. Tap the link in my bio #ad",
        },
        {
            "angle": "Real Buyer Comment Reply",
            "spoken_script": "Good question man, every serving blends berberine, Ceylon cinnamon, chromium, and apple cider vinegar cleanly, link in bio.",
            "comment_author": "Eric M.",
            "comment_question": "What exactly is on the label?",
            "callout_badge": "FULL 4-IN-1 LABEL",
            "caption": "Answering your comment: berberine, Ceylon cinnamon, chromium, and ACV combined into two sugar-free daily gummies. Link in my bio #ad",
        },
        {
            "angle": "9PM Kitchen Craving",
            "spoken_script": "Used to raid the fridge at nine every night, now I close the kitchen with two gummies, link bio.",
            "comment_author": "Jason W.",
            "comment_question": "Helps keep late-night habits clean?",
            "callout_badge": "9PM KITCHEN CLOSE",
            "caption": "Keeping the jar on the counter makes it easy to wrap up the kitchen after dinner without extra snacking. Link in my bio #ad",
        },
        {
            "angle": "Work Bag Convenience",
            "spoken_script": "I keep this bottle in my work bag because there are zero powders and zero water needed, link bio.",
            "comment_author": "Sam C.",
            "comment_question": "Easy to carry on road trips?",
            "callout_badge": "GRAB & GO BOTTLE",
            "caption": "Built for busy workdays—no shakers, no pill boxes, just two gummies whenever you wrap up lunch or dinner. Link in my bio #ad",
        },
        {
            "angle": "Receipt Check Reality",
            "spoken_script": "Did the math on four single bottles and one sixty count Rootation jar wins every single time, link bio.",
            "comment_author": "Chris B.",
            "comment_question": "Is sixty gummies a full month?",
            "callout_badge": "30-DAY SUPPLY · 60 CT",
            "caption": "Sixty gummies equals a full 30-day supply without buying four separate supplements every month. Check the link in my bio #ad",
        },
        {
            "angle": "Weekend Grill Balance",
            "spoken_script": "Even after Sunday barbecue with the family I stay consistent with two easy Rootation gummies, link in my bio.",
            "comment_author": "Tony G.",
            "comment_question": "Good for daily consistency?",
            "callout_badge": "DAILY CONSISTENCY",
            "caption": "Weekdays or Sunday cookouts, staying consistent is effortless when your routine takes five seconds. Link in my bio #ad",
        },
    ],
    ("lupita", "en-US"): [
        {
            "angle": "Costco $100 Swap",
            "spoken_script": "Mija, a hundred bucks at Costco for four ugly bottles? No way, grab these two gummies, link in bio.",
            "comment_author": "Rosa T.",
            "comment_question": "Abuelita really ditched Costco bottles?",
            "callout_badge": "ABUELITA SAVES $100",
            "caption": "Listen to grandma, mija! Stop handing Costco a hundred bucks for four separate jars when two sugar-free gummies cover it. Link in my bio #ad",
        },
        {
            "angle": "Walmart 4-in-1",
            "spoken_script": "Walked through Walmart mija and laughed at three pricey bottles, ordered this four in one jar, link in bio.",
            "comment_author": "Linda M.",
            "comment_question": "Where did you order yours Lupita?",
            "callout_badge": "SMART 4-IN-1 PICK",
            "caption": "Walmart wanted triple for separate bottles, so grandma ordered the Rootation 4-in-1 jar straight from Amazon US. Link in my bio #ad",
        },
        {
            "angle": "0g Sugar / No Bitter Pills",
            "spoken_script": "At sixty seven I refuse giant horse pills mija, these soft zero sugar gummies taste amazing, link in bio.",
            "comment_author": "Gloria S.",
            "comment_question": "Are they easy to chew?",
            "callout_badge": "SOFT · 0g SUGAR",
            "caption": "Life is too short for bitter drops and giant capsules, mija! Two soft sugar-free gummies every day and keep smiling. Link in my bio #ad",
        },
        {
            "angle": "After-45 Dinner Ritual",
            "spoken_script": "Right after dinner mija I pair my cinnamon tea with two simple Rootation gummies every night, link in bio.",
            "comment_author": "Nora R.",
            "comment_question": "Cute evening routine Abuelita!",
            "callout_badge": "ABUELITA NIGHT RITUAL",
            "caption": "Dinner, warm tea, and two sugar-free Rootation gummies—simple habits you actually enjoy keeping every night. Link in my bio #ad",
        },
        {
            "angle": "Amazon US Delivery",
            "spoken_script": "Didn't even leave my porch mija, the real burgundy Rootation bottle came straight from Amazon US, link bio.",
            "comment_author": "Patricia D.",
            "comment_question": "How do I spot the real bottle?",
            "callout_badge": "ORIGINAL BURGUNDY JAR",
            "caption": "Don't fall for lookalikes, mija—look for the burgundy Rootation jar shipped fast from Amazon US. Link in my bio #ad",
        },
        {
            "angle": "Real Buyer Comment Reply",
            "spoken_script": "Look mija, you get berberine, Ceylon cinnamon, chromium, and apple cider vinegar in two gummies, link in bio.",
            "comment_author": "Martha V.",
            "comment_question": "What four things are in it?",
            "callout_badge": "4 CLASSICS IN 1",
            "caption": "Answering my favorite commenters: berberine, Ceylon cinnamon, chromium, and ACV packed into two easy daily gummies. Link in my bio #ad",
        },
        {
            "angle": "9PM Kitchen Craving",
            "spoken_script": "When sweet bread calls my name at nine PM mija, two gummies close the kitchen fast, link in bio.",
            "comment_author": "Sofia K.",
            "comment_question": "No more late-night sweet bread?",
            "callout_badge": "9PM KITCHEN CLOSED",
            "caption": "Sweet bread doesn't run this kitchen anymore, mija! Two Rootation gummies and lights out for the pantry. Link in my bio #ad",
        },
        {
            "angle": "Pantry Declutter",
            "spoken_script": "Tossed five half empty bottles from my cabinet mija and kept only this burgundy Rootation jar, link bio.",
            "comment_author": "Irene C.",
            "comment_question": "Cleaned out the whole cabinet?",
            "callout_badge": "CLEAN PANTRY HACK",
            "caption": "Cleared out five dusty half-used bottles and kept one clean burgundy jar I actually look forward to taking. Link in my bio #ad",
        },
        {
            "angle": "Purse & Grandkids Day",
            "spoken_script": "Even when chasing my grandkids mija I keep this little jar right inside my handbag, link in bio.",
            "comment_author": "Betty L.",
            "comment_question": "Fits right inside your purse?",
            "callout_badge": "PURSE-READY HABIT",
            "caption": "Busy days with family are no excuse to skip your routine, mija. Pop it in your purse and go. Link in my bio #ad",
        },
        {
            "angle": "Sunday Real Talk",
            "spoken_script": "Listen to your abuelita mija and stop waiting until Monday, start your two gummy routine, link in bio.",
            "comment_author": "Carmen A.",
            "comment_question": "How many days per bottle?",
            "callout_badge": "NO EXCUSES MIJA",
            "caption": "Sixty sugar-free gummies for a full 30 days of zero excuses, mija. See the bottle in the link in my bio #ad",
        },
    ],
}


def _ffmpeg_bin() -> str:
    return block6_factory.FFMPEG or node_platform.find_ffmpeg() or "ffmpeg"


def _ffprobe_bin() -> str:
    return block6_factory.FFPROBE or node_platform.find_ffprobe() or "ffprobe"


def _normalize_page_key(page_key: str) -> str:
    pk = re.sub(r"[^a-z0-9_-]+", "", (page_key or "sofia").strip().lower())
    return pk if pk in PERSONA_VOICES else "sofia"


def _normalize_lang(target_lang: str) -> str:
    raw = (target_lang or "es-US").strip().lower()
    if raw.startswith("en"):
        return "en-US"
    return "es-US"


def _count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9$'-]+", text or ""))


def _has_forbidden_content(text: str) -> list[str]:
    issues: list[str] = []
    t = text or ""
    if block6_factory.FORBIDDEN_MEDICAL_RE.search(t) or FORBIDDEN_EN_MEDICAL_RE.search(t):
        issues.append("medical_claim")
    if block6_factory.FORBIDDEN_DM_CTA_RE.search(t) or FORBIDDEN_EN_DM_RE.search(t):
        issues.append("dm_spam_cta")
    return issues


def _lint_variant(variant: dict[str, Any], *, strict_word_range: bool = True) -> tuple[bool, list[str]]:
    errors: list[str] = []
    spoken = str(variant.get("spoken_script") or "").strip()
    caption = str(variant.get("caption") or "").strip()
    comment_q = str(variant.get("comment_question") or "").strip()
    badge = str(variant.get("callout_badge") or "").strip()

    if not spoken:
        errors.append("empty_spoken_script")
    wc = _count_words(spoken)
    if strict_word_range and not (14 <= wc <= 19):
        errors.append(f"word_count_{wc}_outside_14_19")

    for src_name, txt in (("spoken_script", spoken), ("caption", caption), ("comment_question", comment_q), ("callout_badge", badge)):
        for hit in _has_forbidden_content(txt):
            errors.append(f"{src_name}:{hit}")

    if FORBIDDEN_URL_RE.search(spoken):
        errors.append("spoken_script:url")
    if FORBIDDEN_URL_RE.search(caption):
        errors.append("caption:url")
    if "#ad" not in caption.lower():
        errors.append("caption:missing_ad")
    if len(caption) < 15:
        errors.append("caption:too_short")

    return len(errors) == 0, errors


def _probe_duration(path: Path) -> float:
    if not path or not str(path).strip() or not path.exists():
        return 0.0
    fp = _ffprobe_bin()
    if fp:
        try:
            p = subprocess.run(
                [fp, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if p.returncode == 0 and p.stdout.strip():
                return max(0.0, round(float(p.stdout.strip()), 2))
        except Exception:
            pass
    info = block6_factory.probe_media(path)
    return float(info.get("duration_sec") or 0.0)


def _has_audio_stream(path: Path) -> bool:
    if not path.exists():
        return False
    info = block6_factory.probe_media(path)
    return bool(info.get("has_audio"))


def extract_persona_voice_ref(video_path: Path, page_key: str) -> Path | None:
    """Extract a clean 6.0s 24kHz mono WAV voice reference clip for voice-clone backends."""
    vp = Path(video_path)
    if not vp.exists() or not vp.is_file():
        return None
    ff = _ffmpeg_bin()
    if not ff or (os.path.sep in ff and not Path(ff).exists()):
        if not shutil.which(ff):
            return None

    pk = _normalize_page_key(page_key)
    ref_dir = ROOTATION_DIR / "voice_refs"
    ref_dir.mkdir(parents=True, exist_ok=True)
    out_wav = ref_dir / f"{pk}_ref.wav"

    cmd = [
        ff, "-y", "-i", str(vp),
        "-vn", "-t", "6.0",
        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
        str(out_wav),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if proc.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 100:
            return out_wav
    except Exception:
        pass
    return None


def _mine_objections_safe(limit: int = 5) -> list[dict[str, Any]]:
    mine_fn = getattr(block9_strategist, "mine_live_objections", None)
    if not callable(mine_fn):
        return []
    try:
        res = mine_fn(limit=limit)
        if isinstance(res, dict):
            top = res.get("top_objections") or res.get("clusters") or []
            return [c for c in top if isinstance(c, dict)]
    except Exception:
        pass
    return []


def _parse_ai_variants(raw_text: str, *, page_key: str, target_lang: str) -> list[dict[str, Any]]:
    """Parse JSON or delimited lines from $0 Pocket AI and validate strictly."""
    txt = (raw_text or "").strip()
    if not txt:
        return []

    parsed: list[dict[str, Any]] = []
    # Try JSON array first
    m_json = re.search(r"\[[\s\S]*\]", txt)
    if m_json:
        try:
            arr = json.loads(m_json.group(0))
            if isinstance(arr, list):
                for item in arr:
                    if isinstance(item, dict):
                        parsed.append(item)
        except Exception:
            parsed = []

    # Fallback pipe-delimited lines: CLONE_1: angle | spoken_script | author | question | badge | caption
    if not parsed:
        for line in txt.splitlines():
            clean_l = line.strip()
            m_line = re.match(r"(?:CLONE_?\d+|VARIANT_?\d+|\d+[\.\)])\s*[:\-]?\s*(.+)$", clean_l, re.I)
            body = m_line.group(1) if m_line else clean_l
            parts = [block2_ai.sanitize_plain_text(p) for p in body.split("|")]
            if len(parts) >= 2:
                angle = parts[0][:48] or "Winner Clone"
                spoken = parts[1]
                author = parts[2][:28] if len(parts) > 2 and parts[2] else ("Elena R." if target_lang == "es-US" else "Monica R.")
                question = parts[3][:72] if len(parts) > 3 and parts[3] else (
                    "¿En serio funciona con dos al día?" if target_lang == "es-US" else "Two gummies really cover it?"
                )
                badge = (parts[4][:28] if len(parts) > 4 and parts[4] else angle[:24]).upper()
                cap = parts[5] if len(parts) > 5 and parts[5] else (
                    f"{spoken} Enlace en mi bio #ad" if target_lang == "es-US" else f"{spoken} Link in my bio #ad"
                )
                parsed.append({
                    "angle": angle,
                    "spoken_script": spoken,
                    "comment_author": author,
                    "comment_question": question,
                    "callout_badge": badge,
                    "caption": cap,
                })

    valid: list[dict[str, Any]] = []
    for item in parsed:
        cap = block2_ai.sanitize_plain_text(str(item.get("caption") or ""))
        if cap and "#ad" not in cap.lower():
            cap = f"{cap} #ad"
        cand = {
            "angle": block2_ai.sanitize_plain_text(str(item.get("angle") or "Winner Clone"))[:48],
            "spoken_script": block2_ai.sanitize_plain_text(str(item.get("spoken_script") or "")),
            "comment_author": block2_ai.sanitize_plain_text(str(item.get("comment_author") or "Elena R."))[:28],
            "comment_question": block2_ai.sanitize_plain_text(str(item.get("comment_question") or ""))[:76],
            "callout_badge": block2_ai.sanitize_plain_text(str(item.get("callout_badge") or "ROOTATION 4-EN-1"))[:28].upper(),
            "caption": cap,
            "target_lang": target_lang,
        }
        ok, _ = _lint_variant(cand, strict_word_range=True)
        if ok:
            valid.append(cand)
    return valid


def _call_pocket_ai_variants(
    *,
    page_key: str,
    count: int,
    target_lang: str,
    source_angle: str,
    objections: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if os.environ.get("NODE_CONTROL_DISABLE_POCKET_AI", "") == "1":
        return []
    persona = PERSONA_VOICES[page_key]
    obj_str = "; ".join(
        f"{c.get('label', '')} ({c.get('hook_angle', '')})" for c in objections[:4] if c.get("label")
    ) or "costco_swap, walmart_4in1, zero_sugar, dinner_ritual, amazon_us"
    lang_label = "US Spanish (es-US)" if target_lang == "es-US" else "US English (en-US)"
    bio_phrase = "enlace en mi bio" if target_lang == "es-US" else "link in my bio"
    prompt = (
        f"Generate {count} unique Rootation Berberine Gummies 9:16 Reel hook variants in {lang_label} "
        f"for persona '{page_key}' ({persona['voice_style']}).\n"
        f"Source angle: {source_angle or 'Winning Rootation UGC Hook'}\n"
        f"Top live buyer objections: {obj_str}\n"
        f"STRICT RULES:\n"
        f"1) Each spoken_script MUST be 14 to 19 words exact, natural conversational hook ending with '{bio_phrase}'.\n"
        f"2) ZERO medical claims (no medicine/medicina/cure/cura/diabetes/insulin/insulina/treat/blood sugar).\n"
        f"3) ZERO DM-spam CTAs (no 'comenta precio/link', no 'comment link', no 'DM me').\n"
        f"4) Caption MUST include #ad and ZERO URLs.\n"
        f"Return ONLY a JSON array of objects with keys: "
        f"angle, spoken_script, comment_author, comment_question, callout_badge, caption."
    )
    try:
        req = urllib.request.Request(
            f"{POCKET_AI_URL}/generate",
            data=json.dumps({"prompt": prompt, "max_tokens": 900}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("ok"):
            return _parse_ai_variants(str(data.get("text") or ""), page_key=page_key, target_lang=target_lang)
    except Exception:
        pass
    return []


def generate_clone_scripts(
    *,
    page_key: str = "sofia",
    count: int = 5,
    target_lang: str = "es-US",
    source_angle: str = "",
    use_ai: bool = True,
) -> list[dict[str, Any]]:
    """Generate 1..10 distinct, Sentinel-compliant persona hook variants + comment bubbles + captions."""
    pk = _normalize_page_key(page_key)
    lang = _normalize_lang(target_lang)
    n = max(1, min(10, int(count or 1)))
    objections = _mine_objections_safe(limit=5)

    variants: list[dict[str, Any]] = []
    seen_scripts: set[str] = set()
    seen_angles: set[str] = set()

    def _try_add(item: dict[str, Any]) -> bool:
        spoken_norm = re.sub(r"\W+", " ", str(item.get("spoken_script") or "").lower()).strip()
        if not spoken_norm or spoken_norm in seen_scripts:
            return False
        cand = {
            "variant_idx": len(variants) + 1,
            "angle": str(item.get("angle") or f"Variant {len(variants) + 1}").strip(),
            "spoken_script": str(item.get("spoken_script") or "").strip(),
            "comment_author": str(item.get("comment_author") or "Elena R.").strip(),
            "comment_question": str(item.get("comment_question") or "").strip(),
            "callout_badge": str(item.get("callout_badge") or "ROOTATION 4-EN-1").strip(),
            "caption": str(item.get("caption") or "").strip(),
            "target_lang": lang,
        }
        ok, _ = _lint_variant(cand, strict_word_range=True)
        if not ok:
            return False
        seen_scripts.add(spoken_norm)
        seen_angles.add(cand["angle"].lower())
        variants.append(cand)
        return True

    if use_ai:
        ai_items = _call_pocket_ai_variants(
            page_key=pk,
            count=n,
            target_lang=lang,
            source_angle=source_angle,
            objections=objections,
        )
        for item in ai_items:
            if len(variants) >= n:
                break
            _try_add(item)

    if len(variants) < n:
        bank = list(_CURATED_BANK.get((pk, lang)) or _CURATED_BANK[("sofia", lang)])
        # Prioritize templates matching source_angle or top live buyer objections first
        hint_tokens = set(re.findall(r"[a-z0-9]{3,}", (source_angle or "").lower()))
        for obj in objections[:3]:
            hint_tokens.update(re.findall(r"[a-z0-9]{3,}", str(obj.get("label") or "").lower()))
            hint_tokens.update(re.findall(r"[a-z0-9]{3,}", str(obj.get("hook_angle") or "").lower()))
        if hint_tokens:
            bank.sort(
                key=lambda row: -sum(
                    1 for tok in hint_tokens
                    if tok in (row["angle"] + " " + row["spoken_script"]).lower()
                )
            )
        for row in bank:
            if len(variants) >= n:
                break
            _try_add(row)

    for idx, v in enumerate(variants, 1):
        v["variant_idx"] = idx
    return variants[:n]


def _convert_audio_to_wav(src_audio: Path, out_wav: Path) -> bool:
    ff = _ffmpeg_bin()
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ff, "-y", "-i", str(src_audio), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        return proc.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 100
    except Exception:
        return False


def _find_edge_tts_cli() -> str | None:
    venv_cli = Path.home() / "video-ai" / "bin" / "edge-tts"
    if venv_cli.exists() and os.access(venv_cli, os.X_OK):
        return str(venv_cli)
    return shutil.which("edge-tts")


def _try_edge_tts(text: str, out_wav: Path, *, voice: str, fallback_voice: str, rate: str, pitch: str) -> tuple[bool, str, str]:
    cli_path = _find_edge_tts_cli()
    has_module = False
    try:
        import edge_tts  # type: ignore  # noqa: F401
        has_module = True
    except ImportError:
        has_module = False

    if not cli_path and not has_module:
        return False, voice, "edge-tts not installed"

    last_err = ""
    voices_to_try = [voice] + ([fallback_voice] if fallback_voice and fallback_voice != voice else [])
    for v_name in voices_to_try:
        with tempfile.TemporaryDirectory(prefix="edge_tts_") as td:
            mp3_path = Path(td) / "tts.mp3"
            try:
                if cli_path:
                    proc = subprocess.run(
                        [
                            cli_path,
                            "--voice", v_name,
                            f"--rate={rate}",
                            f"--pitch={pitch}",
                            "--text", text,
                            "--write-media", str(mp3_path),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=45,
                    )
                    if proc.returncode != 0:
                        last_err = (proc.stderr or proc.stdout or "edge-tts cli failed")[-200:]
                        continue
                else:
                    import asyncio
                    import edge_tts  # type: ignore

                    async def _run() -> None:
                        comm = edge_tts.Communicate(text, v_name, rate=rate, pitch=pitch)
                        await comm.save(str(mp3_path))

                    asyncio.run(_run())

                if mp3_path.exists() and mp3_path.stat().st_size > 100 and _convert_audio_to_wav(mp3_path, out_wav):
                    return True, v_name, ""
                last_err = "edge-tts produced empty audio or FFmpeg WAV convert failed"
            except Exception as exc:
                last_err = str(exc)[:200]
    return False, voice, last_err or "edge-tts failed"


def _find_gemini_api_cli() -> str | None:
    venv_cli = Path.home() / "video-ai" / "bin" / "gemini-api"
    if venv_cli.exists() and os.access(venv_cli, os.X_OK):
        return str(venv_cli)
    return shutil.which("gemini-api")


def _try_gemini_tts(text: str, out_wav: Path, *, voice_style: str, lang: str) -> tuple[bool, str, str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    cli_path = _find_gemini_api_cli()
    if not api_key or not cli_path:
        return False, "gemini-tts", "GEMINI_API_KEY or gemini-api binary unavailable"
    with tempfile.TemporaryDirectory(prefix="gemini_tts_") as td:
        tmp_audio = Path(td) / "gemini_tts.wav"
        try:
            proc = subprocess.run(
                [cli_path, "tts", "--text", text, "--lang", lang, "--style", voice_style, "--out", str(tmp_audio)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode == 0 and tmp_audio.exists() and _convert_audio_to_wav(tmp_audio, out_wav):
                return True, "gemini-tts", ""
            return False, "gemini-tts", (proc.stderr or proc.stdout or "gemini-api tts failed")[-200:]
        except Exception as exc:
            return False, "gemini-tts", str(exc)[:200]


def _try_mac_say(text: str, out_wav: Path, *, mac_voice: str) -> tuple[bool, str, str]:
    say_bin = shutil.which("say")
    if sys.platform != "darwin" or not say_bin:
        return False, mac_voice, "macOS say unavailable"
    with tempfile.TemporaryDirectory(prefix="mac_say_") as td:
        aiff_path = Path(td) / "say.aiff"
        try:
            proc = subprocess.run(
                [say_bin, "-v", mac_voice, "-o", str(aiff_path), text],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0 and aiff_path.exists() and _convert_audio_to_wav(aiff_path, out_wav):
                return True, mac_voice, ""
            return False, mac_voice, (proc.stderr or "macOS say failed")[-200:]
        except Exception as exc:
            return False, mac_voice, str(exc)[:200]


def synthesize_persona_tts(
    text: str,
    out_wav: Path,
    *,
    page_key: str = "sofia",
    lang: str = "es-US",
    backend: str = "auto",
) -> dict[str, Any]:
    """Synthesize persona voiceover WAV via pluggable $0 TTS backends with graceful passthrough."""
    pk = _normalize_page_key(page_key)
    norm_lang = _normalize_lang(lang)
    cfg = PERSONA_VOICES[pk]
    primary_voice = str(cfg.get(norm_lang) or cfg["es-US"])
    fallback_voice = str(cfg.get(f"{norm_lang}_fallback") or "")
    rate = str(cfg.get("rate") or "+0%")
    pitch = str(cfg.get("pitch") or "+0Hz")
    mac_voice = str((cfg.get("mac_voices") or {}).get(norm_lang) or "Paulina")
    out_p = Path(out_wav)
    req_backend = (backend or "auto").strip().lower()

    if req_backend == "passthrough":
        return {
            "ok": True,
            "backend": "original_audio",
            "wav_path": "",
            "duration_sec": 0.0,
            "voice": primary_voice,
            "error": "",
        }

    order = (
        ["edge-tts", "gemini-tts", "mac-say"]
        if req_backend == "auto"
        else [req_backend]
    )
    last_err = ""
    for candidate in order:
        if candidate in ("edge-tts", "edge_tts", "edge"):
            ok, used_voice, err = _try_edge_tts(
                text, out_p,
                voice=primary_voice,
                fallback_voice=fallback_voice,
                rate=rate,
                pitch=pitch,
            )
            if ok:
                return {
                    "ok": True,
                    "backend": "edge-tts",
                    "wav_path": str(out_p),
                    "duration_sec": _probe_duration(out_p),
                    "voice": used_voice,
                    "error": "",
                }
            last_err = err
        elif candidate in ("gemini-tts", "gemini_tts", "gemini"):
            ok, used_voice, err = _try_gemini_tts(text, out_p, voice_style=str(cfg["voice_style"]), lang=norm_lang)
            if ok:
                return {
                    "ok": True,
                    "backend": "gemini-tts",
                    "wav_path": str(out_p),
                    "duration_sec": _probe_duration(out_p),
                    "voice": used_voice,
                    "error": "",
                }
            last_err = err
        elif candidate in ("mac-say", "mac_say", "say"):
            ok, used_voice, err = _try_mac_say(text, out_p, mac_voice=mac_voice)
            if ok:
                return {
                    "ok": True,
                    "backend": "mac-say",
                    "wav_path": str(out_p),
                    "duration_sec": _probe_duration(out_p),
                    "voice": used_voice,
                    "error": "",
                }
            last_err = err
        else:
            last_err = f"Unknown TTS backend: {candidate}"

    if req_backend == "auto":
        return {
            "ok": True,
            "backend": "original_audio",
            "wav_path": "",
            "duration_sec": 0.0,
            "voice": primary_voice,
            "error": last_err,
        }
    return {
        "ok": False,
        "backend": req_backend,
        "wav_path": "",
        "duration_sec": 0.0,
        "voice": primary_voice,
        "error": last_err or "TTS synthesis failed",
    }


def _discover_broll_candidates() -> list[Path]:
    if not ASSETS_DIR.exists():
        return []
    cands = [
        p for p in sorted(ASSETS_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in (".mov", ".mp4") and not p.name.startswith(".")
    ]
    # Prefer physical 4K IMG_* Rootation jar shots first
    img_first = [p for p in cands if p.name.upper().startswith("IMG_")]
    rest = [p for p in cands if not p.name.upper().startswith("IMG_")]
    return img_first + rest


def _apply_colab_gpu(source_video: Path, audio_wav: Path, out_video: Path) -> dict[str, Any]:
    webhook = os.environ.get("COLAB_LIPSYNC_WEBHOOK", "").strip()
    synced_dir = ROOTATION_DIR / "colab_synced"
    local_candidates = [
        synced_dir / f"{source_video.stem}_lipsync.mp4",
        synced_dir / f"{source_video.stem}.mp4",
    ]
    for cand in local_candidates:
        if cand.exists() and cand.is_file() and cand.stat().st_size > 10_000:
            out_video.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cand, out_video)
            return {
                "ok": True,
                "mode": "colab_gpu",
                "output_path": str(out_video),
                "duration_sec": _probe_duration(out_video),
                "error": "",
            }

    if webhook:
        try:
            payload = {
                "source_video": str(source_video),
                "audio_wav": str(audio_wav) if audio_wav and str(audio_wav) else "",
                "out_video": str(out_video),
            }
            req = urllib.request.Request(
                webhook,
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=180.0) as resp:
                res = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(res, dict) and res.get("ok") and out_video.exists():
                return {
                    "ok": True,
                    "mode": "colab_gpu",
                    "output_path": str(out_video),
                    "duration_sec": _probe_duration(out_video),
                    "error": "",
                }
        except Exception as exc:
            return {"ok": False, "mode": "colab_gpu", "output_path": "", "duration_sec": 0.0, "error": str(exc)[:200]}

    return {
        "ok": False,
        "mode": "colab_gpu",
        "output_path": "",
        "duration_sec": 0.0,
        "error": "No COLAB_LIPSYNC_WEBHOOK or colab_synced MP4 found (run notebooks/station_lipsync_colab.ipynb)",
    }


def _apply_gemini_omni(source_video: Path, audio_wav: Path, out_video: Path) -> dict[str, Any]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    cli_path = _find_gemini_api_cli()
    if not api_key or not cli_path:
        return {
            "ok": False,
            "mode": "gemini_omni",
            "output_path": "",
            "duration_sec": 0.0,
            "error": "GEMINI_API_KEY or gemini-api binary unavailable",
        }
    out_video.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cli_path, "video",
        "-m", "gemini-omni-1.2-flash",
        "--video", str(source_video),
        "--out", str(out_video),
    ]
    if audio_wav and str(audio_wav) and audio_wav.exists():
        cmd += ["--audio", str(audio_wav)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode == 0 and out_video.exists() and out_video.stat().st_size > 10_000:
            return {
                "ok": True,
                "mode": "gemini_omni",
                "output_path": str(out_video),
                "duration_sec": _probe_duration(out_video),
                "error": "",
            }
        return {
            "ok": False,
            "mode": "gemini_omni",
            "output_path": "",
            "duration_sec": 0.0,
            "error": (proc.stderr or proc.stdout or "gemini-omni failed")[-200:],
        }
    except Exception as exc:
        return {"ok": False, "mode": "gemini_omni", "output_path": "", "duration_sec": 0.0, "error": str(exc)[:200]}


def _remaster_broll_voiceover(
    source_video: Path,
    audio_wav: Path,
    out_video: Path,
    *,
    broll_path: Path | None = None,
) -> dict[str, Any]:
    """Zero-GPU Hook-Reaction (1.6s) + 4K Jar B-Roll Cutaway + Close-Up + Voiceover Sync."""
    ff = _ffmpeg_bin()
    out_video.parent.mkdir(parents=True, exist_ok=True)

    has_override_audio = bool(audio_wav and str(audio_wav).strip() and Path(audio_wav).exists() and Path(audio_wav).stat().st_size > 100)
    aud_dur = _probe_duration(Path(audio_wav)) if has_override_audio else 0.0
    src_dur = _probe_duration(source_video)
    target_dur = max(7.2, round((aud_dur + 0.35) if aud_dur > 0 else max(src_dur, 7.5), 2))
    target_dur = min(44.0, target_dur)

    hook_sec = 1.60
    tail_sec = 2.00 if target_dur >= 7.2 else 1.40
    mid_sec = round(max(3.20, target_dur - hook_sec - tail_sec), 2)

    resolved_broll = broll_path if (broll_path and broll_path.exists() and broll_path.is_file()) else None
    if resolved_broll is None:
        cands = _discover_broll_candidates()
        resolved_broll = cands[0] if cands else None

    mid_source = resolved_broll if resolved_broll else source_video
    vf_open = "scale=1166:2074:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1"
    vf_mid = (
        "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1"
        if resolved_broll
        else "scale=1220:2170:force_original_aspect_ratio=increase,crop=1080:1920,eq=contrast=1.03:saturation=1.05,fps=30,setsar=1"
    )
    vf_tail = "scale=1120:1990:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1"

    with tempfile.TemporaryDirectory(prefix="lipsync_remaster_") as td:
        wd = Path(td)
        seg1 = wd / "seg1_open.mp4"
        seg2 = wd / "seg2_mid.mp4"
        seg3 = wd / "seg3_tail.mp4"
        concat_vid = wd / "concat_vid.mp4"

        seg_specs = [
            (source_video, hook_sec, vf_open, seg1, 0.0),
            (mid_source, mid_sec, vf_mid, seg2, 0.0),
            (source_video, tail_sec, vf_tail, seg3, max(0.0, round(src_dur - tail_sec, 2)) if src_dur > tail_sec + 0.5 else 0.0),
        ]
        for inp, dur_s, vf, seg_out, seek_s in seg_specs:
            cmd = [ff, "-y", "-stream_loop", "-1"]
            if seek_s > 0:
                cmd += ["-ss", f"{seek_s:.2f}"]
            cmd += [
                "-t", f"{dur_s:.2f}",
                "-i", str(inp),
                "-an", "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                str(seg_out),
            ]
            p_seg = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if p_seg.returncode != 0 or not seg_out.exists():
                return {
                    "ok": False,
                    "mode": "broll_voiceover_remaster",
                    "output_path": "",
                    "duration_sec": 0.0,
                    "error": f"Segment encode failed: {p_seg.stderr[-220:]}",
                }

        concat_txt = wd / "concat.txt"
        concat_txt.write_text(f"file '{seg1}'\nfile '{seg2}'\nfile '{seg3}'\n", encoding="utf-8")
        p_cat = subprocess.run(
            [ff, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(concat_vid)],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if p_cat.returncode != 0 or not concat_vid.exists():
            return {
                "ok": False,
                "mode": "broll_voiceover_remaster",
                "output_path": "",
                "duration_sec": 0.0,
                "error": f"Concat failed: {p_cat.stderr[-220:]}",
            }

        # Mux clean voiceover WAV or original audio (padded/trimmed to video duration)
        mux_cmd = [ff, "-y", "-i", str(concat_vid)]
        if has_override_audio:
            mux_cmd += [
                "-i", str(audio_wav),
                "-filter_complex", "[1:a]apad[aud]",
                "-map", "0:v:0", "-map", "[aud]",
                "-shortest",
            ]
        elif _has_audio_stream(source_video):
            mux_cmd += [
                "-stream_loop", "-1", "-i", str(source_video),
                "-map", "0:v:0", "-map", "1:a:0",
                "-shortest",
            ]
        else:
            mux_cmd += [
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-map", "0:v:0", "-map", "1:a:0",
                "-shortest",
            ]
        mux_cmd += [
            "-c:v", "copy",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
            "-movflags", "+faststart",
            str(out_video),
        ]
        p_mux = subprocess.run(mux_cmd, capture_output=True, text=True, timeout=120)
        if p_mux.returncode != 0 or not out_video.exists():
            return {
                "ok": False,
                "mode": "broll_voiceover_remaster",
                "output_path": "",
                "duration_sec": 0.0,
                "error": f"Audio mux failed: {p_mux.stderr[-220:]}",
            }

    return {
        "ok": True,
        "mode": "broll_voiceover_remaster",
        "output_path": str(out_video),
        "duration_sec": _probe_duration(out_video),
        "used_broll": resolved_broll.name if resolved_broll else "",
        "error": "",
    }


def apply_lipsync(
    source_video: Path,
    audio_wav: Path,
    out_video: Path,
    *,
    mode: str = "auto",
    broll_path: Path | None = None,
) -> dict[str, Any]:
    """Apply lip-sync / voiceover-cutaway remastering via pluggable backends."""
    src_p = Path(source_video)
    out_p = Path(out_video)
    if not src_p.exists() or not src_p.is_file():
        return {"ok": False, "mode": mode, "output_path": "", "duration_sec": 0.0, "error": f"Source video not found: {src_p}"}

    req_mode = (mode or "auto").strip().lower()
    if req_mode in ("colab", "colab_gpu"):
        return _apply_colab_gpu(src_p, audio_wav, out_p)

    if req_mode == "gemini_omni":
        return _apply_gemini_omni(src_p, audio_wav, out_p)

    if req_mode == "auto":
        # Check Colab webhook / synced asset first when configured
        if os.environ.get("COLAB_LIPSYNC_WEBHOOK", "").strip() or (ROOTATION_DIR / "colab_synced" / f"{src_p.stem}_lipsync.mp4").exists():
            res = _apply_colab_gpu(src_p, audio_wav, out_p)
            if res.get("ok"):
                return res
        # Check explicitly enabled Gemini Omni
        if os.environ.get("ENABLE_GEMINI_OMNI_LIPSYNC") == "1" and os.environ.get("GEMINI_API_KEY", "").strip():
            res = _apply_gemini_omni(src_p, audio_wav, out_p)
            if res.get("ok"):
                return res

    return _remaster_broll_voiceover(src_p, audio_wav, out_p, broll_path=broll_path)


def _fallback_compose_reel(
    *,
    hook_path: Path,
    output_path: Path,
    script_text: str,
    normalize_audio: bool = True,
    audio_override_path: str = "",
) -> dict[str, Any]:
    """Clean FFmpeg + block6_factory caption fallback when broadcast_compositor is unavailable."""
    ff = _ffmpeg_bin()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(7.0, _probe_duration(hook_path) or 8.0)

    rendered_caps: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="cloner_comp_") as td:
        wd = Path(td)
        beats = block6_factory.build_caption_beats_from_script(script_text, total_duration=dur) if script_text.strip() else []
        if beats and block6_factory.CAP_PY.exists():
            try:
                rendered_caps = block6_factory._render_caption_pngs(beats, wd)
            except Exception:
                rendered_caps = []

        cmd = [ff, "-y", "-i", str(hook_path)]
        for cap in rendered_caps:
            cmd += ["-i", cap["out_png"]]

        has_override = bool(audio_override_path and Path(audio_override_path).exists())
        audio_input_idx = len(rendered_caps) + 1
        if has_override:
            cmd += ["-i", str(audio_override_path)]

        if rendered_caps:
            fg_parts: list[str] = []
            prev = "[0:v]"
            for idx, cap in enumerate(rendered_caps, 1):
                nxt = f"[v{idx}]" if idx < len(rendered_caps) else "[vout]"
                fg_parts.append(f"{prev}[{idx}:v]overlay=0:0:enable='between(t,{cap['start']:.2f},{cap['end']:.2f})'{nxt}")
                prev = nxt
            cmd += ["-filter_complex", ";".join(fg_parts), "-map", "[vout]"]
        else:
            cmd += ["-map", "0:v"]

        if has_override:
            cmd += ["-map", f"{audio_input_idx}:a", "-shortest"]
        else:
            cmd += ["-map", "0:a?"]

        if normalize_audio:
            cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]

        cmd += [
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
            "-movflags", "+faststart", str(output_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        if proc.returncode != 0 or not output_path.exists():
            return {"ok": False, "output_path": "", "error": proc.stderr[-250:] if proc.stderr else "Fallback composite failed"}
    return {"ok": True, "output_path": str(output_path), "fallback": True}


def _compose_with_workstream1(
    *,
    hook_path: Path,
    output_path: Path,
    variant: dict[str, Any],
    broll_path: Path | None,
    page_key: str,
    audio_override_path: str,
) -> dict[str, Any]:
    comp_mod = broadcast_compositor
    if comp_mod is None:
        try:
            import importlib
            comp_mod = importlib.import_module("broadcast_compositor")
        except Exception:
            comp_mod = None

    compose_fn = getattr(comp_mod, "compose_broadcast_reel", None) if comp_mod is not None else None
    if callable(compose_fn):
        comment_bubble = {
            "author": variant["comment_author"],
            "question": variant["comment_question"],
            "text": variant["comment_question"],
        }
        try:
            res = compose_fn(
                hook_path=str(hook_path),
                output_path=str(output_path),
                script_text=variant["spoken_script"],
                broll_path=str(broll_path) if broll_path else "",
                broll_sec=3.5,
                page_key=page_key,
                comment_bubble=comment_bubble,
                callout_badge=variant["callout_badge"],
                enable_karaoke=True,
                enable_face_safe=True,
                enable_dynamic_zoom=True,
                enable_antidup=True,
                normalize_audio=True,
                audio_override_path=audio_override_path,
            )
            if isinstance(res, dict) and res.get("ok") and output_path.exists():
                return res
            if output_path.exists() and output_path.stat().st_size > 10_000:
                return {"ok": True, "output_path": str(output_path)}
        except Exception:
            pass

    return _fallback_compose_reel(
        hook_path=hook_path,
        output_path=output_path,
        script_text=variant["spoken_script"],
        normalize_audio=True,
        audio_override_path=audio_override_path,
    )


def _resolve_clone_source(source_file: str) -> Path | None:
    raw = (source_file or "").strip()
    if not raw or raw.startswith("."):
        return None
    allowed_roots = [d.resolve() for d in (READY_DIR, ARCHIVE_DIR, GENERATED_DIR, DOWNLOADS_DIR, ASSETS_DIR) if d.exists()]
    if not allowed_roots:
        return None

    # First check explicit path inside allowed roots (prevents traversal)
    p = Path(raw)
    if p.is_absolute() or "/" in raw or "\\" in raw:
        try:
            rp = p.resolve()
        except Exception:
            return None
        if rp.name.startswith(".") or rp.name.startswith("._"):
            return None
        for root in allowed_roots:
            try:
                rp.relative_to(root)
                if rp.exists() and rp.is_file():
                    return rp
            except ValueError:
                continue
        return None

    # Basename lookup across allowed directories
    if ".." in raw or raw.startswith("._"):
        return None
    for root in allowed_roots:
        cand = (root / raw).resolve()
        try:
            cand.relative_to(root)
        except ValueError:
            continue
        if cand.exists() and cand.is_file():
            return cand
    return None


def get_cloner_job() -> dict[str, Any]:
    """Return a thread-safe snapshot of the current 1-to-10 cloner job."""
    with _CLONE_LOCK:
        snap = dict(_CLONE_JOB)
        snap["outputs"] = list(_CLONE_JOB.get("outputs") or [])
        return snap


def start_clone_winner_job(
    *,
    source_file: str,
    page_key: str = "sofia",
    count: int = 3,
    target_lang: str = "es-US",
    mode: str = "auto",
    auto_schedule: bool = False,
    on_event: Any = None,
) -> dict[str, Any]:
    """Validate inputs fail-closed and clone 1 winning Reel into 1..10 broadcast-ready variants."""
    src_p = _resolve_clone_source(source_file)
    if not src_p:
        return {"ok": False, "error": f"Invalid or missing source video: {source_file}"}

    src_info = block6_factory.probe_media(src_p)
    if not src_info.get("ok"):
        return {"ok": False, "error": f"Unable to probe source media: {src_p.name}"}

    pk = _normalize_page_key(page_key)
    lang = _normalize_lang(target_lang)
    n = max(1, min(10, int(count or 1)))
    clean_mode = (mode or "auto").strip().lower()

    with _CLONE_LOCK:
        if _CLONE_JOB["running"]:
            return {"ok": False, "error": f"Cloner job already running ({_CLONE_JOB['source_file']})"}
        _CLONE_JOB.update({
            "running": True,
            "state": "running",
            "stage": f"Initializing 1-to-{n} cloner for {pk} ({lang})...",
            "source_file": src_p.name,
            "page_key": pk,
            "target_lang": lang,
            "mode": clean_mode,
            "completed_count": 0,
            "total_count": n,
            "outputs": [],
            "voice_ref": "",
            "started_at": time.time(),
            "finished_at": 0.0,
            "error": "",
        })

    def worker() -> None:
        def log(lvl: str, msg: str) -> None:
            if callable(on_event):
                try:
                    on_event(lvl, msg)
                except Exception:
                    pass

        try:
            READY_DIR.mkdir(parents=True, exist_ok=True)
            with _CLONE_LOCK:
                _CLONE_JOB["stage"] = f"Extracting 6.0s voice reference for {pk}..."
            vref = extract_persona_voice_ref(src_p, pk)
            with _CLONE_LOCK:
                _CLONE_JOB["voice_ref"] = str(vref) if vref else ""
                _CLONE_JOB["stage"] = f"Generating {n} compliant {lang} clone scripts..."

            variants = generate_clone_scripts(
                page_key=pk,
                count=n,
                target_lang=lang,
                source_angle=src_p.stem,
                use_ai=True,
            )
            broll_pool = _discover_broll_candidates()
            ts_tag = time.strftime("%m%d_%H%M")

            with tempfile.TemporaryDirectory(prefix="cloner_job_") as td:
                wd = Path(td)
                for idx, var in enumerate(variants, 1):
                    with _CLONE_LOCK:
                        _CLONE_JOB["stage"] = f"Cloning {idx}/{len(variants)}: {var['angle']}..."

                    broll_p = broll_pool[(idx - 1) % len(broll_pool)] if broll_pool else None
                    tts_wav = wd / f"tts_{idx}.wav"
                    tts_res = synthesize_persona_tts(
                        var["spoken_script"],
                        tts_wav,
                        page_key=pk,
                        lang=lang,
                        backend="auto",
                    )
                    wav_arg = str(tts_res.get("wav_path") or "")

                    synced_mp4 = wd / f"synced_{idx}.mp4"
                    sync_res = apply_lipsync(
                        src_p,
                        Path(wav_arg) if wav_arg else Path(),
                        synced_mp4,
                        mode=clean_mode,
                        broll_path=broll_p,
                    )
                    if not sync_res.get("ok"):
                        raise RuntimeError(sync_res.get("error") or f"Lip-sync failed on variant {idx}")

                    safe_angle = re.sub(r"[^a-zA-Z0-9]+", "_", var["angle"]).strip("_")[:20] or f"V{idx}"
                    out_name = f"{pk.upper()}_Clone_{ts_tag}_{idx:02d}_{safe_angle}.mp4"
                    out_tmp = wd / out_name

                    comp_res = _compose_with_workstream1(
                        hook_path=synced_mp4,
                        output_path=out_tmp,
                        variant=var,
                        broll_path=broll_p,
                        page_key=pk,
                        audio_override_path=wav_arg,
                    )
                    if not comp_res.get("ok") or not out_tmp.exists():
                        raise RuntimeError(comp_res.get("error") or f"Composite failed on variant {idx}")

                    final_info = block6_factory.probe_media(out_tmp)
                    lufs = block6_factory.measure_integrated_lufs(out_tmp)
                    qa = block6_factory.evaluate_reel_qa(final_info, lufs=lufs)

                    promoted = False
                    scheduled_slot: dict[str, Any] | None = None
                    if qa.get("passed"):
                        final_path = READY_DIR / out_name
                        shutil.copy2(out_tmp, final_path)
                        block6_factory.ensure_thumbnail(final_path)
                        promoted = True
                        if auto_schedule:
                            slot = block7_publisher.next_staggered_prime_slot_for_page(pk)
                            if slot:
                                enq = block7_publisher.enqueue_scheduled_reel(
                                    out_name,
                                    var["caption"],
                                    float(slot["ts"]),
                                    page_key=pk,
                                )
                                if enq.get("ok"):
                                    scheduled_slot = slot

                    rec = {
                        "variant_idx": idx,
                        "filename": out_name if promoted else "",
                        "angle": var["angle"],
                        "spoken_script": var["spoken_script"],
                        "caption": var["caption"],
                        "tts_backend": tts_res.get("backend"),
                        "lipsync_mode": sync_res.get("mode"),
                        "duration_sec": final_info.get("duration_sec", 0.0),
                        "size_mb": final_info.get("size_mb", 0.0),
                        "qa": qa,
                        "promoted": promoted,
                        "scheduled_slot": scheduled_slot,
                    }
                    with _CLONE_LOCK:
                        _CLONE_JOB["outputs"].append(rec)
                        _CLONE_JOB["completed_count"] = idx

            with _CLONE_LOCK:
                _CLONE_JOB.update({
                    "running": False,
                    "state": "done",
                    "stage": f"Completed {len(variants)}/{n} broadcast clones for {pk}",
                    "finished_at": time.time(),
                    "error": "",
                })
            log("ok", f"1-to-{n} Cloner finished {len(variants)} variants for {pk}")
        except Exception as exc:
            with _CLONE_LOCK:
                _CLONE_JOB.update({
                    "running": False,
                    "state": "error",
                    "stage": "Cloner job failed",
                    "finished_at": time.time(),
                    "error": str(exc)[:260],
                })
            log("fault", f"Cloner job failed: {str(exc)[:160]}")

    t = threading.Thread(target=worker, daemon=True, name="lipsync-cloner-job")
    t.start()
    return {"ok": True, "started": True, "job": get_cloner_job()}
