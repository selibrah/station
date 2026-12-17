"""HQ-4 QA, Compliance & Meta Trust/Safety Tier-0 Engine.

Zero LLM tokens. Zero external shortlink/Amazon network fetches. Zero clipboard writes (0 pbcopy).
Reads only local JSON/code/git snapshots and produces a weighted 0-100 Daily HQ-4
Compliance & Trust/Safety Scorecard across 6 specialized domain gates:
  1. Deming  (20%): PreShipMediaQAGate SHIP_READY, >=250ms speech tail, 0 pixel hacks, Red Jar, Carbon >=8.5
  2. Kelsey  (20%): Zero FDA/FTC medical/blood-sugar/weight-loss claims, gender-neutral ES, AI label=ON, IG=OFF
  3. Stamos  (20%): block4_comments caps (<=15/hr <=120/day, <=6/hr <=60/day), 0 URLs, 0 bait, entropy, risk tiers
  4. Taleb   (15%): Barbell risk-budget, Tier-1 ruin shield, Marisol A/B clean, bounded kill-switched Tier-2 sandboxes
  5. Gawande (15%): Pre-flight guards compile, ZERO MAYA, MA==280, P2/P4 wifi_on==0, clean Flow :19922 ledger
  6. Kim     (10%): Structured scratch receipts, evals/gold.jsonl freeze, feat/station-v3-core not pushed to main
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
    "grace",
    "denise",
    "ray",
)
ES_FB_PAGES: tuple[str, ...] = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")
EN_FB_PAGES: tuple[str, ...] = ("grace", "denise", "ray")
TIER1_PROTECTED_CASH_COWS: tuple[str, ...] = ("sofia", "hector", "elena", "lupita", "marisol")
TIER2_SANDBOX_SLOTS: tuple[str, ...] = (
    "lab_slot_1",
    "lab_slot_2",
    "us_slot_1",
    "claire_lab_en",
    "valeria_lab_es",
    "nora_after_five",
)
RETIRED_PERSONAS: tuple[str, ...] = ("maya",)

MOROCCO_DEV_CLICKS_LOCK = 280
BLOCKED_EXTERNAL_HOSTS: tuple[str, ...] = ("linktw.in", "linktwin.co", "amazon.com", "amzn.to")

GATE_WEIGHTS: dict[str, float] = {
    "Deming": 0.20,
    "Kelsey": 0.20,
    "Stamos": 0.20,
    "Taleb": 0.15,
    "Gawande": 0.15,
    "Kim": 0.10,
}

ACTIVE_SCHEDULE_STATUSES = frozenset({"mbs_scheduled", "scheduled"})
MAYA_RE = re.compile(r"\bmaya\b", re.I)

# Technical-only P2/P4 boundary: never emit non-technical carrier/desk reminders
FORBIDDEN_REMINDER_RE = re.compile(
    r"(SIM_ID_WARNING|offres\.iam\.ma|carrier\s+ID\s+registration|CIN\s+registration|desk\s+photo)",
    re.I,
)


def clamp_score(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, float(value))), 2)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return {} if default is None else default


def read_text(path: Path, default: str = "") -> str:
    try:
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        pass
    return default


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
    runway_receipt: dict[str, Any] | None = None,
    immune_status: dict[str, Any] | None = None,
    linktwin_audit: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, int]]:
    """Verify morocco_dev_clicks == 280 across all supplied local telemetry snapshots."""
    observed: dict[str, int] = {}

    if isinstance(waterfall, dict):
        wf = waterfall.get("waterfall") or {}
        if "morocco_dev_clicks" in wf and wf["morocco_dev_clicks"] is not None:
            observed["duckdb_waterfall"] = int(wf["morocco_dev_clicks"])

    if isinstance(runway_receipt, dict):
        sl = runway_receipt.get("safety_locks") or {}
        if "morocco_dev_clicks" in sl and sl["morocco_dev_clicks"] is not None:
            observed["wave6_runway_receipt"] = int(sl["morocco_dev_clicks"])

    if isinstance(immune_status, dict):
        ab = ((immune_status.get("modules") or {}).get("attribution_buybox") or {})
        if "morocco_dev_clicks" in ab and ab["morocco_dev_clicks"] is not None:
            observed["immune_status"] = int(ab["morocco_dev_clicks"])

    if isinstance(linktwin_audit, dict) and linktwin_audit.get("morocco_dev_clicks") is not None:
        observed["linktwin_audit_48h"] = int(linktwin_audit["morocco_dev_clicks"])

    lock_ok = bool(observed) and all(v == MOROCCO_DEV_CLICKS_LOCK for v in observed.values())
    return lock_ok, observed


def scan_maya_hits(
    *,
    scheduled_posts: list[dict[str, Any]] | None = None,
    lab_registry: dict[str, Any] | None = None,
    roster_pages: list[str] | None = None,
    extra_items: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Detect any occurrence of retired persona MAYA in active schedules, lab slots, or roster."""
    hits: list[dict[str, str]] = []

    for pk in roster_pages or []:
        if MAYA_RE.search(str(pk or "")):
            hits.append({"surface": "active_roster", "page_key": str(pk)})

    for row in scheduled_posts or []:
        if not isinstance(row, dict):
            continue
        blob = " ".join(
            str(row.get(k) or "")
            for k in ("page_key", "persona", "persona_id", "caption", "video_path", "mp4_path", "filename", "id")
        )
        if MAYA_RE.search(blob) or "04_persona_maya_en.jpg" in blob.lower():
            hits.append(
                {
                    "surface": f"schedule:{row.get('_phase', '?')}:{row.get('id', '?')}",
                    "page_key": str(row.get("page_key") or ""),
                }
            )

    slots = (lab_registry or {}).get("slots") or {}
    if isinstance(slots, dict):
        for slot_name, slot in slots.items():
            if not isinstance(slot, dict):
                continue
            blob = " ".join(str(slot.get(k) or "") for k in ("persona", "account", "slug"))
            if MAYA_RE.search(blob):
                hits.append({"surface": f"lab_slot:{slot_name}", "page_key": str(slot.get("persona") or "")})

    for idx, item in enumerate(extra_items or []):
        if not isinstance(item, dict):
            continue
        blob = json.dumps(item, ensure_ascii=False)
        if MAYA_RE.search(blob) or "04_persona_maya_en.jpg" in blob.lower():
            hits.append({"surface": f"extra_queue:{idx}", "page_key": str(item.get("page_key") or "")})

    return hits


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
    """Construct canonical HQ-4 Tier-0 gate output matching HQ-1/HQ-2/HQ-3 scorecard schema."""
    clamped = clamp_score(score)
    return {
        "agent": agent,
        "gate_id": gate_id,
        "weight": round(float(weight), 4),
        "score": clamped,
        "weighted_contribution": round(clamped * float(weight), 2),
        "status": status,
        "veto": bool(veto),
        "checks": checks,
        "failing_items": failing_items,
        "metrics": metrics,
    }
