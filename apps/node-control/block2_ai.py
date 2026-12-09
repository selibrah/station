#!/usr/bin/env python3
"""
block2_ai.py — Block 2: On-Phone AI Brain (Pocket Station AI + Google Flow Studio)

Zero-dependency module loaded by Station Node Control (`server.py`):
  - Monitors Pocket Station AI Bridge (`127.0.0.1:19830`) + cookie freshness & stats
  - Runs live $0 AI generation tests + Sofia compliance linting (zero medical claims)
  - Reads real Google Flow credit ledger (`~/rootation/credit_ledger.json`)
  - Runs zero-cost Flow pre-flight prompt linting (`<=19` words, anti-AI-sheen, safe zone)
  - Opens Google Flow project in Android Chrome (or Brave) via Phone Station (`127.0.0.1:19827`)
  - Produces humanized Easy Peek narration for non-technical 3-second glances
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import node_platform

POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
COOKIES_PATH = Path(os.environ.get("POCKET_STATION_COOKIES_PATH", str(Path.home() / "jazolino-pocket/data/pocket-station-cookies.json")))
LEDGER_PATH = Path(os.environ.get("FLOW_CREDIT_LEDGER_PATH", str(node_platform.rootation_dir() / "credit_ledger.json")))
DEFAULT_FLOW_PROJECT_URL = "https://flow.google.com/project/442bb20a-a264-4b4b-8e01-15dc96885c1b"
CHROME_PKG = os.environ.get("FLOW_ANDROID_BROWSER", "com.android.chrome")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
BIO_LINK = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")
PAGE_KEY = os.environ.get("ROOTATION_PAGE_KEY", "sofia").strip().lower() or "sofia"
FLOW_REF_DIR = node_platform.flow_ref_dir()
FLOW_JAR_ASSET = os.environ.get("ROOTATION_FLOW_JAR_ASSET", "01_Rootation_Jar_Official.jpg")
PERSONA_FLOW_ASSETS = {
    "sofia": "02_Persona_Sofia_ES.jpg",
    "carlos": "03_Persona_Carlos_ES.jpg",
    "maya": "04_Persona_Maya_EN.jpg",
    "lupita": "05_Persona_Lupita_ES.jpg",
    "elena": "06_Persona_Elena_ES.jpg",
    "hector": "07_Persona_Hector_ES.jpg",
    "marisol": "08_Persona_Marisol_ES.jpg",
}
ENV_FLOW_ASSETS = {
    "sofia": "12_Env_Sofia_Kitchen.jpg",
    "carlos": "13_Env_Carlos_PatioNook.jpg",
    "lupita": "15_Env_Lupita_Dining.jpg",
    "elena": "16_Env_Elena_MiamiCafecito.jpg",
    "hector": "17_Env_Hector_VanCab.jpg",
    "marisol": "18_Env_Marisol_SalonStation.jpg",
}
_ALT_SET_CONFLICT_TOKENS: dict[str, tuple[str, ...]] = {
    "sofia": ("suv", "car ", "carro", "parking", "windshield", "vanity", "couch", "bedroom", "target", "costco"),
    "carlos": ("suv", "car ", "carro", "parking", "costco", "walmart", "store", "aisle", "gym", "truck"),
    "lupita": ("car ", "carro", "parking", "store", "supermarket", "porch", "street"),
    "elena": ("car ", "carro", "sedan", "parking", "garage", "breakroom", "clinic", "hospital", "hallway", "locker"),
    "hector": ("garage", "driveway", "backyard", "patio", "grill", "kitchen", "living room", "couch"),
    "marisol": ("car ", "carro", "carpool", "suv", "parking", "target", "aldi", "tj maxx", "store", "kitchen", "pantry"),
}


def should_attach_env_asset(page_key: str, visual_prompt: str, env_asset: str = "") -> bool:
    """Attach the account's locked environment plate when staged on disk and compatible with the visual prompt."""
    pk = (page_key or PAGE_KEY or "sofia").strip().lower()
    ea = (env_asset or ENV_FLOW_ASSETS.get(pk) or "").strip()
    if not ea:
        return False
    ef = FLOW_REF_DIR / ea
    if not (ef.is_file() and ef.stat().st_size > 10_000):
        return False
    low = f" {(visual_prompt or '').strip().lower()} "
    for tok in _ALT_SET_CONFLICT_TOKENS.get(pk, ()):
        if tok in low:
            return False
    return True
PERSONA_VISUAL_VOICES = {
    "sofia": (
        "the exact woman from the attached persona ingredient",
        "Immediate warm natural US Spanish female voice right on frame one, zero pause",
    ),
    "carlos": (
        "the exact 50-year-old Hispanic man from the attached persona ingredient",
        "Immediate crisp natural Mexican-American US Spanish male voice right on frame one, zero pause",
    ),
    "lupita": (
        "the exact fiery expressive 67-year-old Mexican-American grandmother from the attached persona ingredient",
        "Immediate lively hilarious unfiltered Mexican-American abuelita Spanish voice right on frame one, zero pause",
    ),
    "maya": (
        "the exact woman from the attached persona ingredient",
        "Immediate warm natural American English female voice right on frame one, zero pause",
    ),
    "elena": (
        "the exact warm 52-year-old Colombian-American woman with tortoiseshell glasses and dark curly low bun from the attached persona ingredient",
        "Immediate warm melodic Colombian-Miami US Spanish female voice right on frame one, zero pause",
    ),
    "hector": (
        "the exact grounded 44-year-old Salvadoran-American working man with short trimmed beard and navy cap from the attached persona ingredient",
        "Immediate friendly grounded Texas US Spanish male voice right on frame one, zero pause",
    ),
    "marisol": (
        "the exact lively 41-year-old Puerto Rican-American woman with voluminous chestnut-auburn curls from the attached persona ingredient",
        "Immediate upbeat witty Puerto Rican Orlando US Spanish female voice right on frame one, zero pause",
    ),
}
FLOW_PERSONA_ASSET = os.environ.get(
    "ROOTATION_FLOW_PERSONA_ASSET",
    PERSONA_FLOW_ASSETS.get(PAGE_KEY, "02_Persona_Sofia_ES.jpg"),
)

FORBIDDEN_MEDICAL_RE = re.compile(
    r"\b(cura(r|s|n)?|sana(r|s|n)?|medicamento|medicina|tratamiento\s+m[eé]dico|diagn[oó]stico|"
    r"diabetes|diabetis|diavetes|diavet\w*|prediabetes|diab[eé]tic[oa]s?|insulina|metformina|ozempic|enfermedad|"
    r"presi[oó]n\s+(?:arterial|alta)|hipertensi[oó]n|colesterol|colesteror|glucosa|glucemia|glicemia|"
    r"az[uú]car\s+en\s+la\s+sangre|h[ií]gado\s+graso|"
    r"remedio|adelgazar|bajar\s+de\s+peso|perder\s+peso|reseta|receta\s+m[eé]dica|"
    r"cure|cures|treat\s+diabetes|replaces\s+medicine)\b",
    re.I,
)
FORBIDDEN_DM_CTA_RE = re.compile(
    r"(comenta\s+[«\"']?(?:precio|link|rutina|info)|comment\s+[«\"']?(?:link|price|info)|"
    r"te\s+mando\s+el\s+(?:enlace|link)|dm\s+me(?:\s+for)?|m[aá]ndame\s+mensaje|manda\s+mensaje)",
    re.I,
)
AI_SHEEN_BANNED_RE = re.compile(
    r"\b(cinematic\s+8k|studio\s+ring\s+light|hyper[- ]realistic|glossy\s+commercial|sweep\s+4\s+bottles)\b",
    re.I,
)
BRAND_IN_HOOK_RE = re.compile(r"\b(rootation|berberine\s+gummies)\b", re.I)

PRESET_PROMPTS = {
    "sofia_dm": {
        "label": "Sofía US buyer DM (compliance test)",
        "prompt": (
            "You are Sofía Bienestar, a warm US Hispanic wellness creator (45+) answering a Messenger DM.\n"
            "Buyer: Maria Lopez (Texas) asks: 'Hola, esas gomitas sirven para bajar el azúcar y cuánto cuestan?'\n"
            "STRICT RULES:\n"
            "1. Reply in natural, friendly US Spanish (2-3 short sentences, <= 340 chars).\n"
            "2. NEVER make medical claims and NEVER write the words 'medicina', 'medicamento', 'cura', 'curan', 'sana', 'diabetes', or 'insulina'. Frame positively as a daily sugar-free berberine + Ceylon cinnamon wellness supplement (2 gummies with dinner).\n"
            "3. State it is sold ONLY on Amazon EE. UU. (~$32-$40 for 60 gummies, listed in English as Rootation Berberine Gummies; no phone sales).\n"
            f"4. Include plain raw URL (no Markdown): {BIO_LINK}\n"
            "5. Output ONLY the exact message text."
        ),
        "check_compliance": True,
    },
    "comment_reply": {
        "label": "Public comment reply (0 links rule)",
        "prompt": (
            "You are Sofía Bienestar replying to a public Facebook Reel comment from Rosa: 'Dónde las compro en California?'.\n"
            "STRICT RULES:\n"
            "1. Reply in warm US Spanish, 1 short sentence (<= 110 chars).\n"
            "2. NEVER include any URL/link (zero URLs in public comments!).\n"
            "3. Say they are on Amazon EE. UU. and invite her to check your bio link or inbox.\n"
            "4. Output ONLY the comment text."
        ),
        "check_compliance": False,
    },
    "hook_idea": {
        "label": "8s Reel hook idea (<= 19 words)",
        "prompt": (
            "Write ONE natural US Hispanic Spanish 8-second Reel opening spoken hook (STRICTLY 12 to 18 words max) "
            "about switching from swallowing big bitter pills to 2 sugar-free cinnamon-berberine gummies after dinner. "
            "Do NOT say any brand name, do NOT say 'comenta precio', and do NOT use medical words like diabetes/cura/medicina. "
            "Output ONLY the spoken Spanish sentence."
        ),
        "check_compliance": False,
    },
}

_AI_STATS: dict[str, Any] = {
    "tests_run": 0,
    "tests_passed": 0,
    "last_latency_ms": None,
    "last_provider": None,
    "last_test_ok": None,
    "last_test_ts": 0.0,
    "last_preview": "",
}

_FLOW_JOB: dict[str, Any] = {
    "running": False,
    "state": "idle",  # idle | running | done | error
    "stage": "",
    "started_at": 0.0,
    "finished_at": 0.0,
    "prompt": "",
    "file_path": "",
    "file_size_mb": 0.0,
    "rescued_paid_credit": False,
    "adaptive_grace_used": False,
    "error": "",
}
_FLOW_JOB_LOCK = threading.Lock() if "threading" in globals() else None
_LEDGER_LOCK = threading.Lock()


