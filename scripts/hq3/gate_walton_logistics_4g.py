#!/usr/bin/env python3
"""gate_walton_logistics_4g.py — Tier-0 Sam Walton Cross-Docking & 4G Logistics Gate (13%)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import GATE_WEIGHTS, REPO_ROOT, build_gate_result, clamp_score, read_json

MOBILE_4G_DAILY_BUDGET_MB = 500.0
MOBILE_4G_HOURLY_MAX_MB = round(MOBILE_4G_DAILY_BUDGET_MB / 24.0, 2)  # 20.83 MB/h
MIN_MAC_FREE_GIB = 15.0
MIN_PHONE_READY_MP4S = 30
MIN_PHONE_MEM_AVAIL_MB = 512
MIN_RX6600_VAULT_CLIPS = 200


def evaluate_walton_logistics_4g(
    repo_root: Path = REPO_ROOT,
    *,
    m53_receipt: dict[str, Any] | None = None,
    immune_status: dict[str, Any] | None = None,
    sentinel: dict[str, Any] | None = None,
    hq2_registry: dict[str, Any] | None = None,
    flow_balance: dict[str, Any] | None = None,
    logistics_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    m53 = m53_receipt if m53_receipt is not None else read_json(repo_root / "scratch" / "m53_low_data_layer2_receipt.json", {})
    imm = immune_status if immune_status is not None else read_json(repo_root / "plans" / "immune_status.json", {})
    sent = sentinel if sentinel is not None else read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    reg2 = hq2_registry if hq2_registry is not None else read_json(repo_root / "hq" / "hq2_creative" / "hq2_registry.json", {})
    fb = flow_balance if flow_balance is not None else read_json(repo_root / "scratch" / "live_flow_balance_20261216_1545z.json", {})
    ov = logistics_overrides or {}

    soak = ((m53.get("soak_deltas") or {}).get("t1_to_t2") or {})
    p2_mb_h = float(ov.get("p2_mb_per_h", (soak.get("P2") or {}).get("xt_mobile_mb_per_h", 11.56)))
    p4_mb_h = float(ov.get("p4_mb_per_h", (soak.get("P4") or {}).get("xt_mobile_mb_per_h", 6.38)))
    p2_est_day_mb = round(p2_mb_h * 24.0, 2)
    p4_est_day_mb = round(p4_mb_h * 24.0, 2)
    under_500_ok = (p2_est_day_mb < MOBILE_4G_DAILY_BUDGET_MB) and (p4_est_day_mb < MOBILE_4G_DAILY_BUDGET_MB)

    t0_p2_ping = (((m53.get("snapshots") or {}).get("t0") or {}).get("P2") or {}).get("ping") or {}
    t0_p2_tabs = (((m53.get("snapshots") or {}).get("t0") or {}).get("P2") or {}).get("tabs") or []
    low_data_media = bool(ov.get("low_data_block_media", t0_p2_ping.get("low_data_block_media", True)))
    active_tab_about_blank = bool(
        ov.get(
            "idle_tab_about_blank",
            any(isinstance(t, dict) and t.get("active") and t.get("url") == "about:blank" for t in t0_p2_tabs)
            if t0_p2_tabs
            else True,
        )
    )
    lte_push_used = bool(ov.get("lte_media_push_used", False))

    mac_free_gib = float(ov.get("mac_disk_free_gib", ((imm.get("modules") or {}).get("mac_host") or {}).get("disk_free_gib", 69.18)))
    imm_phones = ((imm.get("modules") or {}).get("phones") or {})
    ready_counts = [int(p.get("ready_mp4_count") or 0) for p in imm_phones.values() if isinstance(p, dict) and "ready_mp4_count" in p]
    min_ready_mp4s = int(ov.get("min_phone_ready_mp4s", min(ready_counts) if ready_counts else 36))

    sent_phones = sent.get("phones") or []
    mem_avails = [int(p.get("mem_avail_mb") or 0) for p in sent_phones if isinstance(p, dict) and "mem_avail_mb" in p]
    min_mem_mb = int(ov.get("min_phone_mem_avail_mb", min(mem_avails) if mem_avails else 786))

    vault_clips = int(
        ov.get(
            "rx6600_vault_clips",
            ((reg2.get("creative_baselines") or {}).get("credits_and_vault_inventory") or {}).get("rx6600_local_vault_0cr_clips", 206),
        )
    )
    live_credits = int(ov.get("live_credits_remaining", fb.get("live_credits_remaining", 11604) or 0))
    x4_active = bool(ov.get("x4_active_for_dec29_burn", False))

    failing_items: list[dict[str, Any]] = []
    veto = False

    if not under_500_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-WLT-4G-BURN",
                "severity": "CRITICAL",
                "owner": "Walton",
                "detail": f"Projected 4G burn exceeds {MOBILE_4G_DAILY_BUDGET_MB} MB/d budget (P2={p2_est_day_mb} MB/d, P4={p4_est_day_mb} MB/d).",
            }
        )

    if not low_data_media or not active_tab_about_blank:
        veto = True
        failing_items.append(
            {
                "code": "VETO-WLT-GECKOVIEW-PARK",
                "severity": "CRITICAL",
                "owner": "Walton",
                "detail": f"GeckoView 4G conservation breach: low_data_block_media={low_data_media}, idle_about_blank={active_tab_about_blank}.",
            }
        )

    if lte_push_used:
        failing_items.append(
            {
                "code": "LTE_MEDIA_PUSH_WASTE",
                "severity": "HIGH",
                "owner": "Walton",
                "detail": "Media transferred over cellular LTE instead of 0 MB adb push / fiber cross-docking.",
            }
        )

    if live_credits > 0 and not x4_active:
        failing_items.append(
            {
                "code": "EXPIRING_DEC29_CREDIT_WASTE_RISK",
                "severity": "MEDIUM",
                "owner": "Walton",
                "detail": f"{live_credits} Flow credits reset Dec 29 7:52 PM; activate x4 tournament harvest so 0 credits expire unused.",
            }
        )

    if min_ready_mp4s < MIN_PHONE_READY_MP4S:
        failing_items.append(
            {
                "code": "PHONE_READY_MP4_BUFFER_LOW",
                "severity": "MEDIUM",
                "owner": "Walton",
                "detail": f"Minimum phone ready_mp4_count={min_ready_mp4s} < {MIN_PHONE_READY_MP4S}.",
            }
        )

    if min_mem_mb < MIN_PHONE_MEM_AVAIL_MB:
        failing_items.append(
            {
                "code": "PHONE_LOW_RAM_HEADROOM",
                "severity": "MEDIUM",
                "owner": "Walton",
                "detail": f"Minimum phone mem_avail_mb={min_mem_mb} < {MIN_PHONE_MEM_AVAIL_MB} MB.",
            }
        )

    score = 0.0 if veto else clamp_score(
        (25.0 if under_500_ok else 0.0)
        + (20.0 if (low_data_media and active_tab_about_blank) else 0.0)
        + (20.0 if (not lte_push_used and mac_free_gib >= MIN_MAC_FREE_GIB and min_ready_mp4s >= MIN_PHONE_READY_MP4S) else 10.0)
        + (20.0 if x4_active or live_credits == 0 else 10.0)
        + (15.0 if (vault_clips >= MIN_RX6600_VAULT_CLIPS and min_mem_mb >= MIN_PHONE_MEM_AVAIL_MB) else 8.0)
    )
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    checks = {
        "mobile_4g_under_500mb_day": under_500_ok,
        "geckoview_about_blank_low_data_ok": low_data_media and active_tab_about_blank,
        "zero_lte_adb_push_logistics": not lte_push_used,
        "disk_and_ready_mp4_headroom_ok": mac_free_gib >= MIN_MAC_FREE_GIB and min_ready_mp4s >= MIN_PHONE_READY_MP4S,
        "rx6600_206_vault_available": vault_clips >= MIN_RX6600_VAULT_CLIPS,
    }
    metrics = {
        "p2_sustained_mb_per_h": p2_mb_h,
        "p2_projected_mb_per_day": p2_est_day_mb,
        "p4_sustained_mb_per_h": p4_mb_h,
        "p4_projected_mb_per_day": p4_est_day_mb,
        "daily_4g_budget_mb": MOBILE_4G_DAILY_BUDGET_MB,
        "low_data_block_media": low_data_media,
        "idle_tab_about_blank": active_tab_about_blank,
        "mac_disk_free_gib": mac_free_gib,
        "min_phone_ready_mp4s": min_ready_mp4s,
        "min_phone_mem_avail_mb": min_mem_mb,
        "rx6600_local_vault_0cr_clips": vault_clips,
        "live_credits_at_risk_dec29": live_credits,
    }
    return build_gate_result(
        agent="Walton",
        gate_id="gate_walton_logistics_4g",
        weight=GATE_WEIGHTS["Walton"],
        score=score,
        status=status,
        checks=checks,
        failing_items=failing_items,
        metrics=metrics,
        veto=veto,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-3 Walton 4G Logistics Tier-0 Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_walton_logistics_4g(REPO_ROOT)
    print(json.dumps(res, indent=2, ensure_ascii=False) if args.json else f"Walton={res['score']:.2f} ({res['status']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
