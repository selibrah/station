#!/usr/bin/env python3
"""
Block 15: Account QA Control Plane — Exception-Only Quality Assurance OS.

Implements Phase 1 of the Master Account QA Blueprint:
  1. Composite Account Quality Score (AQS 0..100) per page_key with Traffic-Light
     triage (red / amber / green) and Risk-Stratified Sampling policy.
  2. Structured QA feedback ledger (`data/qa_feedback.jsonl`) with canonical reason codes.
  3. Local + Multi-Node Fleet QA Aggregation (Phone #1 + Phone #2 unified cockpit over HTTPS Funnel
     with dedicated constant-time peer secret `data/qa_peer_key.txt`, mode 0600).
  4. Unified QA Action Dispatcher (`freeze_page`, `set_loop_pause`, `reset_breaker`,
     `approve_reel`, `reject_reel`, `resolve_locked`, `flag_item`, `reply_client_note`,
     `set_pre_publish_policy`) with transparent peer forwarding and SSRF-safe peer media proxying.
"""

from __future__ import annotations

import concurrent.futures
import hmac
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import block3_closer
import block4_comments
import block6_factory
import block7_publisher
import block8_insights
import block10_safety
import block11_fleet
import block14_client_portal
import engagement_ledger
import node_platform
import pages_registry
import peer_http
import pipeline_guardrails
import qa_screenshots

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
QA_FEEDBACK_FILE = DATA_DIR / "qa_feedback.jsonl"
QA_PEER_KEY_FILE = DATA_DIR / "qa_peer_key.txt"

_FEEDBACK_LOCK = threading.Lock()
_PEER_KEY_LOCK = threading.Lock()

REASON_CODES: list[dict[str, str]] = [
    {"code": "REEL_BAD_BOTTLE", "label": "Bottle / Label Artifact", "group": "creative"},
    {"code": "REEL_FACE_DRIFT", "label": "Face / Persona Drift", "group": "creative"},
    {"code": "REEL_HOOK_OFFBRAND", "label": "Hook / Caption Off-Brand", "group": "creative"},
    {"code": "REEL_AUDIO_LUFS", "label": "Audio / Lip-Sync / LUFS Issue", "group": "creative"},
    {"code": "DM_MEDICAL_DRIFT", "label": "Medical / Compliance Claim", "group": "closer"},
    {"code": "DM_NON_US_MISS", "label": "Non-US Buyer Sent US Pitch", "group": "closer"},
    {"code": "DM_TONE_FIXED", "label": "Tone / Length Improved", "group": "closer"},
    {"code": "DM_DUPLICATE_RISK", "label": "Duplicate or Wrong Thread Risk", "group": "closer"},
    {"code": "HOOK_WINNER", "label": "Strong Winner (Keep / Scale)", "group": "creative"},
    {"code": "SPOT_AUDIT_PASS", "label": "Spot Audit Verified Clean", "group": "qa"},
    {"code": "CLIENT_NOTE_RESOLVED", "label": "Client Portal Request Completed", "group": "client"},
    {"code": "ACCOUNT_FROZEN", "label": "Account Frozen by QA", "group": "safety"},
    {"code": "ACCOUNT_UNFROZEN", "label": "Account Resumed by QA", "group": "safety"},
]

_VALID_REASON_CODES = {r["code"] for r in REASON_CODES}


def _now_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if ts is None else ts))


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, float(val)))


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except Exception:
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except Exception:
        return default


def ensure_qa_peer_key(key_file: Path | None = None) -> str:
    """Return the dedicated node-to-node QA peer secret (mode 0600, never exposed to clients)."""
    env_key = (os.environ.get("STATION_QA_PEER_KEY") or "").strip()
    if env_key:
        return env_key
    kf = Path(key_file) if key_file is not None else QA_PEER_KEY_FILE
    with _PEER_KEY_LOCK:
        if kf.is_file():
            existing = kf.read_text(encoding="utf-8", errors="ignore").strip()
            if len(existing) >= 24:
                return existing
        kf.parent.mkdir(parents=True, exist_ok=True)
        new_key = secrets.token_urlsafe(32)
        kf.write_text(new_key + "\n", encoding="utf-8")
        try:
            os.chmod(kf, 0o600)
        except Exception:
            pass
        return new_key


def verify_qa_peer_key(candidate: str, key_file: Path | None = None) -> bool:
    cand = str(candidate or "").strip()
    if not cand or len(cand) < 16:
        return False
    expected = ensure_qa_peer_key(key_file)
    return hmac.compare_digest(cand, expected)


def append_qa_feedback(
    *,
    page_key: str,
    action: str,
    reason_code: str = "",
    target_type: str = "",
    target_id: str = "",
    note: str = "",
    actor: str = "qa_operator",
    node_id: str = "",
    extra: dict[str, Any] | None = None,
    feedback_file: Path | None = None,
) -> dict[str, Any]:
    """Append a structured QA decision/flag record to `data/qa_feedback.jsonl`."""
    ff = Path(feedback_file) if feedback_file is not None else QA_FEEDBACK_FILE
    ff.parent.mkdir(parents=True, exist_ok=True)
    code = str(reason_code or "").strip().upper()
    if code and code not in _VALID_REASON_CODES:
        code = re.sub(r"[^A-Z0-9_]+", "_", code)[:40]
    now = time.time()
    rec: dict[str, Any] = {
        "id": f"qaf_{int(now)}_{secrets.token_hex(3)}",
        "ts": round(now, 3),
        "ts_iso": _now_iso(now),
        "page_key": str(page_key or "").strip().lower(),
        "action": str(action or "").strip().lower()[:40],
        "reason_code": code,
        "target_type": str(target_type or "").strip().lower()[:32],
        "target_id": str(target_id or "").strip()[:96],
        "note": str(note or "").strip()[:320],
        "actor": str(actor or "qa_operator").strip()[:60],
        "node_id": str(node_id or block11_fleet.LOCAL_NODE_ID),
        "extra": extra if isinstance(extra, dict) else {},
    }
    with _FEEDBACK_LOCK:
        with ff.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def load_qa_feedback(
    *,
    page_key: str = "",
    limit: int = 40,
    feedback_file: Path | None = None,
) -> list[dict[str, Any]]:
    ff = Path(feedback_file) if feedback_file is not None else QA_FEEDBACK_FILE
    if not ff.is_file():
        return []
    pk = str(page_key or "").strip().lower()
    rows: list[dict[str, Any]] = []
    try:
        with _FEEDBACK_LOCK:
            lines = ff.read_text(encoding="utf-8", errors="ignore").splitlines()
        for ln in reversed(lines):
            ln = ln.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if not isinstance(rec, dict):
                continue
            if pk and pk != "all" and str(rec.get("page_key") or "").lower() != pk:
                continue
            rows.append(rec)
            if len(rows) >= max(1, int(limit)):
                break
    except Exception:
        return []
    return rows


