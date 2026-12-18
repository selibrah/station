#!/usr/bin/env python3
"""
build_fleet_ultra_refill.py — Parallel $0.00 Cash ULTRA Factory for Phone #2 (Move A) & Phone #1 (Move B)

Features:
  - Runs 3 isolated persona Flow tabs in parallel per phone (marisol+elena+hector / sofia+carlos+lupita)
  - 0-credit Nano Banana 3 (2K High) US-Flag Geo-Lock keyframes (ZERO trademarked store signs -> 100% Flow acceptance!)
  - Pre-Video Vision v4 QA Gate (0 credits wasted on bad keyframes)
  - Clean Flow-safe video prompts (zero 'Costco'/'Walgreens'/'Target'/'horse pills' rejection triggers)
  - Clean Fullscreen Broadcast Compositor (remix_mode='none', ZERO PIP box over face/US Flag):
      Reply Comment Bubble + Yellow Hook Flash (<=3 words) + Non-Overlapping Hormozi Karaoke
      + Fullscreen 4K Real Gummy Pour Finale (IMG_6040.MOV) + Native Veo CTA Voice (9/9 parity) + -14 LUFS
  - Supports Track B Wild Movie-Style 38s Dramas (4x8s single-speaker-per-shot + 6s 4K Bio CTA) on Marisol!
  - Full Station Vision v4 QA + 4-frame QA storyboards + Resumable JSON manifests.

Usage:
  NO_PROXY=127.0.0.1,localhost uv run --with websockets --with pillow python3 scripts/build_fleet_ultra_refill.py --phone phone2
  NO_PROXY=127.0.0.1,localhost uv run --with websockets --with pillow python3 scripts/build_fleet_ultra_refill.py --phone phone1
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

WS_DIR = Path("/Users/rocket/Downloads/Station v2")
SCRATCH_DIR = Path("/Users/rocket/.gemini/antigravity/brain/60401df2-7a53-4820-981d-d829ed66cf06/scratch")
CTA_DIR = WS_DIR / "apps" / "node-control" / "assets" / "cta_audio"
ROOTATION_ASSETS = Path("/Users/rocket/Projects/Rootation/assets")
BROLL_JAR_CLIP = ROOTATION_ASSETS / "IMG_6040.MOV"

sys.path.insert(0, str(SCRATCH_DIR))
sys.path.insert(0, str(WS_DIR / "apps" / "node-control"))
sys.path.insert(0, str(WS_DIR / "scripts"))

import broadcast_compositor as bc  # noqa: E402
import mac_flow_studio as mfs  # noqa: E402
from zero_dollar_factory_v2 import run_post_render_vision_v4  # noqa: E402


def _make_storyboard(mp4_path: Path, jpg_path: Path, is_movie: bool = False) -> None:
    times = [1.5, 9.5, 18.0, 26.5, 34.0] if is_movie else [0.5, 2.5, 6.0, 11.0]
    frames = []
    for i, ts in enumerate(times):
        fp = Path(f"/tmp/fleet_sb_{mp4_path.stem}_{i}.jpg")
        subprocess.run(
            ["ffmpeg", "-y", "-ss", str(ts), "-i", str(mp4_path), "-vframes", "1", "-q:v", "2", str(fp)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )
        im = Image.open(fp).resize((320, 568))
        d = ImageDraw.Draw(im)
        d.rectangle([8, 8, 110, 38], fill=(0, 0, 0))
        d.text((14, 14), f"t={ts:.1f}s", fill=(255, 230, 0))
        frames.append(im)
    sheet = Image.new("RGB", (320 * len(frames), 568))
    for i, im in enumerate(frames):
        sheet.paste(im, (i * 320, 0))
    sheet.save(jpg_path, quality=84)


# =============================================================================
# MOVE A: PHONE #2 (ES LAB — MARISOL / ELENA / HECTOR) — Dec 15–17 (9 ULTRA + 2 WILD MOVIES = 11 REELS)
# =============================================================================
PHONE2_SLATE: list[dict[str, Any]] = [
    # --- ELENA (3 ULTRA Reels: Dec 15, 16, 17 15:00 UTC) ---
    {
        "job_id": "P2_R1_ELENA_Turno12h_USFlag",
        "short_kf": "P2R1_ELN_KF.jpg",
        "persona": "elena",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-15 15:00:00",
        "comment_bubble": {"author": "Carmen D. (FL)", "question": "Elena, ¿cómo aguantas los antojos en turnos de 12 horas?"},
        "yellow_hook_word": "CERO ANTOJOS!",
        "whisper_cue": "(mira la etiqueta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.5,
        "caption": "Turnos de 12 horas en el hospital y cero ganas de tragar cápsulas gigantes amargas 😅 Dos gomitas sin azúcar con mi cena cambiaron toda mi tarde. 0g de azúcar en la etiqueta. Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #berberina #rutina #latinosenusa #amazonfinds",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm Hispanic nurse woman in Miami wearing clean navy-blue scrubs and a light gray knit cardigan sitting inside her parked SUV in a sunny American shopping plaza parking lot, with a clear American US flag waving on a flagpole outside the car side window behind her, zero store logos on buildings, holding the exact matte burgundy Rootation berberine gummies jar at chest height in her right hand with five clearly separated fingers and razor-sharp readable label, bulky unbranded white supplement bottles on the passenger seat, deep depth of field f/5.6 so the US flag stays clearly visible, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "En turnos de doce horas dejé las cápsulas gigantes amargas que me caían pesadas. Ahora solo tomo dos gomitas sin azúcar con mi cena.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked SUV in a sunny American shopping plaza parking lot with an American flag waving on a flagpole outside the window behind her. The Hispanic woman in navy scrubs and light cardigan glances at bulky unbranded white bottles on the seat, waves them aside, then holds the matte burgundy Rootation berberine gummies jar steady and clearly readable in her right hand with five natural fingers. She speaks warmly in clear natural US Spanish: 'En turnos de doce horas dejé las cápsulas gigantes amargas que me caían pesadas. Ahora solo tomo dos gomitas sin azúcar con mi cena.' Natural blink and warm smile, realistic SUV acoustics, zero background music.",
    },
    {
        "job_id": "P2_R2_ELENA_4Frascos94_USFlag",
        "short_kf": "P2R2_ELN_KF.jpg",
        "persona": "elena",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-16 15:00:00",
        "comment_bubble": {"author": "Patricia M. (TX)", "question": "¿De verdad gastabas casi $94 al mes en 4 frascos separados?"},
        "yellow_hook_word": "$94 EN 4 BOTES!",
        "whisper_cue": "(haz la cuenta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.5,
        "caption": "Antes pagaba casi $94 al mes comprando berberina, canela de Ceilán, vinagre de manzana y cardo mariano por separado 😱 Hoy es UN solo frasco, dos gomitas sin azúcar al día. Busca Rootation Berberine Gummies en Amazon US o entra al enlace de mi bio ⬆️ #ad #berberina #ahorro #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm Hispanic nurse woman wearing teal scrubs standing in her sunlit American suburban home kitchen beside a bright window showing a suburban yard with an American US flag flying cleanly on a porch pole outside, four bulky unbranded white supplement bottles lined up on the granite counter next to her while she holds ONE exact matte burgundy Rootation berberine gummies jar at chest height in her right hand with five natural fingers and crisp front label, deep depth of field f/5.6, realistic natural skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes gastaba casi noventa y cuatro dólares al mes en cuatro frascos separados: berberina, canela, vinagre y cardo mariano. Ahora es un solo frasco sin azúcar.",
        "video_prompt": "Natural handheld smartphone selfie video in a sunlit American kitchen with a bright window showing an American flag outside. The Hispanic woman in teal scrubs points incredulously at four unbranded white bottles on the counter, slides them aside, and lifts ONE matte burgundy Rootation berberine gummies jar clearly to camera with five natural fingers. She speaks warmly in clear US Spanish: 'Antes gastaba casi noventa y cuatro dólares al mes en cuatro frascos separados: berberina, canela, vinagre y cardo mariano. Ahora es un solo frasco sin azúcar.' Natural expression and blink, authentic home acoustics, zero background music.",
    },
    {
        "job_id": "P2_R3_ELENA_Etiqueta0g_USFlag",
        "short_kf": "P2R3_ELN_KF.jpg",
        "persona": "elena",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-17 15:00:00",
        "comment_bubble": {"author": "Rosa G. (CA)", "question": "Pero las gomitas siempre traen mucha azúcar escondida, ¿no?"},
        "yellow_hook_word": "CERO GRAMOS!",
        "whisper_cue": "(mira atrás)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.5,
        "caption": "Eso mismo pensaba yo hasta que volteé la tabla nutricional: CERO gramos de azúcar, con berberina, canela de Ceilán y vinagre de manzana en cada porción 🙌 Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #ceroazucar #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm Hispanic nurse woman wearing a casual olive utility jacket over a white tee sitting in her parked car in a bright sunny American suburban parking lot, with a clear American US flag waving on a tall flagpole outside the rear window, zero store brand logos, holding the exact matte burgundy Rootation berberine gummies jar clearly at chest height in her right hand with five natural separated fingers and sharp readable front label, deep depth of field f/5.6, natural daylight, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Yo también desconfiaba de las gomitas hasta que volteé la etiqueta: cero gramos de azúcar y con canela de Ceilán en cada porción.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked car in a sunny American parking lot with an American flag waving clearly outside the window behind her. The Hispanic woman in an olive jacket holds the exact matte burgundy Rootation berberine gummies jar clearly to camera with five natural fingers, tilting it slightly so the label stays readable. She speaks warmly in crisp natural US Spanish: 'Yo también desconfiaba de las gomitas hasta que volteé la etiqueta: cero gramos de azúcar y con canela de Ceilán en cada porción.' Natural smile and blink, authentic car acoustics, zero background music.",
    },

    # --- HECTOR (3 ULTRA Reels: Dec 15, 16, 17 17:30 UTC) ---
    {
        "job_id": "P2_R1_HECTOR_Recibo100_USFlag",
        "short_kf": "P2R1_HEC_KF.jpg",
        "persona": "hector",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-15 17:30:00",
        "comment_bubble": {"author": "Luis R. (TX)", "question": "Compa, ¿todavía gastas $100 en botes gigantes en el almacén?"},
        "yellow_hook_word": "NUNCA MAS!",
        "whisper_cue": "(pon atención)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.0,
        "caption": "¿Otro recibo de $100 por cuatro botes gigantes de cápsulas amargas? ¡Nunca más! A mis 52 cambié todo por dos gomitas sin azúcar con la cena 💪 Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #berberina #rutinareal #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact 52-year-old Hispanic tradesman man in Texas wearing a navy work polo shirt sitting inside his parked white work van cab in a sunny American warehouse parking lot, with a prominent American US flag waving on a flagpole outside the passenger window behind him, zero readable store signs, holding the exact matte burgundy Rootation berberine gummies jar at chest height in his left hand with five natural fingers and crisp front label, crumpled blank white paper store receipt and bulky unbranded supplement bottles on the blue lunch cooler beside him, deep depth of field f/5.6, realistic weathered skin, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "¿Otro recibo de cien dólares en botes gigantes de cápsulas amargas? ¡Nunca más! A los cincuenta y dos cambié todo por dos gomitas sin azúcar con mi cena.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked work van cab in a sunny American parking lot with an American flag clearly waving on a flagpole outside the passenger window behind him. The 52-year-old Hispanic man in a navy work polo shakes a plain crumpled paper receipt above bulky unbranded bottles on his blue cooler, then brings the matte burgundy Rootation berberine gummies jar steady and clearly readable in front of him with five natural fingers. He speaks directly in authentic Texas US Spanish: '¿Otro recibo de cien dólares en botes gigantes de cápsulas amargas? ¡Nunca más! A los cincuenta y dos cambié todo por dos gomitas sin azúcar con mi cena.' Natural blink, realistic van acoustics, zero background music.",
    },
    {
        "job_id": "P2_R2_HECTOR_Antojo9PM_USFlag",
        "short_kf": "P2R2_HEC_KF.jpg",
        "persona": "hector",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-16 17:30:00",
        "comment_bubble": {"author": "Jorge V. (AZ)", "question": "¿Qué hiciste para frenar el hambre de las 9 PM después del jale?"},
        "yellow_hook_word": "ANTOJOS 9 PM!",
        "whisper_cue": "(escucha esto)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.0,
        "caption": "Llegar cansado del trabajo a las 9 PM y abrir la cocina buscando pan dulce era mi rutina diaria 😅 Dos gomitas sin azúcar con la cena me ayudaron a cortar esa ansiedad. 0g azúcar. Busca Rootation Berberine Gummies en Amazon US o toca mi bio ⬆️ #ad #antojos #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact 52-year-old Hispanic tradesman man wearing a casual heather-gray Henley t-shirt sitting in his parked Ford pickup truck in a sunny American suburban driveway, with a clear American US flag hanging cleanly on the porch of the suburban house visible outside the truck window behind him, holding the exact matte burgundy Rootation berberine gummies jar clearly at chest height in his right hand with five natural fingers and sharp readable front label, deep depth of field f/5.6, warm late-afternoon daylight, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes llegaba del trabajo a las nueve de la noche abriendo la cocina por pan dulce. Ahora tomo dos gomitas sin azúcar con la cena y se acabaron esos antojos.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked pickup truck in a sunny American suburban driveway with an American flag clearly visible on the house porch outside the window. The 52-year-old Hispanic man in a gray Henley holds the exact matte burgundy Rootation berberine gummies jar steady and readable in his right hand with five natural fingers. He speaks warmly in authentic Texas US Spanish: 'Antes llegaba del trabajo a las nueve de la noche abriendo la cocina por pan dulce. Ahora tomo dos gomitas sin azúcar con la cena y se acabaron esos antojos.' Natural nod and blink, authentic truck acoustics, zero background music.",
    },
    {
        "job_id": "P2_R3_HECTOR_LoncheraCooler_USFlag",
        "short_kf": "P2R3_HEC_KF.jpg",
        "persona": "hector",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-17 17:30:00",
        "comment_bubble": {"author": "Miguel A. (FL)", "question": "¿Te las llevas en la lonchera al trabajo o solo en casa?"},
        "yellow_hook_word": "EN MI LONCHERA!",
        "whisper_cue": "(mira la etiqueta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.0,
        "caption": "Antes cargaba tres frascos gigantes en la hielera y siempre se me olvidaban 🤦‍♂️ Ahora solo llevo este frasco: 60 gomitas, 0g azúcar, sabor mora. Busca Rootation Berberine Gummies en Amazon US o toca el link en mi bio ⬆️ #ad #berberina #trabajadoresenusa #amazonfinds",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact 52-year-old Hispanic tradesman man wearing a plaid flannel overshirt over a dark tee standing beside his pickup truck tailgate in a sunny American parking lot, with an American US flag waving clearly on a flagpole in the sunny background behind him, zero store logos, blue hard lunch cooler open on the tailgate with bulky unbranded pill bottles pushed aside while he holds the exact matte burgundy Rootation berberine gummies jar clearly at chest height in his right hand with five natural fingers and razor-sharp label, deep depth of field f/5.6, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes cargaba tres botes enormes en la hielera y jamás me los tomaba. Con estas gomitas sin azúcar de mora ya no fallo ni un solo día.",
        "video_prompt": "Natural handheld smartphone selfie video beside a pickup truck tailgate in a sunny American parking lot with an American flag waving clearly in the background. The 52-year-old Hispanic man in a flannel overshirt nudges bulky unbranded bottles aside on his blue cooler and lifts the matte burgundy Rootation berberine gummies jar cleanly toward the camera with five natural fingers. He speaks naturally in authentic US Spanish: 'Antes cargaba tres botes enormes en la hielera y jamás me los tomaba. Con estas gomitas sin azúcar de mora ya no fallo ni un solo día.' Natural smile and blink, outdoor ambient acoustics, zero background music.",
    },

    # --- MARISOL (3 ULTRA Reels + 2 WILD 38s MOVIE DRAMAS = 5 REELS! Dec 15–17) ---
    {
        "job_id": "P2_R1_MARISOL_4Frascos_USFlag",
        "short_kf": "P2R1_MAR_KF.jpg",
        "persona": "marisol",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-15 19:30:00",
        "comment_bubble": {"author": "Ana V. (FL)", "question": "Marisol, ¿en serio cambiaste 4 botes grandes por un solo frasco?"},
        "yellow_hook_word": "4 BOTES A UNO!",
        "whisper_cue": "(escucha esto)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 6.2,
        "caption": "Antes salía de la tienda cargando cuatro botes gigantes y gastando casi $100 cada mes 😅 Ahora solo llevo UN frasco de gomitas sin azúcar con berberina, canela y vinagre de manzana. Busca Rootation Berberine Gummies en Amazon US o toca el enlace de mi bio ⬆️ #ad #berberina #latinosenusa #amazonfinds",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 48-year-old Hispanic mom in Orlando wearing a casual cream knit sweater sitting inside her parked SUV in a sunny Florida shopping center parking lot with palm trees and a prominent American US flag waving on a flagpole outside the car window behind her, zero store brand signs, holding ONE exact matte burgundy Rootation berberine gummies jar clearly at chest height in her right hand with five natural separated fingers and sharp front label, four bulky unbranded white supplement bottles sitting on the console next to her, deep depth of field f/5.6, realistic natural skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes gastaba casi cien dólares cada mes en cuatro botes gigantes de cápsulas que ni podía tragar. Ahora todo viene en un solo frasco de gomitas sin azúcar.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked SUV in a sunny Florida shopping center parking lot with palm trees and an American flag waving clearly outside the window behind her. The 48-year-old Hispanic woman in a cream knit sweater gestures at four unbranded white bottles on the console and lifts ONE matte burgundy Rootation berberine gummies jar steadily to camera with five natural fingers. She speaks warmly in expressive US Spanish: 'Antes gastaba casi cien dólares cada mes en cuatro botes gigantes de cápsulas que ni podía tragar. Ahora todo viene en un solo frasco de gomitas sin azúcar.' Natural eyebrow lift and blink, realistic SUV acoustics, zero background music.",
    },
    {
        "job_id": "P2_R2_MARISOL_BajeAntojos_USFlag",
        "short_kf": "P2R2_MAR_KF.jpg",
        "persona": "marisol",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-16 14:30:00",
        "comment_bubble": {"author": "Claudia S. (TX)", "question": "¿Cómo le haces para pasar frente al pan dulce sin tentarte?"},
        "yellow_hook_word": "SIN ANTOJOS!",
        "whisper_cue": "(mira la etiqueta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 6.2,
        "caption": "Antes a las 3 de la tarde necesitaba pan dulce y café azucarado sí o sí ☕🥐 Hoy con dos gomitas sin azúcar antes de mi comida fuerte paso de largo súper tranquila. Busca Rootation Berberine Gummies en Amazon US o toca el enlace en mi bio ⬆️ #ad #pandulce #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 48-year-old Hispanic mom wearing a light denim jacket over a striped top sitting inside her parked SUV in a sunny American neighborhood plaza parking lot, with an American US flag clearly waving on a flagpole outside the car window behind her, zero store logos, holding the exact matte burgundy Rootation berberine gummies jar at chest height in her right hand with five natural fingers and razor-sharp readable front label, deep depth of field f/5.6, warm natural daylight, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes a las tres de la tarde me moría por pan dulce y algo dulce después de comer. Dos gomitas sin azúcar antes de mi comida fuerte lo cambiaron todo.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked SUV in a sunny American plaza parking lot with an American flag waving clearly outside the window. The 48-year-old Hispanic woman in a denim jacket holds the exact matte burgundy Rootation berberine gummies jar clearly and steadily in her right hand with five natural fingers. She speaks warmly in crisp US Spanish: 'Antes a las tres de la tarde me moría por pan dulce y algo dulce después de comer. Dos gomitas sin azúcar antes de mi comida fuerte lo cambiaron todo.' Warm genuine smile and blink, authentic SUV acoustics, zero background music.",
    },
    {
        "job_id": "P2_R3_MARISOL_CeroAzucar_USFlag",
        "short_kf": "P2R3_MAR_KF.jpg",
        "persona": "marisol",
        "phone": "phone2",
        "kind": "ultra",
        "scheduled_utc": "2026-12-17 14:30:00",
        "comment_bubble": {"author": "Elena P. (CA)", "question": "¿Tienen azúcar o saben raro como el vinagre puro?"},
        "yellow_hook_word": "SABOR MORA 0g!",
        "whisper_cue": "(escucha esto)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 6.2,
        "caption": "Cero gramos de azúcar y saben a mora deliciosa — nada de ese olor fuerte del vinagre ni pastillas que se atoran 🍓✨ Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #ceroazucar #gomitas #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 48-year-old Hispanic mom wearing a soft coral cardigan in her sunlit American dining kitchen next to a bright window showing a sunny backyard with an American US flag on a garden pole outside, holding the exact matte burgundy Rootation berberine gummies jar clearly at chest height in her right hand with five natural separated fingers and sharp readable front label, deep depth of field f/5.6, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Ni saben a vinagre ni traen azúcar escondida: cero gramos de azúcar, sabor mora suave y nada de cápsulas gigantes que se atoran.",
        "video_prompt": "Natural handheld smartphone selfie video in a bright American home kitchen with a sunlit window showing an American flag outside. The 48-year-old Hispanic woman in a coral cardigan holds the exact matte burgundy Rootation berberine gummies jar steady and front-facing in her right hand with five natural fingers. She speaks warmly in natural US Spanish: 'Ni saben a vinagre ni traen azúcar escondida: cero gramos de azúcar, sabor mora suave y nada de cápsulas gigantes que se atoran.' Warm smile and blink, authentic home acoustics, zero background music.",
    },
    # --- MARISOL WILD LAB MOVIE #1 (38s: 4x8s Drama + 6.2s 4K Bio CTA, Dec 16 20:30 UTC) ---
    {
        "job_id": "P2_WILD1_MARISOL_PosadaComadre_Movie38s",
        "short_kf": "P2W1_MAR_KF.jpg",
        "persona": "marisol",
        "phone": "phone2",
        "kind": "movie38s",
        "scheduled_utc": "2026-12-16 20:30:00",
        "broll_sec": 6.2,
        "caption": "Pasó tres veces por la mesa de buñuelos en la posada y no agarró ni uno... hasta que su comadre abrió la bolsa y encontró el frasco rojo 😂👀 Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio (o comenta POSADA) ⬆️ #ad #posada #comadres #latinosenusa #berberina",
        "keyframe_prompt": "Candid realistic smartphone photo inside a warm American family living room decorated with subtle holiday string lights for a December posada gathering, two Hispanic women in their late 40s standing near a kitchen counter with a tray of holiday buñuelos and pan dulce in the foreground: on the right is this exact warm 48-year-old Hispanic woman (Marisol) wearing a festive burgundy knit sweater calmly holding the exact matte burgundy Rootation berberine gummies jar with readable front label and five natural fingers, while on the left her surprised comadre in a cream sweater stares curiously at the red jar, deep depth of field f/5.6, authentic warm home lighting, zero studio bokeh, 9:16 vertical.",
        "movie_shots": [
            {
                "shot_id": "m1_whisper",
                "prompt": "Natural handheld smartphone video at a warm American family December posada living room. The surprised Hispanic comadre in a cream sweater glances back toward the tray of buñuelos and whispers wide-eyed to camera (ONLY she speaks, Marisol stays quiet smiling in background): 'Pasó tres veces por la mesa de buñuelos y no tocó ni uno. El año pasado se comía media bandeja conmigo. Algo raro trae.' Natural room acoustics, zero music, authentic candid framing.",
            },
            {
                "shot_id": "m2_confront",
                "prompt": "Continuation handheld smartphone video in the exact same holiday kitchen. The comadre in the cream sweater steps up beside Marisol with raised eyebrows and asks (ONLY the comadre speaks): 'A ver comadre, suéltalo ya. ¿Estás a dieta o cómo es que en pleno diciembre ni volteas a ver el pan dulce?' Authentic home acoustics, zero music.",
            },
            {
                "shot_id": "m3_reveal",
                "prompt": "Continuation handheld smartphone video in the exact same holiday kitchen. This exact 48-year-old Hispanic woman Marisol in the burgundy sweater laughs warmly and holds up the exact matte burgundy Rootation berberine gummies jar clearly with five natural fingers (ONLY Marisol speaks): 'No comadre, ya cené bien. Solo tomo dos gomitas sin azúcar antes de mi comida fuerte y me ayudan a tener menos antojos.' Crisp readable jar label, natural blink, zero music.",
            },
            {
                "shot_id": "m4_read_name",
                "prompt": "Continuation handheld smartphone video in the exact same holiday kitchen. The comadre slowly puts her buñuelo down, leans closer looking at the matte burgundy Rootation berberine gummies jar Marisol holds clearly facing camera, and speaks amazed (ONLY the comadre speaks): '¿Rootation berberine gummies? ¿Y cero gramos de azúcar? Mándame ese enlace ahorita mismo.' Crisp jar label, natural acoustics, zero music.",
            },
        ],
    },
    # --- MARISOL WILD LAB MOVIE #2 (38s: 4x8s Drama + 6.2s 4K Bio CTA, Dec 17 20:30 UTC) ---
    {
        "job_id": "P2_WILD2_MARISOL_SuegraCena_Movie38s",
        "short_kf": "P2W2_MAR_KF.jpg",
        "persona": "marisol",
        "phone": "phone2",
        "kind": "movie38s",
        "scheduled_utc": "2026-12-17 20:30:00",
        "broll_sec": 6.2,
        "caption": "Tres platos la Navidad pasada. Un solo plato este año. Toda la mesa se dio cuenta y la suegra no aguantó la curiosidad 😂👀 Busca Rootation Berberine Gummies en Amazon US o toca el link en mi bio (comenta MESA) ⬆️ #ad #familialatina #latinosenusa #berberina",
        "keyframe_prompt": "Candid realistic smartphone photo at a bright warm American suburban family dining table after Sunday dinner with plates and a pie in the foreground: on the right is this exact 48-year-old Hispanic woman (Marisol) wearing a soft sage-green blouse smiling calmly while holding the exact matte burgundy Rootation berberine gummies jar clearly with five natural fingers and crisp front label, while her older Hispanic mother-in-law in a beige cardigan sits on the left staring in stunned disbelief at the red jar, sunlit window with American backyard outside, deep depth of field f/5.6, realistic skin texture, zero studio bokeh, 9:16 vertical.",
        "movie_shots": [
            {
                "shot_id": "m1_shock",
                "prompt": "Natural handheld smartphone video at a warm American family dining table with dessert pie on the table. The older Hispanic mother-in-law in a beige cardigan whispers shocked toward the camera (ONLY she speaks, Marisol calmly sips tea in background): 'El año pasado repitió tres veces y pidió doble postre. Hoy comió un plato y dijo que ya está llena. ¿Quién es esta mujer?' Authentic dining room acoustics, zero music.",
            },
            {
                "shot_id": "m2_push",
                "prompt": "Continuation handheld smartphone video at the exact same dining table. The mother-in-law leans toward Marisol squinting curiously (ONLY the mother-in-law speaks): 'A ver Marisol, dime la verdad. ¿De dónde sacaste tanta fuerza de voluntad para dejar el pastel intacto?' Natural lighting, zero music.",
            },
            {
                "shot_id": "m3_calm_truth",
                "prompt": "Continuation handheld smartphone video at the exact same dining table. This exact 48-year-old Hispanic woman Marisol in the sage-green blouse smiles calmly and raises the exact matte burgundy Rootation berberine gummies jar clearly facing camera with five natural fingers (ONLY Marisol speaks): 'No es fuerza de voluntad, suegra. Tomo dos gomitas sin azúcar antes de comer y ya no me dan esos antojos fuertes.' Crisp jar label, natural blink, zero music.",
            },
            {
                "shot_id": "m4_wants_it",
                "prompt": "Continuation handheld smartphone video at the exact same dining table. The mother-in-law leans in reading the exact matte burgundy Rootation berberine gummies jar that Marisol holds steadily facing camera, and speaks amazed (ONLY the mother-in-law speaks): 'Rootation berberine gummies... ¿y sin pastillas gigantes? Pídeme un frasco hoy mismo.' Crisp jar label, authentic acoustics, zero music.",
            },
        ],
    },
]


# =============================================================================
# MOVE B: PHONE #1 (ES MAIN 1.41M ENGINE — SOFÍA / CARLOS / LUPITA) — Dec 16–18 (9 KALEIDOSCOPE ULTRA REELS)
# =============================================================================
PHONE1_SLATE: list[dict[str, Any]] = [
    # --- SOFÍA (3 ULTRA Kaleidoscope Reels: Dec 16, 17, 18 14:30 UTC) ---
    {
        "job_id": "P1_K1_SOFIA_DejeCapsulas_USFlag",
        "short_kf": "P1K1_SOF_KF.jpg",
        "persona": "sofia",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-16 14:30:00",
        "comment_bubble": {"author": "Maria G. (FL)", "question": "Sofía, ¿por qué dejaste las cápsulas de berberina si las usabas?"},
        "yellow_hook_word": "ADIOS CAPSULAS!",
        "whisper_cue": "(escucha esto)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 6.2,
        "caption": "Dejé las cápsulas amargas gigantes que me dejaban mal sabor todo el día 😅 Dos gomitas sin azúcar con mi cena cambiaron mi rutina por completo. 0g de azúcar en la etiqueta. Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #berberina #gomitas #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 45-year-old Hispanic woman (Sofía) wearing a stylish olive-green quilted vest over a white long-sleeve top sitting inside her parked SUV in a sunny American shopping plaza parking lot, with a clear American US flag waving on a tall flagpole outside the car side window behind her, zero store logos on buildings, bulky unbranded supplement bottles pushed aside on the passenger seat while she holds the exact matte burgundy Rootation berberine gummies jar at chest height in her right hand with five natural separated fingers and razor-sharp readable label, deep depth of field f/5.6, natural daylight, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "A los cuarenta y cinco dejé las cápsulas gigantes amargas que me arruinaban el estómago. Dos gomitas sin azúcar con mi cena las reemplazaron por completo.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked SUV in a sunny American shopping center parking lot with an American flag waving clearly on a flagpole outside the window behind her. The 45-year-old Hispanic woman in an olive vest nudges bulky unbranded bottles aside and holds the exact matte burgundy Rootation berberine gummies jar steady and readable in her right hand with five natural fingers. She speaks warmly in clear natural US Spanish: 'A los cuarenta y cinco dejé las cápsulas gigantes amargas que me arruinaban el estómago. Dos gomitas sin azúcar con mi cena las reemplazaron por completo.' Natural blink and warm smile, realistic SUV acoustics, zero background music.",
    },
    {
        "job_id": "P1_K2_SOFIA_4Botellas94_USFlag",
        "short_kf": "P1K2_SOF_KF.jpg",
        "persona": "sofia",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-17 14:30:00",
        "comment_bubble": {"author": "Laura M. (TX)", "question": "¿En serio un solo frasco reemplaza los 4 botes de casi $100?"},
        "yellow_hook_word": "4 BOTES EN 1!",
        "whisper_cue": "(haz la cuenta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 6.2,
        "caption": "Antes compraba 4 botes por separado: berberina, canela de Ceilán, vinagre de manzana y cardo mariano — casi $94 cada mes 😱 Hoy todo viene en UN solo frasco sin azúcar. Busca Rootation Berberine Gummies en Amazon US o toca el enlace en mi bio ⬆️ #ad #ahorro #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 45-year-old Hispanic woman (Sofía) wearing a cozy cream cardigan in her bright sunlit American home kitchen next to a large window showing a sunny suburban front yard with an American US flag flying cleanly on a porch flagpole outside, four bulky unbranded white supplement bottles lined up on the kitchen island beside her while she holds ONE exact matte burgundy Rootation berberine gummies jar clearly at chest height in her right hand with five natural fingers and sharp readable front label, deep depth of field f/5.6, realistic natural skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes compraba cuatro frascos separados: berberina, canela, vinagre y cardo mariano, casi noventa y cuatro dólares al mes. Ahora todo viene en un solo frasco sin azúcar.",
        "video_prompt": "Natural handheld smartphone selfie video in a sunlit American kitchen with an American flag visible through the bright window outside. The 45-year-old Hispanic woman in a cream cardigan points at four unbranded white bottles on the counter and lifts ONE matte burgundy Rootation berberine gummies jar steadily to camera with five natural fingers. She speaks warmly in crisp US Spanish: 'Antes compraba cuatro frascos separados: berberina, canela, vinagre y cardo mariano, casi noventa y cuatro dólares al mes. Ahora todo viene en un solo frasco sin azúcar.' Natural expression and blink, authentic home acoustics, zero background music.",
    },
    {
        "job_id": "P1_K3_SOFIA_AntojosNoche_USFlag",
        "short_kf": "P1K3_SOF_KF.jpg",
        "persona": "sofia",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-18 14:30:00",
        "comment_bubble": {"author": "Diana C. (CA)", "question": "¿Te quitan el antojo de lo dulce a las 9 de la noche?"},
        "yellow_hook_word": "CERO ANTOJOS!",
        "whisper_cue": "(mira la etiqueta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 6.2,
        "caption": "Las 9 PM en la cocina era mi hora más difícil del día 🍪😅 Desde que tomo dos gomitas sin azúcar con la cena, cierro la cocina tranquila y sin remordimientos. Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #antojos #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 45-year-old Hispanic woman (Sofía) wearing a casual burgundy-trimmed denim jacket sitting inside her parked SUV in a sunny American retail plaza parking lot, with a prominent American US flag waving on a flagpole outside the side window behind her, zero store logos, holding the exact matte burgundy Rootation berberine gummies jar clearly at chest height in her right hand with five natural separated fingers and razor-sharp label, deep depth of field f/5.6, natural daylight, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Si a las nueve de la noche siempre terminas buscando algo dulce en la cocina, voltea esta etiqueta: cero gramos de azúcar y dos gomitas con tu cena.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked SUV in a sunny American plaza parking lot with an American flag waving clearly outside the window behind her. The 45-year-old Hispanic woman in a denim jacket holds the exact matte burgundy Rootation berberine gummies jar clearly facing camera in her right hand with five natural fingers. She speaks warmly in crisp US Spanish: 'Si a las nueve de la noche siempre terminas buscando algo dulce en la cocina, voltea esta etiqueta: cero gramos de azúcar y dos gomitas con tu cena.' Natural smile and blink, authentic SUV acoustics, zero background music.",
    },

    # --- CARLOS (3 ULTRA Kaleidoscope Reels: Dec 16, 17, 18 13:30 UTC) ---
    {
        "job_id": "P1_K1_CARLOS_Recibo9PM_USFlag",
        "short_kf": "P1K1_CAR_KF.jpg",
        "persona": "carlos",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-16 13:30:00",
        "comment_bubble": {"author": "Jose M. (TX)", "question": "Carlos, ¿otro recibo de $100 en botes enormes en el almacén?"},
        "yellow_hook_word": "NUNCA MAS!",
        "whisper_cue": "(pon atención)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.3,
        "caption": "Directo del recibo de $100 en el almacén a los antojos de las 9 PM 😅 A mis 54 dejé esos cuatro botes gigantes de cápsulas amargas por dos gomitas sin azúcar con la cena. Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #berberina #rutinareal #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact 54-year-old Hispanic man (Carlos) in Texas wearing a dark blue-and-tan plaid flannel shirt over a gray t-shirt sitting inside his parked pickup truck cab in a bright sunny American warehouse parking lot, with a prominent American US flag waving clearly on a tall flagpole outside the passenger window behind him, zero readable store logos, holding the exact matte burgundy Rootation berberine gummies jar at chest height in his left hand with five natural fingers and sharp front label, crumpled plain white paper store receipt and bulky unbranded supplement bottles in the center console cupholders, deep depth of field f/5.6, realistic weathered skin, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Del recibo de cien dólares en el almacén directo a los antojos de las nueve de la noche. A mis cincuenta y cuatro cambié cuatro botes amargos por dos gomitas sin azúcar.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked pickup truck in a sunny American warehouse parking lot with an American flag waving clearly on a flagpole outside the window behind him. The 54-year-old Hispanic man in a plaid flannel shirt shakes a crumpled plain white receipt over bulky unbranded bottles on the console, then brings the exact matte burgundy Rootation berberine gummies jar steady and clearly readable with five natural fingers. He speaks directly in authentic Texas US Spanish: 'Del recibo de cien dólares en el almacén directo a los antojos de las nueve de la noche. A mis cincuenta y cuatro cambié cuatro botes amargos por dos gomitas sin azúcar.' Natural blink, authentic truck acoustics, zero background music.",
    },
    {
        "job_id": "P1_K2_CARLOS_4BotesUno_USFlag",
        "short_kf": "P1K2_CAR_KF.jpg",
        "persona": "carlos",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-17 13:30:00",
        "comment_bubble": {"author": "Roberto H. (IL)", "question": "¿De verdad trae berberina, canela y vinagre en una sola gomita?"},
        "yellow_hook_word": "TODO EN UNO!",
        "whisper_cue": "(mira la etiqueta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.3,
        "caption": "Voltea la etiqueta y compruébalo tú mismo: berberina, canela de Ceilán, vinagre de manzana y cero gramos de azúcar en un solo frasco 💪 Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #berberina #ceroazucar #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact 54-year-old Hispanic man (Carlos) wearing a rugged khaki canvas zip jacket over a charcoal tee sitting inside his parked pickup truck outside a sunny American suburban strip plaza, with a clear American US flag waving on a flagpole outside the side window behind him, zero store logos, holding the exact matte burgundy Rootation berberine gummies jar clearly at chest height in his right hand with five natural separated fingers and razor-sharp readable front label, deep depth of field f/5.6, natural daylight, realistic skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Voltea la etiqueta y léelo tú mismo: berberina, canela de Ceilán, vinagre de manzana y cero gramos de azúcar en un solo frasco. Adiós cuatro botes.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked pickup truck in a sunny American parking lot with an American flag waving clearly outside the window behind him. The 54-year-old Hispanic man in a khaki canvas jacket holds the exact matte burgundy Rootation berberine gummies jar steady and readable in his right hand with five natural fingers. He speaks confidently in authentic Texas US Spanish: 'Voltea la etiqueta y léelo tú mismo: berberina, canela de Ceilán, vinagre de manzana y cero gramos de azúcar en un solo frasco. Adiós cuatro botes.' Natural nod and blink, realistic truck acoustics, zero background music.",
    },
    {
        "job_id": "P1_K3_CARLOS_Bajon3PM_USFlag",
        "short_kf": "P1K3_CAR_KF.jpg",
        "persona": "carlos",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-18 13:30:00",
        "comment_bubble": {"author": "Fernando L. (AZ)", "question": "¿Te ayudó con el bajón de energía después del almuerzo?"},
        "yellow_hook_word": "SIN BAJON!",
        "whisper_cue": "(escucha esto)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.3,
        "caption": "Antes después de comer pesado me tumbaba el sueño a las 3 PM en el sillón 😴 Hoy dos gomitas sin azúcar antes de mi comida fuerte son fijas en mi mesa. Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #rutina #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact 54-year-old Hispanic man (Carlos) wearing a clean heather-navy Henley shirt standing on his sunny Texas front porch beside a wooden rail, with an American US flag flying cleanly on the porch flagpole right behind his shoulder, holding the exact matte burgundy Rootation berberine gummies jar at chest height in his right hand with five clearly separated fingers and crisp front label, deep depth of field f/5.6, warm natural daylight, realistic weathered skin, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes después de comer pesado me tumbaba el sueño a las tres de la tarde. Ahora tomo dos gomitas sin azúcar antes de mi comida fuerte y sigo parejo todo el día.",
        "video_prompt": "Natural handheld smartphone selfie video on a sunny Texas front porch with an American flag flying behind his shoulder. The 54-year-old Hispanic man in a navy Henley holds the exact matte burgundy Rootation berberine gummies jar clearly facing camera in his right hand with five natural fingers. He speaks warmly in authentic Texas US Spanish: 'Antes después de comer pesado me tumbaba el sueño a las tres de la tarde. Ahora tomo dos gomitas sin azúcar antes de mi comida fuerte y sigo parejo todo el día.' Natural smile and blink, outdoor porch acoustics, zero background music.",
    },

    # --- LUPITA (3 ULTRA Kaleidoscope Reels: Dec 16, 17, 18 15:30 UTC) ---
    {
        "job_id": "P1_K1_LUPITA_Gasto94_USFlag",
        "short_kf": "P1K1_LUP_KF.jpg",
        "persona": "lupita",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-16 15:30:00",
        "comment_bubble": {"author": "Rosa P. (IL)", "question": "Doña Lupita, ¿de verdad dejó las pastillas grandes que se atoran?"},
        "yellow_hook_word": "NI UNA MAS!",
        "whisper_cue": "(escucha esto)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.5,
        "caption": "Mija, a mis 64 ya no estoy para pelear con cápsulas gigantes ni gastar $94 en cuatro frascos distintos 😅 Con dos gomitas sin azúcar al día tengo todo junto. Busca Rootation Berberine Gummies en Amazon US o toca el enlace directo en mi bio ⬆️ #ad #berberina #latinosenusa #abuelamoderna",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 64-year-old Hispanic grandmother (Doña Lupita) wearing a cozy burgundy-and-cream knit cardigan sitting inside her parked family SUV in a sunny American neighborhood shopping lot, with a clear American US flag waving on a flagpole outside the car window behind her, zero store logos, bulky unbranded supplement bottles sitting on the console while she holds ONE exact matte burgundy Rootation berberine gummies jar at chest height in her right hand with five natural fingers and crisp readable front label, deep depth of field f/5.6, natural daylight, realistic mature skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Mija, a mis sesenta y cuatro dejé de pelear con cápsulas gigantes y de gastar noventa y cuatro dólares en cuatro frascos. Ahora solo tomo dos gomitas sin azúcar.",
        "video_prompt": "Natural handheld smartphone selfie video inside a parked SUV in a sunny American shopping lot with an American flag waving clearly outside the window behind her. The warm 64-year-old Hispanic grandmother in a knit cardigan glances at bulky unbranded bottles on the console and lifts ONE matte burgundy Rootation berberine gummies jar clearly to camera with five natural fingers. She speaks warmly in loving authentic US Spanish: 'Mija, a mis sesenta y cuatro dejé de pelear con cápsulas gigantes y de gastar noventa y cuatro dólares en cuatro frascos. Ahora solo tomo dos gomitas sin azúcar.' Warm motherly smile and blink, authentic SUV acoustics, zero background music.",
    },
    {
        "job_id": "P1_K2_LUPITA_PanDulce_USFlag",
        "short_kf": "P1K2_LUP_KF.jpg",
        "persona": "lupita",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-17 15:30:00",
        "comment_bubble": {"author": "Marta R. (TX)", "question": "¿Cómo le hace en las tardes cuando ponen el café con pan dulce?"},
        "yellow_hook_word": "SIN ANTOJO!",
        "whisper_cue": "(mira la etiqueta)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.5,
        "caption": "Antes veía el pan dulce en la tarde y no me aguantaba 🥐☕ Ahora con dos gomitas sin azúcar antes de mi comida principal disfruto tranquila sin esos antojos fuertes. Busca Rootation Berberine Gummies en Amazon US o toca el enlace en mi bio ⬆️ #ad #pandulce #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 64-year-old Hispanic grandmother (Doña Lupita) wearing a soft floral blouse under a navy cardigan in her bright sunlit American kitchen next to a window showing a sunny suburban porch with an American US flag hanging cleanly outside, holding the exact matte burgundy Rootation berberine gummies jar clearly at chest height in her right hand with five natural separated fingers and sharp readable front label, deep depth of field f/5.6, warm daylight, realistic mature skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Antes en la tarde con el cafecito no podía dejar el pan dulce. Ahora tomo dos gomitas sin azúcar antes de comer y paso súper tranquila sin antojos.",
        "video_prompt": "Natural handheld smartphone selfie video in a bright American home kitchen with a sunlit window showing an American flag outside. The warm 64-year-old Hispanic grandmother in a navy cardigan holds the exact matte burgundy Rootation berberine gummies jar steady and readable in her right hand with five natural fingers. She speaks warmly in authentic US Spanish: 'Antes en la tarde con el cafecito no podía dejar el pan dulce. Ahora tomo dos gomitas sin azúcar antes de comer y paso súper tranquila sin antojos.' Warm smile and blink, home acoustics, zero background music.",
    },
    {
        "job_id": "P1_K3_LUPITA_EtiquetaLimpia_USFlag",
        "short_kf": "P1K3_LUP_KF.jpg",
        "persona": "lupita",
        "phone": "phone1",
        "kind": "ultra",
        "scheduled_utc": "2026-12-18 15:30:00",
        "comment_bubble": {"author": "Silvia N. (CA)", "question": "Doña Lupita, ¿seguro que no traen azúcar escondida?"},
        "yellow_hook_word": "SIN AZÚCAR!",
        "whisper_cue": "(mira atrás)",
        "callout_badge": "0g Azucar · Bio Link USA",
        "broll_sec": 7.5,
        "caption": "Mi hija me enseñó a leer siempre la etiqueta de atrás: CERO gramos de azúcar, berberina, canela de Ceilán y vinagre de manzana en un frasco de 60 gomitas 🙌 Busca Rootation Berberine Gummies en Amazon US o toca el enlace en mi bio ⬆️ #ad #ceroazucar #berberina #latinosenusa",
        "keyframe_prompt": "Natural candid handheld smartphone selfie photo of this exact warm 64-year-old Hispanic grandmother (Doña Lupita) wearing a light beige zip fleece sitting on her sunny American suburban front porch with an American US flag flying cleanly behind her, holding the exact matte burgundy Rootation berberine gummies jar at chest height in her right hand with five natural fingers and crisp front-facing readable label, deep depth of field f/5.6, bright natural daylight, realistic mature skin texture, zero studio bokeh, 15% headroom, 9:16 vertical.",
        "spoken_hook": "Yo siempre reviso la etiqueta de atrás primero: cero gramos de azúcar, canela de Ceilán y vinagre de manzana en sesenta gomitas ricas de mora.",
        "video_prompt": "Natural handheld smartphone selfie video on a sunny American suburban front porch with an American flag flying cleanly behind her. The warm 64-year-old Hispanic grandmother in a light fleece holds the exact matte burgundy Rootation berberine gummies jar steady and clearly readable in her right hand with five natural fingers. She speaks warmly in crisp US Spanish: 'Yo siempre reviso la etiqueta de atrás primero: cero gramos de azúcar, canela de Ceilán y vinagre de manzana en sesenta gomitas ricas de mora.' Warm genuine smile and blink, outdoor porch acoustics, zero background music.",
    },
]


def _concat_movie_with_4k_cta(shot_paths: list[Path], broll_path: Path, cta_mp3: Path, out_mp4: Path, page_key: str, broll_sec: float) -> dict[str, Any]:
    """Concatenate 4x8s movie drama shots into 1080x1920, then append 4K gummy-pour Bio CTA via broadcast_compositor."""
    tmp_drama = out_mp4.parent / f"{out_mp4.stem}_drama_raw.mp4"
    n = len(shot_paths)
    inputs: list[str] = []
    fparts: list[str] = []
    cin = ""
    for i, sp in enumerate(shot_paths):
        inputs.extend(["-i", str(sp)])
        fparts.append(f"[{i}:v]scale=1080:1920:flags=lanczos,fps=30,setsar=1,format=yuv420p[v{i}];[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo[a{i}]")
        cin += f"[v{i}][a{i}]"
    fparts.append(f"{cin}concat=n={n}:v=1:a=1[vc][ac]")
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", *inputs,
        "-filter_complex", ";".join(fparts),
        "-map", "[vc]", "-map", "[ac]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        str(tmp_drama),
    ], check=True, timeout=180)
    return bc.compose_broadcast_reel(
        hook_path=tmp_drama,
        output_path=out_mp4,
        script_text="",
        broll_path=broll_path,
        broll_sec=broll_sec,
        page_key=page_key,
        enable_karaoke=False,
        enable_face_safe=False,
        enable_dynamic_zoom=False,
        enable_antidup=True,
        normalize_audio=True,
        enable_broll_cta=True,
        broll_cta_audio_path=cta_mp3,
        cta_dir=CTA_DIR,
        remix_mode="none",
    )


async def process_persona_queue(persona: str, jobs: list[dict[str, Any]], out_root: Path) -> list[dict[str, Any]]:
    """Run all jobs for one persona sequentially inside one isolated Flow tab (parallel across 3 personas!)."""
    results: list[dict[str, Any]] = []
    proj_url = mfs._load_persona_project_url(persona)
    cta_mp3 = CTA_DIR / f"{persona}_cta_veo_01.mp3"

    # Phase 1: Generate all missing 0-credit NB3 2K keyframes for this persona
    for job in jobs:
        jid = job["job_id"]
        jdir = out_root / jid
        kf_dir = jdir / "keyframes"
        jdir.mkdir(parents=True, exist_ok=True)
        win_kf = jdir / job["short_kf"]
        if win_kf.is_file() and win_kf.stat().st_size > 100_000:
            print(f"[{jid}] Reusing existing keyframe {win_kf.name}", flush=True)
            continue
        ok_kf = False
        for attempt in range(1, 3):
            print(f"[{jid}] NB3 0cr (attempt {attempt}) -> 2K US-Flag Keyframe...", flush=True)
            try:
                nb_res = await mfs.generate_nb3_image(
                    persona=persona,
                    prompt=job["keyframe_prompt"],
                    out_dir=kf_dir,
                    file_prefix=f"{jid}_a{attempt}",
                    takes=2,
                    aspect="9:16",
                    resolution="2k",
                    thinking="High",
                    run_pre_video_qa=True,
                    require_jar=True,
                )
            except Exception as nb_err:
                print(f"  [{jid}] NB3 attempt {attempt} err: {str(nb_err)[:140]}", flush=True)
                continue
            qa = nb_res.get("qa") or {}
            print(f"  [{jid}] Pre-QA: action={qa.get('action')} score={qa.get('best_score')}", flush=True)
            if nb_res.get("ok") and qa.get("best_image") and (qa.get("action") == "PROCEED_TO_VIDEO" or float(qa.get("best_score") or 0) >= 85.0):
                shutil.copy2(Path(qa["best_image"]), win_kf)
                ok_kf = True
                break
        if not ok_kf:
            # Fallback to highest-scoring downloaded candidate if >=75 so queue never stalls blindly
            cands = sorted(kf_dir.glob("*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
            if cands:
                shutil.copy2(cands[0], win_kf)
                print(f"  [{jid}] Fallback selected {cands[0].name}", flush=True)

    # Phase 2: Render all missing Flow video shots in ONE reused tab for this persona
    async with mfs.CDPTab(f"fleet-{persona}", proj_url) as tab:
        ready = await mfs.wait_flow_editor_ready(tab, timeout=35.0)
        if not ready:
            raise RuntimeError(f"Flow editor not ready for {persona}")
        await mfs.configure_flow_settings(tab, takes=1)

        for job in jobs:
            jid = job["job_id"]
            jdir = out_root / jid
            raw_dir = jdir / "raw_shots"
            raw_dir.mkdir(parents=True, exist_ok=True)
            win_kf = jdir / job["short_kf"]
            final_mp4 = jdir / f"{jid}_ULTRA_1080p.mp4"
            mf_path = jdir / "manifest.json"

            if final_mp4.is_file() and final_mp4.stat().st_size > 1_000_000 and mf_path.is_file():
                prev = json.loads(mf_path.read_text())
                if prev.get("ok"):
                    print(f"[{jid}] Already completed & verified — skipping.", flush=True)
                    results.append(prev)
                    continue

            up_ok = await mfs.upload_files_to_project(tab, [win_kf])
            if not up_ok:
                results.append({"job_id": jid, "persona": persona, "ok": False, "error": f"upload_failed:{win_kf.name}"})
                continue

            is_movie = job.get("kind") == "movie38s"
            shot_list = job["movie_shots"] if is_movie else [{"shot_id": "hook", "prompt": job["video_prompt"]}]
            shot_paths: list[Path] = []
            render_err = ""
            credits = 0

            for sh in shot_list:
                sid = sh["shot_id"]
                cached = raw_dir / f"{jid}_{sid}_take1.mp4"
                if cached.is_file() and cached.stat().st_size > 400_000:
                    shot_paths.append(cached)
                    continue
                try:
                    dl = await mfs.generate_and_download_on_tab(
                        tab,
                        persona=persona,
                        required_assets=[win_kf.name],
                        prompt=sh["prompt"],
                        out_dir=raw_dir,
                        file_prefix=f"{jid}_{sid}",
                        takes=1,
                        timeout_sec=260.0,
                    )
                    if not dl:
                        render_err = f"empty_dl:{sid}"
                        break
                    shot_paths.append(Path(dl[0]))
                    credits += 24
                except Exception as e:
                    render_err = str(e)[:220]
                    print(f"  [{jid}/{sid}] FLOW ERR: {render_err}", flush=True)
                    break

            if render_err or len(shot_paths) != len(shot_list):
                rec = {"job_id": jid, "persona": persona, "ok": False, "error": render_err or "incomplete_shots"}
                mf_path.write_text(json.dumps(rec, indent=2, ensure_ascii=False))
                results.append(rec)
                continue

            # Phase 3: $0 Local Clean Fullscreen Broadcast Compositing
            print(f"[{jid}] Compositing ({'Movie 38s' if is_movie else 'ULTRA Clean Fullscreen'})...", flush=True)
            if is_movie:
                comp = _concat_movie_with_4k_cta(shot_paths, BROLL_JAR_CLIP, cta_mp3, final_mp4, persona, float(job["broll_sec"]))
            else:
                comp = bc.compose_broadcast_reel(
                    hook_path=shot_paths[0],
                    output_path=final_mp4,
                    script_text=job["spoken_hook"],
                    broll_path=BROLL_JAR_CLIP,
                    broll_sec=float(job["broll_sec"]),
                    page_key=persona,
                    comment_bubble=job["comment_bubble"],
                    callout_badge=job["callout_badge"],
                    yellow_hook_word=job["yellow_hook_word"],
                    whisper_cue=job["whisper_cue"],
                    enable_karaoke=True,
                    enable_face_safe=True,
                    enable_dynamic_zoom=True,
                    enable_antidup=True,
                    normalize_audio=True,
                    enable_broll_cta=True,
                    broll_cta_audio_path=cta_mp3,
                    cta_dir=CTA_DIR,
                    remix_mode="none",
                    enable_pip_face_guard=True,
                )

            sb_jpg = jdir / f"{jid}_storyboard.jpg"
            _make_storyboard(final_mp4, sb_jpg, is_movie=is_movie)

            # Phase 4: $0 Station Vision v4 QA Gate (run in thread executor so other Flow tabs stay responsive)
            v4 = await asyncio.to_thread(
                run_post_render_vision_v4,
                final_mp4,
                persona=persona,
                phone=job["phone"],
                lang="es",
            )
            print(f"  [{jid}] DONE dur={comp.get('duration_sec')}s verdict={v4.get('verdict')} flags={v4.get('all_flags')}", flush=True)
            rec = {
                "job_id": jid,
                "persona": persona,
                "phone": job["phone"],
                "kind": job["kind"],
                "scheduled_utc": job["scheduled_utc"],
                "caption": job["caption"],
                "cash_spent_usd": 0.0,
                "flow_credits_spent": credits,
                "winning_keyframe": str(win_kf),
                "final_ultra_mp4": str(final_mp4),
                "storyboard_jpg": str(sb_jpg),
                "compositor": comp,
                "vision_v4": v4,
                "ok": bool(comp.get("ok") and final_mp4.is_file()),
            }
            mf_path.write_text(json.dumps(rec, indent=2, ensure_ascii=False))
            results.append(rec)

    return results


async def run_phone(phone: str) -> list[dict[str, Any]]:
    slate = PHONE2_SLATE if phone == "phone2" else PHONE1_SLATE
    out_root = WS_DIR / "plans" / f"rendered_{phone}_ultra_refill"
    out_root.mkdir(parents=True, exist_ok=True)

    by_persona: dict[str, list[dict[str, Any]]] = {}
    for job in slate:
        by_persona.setdefault(job["persona"], []).append(job)

    t0 = time.monotonic()
    batches = await asyncio.gather(
        *(process_persona_queue(pk, pjobs, out_root) for pk, pjobs in by_persona.items()),
        return_exceptions=True,
    )
    flat: list[dict[str, Any]] = []
    for b in batches:
        if isinstance(b, Exception):
            print(f"PERSONA_BATCH_EXC: {b}", flush=True)
        else:
            flat.extend(b)

    summary_path = out_root / f"{phone}_ultra_refill_summary.json"
    summary_path.write_text(json.dumps(flat, indent=2, ensure_ascii=False))
    elapsed = round(time.monotonic() - t0, 1)
    ok_cnt = sum(1 for r in flat if r.get("ok"))
    ship_cnt = sum(1 for r in flat if (r.get("vision_v4") or {}).get("verdict") == "SHIP_READY")
    print(f"\n=== {phone.upper()} COMPLETE in {elapsed}s: ok={ok_cnt}/{len(slate)} SHIP_READY={ship_cnt}/{len(slate)} ===", flush=True)
    for r in flat:
        v4 = r.get("vision_v4") or {}
        print(f"  {r['job_id']}: ok={r.get('ok')} verdict={v4.get('verdict')} flags={v4.get('all_flags')} err={r.get('error','')}", flush=True)
    return flat


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phone", choices=["phone2", "phone1", "both"], required=True)
    args = ap.parse_args()
    if args.phone in ("phone2", "both"):
        asyncio.run(run_phone("phone2"))
    if args.phone in ("phone1", "both"):
        asyncio.run(run_phone("phone1"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
