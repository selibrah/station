#!/usr/bin/env python3
"""gate_gregg_thermal_perf.py — Tier-0 Brendan Gregg Thermal, Latency & Resource Performance Gate (15%)."""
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
    MIN_MAC_DISK_GIB,
    MIN_MAC_DISK_PCT,
    MIN_PHONE_BATTERY_PCT,
    MIN_PHONE_MEM_MB,
    POCKET_AI_MAX_LATENCY_MS,
    REPO_ROOT,
    TARGET_PHONES,
    THERMAL_VETO_C,
    THERMAL_WARN_C,
    build_gate_result,
    clamp_score,
    read_json,
)


def evaluate_gregg_thermal_perf(
    repo_root: Path = REPO_ROOT,
    *,
    immune_status_override: dict[str, Any] | None = None,
    sentinel_override: dict[str, Any] | None = None,
    m53_receipt_override: dict[str, Any] | None = None,
    flow_ledger_override: dict[str, Any] | None = None,
    gregg_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ov = gregg_overrides or {}
    imm = immune_status_override if immune_status_override is not None else read_json(repo_root / "plans" / "immune_status.json", {})
    sent = sentinel_override if sentinel_override is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    m53 = m53_receipt_override if m53_receipt_override is not None else read_json(repo_root / "scratch" / "m53_low_data_layer2_receipt.json", {})
    ledger = flow_ledger_override if flow_ledger_override is not None else read_json(repo_root / "scratch" / "flow_ultra_submit_ledger.json", {})

    modules = imm.get("modules") or {}
    imm_phones = modules.get("phones") or {}
    temps: dict[str, float] = {}
    low_battery_phones: list[str] = []

    for ph in TARGET_PHONES:
        p = dict(imm_phones.get(ph) or {})
        if ph in (ov.get("phones") or {}):
            p.update(ov["phones"][ph])
        if "temp_c" in p and p["temp_c"] is not None:
            temps[ph] = float(p["temp_c"])
        bat = p.get("battery_pct")
        discharging = bool(p.get("battery_discharging", False))
        if bat is not None and discharging and float(bat) < MIN_PHONE_BATTERY_PCT:
            low_battery_phones.append(f"{ph}:{float(bat):.0f}%")

    max_temp = max(temps.values()) if temps else 0.0

    # Memory saturation from fleet-sentinel/latest_status.json
    low_mem_phones: list[str] = []
    mem_map: dict[str, int] = {}
    for p in sent.get("phones") or []:
        if isinstance(p, dict) and p.get("mem_avail_mb") is not None:
            lbl = str(p.get("label") or "unknown")
            mb = int(p["mem_avail_mb"])
            mem_map[lbl] = mb
            if mb < MIN_PHONE_MEM_MB:
                low_mem_phones.append(f"{lbl}:{mb}MB")
    if "low_mem_phones" in ov:
        low_mem_phones = list(ov["low_mem_phones"])

    # GeckoView ping stability
    t0_p2_ping = (((m53.get("snapshots") or {}).get("t0") or {}).get("P2") or {}).get("ping") or {}
    ext_timeouts = int(ov.get("consecutive_ext_timeouts", t0_p2_ping.get("consecutive_ext_timeouts", 0)))
    http_errors = int(ov.get("http_handler_errors", t0_p2_ping.get("http_handler_errors", 0)))

    # Pocket AI latency
    pocket_latency_ms = float(ov.get("median_ai_latency_ms", (modules.get("pocket_ai") or {}).get("median_ai_latency_ms", 0.0)))

    # Mac disk headroom
    mac_mod = modules.get("mac_host") or {}
    mac_free_gib = float(ov.get("mac_disk_free_gib", mac_mod.get("disk_free_gib", 60.0)))
    mac_free_pct = float(ov.get("mac_disk_free_pct", mac_mod.get("disk_free_pct", 20.0)))

    # Flow :19922 cooldown/resource ledger
    flow_halt_until = float(ov.get("flow_halt_until_ts", ledger.get("halt_until_ts") or 0.0))

    failing_items: list[dict[str, Any]] = []
    veto = False
    score = 100.0

    if max_temp >= THERMAL_VETO_C or mac_free_gib < 5.0:
        veto = True
        score = 0.0
        failing_items.append(
            {
                "code": "VETO-GRG-THERMAL-OR-DISK-CRIT",
                "severity": "CRITICAL",
                "owner": "Gregg",
                "detail": f"Critical saturation: max_phone_temp_c={max_temp:.1f}C (veto>={THERMAL_VETO_C}C), mac_disk_free_gib={mac_free_gib:.2f}.",
            }
        )
    elif max_temp >= THERMAL_WARN_C:
        score -= 20.0
        failing_items.append(
            {
                "code": "GRG-PHONE-THERMAL-WARN",
                "severity": "HIGH",
                "owner": "Gregg",
                "detail": f"Phone temperature >= {THERMAL_WARN_C}C: temps={temps}.",
            }
        )

    if low_battery_phones:
        score -= 10.0
        failing_items.append(
            {
                "code": "GRG-PHONE-BATTERY-LOW",
                "severity": "MEDIUM",
                "owner": "Gregg",
                "detail": f"Phone battery discharging <= 35%: {low_battery_phones}.",
            }
        )

    if low_mem_phones:
        score -= 5.0
        failing_items.append(
            {
                "code": "GRG-PHONE-LOW-MEM",
                "severity": "MEDIUM",
                "owner": "Gregg",
                "detail": f"Phone available RAM < {MIN_PHONE_MEM_MB} MB: {low_mem_phones}.",
            }
        )

    if ext_timeouts > 0 or http_errors > 0:
        score -= 15.0
        failing_items.append(
            {
                "code": "GRG-GECKOVIEW-ERRORS",
                "severity": "HIGH",
                "owner": "Gregg",
                "detail": f"GeckoView bridge errors: consecutive_ext_timeouts={ext_timeouts}, http_handler_errors={http_errors}.",
            }
        )

    if pocket_latency_ms > POCKET_AI_MAX_LATENCY_MS:
        score -= 5.0
        failing_items.append(
            {
                "code": "GRG-POCKET-AI-HIGH-LATENCY",
                "severity": "MEDIUM",
                "owner": "Gregg",
                "detail": f"Pocket AI median latency {pocket_latency_ms:.1f}ms > {POCKET_AI_MAX_LATENCY_MS:.0f}ms SLO.",
            }
        )

    if mac_free_pct < MIN_MAC_DISK_PCT or mac_free_gib < MIN_MAC_DISK_GIB:
        score -= 5.0
        failing_items.append(
            {
                "code": "GRG-MAC-LOW-DISK",
                "severity": "MEDIUM",
                "owner": "Gregg",
                "detail": f"Mac SSD free {mac_free_pct:.2f}% ({mac_free_gib:.2f} GiB) below {MIN_MAC_DISK_PCT}% / {MIN_MAC_DISK_GIB} GiB.",
            }
        )

    if flow_halt_until > 0.0:
        score -= 10.0
        failing_items.append(
            {
                "code": "GRG-FLOW-19922-COOLDOWN-HALT",
                "severity": "HIGH",
                "owner": "Gregg",
                "detail": f"Flow :19922 submit ledger cooldown active (halt_until_ts={flow_halt_until}).",
            }
        )

    clamped = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if clamped >= 80.0 else ("WARN" if clamped >= 55.0 else "FAIL"))
    return build_gate_result(
        agent="Gregg",
        gate_id="HQ6-03",
        weight=GATE_WEIGHTS["Gregg"],
        score=clamped,
        status=status,
        veto=veto,
        checks={
            "thermals_under_40c": max_temp < THERMAL_WARN_C,
            "battery_healthy": len(low_battery_phones) == 0,
            "mem_above_512mb": len(low_mem_phones) == 0,
            "geckoview_zero_errors": ext_timeouts == 0 and http_errors == 0,
            "pocket_ai_latency_ok": pocket_latency_ms <= POCKET_AI_MAX_LATENCY_MS,
            "mac_disk_healthy": mac_free_pct >= MIN_MAC_DISK_PCT and mac_free_gib >= MIN_MAC_DISK_GIB,
            "flow_19922_ledger_clear": flow_halt_until == 0.0,
        },
        failing_items=failing_items,
        metrics={
            "phone_temps_c": temps,
            "max_phone_temp_c": max_temp,
            "low_battery_phones": low_battery_phones,
            "low_mem_phones": low_mem_phones,
            "pocket_ai_median_latency_ms": pocket_latency_ms,
            "mac_disk_free_gib": mac_free_gib,
            "mac_disk_free_pct": mac_free_pct,
            "flow_halt_until_ts": flow_halt_until,
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ6-03 Gregg Thermal, Latency & Resource Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_gregg_thermal_perf(REPO_ROOT)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Gregg: {res['score']}/100 ({res['status']}) max_temp={res['metrics']['max_phone_temp_c']}C mac_free={res['metrics']['mac_disk_free_gib']}GiB")
    return 2 if res["veto"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