def compute_account_quality_score(
    *,
    emergency_halted: bool = False,
    meta_wall_detected: bool = False,
    qa_frozen: bool = False,
    node_degraded: bool = False,
    open_breakers_count: int = 0,
    locked_review_count: int = 0,
    failed_before_send_24h: int = 0,
    attempts_24h: int = 0,
    base_safety_score: float = 100.0,
    sentinel_pass_rate: float = 1.0,
    vision_qa_mean_pct: float = 88.0,
    hold_3s_pct: float | None = None,
    us_geo_pct: float | None = None,
    response_rate_pct: float | None = None,
    rpm_usd: float | None = None,
    median_rpm_usd: float = 1.0,
    ramp_stage: str = "full",
    pending_qa_reels: int = 0,
    open_client_notes: int = 0,
    has_priority_client_note: bool = False,
) -> dict[str, Any]:
    """Composite Account Quality Score (AQS 0..100) + Traffic-Light + Risk-Stratified Sampling Tier.

    Formula:
      AQS = 0.30 * S_safe + 0.25 * S_prod + 0.25 * S_ret + 0.20 * S_exec
      Hard-capped to 0 on emergency_halted or META_WALL_OR_CHECKPOINT.
    """
    reasons: list[str] = []

    if emergency_halted or meta_wall_detected:
        if emergency_halted:
            reasons.append("Emergency Kill-Switch active")
        if meta_wall_detected:
            reasons.append("META_WALL_OR_CHECKPOINT detected")
        return {
            "score": 0,
            "s_safe": 0.0,
            "s_prod": 0.0,
            "s_ret": 0.0,
            "s_exec": 0.0,
            "traffic_light": "red",
            "sampling_tier": "100% Gate",
            "reasons": reasons,
        }

    # 1. Safety & Policy (30%)
    fail_ratio = float(failed_before_send_24h) / max(1.0, float(attempts_24h))
    s_safe = float(base_safety_score)
    s_safe -= 5.0 * max(0, int(locked_review_count))
    s_safe -= min(40.0, 200.0 * fail_ratio)
    s_safe -= 18.0 * max(0, int(open_breakers_count))
    if node_degraded:
        s_safe -= 25.0
        reasons.append("Node hardware/A11y degraded")
    if qa_frozen:
        s_safe -= 20.0
        reasons.append("Account atomically frozen by QA")
    if open_breakers_count > 0:
        reasons.append(f"{open_breakers_count} page-scoped circuit breaker(s) open")
    if locked_review_count > 0:
        reasons.append(f"{locked_review_count} unconfirmed send(s) locked for review")
    s_safe = round(_clamp(s_safe), 1)

    # 2. Creative Production Quality (25%)
    pass_rate = _clamp(sentinel_pass_rate * 100.0, 0.0, 100.0) / 100.0
    s_prod = round(_clamp(float(vision_qa_mean_pct) * pass_rate), 1)
    if s_prod < 75.0:
        reasons.append(f"Creative QA score low ({s_prod:.0f}/100)")

    # 3. Retention & Geo Fidelity (25%)
    # Use neutral baseline (78) when a new warmup account has no telemetry yet so we don't fake-red
    hold_score = (
        _clamp(((float(hold_3s_pct) - 18.0) / 20.0) * 100.0)
        if hold_3s_pct is not None and hold_3s_pct > 0
        else 78.0
    )
    us_score = (
        _clamp(((float(us_geo_pct) - 50.0) / 35.0) * 100.0)
        if us_geo_pct is not None and us_geo_pct > 0
        else 82.0
    )
    s_ret = round(_clamp(0.6 * hold_score + 0.4 * us_score), 1)
    if hold_3s_pct is not None and hold_3s_pct > 0 and hold_3s_pct < 24.0:
        reasons.append(f"3s Hold below target ({hold_3s_pct:.1f}%)")
    if us_geo_pct is not None and us_geo_pct > 0 and us_geo_pct < 70.0:
        reasons.append(f"US audience share below 70% ({us_geo_pct:.0f}%)")

    # 4. Closer & Monetization Execution (20%)
    resp_score = (
        _clamp(float(response_rate_pct))
        if response_rate_pct is not None and response_rate_pct > 0
        else 85.0
    )
    rpm_score = (
        _clamp(100.0 * float(rpm_usd) / max(0.5, float(median_rpm_usd)))
        if rpm_usd is not None and rpm_usd > 0
        else 80.0
    )
    s_exec = round(_clamp(0.6 * resp_score + 0.4 * rpm_score), 1)

    aqs = int(round(_clamp(0.30 * s_safe + 0.25 * s_prod + 0.25 * s_ret + 0.20 * s_exec)))

    # Traffic-light triage classification
    is_red = (
        node_degraded
        or qa_frozen
        or open_breakers_count > 0
        or has_priority_client_note
        or aqs < 65
    )
    is_amber = (
        (not is_red)
        and (
            aqs < 85
            or pending_qa_reels > 0
            or locked_review_count > 0
            or open_client_notes > 0
        )
    )
    traffic_light = "red" if is_red else ("amber" if is_amber else "green")

    if pending_qa_reels > 0:
        reasons.append(f"{pending_qa_reels} Reel(s) waiting for Pre-Publish QA")
    if open_client_notes > 0:
        reasons.append(f"{open_client_notes} open Client Portal note(s)")

    stage_low = str(ramp_stage or "").strip().lower()
    if stage_low in ("warmup", "growth") or aqs < 70 or is_red:
        sampling_tier = "100% Gate"
    elif aqs < 85:
        sampling_tier = "35% Audit"
    else:
        sampling_tier = "12% Spot-Audit"

    return {
        "score": aqs,
        "s_safe": s_safe,
        "s_prod": s_prod,
        "s_ret": s_ret,
        "s_exec": s_exec,
        "traffic_light": traffic_light,
        "sampling_tier": sampling_tier,
        "reasons": reasons,
    }


def _node_identity() -> tuple[str, str]:
    env_id = (os.environ.get("NODE_CONTROL_NODE_ID") or "").strip()
    env_name = (os.environ.get("NODE_CONTROL_NODE_NAME") or "").strip()
    if env_id and env_name:
        return env_id, env_name
    if node_platform.IS_ANDROID:
        pks = {str(p.get("page_key") or "").lower() for p in pages_registry.load_pages()}
        if "phone2" in env_id.lower() or "redmi" in env_id.lower() or bool({"elena", "marisol", "hector"} & pks):
            return env_id or "phone2", "Phone #2 · Redmi 13C (4G)"
        return env_id or "s20fe", "Phone #1 · Galaxy S20 FE"
    fleet = block11_fleet.load_fleet()
    local_node = next((n for n in fleet if n.get("node_id") == block11_fleet.LOCAL_NODE_ID), None)
    if local_node:
        nid = env_id or str(local_node.get("node_id") or block11_fleet.LOCAL_NODE_ID)
        lbl = str(local_node.get("label") or local_node.get("name") or "").strip()
        if lbl and lbl.lower() != "localhost":
            return nid, lbl
    host = socket.gethostname().strip() or block11_fleet.LOCAL_NODE_ID
    return env_id or host, host


def _safe_peer_endpoints() -> list[dict[str, str]]:
    """Return allowed HTTPS/HTTP peer node endpoints (excluding self) from client portal defaults + fleet registry."""
    peers: list[dict[str, str]] = []
    seen: set[str] = set()
    try:
        for p in block14_client_portal._default_peer_nodes_for_host():
            if not isinstance(p, dict):
                continue
            cand_urls = list(p.get("urls") or [])
            if p.get("endpoint"):
                cand_urls.insert(0, str(p.get("endpoint")))
            # Prefer HTTPS Funnel URL first for reliable Android Termux userspace networking
            ep = ""
            for u in cand_urls:
                u_clean = str(u or "").strip().rstrip("/")
                if u_clean.startswith("https://"):
                    ep = u_clean
                    break
            if not ep and cand_urls:
                ep = str(cand_urls[0] or "").strip().rstrip("/")
            if ep and ep not in seen and ep.startswith(("http://", "https://")):
                seen.add(ep)
                raw_lbl = str(p.get("label") or p.get("node_id") or ep)
                if raw_lbl.lower() == "wave 2":
                    raw_lbl = "Phone #2 · Redmi 13C (4G)"
                elif raw_lbl.lower() == "wave 1":
                    raw_lbl = "Phone #1 · Galaxy S20 FE"
                peers.append({"label": raw_lbl, "endpoint": ep})
    except Exception:
        pass
    try:
        for n in block11_fleet.load_fleet():
            if not isinstance(n, dict) or n.get("is_local") or n.get("node_id") == block11_fleet.LOCAL_NODE_ID:
                continue
            ep = str(n.get("endpoint") or "").strip().rstrip("/")
            if ep and ep not in seen and ep.startswith(("http://", "https://")):
                seen.add(ep)
                peers.append({"label": str(n.get("label") or n.get("name") or n.get("node_id") or ep), "endpoint": ep})
    except Exception:
        pass
    return peers


