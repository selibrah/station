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
import os
import re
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
DEFAULT_AUTOPILOT_CFG: dict[str, Any] = {
    "enabled": True,
    "max_reels_per_day": 1,
    "max_credits_per_day": 24,
    "auto_publish_mode": "schedule_prime",  # 'schedule_prime' | 'ready_only'
    "check_interval_sec": 3600,
    "broll_sec": 3.5,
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


def update_gene_status(gene_id: str, status: str, *, gene_overrides_file: Path | None = None) -> dict[str, Any]:
    st = (status or "").strip().upper()
    if st not in ("WINNING", "BLACKLISTED", "ACTIVE"):
        return {"ok": False, "error": "status must be WINNING, BLACKLISTED, or ACTIVE"}
    if not gene_id or "::" not in gene_id:
        return {"ok": False, "error": "Invalid gene_id"}
    p = gene_overrides_file or GENE_OVERRIDES_FILE
    cur = _read_json(p, {})
    if not isinstance(cur, dict):
        cur = {}
    cur[gene_id] = st
    _write_json(p, cur)
    return {"ok": True, "gene_id": gene_id, "status": st}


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
    pg = pages_registry.get_page(page_key or "sofia")
    return {
        "title": grab("TITLE") or f"Next {pg['page_name']} A/B Hook Test",
        "hypothesis": grab("HYPOTHESIS"),
        "isolated_variable": grab("VARIABLE"),
        "arm_a_hook": grab("ARM_A"),
        "arm_b_hook": grab("ARM_B"),
        "visual_prompt": grab("VISUAL") or _default_visual_for_page(pg["page_key"]),
    }


def generate_ai_growth_brief(*, page_key: str = "", brief_file: Path | None = None) -> dict[str, Any]:
    """Use $0 Pocket Station AI grounded in WINNING/BLACKLISTED genes + live funnel + Clientele DNA to design the next A/B test."""
    pg = pages_registry.get_page(page_key or "sofia")
    pk = str(pg.get("page_key") or "sofia").strip().lower()
    b8 = block8_insights.collect_block8_status()
    funnel = b8["funnel"]
    bneck = diagnose_bottleneck(funnel)
    strat = load_strategy_state()
    dna = buyer_memory.build_clientele_dna()

    wins_txt = ", ".join(f"{g['gene_key']}={g['gene_value']}" for g in strat["genes"]["winning"][:6])
    kills_txt = ", ".join(f"{g['gene_key']}={g['gene_value']}" for g in strat["genes"]["blacklisted"][:6])
    top_obj = (dna.get("top_objections") or [{}])[0].get("label", "Asking price / how to order on Amazon US") if dna.get("top_objections") else "Asking price / Amazon US"

    persona_visual_cue = (
        "50yo US Hispanic man with salt-and-pepper beard in navy henley"
        if pk == "carlos"
        else ("67yo Mexican-American grandmother" if pk == "lupita" else "48yo US Hispanic woman")
    )

    prompt = (
        f"You are Rootation's Chief Growth Strategist for {pg['page_name']} ({pg['audience']} — {pg['voice_style']}, selling sugar-free Berberine + Ceylon Cinnamon gummies on Amazon EE. UU., 150% Bio commission).\n"
        f"LIVE FUNNEL: {funnel['views']:,} views, {funnel.get('hold_3s_pct')}% 3s hold, {funnel.get('us_pct')}% US clicks, {funnel['atc']} ATC, {funnel['orders']} orders (${funnel['sales_usd']:.2f}).\n"
        f"TIGHTEST BOTTLENECK: {bneck['label']} — {bneck['action']}\n"
        f"TOP REAL CLIENTELE DNA OBJECTION: {top_obj}\n"
        f"PROVEN WINNING GENES TO KEEP: {wins_txt}\n"
        f"BLACKLISTED ANTI-PATTERNS (STRICTLY FORBIDDEN): {kills_txt}\n\n"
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
        "page_name": pg["page_name"],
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


def load_autopilot_config(cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_AUTOPILOT_CFG)
    raw = _read_json(cfg_file or AUTOPILOT_CFG_FILE, {})
    if isinstance(raw, dict):
        cfg.update(raw)
    cfg["enabled"] = bool(cfg.get("enabled", True))
    cfg["max_reels_per_day"] = max(1, min(3, int(cfg.get("max_reels_per_day", 1))))
    cfg["max_credits_per_day"] = max(FLOW_CLIP_COST, min(120, int(cfg.get("max_credits_per_day", 24))))
    mode = str(cfg.get("auto_publish_mode") or "schedule_prime")
    cfg["auto_publish_mode"] = mode if mode in ("schedule_prime", "ready_only") else "schedule_prime"
    cfg["check_interval_sec"] = max(1800, min(21600, int(cfg.get("check_interval_sec", 3600))))
    cfg["broll_sec"] = max(2.5, min(5.0, float(cfg.get("broll_sec", 3.5))))
    return cfg


def save_autopilot_config(updates: dict[str, Any], cfg_file: Path | None = None) -> dict[str, Any]:
    cfg = load_autopilot_config(cfg_file)
    if "enabled" in updates:
        cfg["enabled"] = bool(updates["enabled"])
    if "max_reels_per_day" in updates:
        cfg["max_reels_per_day"] = max(1, min(3, int(updates["max_reels_per_day"])))
    if "max_credits_per_day" in updates:
        cfg["max_credits_per_day"] = max(FLOW_CLIP_COST, min(120, int(updates["max_credits_per_day"])))
    if "auto_publish_mode" in updates and str(updates["auto_publish_mode"]) in ("schedule_prime", "ready_only"):
        cfg["auto_publish_mode"] = str(updates["auto_publish_mode"])
    if "check_interval_sec" in updates:
        cfg["check_interval_sec"] = max(1800, min(21600, int(updates["check_interval_sec"])))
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
    log_file: Path | None = None,
) -> None:
    p = log_file or AUTOPILOT_LOG_FILE
    items = _read_json(p, [])
    if not isinstance(items, list):
        items = []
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
    })
    _write_json(p, items[:50])


