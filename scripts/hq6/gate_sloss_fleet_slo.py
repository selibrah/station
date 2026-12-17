#!/usr/bin/env python3
"""gate_sloss_fleet_slo.py — Tier-0 Ben Treynor Sloss Fleet SLO, Error-Budget & Uptime Gate (20%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq6 import (
    GATE_WEIGHTS,
    POCKET_AI_MAX_FALLBACK_PCT,
    REPO_ROOT,
    SENTINEL_HEALTH_TARGET,
    TARGET_PHONES,
    build_gate_result,
    clamp_score,
    read_json,
)


def evaluate_sloss_fleet_slo(
    repo_root: Path = REPO_ROOT,
    *,
    immune_status_override: dict[str, Any] | None = None,
    sentinel_override: dict[str, Any] | None = None,
    circuit_breaker_override: dict[str, Any] | None = None,
    sloss_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = sloss_overrides or {}
    imm = immune_status_override if immune_status_override is not None else read_json(repo_root / "plans" / "immune_status.json", {})
    sent = sentinel_override if sentinel_override is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    cb = circuit_breaker_override if circuit_breaker_override is not None else read_json(repo_root / "data" / "immune_circuit_breaker.json", {})

    modules = imm.get("modules") or {}
    ssh_mod = modules.get("ssh_tunnel") or {}
    phones_mod = modules.get("phones") or {}
    dash_mod = modules.get("dashboards") or {}
    pocket_mod = modules.get("pocket_ai") or {}
    camoufox_mod = modules.get("pc2_camoufox") or {}

    ssh_tunnel_ok = bool(ov.get("ssh_tunnel_ok", ssh_mod.get("ok", False)))
    pc2_ssh_ok = bool(ov.get("pc2_ssh_ok", ssh_mod.get("pc2_ssh_ok", False)))
    pc2_ports_ok = bool(ov.get("pc2_ports_ok", ssh_mod.get("pc2_ports_ok", False)))

    offline_phones: list[str] = []
    halted_phones: list[str] = []
    stuck_phones: list[str] = []
    unanswered_over_2h = 0
    phone_states: dict[str, dict[str, Any]] = {}

    for ph in TARGET_PHONES:
        p = dict(phones_mod.get(ph) or {})
        if ph in (ov.get("phones") or {}):
            p.update(ov["phones"][ph])
        ssh_ok = bool(p.get("ssh_ok", False))
        nc_ok = bool(p.get("nc", False))
        gv_ok = bool(p.get("gv", False))
        halted = bool(p.get("halted", False))
        stuck = len(p.get("stuck_publishing") or []) > 0 or p.get("stale_mbs_lock") is not None
        unanswered_over_2h += int(p.get("unanswered_over_2h_count") or 0)

        if not (ssh_ok and nc_ok and gv_ok):
            offline_phones.append(ph)
        if halted:
            halted_phones.append(ph)
        if stuck:
            stuck_phones.append(ph)
        phone_states[ph] = {
            "ssh_ok": ssh_ok,
            "nc": nc_ok,
            "gv": gv_ok,
            "halted": halted,
            "stuck": stuck,
        }

    services = dash_mod.get("services") or {}
    down_services = [
        k for k, v in services.items() if isinstance(v, dict) and not bool(v.get("ok", False))
    ]
    sentinel_health = float(
        ov.get(
            "sentinel_health_score",
            sent.get("health_score", (dash_mod.get("sentinel_metrics") or {}).get("health_score", 0)),
        )
    )

    pocket_fallback_pct = float(ov.get("pocket_ai_fallback_pct", pocket_mod.get("fallback_pct", 0.0)))
    pocket_all_expired = bool(
        ov.get(
            "pocket_ai_all_expired",
            ((modules.get("cookie_and_nudge_watchdog") or {}).get("pocket_ai_cookies") or {}).get("all_peers_expired", False),
        )
    )
    camoufox_ok = bool(ov.get("camoufox_ok", camoufox_mod.get("ok", False) and camoufox_mod.get("running", False)))
    open_circuits = int(ov.get("open_circuit_count", cb.get("open_count", (imm.get("circuit_breaker") or {}).get("open_count", 0)) or 0))

    failing_items: list[dict[str, Any]] = []
    veto = False
    score = 100.0

    # 1. Hard Veto: Tunnel down or >=2 phones offline/halted
    if (not ssh_tunnel_ok) or len(offline_phones) >= 2 or len(halted_phones) >= 2:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-SLO-FLEET-DOWN",
                "severity": "CRITICAL",
                "owner": "Sloss",
                "detail": f"Fleet quorum breached: ssh_tunnel_ok={ssh_tunnel_ok}, offline={offline_phones}, halted={halted_phones}.",
            }
        )
    elif len(offline_phones) == 1 or len(halted_phones) == 1:
        score -= 25.0
        failing_items.append(
            {
                "code": "SLO-SINGLE-PHONE-DEGRADED",
                "severity": "HIGH",
                "owner": "Sloss",
                "detail": f"Single phone degraded: offline={offline_phones}, halted={halted_phones}.",
            }
        )

    # 2. PC2 SSH / Ports / Dashboards
    if not (pc2_ssh_ok and pc2_ports_ok) or down_services:
        score -= 15.0
        failing_items.append(
            {
                "code": "SLO-PC2-DASHBOARD-DEGRADED",
                "severity": "HIGH",
                "owner": "Sloss",
                "detail": f"PC2 availability degraded: pc2_ssh_ok={pc2_ssh_ok}, pc2_ports_ok={pc2_ports_ok}, down_services={down_services}.",
            }
        )

    # 3. Sentinel Health SLO >= 85
    if sentinel_health < SENTINEL_HEALTH_TARGET:
        score -= 5.0
        failing_items.append(
            {
                "code": "SLO-SENTINEL-HEALTH-BELOW-TARGET",
                "severity": "MEDIUM",
                "owner": "Sloss",
                "detail": f"Sentinel health_score={sentinel_health:.0f} (<{SENTINEL_HEALTH_TARGET} target).",
            }
        )

    # 4. Pocket AI Error Budget (<= 10% fallback & cookies valid)
    if pocket_fallback_pct > POCKET_AI_MAX_FALLBACK_PCT or pocket_all_expired:
        score -= 15.0
        failing_items.append(
            {
                "code": "SLO-POCKET-AI-ERROR-BUDGET-EXHAUSTED",
                "severity": "HIGH",
                "owner": "Sloss",
                "detail": f"Pocket AI fallback={pocket_fallback_pct:.2f}% (>{POCKET_AI_MAX_FALLBACK_PCT}% SLO), all_peers_expired={pocket_all_expired}.",
            }
        )

    # 5. Closer SLA >2h unanswered DMs
    if unanswered_over_2h > 0:
        score -= 5.0
        failing_items.append(
            {
                "code": "SLO-UNANSWERED-DM-OVER-2H",
                "severity": "MEDIUM",
                "owner": "Sloss",
                "detail": f"{unanswered_over_2h} unanswered DM(s) aging >2h across fleet.",
            }
        )

    # 6. Stuck publishing / MBS locks / Camoufox / Open circuits
    if stuck_phones:
        score -= 10.0
        failing_items.append(
            {
                "code": "SLO-STUCK-PUBLISHING-LOCK",
                "severity": "HIGH",
                "owner": "Sloss",
                "detail": f"Stuck publishing or stale MBS lock on: {stuck_phones}.",
            }
        )
    if not camoufox_ok or open_circuits > 0:
        score -= 10.0
        failing_items.append(
            {
                "code": "SLO-CAMOUFOX-OR-CIRCUIT-OPEN",
                "severity": "HIGH",
                "owner": "Sloss",
                "detail": f"camoufox_ok={camoufox_ok}, open_circuit_count={open_circuits}.",
            }
        )

    clamped = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if clamped >= 80.0 else ("WARN" if clamped >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Sloss",
        gate_id="HQ6-01",
        weight=GATE_WEIGHTS["Sloss"],
        score=clamped,
        status=status,
        veto=veto,
        checks={
            "ssh_tunnel_ok": ssh_tunnel_ok,
            "pc2_ssh_and_ports_ok": pc2_ssh_ok and pc2_ports_ok,
            "all_phones_online": len(offline_phones) == 0 and len(halted_phones) == 0,
            "dashboards_ok": len(down_services) == 0,
            "sentinel_health_slo_ok": sentinel_health >= SENTINEL_HEALTH_TARGET,
            "pocket_ai_error_budget_ok": pocket_fallback_pct <= POCKET_AI_MAX_FALLBACK_PCT and not pocket_all_expired,
            "camoufox_and_circuits_ok": camoufox_ok and open_circuits == 0,
        },
        failing_items=failing_items,
        metrics={
            "phones_online_count": len(TARGET_PHONES) - len(offline_phones),
            "phones_total": len(TARGET_PHONES),
            "offline_phones": offline_phones,
            "halted_phones": halted_phones,
            "sentinel_health_score": sentinel_health,
            "pocket_ai_fallback_pct": pocket_fallback_pct,
            "pocket_ai_all_expired": pocket_all_expired,
            "unanswered_over_2h_count": unanswered_over_2h,
            "open_circuit_count": open_circuits,
            "phone_states": phone_states,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ6-01 Sloss Fleet SLO & Error-Budget Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_sloss_fleet_slo(REPO_ROOT)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Sloss: {res['score']}/100 ({res['status']}) phones={res['metrics']['phones_online_count']}/3 sentinel={res['metrics']['sentinel_health_score']}")
    return 2 if res["veto"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