def is_registered_peer_endpoint(endpoint: str) -> bool:
    """SSRF guard: allow proxying strictly to registered peer endpoints."""
    ep = str(endpoint or "").strip().rstrip("/")
    if not ep:
        return False
    return any(p["endpoint"] == ep for p in _safe_peer_endpoints())


def _infer_note_page_key(note: dict[str, Any]) -> str:
    """Infer page_key from a Block 14 Client Portal note (supports target_id, target_label, or explicit page_key)."""
    explicit = str(note.get("page_key") or "").strip().lower()
    if explicit:
        return explicit
    ttype = str(note.get("target_type") or "").strip().lower()
    tid = str(note.get("target_id") or "").strip().lower()
    tlabel = str(note.get("target_label") or "").strip().lower()
    known = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")
    if ttype == "account" and tid:
        return tid
    for k in known:
        if k in tid or k in tlabel or (k == "hector" and "héctor" in tlabel) or (k == "sofia" and "sofía" in tlabel):
            return k
    return ""


def _parse_note_ts(val: Any, fallback: float) -> float:
    if isinstance(val, (int, float)) and val > 0:
        return float(val)
    s = str(val or "").strip()
    if not s:
        return fallback
    try:
        import datetime as _dt
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return fallback


def _match_fallback_qa_evidence(
    evidence_items: list[dict[str, Any]],
    *,
    page_key: str,
    channel: str,
    actor_name: str,
) -> tuple[str, str]:
    """Opportunistically link recent QA evidence screenshot for legacy rows captured before qa_capture_id."""
    pk = str(page_key or "").strip().lower()
    ch = str(channel or "").strip().lower()
    act = str(actor_name or "").strip().lower()
    for ev in evidence_items:
        if not isinstance(ev, dict):
            continue
        if str(ev.get("page_key") or "").strip().lower() != pk:
            continue
        if ch and str(ev.get("channel") or "").strip().lower() != ch:
            continue
        if act and str(ev.get("actor_name") or "").strip().lower() == act:
            return str(ev.get("capture_id") or ""), str(ev.get("image_url") or "")
    return "", ""