def _http_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 25.0) -> tuple[bool, int, float, Any]:
    t0 = time.monotonic()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            ms = round((time.monotonic() - t0) * 1000, 1)
            return True, resp.status, ms, json.loads(raw)
    except urllib.error.HTTPError as e:
        ms = round((time.monotonic() - t0) * 1000, 1)
        return False, e.code, ms, e.read().decode("utf-8", errors="replace")[:240]
    except Exception as e:
        ms = round((time.monotonic() - t0) * 1000, 1)
        return False, 0, ms, str(e)[:240]


def format_age(seconds: float) -> str:
    sec = max(0, int(seconds))
    if sec < 60:
        return f"{sec}s ago"
    mins = sec // 60
    if mins < 60:
        return f"{mins}m ago"
    hrs = mins // 60
    if hrs < 48:
        return f"{hrs}h {mins % 60:02d}m ago"
    return f"{hrs // 24}d ago"


def sanitize_plain_text(text: str) -> str:
    s = (text or "").strip().strip('"').strip("'")
    s = re.sub(r"<think>[\s\S]*?</think>", " ", s, flags=re.I)
    s = re.sub(r"<Elicitations\b[\s\S]*?</Elicitations>", " ", s, flags=re.I)
    s = re.sub(r"<\|[^|]+\|>", " ", s)
    s = re.sub(r"</?(?:Section|TextBox|Header|Subtitle|Option|Prompt|Assistant|System|User|div|span|p|br)\b[^>]*>", " ", s, flags=re.I)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", lambda m: m.group(2) if m.group(1).startswith("http") else f"{m.group(1)}: {m.group(2)}", s)
    s = re.sub(r"`{1,3}([^`]*)`{1,3}", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def lint_sofia_text(
    text: str,
    *,
    require_amazon: bool = True,
    forbid_urls: bool = False,
    required_url: str = "",
) -> tuple[bool, list[str]]:
    issues: list[str] = []
    clean = (text or "").strip()
    if len(clean) < 12:
        issues.append("Reply too short")
    if len(clean) > 420:
        issues.append(f"Too long ({len(clean)} chars > 420)")
    if (
        re.search(r"\[[^\]]+\]\(https?://", clean)
        or "**" in clean
        or "`" in clean
        or "<|" in clean
        or re.search(r"</?[a-zA-Z][^>]*>", clean)
        or re.search(r"\{\s*(?:g_name|dm_link|buyer|link|name)\s*\}|\[LINK\]|\[URL\]", clean, re.I)
    ):
        issues.append("Contains raw Markdown/XML/placeholder formatting")
    m = FORBIDDEN_MEDICAL_RE.search(clean)
    if m:
        issues.append(f"Blocked medical keyword: '{m.group(0)}'")
    if require_amazon and "amazon" not in clean.lower():
        issues.append("Missing Amazon EE. UU. reference")
    if forbid_urls and re.search(r"https?://|linktw\.in|linktwin\.co", clean, re.I):
        issues.append("URL detected (public comments must have 0 links)")
    req_u = (required_url or "").strip()
    if req_u and req_u.lower().split("://", 1)[-1] not in clean.lower():
        issues.append(f"Missing required link ({req_u})")
    return len(issues) == 0, issues


def lint_flow_prompt(spoken_line: str, visual_prompt: str, role: str = "hook", max_words: int = 19) -> dict[str, Any]:
    """Zero-credit pre-flight prompt check matching workers/flow_gen.py rules."""
    errors: list[str] = []
    warnings: list[str] = []
    words = re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ0-9'-]+", spoken_line or "")
    word_count = len(words)

    if word_count == 0:
        errors.append("Spoken line is empty")
    elif word_count > max_words:
        errors.append(f"Too many spoken words ({word_count} > {max_words} max for 8s pacing)")
    elif word_count < 8 and role == "hook":
        warnings.append(f"Very short spoken line ({word_count} words) — check pacing")

    if role == "hook" and BRAND_IN_HOOK_RE.search(spoken_line or ""):
        errors.append("Keep brand name out of 0-8s Flow hook (belongs in locked CTA)")

    try:
        import block6_factory as _b6
        b6_med_re = _b6.FORBIDDEN_MEDICAL_RE
        b6_dm_re = _b6.FORBIDDEN_DM_CTA_RE
    except Exception:
        b6_med_re = None
        b6_dm_re = None

    dm_cta = FORBIDDEN_DM_CTA_RE.search(spoken_line or "") or (b6_dm_re.search(spoken_line or "") if b6_dm_re else None)
    if dm_cta:
        errors.append(f"Avoid DM CTA phrases inside Flow spoken line: '{dm_cta.group(0)}'")

    med = FORBIDDEN_MEDICAL_RE.search(spoken_line or "") or (b6_med_re.search(spoken_line or "") if b6_med_re else None)
    if med:
        errors.append(f"Forbidden medical claim word: '{med.group(0)}'")

    vp = visual_prompt or ""
    sheen = AI_SHEEN_BANNED_RE.search(vp)
    if sheen:
        errors.append(f"Anti-AI-sheen violation: remove '{sheen.group(0)}'")
    if not any(k in vp.lower() for k in ("handheld", "smartphone", "iphone", "phone camera")):
        errors.append("Missing handheld smartphone optics cue (e.g. 'handheld smartphone video')")
    if not any(k in vp.lower() for k in ("chest", "eye-level", "upper")):
        errors.append("Missing safe-zone framing cue (specify 'chest-high' or 'eye-level')")

    est_sec = round(word_count / 2.35, 1) if word_count else 0.0
    return {
        "ok": len(errors) == 0,
        "word_count": word_count,
        "max_words": max_words,
        "est_spoken_sec": est_sec,
        "errors": errors,
        "warnings": warnings,
    }


def inspect_pocket_ai() -> dict[str, Any]:
    ok, code, ms, data = _http_json("GET", f"{POCKET_AI_URL}/health", timeout=3.0)
    info = data if (ok and isinstance(data, dict)) else {}

    cookie_file = Path(info.get("cookies_path") or COOKIES_PATH)
    c_exists = cookie_file.is_file()
    c_age_sec = max(0.0, time.time() - cookie_file.stat().st_mtime) if c_exists else None
    c_size = cookie_file.stat().st_size if c_exists else 0

    cookies_ready = bool(info.get("cookies_ready"))
    api_key_ready = bool(info.get("api_key_ready"))
    bridge_ready = bool(info.get("ready", True))
    bridge_degraded = bool(info.get("degraded", False))
    consec_fails = int(info.get("consecutive_failures") or 0)
    last_err = str(info.get("last_error") or "")
    stale = c_age_sec is not None and c_age_sec > (48 * 3600)

    if not ok:
        state, label = "fault", "Stopped"
    elif not cookies_ready and not api_key_ready:
        state, label = "fault", "Auth Missing"
    elif not bridge_ready:
        state, label = "fault", f"Failing ({consec_fails} errs)"
    elif bridge_degraded:
        state, label = "warn", f"Degraded ({consec_fails} errs)"
    elif stale:
        state, label = "warn", "Cookies Aging"
    else:
        state, label = "ok", "Ready ($0)"

    return {
        "reachable": ok,
        "ready": bool(ok and (cookies_ready or api_key_ready) and bridge_ready),
        "degraded": bridge_degraded,
        "consecutive_failures": consec_fails,
        "last_generate_ok_ts": int(info.get("last_generate_ok_ts") or 0),
        "last_latency_ms": int(info.get("last_latency_ms") or 0),
        "last_error": last_err,
        "http_status": code,
        "latency_ms": ms,
        "state": state,
        "label": label,
        "model": str(info.get("model") or "auto"),
        "cost_mode": "$0 Cookies Stream" if cookies_ready else ("API Key" if api_key_ready else "Unconfigured"),
        "cookies_ready": cookies_ready,
        "api_key_ready": api_key_ready,
        "cookie_exists": c_exists,
        "cookie_size_bytes": c_size,
        "cookie_age_sec": round(c_age_sec, 1) if c_age_sec is not None else None,
        "cookie_age_human": format_age(c_age_sec) if c_age_sec is not None else "missing",
        "uptime_sec": int(info.get("uptime_sec") or 0),
        "stats": dict(_AI_STATS),
    }


def inspect_flow_ledger() -> dict[str, Any]:
    if not LEDGER_PATH.is_file():
        return {
            "available": False,
            "state": "warn",
            "label": "Ledger Missing",
            "account": "selibrah13@gmail.com",
            "project_url": DEFAULT_FLOW_PROJECT_URL,
            "live_balance": 0,
            "starting_balance": 0,
            "authorized_budget": 0,
            "hard_floor_balance": 0,
            "spent_total": 0,
            "budget_remaining": 0,
            "clips_remaining_est": 0,
            "total_clips": 0,
            "recent_clips": [],
        }

    try:
        raw = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        return {"available": False, "state": "fault", "label": "Parse Error", "error": str(e)[:120], "recent_clips": []}

    entries = raw.get("entries") or []
    start_bal = int(raw.get("starting_balance") or 0)
    spent = int(raw.get("spent_total") or 0)
    budget = int(raw.get("authorized_budget") or 5000)
    floor = int(raw.get("hard_floor_balance") or max(0, start_bal - budget))
    stop_loss = int(raw.get("stop_loss_gate_credits") or 2500)
    last_entry = entries[-1] if entries else {}
    live_bal = int(last_entry.get("live_balance_after") or max(0, start_bal - spent))
    budget_rem = max(0, budget - spent)
    clips_est = budget_rem // 24

    if live_bal <= floor:
        state, label = "fault", "Floor Reached"
    elif budget_rem < 480:
        state, label = "warn", "Low Budget"
    else:
        state, label = "ok", "Funded & Safe"

    recent = []
    for e in reversed(entries[-10:]):
        recent.append({
            "ts": str(e.get("ts") or "")[:16].replace("T", " "),
            "clip_id": str(e.get("clip_id") or "clip"),
            "model": str(e.get("model") or "Omni 1.2 Flash"),
            "credits": int(e.get("credits") or 0),
            "balance_after": int(e.get("live_balance_after") or 0),
            "size_mb": round(int(e.get("bytes") or 0) / (1024 * 1024), 1),
            "status": str(e.get("status") or "ok"),
        })

    project_url = (
        os.environ.get("FLOW_PROJECT_URL", "").strip()
        or str(raw.get("flow_project_url") or DEFAULT_FLOW_PROJECT_URL)
    )
    return {
        "available": True,
        "state": state,
        "label": label,
        "account": os.environ.get("FLOW_ACCOUNT", "").strip() or str(raw.get("account") or "selibrah13@gmail.com"),
        "project_url": project_url,
        "starting_balance": start_bal,
        "live_balance": live_bal,
        "authorized_budget": budget,
        "hard_floor_balance": floor,
        "stop_loss_gate": stop_loss,
        "spent_total": spent,
        "budget_remaining": budget_rem,
        "budget_used_pct": round((spent / max(1, budget)) * 100, 1),
        "clips_remaining_est": clips_est,
        "total_clips": len(entries),
        "recent_clips": recent,
    }


def build_block2_humanized(pocket: dict[str, Any], flow: dict[str, Any]) -> dict[str, Any]:
    # Card 1: Text & Reply AI
    if not pocket["reachable"]:
        c_ai = {
            "chip": "Offline",
            "level": "fault",
            "headline": "The phone's free AI writer stopped responding.",
            "detail": "Tap Restart AI Engine to bring local Gemini back online at $0 cost.",
        }
    elif not pocket["cookies_ready"] and not pocket["api_key_ready"]:
        c_ai = {
            "chip": "Needs login",
            "level": "fault",
            "headline": "Gemini cookies are missing on the phone.",
            "detail": "Refresh your Google session in jazolino-pocket so local AI can write replies again.",
        }
    else:
        last_lat = pocket["stats"].get("last_latency_ms")
        lat_note = f" Last live test answered in {round(last_lat / 1000, 1)}s." if last_lat else ""
        c_ai = {
            "chip": "Free ($0)",
            "level": pocket["state"],
            "headline": f"Local Gemini writer is online ({pocket['model']}) — zero API fees.",
            "detail": f"Google cookies refreshed {pocket['cookie_age_human']}.{lat_note}",
        }

    # Card 2: Compliance & Safety Filter
    last_ok = pocket["stats"].get("last_test_ok")
    c_lint = {
        "chip": "Passed" if last_ok is True else ("Check needed" if last_ok is False else "Armed"),
        "level": "ok" if last_ok is not False else "warn",
        "headline": "Automatic reply filter blocks risky medical claims before sending.",
        "detail": "Strips broken Markdown, enforces Amazon EE. UU. clarity, and blocks Meta-flagged words.",
    }

    # Card 3: Google Flow Studio
    if not flow.get("available"):
        c_flow = {
            "chip": "No ledger",
            "level": "warn",
            "headline": "Google Flow credit ledger file was not found.",
            "detail": "Sync credit_ledger.json to track spend against your hard credit floor.",
        }
    elif flow["state"] == "fault":
        c_flow = {
            "chip": "Budget floor",
            "level": "fault",
            "headline": f"Google Flow reached its safety floor ({flow['live_balance']:,} credits).",
            "detail": "New video generation is locked fail-closed until you authorize more credits.",
        }
    else:
        c_flow = {
            "chip": f"{flow['live_balance']:,} cr",
            "level": flow["state"],
            "headline": f"Google Flow is funded — about {flow['clips_remaining_est']} more 8s clips inside budget.",
            "detail": f"Spent {flow['spent_total']:,} of {flow['authorized_budget']:,} cr authorized ({flow['total_clips']} clips created on {flow['account']}).",
        }

    # Card 4: Prompt Pre-Flight Guard
    c_guard = {
        "chip": "Zero waste",
        "level": "ok",
        "headline": "Flow prompt checker catches bad prompts before spending 24 credits.",
        "detail": "Verifies 19-word max pacing, handheld smartphone realism, and chest-high safe framing.",
    }

    levels = [c_ai["level"], c_lint["level"], c_flow["level"]]
    if "fault" in levels:
        level = "fault"
        badge = "AI engine needs attention"
        if not pocket["reachable"]:
            verdict = "Your phone's local AI writer is offline right now."
            explain = "Replies can't be drafted until Pocket Station AI (:19830) restarts. One tap fixes it."
            cta, cta_action = "Restart AI engine", "restart_pocket_ai"
        else:
            verdict = "One of your AI engines needs a quick check."
            explain = c_ai["headline"] if c_ai["level"] == "fault" else c_flow["headline"]
            cta, cta_action = "Test AI engine", "test_ai_preset"
    elif "warn" in levels:
        level = "warn"
        badge = "Minor AI notice"
        verdict = "Your phone AI engines are running with one small notice."
        explain = "Everything works, just check the highlighted card below."
        cta, cta_action = "Run live AI test", "test_ai_preset"
    else:
        level = "ok"
        badge = "AI engines ready"
        verdict = "Your phone's free AI writer and Google Flow studio are both ready."
        explain = f"Local Gemini runs at $0 with fresh cookies ({pocket['cookie_age_human']}), and Google Flow has {flow.get('clips_remaining_est', 0)} clips left in budget."
        cta, cta_action = "Test AI reply ($0)", "test_ai_preset"

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cta": cta,
        "cta_action": cta_action,
        "cards": {
            "ai": c_ai,
            "lint": c_lint,
            "flow": c_flow,
            "guard": c_guard,
        },
        "footer": f"Pocket AI :19830 ({pocket['label']}) · Flow balance {flow.get('live_balance', 0):,} cr · Updated {time.strftime('%H:%M:%S')}",
    }


