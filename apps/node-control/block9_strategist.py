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
import time
import urllib.request
from pathlib import Path
from typing import Any

import block2_ai
import block8_insights
import buyer_memory

ROOTATION_DIR = Path(os.environ.get("ROOTATION_DIR", str(Path.home() / "rootation")))
DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
EXPERIMENTS_FILE = ROOTATION_DIR / "experiments.json"
CUSTOM_EXPS_FILE = DATA_DIR / "block9_experiments.json"
GENE_OVERRIDES_FILE = DATA_DIR / "block9_gene_overrides.json"
LAST_BRIEF_FILE = DATA_DIR / "block9_last_brief.json"
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")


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


def parse_ab_brief_output(raw: str) -> dict[str, str]:
    txt = (raw or "").strip()
    def grab(tag: str) -> str:
        m = re.search(rf"{tag}\s*:\s*(.+?)(?=\n\s*[A-Z_]+\s*:|\Z)", txt, re.I | re.S)
        return block2_ai.sanitize_plain_text(m.group(1)) if m else ""
    return {
        "title": grab("TITLE") or "Next Sofía A/B Hook Test",
        "hypothesis": grab("HYPOTHESIS"),
        "isolated_variable": grab("VARIABLE"),
        "arm_a_hook": grab("ARM_A"),
        "arm_b_hook": grab("ARM_B"),
        "visual_prompt": grab("VISUAL") or "Handheld iPhone selfie in warm home kitchen, Latina woman 48 holding gummy bottle chest-high at eye-level, natural window light, slight handheld sway.",
    }


def generate_ai_growth_brief(*, brief_file: Path | None = None) -> dict[str, Any]:
    """Use $0 Pocket Station AI grounded in WINNING/BLACKLISTED genes + live funnel + Clientele DNA to design the next A/B test."""
    b8 = block8_insights.collect_block8_status()
    funnel = b8["funnel"]
    bneck = diagnose_bottleneck(funnel)
    strat = load_strategy_state()
    dna = buyer_memory.build_clientele_dna()

    wins_txt = ", ".join(f"{g['gene_key']}={g['gene_value']}" for g in strat["genes"]["winning"][:6])
    kills_txt = ", ".join(f"{g['gene_key']}={g['gene_value']}" for g in strat["genes"]["blacklisted"][:6])
    top_obj = (dna.get("top_objections") or [{}])[0].get("label", "Asking price / how to order on Amazon US") if dna.get("top_objections") else "Asking price / Amazon US"

    prompt = (
        "You are Rootation's Chief Growth Strategist for Sofía Bienestar (45+ US Hispanic wellness Reels selling sugar-free Berberine + Ceylon Cinnamon gummies on Amazon EE. UU., 150% Bio commission).\n"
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
        "VISUAL: <1-sentence handheld smartphone English Flow visual prompt: woman 48 holding bottle chest-high at eye-level, natural window light, NO glossy/cinematic words>\n"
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

    parsed = parse_ab_brief_output(str(data.get("text") or ""))
    if not parsed["arm_a_hook"]:
        return {"ok": False, "error": "AI brief did not include ARM_A spoken hook"}

    lint_a = block2_ai.lint_flow_prompt(parsed["arm_a_hook"], parsed["visual_prompt"], "hook")
    lint_b = block2_ai.lint_flow_prompt(parsed["arm_b_hook"], parsed["visual_prompt"], "hook") if parsed["arm_b_hook"] else {"ok": True, "errors": [], "word_count": 0, "est_spoken_sec": 0}

    brief = {
        "ok": True,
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


def build_block9_humanized(bneck: dict[str, Any], strat: dict[str, Any], brief: dict[str, Any] | None) -> dict[str, Any]:
    cnt = strat["counts"]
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
    if brief and brief.get("ok"):
        c_ai = {
            "chip": "Brief Ready",
            "level": "ok",
            "headline": f"Next A/B ready: {brief.get('title')}",
            "detail": f"Arm A ({brief.get('lint_a', {}).get('word_count', '?')}w) & Arm B ready to send straight into Block 2 Flow!",
        }
    else:
        c_ai = {
            "chip": "$0 AI Ready",
            "level": "ok",
            "headline": "Tap Generate Next A/B Brief ($0) to design your next winning Reel test.",
            "detail": "Auto-enforces winning genes, blocks blacklisted patterns, and pre-lints for Google Flow.",
        }

    return {
        "level": bneck["severity"],
        "badge": f"{cnt['winning_genes']} Winning Genes",
        "verdict": f"#1 Growth Lever right now: {bneck['label']}",
        "explain": bneck["action"],
        "cards": {"bottleneck": c_bn, "genes": c_genes, "experiments": c_exps, "brief": c_ai},
        "footer": f"Experiments: {cnt['experiments']} · Winning Genes: {cnt['winning_genes']} · Blacklisted: {cnt['blacklisted_genes']} · $0 Strategist",
    }


def collect_block9_status() -> dict[str, Any]:
    b8 = block8_insights.collect_block8_status()
    bneck = diagnose_bottleneck(b8["funnel"])
    strat = load_strategy_state()
    brief = _read_json(LAST_BRIEF_FILE, None)
    return {
        "ok": True,
        "block": 9,
        "timestamp": time.time(),
        "bottleneck": bneck,
        "counts": strat["counts"],
        "genes": strat["genes"],
        "experiments": strat["experiments"][:15],
        "last_brief": brief,
        "humanized": build_block9_humanized(bneck, strat, brief),
    }
