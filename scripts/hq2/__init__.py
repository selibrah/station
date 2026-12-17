"""HQ-2 Creative & Content Velocity deterministic Tier-0 engine.

Zero LLM tokens. Zero external shortlink/Amazon network fetches. Zero clipboard writes.
Reads only local JSON/code artifacts and produces a weighted 0-100
Daily HQ-2 Performance Scorecard across 6 specialized domain gates:
  1. Ogilvy  (20%): Hook-to-Cart Intent, Vampire-Video detection, product specificity
  2. MrBeast (20%): 3s-Hold retention, viral-tail click velocity, 12-18s duration sweet spot
  3. Berger  (17%): STEPPS viral triggers, '?' cues, P0 zero Meta engagement-bait
  4. McKee   (15%): Hard 0-Maya veto, 9-page roster coverage, zero clichés/medical claims/gender drift
  5. Murch   (15%): Safe speech-tail cut guard, zero aloop/pixel hacks, -14.0 LUFS, Red Jar ref
  6. Catmull (13%): 18cr/5cr Flow pricing, 72cr ban, Method D Blind Carbon >=8.0, Crazy Lab sync
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

ACTIVE_FB_PAGES: tuple[str, ...] = (
    "sofia",
    "carlos",
    "lupita",
    "elena",
    "hector",
    "marisol",
    "ray",
    "denise",
    "grace",
)
ES_FB_PAGES: tuple[str, ...] = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")
EN_FB_PAGES: tuple[str, ...] = ("ray", "denise", "grace")
P1_PAGES: tuple[str, ...] = ("sofia", "carlos", "lupita")
P2_PAGES: tuple[str, ...] = ("elena", "hector", "marisol")
P4_PAGES: tuple[str, ...] = ("grace", "denise", "ray")
RETIRED_PERSONAS: tuple[str, ...] = ("maya",)

MOROCCO_DEV_CLICKS_LOCK = 280
BLOCKED_EXTERNAL_HOSTS: tuple[str, ...] = ("linktw.in", "linktwin.co", "amazon.com", "amzn.to")

GATE_WEIGHTS: dict[str, float] = {
    "Ogilvy": 0.20,
    "MrBeast": 0.20,
    "Berger": 0.17,
    "McKee": 0.15,
    "Murch": 0.15,
    "Catmull": 0.13,
}

ACTIVE_SCHEDULE_STATUSES = frozenset({"mbs_scheduled", "scheduled"})
MAYA_RE = re.compile(r"\bmaya\b", re.I)


def clamp_score(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, float(value))), 2)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return {} if default is None else default


def assert_zero_external_fetch(url: str) -> None:
    low = (url or "").strip().lower()
    if any(host in low for host in BLOCKED_EXTERNAL_HOSTS):
        raise ValueError(f"Zero-Click Lock violation: forbidden external URL access attempted: {url}")


def load_block7_schedules(
    repo_root: Path = REPO_ROOT,
    phases: tuple[str, ...] = ("p1", "p2", "p4"),
) -> dict[str, list[dict[str, Any]]]:
    """Load local block7_schedule.json snapshots per phone phase (read-only)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for ph in phases:
        rows = read_json(repo_root / "scratch" / "m41a" / ph / "block7_schedule.json", [])
        if isinstance(rows, list):
            out[ph] = [dict(r, _phase=ph) for r in rows if isinstance(r, dict)]
        else:
            out[ph] = []
    return out


def flatten_scheduled_posts(
    schedules_by_phase: dict[str, list[dict[str, Any]]],
    *,
    active_only: bool = True,
) -> list[dict[str, Any]]:
    """Flatten block7 schedule rows, filtering to active scheduled Reels when active_only=True."""
    items: list[dict[str, Any]] = []
    for ph, rows in schedules_by_phase.items():
        for row in rows:
            if not isinstance(row, dict):
                continue
            status = str(row.get("status") or "").strip().lower()
            if active_only and status not in ACTIVE_SCHEDULE_STATUSES:
                continue
            rec = dict(row)
            rec.setdefault("_phase", ph)
            items.append(rec)
    return items


def check_morocco_dev_clicks_lock(
    *,
    waterfall: dict[str, Any] | None = None,
    click_comparison: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, int]]:
    """Verify morocco_dev_clicks == 280 across all supplied local telemetry snapshots."""
    observed: dict[str, int] = {}

    if isinstance(waterfall, dict):
        wf = waterfall.get("waterfall") or {}
        if "morocco_dev_clicks" in wf and wf["morocco_dev_clicks"] is not None:
            observed["duckdb_waterfall"] = int(wf["morocco_dev_clicks"])

    if isinstance(click_comparison, dict):
        top_countries = ((click_comparison.get("stats_24h") or {}).get("data") or {}).get("topCountries") or []
        for c in top_countries:
            if isinstance(c, dict) and str(c.get("countryCode") or "").upper() == "MA":
                observed["click_comparison_24h"] = int(c.get("count") or 0)
                break

    if isinstance(runway_receipt, dict):
        sl = runway_receipt.get("safety_locks") or {}
        if "morocco_dev_clicks" in sl and sl["morocco_dev_clicks"] is not None:
            observed["wave6_runway_receipt"] = int(sl["morocco_dev_clicks"])

    lock_ok = bool(observed) and all(v == MOROCCO_DEV_CLICKS_LOCK for v in observed.values())
    return lock_ok, observed


def build_gate_result(
    *,
    agent: str,
    gate_id: str,
    weight: float,
    score: float,
    status: str,
    checks: dict[str, Any],
    failing_items: list[dict[str, Any]],
    metrics: dict[str, Any],
    veto: bool = False,
) -> dict[str, Any]:
    normalized_items = []
    for item in failing_items:
        rec = dict(item)
        rec.setdefault("owner", agent)
        normalized_items.append(rec)
    return {
        "agent": agent,
        "gate_id": gate_id,
        "weight": round(float(weight), 4),
        "score": clamp_score(score),
        "weighted_contribution": round(clamp_score(score) * float(weight), 2),
        "status": status,
        "veto": bool(veto),
        "checks": checks,
        "failing_items": normalized_items,
        "metrics": metrics,
    }


__all__ = [
    "ACTIVE_FB_PAGES",
    "ACTIVE_SCHEDULE_STATUSES",
    "BLOCKED_EXTERNAL_HOSTS",
    "EN_FB_PAGES",
    "ES_FB_PAGES",
    "GATE_WEIGHTS",
    "MAYA_RE",
    "MOROCCO_DEV_CLICKS_LOCK",
    "P1_PAGES",
    "P2_PAGES",
    "P4_PAGES",
    "REPO_ROOT",
    "RETIRED_PERSONAS",
    "assert_zero_external_fetch",
    "build_gate_result",
    "check_morocco_dev_clicks_lock",
    "clamp_score",
    "flatten_scheduled_posts",
    "load_block7_schedules",
    "read_json",
]