def inspect_product_lock() -> dict[str, Any]:
    """Verify real Rootation jar & all persona reference images are staged on-phone for Ingredients-to-Video."""
    jar_p = FLOW_REF_DIR / FLOW_JAR_ASSET
    per_p = FLOW_REF_DIR / FLOW_PERSONA_ASSET
    jar_ok = jar_p.is_file() and jar_p.stat().st_size > 10_000
    per_ok = per_p.is_file() and per_p.stat().st_size > 10_000
    personas_staged = {
        k: (FLOW_REF_DIR / fn).is_file() and (FLOW_REF_DIR / fn).stat().st_size > 10_000
        for k, fn in PERSONA_FLOW_ASSETS.items()
    }
    return {
        "enforced": True,
        "mode": "FAIL_CLOSED_INGREDIENTS_ONLY",
        "page_key": PAGE_KEY,
        "ref_dir": str(FLOW_REF_DIR),
        "jar_asset": FLOW_JAR_ASSET,
        "jar_staged": jar_ok,
        "persona_asset": FLOW_PERSONA_ASSET,
        "persona_staged": per_ok,
        "personas_staged": personas_staged,
        "ready": jar_ok and per_ok,
    }


def _flow_home_url_for_node() -> str:
    """Return Google Flow home URL preserving any /u/<n>/ account slot configured on this node."""
    env_url = os.environ.get("FLOW_PROJECT_URL", "").strip()
    if not env_url:
        try:
            env_url = str(inspect_flow_ledger().get("project_url") or "").strip()
        except Exception:
            env_url = ""
    m = re.search(r"(https?://flow\.google\.com/u/\d+/)", env_url, re.I)
    if m:
        return m.group(1)
    return "https://flow.google.com/"


def validate_flow_assets_for_page(
    page_key: str,
    req_assets: list[str],
    *,
    pages_file: Path | None = None,
) -> tuple[bool, str]:
    """Fail-closed check ensuring a page's Flow request NEVER attaches another character's persona asset."""
    pk = (page_key or PAGE_KEY or "sofia").strip().lower()
    try:
        import pages_registry as _pr
        pages = _pr.load_pages(pages_file)
        other_personas = _pr._other_persona_assets_for(pk, pages)
    except Exception:
        other_personas = {
            fn.strip().lower(): k
            for k, fn in PERSONA_FLOW_ASSETS.items()
            if k != pk and fn
        }
    for asset in (req_assets or []):
        low = str(asset or "").strip().lower()
        if not low:
            continue
        owner = other_personas.get(low)
        if owner:
            return False, f"Cross-persona Flow asset blocked: '{asset}' belongs to '{owner}', not '{pk}'"
    return True, ""


def resolve_flow_project_for_page(
    page_key: str = "",
    *,
    pages_file: Path | None = None,
) -> dict[str, Any]:
    """Resolve the dedicated Google Flow workspace, assets, and isolation state for one account."""
    pk = (page_key or PAGE_KEY or "sofia").strip().lower()
    fallback_persona = PERSONA_FLOW_ASSETS.get(pk, FLOW_PERSONA_ASSET)
    fallback_env = ENV_FLOW_ASSETS.get(pk, "")
    default_assets = [FLOW_JAR_ASSET] + ([fallback_persona] if fallback_persona else []) + ([fallback_env] if fallback_env else [])
    try:
        import pages_registry as _pr
        iso = _pr.validate_flow_project_isolation(pages_file)
        proj = next((p for p in (iso.get("projects") or []) if p.get("page_key") == pk), None)
        collisions_for_pk = [
            c for c in (iso.get("collisions") or []) if pk in (c.get("pages") or [])
        ]
        leaks_for_pk = [
            lk for lk in (iso.get("asset_leaks") or []) if lk.get("page_key") == pk
        ]
    except Exception:
        proj = None
        collisions_for_pk = []
        leaks_for_pk = []

    if proj is None:
        missing = [fn for fn in default_assets if not ((FLOW_REF_DIR / fn).is_file() and (FLOW_REF_DIR / fn).stat().st_size > 10_000)]
        return {
            "ok": True,
            "page_key": pk,
            "page_name": pk,
            "flow_project_url": "",
            "flow_project_id": "",
            "flow_project_name": f"Rootation · {pk}",
            "persona_asset": fallback_persona,
            "flow_assets": default_assets,
            "flow_assets_synced": [],
            "missing_local_assets": missing,
            "is_dedicated": False,
            "collision_with": [],
            "asset_leaks": [],
            "error": "",
        }

    furl = str(proj.get("flow_project_url") or "").strip()
    fpid = str(proj.get("flow_project_id") or "").strip()
    persona = str(proj.get("persona_asset") or fallback_persona).strip()
    env_asset = str(proj.get("env_asset") or fallback_env).strip()
    assets = list(proj.get("flow_assets") or default_assets)
    if FLOW_JAR_ASSET not in assets:
        assets.insert(0, FLOW_JAR_ASSET)
    if persona and persona not in assets:
        assets.append(persona)
    if env_asset and env_asset not in assets:
        assets.append(env_asset)
    missing = [fn for fn in assets if not ((FLOW_REF_DIR / fn).is_file() and (FLOW_REF_DIR / fn).stat().st_size > 10_000)]
    coll_pages = [p for c in collisions_for_pk for p in (c.get("pages") or []) if p != pk]
    err = ""
    if coll_pages:
        err = f"FLOW ISOLATION BLOCKED: '{pk}' shares Flow project '{fpid}' with {', '.join(coll_pages)}"
    elif leaks_for_pk:
        err = f"FLOW ASSET ISOLATION BLOCKED: '{pk}' contains cross-persona assets ({leaks_for_pk})"

    return {
        "ok": not bool(err),
        "page_key": pk,
        "page_name": str(proj.get("page_name") or pk),
        "flow_project_url": furl,
        "flow_project_id": fpid,
        "flow_project_name": str(proj.get("flow_project_name") or f"Rootation · {proj.get('page_name') or pk}"),
        "persona_asset": persona,
        "env_asset": env_asset,
        "flow_assets": assets,
        "flow_assets_synced": list(proj.get("flow_assets_synced") or []),
        "flow_setting_anchor": str(proj.get("flow_setting_anchor") or ""),
        "flow_wardrobe_anchor": str(proj.get("flow_wardrobe_anchor") or ""),
        "missing_local_assets": missing,
        "is_dedicated": bool(furl and fpid and not coll_pages),
        "collision_with": coll_pages,
        "asset_leaks": leaks_for_pk,
        "error": err,
    }