def get_autopilot_log(limit: int = 20, log_file: Path | None = None) -> list[dict[str, Any]]:
    items = _read_json(log_file or AUTOPILOT_LOG_FILE, [])
    return items[:limit] if isinstance(items, list) else []


def get_autopilot_today_usage(log_file: Path | None = None, now: float | None = None) -> dict[str, int]:
    t_now = time.time() if now is None else now
    items = _read_json(log_file or AUTOPILOT_LOG_FILE, [])
    if not isinstance(items, list):
        return {"reels_24h": 0, "credits_24h": 0}
    reels = 0
    credits = 0
    for it in items:
        if (t_now - float(it.get("ts") or 0)) <= 86400.0:
            if it.get("reel_built"):
                reels += 1
            credits += int(it.get("credits_used") or 0)
    return {"reels_24h": reels, "credits_24h": credits}


def can_run_autopilot_now(cfg: dict[str, Any], usage: dict[str, int], ledger: dict[str, Any]) -> tuple[bool, str]:
    """Fail-closed daily Reel cap, daily Credit cap, and Flow hard-floor guard."""
    if usage["reels_24h"] >= cfg["max_reels_per_day"]:
        return False, f"Daily Reel cap reached ({usage['reels_24h']}/{cfg['max_reels_per_day']} Reels today)"
    if (usage["credits_24h"] + FLOW_CLIP_COST) > cfg["max_credits_per_day"]:
        return False, f"Daily credit cap reached ({usage['credits_24h']}/{cfg['max_credits_per_day']} cr today)"
    bal = int(ledger.get("live_balance") or 0)
    floor = int(ledger.get("hard_floor_balance") or 0)
    if bal > 0 and (bal - FLOW_CLIP_COST) < floor:
        return False, f"Flow hard credit floor guard ({bal} cr <= floor {floor} cr)"
    return True, "Within daily budget & safety limits"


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