def collect_local_qa_snapshot(
    *,
    hw_gates: dict[str, Any] | None = None,
    pages_file: Path | None = None,
    sched_file: Path | None = None,
    db_path: Path | None = None,
    feedback_file: Path | None = None,
    workspace_slug: str = "rootation",
) -> dict[str, Any]:
    """Collect the complete local Account QA snapshot for all active pages hosted on this node."""
    now = time.time()
    node_id, node_label = _node_identity()
    hw = dict(hw_gates) if isinstance(hw_gates, dict) else {}
    degraded_reasons = list(hw.get("degraded_reasons") or [])
    node_status = "degraded" if degraded_reasons else "ok"

    safety_state = block10_safety.load_safety_state()
    emergency_halted = bool(safety_state.get("emergency_halted"))

    pages = pages_registry.load_pages(pages_file)
    active_pages = [p for p in pages if isinstance(p, dict) and p.get("enabled", True)]
    if not active_pages:
        active_pages = [p for p in pages if isinstance(p, dict)]

    # Pull telemetry, schedule, breakers, ledger, visual audit, and client notes safely
    try:
        b8 = block8_insights.collect_block8_status()
    except Exception:
        b8 = {}
    per_acct_b8 = {
        str(a.get("page_key") or "").strip().lower(): a
        for a in (b8.get("per_account") or [])
        if isinstance(a, dict)
    }
    try:
        schedule_items = block7_publisher.load_schedule(sched_file)
    except Exception:
        schedule_items = []
    try:
        breakers = pipeline_guardrails.get_breakers_status(now=now)
    except Exception:
        breakers = {"channels": {}, "page_channels": {}, "open_page_channels": []}
    try:
        visual_audit = qa_screenshots.load_last_visual_qa_audit() or {}
    except Exception:
        visual_audit = {}
    meta_wall_global = bool(visual_audit.get("meta_wall_detected"))
    try:
        recent_evidence = qa_screenshots.list_qa_evidence(limit=80)
    except Exception:
        recent_evidence = []
    try:
        client_notes = block14_client_portal.load_notes(workspace_slug)
    except Exception:
        client_notes = []

    accounts: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []

    # Node-level hardware fault exceptions (pin to top!)
    for idx, dr in enumerate(degraded_reasons):
        exceptions.append({
            "id": f"hw_{node_id}_{idx}",
            "severity": "red",
            "kind": "hw_fault",
            "page_key": "_node",
            "page_name": node_label,
            "node_id": node_id,
            "node_label": node_label,
            "node_endpoint": "",
            "title": dr.split(":", 1)[0].strip() if ":" in dr else "Hardware / OS Fault",
            "summary": dr,
            "created_ts": now,
            "created_iso": _now_iso(now),
            "actions": ["acknowledge"],
            "meta": {"hw_gates": hw},
        })

    for pg in active_pages:
        pk = str(pg.get("page_key") or "").strip().lower()
        if not pk:
            continue
        pname = str(pg.get("page_name") or pk.title())
        aid = str(pg.get("asset_id") or "")
        b8_row = per_acct_b8.get(pk) or {}
        views_total = _safe_int(b8_row.get("views") or b8_row.get("views_30d"))
        eff = pages_registry.get_effective_page_limits(pk, views_total=views_total, pages_file=pages_file)

        # Ledger overview for this single page
        try:
            ov_locked = engagement_ledger.get_engagement_overview(
                page_key=pk, channel="all", queue="locked", limit=25, db_path=db_path
            )
            ov_failed = engagement_ledger.get_engagement_overview(
                page_key=pk, channel="all", queue="failed", limit=15, db_path=db_path
            )
            ov_replied = engagement_ledger.get_engagement_overview(
                page_key=pk, channel="all", queue="replied", limit=6, db_path=db_path
            )
        except Exception:
            ov_locked, ov_failed, ov_replied = {}, {}, {}

        locked_items = [it for it in (ov_locked.get("items") or []) if isinstance(it, dict)]
        failed_items = [it for it in (ov_failed.get("items") or []) if isinstance(it, dict)]
        replied_items = [it for it in (ov_replied.get("items") or []) if isinstance(it, dict)]
        counts_map = ov_locked.get("counts") or {}
        attempts_24h = _safe_int(counts_map.get("effort_total"))
        locked_cnt = len(locked_items)
        failed_cnt = len(failed_items)

        # Pending QA Reels for this page
        page_pending_reels = [
            it for it in schedule_items
            if isinstance(it, dict)
            and it.get("status") == "pending_qa"
            and (
                str(it.get("page_key") or "").strip().lower()
                or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
            ) == pk
        ]
        page_scheduled_reels = [
            it for it in schedule_items
            if isinstance(it, dict)
            and it.get("status") == "scheduled"
            and (
                str(it.get("page_key") or "").strip().lower()
                or pages_registry.infer_page_key_from_filename(str(it.get("filename") or ""))
            ) == pk
        ]

        # Page-scoped breakers
        page_open_breakers = [
            b for b in (breakers.get("open_page_channels") or [])
            if str(b.get("page_key") or "").strip().lower() == pk
        ]

        # Open Client Portal notes belonging to this page
        page_open_notes = [
            n for n in client_notes
            if isinstance(n, dict)
            and str(n.get("status") or "open").lower() != "resolved"
            and _infer_note_page_key(n) == pk
        ]
        has_prio_note = any(str(n.get("category") or "").lower() == "priority" for n in page_open_notes)

        # Freeze state
        freeze_state = {
            "qa_frozen": bool(pg.get("qa_frozen", False)),
            "dm_paused": bool(pg.get("dm_paused", False)),
            "comments_paused": bool(pg.get("comments_paused", False)),
            "publish_paused": bool(pg.get("publish_paused", False)),
            "autopilot_paused": bool(pg.get("autopilot_paused", False)),
            "qa_freeze_reason": str(pg.get("qa_freeze_reason") or ""),
            "qa_freeze_at": _safe_float(pg.get("qa_freeze_at")),
            "require_pre_publish_qa": pg.get("require_pre_publish_qa"),
        }

        hold_3s = _safe_float(b8_row.get("hold_3s_pct"), 0.0) or None
        us_geo = _safe_float(b8_row.get("us_geo_pct") or b8_row.get("us_pct"), 0.0) or None
        resp_rate = _safe_float(b8_row.get("response_rate_pct"), 0.0) or None
        sales_usd = _safe_float(b8_row.get("sales_usd"), 0.0)
        rpm_usd = round((sales_usd / max(1, views_total)) * 1000.0, 2) if views_total > 0 and sales_usd > 0 else None

        aqs = compute_account_quality_score(
            emergency_halted=emergency_halted,
            meta_wall_detected=meta_wall_global,
            qa_frozen=freeze_state["qa_frozen"],
            node_degraded=(node_status == "degraded"),
            open_breakers_count=len(page_open_breakers),
            locked_review_count=locked_cnt,
            failed_before_send_24h=failed_cnt,
            attempts_24h=attempts_24h,
            hold_3s_pct=hold_3s,
            us_geo_pct=us_geo,
            response_rate_pct=resp_rate,
            rpm_usd=rpm_usd,
            ramp_stage=str(eff.get("ramp_stage") or "full"),
            pending_qa_reels=len(page_pending_reels),
            open_client_notes=len(page_open_notes),
            has_priority_client_note=has_prio_note,
        )

        # Build typed exception cards for this page
        red_ex_count = 0
        amber_ex_count = 0

        for br in page_open_breakers:
            red_ex_count += 1
            exceptions.append({
                "id": f"brk_{pk}_{br['channel']}",
                "severity": "red",
                "kind": "breaker_open",
                "page_key": pk,
                "page_name": pname,
                "node_id": node_id,
                "node_label": node_label,
                "node_endpoint": "",
                "title": f"Breaker Open: {br['channel']} ({int(br.get('remaining_sec', 0))}s left)",
                "summary": br.get("last_reason") or br.get("last_error_code") or "Repeated failures tripped page breaker",
                "created_ts": now,
                "created_iso": _now_iso(now),
                "meta": br,
            })

        for r in page_pending_reels:
            amber_ex_count += 1
            pkt = r.get("qa_packet") if isinstance(r.get("qa_packet"), dict) else {}
            exceptions.append({
                "id": f"reel_{r.get('id')}",
                "target_id": str(r.get("id") or ""),
                "severity": "amber",
                "kind": "pending_qa_reel",
                "page_key": pk,
                "page_name": pname,
                "node_id": node_id,
                "node_label": node_label,
                "node_endpoint": "",
                "title": f"Pre-Publish Gate: {r.get('filename')}",
                "summary": str(r.get("qa_gate_reason") or "Waiting for 1-tap human QA approval"),
                "created_ts": _safe_float(r.get("created_at"), now),
                "created_iso": _now_iso(_safe_float(r.get("created_at"), now)),
                "meta": {
                    "item_id": str(r.get("id") or ""),
                    "filename": str(r.get("filename") or ""),
                    "caption": str(r.get("caption") or ""),
                    "scheduled_human": str(r.get("scheduled_human") or ""),
                    "lufs": r.get("lufs") if r.get("lufs") is not None else pkt.get("lufs"),
                    "duration_sec": pkt.get("duration_sec"),
                    "contact_sheet_url": str(pkt.get("contact_sheet_url") or ""),
                    "audio_preview_url": str(pkt.get("audio_preview_url") or ""),
                    "sentinel_passed": pkt.get("sentinel_passed", True),
                    "sentinel_checks": pkt.get("sentinel_checks") or [],
                    "qa_gate_reason": str(r.get("qa_gate_reason") or ""),
                },
            })

        for it in locked_items:
            amber_ex_count += 1
            cid = str(it.get("qa_capture_id") or "")
            iurl = str(it.get("qa_image_url") or "")
            if not iurl:
                cid, iurl = _match_fallback_qa_evidence(
                    recent_evidence,
                    page_key=pk,
                    channel=str(it.get("channel") or ""),
                    actor_name=str(it.get("actor_name") or ""),
                )
            exceptions.append({
                "id": f"lock_{pk}_{it.get('id')}",
                "target_id": str(it.get("id") or ""),
                "severity": "amber",
                "kind": "locked_send",
                "page_key": pk,
                "page_name": pname,
                "node_id": node_id,
                "node_label": node_label,
                "node_endpoint": "",
                "title": f"Locked {it.get('channel')}: {it.get('actor_name')}",
                "summary": str(it.get("reason") or "Unconfirmed send — inspect screenshot before resolving"),
                "created_ts": _safe_float(it.get("updated_ts"), now),
                "created_iso": _now_iso(_safe_float(it.get("updated_ts"), now)),
                "meta": {
                    "item_id": _safe_int(it.get("id")),
                    "channel": str(it.get("channel") or ""),
                    "actor_name": str(it.get("actor_name") or ""),
                    "inbound_text": str(it.get("inbound_text") or ""),
                    "outbound_text": str(it.get("outbound_text") or it.get("draft_text") or ""),
                    "status": str(it.get("status") or ""),
                    "qa_capture_id": cid,
                    "qa_image_url": iurl,
                },
            })

        for nt in page_open_notes:
            cat = str(nt.get("category") or "revision").lower()
            sev = "red" if cat == "priority" else "amber"
            if sev == "red":
                red_ex_count += 1
            else:
                amber_ex_count += 1
            nt_body = str(nt.get("body") or nt.get("text") or "")
            nt_label = str(nt.get("target_label") or nt.get("reel_title") or pname)
            nt_author = str(nt.get("author_name") or nt.get("author") or "Client Team")
            nt_ts = _parse_note_ts(nt.get("created_at"), now)
            exceptions.append({
                "id": f"note_{nt.get('id')}",
                "target_id": str(nt.get("id") or ""),
                "severity": sev,
                "kind": "client_note",
                "page_key": pk,
                "page_name": pname,
                "node_id": node_id,
                "node_label": node_label,
                "node_endpoint": "",
                "title": f"Client Note ({cat.upper()}): {nt_label}",
                "summary": nt_body,
                "created_ts": nt_ts,
                "created_iso": str(nt.get("created_at") if isinstance(nt.get("created_at"), str) else _now_iso(nt_ts)),
                "meta": {
                    "note_id": str(nt.get("id") or ""),
                    "workspace_slug": workspace_slug,
                    "author": nt_author,
                    "category": cat,
                    "reel_title": nt_label,
                    "text": nt_body,
                    "replies": nt.get("replies") or [],
                },
            })

        # Add up to 2 recent replied sends per page into the `spot` audit queue (for 12% spot-checking!)
        spot_added = 0
        for it in replied_items[:3]:
            if spot_added >= 2:
                break
            cid = str(it.get("qa_capture_id") or "")
            iurl = str(it.get("qa_image_url") or "")
            if not iurl:
                cid, iurl = _match_fallback_qa_evidence(
                    recent_evidence,
                    page_key=pk,
                    channel=str(it.get("channel") or ""),
                    actor_name=str(it.get("actor_name") or ""),
                )
            flags_raw = str(it.get("qa_flags_json") or "{}")
            try:
                flags_obj = json.loads(flags_raw) if flags_raw else {}
            except Exception:
                flags_obj = {}
            if flags_obj.get("spot_audited"):
                continue
            spot_added += 1
            exceptions.append({
                "id": f"spot_{pk}_{it.get('id')}",
                "target_id": str(it.get("id") or ""),
                "severity": "spot",
                "kind": "spot_audit",
                "page_key": pk,
                "page_name": pname,
                "node_id": node_id,
                "node_label": node_label,
                "node_endpoint": "",
                "title": f"Spot Audit ({it.get('channel')}): {it.get('actor_name')}",
                "summary": str(it.get("outbound_text") or "")[:140],
                "created_ts": _safe_float(it.get("replied_ts") or it.get("updated_ts"), now),
                "created_iso": _now_iso(_safe_float(it.get("replied_ts") or it.get("updated_ts"), now)),
                "meta": {
                    "item_id": _safe_int(it.get("id")),
                    "channel": str(it.get("channel") or ""),
                    "actor_name": str(it.get("actor_name") or ""),
                    "inbound_text": str(it.get("inbound_text") or ""),
                    "outbound_text": str(it.get("outbound_text") or ""),
                    "qa_capture_id": cid,
                    "qa_image_url": iurl,
                },
            })

        avatar_url = block14_client_portal._avatar_path(pk)
        accounts.append({
            "page_key": pk,
            "page_name": pname,
            "asset_id": aid,
            "node_id": node_id,
            "node_label": node_label,
            "node_endpoint": "",
            "device_type": node_platform.DEVICE_TYPE,
            "avatar_url": avatar_url,
            "mode": str(pg.get("mode") or "exploit"),
            "ramp_stage": str(eff.get("ramp_stage") or "full"),
            "ramp_label": str(eff.get("ramp_label") or "Full Scale"),
            "aqs": aqs,
            "freeze": freeze_state,
            "open_breakers": page_open_breakers,
            "metrics": {
                "views_30d": views_total,
                "reels_scheduled": len(page_scheduled_reels),
                "pending_qa_reels": len(page_pending_reels),
                "replied_total": _safe_int(counts_map.get("replied")),
                "locked_sends": locked_cnt,
                "failed_sends": failed_cnt,
                "hold_3s_pct": hold_3s,
                "us_geo_pct": us_geo,
                "sales_usd": round(sales_usd, 2),
                "rpm_usd": rpm_usd,
            },
            "counts": {
                "red": red_ex_count + (1 if freeze_state["qa_frozen"] else 0),
                "amber": amber_ex_count,
                "pending_qa_reels": len(page_pending_reels),
                "locked_sends": locked_cnt,
                "open_client_notes": len(page_open_notes),
                "open_breakers": len(page_open_breakers),
                "spot_audit": spot_added,
            },
        })

    # Include any workspace-wide / peer-page open Client Portal notes
    local_pks = {a["page_key"] for a in accounts}
    for nt in client_notes:
        if not isinstance(nt, dict) or str(nt.get("status") or "open").lower() == "resolved":
            continue
        npk = _infer_note_page_key(nt)
        if npk and npk in local_pks:
            continue
        cat = str(nt.get("category") or "revision").lower()
        nt_body = str(nt.get("body") or nt.get("text") or "")
        nt_label = str(nt.get("target_label") or nt.get("reel_title") or (npk.title() if npk else "Workspace"))
        nt_author = str(nt.get("author_name") or nt.get("author") or "Client Team")
        nt_ts = _parse_note_ts(nt.get("created_at"), now)
        exceptions.append({
            "id": f"note_{nt.get('id')}",
            "target_id": str(nt.get("id") or ""),
            "severity": "red" if cat == "priority" else "amber",
            "kind": "client_note",
            "page_key": npk or "general",
            "page_name": nt_label,
            "node_id": node_id,
            "node_label": node_label,
            "node_endpoint": "",
            "title": f"Client Note ({cat.upper()}): {nt_label}",
            "summary": nt_body,
            "created_ts": nt_ts,
            "created_iso": str(nt.get("created_at") if isinstance(nt.get("created_at"), str) else _now_iso(nt_ts)),
            "meta": {
                "note_id": str(nt.get("id") or ""),
                "workspace_slug": workspace_slug,
                "author": nt_author,
                "category": cat,
                "reel_title": nt_label,
                "text": nt_body,
                "replies": nt.get("replies") or [],
            },
        })

    return {
        "ok": True,
        "generated_at": round(now, 3),
        "generated_iso": _now_iso(now),
        "node": {
            "node_id": node_id,
            "label": node_label,
            "endpoint": "",
            "device_type": node_platform.DEVICE_TYPE,
            "status": node_status,
            "hw_gates": hw,
            "degraded_reasons": degraded_reasons,
            "emergency_halted": emergency_halted,
        },
        "accounts": accounts,
        "exceptions": exceptions,
        "recent_feedback": load_qa_feedback(limit=25, feedback_file=feedback_file),
    }