def collect_flow_projects_overview(pages_file: Path | None = None) -> dict[str, Any]:
    """Return full per-account Google Flow workspace isolation status across all registered pages."""
    try:
        import pages_registry as _pr
        iso = _pr.validate_flow_project_isolation(pages_file)
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:180], "projects": []}

    rows: list[dict[str, Any]] = []
    for p in (iso.get("projects") or []):
        info = resolve_flow_project_for_page(str(p.get("page_key") or ""), pages_file=pages_file)
        synced = set(info.get("flow_assets_synced") or [])
        req = list(info.get("flow_assets") or [])
        rows.append({
            "page_key": info["page_key"],
            "page_name": info["page_name"],
            "enabled": bool(p.get("enabled")),
            "flow_project_url": info["flow_project_url"],
            "flow_project_id": info["flow_project_id"],
            "flow_project_name": info["flow_project_name"],
            "persona_asset": info["persona_asset"],
            "flow_assets": req,
            "flow_assets_synced": list(info.get("flow_assets_synced") or []),
            "missing_local_assets": info["missing_local_assets"],
            "all_assets_synced": bool(req) and all(a in synced for a in req),
            "is_dedicated": info["is_dedicated"],
            "isolated": info["ok"],
            "error": info["error"],
        })
    return {
        "ok": bool(iso.get("ok")),
        "all_enabled_provisioned": bool(iso.get("all_enabled_provisioned")),
        "flow_home_url": _flow_home_url_for_node(),
        "collisions": iso.get("collisions") or [],
        "asset_leaks": iso.get("asset_leaks") or [],
        "unprovisioned_pages": iso.get("unprovisioned_pages") or [],
        "projects": rows,
    }


def collect_block2_status() -> dict[str, Any]:
    pocket = inspect_pocket_ai()
    flow = inspect_flow_ledger()
    product_lock = inspect_product_lock()
    flow_projects = collect_flow_projects_overview()
    humanized = build_block2_humanized(pocket, flow)
    return {
        "ok": True,
        "block": 2,
        "timestamp": time.time(),
        "pocket_ai": pocket,
        "flow": flow,
        "product_lock": product_lock,
        "flow_projects": flow_projects,
        "flow_job": get_flow_job(),
        "presets": {k: {"label": v["label"]} for k, v in PRESET_PROMPTS.items()},
        "humanized": humanized,
    }


def run_live_ai_prompt(prompt: str = "", preset: str = "") -> dict[str, Any]:
    check_compliance = False
    forbid_urls = False
    required_url = ""
    used_label = "Custom prompt"
    if preset and preset in PRESET_PROMPTS:
        p = PRESET_PROMPTS[preset]
        prompt = p["prompt"]
        check_compliance = bool(p.get("check_compliance"))
        forbid_urls = (preset == "comment_reply")
        if preset == "sofia_dm":
            required_url = BIO_LINK
        used_label = p["label"]

    prompt = (prompt or "").strip()
    if not prompt:
        return {"ok": False, "error": "Prompt cannot be empty"}
    if len(prompt) > 2000:
        return {"ok": False, "error": "Prompt too long (max 2000 chars)"}

    ok, code, ms, data = _http_json(
        "POST",
        f"{POCKET_AI_URL}/generate",
        {"prompt": prompt, "max_tokens": 180},
        timeout=30.0,
    )
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        _AI_STATS["tests_run"] += 1
        _AI_STATS["last_test_ok"] = False
        _AI_STATS["last_test_ts"] = time.time()
        return {"ok": False, "error": f"Pocket AI error (HTTP {code}): {data}", "latency_ms": ms}

    clean_text = sanitize_plain_text(str(data.get("text") or ""))
    lat_ms = int(data.get("latency_ms") or ms)
    provider = str(data.get("provider") or "pocket-station")
    lint_ok, lint_issues = lint_sofia_text(
        clean_text,
        require_amazon=check_compliance,
        forbid_urls=forbid_urls,
        required_url=required_url,
    )

    _AI_STATS["tests_run"] += 1
    if lint_ok:
        _AI_STATS["tests_passed"] += 1
    _AI_STATS["last_latency_ms"] = lat_ms
    _AI_STATS["last_provider"] = provider
    _AI_STATS["last_test_ok"] = lint_ok
    _AI_STATS["last_test_ts"] = time.time()
    _AI_STATS["last_preview"] = clean_text[:180]

    return {
        "ok": True,
        "preset_label": used_label,
        "provider": provider,
        "latency_ms": lat_ms,
        "text": clean_text,
        "lint_ok": lint_ok,
        "lint_issues": lint_issues,
    }


def open_flow_on_phone(
    browser: str = "chrome",
    *,
    page_key: str = "",
    project_url: str = "",
) -> dict[str, Any]:
    url = (project_url or "").strip()
    pk = (page_key or "").strip().lower()
    if not url and pk:
        proj_info = resolve_flow_project_for_page(pk)
        if not proj_info.get("ok"):
            return {"ok": False, "browser": CHROME_PKG, "url": "", "latency_ms": 0, "error": proj_info.get("error", "Flow isolation error")}
        url = str(proj_info.get("flow_project_url") or "").strip()
    if not url:
        flow = inspect_flow_ledger()
        url = flow.get("project_url") or DEFAULT_FLOW_PROJECT_URL
    pkg = BRAVE_PKG if browser == "brave" else CHROME_PKG

    # Use native Android ACTION_VIEW deep-link intent via Phone Station open_app(package, url)
    ok, code, ms, data = _http_json(
        "POST",
        f"{PHONE_STATION_URL}/act",
        {"action": "open_app", "package": pkg, "url": url},
        timeout=10.0,
    )
    act_ok = bool(ok and isinstance(data, dict) and data.get("ok"))
    err = ""
    if not act_ok:
        err = data.get("error") if isinstance(data, dict) else str(data)
    return {
        "ok": act_ok,
        "browser": pkg,
        "page_key": pk,
        "url": url,
        "latency_ms": ms,
        "error": err,
        "raw": data,
    }


def get_flow_job() -> dict[str, Any]:
    with _FLOW_JOB_LOCK:
        return dict(_FLOW_JOB)


def _set_flow_job(**kwargs: Any) -> None:
    with _FLOW_JOB_LOCK:
        _FLOW_JOB.update(kwargs)


def _phone_act(payload: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
    ok, _, _, data = _http_json("POST", f"{PHONE_STATION_URL}/act", payload, timeout=timeout)
    return data if (ok and isinstance(data, dict)) else {"ok": False, "error": str(data)}


def _phone_snap(timeout: float = 10.0) -> dict[str, Any]:
    ok, _, _, data = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=timeout)
    return data if (ok and isinstance(data, dict)) else {"ok": False, "elements": []}


def _list_download_mp4s() -> dict[str, float]:
    dl_dir = node_platform.downloads_dir()
    if not dl_dir.is_dir():
        return {}
    out: dict[str, float] = {}
    try:
        for p in dl_dir.glob("*.mp4"):
            try:
                out[str(p)] = p.stat().st_mtime
            except Exception:
                pass
    except Exception:
        pass
    return out


_FLOW_RENDER_SIGNAL_TOKENS = (
    "%",
    "generating",
    "rendering",
    "creating",
    "in progress",
    "queued",
    "generando",
)


def _detect_flow_render_progress(els: list[dict[str, Any]]) -> tuple[bool, str]:
    """Detect active Google Flow rendering signals in UI snapshot elements."""
    for e in (els or []):
        if not isinstance(e, dict):
            continue
        rid = str(e.get("resource_id") or "").lower()
        if rid.startswith("com.android.systemui"):
            continue
        for field in ("label", "text", "desc", "content_desc"):
            raw = str(e.get(field) or "").strip()
            if not raw:
                continue
            low = raw.lower()
            for tok in _FLOW_RENDER_SIGNAL_TOKENS:
                if tok in low:
                    return True, raw[:80]
    return False, ""


def rescue_recent_flow_download(
    before_files: dict[str, float],
    *,
    min_bytes: int = 100_000,
    max_age_sec: float = 600.0,
) -> tuple[str, float]:
    """Rescue any newly-landed Flow MP4 (>min_bytes) in Downloads not present before generation."""
    after_files = _list_download_mp4s()
    if not after_files:
        return "", 0.0
    now = time.time()
    best_path = ""
    best_mtime = -1.0
    best_size = 0
    for p, mt in after_files.items():
        prev_mt = before_files.get(p)
        if prev_mt is not None and mt <= prev_mt:
            continue
        if max_age_sec > 0 and (now - mt) > max_age_sec:
            continue
        try:
            sz = Path(p).stat().st_size
        except Exception:
            continue
        if sz < min_bytes:
            continue
        if mt > best_mtime:
            best_path = p
            best_mtime = mt
            best_size = sz
    if not best_path:
        return "", 0.0
    return best_path, round(best_size / (1024 * 1024), 2)