def _next_autopilot_page(page_key: str = "") -> dict[str, Any]:
    if (page_key or "").strip():
        return pages_registry.get_page(page_key)
    active_pages = pages_registry.get_active_pages()
    idx = 0
    try:
        if AUTOPILOT_PAGE_IDX_FILE.exists():
            idx = int(AUTOPILOT_PAGE_IDX_FILE.read_text(encoding="utf-8").strip() or "0")
    except Exception:
        idx = 0
    pg = active_pages[idx % len(active_pages)]
    try:
        AUTOPILOT_PAGE_IDX_FILE.parent.mkdir(parents=True, exist_ok=True)
        AUTOPILOT_PAGE_IDX_FILE.write_text(str((idx + 1) % max(1, len(active_pages))), encoding="utf-8")
    except Exception:
        pass
    return pg


def run_autopilot_cycle(on_event: Any = None, *, force: bool = False, dry_run: bool = False, page_key: str = "") -> dict[str, Any]:
    """Full 5-stage Closed-Loop Autopilot: Strategist -> Flow (24cr) -> Video Factory -> Caption -> US Prime-Time Schedule."""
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
    if not dry_run:
        ok_cap, cap_reason = can_run_autopilot_now(cfg, usage, ledger)
        if not ok_cap:
            _AP_STATE["stage"] = "capped"
            _AP_STATE["stage_detail"] = cap_reason
            return {"ok": True, "skipped": True, "reason": cap_reason}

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

        pg = _next_autopilot_page(page_key=page_key)
        pk = str(pg.get("page_key") or "sofia").strip().lower()
        pg_name = str(pg.get("page_name") or "Sofía Bienestar")

        # Stage 1: $0 AI Strategist Brief (up to 2 tries to guarantee Flow Pre-Flight PASS)
        emit("ok", "strategizing", f"Stage 1/5 ({pg_name}): Designing next winning A/B Reel hook from live funnel & winning genes ($0)...")
        brief = None
        for _ in range(2):
            cand = generate_ai_growth_brief(page_key=pk)
            if cand.get("ok") and (cand.get("lint_a") or {}).get("ok"):
                brief = cand
                break
            time.sleep(1.5)
        if not brief:
            raise RuntimeError("Strategist could not produce a Flow Pre-Flight PASS hook — 0 credits spent")

        title = brief["title"]
        arm_a = brief["arm_a_hook"]
        visual = brief["visual_prompt"]
        _AP_STATE["current_title"] = title
        emit("ok", "brief_ready", f"Stage 1 PASS ({pg_name}): '{title}' — Hook ({brief['lint_a']['word_count']}w): \"{arm_a}\"")

        # Pick rotated 4K physical jar B-roll + next open US Prime-Time slot
        srcs = block6_factory.list_source_clips()
        broll_list = srcs.get("broll") or []
        broll_pick = broll_list[int(time.time() // 3600) % len(broll_list)] if broll_list else None
        slots = block7_publisher.next_us_prime_slots()
        existing_sched = block7_publisher.load_schedule()
        used_ts = {round(float(x.get("scheduled_ts") or 0)) for x in existing_sched if x.get("status") == "scheduled"}
        open_slot = next((s for s in slots if round(s["ts"]) not in used_ts), slots[0] if slots else None)

        if dry_run:
            plan_msg = (
                f"Dry-Run PASS ({pg_name}, 0 cr spent): Would generate '{title}' in Flow -> splice 4K B-roll "
                f"({broll_pick['name'] if broll_pick else 'none'}) -> {cfg['auto_publish_mode']} "
                f"({open_slot['label'] if open_slot else 'ready_to_post/'})"
            )
            emit("ok", "dry_run_done", plan_msg)
            return {"ok": True, "dry_run": True, "page_key": pk, "brief": brief, "broll": broll_pick["name"] if broll_pick else "", "slot": open_slot}

        # Stage 2: Google Flow 9:16 Video Generation (24 cr) directly in S20 FE Chrome
        emit("ok", "generating_flow", f"Stage 2/5 ({pg_name}): Generating 8s 9:16 video in Google Flow (24 cr) for '{title}'...")
        fl_start = block2_ai.start_flow_generate_job(spoken_line=arm_a, visual_prompt=visual, role="hook", on_event=on_event, page_key=pk)
        if not fl_start.get("ok"):
            raise RuntimeError(f"Flow start blocked: {fl_start.get('error')}")

        flow_mp4 = ""
        for _ in range(90):  # up to 3 minutes
            time.sleep(2.0)
            fj = block2_ai.get_flow_job()
            _AP_STATE["stage_detail"] = f"Stage 2/5 (Flow): {fj.get('stage') or 'Rendering...'}"
            if not fj.get("running"):
                if fj.get("state") != "done" or not fj.get("file_path"):
                    raise RuntimeError(f"Flow generation did not download MP4: {fj.get('error') or fj.get('stage')}")
                flow_mp4 = str(fj["file_path"])
                break
        if not flow_mp4:
            raise RuntimeError("Flow generation timed out after 3m")
        emit("ok", "flow_done", f"Stage 2 DONE (-24 cr): Downloaded {Path(flow_mp4).name}", credits_used=FLOW_CLIP_COST)

        # Stage 3: Block 6 On-Phone FFmpeg Video Factory + Cyan Safe-Zone Captions + 4K Jar B-roll + -14 LUFS
        out_stem = f"{pk.upper()}_Auto_{time.strftime('%m%d_%H%M')}_Bio150"
        emit("ok", "assembling_reel", f"Stage 3/5 ({pg_name}): Assembling 1080x1920 Reel + Cyan Captions + 4K Jar ({broll_pick['name'] if broll_pick else 'none'})...")
        bld = block6_factory.start_build_reel_job(
            hook_path=flow_mp4,
            broll_path=broll_pick["path"] if broll_pick else "",
            broll_sec=cfg["broll_sec"],
            script_text=arm_a + " El enlace está en mi bio.",
            output_name=out_stem,
            normalize_audio=True,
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

        # Stage 4: Draft compliant #ad 0-link Spanish caption ($0)
        emit("ok", "drafting_caption", f"Stage 4/5 ({pg_name}): Drafting compliant #ad caption for {final_file} ($0)...")
        cap_res = block7_publisher.draft_reel_caption_ai(final_file, angle=title, page_key=pk)
        caption = cap_res.get("caption") if (cap_res.get("ok") and cap_res.get("lint_ok")) else f"{arm_a} Mira el enlace en mi bio #ad #Bienestar #Berberina"

        # Stage 5: Schedule for next US Prime Time (or leave ready_only)
        sched_label = "ready_to_post/ (Ready Only)"
        if cfg["auto_publish_mode"] == "schedule_prime" and open_slot:
            sch = block7_publisher.enqueue_scheduled_reel(final_file, caption, open_slot["ts"], page_key=pk)
            if sch.get("ok"):
                sched_label = open_slot["label"]
                _AP_STATE["last_scheduled_for"] = sched_label

        emit(
            "ok",
            "completed",
            f"Autopilot COMPLETE ({pg_name}): Built & verified {final_file} (Sentinel PASS) -> {sched_label}",
            reel_built=True,
            file_name=final_file,
            scheduled_for=sched_label,
        )
        return {"ok": True, "page_key": pk, "file": final_file, "scheduled_for": sched_label, "title": title}
    except Exception as e:
        msg = str(e)[:220]
        _AP_STATE["last_error"] = msg
        emit("warn", "error", f"Autopilot stopped safely: {msg}")
        return {"ok": False, "error": msg}
    finally:
        _AP_STATE["running"] = False
        _AP_STATE["last_run_ts"] = time.time()
        _AP_LOCK.release()


def autopilot_daemon_loop(on_event: Any = None) -> None:
    """24/7 capped Autonomous Growth Autopilot daemon (checks every 60m, strictly respects daily Reel & Credit caps)."""
    for _ in range(90):  # 180s staggered boot delay so Blocks 3/4/8 stabilize first
        time.sleep(2.0)
    while True:
        try:
            cfg = load_autopilot_config()
            if cfg["enabled"]:
                run_autopilot_cycle(on_event=on_event, force=False, dry_run=False)
            interval = int(cfg["check_interval_sec"])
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
    if ap["running"]:
        c_ai = {
            "chip": "Working now",
            "level": "warn",
            "headline": f"Autopilot running ({ap['stage']}): {ap['current_title'] or 'Next Reel'}",
            "detail": ap["stage_detail"],
        }
    elif ap["enabled"]:
        c_ai = {
            "chip": f"ON · {ap_use['reels_24h']}/{ap_cfg['max_reels_per_day']} Reel",
            "level": "ok",
            "headline": f"Full Autopilot ACTIVE ({ap_use['reels_24h']}/{ap_cfg['max_reels_per_day']} Reels · {ap_use['credits_24h']}/{ap_cfg['max_credits_per_day']} cr today).",
            "detail": ap["stage_detail"] or f"Mode: {ap_cfg['auto_publish_mode']} · You can change daily caps anytime.",
        }
    else:
        c_ai = {
            "chip": "Paused",
            "level": "warn",
            "headline": "Full Autopilot paused — manual Strategist mode.",
            "detail": "Tap Start Full Autopilot to run Strategist -> Flow -> Factory -> Schedule automatically.",
        }

    if ap["running"]:
        level, badge = "warn", "Autopilot Building Reel..."
        verdict = f"Autopilot active: {ap['stage_detail']}"
        explain = f"Daily cap: {ap_use['reels_24h']}/{ap_cfg['max_reels_per_day']} Reels · {ap_use['credits_24h']}/{ap_cfg['max_credits_per_day']} cr · Live activity feed updated below."
    elif ap["enabled"]:
        level, badge = "ok", f"Autopilot ON ({ap_use['reels_24h']}/{ap_cfg['max_reels_per_day']} today)"
        verdict = f"Full Autopilot ON — targeting: {bneck['label']}"
        explain = f"Cap: max {ap_cfg['max_reels_per_day']} Reel(s) & {ap_cfg['max_credits_per_day']} cr/day · Mode: {'US Prime-Time Schedule' if ap_cfg['auto_publish_mode'] == 'schedule_prime' else 'Ready Queue Only'}."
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
        "footer": f"Autopilot {'ON' if ap['enabled'] else 'PAUSED'} · Today {ap_use['reels_24h']}/{ap_cfg['max_reels_per_day']} Reels ({ap_use['credits_24h']}/{ap_cfg['max_credits_per_day']} cr) · {cnt['winning_genes']} Winning Genes",
    }


def generate_crazy_lab_brief(
    *,
    wild_format: str = "auto",
    custom_idea: str = "",
    page_key: str = "lupita",
    lab_brief_file: Path | None = None,
) -> dict[str, Any]:
    """Generate a wild, pattern-interrupting Creative Sandbox Reel brief for Doña Lupita Sin Filtro ($0 Pocket AI)."""
    pg = pages_registry.get_page(page_key or "lupita")
    fmt_pick = next((a for a in CRAZY_LAB_ARCHETYPES if a["id"] == wild_format), None)
    if not fmt_pick:
        fmt_pick = CRAZY_LAB_ARCHETYPES[int(time.time() // 60) % len(CRAZY_LAB_ARCHETYPES)]

    idea_line = f"OWNER CUSTOM WILD IDEA TO INCORPORATE: {custom_idea.strip()[:220]}\n" if (custom_idea or "").strip() else ""
    prompt = (
        f"You are the Crazy Creative Director for '{pg['page_name']}' ({pg['voice_style']}).\n"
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
        "page_key": pg["page_key"],
        "page_name": pg["page_name"],
        "persona_asset": pg["persona_asset"],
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


def collect_block9_status() -> dict[str, Any]:
    b8 = block8_insights.collect_block8_status()
    bneck = diagnose_bottleneck(b8["funnel"])
    strat = load_strategy_state()
    brief = _read_json(LAST_BRIEF_FILE, None)
    lab_brief = _read_json(LAST_LAB_BRIEF_FILE, None)
    ap = get_autopilot_status()
    pages = pages_registry.load_pages()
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
        "crazy_lab": {
            "archetypes": CRAZY_LAB_ARCHETYPES,
            "last_brief": lab_brief,
            "graduated_genes": sum(1 for g in strat["genes"]["winning"] if str(g.get("gene_id") or "").startswith("lab_graduated::")),
        },
        "humanized": build_block9_humanized(bneck, strat, brief, ap),
    }
