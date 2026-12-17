#!/usr/bin/env python3
"""TDD unit tests for scripts/company_os_gate.py, scripts/station_refinery.py, and data/station_beads.jsonl."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GATE_SCRIPT = REPO_ROOT / "scripts" / "company_os_gate.py"
REFINERY_SCRIPT = REPO_ROOT / "scripts" / "station_refinery.py"
BEADS_FILE = REPO_ROOT / "data" / "station_beads.jsonl"


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _seed_synthetic_repo(
    root: Path,
    *,
    now_ts: float,
    p0_count: int = 0,
    immune_age_sec: float = 120.0,
    net_comm_150: float = 42000.0,
    per_page_us: dict[str, int] | None = None,
    flow_credits_24h: int = 1008,
    runway_days_p1: float = 8.0,
    runway_days_p2: float = 8.0,
    runway_days_p4: float = 8.0,
    morocco_dev_clicks: int = 280,
) -> None:
    pages = per_page_us or {"sofia": 400, "carlos": 120, "marisol": 80}
    per_page = [
        {
            "page_key": pk,
            "phone": "phone1",
            "views": 100000,
            "visits": 1000,
            "bio_ext_clicks": us + 10,
            "bio_us_clicks": us,
            "dm_ext_clicks": 0,
            "dm_us_clicks": 0,
            "morocco_dev_clicks": 0,
        }
        for pk, us in pages.items()
    ]
    _write_json(
        root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json",
        {
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 60)),
            "waterfall": {
                "total_views": 2000000,
                "morocco_dev_clicks": morocco_dev_clicks,
                "external_clicks": 1000,
                "us_pr_clicks": sum(pages.values()),
                "lens_orders": 600,
                "lens_sales_usd": round(net_comm_150 / 1.5, 2),
                "est_net_comm_150_usd": net_comm_150,
            },
            "per_page": per_page,
        },
    )
    _write_json(
        root / "scratch" / "flow_ultra_submit_ledger.json",
        {
            "version": 1,
            "halt_until_ts": 0.0,
            "halt_reason": None,
            "submits": [
                {"ts": now_ts - 4 * 3600, "credits": flow_credits_24h, "takes": 4, "clip_id": "c1"}
            ]
            if flow_credits_24h > 0
            else [],
        },
    )
    _write_json(
        root / "scratch" / "live_flow_balance_20261216_1545z.json",
        {"live_credits_remaining": 11604, "resets_at_local_ui": "Resets Dec 29 at 7:52 PM"},
    )
    _write_json(
        root / "plans" / "immune_status.json",
        {
            "ts": now_ts - immune_age_sec,
            "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - immune_age_sec)),
            "overall_status": "CRITICAL" if p0_count > 0 else "HEALTHY",
            "summary": {"p0_alerts": p0_count, "p1_alerts": 0, "total_alerts": p0_count},
            "alerts": [
                {"severity": "P0", "component": "P1", "code": f"P0_{i}", "message": "boom"}
                for i in range(p0_count)
            ],
        },
    )
    _write_json(
        root / "fleet-performance-viewer" / "data" / "dashboard_payload.json",
        {"generated_at_ts": now_ts - 60, "fleet": {"phone1_online": True, "phone2_online": True, "phone4_online": True}},
    )
    for rel, pk, days in (
        ("scratch/live_p1_block7_schedule.json", "sofia", runway_days_p1),
        ("scratch/live_p2_block7_schedule.json", "marisol", runway_days_p2),
        ("scratch/m41a/p4/block7_schedule.json", "grace", runway_days_p4),
    ):
        items = (
            [{"page_key": pk, "status": "mbs_scheduled", "scheduled_ts": now_ts + days * 86400.0}]
            if days > 0
            else []
        )
        _write_json(root / rel, items)


class TestCompanyOsGate(unittest.TestCase):
    def test_gate_script_is_under_400_loc(self) -> None:
        self.assertTrue(GATE_SCRIPT.is_file(), "Missing scripts/company_os_gate.py")
        loc = len(GATE_SCRIPT.read_text(encoding="utf-8").splitlines())
        self.assertLess(loc, 400, msg=f"company_os_gate.py must be <400 LOC, got {loc}")

    def test_fails_closed_when_p0_gt_zero_and_never_scores_88(self) -> None:
        now_ts = 1797499000.0
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_synthetic_repo(root, now_ts=now_ts, p0_count=3)
            out_path = root / "out.json"
            proc = subprocess.run(
                [sys.executable, str(GATE_SCRIPT), "--repo-root", str(root), "--now-ts", str(now_ts), "--out", str(out_path), "--json"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(proc.returncode, 0, msg="Must fail closed (non-zero) when active_p0_count > 0")
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["overall_verdict"], "FAIL_CLOSED")
            self.assertFalse(payload["gate_pass"])
            self.assertLessEqual(payload["truth_score"], 49.0)
            self.assertEqual(payload["kpis"]["active_p0_count"]["p0_count"], 3)
            self.assertTrue(out_path.is_file())

    def test_fails_closed_on_stale_sync_over_2h(self) -> None:
        now_ts = 1797499000.0
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_synthetic_repo(root, now_ts=now_ts, p0_count=0, immune_age_sec=9000.0)
            proc = subprocess.run(
                [sys.executable, str(GATE_SCRIPT), "--repo-root", str(root), "--now-ts", str(now_ts), "--no-write", "--json"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["kpis"]["active_p0_count"]["stale_sync"])
            self.assertFalse(payload["gate_pass"])

    def test_zero_flow_credits_not_masked_by_fallback(self) -> None:
        now_ts = 1797499000.0
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_synthetic_repo(root, now_ts=now_ts, p0_count=0, immune_age_sec=60.0)
            _write_json(
                root / "scratch" / "live_flow_balance_20261216_1545z.json",
                {"live_credits_remaining": 0},
            )
            proc = subprocess.run(
                [sys.executable, str(GATE_SCRIPT), "--repo-root", str(root), "--now-ts", str(now_ts), "--no-write", "--json"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["kpis"]["flow_credits_burn_velocity"]["live_credits_remaining"], 0)

    def test_passes_when_all_5_kpis_healthy(self) -> None:
        now_ts = 1797499000.0
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _seed_synthetic_repo(root, now_ts=now_ts, p0_count=0, immune_age_sec=60.0)
            proc = subprocess.run(
                [sys.executable, str(GATE_SCRIPT), "--repo-root", str(root), "--now-ts", str(now_ts), "--no-write", "--json"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["gate_pass"])
            self.assertEqual(payload["overall_verdict"], "PASS")
            for k in (
                "7d_net_comm_run_rate_usd",
                "verified_us_clicks_by_page",
                "flow_credits_burn_velocity",
                "scheduled_runway_days",
                "active_p0_count",
            ):
                self.assertIn(k, payload["kpis"])


class TestStationRefineryAndBeads(unittest.TestCase):
    def test_beads_jsonl_seeded_and_valid(self) -> None:
        self.assertTrue(BEADS_FILE.is_file(), "Missing data/station_beads.jsonl")
        rows = [json.loads(line) for line in BEADS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertGreaterEqual(len(rows), 6)
        priorities = {r["priority"] for r in rows}
        self.assertIn("P0", priorities)
        self.assertIn("P1", priorities)
        for r in rows:
            for req in ("id", "priority", "status", "title", "resource", "finish_predicate"):
                self.assertTrue(r.get(req), msg=f"Bead {r.get('id')} missing {req}")

    def test_refinery_acquire_conflict_release_and_stale_ttl_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lock_dir = Path(td) / "locks"

            def run_ref(*args: str) -> tuple[int, dict]:
                p = subprocess.run(
                    [sys.executable, str(REFINERY_SCRIPT), "--lock-dir", str(lock_dir), "--json", *args],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                return p.returncode, json.loads(p.stdout)

            # 1. Acquire P1 by worker-a
            rc, res = run_ref("acquire", "P1", "--owner", "worker-a", "--ttl", "60", "--purpose", "test-run")
            self.assertEqual(rc, 0, msg=res)
            self.assertTrue(res["acquired"])

            # 2. Conflict when worker-b tries to acquire P1
            rc2, res2 = run_ref("acquire", "P1", "--owner", "worker-b", "--ttl", "60")
            self.assertNotEqual(rc2, 0, msg=res2)
            self.assertFalse(res2["acquired"])
            self.assertEqual(res2["holder"], "worker-a")

            # 3. Wrong owner cannot release
            rc3, res3 = run_ref("release", "P1", "--owner", "worker-b")
            self.assertNotEqual(rc3, 0)

            # 4. Status shows P1 HELD
            rc4, st = run_ref("status", "P1")
            self.assertEqual(rc4, 0)
            self.assertEqual(st["resources"]["P1"]["state"], "HELD")

            # 5. Owner releases cleanly
            rc5, res5 = run_ref("release", "P1", "--owner", "worker-a")
            self.assertEqual(rc5, 0)
            self.assertTrue(res5["released"])

            # 6. Stale TTL automatic recovery on chrome-19922
            rc6, _ = run_ref("acquire", "chrome-19922", "--owner", "dead-worker", "--ttl", "1")
            self.assertEqual(rc6, 0)
            # Backdate expires_at_ts to simulate expired TTL deterministically (no sleep needed)
            lf = lock_dir / "chrome-19922.lock.json"
            meta = json.loads(lf.read_text(encoding="utf-8"))
            meta["expires_at_ts"] = time.time() - 10.0
            lf.write_text(json.dumps(meta), encoding="utf-8")

            rc7, res7 = run_ref("acquire", "chrome-19922", "--owner", "fresh-worker", "--ttl", "120")
            self.assertEqual(rc7, 0, msg=res7)
            self.assertTrue(res7["acquired"])
            self.assertTrue(res7["recovered_stale"])


if __name__ == "__main__":
    unittest.main()