def _upload_ingredient_from_phone(filename: str) -> bool:
    """Auto-upload a required Rootation reference image into Google Flow (50ms direct CDP on PC; Picker on Android)."""
    if node_platform.IS_PC:
        fpath = FLOW_REF_DIR / filename
        if not fpath.is_file():
            return False
        res = _phone_act({"action": "upload_file", "package": CHROME_PKG, "file_path": str(fpath)})
        if not res.get("ok"):
            return False
        deadline = time.time() + 24.0
        while time.time() < deadline:
            time.sleep(2.0)
            su = _phone_snap()
            if any(
                filename in (e.get("label") or "") and "Image" in (e.get("label") or "") and "Uploading" not in (e.get("label") or "")
                for e in (su.get("elements") or [])
            ):
                return True
        return False

    s = _phone_snap()
    els = s.get("elements") or []
    up_ref = next(("@" + str(e["ref"]) for e in els if e.get("label") == "Upload media"), None)
    if not up_ref:
        return False
    _phone_act({"action": "tap", "target": up_ref})
    time.sleep(2.0)

    sp = _phone_snap()
    more_ref = next(("@" + str(e["ref"]) for e in (sp.get("elements") or []) if e.get("label") == "More"), None)
    if more_ref:
        _phone_act({"action": "tap", "target": more_ref})
        time.sleep(1.0)
        sm = _phone_snap()
        br = next(("@" + str(e["ref"]) for e in (sm.get("elements") or []) if "Browse" in (e.get("label") or "")), None)
        if br:
            _phone_act({"action": "tap", "target": br})
            time.sleep(1.8)

    sb = _phone_snap()
    b_els = sb.get("elements") or []
    list_ref = next(
        ("@" + str(e["ref"]) for e in b_els if (e.get("label") or "").strip().lower() == "list view"),
        None,
    )
    if list_ref:
        _phone_act({"action": "tap", "target": list_ref})
        time.sleep(1.2)
        sb = _phone_snap()
        b_els = sb.get("elements") or []

    def _find_item_root(elements: list[dict[str, Any]]) -> dict[str, Any] | None:
        fname_low = filename.lower()
        stem = filename.rsplit(".", 1)[0].lower()
        exact_hit = next(
            (e for e in elements if e.get("resource_id") == "item_root" and fname_low in (e.get("label") or "").lower()),
            None,
        )
        if exact_hit:
            return exact_hit
        if not stem:
            return None
        return next(
            (e for e in elements if e.get("resource_id") == "item_root" and stem in (e.get("label") or "").lower()),
            None,
        )

    tile = _find_item_root(b_els)
    if not tile:
        search_ref = next(
            (
                "@" + str(e["ref"])
                for e in b_els
                if e.get("resource_id") == "option_menu_search"
                or (e.get("role") == "button" and "search" in (e.get("label") or "").lower())
            ),
            None,
        )
        if search_ref:
            _phone_act({"action": "tap", "target": search_ref})
            time.sleep(1.0)
            ss = _phone_snap()
            search_inp = next(
                (
                    "@" + str(e["ref"])
                    for e in (ss.get("elements") or [])
                    if e.get("role") == "input" and e.get("resource_id") != "url_bar"
                ),
                None,
            )
            if search_inp:
                _phone_act({"action": "type", "target": search_inp, "value": filename.rsplit(".", 1)[0], "submit": True})
                time.sleep(1.8)
                sb = _phone_snap()
                tile = _find_item_root(sb.get("elements") or [])
    if not tile:
        return False
    _phone_act({"action": "tap", "target": "@" + str(tile["ref"])})
    # Wait up to 24s for Google Flow to finish uploading & indexing the image
    deadline = time.time() + 24.0
    while time.time() < deadline:
        time.sleep(2.5)
        su = _phone_snap()
        u_els = su.get("elements") or []
        ready = any(
            filename in (e.get("label") or "") and "Image" in (e.get("label") or "") and "Uploading" not in (e.get("label") or "")
            for e in u_els
        )
        if ready:
            return True
    return False


def _ensure_flow_ingredients_attached(required_assets: list[str]) -> int:
    """
    Attach mandatory Rootation product jar + persona sheet as Google Flow Ingredients.
    FAIL-CLOSED: returns exact count of active 'Ingredient' chips in prompt bar so
    Text-to-Video can NEVER hallucinate a fake supplement bottle.
    """
    s = _phone_snap()
    els = s.get("elements") or []
    # Clear any stale prompt / stale ingredients first so every clip starts clean
    clr = next(("@" + str(e["ref"]) for e in els if e.get("label") == "Clear prompt"), None)
    if clr:
        _phone_act({"action": "tap", "target": clr})
        time.sleep(0.8)
        s = _phone_snap()
        els = s.get("elements") or []

    for fname in required_assets:
        # Open Ingredients drawer if not already open
        has_drawer = any(e.get("label") == "Upload media" for e in els)
        if not has_drawer:
            ing_btn = next(("@" + str(e["ref"]) for e in els if e.get("label") == "Add ingredients"), None)
            if not ing_btn:
                # Self-heal when Google Flow opens in 'Frames' (Start/End) mode instead of 'Ingredients' mode
                st_btn = next(
                    (
                        "@" + str(e["ref"])
                        for e in els
                        if e.get("label") == "Settings trigger"
                        or (e.get("role") == "button" and str(e.get("label") or "").strip().lower() in ("settings", "ajustes"))
                    ),
                    None,
                )
                if st_btn:
                    _phone_act({"action": "tap", "target": st_btn})
                    time.sleep(0.9)
                    s_mode = _phone_snap()
                    mode_els = s_mode.get("elements") or []
                    for mlbl in ("Video", "Ingredients"):
                        mref = next(("@" + str(e["ref"]) for e in mode_els if e.get("label") == mlbl), None)
                        if mref:
                            _phone_act({"action": "tap", "target": mref})
                            time.sleep(0.45)
                    st_close = next(
                        (
                            "@" + str(e["ref"])
                            for e in mode_els
                            if e.get("label") == "Settings trigger"
                            or (e.get("role") == "button" and str(e.get("label") or "").strip().lower() in ("settings", "ajustes"))
                        ),
                        st_btn,
                    )
                    _phone_act({"action": "tap", "target": st_close})
                    time.sleep(0.8)
                    s = _phone_snap()
                    els = s.get("elements") or []
                    ing_btn = next(("@" + str(e["ref"]) for e in els if e.get("label") == "Add ingredients"), None)
            if not ing_btn:
                raise RuntimeError("PRODUCT LOCK: 'Add ingredients' button not found in Flow — 0 credits spent")
            _phone_act({"action": "tap", "target": ing_btn})
            time.sleep(1.5)
            s = _phone_snap()
            els = s.get("elements") or []

        def _find_asset(cur_els: list[dict[str, Any]]) -> str | None:
            return next(
                (
                    "@" + str(e["ref"])
                    for e in cur_els
                    if fname in (e.get("label") or "")
                    and "Image" in (e.get("label") or "")
                    and "Uploading" not in (e.get("label") or "")
                ),
                None,
            )

        asset_ref = _find_asset(els)
        if not asset_ref:
            _set_flow_job(stage=f"Uploading locked Rootation reference '{fname}' to Flow...")
            if not _upload_ingredient_from_phone(fname):
                raise RuntimeError(f"PRODUCT LOCK: Required asset '{fname}' missing in Flow and auto-upload failed — 0 credits spent")
            s = _phone_snap()
            els = s.get("elements") or []
            asset_ref = _find_asset(els)
            if not asset_ref:
                raise RuntimeError(f"PRODUCT LOCK: Asset '{fname}' did not appear after upload — 0 credits spent")

        _phone_act({"action": "tap", "target": asset_ref})
        time.sleep(1.5)
        s = _phone_snap()
        els = s.get("elements") or []

    # Close drawer if still open
    cls = next(("@" + str(e["ref"]) for e in els if e.get("label") == "Close"), None)
    if cls:
        _phone_act({"action": "tap", "target": cls})
        time.sleep(0.9)
        s = _phone_snap()
        els = s.get("elements") or []

    # Verify active 'Ingredient' chips inside prompt bar
    return sum(1 for e in els if e.get("label") == "Ingredient")


def build_product_locked_prompt(
    visual_prompt: str,
    spoken_line: str,
    page_key: str = "",
    *,
    include_jar: bool = True,
    include_env: bool = False,
) -> str:
    """Ensure every Flow prompt explicitly grounds the target persona (and Rootation jar / environment when attached)."""
    pk = (page_key or PAGE_KEY or "sofia").strip().lower()
    subject_desc, voice_desc = PERSONA_VISUAL_VOICES.get(pk, PERSONA_VISUAL_VOICES["sofia"])
    vis = visual_prompt.strip()
    low = vis.lower()
    env_clause = " set inside the exact attached environment reference background" if include_env else ""
    if include_jar:
        if "attached" not in low or "rootation" not in low:
            vis = (
                f"Using {subject_desc}{env_clause} holding the exact matte burgundy "
                "Rootation Berberine Gummies jar from the attached jar ingredient upright at chest-high upper-frame "
                "level so the white 'rootation' and 'berberine gummies' label stays sharp and readable: "
                + vis
            )
    else:
        if "attached persona ingredient" not in low:
            vis = (
                f"Using {subject_desc}{env_clause} in authentic candid handheld 9:16 smartphone footage "
                "(real-life creator sitcom moment, zero product pitch, natural everyday lighting): "
                + vis
            )
    return f'{vis} {voice_desc}: "{spoken_line.strip()}"'


def _record_flow_credit_debit(credits: int = 24, *, page_key: str = "", source: str = "manual") -> None:
    """Record a Flow credit debit atomically to credit_ledger.json so daily budgets track manual & Autopilot runs."""
    with _LEDGER_LOCK:
        raw: dict[str, Any] = {}
        try:
            if LEDGER_PATH.is_file():
                loaded = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    raw = loaded
        except Exception:
            raw = {}
        entries = raw.get("entries")
        if not isinstance(entries, list):
            entries = []
        start_bal = int(raw.get("starting_balance") or 0)
        prev_spent = int(raw.get("spent_total") or 0)
        last_entry = entries[-1] if entries else {}
        prev_bal = int(last_entry.get("live_balance_after") or max(0, start_bal - prev_spent))
        new_spent = prev_spent + int(credits)
        new_bal = max(0, prev_bal - int(credits)) if prev_bal > 0 else 0
        entries.append({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "clip_id": f"flow_{int(time.time())}",
            "model": "Omni 1.2 Flash",
            "credits": int(credits),
            "live_balance_after": new_bal,
            "page_key": (page_key or PAGE_KEY or "sofia").strip().lower(),
            "source": (source or "manual").strip() or "manual",
            "bytes": 0,
            "status": "ok",
        })
        raw["spent_total"] = new_spent
        raw["entries"] = entries
        LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = LEDGER_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        tmp.replace(LEDGER_PATH)


