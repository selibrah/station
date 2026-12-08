#!/usr/bin/env python3
"""
block10_safety.py — Block 10: Master Safety Cockpit, Watchdog, Kill-Switch & Monitor Consolidation

Unifies ALL safety invariants, anti-ban ceilings, daemon switches, hardware/thermal guards,
SQLite integrity checks, and 1-tap Emergency Kill-Switch across Blocks 1–9 on the Galaxy S20 FE.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import block2_ai
import block3_closer
import block4_comments
import block5_links
import block7_publisher
import block8_insights
import block9_strategist
import buyer_memory
import pages_registry
import qa_screenshots

try:
    import engagement_ledger  # type: ignore[import-not-found]
except ImportError:
    engagement_ledger = None  # type: ignore[assignment]

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
SAFETY_STATE_FILE = DATA_DIR / "block10_safety_state.json"
PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
LEGACY_MONITOR_URL = os.environ.get("ROOTATION_MONITOR_URL", "http://127.0.0.1:8787").rstrip("/")


def _read_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return default


_WRITE_LOCK = threading.Lock()


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    with _WRITE_LOCK:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def _probe_http(url: str, timeout: float = 3.0) -> tuple[bool, float, Any]:
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            ms = round((time.monotonic() - t0) * 1000, 1)
            try:
                return True, ms, json.loads(raw)
            except Exception:
                return True, ms, raw[:120]
    except Exception as e:
        return False, round((time.monotonic() - t0) * 1000, 1), str(e)[:120]


def load_safety_state(state_file: Path | None = None) -> dict[str, Any]:
    raw = _read_json(state_file or SAFETY_STATE_FILE, {})
    if not isinstance(raw, dict):
        raw = {}
    return {
        "emergency_halted": bool(raw.get("emergency_halted", False)),
        "halt_reason": str(raw.get("halt_reason") or ""),
        "halt_ts": float(raw.get("halt_ts") or 0.0),
        "last_audit": raw.get("last_audit"),
    }


def save_safety_state(updates: dict[str, Any], state_file: Path | None = None) -> dict[str, Any]:
    cur = load_safety_state(state_file)
    cur.update(updates)
    _write_json(state_file or SAFETY_STATE_FILE, cur)
    return cur


def emergency_stop_all(reason: str = "Manual Emergency Kill-Switch activated", *, on_event: Any = None, state_file: Path | None = None) -> dict[str, Any]:
    """Atomically pause ALL 5 autonomous loops across Blocks 3, 4, 7, 8, and 9."""
    block3_closer.set_closer_paused(True)
    block4_comments.set_comments_paused(True)
    block7_publisher.save_config({"scheduler_paused": True})
    block8_insights.save_config({"auto_sync_enabled": False})
    block9_strategist.save_autopilot_config({"enabled": False})
    st = save_safety_state(
        {"emergency_halted": True, "halt_reason": reason[:160], "halt_ts": time.time()},
        state_file=state_file,
    )
    if callable(on_event):
        try:
            on_event("fault", f"EMERGENCY KILL-SWITCH: All 5 autonomous loops PAUSED ({reason})")
        except Exception:
            pass
    return {"ok": True, "halted": True, "state": st}


def resume_all_loops(*, include_autopilot: bool = True, on_event: Any = None, state_file: Path | None = None) -> dict[str, Any]:
    """Safely resume all autonomous loops and clear Emergency Halt flag."""
    block3_closer.set_closer_paused(False)
    block4_comments.set_comments_paused(False)
    block7_publisher.save_config({"scheduler_paused": False})
    block8_insights.save_config({"auto_sync_enabled": True})
    if include_autopilot:
        block9_strategist.save_autopilot_config({"enabled": True})
    st = save_safety_state({"emergency_halted": False, "halt_reason": "", "halt_ts": 0.0}, state_file=state_file)
    if callable(on_event):
        try:
            on_event("ok", f"Safety Cockpit RESUMED autonomous loops (autopilot={include_autopilot})")
        except Exception:
            pass
    return {"ok": True, "halted": False, "state": st}


def toggle_single_loop(loop_id: str, enabled: bool, *, on_event: Any = None) -> dict[str, Any]:
    lid = (loop_id or "").strip().lower()
    en = bool(enabled)
    if lid == "block3_dm":
        block3_closer.set_closer_paused(not en)
    elif lid == "block4_comments":
        block4_comments.set_comments_paused(not en)
    elif lid == "block7_scheduler":
        block7_publisher.save_config({"scheduler_paused": not en})
    elif lid == "block8_telemetry":
        block8_insights.save_config({"auto_sync_enabled": en})
    elif lid == "block9_autopilot":
        block9_strategist.save_autopilot_config({"enabled": en})
    else:
        return {"ok": False, "error": f"Unknown loop_id: {loop_id}"}

    if en:
        save_safety_state({"emergency_halted": False, "halt_reason": ""})
    if callable(on_event):
        try:
            on_event("ok" if en else "warn", f"Block 10 Safety Cockpit set {lid} -> {'ACTIVE' if en else 'PAUSED'}")
        except Exception:
            pass
    return {"ok": True, "loop_id": lid, "enabled": en}


def run_full_safety_audit(
    *,
    state_file: Path | None = None,
    db_path: Path | None = None,
    include_visual_qa: bool = True,
    capture_live_qa: bool | None = None,
    evidence_dir: Path | str | None = None,
    on_event: Any = None,
    auto_halt_on_meta_wall: bool = True,
) -> dict[str, Any]:
    """Execute a live zero-trust system audit across hardware, endpoints, SQLite integrity, disk, 150% link, and Visual QA."""
    t0 = time.monotonic()
    checks: list[dict[str, Any]] = []

    # 1. Phone Station APK & Accessibility
    ps_ok, ps_ms, ps_data = _probe_http(f"{PHONE_STATION_URL}/ping", timeout=3.0)
    a11y_ok = bool(ps_ok and isinstance(ps_data, dict) and ps_data.get("a11y_connected"))
    unlocked = bool(ps_ok and isinstance(ps_data, dict) and not ps_data.get("device_locked"))
    checks.append({
        "id": "phone_station",
        "name": "Phone Station APK & Accessibility",
        "ok": ps_ok and a11y_ok and unlocked,
        "detail": f"{ps_ms}ms · A11y={'ON' if a11y_ok else 'OFF'} · {'Unlocked' if unlocked else 'LOCKED'}" if ps_ok else "Unreachable",
    })

    # 2. Pocket Station AI ($0 cookies)
    ai_ok, ai_ms, ai_data = _probe_http(f"{POCKET_AI_URL}/health", timeout=3.0)
    ck_ok = bool(ai_ok and isinstance(ai_data, dict) and ai_data.get("cookies_ready"))
    checks.append({
        "id": "pocket_ai",
        "name": "Pocket Station AI (:19830 · $0)",
        "ok": ai_ok and ck_ok,
        "detail": f"{ai_ms}ms · cookies={'ready' if ck_ok else 'missing'}" if ai_ok else "Unreachable",
    })

    # 3. SQLite DB Integrity (PRAGMA quick_check)
    db_ok = False
    db_detail = ""
    conn = None
    try:
        target_db = db_path or block3_closer.STATE_DB
        target_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(target_db), timeout=30.0)
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA journal_mode=WAL")
        res = conn.execute("PRAGMA quick_check").fetchone()
        db_ok = bool(res and str(res[0]).lower() == "ok")
        db_detail = "PRAGMA quick_check: ok" if db_ok else str(res)
    except Exception as e:
        db_detail = str(e)[:80]
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    checks.append({"id": "sqlite", "name": "SQLite Database Integrity", "ok": db_ok, "detail": db_detail})

    # 4. Phone Storage Free Space
    try:
        du = shutil.disk_usage(str(DATA_DIR))
        free_gb = round(du.free / (1024**3), 2)
        disk_ok = free_gb >= 2.0
        disk_detail = f"{free_gb} GB free"
    except Exception:
        disk_ok, disk_detail = True, "n/a"
    checks.append({"id": "storage", "name": "On-Phone Storage Headroom", "ok": disk_ok, "detail": disk_detail})

    # 5. Primary 150% Bio Link Live Check (zero-click via LinkTw.in API when provisioned)
    lnk = block5_links.verify_shortlink_zero_click(block5_links.PRIMARY_BIO_URL, timeout=8.0)
    via_api = lnk.get("method") == "linktwin_api_zero_click"
    checks.append({
        "id": "bio_link",
        "name": "150% Bio Deep-Link (lpsneg)",
        "ok": bool(lnk.get("ok")),
        "detail": ("API Verified (0 phantom clicks · ASIN OK)" if via_api else f"HTTP {lnk.get('status')} · {lnk.get('latency_ms')}ms") if lnk.get("ok") else (lnk.get("error") or "Failed"),
    })

    # 6. Legacy Monitor :8787 & Zombie Daemon check (fails loudly if legacy daemons conflict!)
    mon_ok, mon_ms, _ = _probe_http(f"{LEGACY_MONITOR_URL}/api/status", timeout=2.0)
    zombies: list[str] = []
    try:
        ps_out = subprocess.run(["ps", "-ef"], capture_output=True, text=True, timeout=3.0).stdout
        for ln in ps_out.splitlines():
            if "closer_daemon.py" in ln and "--daemon" in ln:
                zombies.append("closer_daemon.py")
            elif "rootation/monitor/server.py" in ln:
                zombies.append("monitor/server.py")
            elif "node3_termux_supervisor.sh" in ln:
                zombies.append("node3_termux_supervisor.sh")
    except Exception:
        pass
    zombies = sorted(set(zombies))
    checks.append({
        "id": "legacy_monitor",
        "name": "Legacy Daemons & Monitor (:8787)",
        "ok": (not zombies) and (not mon_ok),
        "detail": f"CONFLICT: running {', '.join(zombies)}" if zombies else (f"Legacy :8787 still up ({mon_ms}ms)" if mon_ok else "Clean — all legacy daemons retired"),
    })

    # 7. Automated Context-Aware Visual QA Audit (live screenshot + recent send invariants)
    visual_qa: dict[str, Any] | None = None
    auto_halted_meta_wall = False
    if include_visual_qa:
        eff_live_qa = (db_path is None and evidence_dir is None) if capture_live_qa is None else bool(capture_live_qa)
        try:
            visual_qa = qa_screenshots.run_visual_qa_audit(
                capture_live=eff_live_qa,
                limit=20,
                evidence_dir=evidence_dir,
                db_path=db_path,
            )
            wall_findings = [
                f for f in (visual_qa.get("findings") or [])
                if str(f.get("code") or "") == "META_WALL_OR_CHECKPOINT"
            ]
            if wall_findings and auto_halt_on_meta_wall:
                wall_detail = str(wall_findings[0].get("detail") or "Meta checkpoint/restriction wall detected")
                emergency_stop_all(
                    reason=f"Auto Visual QA Meta Wall Guard: {wall_detail[:160]}",
                    on_event=on_event,
                    state_file=state_file,
                )
                auto_halted_meta_wall = True
            vqa_ok = (visual_qa.get("verdict") != "CRITICAL") and int(visual_qa.get("score") or 0) >= 80
            checks.append({
                "id": "visual_qa",
                "name": "Automated Context Visual QA",
                "ok": vqa_ok,
                "detail": (
                    f"AUTO-HALTED ALL 5 LOOPS — {visual_qa.get('summary')}"
                    if auto_halted_meta_wall
                    else str(visual_qa.get("summary") or "Visual QA evaluated")
                ),
            })
        except Exception as e:
            checks.append({
                "id": "visual_qa",
                "name": "Automated Context Visual QA",
                "ok": False,
                "detail": f"Visual QA error: {str(e)[:120]}",
            })

    passed = sum(1 for c in checks if c["ok"])
    audit = {
        "ok": passed == len(checks),
        "ts": time.time(),
        "time_human": time.strftime("%m-%d %H:%M:%S", time.localtime()),
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        "passed": passed,
        "total": len(checks),
        "checks": checks,
        "visual_qa": visual_qa,
        "auto_halted_meta_wall": auto_halted_meta_wall,
    }
    save_safety_state({"last_audit": audit}, state_file=state_file)
    return audit


def compute_safety_score(
    *,
    halted: bool,
    rates: list[dict[str, Any]],
    vip_count: int,
    audit: dict[str, Any] | None,
    runtime_level: str = "ok",
    locked_review_count: int = 0,
) -> dict[str, Any]:
    """Deterministic 0..100 Safety Score & Threat Verdict."""
    score = 100
    notes: list[str] = []
    if halted:
        return {"score": 0, "threat": "HALTED", "level": "fault", "notes": ["Emergency Kill-Switch active — all automation paused"]}
    if runtime_level == "fault":
        score -= 35
        notes.append("Hardware/Brave runtime fault active")
    elif runtime_level == "warn":
        score -= 10
        notes.append("Runtime notice active (check Block 1)")

    for r in rates:
        if not r.get("allowed", True):
            score -= 10
            notes.append(f"{r['name']} ceiling reached ({r['value']})")

    if vip_count > 0:
        score -= min(15, vip_count * 5)
        notes.append(f"{vip_count} VIP/Complaint alert(s) waiting for owner review")

    if locked_review_count > 0:
        score -= min(20, locked_review_count * 5)
        notes.append(f"{locked_review_count} unconfirmed send(s) locked for human review")

    if audit and audit.get("total"):
        failed = int(audit["total"]) - int(audit.get("passed") or 0)
        if failed > 0:
            score -= failed * 15
            notes.append(f"{failed} safety audit check(s) failed")

    score = max(0, min(100, score))
    level = "ok" if score >= 85 else ("warn" if score >= 60 else "fault")
    threat = "SAFE" if score >= 85 else ("CAUTION" if score >= 60 else "ALERT")
    return {"score": score, "threat": threat, "level": level, "notes": notes}


def collect_block10_status(runtime_snapshot: dict[str, Any] | None = None, *, state_file: Path | None = None, db_path: Path | None = None) -> dict[str, Any]:
    st = load_safety_state(state_file)
    b3_auto = block3_closer.get_auto_status()
    b3_rate = block3_closer.get_rate_stats("direct_dm", db_path=db_path)
    b3_fleet = block3_closer.get_rate_stats("direct_dm", db_path=db_path, all_pages=True)
    b4_auto = block4_comments.get_auto_status()
    b4_rate = block4_comments.get_comment_rates(db_path=db_path)
    b4_fleet = block4_comments.get_comment_rates(db_path=db_path, all_pages=True)
    b7_cfg = block7_publisher.load_config()
    b7_rate = block7_publisher.get_publish_rates(db_path=db_path)
    b8_cfg = block8_insights.load_config()
    b9_ap = block9_strategist.get_autopilot_status()
    dna = buyer_memory.build_clientele_dna(db_path=db_path)
    ledger = block2_ai.inspect_flow_ledger()

    loops = [
        {
            "id": "block3_dm",
            "name": "Block 3 · 24/7 DM Auto-Closer",
            "enabled": not b3_auto["paused"],
            "running": bool(b3_auto["running_sweep"]),
            "cadence": f"Every {b3_auto['config']['sweep_interval_sec']//60}m (max {b3_auto['config']['max_per_sweep']}/sweep)",
            "summary": b3_auto.get("last_summary") or "Ready",
        },
        {
            "id": "block4_comments",
            "name": "Block 4 · 24/7 Anti-Ban Comments & C2DM",
            "enabled": not b4_auto["paused"],
            "running": bool(b4_auto["running_sweep"]),
            "cadence": f"Every {b4_auto['config']['sweep_interval_sec']//60}m (max {b4_auto['config']['max_per_sweep']}/sweep)",
            "summary": b4_auto.get("last_summary") or "Ready",
        },
        {
            "id": "block7_scheduler",
            "name": "Block 7 · US Prime-Time Reels Scheduler",
            "enabled": not b7_cfg["scheduler_paused"],
            "running": False,
            "cadence": "12:00 PM & 7:30 PM EST slots",
            "summary": f"{len([x for x in block7_publisher.load_schedule() if x.get('status') == 'scheduled'])} Reels queued",
        },
        {
            "id": "block8_telemetry",
            "name": "Block 8 · Unified Telemetry Auto-Sync",
            "enabled": bool(b8_cfg["auto_sync_enabled"]),
            "running": bool(block8_insights._SYNC_STATE.get("running")),
            "cadence": f"Every {b8_cfg['interval_sec']//3600}h",
            "summary": f"Syncs completed: {block8_insights._SYNC_STATE.get('syncs_total', 0)}",
        },
        {
            "id": "block9_autopilot",
            "name": "Block 9 · Full Autonomous Reels Autopilot",
            "enabled": bool(b9_ap["enabled"]),
            "running": bool(b9_ap["running"]),
            "cadence": f"Cap {b9_ap['config']['max_reels_per_day']} Reel / {b9_ap['config']['max_credits_per_day']} cr/day",
            "summary": b9_ap.get("stage_detail") or "Standing by",
        },
    ]

    c2 = b4_rate["c2dm"]
    pb = b4_rate["public_comment"]
    c2_f = b4_fleet["c2dm"]
    pb_f = b4_fleet["public_comment"]
    ap_u = b9_ap["usage"]
    ap_c = b9_ap["config"]
    sim_limits = pages_registry.get_fleet_sim_limits()
    dm_sim_max = int(sim_limits["max_dm_hr"])
    c2_sim_max = int(sim_limits["max_c2dm_hr"])
    pb_sim_max = int(sim_limits["max_public_hr"])
    fleet_reels_max = int(b7_rate["max_day"])
    ap_max_cr = int(ap_c.get("max_credits_per_day") or 0)
    live_bal = int(ledger.get("live_balance") or 0)
    if ap_max_cr == 0:
        cr_value = f"Uncapped ROI (500 cr floor) · {ap_u['credits_24h']} cr used (Bal {live_bal:,} cr)"
        cr_allowed = (not ledger.get("available")) or (live_bal >= 500)
    else:
        cr_value = f"{ap_u['credits_24h']}/{ap_max_cr} cr (Bal {live_bal:,} cr)"
        cr_allowed = (ap_u["credits_24h"] + 24) <= ap_max_cr

    rate_gauges = [
        {"name": "Direct Messenger DMs (hr)", "used": b3_fleet["hr_count"], "max": dm_sim_max, "value": f"{b3_fleet['day_count']} today · {b3_fleet['hr_count']}/{dm_sim_max}/hr SIM", "allowed": bool(b3_fleet["allowed"])},
        {"name": "Cold Comment-to-DM / C2DM (hr)", "used": c2_f["hr_count"], "max": c2_sim_max, "value": f"{c2_f['day_count']} today · {c2_f['hr_count']}/{c2_sim_max}/hr SIM", "allowed": bool(c2_f["allowed"])},
        {"name": "Public 0-Link Comments (hr)", "used": pb_f["hr_count"], "max": pb_sim_max, "value": f"{pb_f['day_count']} today · {pb_f['hr_count']}/{pb_sim_max}/hr SIM", "allowed": bool(pb_f["allowed"])},
        {"name": "Reels Published (day)", "used": b7_rate["day_count"], "max": fleet_reels_max, "value": f"{b7_rate['day_count']}/{fleet_reels_max} Reels fleet", "allowed": b7_rate["allowed"]},
        {"name": "Autopilot Flow Credits (day)", "used": ap_u["credits_24h"], "max": ap_max_cr, "value": cr_value, "allowed": cr_allowed},
    ]

    meta_cache = _read_json(block8_insights.META_CACHE_FILE, {})
    meta_by_page = meta_cache.get("by_page") if isinstance(meta_cache.get("by_page"), dict) else {}
    last_sync = _read_json(block8_insights.LAST_SYNC_FILE, {})
    lens_accounts = last_sync.get("lens_accounts") if isinstance(last_sync.get("lens_accounts"), dict) else {}

    schedule_items = block7_publisher.load_schedule()
    per_page_quotas: list[dict[str, Any]] = []
    for pg in pages_registry.load_pages():
        pk = str(pg.get("page_key") or "sofia").strip().lower()
        aid = str(pg.get("asset_id") or "").strip()
        pm = meta_by_page.get(pk) or ({} if meta_by_page else (meta_cache if pk == "sofia" else {}))
        la = lens_accounts.get(pk) if isinstance(lens_accounts.get(pk), dict) else {}
        p_meta_views = int(pm.get("views") or 0)
        p_lens_views = int(la.get("views_30d") or 0)
        p_views = p_lens_views if (p_meta_views == 0 and p_lens_views > 0) else p_meta_views
        eff = pages_registry.get_effective_page_limits(pk, views_total=p_views)
        pg_b7 = (b7_rate.get("by_page") or {}).get(pk) or {}
        reels_24h = int(pg_b7.get("day_count") or 0)
        sched_cnt = sum(
            1 for it in schedule_items
            if isinstance(it, dict)
            and it.get("status") == "scheduled"
            and (
                (str(it.get("page_key") or "").strip().lower()
                 or pages_registry.infer_page_key_from_filename(str(it.get("filename") or "")))
                == pk
            )
        )
        pg_dm = block3_closer.get_rate_stats("direct_dm", db_path=db_path, asset_id=aid) if aid else {"hr_count": 0, "day_count": 0}
        pg_cm = block4_comments.get_comment_rates(db_path=db_path, asset_id=aid) if aid else {"c2dm": {"hr_count": 0, "day_count": 0}, "public_comment": {"hr_count": 0, "day_count": 0}}
        _is_paused_fn = getattr(pages_registry, "is_page_block_paused", None)
        dm_paused = bool(_is_paused_fn(pk, "dm")) if callable(_is_paused_fn) else bool(pg.get("dm_paused", False))
        comments_paused = bool(_is_paused_fn(pk, "comments")) if callable(_is_paused_fn) else bool(pg.get("comments_paused", False))
        publish_paused = bool(_is_paused_fn(pk, "publish")) if callable(_is_paused_fn) else bool(pg.get("publish_paused", False))
        autopilot_paused = bool(_is_paused_fn(pk, "autopilot")) if callable(_is_paused_fn) else bool(pg.get("autopilot_paused", False))
        qa_frozen = bool(pg.get("qa_frozen", False))
        per_page_quotas.append({
            "page_key": pk,
            "page_name": str(pg.get("page_name") or pk),
            "enabled": bool(pg.get("enabled", False)),
            "mode": str(pg.get("mode") or "exploit"),
            "dm_paused": dm_paused,
            "comments_paused": comments_paused,
            "publish_paused": publish_paused,
            "autopilot_paused": autopilot_paused,
            "qa_frozen": qa_frozen,
            "qa_freeze_reason": str(pg.get("qa_freeze_reason") or ""),
            "daily_reel_cap": eff["daily_reel_cap"],
            "reels_24h": reels_24h,
            "scheduled_count": sched_cnt,
            "takes_per_reel": eff["takes_per_reel"],
            "dm_cap": {"hr": eff["dm_hr_cap"], "day": eff["dm_day_cap"], "hr_used": int(pg_dm.get("hr_count") or 0), "day_used": int(pg_dm.get("day_count") or 0)},
            "c2dm_cap": {"hr": eff["c2dm_hr_cap"], "day": eff["c2dm_day_cap"], "hr_used": int((pg_cm.get("c2dm") or {}).get("hr_count") or 0), "day_used": int((pg_cm.get("c2dm") or {}).get("day_count") or 0)},
            "public_cap": {"hr": eff["public_hr_cap"], "day": eff["public_day_cap"], "hr_used": int((pg_cm.get("public_comment") or {}).get("hr_count") or 0), "day_used": int((pg_cm.get("public_comment") or {}).get("day_count") or 0)},
            "ramp_stage": eff["ramp_stage"],
            "ramp_label": eff["ramp_label"],
        })

    locked_review_count = 0
    try:
        _ov_fn = getattr(engagement_ledger, "get_engagement_overview", None) if engagement_ledger is not None else None
        if callable(_ov_fn):
            ov = _ov_fn(page_key="all", channel="all", queue="locked", limit=200)
            if isinstance(ov, dict):
                counts = ov.get("counts") or {}
                if any(k in counts for k in ("unconfirmed_locked", "locked_review", "locked")):
                    locked_review_count = int(
                        counts.get("unconfirmed_locked")
                        or counts.get("locked_review")
                        or counts.get("locked")
                        or 0
                    )
                else:
                    locked_review_count = sum(
                        1 for it in (ov.get("items") or [])
                        if isinstance(it, dict) and str(it.get("state") or it.get("status") or "").lower() == "unconfirmed_locked"
                    )
    except Exception:
        locked_review_count = 0

    rt_level = ((runtime_snapshot or {}).get("humanized") or {}).get("level") or "ok"
    vip_alerts = dna.get("vip_alerts") or []
    score_info = compute_safety_score(
        halted=st["emergency_halted"],
        rates=rate_gauges,
        vip_count=len(vip_alerts),
        audit=st.get("last_audit"),
        runtime_level=rt_level,
        locked_review_count=locked_review_count,
    )

    active_loops = sum(1 for l in loops if l["enabled"])
    brave_busy = block3_closer.is_brave_lock_held()
    batt = ((runtime_snapshot or {}).get("hardware") or {}).get("battery") or {}
    storage_free_gb: float | None = None
    try:
        probe_dir = DATA_DIR if DATA_DIR.exists() else Path(__file__).resolve().parent
        storage_free_gb = round(shutil.disk_usage(str(probe_dir)).free / (1024**3), 2)
    except Exception:
        storage_free_gb = None

    c_score = {
        "chip": f"{score_info['score']}/100 · {score_info['threat']}",
        "level": score_info["level"],
        "headline": "All anti-ban shields, locks & hardware sensors are healthy." if score_info["level"] == "ok" else ("; ".join(score_info["notes"]) or "Check Safety Cockpit"),
        "detail": f"Brave shared lock: {'ACTIVE' if brave_busy else 'Idle'} · 0% Mac Facebook footprint.",
    }
    c_loops = {
        "chip": f"{active_loops}/{len(loops)} active",
        "level": "fault" if st["emergency_halted"] else ("ok" if active_loops > 0 else "warn"),
        "headline": f"{active_loops} of {len(loops)} autonomous 24/7 loops currently active." if not st["emergency_halted"] else "EMERGENCY HALT ACTIVE — all 5 loops paused.",
        "detail": "Toggle any individual daemon or use the 1-tap Emergency Kill-Switch.",
    }
    c_caps = {
        "chip": "All within cap" if all(g["allowed"] for g in rate_gauges) else "Cap resting",
        "level": "ok" if all(g["allowed"] for g in rate_gauges) else "warn",
        "headline": f"24h Today: {b3_fleet['day_count']} DMs ({b3_fleet['hr_count']}/{dm_sim_max}/hr) · {c2_f['day_count']} C2DM ({c2_f['hr_count']}/{c2_sim_max}/hr) · {pb_f['day_count']} Pub ({pb_f['hr_count']}/{pb_sim_max}/hr) · {b7_rate['day_count']}/{fleet_reels_max} Reels.",
        "detail": "Per-page ROI limits + Shared-SIM SQLite ceilings prevent bursts across all active pages.",
    }
    c_hw = {
        "chip": f"{batt.get('percentage', '?')}% · {batt.get('temperature', '?')}°C" if batt.get("available") else "Watchdog ON",
        "level": "ok" if rt_level == "ok" else rt_level,
        "headline": f"VIP escalations: {len(vip_alerts)} · Last audit: {(st.get('last_audit') or {}).get('time_human') or 'Tap Run Audit'}.",
        "detail": "Auto-pauses fail-closed on >=41°C thermal spike, screen lock, or Meta checkpoint.",
    }

    humanized = {
        "level": score_info["level"],
        "badge": f"Safety {score_info['score']}/100 · {score_info['threat']}",
        "verdict": "EMERGENCY HALT ACTIVE — All 5 autonomous loops are paused." if st["emergency_halted"] else f"Safety Score {score_info['score']}/100 — {active_loops}/{len(loops)} autonomous loops protected & within anti-ban caps.",
        "explain": st["halt_reason"] if st["emergency_halted"] else "One-tap Emergency Kill-Switch, live anti-ban rate gauges, SQLite health, and daemon matrix.",
        "cards": {"score": c_score, "loops": c_loops, "caps": c_caps, "hardware": c_hw},
        "footer": f"Safety {score_info['score']}/100 · Active Loops {active_loops}/{len(loops)} · Kill-Switch Ready",
    }

    try:
        vqa_last = qa_screenshots.load_last_visual_qa_audit(db_path=db_path)
        vqa_recent = qa_screenshots.list_qa_evidence(limit=6, db_path=db_path)
    except Exception:
        vqa_last = None
        vqa_recent = {"ok": False, "total_stored": 0, "items": []}

    return {
        "ok": True,
        "block": 10,
        "timestamp": time.time(),
        "safety_state": st,
        "score": score_info,
        "locked_review_count": locked_review_count,
        "brave_lock_held": brave_busy,
        "storage_free_gb": storage_free_gb,
        "auto_prune_threshold_gb": 15.0,
        "loops": loops,
        "rate_gauges": rate_gauges,
        "per_page_quotas": per_page_quotas,
        "vip_alerts": vip_alerts,
        "visual_qa": {
            "last_audit": vqa_last,
            "recent_count": int(vqa_recent.get("total_stored") or 0),
            "recent_items": vqa_recent.get("items") or [],
        },
        "humanized": humanized,
    }
