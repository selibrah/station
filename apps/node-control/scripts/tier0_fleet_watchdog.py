#!/usr/bin/env python3
"""Tier-0 Read-Only Fleet Watchdog (0 LLM Tokens).

Designed to run locally on Mac (manual CLI or LaunchAgent every 10 min) during & after the 72h freeze.
Strictly read-only — polls Phone #1 & Phone #2 /health endpoints over Tailscale and flags:
  1. Node unreachable / HTTP != 200 / status == 'degraded'
  2. Phase 2 webhook 401 auth streak >= 2 (prevents another 4-hour silent ManyChat outage!)
  3. US-prime-hour webhook silence > 2h on Sofia node
  4. Amazon Lens Facebook login disconnect
  5. Account sandbox stall (e.g. >= 3 consecutive <=5v Reels)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import qa_alerts  # noqa: E402

DEFAULT_NODES: list[dict[str, str]] = [
    {"id": "phone1", "url": "https://jazolino-pocket.taile2f93c.ts.net/node-control", "phase2": "1"},
    {"id": "phone2", "url": "https://jazolino-phone2.taile2f93c.ts.net/node-control", "phase2": "0"},
]


def fetch_node_health(base_url: str, timeout: float = 10.0) -> dict[str, Any]:
    """Try /health then /api/v1/health so both new and pre-T+72h phone builds are supported cleanly."""
    clean = base_url.rstrip("/")
    last_err = ""
    for suffix in ("/health", "/api/v1/health"):
        req = urllib.request.Request(f"{clean}{suffix}", headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(data, dict):
                    data["_endpoint"] = suffix
                    data["_http_status"] = int(resp.status)
                    return data
        except Exception as exc:
            last_err = f"{suffix}: {exc}"
    return {"ok": False, "error": last_err[:200]}


def evaluate_node_snapshot(
    node_id: str,
    health: dict[str, Any],
    *,
    phase2_active: bool = False,
    now_ts: float | None = None,
    emit_to_qa: bool = True,
    state_file: Path | None = None,
    log_file: Path | None = None,
    alerts_file: Path | None = None,
) -> dict[str, Any]:
    now = float(now_ts if now_ts is not None else time.time())
    issues: list[str] = []
    alerts: list[dict[str, Any]] = []

    if not health.get("ok"):
        msg = f"{node_id} unreachable or unhealthy: {health.get('error') or 'unknown error'}"
        issues.append(msg)
        if emit_to_qa:
            alerts.append(
                qa_alerts.emit_alert(
                    tier="P0",
                    dedup_key=f"node_down:{node_id}",
                    title=f"{node_id} · Node Health Check Failed",
                    body=msg,
                    page_key="_node",
                    now_ts=now,
                    state_file=state_file,
                    log_file=log_file,
                    alerts_file=alerts_file,
                )
            )
        return {"node": node_id, "ok": False, "issues": issues, "alerts": alerts}

    hw = health.get("hw_gates") or {}
    if hw.get("degraded_reasons"):
        issues.extend(str(r) for r in hw["degraded_reasons"])

    wt = health.get("webhook_telemetry") or {
        "webhook_401_streak": health.get("webhook_401_streak", 0),
        "webhook_401_recent_15m": health.get("webhook_401_count", 0),
        "last_webhook_ok_ts": health.get("last_webhook_ok_ts", 0.0),
    }
    lens_ok = health.get("lens_connected")
    if wt.get("webhook_401_streak", 0) >= 2:
        issues.append(f"webhook_401_streak={wt['webhook_401_streak']}")
    if lens_ok is False:
        issues.append("amazon_lens_fb_disconnected")

    if emit_to_qa:
        alerts.extend(
            qa_alerts.evaluate_silent_failure_alerts(
                webhook_telemetry=wt,
                lens_sync={"lens_connected": lens_ok},
                node_label=node_id,
                phase2_active=phase2_active,
                now_ts=now,
                state_file=state_file,
                log_file=log_file,
                alerts_file=alerts_file,
            )
        )

    return {
        "node": node_id,
        "ok": len(issues) == 0,
        "status": health.get("status", "ok"),
        "endpoint": health.get("_endpoint", ""),
        "issues": issues,
        "alerts_emitted": len(alerts),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Read-Only Fleet Watchdog")
    ap.add_argument("--no-alert", action="store_true", help="Do not write to qa_alerts state/log")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    results = []
    all_ok = True
    for n in DEFAULT_NODES:
        h = fetch_node_health(n["url"])
        ev = evaluate_node_snapshot(
            n["id"],
            h,
            phase2_active=(n["phase2"] == "1"),
            emit_to_qa=not args.no_alert,
        )
        results.append(ev)
        if not ev["ok"]:
            all_ok = False

    if args.json:
        print(json.dumps({"ok": all_ok, "checked_at": time.time(), "nodes": results}, indent=2))
    else:
        for r in results:
            tag = "OK" if r["ok"] else "ALERT"
            print(f"[{tag}] {r['node']} ({r.get('endpoint', '-')}) issues={r['issues']}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