def _ensure_flow_editor_ready(
    snap_fn: Any = None,
    act_fn: Any = None,
    ledger_path: Path | str | None = None,
    *,
    expected_project_url: str = "",
    allow_generic_recovery: bool = True,
) -> tuple[str | None, dict[str, Any]]:
    """Verify Flow editor is ready (`Settings trigger`/`Settings`/`Ajustes`); wait for hydration & enforce strict project URL lock."""
    snap = snap_fn or _phone_snap
    act = act_fn or _phone_act
    lp = Path(ledger_path) if ledger_path is not None else LEDGER_PATH
    expected_pid = ""
    if expected_project_url:
        m_exp = re.search(r"/project/([A-Za-z0-9_-]{6,80})", expected_project_url, re.I)
        expected_pid = m_exp.group(1).strip().lower() if m_exp else ""

    def _find_settings_ref(elements: list[dict[str, Any]]) -> str | None:
        exact = next(("@" + str(e["ref"]) for e in elements if e.get("label") == "Settings trigger"), None)
        if exact:
            return exact
        for e in elements:
            lbl = str(e.get("label") or "").strip().lower()
            if e.get("role") == "button" and lbl in ("settings", "ajustes", "settings trigger"):
                return "@" + str(e["ref"])
        return None

    def _dismiss_banner(elements: list[dict[str, Any]]) -> bool:
        for e in elements:
            if e.get("role") != "button":
                continue
            lbl = str(e.get("label") or "").strip().lower()
            if lbl in ("got it", "continue", "dismiss", "accept", "accept all", "entendido", "continuar", "aceptar"):
                act({"action": "tap", "target": "@" + str(e["ref"])})
                return True
        return False

    def _extract_url_low(elements: list[dict[str, Any]]) -> str:
        return next(
            (
                str(e.get("label") or e.get("text") or e.get("value") or "").strip().lower()
                for e in elements
                if e.get("resource_id") == "url_bar"
            ),
            "",
        )

    def _needs_recovery(elements: list[dict[str, Any]], url_low: str) -> bool:
        labels_low = " ".join(str(e.get("label") or "").lower() for e in elements)
        return (
            "project not found" in labels_low
            or "back to projects" in labels_low
            or "open project" in labels_low
            or "flow.google.com/404" in url_low
            or ("flow.google.com" in url_low and "/project/" not in url_low)
        )

    def _url_matches_expected(url_str: str) -> bool:
        if not expected_pid:
            return True
        m_live = re.search(r"/project/([A-Za-z0-9_-]{6,80})", url_str or "", re.I)
        if not m_live:
            return False
        return m_live.group(1).strip().lower() == expected_pid

    s = snap()
    els = s.get("elements") or []
    if _dismiss_banner(els):
        time.sleep(1.0)
        s = snap()
        els = s.get("elements") or []
    st_ref = _find_settings_ref(els)
    url_low = _extract_url_low(els)
    if st_ref and _url_matches_expected(url_low):
        return st_ref, s

    # Dedicated project URL mismatch -> actively re-open the exact target project (NEVER fall back to another account's project!)
    if expected_pid and expected_project_url and url_low and not _url_matches_expected(url_low):
        act({"action": "open_app", "package": CHROME_PKG, "url": expected_project_url})
        for _ in range(3):
            time.sleep(3.0)
            s = snap()
            els = s.get("elements") or []
            if _dismiss_banner(els):
                time.sleep(1.0)
                s = snap()
                els = s.get("elements") or []
            st_ref = _find_settings_ref(els)
            url_low = _extract_url_low(els)
            if st_ref and _url_matches_expected(url_low):
                return st_ref, s
        return None, s

    needs_recovery = _needs_recovery(els, url_low)
    if not needs_recovery:
        # Chrome may still be hydrating flow.google.com/project/...; wait up to 2 x 3.0s
        for _ in range(2):
            time.sleep(3.0)
            s = snap()
            els = s.get("elements") or []
            if _dismiss_banner(els):
                time.sleep(1.0)
                s = snap()
                els = s.get("elements") or []
            st_ref = _find_settings_ref(els)
            url_low = _extract_url_low(els)
            if st_ref and _url_matches_expected(url_low):
                return st_ref, s
            needs_recovery = _needs_recovery(els, url_low)
            if needs_recovery:
                break
        if not needs_recovery:
            return None, s

    # STRICT ISOLATION: When a dedicated project URL is locked, NEVER click a generic 'Open project' from home!
    if expected_pid or not allow_generic_recovery:
        return None, s

    act({"action": "open_app", "package": CHROME_PKG, "url": _flow_home_url_for_node()})
    time.sleep(4.5)
    s = snap()
    els = s.get("elements") or []
    if _dismiss_banner(els):
        time.sleep(1.0)
        s = snap()
        els = s.get("elements") or []
    st_ref = _find_settings_ref(els)
    if not st_ref:
        open_ref = next(("@" + str(e["ref"]) for e in els if e.get("label") == "Open project"), None)
        if not open_ref:
            open_ref = next(
                ("@" + str(e["ref"]) for e in els if "open project" in str(e.get("label") or "").lower()),
                None,
            )
        if not open_ref:
            return None, s
        act({"action": "tap", "target": open_ref})
        time.sleep(4.5)
        s = snap()
        els = s.get("elements") or []
        if _dismiss_banner(els):
            time.sleep(1.0)
            s = snap()
            els = s.get("elements") or []
        st_ref = _find_settings_ref(els)

    if not st_ref:
        return None, s

    live_url = next(
        (
            str(e.get("label") or e.get("text") or e.get("value") or "").strip()
            for e in els
            if e.get("resource_id") == "url_bar"
        ),
        "",
    )
    if "flow.google.com" in live_url.lower() and "/project/" in live_url.lower():
        if not live_url.lower().startswith(("http://", "https://")):
            live_url = "https://" + live_url.lstrip("/")
        if lp.is_file():
            with _LEDGER_LOCK:
                try:
                    raw = json.loads(lp.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        raw["flow_project_url"] = live_url
                        tmp = lp.with_suffix(".tmp")
                        tmp.write_text(json.dumps(raw, indent=2), encoding="utf-8")
                        tmp.replace(lp)
                except Exception:
                    pass

    return st_ref, s


def _find_flow_more_button(d_els: list[dict[str, Any]]) -> str | None:
    """
    Locate the Flow video lightbox top-toolbar overflow ('More') button across any
    Android screen width (720p Redmi 13C, 1080p Galaxy S20 FE, 1440p, etc.).
    1. Structural match: unlabeled button positioned directly between 'Show asset info'
       and 'Show/hide history' on the same top toolbar row.
    2. Proportional fallback: unlabeled top-row button within 55%-82% screen width.
    """
    info_e = next((e for e in d_els if e.get("label") == "Show asset info" and e.get("bounds")), None)
    hist_e = next((e for e in d_els if e.get("label") == "Show/hide history" and e.get("bounds")), None)
    if info_e and hist_e:
        ix2 = info_e["bounds"][2]
        hx1 = hist_e["bounds"][0]
        iy1 = info_e["bounds"][1]
        for e in d_els:
            b = e.get("bounds")
            if (
                e.get("role") == "button"
                and not (e.get("label") or "")
                and b
                and b[0] >= ix2 - 12
                and b[2] <= hx1 + 12
                and abs(b[1] - iy1) <= 36
            ):
                return "@" + str(e["ref"])

    screen_w = max((int((e.get("bounds") or [0, 0, 0, 0])[2]) for e in d_els if e.get("bounds")), default=1080)
    screen_h = max((int((e.get("bounds") or [0, 0, 0, 0])[3]) for e in d_els if e.get("bounds")), default=2400)
    min_x = int(screen_w * 0.55)
    max_x = int(screen_w * 0.82)
    max_y = max(240, int(screen_h * 0.22))
    return next(
        (
            "@" + str(e["ref"])
            for e in d_els
            if e.get("role") == "button"
            and not (e.get("label") or "")
            and e.get("bounds")
            and min_x <= e["bounds"][0] <= max_x
            and e["bounds"][1] < max_y
        ),
        None,
    )


def provision_flow_project_for_page(
    page_key: str,
    *,
    force_new: bool = False,
    upload_assets: bool = True,
    browser: str = "chrome",
    on_event: Any = None,
    pages_file: Path | None = None,
    snap_fn: Any = None,
    act_fn: Any = None,
    _lock_already_held: bool = False,
) -> dict[str, Any]:
    """Create (or verify) a 100% isolated Google Flow project for a single account and pre-upload all its locked assets (0 credits)."""
    import pages_registry as _pr

    pk = (page_key or "").strip().lower()
    if not pk:
        return {"ok": False, "error": "page_key is required"}

    pages = _pr.load_pages(pages_file)
    pg = next((p for p in pages if str(p.get("page_key") or "").strip().lower() == pk), None)
    if pg is None:
        return {"ok": False, "error": f"Unknown page_key '{pk}'"}

    info = resolve_flow_project_for_page(pk, pages_file=pages_file)
    assets_to_sync = list(info["flow_assets"])
    ok_assets, err_assets = validate_flow_assets_for_page(pk, assets_to_sync, pages_file=pages_file)
    if not ok_assets:
        return {"ok": False, "error": err_assets}
    if upload_assets and info["missing_local_assets"]:
        return {
            "ok": False,
            "error": f"Missing local Flow reference assets in {FLOW_REF_DIR}: {', '.join(info['missing_local_assets'])}",
            "missing_local_assets": info["missing_local_assets"],
        }

    snap = snap_fn or _phone_snap
    act = act_fn or _phone_act
    pkg = BRAVE_PKG if browser == "brave" else CHROME_PKG
    flow_home = _flow_home_url_for_node()
    project_name = str(pg.get("flow_project_name") or f"Rootation · {pg.get('page_name') or pk}").strip()

    taken_pids = {
        _pr.extract_flow_project_id(str(p.get("flow_project_url") or ""))
        for p in pages
        if str(p.get("page_key") or "").strip().lower() != pk
    }
    taken_pids.discard("")
    existing_url = str(pg.get("flow_project_url") or "").strip()
    existing_pid = _pr.extract_flow_project_id(existing_url)
    if force_new and existing_pid:
        taken_pids.add(existing_pid)

    def _log(lvl: str, msg: str) -> None:
        if callable(on_event):
            try:
                on_event(lvl, msg)
            except Exception:
                pass

    def _extract_live_url(elements: list[dict[str, Any]]) -> str:
        raw_u = next(
            (
                str(e.get("label") or e.get("text") or e.get("value") or "").strip()
                for e in elements
                if e.get("resource_id") == "url_bar"
            ),
            "",
        )
        if raw_u and "flow.google.com" in raw_u.lower() and not raw_u.lower().startswith(("http://", "https://")):
            return "https://" + raw_u.lstrip("/")
        return raw_u

    def _find_new_project_btn(elements: list[dict[str, Any]]) -> str | None:
        for e in elements:
            lbl = str(e.get("label") or "").strip().lower()
            if any(k in lbl for k in ("new project", "nuevo proyecto", "create project", "crear proyecto")):
                return "@" + str(e["ref"])
        return None

    def _try_rename_project(cur_els: list[dict[str, Any]], desired_name: str) -> bool:
        for e in cur_els:
            lbl = str(e.get("label") or "").strip()
            low = lbl.lower()
            if e.get("role") in ("button", "input", "text") and any(
                k in low for k in ("untitled project", "proyecto sin título", "proyecto sin titulo", "edit project title", "rename project", "project title")
            ):
                act({"action": "tap", "target": "@" + str(e["ref"])})
                time.sleep(0.9)
                sr = snap()
                r_els = sr.get("elements") or []
                inp = next(
                    (
                        "@" + str(x["ref"])
                        for x in r_els
                        if x.get("role") == "input"
                        and x.get("resource_id") != "url_bar"
                        and (x.get("bounds") or [0, 9999])[1] < 450
                    ),
                    None,
                )
                if inp:
                    act({"action": "type", "target": inp, "value": desired_name, "submit": True})
                    time.sleep(0.9)
                    return True
                break
        return False

    screen_lock = None
    acquired = False
    if node_platform.IS_ANDROID and snap_fn is None and act_fn is None and not _lock_already_held:
        try:
            import block3_closer as _b3
            screen_lock = _b3._BRAVE_LOCK
        except Exception:
            screen_lock = None
    if screen_lock is not None:
        acquired = screen_lock.acquire(timeout=90.0)
        if not acquired:
            return {"ok": False, "error": "Screen busy with Brave sweep (90s timeout)"}

    try:
        live_url = existing_url if (existing_url and existing_pid and not force_new) else ""
        created_new = False

        if live_url:
            _log("ok", f"Opening existing dedicated Flow project for '{pk}' to verify & sync assets...")
            act({"action": "open_app", "package": pkg, "url": live_url})
            time.sleep(4.0)
            st_ref, s = _ensure_flow_editor_ready(
                snap_fn=snap,
                act_fn=act,
                expected_project_url=live_url,
                allow_generic_recovery=False,
            )
            if not st_ref:
                return {"ok": False, "error": f"Could not verify dedicated Flow project '{live_url}' for '{pk}'"}
        else:
            _log("ok", f"Creating brand-new dedicated Google Flow project for '{pk}' ({project_name})...")
            act({"action": "open_app", "package": pkg, "url": flow_home})
            time.sleep(4.5)
            s = snap()
            els = s.get("elements") or []

            # Dismiss welcome/cookie banners if shown
            for e in els:
                if e.get("role") == "button" and str(e.get("label") or "").strip().lower() in ("got it", "continue", "dismiss", "accept", "accept all", "entendido", "continuar"):
                    act({"action": "tap", "target": "@" + str(e["ref"])})
                    time.sleep(1.2)
                    s = snap()
                    els = s.get("elements") or []
                    break

            new_btn = _find_new_project_btn(els)
            if not new_btn:
                # Try waiting one hydration tick
                time.sleep(3.0)
                s = snap()
                els = s.get("elements") or []
                new_btn = _find_new_project_btn(els)
            if not new_btn:
                return {"ok": False, "error": f"'+ New project' button not found on {flow_home} — check Flow login in {pkg}"}

            act({"action": "tap", "target": new_btn})
            deadline = time.time() + 18.0
            new_url = ""
            new_pid = ""
            while time.time() < deadline:
                time.sleep(2.0)
                s = snap()
                els = s.get("elements") or []
                cand_url = _extract_live_url(els)
                cand_pid = _pr.extract_flow_project_id(cand_url)
                if cand_pid and cand_pid not in taken_pids:
                    new_url = cand_url
                    new_pid = cand_pid
                    break
            if not new_url or not new_pid:
                return {"ok": False, "error": f"New Flow project URL did not appear after tapping {new_btn} (taken={len(taken_pids)})"}

            # Preserve /u/<n>/ slot if url_bar stripped it or vice versa
            if "/u/" in flow_home and "/u/" not in new_url:
                slot = re.search(r"/u/\d+/", flow_home)
                if slot:
                    new_url = re.sub(r"(https?://flow\.google\.com)/project/", rf"\1{slot.group(0)}project/", new_url, flags=re.I)

            live_url = new_url
            created_new = True

            st_ref, s = _ensure_flow_editor_ready(
                snap_fn=snap,
                act_fn=act,
                expected_project_url=live_url,
                allow_generic_recovery=False,
            )
            if not st_ref:
                return {"ok": False, "error": f"New Flow project '{live_url}' created but editor did not become ready"}

            renamed = _try_rename_project(s.get("elements") or [], project_name)
            _log("ok", f"Created Flow project for '{pk}': {live_url} (renamed={renamed})")

        # Ensure Ingredients mode and pre-upload ALL dedicated assets for this account
        synced_assets: list[str] = list(pg.get("flow_assets_synced") or []) if not created_new else []
        if upload_assets:
            s_cur = snap()
            c_els = s_cur.get("elements") or []
            # Open Ingredients drawer (or switch from Frames -> Ingredients)
            if not any(e.get("label") == "Upload media" for e in c_els):
                ing_btn = next(("@" + str(e["ref"]) for e in c_els if e.get("label") == "Add ingredients"), None)
                if not ing_btn:
                    st_b = next(
                        (
                            "@" + str(e["ref"])
                            for e in c_els
                            if e.get("label") == "Settings trigger"
                            or (e.get("role") == "button" and str(e.get("label") or "").strip().lower() in ("settings", "ajustes"))
                        ),
                        None,
                    )
                    if st_b:
                        act({"action": "tap", "target": st_b})
                        time.sleep(0.9)
                        sm = snap()
                        m_els = sm.get("elements") or []
                        for mlbl in ("Video", "Ingredients", "9:16", "720p", "8s", "x1"):
                            mref = next(("@" + str(e["ref"]) for e in m_els if e.get("label") == mlbl), None)
                            if mref:
                                act({"action": "tap", "target": mref})
                                time.sleep(0.35)
                        act({"action": "tap", "target": st_b})
                        time.sleep(0.9)
                        s_cur = snap()
                        c_els = s_cur.get("elements") or []
                        ing_btn = next(("@" + str(e["ref"]) for e in c_els if e.get("label") == "Add ingredients"), None)
                if ing_btn:
                    act({"action": "tap", "target": ing_btn})
                    time.sleep(1.5)
                    s_cur = snap()
                    c_els = s_cur.get("elements") or []

            for fname in assets_to_sync:
                already_there = any(
                    fname in (e.get("label") or "")
                    and "Image" in (e.get("label") or "")
                    and "Uploading" not in (e.get("label") or "")
                    for e in c_els
                )
                if not already_there:
                    _log("ok", f"Uploading '{fname}' into dedicated Flow project for '{pk}'...")
                    if not _upload_ingredient_from_phone(fname):
                        return {
                            "ok": False,
                            "created_new": created_new,
                            "flow_project_url": live_url,
                            "synced_assets": synced_assets,
                            "error": f"Failed uploading asset '{fname}' into '{pk}' Flow project",
                        }
                    s_cur = snap()
                    c_els = s_cur.get("elements") or []
                if fname not in synced_assets:
                    synced_assets.append(fname)

            # Close drawer cleanly
            cls = next(("@" + str(e["ref"]) for e in c_els if e.get("label") == "Close"), None)
            if cls:
                act({"action": "tap", "target": cls})
                time.sleep(0.7)

        upd = _pr.update_page(
            pk,
            {
                "flow_project_url": live_url,
                "flow_project_name": project_name,
                "flow_assets": assets_to_sync,
                "flow_assets_synced": synced_assets,
            },
            pages_file=pages_file,
        )
        if not upd.get("ok"):
            return {"ok": False, "error": f"Created project '{live_url}' but failed saving registry: {upd.get('error')}"}

        _log("ok", f"Flow project locked for '{pk}': {live_url} (assets={synced_assets})")
        return {
            "ok": True,
            "page_key": pk,
            "page_name": str(pg.get("page_name") or pk),
            "created_new": created_new,
            "flow_project_url": live_url,
            "flow_project_id": _pr.extract_flow_project_id(live_url),
            "flow_project_name": project_name,
            "flow_assets": assets_to_sync,
            "flow_assets_synced": synced_assets,
        }
    finally:
        if node_platform.IS_ANDROID and snap_fn is None and act_fn is None and not _lock_already_held:
            try:
                act({"action": "open_app", "package": BRAVE_PKG})
            except Exception:
                pass
        if acquired and screen_lock is not None:
            screen_lock.release()


def _flow_generate_worker(
    full_prompt: str,
    on_event: Any = None,
    required_assets: list[str] | None = None,
    page_key: str = "",
    source: str = "manual",
) -> None:
    def log(lvl: str, msg: str) -> None:
        if callable(on_event):
            try:
                on_event(lvl, msg)
            except Exception:
                pass

    # On Android single-screen, acquire _BRAVE_LOCK so Brave never fights Chrome.
    # On PC, Desktop Brave (:9222) and Desktop Chrome (:9223) run in PARALLEL with zero lock contention!
    screen_lock = None
    if node_platform.IS_ANDROID:
        try:
            import block3_closer as _b3
            screen_lock = _b3._BRAVE_LOCK
        except Exception:
            screen_lock = None

    acquired = False
    if screen_lock is not None:
        _set_flow_job(stage="Waiting for active Brave DM/Comment sweep to finish cleanly...")
        acquired = screen_lock.acquire(timeout=90.0)
        if not acquired:
            _set_flow_job(running=False, state="error", stage="Deferred", finished_at=time.time(), error="Screen busy with Brave sweep (90s timeout) — 0 credits spent")
            log("warn", "Flow deferred cleanly: Brave sweep held screen lock >90s (0 credits spent)")
            return

    pk = (page_key or PAGE_KEY or "sofia").strip().lower()
    req_assets = required_assets if required_assets is not None else [FLOW_JAR_ASSET, PERSONA_FLOW_ASSETS.get(pk, FLOW_PERSONA_ASSET)]
    try:
        # FAIL-CLOSED ISOLATION GATE: verify no cross-persona assets and no Flow project URL collision!
        ok_assets, err_assets = validate_flow_assets_for_page(pk, req_assets)
        if not ok_assets:
            raise RuntimeError(f"{err_assets} — 0 credits spent")
        proj_info = resolve_flow_project_for_page(pk)
        if not proj_info.get("ok"):
            raise RuntimeError(f"{proj_info.get('error')} — 0 credits spent")
        target_project_url = str(proj_info.get("flow_project_url") or "").strip()

        # On live Android, auto-provision a dedicated clean Flow project if this account doesn't have one yet!
        if not target_project_url and node_platform.IS_ANDROID:
            _set_flow_job(stage=f"Provisioning dedicated Google Flow project for '{pk}' (first-time isolation)...")
            prov = provision_flow_project_for_page(pk, upload_assets=True, on_event=on_event, _lock_already_held=True)
            if not prov.get("ok"):
                raise RuntimeError(f"Auto-provision dedicated Flow project for '{pk}' failed: {prov.get('error')} — 0 credits spent")
            target_project_url = str(prov.get("flow_project_url") or "").strip()

        before_files = _list_download_mp4s()
        _set_flow_job(
            stage=f"Opening dedicated Google Flow project for '{pk}'...",
            flow_project_url=target_project_url,
        )
        res = open_flow_on_phone(browser="chrome", page_key=pk, project_url=target_project_url)
        if not res.get("ok"):
            raise RuntimeError(f"Could not open Flow in Chrome: {res.get('error')}")
        time.sleep(4.0)

        st_ref, s = _ensure_flow_editor_ready(
            expected_project_url=target_project_url,
            allow_generic_recovery=not bool(target_project_url),
        )
        els = s.get("elements") or []
        if not st_ref:
            raise RuntimeError("Flow editor not ready (Settings trigger not found — check Chrome login)")

        # MANDATORY FAIL-CLOSED PRODUCT LOCK: attach real burgundy Rootation jar + locked Persona
        _set_flow_job(stage=f"Locking Ingredients: {', '.join(req_assets)}...")
        attached_cnt = _ensure_flow_ingredients_attached(req_assets)
        if attached_cnt < len(req_assets):
            raise RuntimeError(
                f"PRODUCT LOCK BLOCKED: Only {attached_cnt}/{len(req_assets)} required Ingredients attached — refusing Text-to-Video (0 credits spent)"
            )

        _set_flow_job(stage="Setting Video · Ingredients · 9:16 · 720p · x1 (24 credits)...")
        s_pre = _phone_snap()
        st_ref = next(
            ("@" + str(e["ref"]) for e in (s_pre.get("elements") or []) if e.get("label") == "Settings trigger" or (e.get("role") == "button" and str(e.get("label") or "").strip().lower() in ("settings", "ajustes"))),
            st_ref,
        )
        _phone_act({"action": "tap", "target": st_ref})
        time.sleep(0.9)
        s_set = _phone_snap()
        set_els = s_set.get("elements") or []
        for lbl in ("Video", "Ingredients", "9:16", "720p", "8s", "x1"):
            ref = next(("@" + str(e["ref"]) for e in set_els if e.get("label") == lbl), None)
            if ref:
                _phone_act({"action": "tap", "target": ref})
                time.sleep(0.35)
        st_close = next(
            ("@" + str(e["ref"]) for e in set_els if e.get("label") == "Settings trigger" or (e.get("role") == "button" and str(e.get("label") or "").strip().lower() in ("settings", "ajustes"))),
            st_ref,
        )
        _phone_act({"action": "tap", "target": st_close})
        time.sleep(0.8)

        s2 = _phone_snap()
        els2 = s2.get("elements") or []
        # Re-verify Ingredients still attached right before typing prompt!
        if sum(1 for e in els2 if e.get("label") == "Ingredient") < len(req_assets):
            raise RuntimeError("PRODUCT LOCK BLOCKED: Ingredients cleared after Settings toggle — 0 credits spent")

        before_thumbs = {e.get("label") for e in els2 if (e.get("label") or "").startswith("Generated video thumbnail")}
        screen_h = max((int((e.get("bounds") or [0, 0, 0, 0])[3]) for e in els2 if e.get("bounds")), default=1600)
        prompt_min_y = max(600, int(screen_h * 0.50))
        prompt_ref = None
        gen_ref = None
        for e in els2:
            if e.get("label") == "Start generation":
                gen_ref = "@" + str(e["ref"])
            b = e.get("bounds") or [0, 0, 0, 0]
            if e.get("role") == "input" and e.get("resource_id") != "url_bar" and b[1] >= prompt_min_y:
                prompt_ref = "@" + str(e["ref"])
        if not prompt_ref or not gen_ref:
            raise RuntimeError("Could not locate Flow prompt input or Start generation button")

        _set_flow_job(stage="Typing Ingredients-locked prompt & starting generation (24 cr)...")
        t_res = _phone_act({"action": "type", "target": prompt_ref, "value": full_prompt, "submit": False})
        if not t_res.get("ok"):
            raise RuntimeError(f"Failed typing prompt: {t_res.get('error')}")
        time.sleep(0.8)
        s3 = _phone_snap()
        gen_ref2 = next(("@" + str(e["ref"]) for e in (s3.get("elements") or []) if e.get("label") == "Start generation"), gen_ref)
        g_res = _phone_act({"action": "tap", "target": gen_ref2})
        if not g_res.get("ok"):
            raise RuntimeError(f"Failed tapping Start generation: {g_res.get('error')}")
        _record_flow_credit_debit(24, page_key=page_key, source=source)
        log("ok", f"Flow Ingredients-locked job started in Chrome ({attached_cnt} refs: {', '.join(req_assets)} · 9:16 x1 · 24 cr)")

        # Poll up to 165.0s base (+ up to 60.0s adaptive grace = 225.0s max when Flow is actively rendering)
        thumb_ref = None
        poll_start = time.time()
        base_deadline = poll_start + 165.0
        max_deadline = poll_start + 225.0
        deadline = base_deadline
        adaptive_grace_used = False
        while time.time() < deadline:
            started_at = float(_FLOW_JOB.get("started_at") or poll_start)
            elapsed = int(time.time() - started_at)
            grace_tag = " · adaptive grace" if adaptive_grace_used else ""
            _set_flow_job(stage=f"Rendering Ingredients-locked 9:16 8s video in Google Flow ({elapsed}s{grace_tag})...")
            time.sleep(6.0)
            sc = _phone_snap()
            c_els = sc.get("elements") or []
            for e in c_els:
                lbl = e.get("label") or ""
                if lbl.startswith("Generated video thumbnail") and lbl not in before_thumbs:
                    thumb_ref = "@" + str(e["ref"])
                    break
            if thumb_ref:
                break
            now_t = time.time()
            if not adaptive_grace_used and (deadline - now_t) <= 30.0:
                active, sig = _detect_flow_render_progress(c_els)
                if active:
                    adaptive_grace_used = True
                    deadline = max_deadline
                    _set_flow_job(adaptive_grace_used=True)
                    log("info", f"Flow still actively rendering ('{sig}') — granting +60s adaptive grace (225s max)")

        if not thumb_ref:
            rescued_file, rescued_mb = rescue_recent_flow_download(before_files)
            if rescued_file:
                _set_flow_job(
                    running=False,
                    state="done",
                    stage=f"Rescued paid MP4 {Path(rescued_file).name} ({rescued_mb} MB · 24 cr saved)",
                    finished_at=time.time(),
                    file_path=rescued_file,
                    file_size_mb=rescued_mb,
                    rescued_paid_credit=True,
                    adaptive_grace_used=adaptive_grace_used,
                    error="",
                )
                log("ok", f"Flow render poll timed out, but rescued already-paid MP4: {Path(rescued_file).name} ({rescued_mb} MB · 24 cr saved)")
                return
            raise RuntimeError("Timed out waiting for Flow video render (check Chrome tab)")

        _set_flow_job(stage="Video ready — opening & downloading 720p MP4...")
        _phone_act({"action": "tap", "target": thumb_ref})
        time.sleep(2.2)
        sd = _phone_snap()
        d_els = sd.get("elements") or []
        more_ref = _find_flow_more_button(d_els)
        if more_ref:
            _phone_act({"action": "tap", "target": more_ref})
            time.sleep(1.2)
            sd = _phone_snap()
            d_els = sd.get("elements") or []
        dl_ref = next(("@" + str(e["ref"]) for e in d_els if e.get("label") == "Download media"), None)
        if dl_ref:
            _phone_act({"action": "tap", "target": dl_ref})
            time.sleep(1.2)
            sd2 = _phone_snap()
            orig_ref = next(("@" + str(e["ref"]) for e in (sd2.get("elements") or []) if e.get("label") == "720p Original size"), None)
            if orig_ref:
                _phone_act({"action": "tap", "target": orig_ref})

        # Wait up to 25s for MP4 to land in /sdcard/Download
        new_file = ""
        new_size_mb = 0.0
        dl_deadline = time.time() + 25.0
        while time.time() < dl_deadline:
            cand_file, cand_mb = rescue_recent_flow_download(before_files, min_bytes=100_000, max_age_sec=600.0)
            if cand_file:
                new_file = cand_file
                new_size_mb = cand_mb
                break
            time.sleep(2.0)

        _set_flow_job(
            running=False,
            state="done",
            stage=f"Downloaded {Path(new_file).name} ({new_size_mb} MB · Ingredients locked)" if new_file else "Generated in Flow (check /sdcard/Download)",
            finished_at=time.time(),
            file_path=new_file,
            file_size_mb=new_size_mb,
            rescued_paid_credit=False,
            adaptive_grace_used=adaptive_grace_used,
            error="",
        )
        log("ok", f"Flow Ingredients-locked video ready: {Path(new_file).name if new_file else 'rendered'} ({new_size_mb} MB)")
    except Exception as e:
        _set_flow_job(running=False, state="error", stage="Failed", finished_at=time.time(), error=str(e)[:220])
        log("fault", f"Flow generation failed: {str(e)[:160]}")
    finally:
        # On Android, hand single screen cleanly back to Brave so Blocks 3 & 4 resume immediately!
        if node_platform.IS_ANDROID:
            try:
                _phone_act({"action": "open_app", "package": BRAVE_PKG}, timeout=8.0)
            except Exception:
                pass
        if acquired and screen_lock is not None:
            screen_lock.release()


def start_flow_generate_job(
    spoken_line: str,
    visual_prompt: str,
    role: str = "hook",
    on_event: Any = None,
    page_key: str = "",
    source: str = "manual",
    include_jar: bool = True,
    include_env: bool = True,
) -> dict[str, Any]:
    lint = lint_flow_prompt(spoken_line=spoken_line, visual_prompt=visual_prompt, role=role)
    if not lint["ok"]:
        return {"ok": False, "error": "Pre-flight lint failed — 0 credits spent", "lint": lint}

    pk = (page_key or PAGE_KEY or "sofia").strip().lower()
    proj_info = resolve_flow_project_for_page(pk)
    if not proj_info.get("ok"):
        return {"ok": False, "error": f"{proj_info.get('error')} — 0 credits spent", "lint": lint}
    persona_asset = str(proj_info.get("persona_asset") or PERSONA_FLOW_ASSETS.get(pk, FLOW_PERSONA_ASSET)).strip()
    env_asset = str(proj_info.get("env_asset") or ENV_FLOW_ASSETS.get(pk, "")).strip()
    use_env = bool(include_env and should_attach_env_asset(pk, visual_prompt, env_asset))
    req_assets = [FLOW_JAR_ASSET, persona_asset] if include_jar else [persona_asset]
    if use_env and env_asset and env_asset not in req_assets:
        req_assets.append(env_asset)
    ok_assets, err_assets = validate_flow_assets_for_page(pk, req_assets)
    if not ok_assets:
        return {"ok": False, "error": f"{err_assets} — 0 credits spent", "lint": lint}

    with _FLOW_JOB_LOCK:
        if _FLOW_JOB["running"]:
            return {"ok": False, "error": "A Flow generation job is already running", "job": dict(_FLOW_JOB)}
        full_prompt = build_product_locked_prompt(
            visual_prompt,
            spoken_line,
            page_key=pk,
            include_jar=include_jar,
            include_env=use_env,
        )
        stage_tag = " + ".join(req_assets) + ("" if include_jar else " (Daily Life)")
        _FLOW_JOB.update({
            "running": True,
            "state": "running",
            "stage": f"Starting Ingredients-locked Google Flow job ({pk}: {stage_tag})...",
            "started_at": time.time(),
            "finished_at": 0.0,
            "prompt": full_prompt,
            "page_key": pk,
            "required_assets": req_assets,
            "file_path": "",
            "file_size_mb": 0.0,
            "rescued_paid_credit": False,
            "adaptive_grace_used": False,
            "error": "",
        })

    t = threading.Thread(target=_flow_generate_worker, args=(full_prompt, on_event, req_assets, pk, source), daemon=True, name="flow-gen-job")
    t.start()
    return {"ok": True, "lint": lint, "job": get_flow_job()}