def _fetch_peer_qa_snapshot(peer: dict[str, str], *, timeout: float = 8.0) -> dict[str, Any]:
    ep = peer["endpoint"].rstrip("/")
    label = peer.get("label") or ep
    url = f"{ep}/api/v1/qa/peer-snapshot"
    t0 = time.monotonic()
    req = urllib.request.Request(
        url,
        headers={
            "X-QA-Peer-Key": ensure_qa_peer_key(),
            "Accept": "application/json",
        },
    )
    try:
        with peer_http.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            ms = round((time.monotonic() - t0) * 1000, 1)
            if isinstance(data, dict) and data.get("ok"):
                node_obj = dict(data.get("node") or {})
                node_obj["endpoint"] = ep
                node_obj["latency_ms"] = ms
                if not node_obj.get("label"):
                    node_obj["label"] = label
                data["node"] = node_obj
                # Stamp peer endpoint onto accounts & exceptions and rewrite media URLs through local proxy
                for a in data.get("accounts") or []:
                    if isinstance(a, dict):
                        a["node_endpoint"] = ep
                for ex in data.get("exceptions") or []:
                    if isinstance(ex, dict):
                        ex["node_endpoint"] = ep
                        meta = ex.get("meta")
                        if isinstance(meta, dict):
                            for k in ("qa_image_url", "contact_sheet_url", "audio_preview_url"):
                                raw_u = str(meta.get(k) or "")
                                if raw_u.startswith("/api/v1/qa/"):
                                    meta[k] = (
                                        "/api/v1/qa/peer-media?"
                                        + urllib.parse.urlencode({"endpoint": ep, "path": raw_u})
                                    )
                return data
    except Exception as exc:
        ms = round((time.monotonic() - t0) * 1000, 1)
        return {
            "ok": False,
            "error": str(exc)[:180],
            "node": {
                "node_id": re.sub(r"[^a-z0-9_-]+", "_", label.lower())[:24] or "peer",
                "label": label,
                "endpoint": ep,
                "status": "offline",
                "hw_gates": {},
                "degraded_reasons": [f"PEER_OFFLINE: {label} unreachable ({str(exc)[:80]})"],
                "latency_ms": ms,
            },
            "accounts": [],
            "exceptions": [
                {
                    "id": f"peer_off_{re.sub(r'[^a-z0-9]+', '_', ep.lower())[-20:]}",
                    "severity": "red",
                    "kind": "hw_fault",
                    "page_key": "_node",
                    "page_name": label,
                    "node_id": label,
                    "node_label": label,
                    "node_endpoint": ep,
                    "title": f"Peer Node Offline: {label}",
                    "summary": f"Could not reach {ep}/api/v1/qa/peer-snapshot ({str(exc)[:100]})",
                    "created_ts": time.time(),
                    "created_iso": _now_iso(),
                    "meta": {"endpoint": ep},
                }
            ],
            "recent_feedback": [],
        }
    return {"ok": False, "node": {"label": label, "endpoint": ep, "status": "offline"}, "accounts": [], "exceptions": [], "recent_feedback": []}


