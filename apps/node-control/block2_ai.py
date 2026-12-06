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
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
COOKIES_PATH = Path(os.environ.get("POCKET_STATION_COOKIES_PATH", str(Path.home() / "jazolino-pocket/data/pocket-station-cookies.json")))
LEDGER_PATH = Path(os.environ.get("FLOW_CREDIT_LEDGER_PATH", str(Path.home() / "rootation/credit_ledger.json")))
CHROME_PKG = os.environ.get("FLOW_ANDROID_BROWSER", "com.android.chrome")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
BIO_LINK = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")

FORBIDDEN_MEDICAL_RE = re.compile(
    r"\b(cura(r|s|n)?|sana(r|s|n)?|medicamento|medicina|tratamiento\s+m[eé]dico|diagn[oó]stico|diabetes|insulina|cure|cures|treat\s+diabetes|replaces\s+medicine)\b",
    re.I,
)
FORBIDDEN_DM_CTA_RE = re.compile(r"\b(comment\s+link|comenta\s+precio|comenta\s+link|dm\s+me|manda\s+mensaje)\b", re.I)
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
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", lambda m: m.group(2) if m.group(1).startswith("http") else f"{m.group(1)}: {m.group(2)}", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def lint_sofia_text(text: str, *, require_amazon: bool = True, forbid_urls: bool = False) -> tuple[bool, list[str]]:
    issues: list[str] = []
    clean = (text or "").strip()
    if len(clean) < 12:
        issues.append("Reply too short")
    if len(clean) > 420:
        issues.append(f"Too long ({len(clean)} chars > 420)")
    if re.search(r"\[[^\]]+\]\(https?://", clean) or "**" in clean:
        issues.append("Contains raw Markdown formatting")
    m = FORBIDDEN_MEDICAL_RE.search(clean)
    if m:
        issues.append(f"Blocked medical keyword: '{m.group(0)}'")
    if require_amazon and "amazon" not in clean.lower():
        issues.append("Missing Amazon EE. UU. reference")
    if forbid_urls and re.search(r"https?://|linktw\.in|linktwin\.co", clean, re.I):
        issues.append("URL detected (public comments must have 0 links)")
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
    if role == "hook" and FORBIDDEN_DM_CTA_RE.search(spoken_line or ""):
        errors.append("Avoid DM CTA phrases inside the 0-8s hook")

    med = FORBIDDEN_MEDICAL_RE.search(spoken_line or "")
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
    stale = c_age_sec is not None and c_age_sec > (48 * 3600)

    if not ok:
        state, label = "fault", "Stopped"
    elif not cookies_ready and not api_key_ready:
        state, label = "fault", "Auth Missing"
    elif stale:
        state, label = "warn", "Cookies Aging"
    else:
        state, label = "ok", "Ready ($0)"

    return {
        "reachable": ok,
        "http_status": code,
        "latency_ms": ms,
        "state": state,
        "label": label,
        "model": str(info.get("model") or "gemini-2.5-flash"),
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
            "project_url": "https://flow.google.com/",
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
        or str(raw.get("flow_project_url") or "https://flow.google.com/")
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


def collect_block2_status() -> dict[str, Any]:
    pocket = inspect_pocket_ai()
    flow = inspect_flow_ledger()
    humanized = build_block2_humanized(pocket, flow)
    return {
        "ok": True,
        "block": 2,
        "timestamp": time.time(),
        "pocket_ai": pocket,
        "flow": flow,
        "presets": {k: {"label": v["label"]} for k, v in PRESET_PROMPTS.items()},
        "humanized": humanized,
    }


def run_live_ai_prompt(prompt: str = "", preset: str = "") -> dict[str, Any]:
    check_compliance = False
    forbid_urls = False
    used_label = "Custom prompt"
    if preset and preset in PRESET_PROMPTS:
        p = PRESET_PROMPTS[preset]
        prompt = p["prompt"]
        check_compliance = bool(p.get("check_compliance"))
        forbid_urls = (preset == "comment_reply")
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
    lint_ok, lint_issues = lint_sofia_text(clean_text, require_amazon=check_compliance, forbid_urls=forbid_urls)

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


def open_flow_on_phone(browser: str = "chrome") -> dict[str, Any]:
    flow = inspect_flow_ledger()
    url = flow.get("project_url") or "https://flow.google.com/"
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
        "url": url,
        "latency_ms": ms,
        "error": err,
        "raw": data,
    }
