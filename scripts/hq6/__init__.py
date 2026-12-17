"""HQ-6 Infrastructure, Fleet Reliability & SRE Tier-0 Engine.

Zero LLM tokens. Zero external shortlink/Amazon network fetches. Zero clipboard writes (0 pbcopy).
Read-only telemetry inspection ONLY: never enables Wi-Fi on P2/P4, never touches :19922 tabs,
never runs adb uninstall/pm clear, never touches pre_ship_media_qa_gate.py or preflight_browser_guard.py.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

REPO_ROOT = Path(__file__).resolve().parents[2]

GATE_WEIGHTS: dict[str, float] = {
    "Sloss": 0.20,
    "Hightower": 0.20,
    "Gregg": 0.15,
    "Majors": 0.15,
    "Allspaw": 0.15,
    "Vogels": 0.15,
}

MOROCCO_DEV_CLICKS_LOCK = 280
TARGET_GIT_BRANCH = "feat/station-v3-core"
# Root Countersign Soufiane 2026-12-17T09:36Z (conversation://ad5015c5-46fd-45bb-8b8d-ae1e31f92045):
# surgical phonetic alias edit gated by jar+OCR in scripts/pre_ship_media_qa_gate.py (sha256 fb7b7776655661dc...)
PRE_SHIP_GATE_MTIME = 1797501217
PREFLIGHT_GUARD_MTIME = 1797407000
REQUIRED_GECKOVIEW_ENGINE = "geckoview-140-esr"
TARGET_PHONES: tuple[str, ...] = ("P1", "P2", "P4")
THERMAL_WARN_C = 40.0
THERMAL_VETO_C = 45.0
MIN_PHONE_BATTERY_PCT = 36.0
MIN_PHONE_MEM_MB = 512
MIN_MAC_DISK_GIB = 15.0
MIN_MAC_DISK_PCT = 15.0
SENTINEL_HEALTH_TARGET = 85
POCKET_AI_MAX_FALLBACK_PCT = 10.0
POCKET_AI_MAX_LATENCY_MS = 4000.0
MAX_SNAPSHOTS_AGE_MIN = 15.0
MAX_CEO_TELEMETRY_AGE_MIN = 45.0
MIN_GOLD_ENTRIES = 14
GOLD_014_ID = "gold_014_wave10b_goodhart_montage_and_static_frame_audit"
MIN_FLEET_GOLD_ENTRIES = 25
MAX_HEALS_PER_60M = 3
ACTIVE_SCHEDULE_STATUSES = frozenset({"mbs_scheduled", "scheduled"})
MAYA_RE = re.compile(r"(\bmaya\b|04_persona_maya_en\.jpg)", re.I)

_PBCOPY_CALL_RE = re.compile(
    r"(?:subprocess\.\w+|os\.system|os\.popen|Popen|shutil\.which)\([^)]*['\"]pbcopy['\"]",
    re.I,
)
_DESTRUCTIVE_ADB_RE = re.compile(r"\badb\s+(?:uninstall|shell\s+pm\s+clear)\b", re.I)


def clamp_score(val: float) -> float:
    return round(max(0.0, min(100.0, float(val))), 2)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return default


def read_text(path: Path, default: str = "") -> str:
    if not path.is_file():
        return default
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return default


def load_block7_schedules(
    repo_root: Path,
    phases: tuple[str, ...] = ("p1", "p2", "p4"),
) -> dict[str, list[dict[str, Any]]]:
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


def scan_maya_hits(
    *,
    scheduled_posts: list[dict[str, Any]] | None = None,
    lab_registry: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    for row in scheduled_posts or []:
        if not isinstance(row, dict):
            continue
        blob = " ".join(
            str(row.get(k) or "")
            for k in ("page_key", "persona", "persona_id", "caption", "video_path", "mp4_path", "filename", "id")
        )
        if MAYA_RE.search(blob):
            hits.append({"surface": f"schedule:{row.get('_phase', '?')}:{row.get('id', '?')}", "page_key": str(row.get("page_key") or "")})

    slots = (lab_registry or {}).get("slots") or {}
    if isinstance(slots, dict):
        for slot_name, slot in slots.items():
            if not isinstance(slot, dict):
                continue
            blob = " ".join(str(slot.get(k) or "") for k in ("persona", "account", "slug"))
            if MAYA_RE.search(blob):
                hits.append({"surface": f"lab_slot:{slot_name}", "page_key": str(slot.get("persona") or "")})
    return hits


def check_morocco_dev_clicks_lock(
    *,
    waterfall: dict[str, Any] | None = None,
    runway_receipt: dict[str, Any] | None = None,
    immune_status: dict[str, Any] | None = None,
    linktwin_audit: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, int]]:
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


def scan_pbcopy_calls(paths: list[Path]) -> list[str]:
    hits: list[str] = []
    for py in paths:
        if not py.is_file():
            continue
        txt = read_text(py, "")
        for ln, line in enumerate(txt.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if _PBCOPY_CALL_RE.search(line) and "0 pbcopy" not in line.lower() and "zero" not in line.lower():
                hits.append(f"{py.name}:{ln}")
    return hits


def scan_destructive_adb_calls(paths: list[Path]) -> list[str]:
    hits: list[str] = []
    for py in paths:
        if not py.is_file():
            continue
        txt = read_text(py, "")
        for ln, line in enumerate(txt.splitlines(), 1):
            stripped = line.strip()
            low = stripped.lower()
            if (
                stripped.startswith("#")
                or "_DESTRUCTIVE_ADB_RE" in line
                or "never " in low
                or "forbid" in low
                or "block" in low
                or "zero " in low
            ):
                continue
            if _DESTRUCTIVE_ADB_RE.search(line):
                hits.append(f"{py.name}:{ln}")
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