def merge_qa_snapshots(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge local + peer QA snapshots into a unified, deduplicated, traffic-light-sorted fleet cockpit."""
    now = time.time()
    nodes: list[dict[str, Any]] = []
    seen_nodes: set[str] = set()
    accounts_by_pk: dict[str, dict[str, Any]] = {}
    exceptions_by_id: dict[str, dict[str, Any]] = {}
    feedback_rows: list[dict[str, Any]] = []

    for snap in snapshots:
        if not isinstance(snap, dict):
            continue
        nd = snap.get("node")
        if isinstance(nd, dict):
            nkey = str(nd.get("endpoint") or nd.get("node_id") or nd.get("label") or "")
            if nkey and nkey not in seen_nodes:
                seen_nodes.add(nkey)
                nodes.append(nd)
        for acc in snap.get("accounts") or []:
            if not isinstance(acc, dict):
                continue
            pk = str(acc.get("page_key") or "").strip().lower()
            if pk and pk not in accounts_by_pk:
                accounts_by_pk[pk] = acc
        for ex in snap.get("exceptions") or []:
            if not isinstance(ex, dict):
                continue
            eid = str(ex.get("id") or "")
            if eid and eid not in exceptions_by_id:
                exceptions_by_id[eid] = ex
        for fb in snap.get("recent_feedback") or []:
            if isinstance(fb, dict):
                feedback_rows.append(fb)

    # Re-reconcile cross-node Client Notes counts (notes live on primary Phone #1 even if page is on Phone #2)
    for ex in exceptions_by_id.values():
        if ex.get("kind") == "client_note":
            pk = str(ex.get("page_key") or "").strip().lower()
            acc = accounts_by_pk.get(pk)
            if acc is not None:
                c = acc.setdefault("counts", {})
                # Avoid double-counting if already counted locally
                if ex.get("node_endpoint") != acc.get("node_endpoint"):
                    c["open_client_notes"] = _safe_int(c.get("open_client_notes")) + 1
                    if ex.get("severity") == "red":
                        c["red"] = _safe_int(c.get("red")) + 1
                        acc["aqs"]["traffic_light"] = "red"
                    else:
                        c["amber"] = _safe_int(c.get("amber")) + 1
                        if acc["aqs"].get("traffic_light") == "green":
                            acc["aqs"]["traffic_light"] = "amber"

    tl_rank = {"red": 0, "amber": 1, "green": 2}
    accounts = sorted(
        accounts_by_pk.values(),
        key=lambda a: (
            tl_rank.get(str((a.get("aqs") or {}).get("traffic_light") or "green"), 2),
            _safe_int((a.get("aqs") or {}).get("score"), 100),
            str(a.get("page_key") or ""),
        ),
    )

    sev_rank = {"red": 0, "amber": 1, "spot": 2}
    kind_rank = {
        "hw_fault": 0,
        "breaker_open": 1,
        "client_note": 2,
        "locked_send": 3,
        "pending_qa_reel": 4,
        "spot_audit": 5,
    }
    exceptions = sorted(
        exceptions_by_id.values(),
        key=lambda e: (
            sev_rank.get(str(e.get("severity") or "spot"), 2),
            kind_rank.get(str(e.get("kind") or ""), 9),
            -_safe_float(e.get("created_ts"), 0.0),
        ),
    )

    feedback_rows.sort(key=lambda r: -_safe_float(r.get("ts"), 0.0))
    dedup_fb: list[dict[str, Any]] = []
    seen_fb: set[str] = set()
    for r in feedback_rows:
        fid = str(r.get("id") or "")
        if fid and fid in seen_fb:
            continue
        if fid:
            seen_fb.add(fid)
        dedup_fb.append(r)
        if len(dedup_fb) >= 30:
            break

    red_cnt = sum(1 for a in accounts if (a.get("aqs") or {}).get("traffic_light") == "red")
    amber_cnt = sum(1 for a in accounts if (a.get("aqs") or {}).get("traffic_light") == "amber")
    green_cnt = sum(1 for a in accounts if (a.get("aqs") or {}).get("traffic_light") == "green")
    avg_aqs = (
        round(sum(_safe_int((a.get("aqs") or {}).get("score")) for a in accounts) / len(accounts), 1)
        if accounts
        else 100.0
    )

    summary = {
        "total_accounts": len(accounts),
        "red_count": red_cnt,
        "amber_count": amber_cnt,
        "green_count": green_cnt,
        "fleet_aqs_avg": avg_aqs,
        "pending_qa_reels": sum(1 for e in exceptions if e.get("kind") == "pending_qa_reel"),
        "locked_sends": sum(1 for e in exceptions if e.get("kind") == "locked_send"),
        "open_client_notes": sum(1 for e in exceptions if e.get("kind") == "client_note"),
        "open_breakers": sum(1 for e in exceptions if e.get("kind") == "breaker_open"),
        "hw_faults": sum(1 for e in exceptions if e.get("kind") == "hw_fault"),
        "spot_audit_count": sum(1 for e in exceptions if e.get("kind") == "spot_audit"),
        "nodes_online": sum(1 for n in nodes if n.get("status") == "ok"),
        "nodes_degraded": sum(1 for n in nodes if n.get("status") == "degraded"),
        "nodes_offline": sum(1 for n in nodes if n.get("status") == "offline"),
    }

    return {
        "ok": True,
        "generated_at": round(now, 3),
        "generated_iso": _now_iso(now),
        "summary": summary,
        "nodes": nodes,
        "accounts": accounts,
        "exceptions": exceptions,
        "recent_feedback": dedup_fb,
        "reason_codes": REASON_CODES,
    }


def collect_fleet_qa_dashboard(
    *,
    hw_gates: dict[str, Any] | None = None,
    include_peers: bool = True,
    workspace_slug: str = "rootation",
) -> dict[str, Any]:
    """Collect local + all registered peer phone QA snapshots in parallel."""
    local_snap = collect_local_qa_snapshot(hw_gates=hw_gates, workspace_slug=workspace_slug)
    snaps = [local_snap]
    if include_peers:
        peers = _safe_peer_endpoints()
        if peers:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(peers))) as ex:
                peer_snaps = list(ex.map(_fetch_peer_qa_snapshot, peers))
            snaps.extend(peer_snaps)
    return merge_qa_snapshots(snaps)


def _forward_peer_action(endpoint: str, payload: dict[str, Any], *, timeout: float = 12.0) -> dict[str, Any]:
    ep = str(endpoint or "").strip().rstrip("/")
    if not is_registered_peer_endpoint(ep):
        return {"ok": False, "error": f"Peer endpoint '{ep}' is not a registered fleet node"}
    url = f"{ep}/api/v1/qa/peer-action"
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-QA-Peer-Key": ensure_qa_peer_key(),
        },
    )
    try:
        with peer_http.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
            return json.loads(err_body)
        except Exception:
            return {"ok": False, "error": f"Peer HTTP {exc.code}: {exc.reason}"}
    except Exception as exc:
        return {"ok": False, "error": f"Peer action failed: {str(exc)[:180]}"}


def execute_local_qa_action(
    action: str,
    payload: dict[str, Any],
    *,
    pages_file: Path | None = None,
    sched_file: Path | None = None,
    db_path: Path | None = None,
    feedback_file: Path | None = None,
) -> dict[str, Any]:
    """Execute a QA operator action on this node and record structured feedback."""
    act = str(action or "").strip().lower()
    b = payload if isinstance(payload, dict) else {}
    pk = str(b.get("page_key") or "").strip().lower()
    actor = str(b.get("actor") or "qa_operator").strip()[:60]
    node_id, _ = _node_identity()

    if act == "freeze_page":
        frozen = bool(b.get("frozen", True))
        reason = str(b.get("reason") or ("Frozen from /qa Cockpit" if frozen else "Resumed from /qa Cockpit"))
        res = pages_registry.freeze_page_all_loops(
            pk, frozen=frozen, reason=reason, actor=actor, pages_file=pages_file
        )
        if res.get("ok"):
            append_qa_feedback(
                page_key=pk,
                action="freeze_page" if frozen else "unfreeze_page",
                reason_code="ACCOUNT_FROZEN" if frozen else "ACCOUNT_UNFROZEN",
                target_type="account",
                target_id=pk,
                note=reason,
                actor=actor,
                node_id=node_id,
                feedback_file=feedback_file,
            )
        return res

    if act == "set_loop_pause":
        blk = str(b.get("block") or "all").strip().lower()
        paused = bool(b.get("paused", True))
        reason = str(b.get("reason") or "")
        return pages_registry.set_page_block_pause(
            pk, blk, paused, pages_file=pages_file, reason=reason, actor=actor
        )

    if act == "set_pre_publish_policy":
        raw_val = b.get("require_pre_publish_qa")
        if raw_val not in (True, False, None):
            return {"ok": False, "error": "require_pre_publish_qa must be true, false, or null"}
        pages = pages_registry.load_pages(pages_file)
        target = next((p for p in pages if str(p.get("page_key") or "").lower() == pk), None)
        if target is None:
            return {"ok": False, "error": f"Unknown page_key '{pk}'"}
        target["require_pre_publish_qa"] = raw_val
        target["updated_at"] = time.time()
        pages_registry.save_pages(pages, pages_file)
        return {"ok": True, "page": target}

    if act == "reset_breaker":
        ch = str(b.get("channel") or "all").strip().lower()
        st = pipeline_guardrails.reset_channel_breaker(ch, page_key=pk)
        append_qa_feedback(
            page_key=pk,
            action="reset_breaker",
            reason_code="SPOT_AUDIT_PASS",
            target_type="breaker",
            target_id=f"{pk}:{ch}",
            note=f"Reset {ch} breaker",
            actor=actor,
            node_id=node_id,
            feedback_file=feedback_file,
        )
        return {"ok": True, "breakers": st}

    if act == "approve_reel":
        item_id = str(b.get("item_id") or "").strip()
        edited_cap = b.get("edited_caption")
        res = block7_publisher.approve_scheduled_reel(
            item_id, approved_by=actor, edited_caption=edited_cap, sched_file=sched_file
        )
        if res.get("ok"):
            append_qa_feedback(
                page_key=pk or str((res.get("item") or {}).get("page_key") or ""),
                action="approve_reel",
                reason_code="HOOK_WINNER" if b.get("mark_winner") else "SPOT_AUDIT_PASS",
                target_type="reel",
                target_id=item_id,
                note=str(b.get("note") or "Approved for scheduled publish"),
                actor=actor,
                node_id=node_id,
                extra={"edited_caption": bool(edited_cap)},
                feedback_file=feedback_file,
            )
        return res

    if act == "reject_reel":
        item_id = str(b.get("item_id") or "").strip()
        reason_code = str(b.get("reason_code") or "REEL_HOOK_OFFBRAND").strip().upper()
        note = str(b.get("note") or "").strip()
        demote = bool(b.get("demote_page", True))
        res = block7_publisher.reject_scheduled_reel(
            item_id,
            rejected_by=actor,
            reason_code=reason_code,
            note=note,
            demote_page=demote,
            sched_file=sched_file,
            pages_file=pages_file,
        )
        if res.get("ok"):
            append_qa_feedback(
                page_key=pk or str((res.get("item") or {}).get("page_key") or ""),
                action="reject_reel",
                reason_code=reason_code,
                target_type="reel",
                target_id=item_id,
                note=note,
                actor=actor,
                node_id=node_id,
                extra={"demote_page": demote},
                feedback_file=feedback_file,
            )
        return res

    if act == "resolve_locked":
        item_id_int = _safe_int(b.get("item_id"))
        sub_action = str(b.get("resolution") or "mark_replied").strip().lower()
        if sub_action == "approve_spot":
            ok = engagement_ledger.attach_qa_proof(
                item_id_int,
                qa_flags={"spot_audited": True, "verdict": "pass", "audited_by": actor, "audited_at": time.time()},
                db_path=db_path,
            )
            append_qa_feedback(
                page_key=pk,
                action="spot_audit_pass",
                reason_code="SPOT_AUDIT_PASS",
                target_type="engagement",
                target_id=str(item_id_int),
                note=str(b.get("note") or "Verified clean"),
                actor=actor,
                node_id=node_id,
                feedback_file=feedback_file,
            )
            return {"ok": bool(ok), "item_id": item_id_int, "resolution": "approve_spot"}
        # Map to existing engagement_ledger.operator_item_action
        op_map = {
            "mark_replied": "mark_replied",
            "acknowledge": "mark_replied",
            "lock_never": "lock_never",
            "retry_now": "retry",
            "retry": "retry",
            "skip": "skip",
        }
        mapped = op_map.get(sub_action, "mark_replied")
        res = engagement_ledger.operator_item_action(item_id_int, mapped, db_path=db_path)
        append_qa_feedback(
            page_key=pk,
            action=f"resolve_locked_{mapped}",
            reason_code="SPOT_AUDIT_PASS" if mapped == "mark_replied" else "DM_DUPLICATE_RISK",
            target_type="engagement",
            target_id=str(item_id_int),
            note=str(b.get("note") or f"Resolved locked item -> {mapped}"),
            actor=actor,
            node_id=node_id,
            feedback_file=feedback_file,
        )
        return res if isinstance(res, dict) else {"ok": True}

    if act == "flag_item":
        reason_code = str(b.get("reason_code") or "DM_TONE_FIXED").strip().upper()
        note = str(b.get("note") or "").strip()
        target_type = str(b.get("target_type") or "engagement").strip().lower()
        target_id = str(b.get("target_id") or "").strip()
        if target_type == "engagement" and target_id.isdigit():
            engagement_ledger.attach_qa_proof(
                int(target_id),
                qa_flags={
                    "spot_audited": True,
                    "verdict": "flagged",
                    "reason_code": reason_code,
                    "note": note,
                    "audited_by": actor,
                    "audited_at": time.time(),
                },
                db_path=db_path,
            )
        rec = append_qa_feedback(
            page_key=pk,
            action="flag",
            reason_code=reason_code,
            target_type=target_type,
            target_id=target_id,
            note=note,
            actor=actor,
            node_id=node_id,
            extra={
                "actor_name": str(b.get("actor_name") or ""),
                "inbound_text": str(b.get("inbound_text") or "")[:240],
                "outbound_text": str(b.get("outbound_text") or "")[:240],
            },
            feedback_file=feedback_file,
        )
        return {"ok": True, "feedback": rec}

    if act == "reply_client_note":
        slug = str(b.get("workspace_slug") or "rootation").strip()
        note_id = str(b.get("note_id") or "").strip()
        text = str(b.get("text") or b.get("body") or "").strip()
        mark_resolved = bool(b.get("mark_resolved", True))
        if not note_id:
            return {"ok": False, "error": "note_id is required"}
        res: dict[str, Any] = {"ok": True}
        if text:
            res = block14_client_portal.add_note_reply(
                slug=slug,
                note_id=note_id,
                body=text,
                author_name=str(b.get("reply_author") or "Studio Team"),
                role="studio",
            )
            if not res.get("ok"):
                return res
        if mark_resolved:
            res = block14_client_portal.update_note_status(slug=slug, note_id=note_id, status="resolved")
        if res.get("ok"):
            append_qa_feedback(
                page_key=pk or "general",
                action="reply_client_note",
                reason_code="CLIENT_NOTE_RESOLVED",
                target_type="client_note",
                target_id=note_id,
                note=text or "Marked resolved",
                actor=actor,
                node_id=node_id,
                feedback_file=feedback_file,
            )
        return res

    return {"ok": False, "error": f"Unknown QA action '{act}'"}


def dispatch_qa_action(
    action: str,
    payload: dict[str, Any],
    *,
    pages_file: Path | None = None,
    sched_file: Path | None = None,
    db_path: Path | None = None,
    feedback_file: Path | None = None,
) -> dict[str, Any]:
    """Execute locally if owned by this node (or Client Portal note), else transparently forward to peer node."""
    b = payload if isinstance(payload, dict) else {}
    act = str(action or "").strip().lower()
    target_endpoint = str(b.get("node_endpoint") or "").strip().rstrip("/")
    # Client Portal notes live on the primary portal host unless explicitly targeted at a peer
    if target_endpoint and act != "reply_client_note":
        fwd_payload = dict(b)
        fwd_payload["action"] = act
        fwd_payload.pop("node_endpoint", None)
        return _forward_peer_action(target_endpoint, fwd_payload)

    # Auto-detect if page_key is not local and lives on a peer
    pk = str(b.get("page_key") or "").strip().lower()
    if pk and act not in ("reply_client_note",):
        local_pks = {str(p.get("page_key") or "").lower() for p in pages_registry.load_pages(pages_file)}
        if pk not in local_pks:
            for peer in _safe_peer_endpoints():
                snap = _fetch_peer_qa_snapshot(peer, timeout=5.0)
                peer_pks = {str(a.get("page_key") or "").lower() for a in (snap.get("accounts") or [])}
                if pk in peer_pks:
                    fwd_payload = dict(b)
                    fwd_payload["action"] = act
                    fwd_payload.pop("node_endpoint", None)
                    return _forward_peer_action(peer["endpoint"], fwd_payload)

    return execute_local_qa_action(
        act,
        b,
        pages_file=pages_file,
        sched_file=sched_file,
        db_path=db_path,
        feedback_file=feedback_file,
    )


def fetch_peer_media_bytes(endpoint: str, media_path: str, *, timeout: float = 10.0) -> tuple[bytes, str] | None:
    """SSRF-safe proxy for QA screenshot evidence and 3-frame/5s QA packet assets hosted on a peer node."""
    ep = str(endpoint or "").strip().rstrip("/")
    mp = str(media_path or "").strip()
    if not is_registered_peer_endpoint(ep):
        return None
    if not (mp.startswith("/api/v1/qa/evidence/") or mp.startswith("/api/v1/qa/packet/")):
        return None
    if ".." in mp or "?" in mp:
        return None
    url = f"{ep}{mp}"
    req = urllib.request.Request(url, headers={"X-QA-Peer-Key": ensure_qa_peer_key()})
    try:
        with peer_http.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type") or "application/octet-stream"
            return resp.read(8 * 1024 * 1024), ctype
    except Exception:
        return None


def detect_account_sandbox(
    page_key: str,
    reels: list[dict[str, Any]],
    *,
    min_streak: int = 3,
    max_sandbox_views: int = 5,
    min_hold_3s_pct: float = 12.0,
    auto_freeze: bool = False,
    pages_file: Path | None = None,
) -> dict[str, Any]:
    """Detect Meta distribution sandbox / shadowban stalls (e.g., Marisol 0/0/0v or <12% 3s hold).

    Flags `sandboxed=True` when the most recent `min_streak` (>=3) published Reels either:
      1. ALL have `views <= max_sandbox_views` (default <= 5 views), OR
      2. Have average `hold_3s_pct < min_hold_3s_pct` (default < 12.0%) AND max views < 50.
    When `auto_freeze=True`, pauses `publish` for `page_key` via `pages_registry` to protect trust score.
    """
    pk = str(page_key or "").strip().lower()
    clean = [r for r in (reels or []) if isinstance(r, dict)]
    if len(clean) < min_streak:
        return {
            "page_key": pk,
            "sandboxed": False,
            "reel_count": len(clean),
            "low_view_streak": 0,
            "avg_hold_3s_pct": None,
            "auto_frozen": False,
            "reason": "insufficient_reels",
        }

    window = clean[:min_streak]
    views = [int(r.get("views") or r.get("plays") or 0) for r in window]
    holds = [float(r["hold_3s_pct"]) for r in window if r.get("hold_3s_pct") is not None]
    avg_hold = round(sum(holds) / len(holds), 1) if holds else None

    low_view_streak = 0
    for v in views:
        if v <= max_sandbox_views:
            low_view_streak += 1
        else:
            break

    hit_zero_streak = low_view_streak >= min_streak
    hit_low_hold = (avg_hold is not None) and (avg_hold < float(min_hold_3s_pct)) and (max(views) < 50)
    sandboxed = bool(hit_zero_streak or hit_low_hold)
    reasons: list[str] = []
    if hit_zero_streak:
        reasons.append(f"{low_view_streak} consecutive Reels with <= {max_sandbox_views} views ({views})")
    if hit_low_hold:
        reasons.append(f"avg 3s hold {avg_hold}% < {min_hold_3s_pct}% across last {min_streak} Reels")

    auto_frozen = False
    if sandboxed and auto_freeze and pk:
        try:
            res_pause = pages_registry.set_page_block_pause(
                pk,
                "publish",
                True,
                pages_file=pages_file,
                reason="; ".join(reasons) or "sandbox_detected",
                actor="sandbox_detector",
            )
            auto_frozen = bool(res_pause.get("ok"))
        except Exception:
            auto_frozen = False

    return {
        "page_key": pk,
        "sandboxed": sandboxed,
        "reel_count": len(clean),
        "recent_views": views,
        "low_view_streak": low_view_streak,
        "avg_hold_3s_pct": avg_hold,
        "auto_frozen": auto_frozen,
        "reason": "; ".join(reasons) if reasons else "healthy",
    }
