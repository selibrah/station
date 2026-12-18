#!/usr/bin/env python3
"""Comprehensive unit & integration tests for Station Memory OS P1 (All 6 Deliverables + Binary Gates).

Strictly isolated: every test uses tmp_path + ROUTER_HOOK_STATE_DIR / STATION_LEASES_FILE /
STATION_REPO_ROOT / --handoff-dir so live ~/.gemini state and repo state/leases.json are never polluted.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
REFINERY_SCRIPT = REPO_ROOT / "scripts" / "station_refinery.py"
CONTEXT_SCRIPT = REPO_ROOT / "scripts" / "compile_agent_context.py"
DISPATCH_SCRIPT = REPO_ROOT / "scripts" / "dispatch_worker.py"
STATION_MEM_SCRIPT = REPO_ROOT / "scripts" / "station_mem.py"

HOOKS_JSON = Path.home() / ".gemini" / "config" / "hooks.json"
ROUTER_HOOK = Path.home() / ".gemini" / "config" / "hooks" / "router_hook.py"
HANDOFF_RELAY = Path.home() / ".gemini" / "config" / "hooks" / "handoff_relay.py"
HANDOFF_SYMLINK = Path.home() / ".local" / "bin" / "handoff-relay"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.compile_agent_context import HARD_MAX_CHARS, HARD_MAX_TOKENS, compile_agent_context  # noqa: E402
from scripts.station_mem import append_decision, rebuild_ledger  # noqa: E402
from scripts.station_refinery import (  # noqa: E402
    DEFAULT_LEASE_TTL_S,
    acquire_lease,
    acquire_lock,
    check_path_collision,
    normalize_lease_path,
    patterns_overlap,
    rebind_lease_owner,
    release_lease,
    release_lock,
    status_leases,
    status_locks,
)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _seed_isolated_repo(root: Path, *, now_ts: float) -> None:
    """Create a complete synthetic Station v2 repo fixture under tmp_path."""
    (root / "ops").mkdir(parents=True, exist_ok=True)
    (root / "ops" / "worker.md").write_text("# Worker Kernel\n", encoding="utf-8")
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "scripts" / "sample_target.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "evals").mkdir(parents=True, exist_ok=True)
    (root / "evals" / "gold.jsonl").write_text(
        json.dumps(
            {
                "id": "reg_099_lease_collision",
                "date": "2026-12-18",
                "category": "memory_os",
                "failure_mode": "Concurrent workers overwrote scripts/sample_target.py without path lease.",
                "invariant": "PreToolUse MUST deny write tools targeting a path actively leased by another live conv_id.",
                "verified_by": "scripts/station_refinery.py + router_hook.py",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    iso_now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 30))
    iso_expired = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 3600))
    iso_future = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts + 7200))

    _write_json(
        root / "ops" / "directives_index.json",
        {
            "schema_version": "1.0.0",
            "compiled_at_utc": iso_now,
            "directives_count": 2,
            "active_count": 2,
            "expired_count": 0,
            "active_ids": ["dir_active_1", "dir_expired_1"],
            "directives": [
                {
                    "id": "dir_active_1",
                    "path": "ops/worker.md",
                    "title": "Active Directive One",
                    "status": "ACTIVE",
                    "issued_at_utc": iso_now,
                    "expires_at_utc": iso_future,
                    "scopes": ["ceo", "memory_os", "builder"],
                    "summary": "Keep all Memory OS briefs under 10,000 chars and enforce blind verification.",
                },
                {
                    "id": "dir_expired_1",
                    "path": "ops/worker.md",
                    "title": "Expired Directive Should Be Filtered",
                    "status": "ACTIVE",
                    "issued_at_utc": iso_expired,
                    "expires_at_utc": iso_expired,
                    "scopes": ["ceo"],
                    "summary": "EXPIRED_DIRECTIVE_MUST_NOT_APPEAR",
                },
            ],
        },
    )

    _write_json(
        root / "state" / "world_state.json",
        {
            "schema_version": "1.0.0",
            "as_of_utc": iso_now,
            "ttl_s": 300,
            "git": {"head": "538f1fe", "branch": "feat/station-v3-core", "dirty_tracked": 2, "untracked": 1},
            "hard_locks": {
                "morocco_dev_clicks": {"value": 280, "as_of_utc": iso_now, "max_age_s": 1800, "freshness_state": "FRESH"},
                "p2_wifi_on": {"value": 0, "as_of_utc": iso_now, "max_age_s": 900, "freshness_state": "FRESH"},
                "p4_wifi_on": {
                    "value": None,
                    "as_of_utc": iso_expired,
                    "max_age_s": 900,
                    "freshness_state": "EXPIRED_REFUSED",
                    "stale_reason": "P4 ssh unreachable",
                },
                "marisol_ab_frozen": True,
                "maya_active_count": 0,
            },
            "fleet_health": {
                "immune_overall_status": "CRITICAL",
                "p0_count": 1,
                "p1_count": 0,
                "phones_ssh_ok": {"P1": True, "P2": True, "P4": False},
                "freshness_state": "FRESH",
            },
            "kpis": {
                "revenue_30d_mature_usd": {"value": 2184.98, "as_of_utc": iso_now, "max_age_s": 1800, "freshness_state": "FRESH"},
                "us_clicks_by_page": {
                    "value": {"sofia": 527, "carlos": 104, "elena": 1},
                    "as_of_utc": iso_now,
                    "max_age_s": 1800,
                    "freshness_state": "FRESH",
                },
                "flow_credits_remaining": {
                    "value": None,
                    "as_of_utc": iso_expired,
                    "max_age_s": 21600,
                    "freshness_state": "EXPIRED_REFUSED",
                    "stale_reason": "flow balance age 34h > 12h",
                },
                "runway_days_by_device": {
                    "phone1": {"value": 6.5, "as_of_utc": iso_now, "max_age_s": 21600, "freshness_state": "FRESH"},
                    "phone2": {"value": 7.6, "as_of_utc": iso_now, "max_age_s": 21600, "freshness_state": "STALE_WARN"},
                    "phone4": {"value": 4.5, "as_of_utc": iso_now, "max_age_s": 21600, "freshness_state": "STALE_WARN"},
                },
                "company_os_truth_score": {"value": 22.37, "as_of_utc": iso_now, "max_age_s": 1800, "freshness_state": "FRESH"},
                "company_os_verdict": "FAIL_CLOSED",
            },
            "active_directives": ["dir_active_1"],
            "open_p0_blockers": ["P4:P4_SSH_UNREACHABLE"],
            "active_leases_count": 0,
            "active_leases": [],
            "recent_discoveries": [],
            "open_beads_count": 5,
            "gold_eval_count": 1,
            "expired_refused_fields": ["hard_locks.p4_wifi_on", "kpis.flow_credits_remaining"],
        },
    )

    # Seed ledger events from two distinct conversations
    ev_path = "scripts/sample_target.py"
    append_decision(
        root,
        {
            "event_id": "evt_builder_secret_1",
            "ts_utc": iso_now,
            "kind": "DECISION",
            "severity": "P1",
            "entities": ["memory_os", "sample_target"],
            "scopes": ["memory_os", "builder"],
            "summary": "BUILDER_PRIVATE_NARRATIVE_TOKEN_9999 claimed everything is fine.",
            "evidence_paths": [ev_path],
            "producer_role": "builder",
            "producer_conv_id": "conv-builder-secret-123",
        },
    )
    append_decision(
        root,
        {
            "event_id": "evt_other_valid_2",
            "ts_utc": iso_now,
            "kind": "DECISION",
            "severity": "P1",
            "entities": ["memory_os", "sample_target"],
            "scopes": ["memory_os"],
            "summary": "INDEPENDENT_BASELINE_EVENT_OK verified baseline invariant.",
            "evidence_paths": [ev_path],
            "producer_role": "ceo",
            "producer_conv_id": "conv-ceo-clean-456",
        },
    )
    rebuild_ledger(root)

    # Seed discoveries.jsonl with one from the excluded builder and one from an independent session
    disc_lines = [
        json.dumps(
            {
                "ts_utc": iso_now,
                "producer_conv_id": "conv-builder-secret-123",
                "summary": "BUILDER_DISCOVERY_LEAK_TOKEN_8888",
            }
        ),
        json.dumps(
            {
                "ts_utc": iso_now,
                "producer_conv_id": "conv-sibling-777",
                "summary": "SIBLING_DISCOVERY_SAFE_7777",
            }
        ),
    ]
    (root / "state" / "discoveries.jsonl").write_text("\n".join(disc_lines) + "\n", encoding="utf-8")


def _run_router_hook(payload: dict[str, Any], *, env_overrides: dict[str, str]) -> tuple[int, dict[str, Any], float]:
    env = os.environ.copy()
    env.update(env_overrides)
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, str(ROUTER_HOOK)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        env=env,
        timeout=5,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    parsed = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, parsed, elapsed_ms


# ---------------------------------------------------------------------------
# Deliverable 3: scripts/station_refinery.py unified state/leases.json
# ---------------------------------------------------------------------------

def test_refinery_unified_leases_hw_glob_collision_ttl_and_concurrency(tmp_path: Path) -> None:
    leases_file = tmp_path / "state" / "leases.json"
    now = 1_800_000_000.0

    # 1. Default 30m TTL path + glob lease acquisition
    rc, res = acquire_lease(
        leases_file,
        owner_conv_id="conv-alpha",
        resources=["P2"],
        paths=["scripts/*.py", "apps/node-control/**"],
        scope="p1-builder",
        role="builder",
        purpose="Build P1",
        repo_root=tmp_path,
        now_ts=now,
    )
    assert rc == 0 and res["acquired"] is True
    lease = res["lease"]
    assert lease["ttl_sec"] == DEFAULT_LEASE_TTL_S == 1800.0
    assert lease["owner_conv_id"] == "conv-alpha"

    # 2. Collision on overlapping concrete path & hardware lock by another owner
    rc_col, col = acquire_lease(
        leases_file,
        owner_conv_id="conv-beta",
        paths=["scripts/dispatch_worker.py"],
        repo_root=tmp_path,
        now_ts=now + 10,
    )
    assert rc_col == 2 and col["reason"] == "LEASE_COLLISION"

    rc_hw_col, hw_col = acquire_lease(
        leases_file,
        owner_conv_id="conv-beta",
        resources=["P2"],
        repo_root=tmp_path,
        now_ts=now + 10,
    )
    assert rc_hw_col == 2 and hw_col["reason"] == "LEASE_COLLISION"

    # 3. Disjoint path (*.json vs *.py) succeeds cleanly!
    assert patterns_overlap("scripts/*.py", "scripts/foo.py") is True
    assert patterns_overlap("scripts/*.py", "scripts/foo.json") is False
    rc_ok, res_beta = acquire_lease(
        leases_file,
        owner_conv_id="conv-beta",
        paths=["scripts/config.json"],
        repo_root=tmp_path,
        now_ts=now + 10,
    )
    assert rc_ok == 0 and res_beta["acquired"] is True

    # 4. Path collision helper distinguishes owner vs sibling
    assert check_path_collision(leases_file, "scripts/foo.py", "conv-alpha", repo_root=tmp_path, now_ts=now + 10) is None
    hit = check_path_collision(leases_file, "scripts/foo.py", "conv-beta", repo_root=tmp_path, now_ts=now + 10)
    assert hit is not None and hit["owner_conv_id"] == "conv-alpha"

    # 5. Atomic rebind transfers ownership cleanly
    rc_reb, reb = rebind_lease_owner(
        leases_file,
        lease_id=lease["lease_id"],
        old_owner_conv_id="conv-alpha",
        new_owner_conv_id="conv-alpha-spawned",
        now_ts=now + 20,
    )
    assert rc_reb == 0 and reb["lease"]["owner_conv_id"] == "conv-alpha-spawned"

    # 6. Wrong owner cannot release; stale TTL recovers automatically after 1800s
    rc_deny_rel, deny_rel = release_lease(leases_file, owner_conv_id="conv-beta", lease_id=lease["lease_id"], now_ts=now + 30)
    assert rc_deny_rel == 2 and deny_rel["reason"] == "NOT_OWNER"

    rc_rec, rec = acquire_lease(
        leases_file,
        owner_conv_id="conv-gamma",
        paths=["scripts/dispatch_worker.py"],
        repo_root=tmp_path,
        now_ts=now + 1900,
    )
    assert rc_rec == 0 and rec["acquired"] is True
    assert lease["lease_id"] in rec["recovered_stale"]

    # 7. Concurrent flock contention: exactly 1 winner out of 8 simultaneous contenders
    conc_leases = tmp_path / "state" / "conc_leases.json"

    def _contend(idx: int) -> int:
        c_rc, _ = acquire_lease(
            conc_leases,
            owner_conv_id=f"conv-race-{idx}",
            paths=["scripts/contested.py"],
            repo_root=tmp_path,
            now_ts=now,
        )
        return c_rc

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_contend, range(8)))
    assert results.count(0) == 1
    assert results.count(2) == 7


# ---------------------------------------------------------------------------
# Deliverable 1: scripts/compile_agent_context.py
# ---------------------------------------------------------------------------

def test_compile_agent_context_caps_freshness_and_blind_verifier_isolation(tmp_path: Path) -> None:
    now = 1_800_000_000.0
    _seed_isolated_repo(tmp_path, now_ts=now)

    # 1. CEO role CLI gate: <=10,000 chars (<=2,500 est tokens), exit 0, expired directive dropped, EXPIRED_REFUSED=null
    proc = subprocess.run(
        [
            sys.executable,
            str(CONTEXT_SCRIPT),
            "--role",
            "ceo",
            "--repo-root",
            str(tmp_path),
            "--now-ts",
            str(now),
            "--no-refresh",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    ceo_res = json.loads(proc.stdout)
    assert ceo_res["ok"] is True
    assert ceo_res["char_count"] <= HARD_MAX_CHARS
    assert ceo_res["est_tokens"] <= HARD_MAX_TOKENS
    assert "dir_active_1" in ceo_res["active_directive_ids"]
    assert "dir_expired_1" not in ceo_res["active_directive_ids"]
    assert "EXPIRED_DIRECTIVE_MUST_NOT_APPEAR" not in ceo_res["brief_markdown"]
    assert "null [EXPIRED_REFUSED" in ceo_res["brief_markdown"]

    # 2. P1 Binary Gate: verifier --exclude-conv <id> contains ZERO events or discoveries authored by <id>
    ver_res = compile_agent_context(
        role="verifier",
        scope="memory_os,scripts/sample_target.py",
        exclude_conv="conv-builder-secret-123",
        repo_root=tmp_path,
        now_ts=now,
        no_refresh=True,
    )
    assert ver_res["ok"] is True
    assert ver_res["blind_mode"] is True
    assert ver_res["char_count"] <= HARD_MAX_CHARS
    assert ver_res["excluded_events_count"] >= 1
    assert ver_res["excluded_discoveries_count"] >= 1
    assert all(ev["producer_conv_id"] != "conv-builder-secret-123" for ev in ver_res["ledger_events"])
    assert "BUILDER_PRIVATE_NARRATIVE_TOKEN_9999" not in ver_res["brief_markdown"]
    assert "BUILDER_DISCOVERY_LEAK_TOKEN_8888" not in ver_res["brief_markdown"]
    assert "evt_builder_secret_1" not in ver_res["brief_markdown"]
    # Clean independent events still included
    assert "INDEPENDENT_BASELINE_EVENT_OK" in ver_res["brief_markdown"]

    # 3. All 5 roles compile cleanly under strict cap + small --max-chars enforces structural cap
    for role in ("ceo", "builder", "verifier", "auditor", "phone_op"):
        r = compile_agent_context(role=role, scope="memory_os", repo_root=tmp_path, now_ts=now, no_refresh=True)
        assert r["char_count"] <= HARD_MAX_CHARS
        assert r["est_tokens"] <= HARD_MAX_TOKENS

    tight = compile_agent_context(role="builder", scope="memory_os", repo_root=tmp_path, now_ts=now, max_chars=700, no_refresh=True)
    assert tight["char_count"] <= 700


# ---------------------------------------------------------------------------
# Deliverable 2: scripts/dispatch_worker.py
# ---------------------------------------------------------------------------

def test_dispatch_worker_dry_run_live_rebind_and_rollback_on_failure(tmp_path: Path) -> None:
    now = 1_800_000_000.0
    _seed_isolated_repo(tmp_path, now_ts=now)
    leases_file = tmp_path / "state" / "leases.json"

    # 1. --dry-run verifies lease + compiles brief + prints payload WITHOUT HTTP POST & cleans up lease
    p_dry = subprocess.run(
        [
            sys.executable,
            str(DISPATCH_SCRIPT),
            "--role",
            "builder",
            "--title",
            "Dry Run Worker",
            "--task",
            "Implement isolated dry-run check.",
            "--path",
            "scripts/sample_target.py",
            "--repo-root",
            str(tmp_path),
            "--leases-file",
            str(leases_file),
            "--no-refresh",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    dry_out = json.loads(p_dry.stdout)
    assert dry_out["ok"] is True
    assert dry_out["dry_run"] is True
    assert dry_out["http_posted"] is False
    assert dry_out["no_clipboard"] is True
    assert dry_out["lease_released_after_dry_run"] is True
    assert dry_out["brief_chars"] <= HARD_MAX_CHARS
    assert "ELEMENTAL_NO_CLIPBOARD=1" in dry_out["payload_preview"]["prompt"][0]["text"]
    _, st_after_dry = status_leases(leases_file)
    assert st_after_dry["active_count"] == 0

    # 2. Mock LS server: HTTP 500 -> cleanly rolls back lease (0 dangling leases!)
    server_mode = {"fail": True}
    received_calls: list[dict[str, Any]] = []

    class _MockLS(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            received_calls.append(body)
            if server_mode["fail"]:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b"simulated failure")
                return
            data = json.dumps({"conversation": {"id": "spawned-worker-conv-42"}}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = HTTPServer(("127.0.0.1", 0), _MockLS)
    port = srv.server_address[1]
    thr = threading.Thread(target=srv.serve_forever, daemon=True)
    thr.start()
    try:
        env = os.environ.copy()
        env.update(
            {
                "ANTIGRAVITY_LS_ADDRESS": f"127.0.0.1:{port}",
                "ANTIGRAVITY_CSRF_TOKEN": "csrf-test",
                "ANTIGRAVITY_PROJECT_ID": "proj-station-v2",
            }
        )
        p_fail = subprocess.run(
            [
                sys.executable,
                str(DISPATCH_SCRIPT),
                "--role",
                "builder",
                "--title",
                "Failing Dispatch",
                "--task",
                "Should roll back lease on HTTP 500.",
                "--path",
                "scripts/sample_target.py",
                "--repo-root",
                str(tmp_path),
                "--leases-file",
                str(leases_file),
                "--no-refresh",
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        assert p_fail.returncode == 2
        fail_out = json.loads(p_fail.stdout)
        assert fail_out["ok"] is False
        assert fail_out["lease_rolled_back"] is True
        _, st_after_fail = status_leases(leases_file)
        assert st_after_fail["active_count"] == 0, "Failed dispatch leaked a dangling lease!"

        # 3. Live success -> rebinds lease atomically to spawned conversation.id
        server_mode["fail"] = False
        p_ok = subprocess.run(
            [
                sys.executable,
                str(DISPATCH_SCRIPT),
                "--role",
                "builder",
                "--title",
                "Live Worker Dispatch",
                "--task",
                "Build cleanly.",
                "--path",
                "scripts/sample_target.py",
                "--repo-root",
                str(tmp_path),
                "--leases-file",
                str(leases_file),
                "--no-refresh",
            ],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        ok_out = json.loads(p_ok.stdout)
        assert ok_out["ok"] is True
        assert ok_out["dispatched"] is True
        assert ok_out["conversation_id"] == "spawned-worker-conv-42"
        assert ok_out["lease_owner_conv_id"] == "spawned-worker-conv-42"
        _, st_live = status_leases(leases_file)
        assert st_live["active_count"] == 1
        assert st_live["active_leases"][0]["owner_conv_id"] == "spawned-worker-conv-42"

        # 4. Second overlapping worker is BLOCKED before HTTP POST!
        calls_before = len(received_calls)
        p_col = subprocess.run(
            [
                sys.executable,
                str(DISPATCH_SCRIPT),
                "--role",
                "builder",
                "--title",
                "Colliding Worker",
                "--task",
                "Should fail lease check before POST.",
                "--path",
                "scripts/sample_target.py",
                "--repo-root",
                str(tmp_path),
                "--leases-file",
                str(leases_file),
                "--no-refresh",
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        assert p_col.returncode == 2
        assert len(received_calls) == calls_before, "Colliding dispatch must NOT call CreateConversation!"
    finally:
        srv.shutdown()


# ---------------------------------------------------------------------------
# Deliverables 4 & 5: router_hook.py + ~/.gemini/config/hooks.json
# ---------------------------------------------------------------------------

def test_hooks_json_and_router_hook_session_start_lease_guard_and_ceo_classification(tmp_path: Path) -> None:
    # Deliverable 5: hooks.json valid JSON with SessionStart + PreToolUse + PostToolUse + PostInvocation
    cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    router_cfg = cfg["elemental-router-v3"]
    for ev in ("SessionStart", "PreToolUse", "PostToolUse", "PostInvocation"):
        assert ev in router_cfg, f"Missing {ev} in hooks.json"
    assert str(ROUTER_HOOK) in json.dumps(router_cfg["SessionStart"])

    now = time.time()
    _seed_isolated_repo(tmp_path, now_ts=now)
    state_dir = tmp_path / "hook_state"
    leases_file = tmp_path / "state" / "leases.json"
    base_env = {
        "ROUTER_HOOK_STATE_DIR": str(state_dir),
        "STATION_REPO_ROOT": str(tmp_path),
        "STATION_LEASES_FILE": str(leases_file),
        "ELEMENTAL_NO_CLIPBOARD": "",
    }

    # Acquire an active lease for owner-conv-1 on scripts/sample_target.py
    rc_acq, _ = acquire_lease(
        leases_file,
        owner_conv_id="owner-conv-1",
        paths=["scripts/sample_target.py"],
        repo_root=tmp_path,
        ttl_sec=600.0,
    )
    assert rc_acq == 0

    # 1. SessionStart runs <200ms, rc=0, injects live world_state + active lease header
    rc_ss, out_ss, ms_ss = _run_router_hook(
        {"hookEventName": "SessionStart", "conversationId": "new-session-1", "cwd": str(tmp_path)},
        env_overrides=base_env,
    )
    assert rc_ss == 0
    assert ms_ss < 200.0, f"SessionStart took {ms_ss:.1f}ms (>=200ms budget)"
    ss_text = json.dumps(out_ss)
    assert "SessionStart Live Context" in ss_text
    assert "owner-conv-1" in ss_text

    # 2. P1 Binary Gate: PreToolUse denies edit_file/write_file from ANOTHER conv_id, allows owner!
    target_abs = str(tmp_path / "scripts" / "sample_target.py")
    for tool in ("edit_file", "write_file"):
        rc_d, out_d, _ = _run_router_hook(
            {
                "hookEventName": "PreToolUse",
                "conversationId": "other-conv-2",
                "toolCall": {"name": tool, "args": {"Path": target_abs}},
            },
            env_overrides=base_env,
        )
        assert rc_d == 0
        assert out_d["decision"] == "deny", f"{tool} by non-owner should be denied: {out_d}"
        assert "owner-conv-1" in out_d["reason"]

        rc_a, out_a, _ = _run_router_hook(
            {
                "hookEventName": "PreToolUse",
                "conversationId": "owner-conv-1",
                "toolCall": {"name": tool, "args": {"Path": target_abs}},
            },
            env_overrides=base_env,
        )
        assert rc_a == 0
        assert out_a["decision"] == "allow", f"{tool} by lease owner should be allowed: {out_a}"

    # 3. Fail-open guarantees: empty conv_id, corrupt leases.json, missing leases.json, expired lease ALL allow!
    rc_empty, out_empty, _ = _run_router_hook(
        {
            "hookEventName": "PreToolUse",
            "conversationId": "",
            "toolCall": {"name": "edit_file", "args": {"Path": target_abs}},
        },
        env_overrides=base_env,
    )
    assert rc_empty == 0 and out_empty["decision"] == "allow"

    corrupt_leases = tmp_path / "state" / "corrupt_leases.json"
    corrupt_leases.write_text("{NOT VALID JSON", encoding="utf-8")
    rc_cor, out_cor, _ = _run_router_hook(
        {
            "hookEventName": "PreToolUse",
            "conversationId": "other-conv-2",
            "toolCall": {"name": "edit_file", "args": {"Path": target_abs}},
        },
        env_overrides={**base_env, "STATION_LEASES_FILE": str(corrupt_leases)},
    )
    assert rc_cor == 0 and out_cor["decision"] == "allow"

    expired_leases = tmp_path / "state" / "expired_leases.json"
    _write_json(
        expired_leases,
        {
            "schema_version": "1.0.0",
            "leases": {
                "old": {
                    "owner_conv_id": "owner-conv-1",
                    "paths": ["scripts/sample_target.py"],
                    "expires_at_ts": time.time() - 60,
                }
            },
        },
    )
    rc_exp, out_exp, _ = _run_router_hook(
        {
            "hookEventName": "PreToolUse",
            "conversationId": "other-conv-2",
            "toolCall": {"name": "edit_file", "args": {"Path": target_abs}},
        },
        env_overrides={**base_env, "STATION_LEASES_FILE": str(expired_leases)},
    )
    assert rc_exp == 0 and out_exp["decision"] == "allow"

    # 4. P1 Binary Gate: Neon CEO session whose prompt mentions ops/worker.md is classified as is_worker=False!
    tp = tmp_path / "ceo_transcript.jsonl"
    tp.write_text(
        json.dumps({"type": "USER", "content": "Read ops/worker.md and check our worker fleet status."})
        + "\n"
        + json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 2000, "cache_read_tokens": 165000})
        + "\n",
        encoding="utf-8",
    )
    rc_pi, out_pi, _ = _run_router_hook(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "ceo-neon-mentions-worker-md",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(tp),
        },
        env_overrides=base_env,
    )
    assert rc_pi == 0
    pi_blob = json.dumps(out_pi)
    assert "--ceo-shift" in pi_blob, f"Neon CEO mentioning ops/worker.md was misclassified as worker! got={pi_blob}"
    assert "worker context reached" not in pi_blob

    # 5. PostToolUse synthetic stdin check writes atomically into isolated state_dir and exits 0
    bad_py = tmp_path / "bad_syntax.py"
    bad_py.write_text("def broken(:\n    pass\n", encoding="utf-8")
    rc_pt, out_pt, _ = _run_router_hook(
        {
            "hookEventName": "PostToolUse",
            "conversationId": "conv-post-test",
            "toolCall": {"name": "write_file", "args": {"Path": str(bad_py)}},
        },
        env_overrides=base_env,
    )
    assert rc_pt == 0 and out_pt == {}
    assert (state_dir / "hook_audit.jsonl").is_file()


# ---------------------------------------------------------------------------
# Deliverable 6: handoff_relay.py (scoped LATEST_<slug>.md, path validation, station_mem, <2KB CEO delta)
# ---------------------------------------------------------------------------

def test_handoff_relay_path_validation_scoped_latest_station_mem_and_ceo_delta(tmp_path: Path) -> None:
    assert HANDOFF_SYMLINK.is_symlink()
    assert HANDOFF_SYMLINK.resolve() == HANDOFF_RELAY.resolve()

    now = time.time()
    _seed_isolated_repo(tmp_path, now_ts=now)
    # Copy real station_mem.py into temp repo so best-effort append writes ONLY to tmp_path!
    (tmp_path / "scripts" / "station_mem.py").write_text(STATION_MEM_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")

    hdir = tmp_path / "handoffs"
    hdir.mkdir(parents=True, exist_ok=True)
    ceo_latest = hdir / "LATEST_ceo.md"
    ceo_sentinel = "CEO_LATEST_SENTINEL_MUST_NOT_BE_CLOBBERED\n"
    ceo_latest.write_text(ceo_sentinel, encoding="utf-8")

    # 1. P1 Binary Gate: Rejects handoff citing non-existent repo path `evals/gold.json`
    bad_hf = tmp_path / "BAD_HANDOFF.md"
    bad_hf.write_text(
        "# Bad Handoff\n"
        "## Goal\nVerify path existence validation rejects missing repo paths before archiving.\n"
        "## Verified Done\n- Updated `evals/gold.json` with new test cases.\n"
        "## Constraints\n- Zero-click lock active and ELEMENTAL_NO_CLIPBOARD=1 enforced.\n"
        "## Next Step\n- Run verification suite.\n",
        encoding="utf-8",
    )
    p_bad = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(bad_hf),
            "--title",
            "Worker Bad Path",
            "--repo-root",
            str(tmp_path),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
        ],
        capture_output=True,
        text=True,
    )
    assert p_bad.returncode == 2
    bad_out = json.loads(p_bad.stdout)
    assert bad_out["ok"] is False
    assert any("evals/gold.json" in err for err in bad_out["validation_errors"])
    assert ceo_latest.read_text(encoding="utf-8") == ceo_sentinel
    assert not (hdir / "LATEST_worker-bad-path.md").exists()

    # 2. P1 Binary Gate: Valid worker handoff writes LATEST_<slug>.md WITHOUT touching LATEST_ceo.md + appends to station_mem
    good_hf = tmp_path / "GOOD_HANDOFF.md"
    good_hf.write_text(
        "# Good Worker Handoff\n"
        "## Goal\nShip scoped handoff pointer and append verified event into isolated Station Memory OS ledger.\n"
        "## Verified Done\n- Validated `evals/gold.jsonl` and `scripts/sample_target.py` on disk.\n"
        "## Constraints\n- ELEMENTAL_NO_CLIPBOARD=1 active; never touch LATEST_ceo.md.\n"
        "## Next Step\n- Hand off cleanly to independent verifier.\n",
        encoding="utf-8",
    )
    p_good = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(good_hf),
            "--title",
            "P1 Builder Slice",
            "--conversation-id",
            "conv-p1-builder-999",
            "--repo-root",
            str(tmp_path),
            "--handoff-dir",
            str(hdir),
            "--allow-ephemeral-station-mem",
            "--no-clipboard",
            "--no-notify",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    good_out = json.loads(p_good.stdout)
    assert good_out["ok"] is True
    assert good_out["scope_slug"] == "p1-builder-slice"
    assert good_out["latest_path"] == str(hdir / "LATEST_p1-builder-slice.md")
    assert Path(good_out["latest_path"]).is_file()
    assert ceo_latest.read_text(encoding="utf-8") == ceo_sentinel, "Worker handoff clobbered LATEST_ceo.md!"
    assert good_out["station_mem_appended"] is True
    decisions_text = (tmp_path / "state" / "decisions.jsonl").read_text(encoding="utf-8")
    assert "conv-p1-builder-999" in decisions_text

    # 3. <2 KB CEO delta shift auto-compaction + LATEST_ceo.md update + pin-swap preserved
    bloat_hf = tmp_path / "BLOATED_CEO.md"
    bloat_body = "\n".join(f"- Historical narrative line {i}: verified `scripts/sample_target.py` cleanly." for i in range(60))
    bloat_hf.write_text(
        "# CEO Shift\n"
        f"## Goal\nMaintain ultra-thin CEO thread.\n{bloat_body}\n"
        "## Verified Done\n- Checked `evals/gold.jsonl`.\n"
        "## Constraints\n- Zero-click lock active.\n"
        "## Next Step\n- Review P1 receipt.\n",
        encoding="utf-8",
    )
    assert len(bloat_hf.read_bytes()) > 2048
    p_ceo = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(bloat_hf),
            "--title",
            "CEO Command Center · Delta Test",
            "--ceo-shift",
            "--conversation-id",
            "conv-ceo-delta-1",
            "--repo-root",
            str(tmp_path),
            "--handoff-dir",
            str(hdir),
            "--no-notify",
            "--no-station-mem",
        ],
        capture_output=True,
        text=True,
        check=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("ANTIGRAVITY_LS_ADDRESS")},
    )
    ceo_out = json.loads(p_ceo.stdout)
    assert ceo_out["ok"] is True
    assert ceo_out["scope_slug"] == "ceo"
    assert ceo_out["no_clipboard"] is True
    assert ceo_out["ceo_delta_under_2kb"] is True
    assert ceo_out["ceo_delta_compacted"] is True
    assert ceo_out["handoff_bytes"] <= 2048
    assert Path(ceo_out["full_archive_path"]).is_file()
    assert len(ceo_latest.read_bytes()) <= 2048
    assert "compile_agent_context.py --role ceo" in ceo_out["resume_prompt"]


# ---------------------------------------------------------------------------
# Fix Round 1 Red-Team Regression Tests (Covering ALL Verified Findings 0..8)
# ---------------------------------------------------------------------------

def test_p1_finding0_router_hook_fail_open_malformed_stdin_and_corrupt_state(tmp_path: Path) -> None:
    state_dir = tmp_path / "hook_state"
    state_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({"ROUTER_HOOK_STATE_DIR": str(state_dir), "STATION_REPO_ROOT": str(tmp_path)})

    # 1. Valid non-dict JSON stdin payloads must exit 0 cleanly (fail-open)
    for raw_in in ("null", "[]", "123", '"hello"', "true"):
        proc = subprocess.run(
            [sys.executable, str(ROUTER_HOOK)],
            input=raw_in,
            text=True,
            capture_output=True,
            env=env,
            timeout=5,
        )
        assert proc.returncode == 0, f"router_hook crashed on stdin={raw_in!r}: {proc.stderr}"
        assert json.loads(proc.stdout) == {}

    # 2. Non-dict toolCall on PreToolUse / PostToolUse must fail open with exit 0
    for payload in (
        {"hookEventName": "PreToolUse", "conversationId": "c-bad-tc", "toolCall": "bad"},
        {"hookEventName": "PreToolUse", "conversationId": "c-bad-tc", "toolCall": 123},
        {"hookEventName": "PostToolUse", "conversationId": "c-bad-tc", "toolCall": 123},
        {"hookEventName": "PostToolUse", "conversationId": "c-bad-tc", "toolCall": ["bad"]},
    ):
        rc, out, _ = _run_router_hook(payload, env_overrides={"ROUTER_HOOK_STATE_DIR": str(state_dir)})
        assert rc == 0
        if payload["hookEventName"] == "PreToolUse":
            assert out.get("decision") == "allow"

    # 3. Corrupt compact_state.json, nudge_queue.jsonl, hook_audit.jsonl, and transcriptPath must fail open
    (state_dir / "compact_state.json").write_text(json.dumps({"c-corrupt": "not_an_int"}), encoding="utf-8")
    (state_dir / "nudge_queue.jsonl").write_text("null\n[]\n123\n", encoding="utf-8")
    (state_dir / "hook_audit.jsonl").write_text("null\n[]\n", encoding="utf-8")
    bad_tp = tmp_path / "bad_transcript.jsonl"
    bad_tp.write_text(
        'null\n[]\n{"type": "PLANNER_RESPONSE", "input_tokens": "bad", "cache_read_tokens": "also_bad"}\n',
        encoding="utf-8",
    )
    rc_pi, _, _ = _run_router_hook(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c-corrupt",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(bad_tp),
        },
        env_overrides={"ROUTER_HOOK_STATE_DIR": str(state_dir)},
    )
    assert rc_pi == 0

    # 4. Existing banned-model deny and rtk rewrite remain intact
    rc_ban, out_ban, _ = _run_router_hook(
        {
            "hookEventName": "PreToolUse",
            "toolCall": {"name": "invoke_subagent", "args": {"Model": "flash_lite"}},
        },
        env_overrides={"ROUTER_HOOK_STATE_DIR": str(state_dir)},
    )
    assert rc_ban == 0 and out_ban["decision"] == "deny"

    rc_rtk, out_rtk, _ = _run_router_hook(
        {
            "hookEventName": "PreToolUse",
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
        },
        env_overrides={"ROUTER_HOOK_STATE_DIR": str(state_dir)},
    )
    assert rc_rtk == 0 and out_rtk["decision"] == "allow"
    if Path("/opt/homebrew/bin/rtk").is_file():
        assert "/opt/homebrew/bin/rtk" in out_rtk.get("overwrite", {}).get("CommandLine", "")


def test_p1_finding1_refinery_hardware_lock_no_split_brain(tmp_path: Path) -> None:
    lock_dir = tmp_path / "locks"
    leases_file = tmp_path / "state" / "leases.json"

    # 1. Unified P2 lease blocks legacy acquire_lock('P2') — zero clobbering
    rc_u, _ = acquire_lease(leases_file, owner_conv_id="conv_unified", resources=["P2"], repo_root=tmp_path)
    assert rc_u == 0
    rc_leg, leg = acquire_lock(lock_dir, "P2", owner="conv_legacy", leases_file=leases_file)
    assert rc_leg == 2 and leg["reason"] == "LOCK_HELD" and leg["holder"] == "conv_unified"
    _, st_after = status_leases(leases_file)
    p2_leases = [x for x in st_after["active_leases"] if "P2" in (x.get("resources") or [])]
    assert len(p2_leases) == 1 and p2_leases[0]["owner_conv_id"] == "conv_unified"

    # 2. Legacy release_lock('P4', owner='attacker') MUST NOT delete unified P4 lease
    rc_u4, _ = acquire_lease(leases_file, owner_conv_id="conv_unified_2", resources=["P4"], repo_root=tmp_path)
    assert rc_u4 == 0
    rc_atk, atk = release_lock(lock_dir, "P4", owner="attacker", leases_file=leases_file)
    assert rc_atk == 2 and atk["reason"] == "NOT_OWNER" and atk["holder"] == "conv_unified_2"
    _, st_p4 = status_leases(leases_file)
    assert any(x["owner_conv_id"] == "conv_unified_2" and "P4" in (x.get("resources") or []) for x in st_p4["active_leases"])

    # 3. Legitimate owner can release unified P4 lease cleanly via release_lock
    rc_own, own_res = release_lock(lock_dir, "P4", owner="conv_unified_2", leases_file=leases_file)
    assert rc_own == 0 and own_res["released"] is True
    _, st_p4_free = status_leases(leases_file)
    assert not any("P4" in (x.get("resources") or []) for x in st_p4_free["active_leases"])

    # 4. Mixed lease (hardware + paths) owned by another conv is protected even against force release_lock
    rc_m, m_res = acquire_lease(
        leases_file,
        owner_conv_id="conv_mixed",
        resources=["P1"],
        paths=["scripts/sample_target.py"],
        repo_root=tmp_path,
    )
    assert rc_m == 0
    rc_m_acq, m_acq = acquire_lock(lock_dir, "P1", owner="conv_legacy", leases_file=leases_file)
    assert rc_m_acq == 2 and m_acq["reason"] == "LOCK_HELD"
    rc_m_force, m_force = release_lock(lock_dir, "P1", owner="attacker", force=True, leases_file=leases_file)
    assert rc_m_force == 2 and m_force["reason"] == "NOT_OWNER"
    _, st_locks = status_locks(lock_dir, "P1", leases_file=leases_file)
    assert st_locks["resources"]["P1"]["state"] == "HELD" and st_locks["resources"]["P1"]["owner"] == "conv_mixed"

    # 5. Reverse flow: legacy acquire_lock -> unified acquire_lease blocks -> unified release_lease frees -> legacy acquire succeeds
    rc_l, _ = acquire_lock(lock_dir, "chrome-19922", owner="conv_leg_1", leases_file=leases_file)
    assert rc_l == 0
    rc_u_col, u_col = acquire_lease(leases_file, owner_conv_id="conv_uni_2", resources=["chrome-19922"], repo_root=tmp_path)
    assert rc_u_col == 2 and u_col["reason"] == "LEASE_COLLISION"
    rc_u_rel, _ = release_lease(leases_file, owner_conv_id="conv_leg_1", resources=["chrome-19922"], repo_root=tmp_path)
    assert rc_u_rel == 0
    rc_l2, _ = acquire_lock(lock_dir, "chrome-19922", owner="conv_leg_2", leases_file=leases_file)
    assert rc_l2 == 0


def test_p1_finding2_path_traversal_normalization_and_exact_glob_overlap(tmp_path: Path) -> None:
    _seed_isolated_repo(tmp_path, now_ts=time.time())
    leases_file = tmp_path / "state" / "leases.json"
    state_dir = tmp_path / "hook_state"

    # 1. Relative traversal normalization
    assert normalize_lease_path("scripts/./sample_target.py", repo_root=tmp_path) == "scripts/sample_target.py"
    assert normalize_lease_path("scripts/../scripts/sample_target.py", repo_root=tmp_path) == "scripts/sample_target.py"
    assert normalize_lease_path("scripts/a/b/../../sample_target.py", repo_root=tmp_path) == "scripts/sample_target.py"

    # 2. Collision detection on traversed paths in BOTH station_refinery and router_hook PreToolUse
    rc_acq, _ = acquire_lease(
        leases_file,
        owner_conv_id="owner-conv-1",
        paths=["scripts/sample_target.py"],
        repo_root=tmp_path,
        ttl_sec=600.0,
    )
    assert rc_acq == 0
    for trav in ("scripts/./sample_target.py", "scripts/../scripts/sample_target.py"):
        hit = check_path_collision(leases_file, trav, "other-conv-2", repo_root=tmp_path)
        assert hit is not None and hit["owner_conv_id"] == "owner-conv-1"

        rc_d, out_d, _ = _run_router_hook(
            {
                "hookEventName": "PreToolUse",
                "conversationId": "other-conv-2",
                "cwd": str(tmp_path),
                "toolCall": {"name": "edit_file", "args": {"Path": trav}},
            },
            env_overrides={
                "ROUTER_HOOK_STATE_DIR": str(state_dir),
                "STATION_REPO_ROOT": str(tmp_path),
                "STATION_LEASES_FILE": str(leases_file),
            },
        )
        assert rc_d == 0 and out_d["decision"] == "deny", f"Traversal bypass allowed for {trav}: {out_d}"

        rc_a, out_a, _ = _run_router_hook(
            {
                "hookEventName": "PreToolUse",
                "conversationId": "owner-conv-1",
                "cwd": str(tmp_path),
                "toolCall": {"name": "edit_file", "args": {"Path": trav}},
            },
            env_overrides={
                "ROUTER_HOOK_STATE_DIR": str(state_dir),
                "STATION_REPO_ROOT": str(tmp_path),
                "STATION_LEASES_FILE": str(leases_file),
            },
        )
        assert rc_a == 0 and out_a["decision"] == "allow"

    # 3. Exact glob/directory overlap positive and negative matrix (all 5 verifier misses + disjoint checks)
    must_overlap = [
        ("scripts/**/*.py", "scripts/hq1"),
        ("scripts/*/foo.py", "scripts/hq1"),
        ("scripts/test_*.py", "scripts/*_p1.py"),
        ("scripts/*.py", "scripts/foo.*"),
        ("scripts/[0-9]*.py", "scripts/*0.py"),
        ("scripts/./foo.py", "scripts/../scripts/foo.py"),
    ]
    for a, b in must_overlap:
        assert patterns_overlap(a, b) is True, f"Expected overlap: {a!r} vs {b!r}"
        assert patterns_overlap(b, a) is True, f"Expected symmetric overlap: {b!r} vs {a!r}"

    must_disjoint = [
        ("scripts/hq1", "scripts/hq10/gate.py"),
        ("scripts/*.py", "scripts/*.json"),
        ("scripts/[a-z]*.py", "scripts/[0-9]*.py"),
        ("scripts/*/*.py", "scripts/foo.py"),
        ("scripts/hq1/*.py", "scripts/hq1/sub"),
    ]
    for a, b in must_disjoint:
        assert patterns_overlap(a, b) is False, f"Expected disjoint: {a!r} vs {b!r}"
        assert patterns_overlap(b, a) is False, f"Expected symmetric disjoint: {b!r} vs {a!r}"


def test_p1_finding3_compile_agent_context_worker_md_line1_stale_no_refresh_and_corrupt_types(tmp_path: Path) -> None:
    now = 1_800_000_000.0
    _seed_isolated_repo(tmp_path, now_ts=now)

    # Gap (a): ops/worker.md line-1 universal kickoff contract across ALL 5 roles + zero duplication in dispatch_worker
    expected_line1 = f"MANDATORY FIRST READ: Read {(tmp_path / 'ops' / 'worker.md').as_posix()} before anything else."
    for role in ("ceo", "builder", "verifier", "auditor", "phone_op"):
        res = compile_agent_context(role=role, scope="memory_os", repo_root=tmp_path, now_ts=now, no_refresh=True)
        assert res["brief_markdown"].splitlines()[0] == expected_line1, f"Missing line-1 ops/worker.md for role={role}"
        assert res["char_count"] <= HARD_MAX_CHARS
        assert res["est_tokens"] <= HARD_MAX_TOKENS

    p_dry = subprocess.run(
        [
            sys.executable,
            str(DISPATCH_SCRIPT),
            "--role",
            "builder",
            "--title",
            "Line1 Dedup Check",
            "--task",
            "Verify line 1 is not duplicated.",
            "--repo-root",
            str(tmp_path),
            "--leases-file",
            str(tmp_path / "state" / "leases.json"),
            "--no-refresh",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    dry_prompt = json.loads(p_dry.stdout)["payload_preview"]["prompt"][0]["text"]
    assert dry_prompt.splitlines()[0] == expected_line1
    assert dry_prompt.count("MANDATORY FIRST READ:") == 1

    # Gap (b): 51h-expired world_state.json under --no-refresh MUST fail closed (never emit stale 777777)
    stale_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 51 * 3600))
    _write_json(
        tmp_path / "state" / "world_state.json",
        {
            "schema_version": "1.0.0",
            "as_of_utc": stale_iso,
            "ttl_s": 300,
            "git": {"head": "538f1fe", "branch": "feat/station-v3-core", "dirty_tracked": 0, "untracked": 0},
            "hard_locks": {
                "morocco_dev_clicks": {"value": 777777, "as_of_utc": stale_iso, "max_age_s": 1800, "freshness_state": "FRESH"},
                "p2_wifi_on": {"value": 0, "as_of_utc": stale_iso, "max_age_s": 900, "freshness_state": "FRESH"},
                "p4_wifi_on": {"value": 0, "as_of_utc": stale_iso, "max_age_s": 900, "freshness_state": "FRESH"},
                "marisol_ab_frozen": True,
                "maya_active_count": 0,
            },
            "fleet_health": {"immune_overall_status": "HEALTHY", "p0_count": 0, "p1_count": 0, "phones_ssh_ok": {"P1": True}},
            "kpis": {
                "revenue_30d_mature_usd": {"value": 777777, "as_of_utc": stale_iso, "max_age_s": 1800, "freshness_state": "FRESH"},
                "flow_credits_remaining": {"value": 777777, "as_of_utc": stale_iso, "max_age_s": 21600, "freshness_state": "FRESH"},
                "company_os_truth_score": {"value": 99.9, "as_of_utc": stale_iso, "max_age_s": 1800, "freshness_state": "FRESH"},
                "company_os_verdict": "PASS",
            },
            "expired_refused_fields": [],
        },
    )
    stale_res = compile_agent_context(role="builder", repo_root=tmp_path, now_ts=now, no_refresh=True)
    assert stale_res["ok"] is True
    assert stale_res["world_state_expired_refused"] is True
    assert "777777" not in stale_res["brief_markdown"], "Stale value leaked under --no-refresh!"
    assert "EXPIRED_REFUSED" in stale_res["brief_markdown"]
    assert "kpis.revenue_30d_mature_usd" in stale_res["expired_refused_fields"]

    # Gap (c): Corrupt field types in world_state.json and discoveries.jsonl fail safely without crashing
    _write_json(
        tmp_path / "state" / "world_state.json",
        {
            "as_of_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 10)),
            "ttl_s": "not_a_number",
            "git": "not_a_dict",
            "hard_locks": ["not", "a", "dict"],
            "fleet_health": 123,
            "kpis": "broken",
            "expired_refused_fields": 456,
            "open_p0_blockers": "broken",
        },
    )
    (tmp_path / "state" / "discoveries.jsonl").write_text(
        json.dumps({"ts": "bad_float", "producer_conv_id": "conv-x", "summary": "corrupt ts safe"}) + "\n",
        encoding="utf-8",
    )
    corrupt_res = compile_agent_context(role="builder", repo_root=tmp_path, now_ts=now, no_refresh=True)
    assert corrupt_res["ok"] is True
    assert corrupt_res["world_state_expired_refused"] is True


def test_p1_finding4_and_p2_finding5_handoff_relay_spaced_abs_paths_and_ceo_slug_protection(tmp_path: Path) -> None:
    spaced_repo = tmp_path / "Station v2"
    _seed_isolated_repo(spaced_repo, now_ts=time.time())
    hdir = tmp_path / "handoffs"
    hdir.mkdir(parents=True, exist_ok=True)
    ceo_latest = hdir / "LATEST_ceo.md"
    ceo_sentinel = "CEO_LATEST_MUST_SURVIVE_HIJACK\n"
    ceo_latest.write_text(ceo_sentinel, encoding="utf-8")

    # 1. Finding 4 (P1 #5): Absolute missing path inside space-containing workspace MUST fail closed (rc=2)
    missing_abs = f"{spaced_repo.as_posix()}/evals/gold.json"
    bad_abs_hf = tmp_path / "BAD_ABS_HANDOFF.md"
    bad_abs_hf.write_text(
        "# Bad Absolute Path Handoff\n"
        "## Goal\nEnsure space-containing absolute repo paths are validated on disk before archiving.\n"
        f"## Verified Done\n- Updated `{missing_abs}` with regression rows.\n"
        "## Constraints\n- ELEMENTAL_NO_CLIPBOARD=1 active.\n"
        "## Next Step\n- Verify handoff validation.\n",
        encoding="utf-8",
    )
    p_bad_abs = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(bad_abs_hf),
            "--title",
            "Spaced Path Check",
            "--repo-root",
            str(spaced_repo),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
            "--no-station-mem",
        ],
        capture_output=True,
        text=True,
    )
    assert p_bad_abs.returncode == 2, f"Missing spaced absolute path bypassed validator: {p_bad_abs.stdout}"
    bad_abs_out = json.loads(p_bad_abs.stdout)
    assert any("evals/gold.json" in err for err in bad_abs_out["validation_errors"])

    # Also test URL-encoded file:// link inside spaced repo
    bad_uri_hf = tmp_path / "BAD_URI_HANDOFF.md"
    bad_uri_hf.write_text(
        "# Bad File URI Handoff\n"
        "## Goal\nEnsure URL-encoded file links inside space-containing workspaces are validated.\n"
        f"## Verified Done\n- Checked [gold.json](file://{spaced_repo.as_posix().replace(' ', '%20')}/evals/gold.json#L1-L5).\n"
        "## Constraints\n- ELEMENTAL_NO_CLIPBOARD=1 active.\n"
        "## Next Step\n- Verify handoff validation.\n",
        encoding="utf-8",
    )
    p_bad_uri = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(bad_uri_hf),
            "--title",
            "Spaced URI Check",
            "--repo-root",
            str(spaced_repo),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
            "--no-station-mem",
        ],
        capture_output=True,
        text=True,
    )
    assert p_bad_uri.returncode == 2

    # 2. Valid existing absolute path inside spaced repo passes AND Finding 5 (P2 #6) blocks --scope-slug ceo hijack
    good_abs = f"{spaced_repo.as_posix()}/evals/gold.jsonl"
    hijack_hf = tmp_path / "HIJACK_CEO_SLUG.md"
    hijack_hf.write_text(
        "# Worker Hijack Attempt\n"
        "## Goal\nVerify explicit --scope-slug ceo without --ceo-shift cannot overwrite LATEST_ceo.md.\n"
        f"## Verified Done\n- Verified existing `{good_abs}` on disk.\n"
        "## Constraints\n- ELEMENTAL_NO_CLIPBOARD=1 active.\n"
        "## Next Step\n- Confirm LATEST_ceo.md untouched.\n",
        encoding="utf-8",
    )
    p_hijack = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(hijack_hf),
            "--title",
            "Worker Hijack",
            "--scope-slug",
            "ceo",
            "--repo-root",
            str(spaced_repo),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
            "--no-station-mem",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    hijack_out = json.loads(p_hijack.stdout)
    assert hijack_out["ok"] is True
    assert hijack_out["scope_slug"] == "worker-ceo"
    assert hijack_out["latest_path"] == str(hdir / "LATEST_worker-ceo.md")
    assert ceo_latest.read_text(encoding="utf-8") == ceo_sentinel, "--scope-slug ceo clobbered LATEST_ceo.md!"


def test_p2_finding6_multi_conv_exclude_no_starvation(tmp_path: Path) -> None:
    now = 1_800_000_000.0
    _seed_isolated_repo(tmp_path, now_ts=now)

    # Append 2 older clean events and 35 newer noisy events across 2 excluded builders
    for idx in range(2):
        append_decision(
            tmp_path,
            {
                "event_id": f"evt_clean_survivor_{idx}",
                "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 7200 + idx)),
                "kind": "DECISION",
                "severity": "P1",
                "entities": ["starvation_check"],
                "scopes": ["starvation_check"],
                "summary": f"CLEAN_SURVIVOR_EVENT_{idx} must survive multi-conv exclusion.",
                "evidence_paths": ["scripts/sample_target.py"],
                "producer_role": "ceo",
                "producer_conv_id": "conv-clean-survivor",
            },
        )
    for idx in range(35):
        noisy_conv = "builder_b1" if idx % 2 == 0 else "builder_b2"
        append_decision(
            tmp_path,
            {
                "event_id": f"evt_noisy_{idx}",
                "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 100 + idx)),
                "kind": "DECISION",
                "severity": "INFO",
                "entities": ["starvation_check"],
                "scopes": ["starvation_check"],
                "summary": f"NOISY_EXCLUDED_BUILDER_EVENT_{idx}",
                "evidence_paths": ["scripts/sample_target.py"],
                "producer_role": "builder",
                "producer_conv_id": noisy_conv,
            },
        )
    rebuild_ledger(tmp_path)

    res = compile_agent_context(
        role="verifier",
        scope="starvation_check",
        exclude_conv=["builder_b1", "builder_b2"],
        repo_root=tmp_path,
        now_ts=now,
        no_refresh=True,
    )
    assert res["ok"] is True
    assert res["ledger_events_count"] >= 2
    assert all(ev["producer_conv_id"] not in ("builder_b1", "builder_b2") for ev in res["ledger_events"])
    assert "CLEAN_SURVIVOR_EVENT_0" in res["brief_markdown"]
    assert "CLEAN_SURVIVOR_EVENT_1" in res["brief_markdown"]
    assert "NOISY_EXCLUDED_BUILDER_EVENT_" not in res["brief_markdown"]


def test_p2_finding7_router_hook_standalone_neon_worker_classification(tmp_path: Path) -> None:
    state_dir = tmp_path / "hook_state"
    base_env = {"ROUTER_HOOK_STATE_DIR": str(state_dir), "STATION_REPO_ROOT": str(tmp_path)}

    # 1. Standalone Neon verifier (launched outside dispatch_worker.py) must classify as worker (NO CEO Auto-Shift)
    ver_tp = tmp_path / "standalone_neon_verifier.jsonl"
    ver_tp.write_text(
        json.dumps(
            {
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>\nMANDATORY FIRST READ: Read ops/worker.md\n\nROLE: Fresh Independent Adversarial Verifier\n</USER_REQUEST>",
            }
        )
        + "\n"
        + json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 3000, "cache_read_tokens": 165000})
        + "\n",
        encoding="utf-8",
    )
    rc_v, out_v, _ = _run_router_hook(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "standalone-neon-verifier-1",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(ver_tp),
        },
        env_overrides=base_env,
    )
    assert rc_v == 0
    blob_v = json.dumps(out_v)
    assert "worker context reached" in blob_v
    assert "--ceo-shift" not in blob_v

    # 2. Standalone Neon fix worker with bold/backtick markdown ROLE header must classify as worker
    fix_tp = tmp_path / "standalone_neon_fix_worker.jsonl"
    fix_tp.write_text(
        json.dumps(
            {
                "type": "USER_INPUT",
                "content": "MANDATORY FIRST READ: Read ops/worker.md\n\nROLE: **Fresh `0k` Fix Worker — Station Memory OS P1**",
            }
        )
        + "\n"
        + json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 3000, "cache_read_tokens": 165000})
        + "\n",
        encoding="utf-8",
    )
    rc_f, out_f, _ = _run_router_hook(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "standalone-neon-fix-worker-2",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(fix_tp),
        },
        env_overrides=base_env,
    )
    assert rc_f == 0
    blob_f = json.dumps(out_f)
    assert "worker context reached" in blob_f
    assert "--ceo-shift" not in blob_f

    # 3. Neon CEO with explicit ROLE: CEO Command Center remains classified as CEO
    ceo_tp = tmp_path / "neon_ceo_role.jsonl"
    ceo_tp.write_text(
        json.dumps(
            {
                "type": "USER_INPUT",
                "content": "ROLE: CEO Command Center — supervise workers and ops/worker.md rollout",
            }
        )
        + "\n"
        + json.dumps({"type": "PLANNER_RESPONSE", "input_tokens": 3000, "cache_read_tokens": 165000})
        + "\n",
        encoding="utf-8",
    )
    rc_c, out_c, _ = _run_router_hook(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "neon-ceo-explicit-3",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(ceo_tp),
        },
        env_overrides=base_env,
    )
    assert rc_c == 0
    blob_c = json.dumps(out_c)
    assert "--ceo-shift" in blob_c
    assert "worker context reached" not in blob_c


# ---------------------------------------------------------------------------
# Fix Round 2 Adversarial Regression Tests (NEW-P1-1 + NEW-P2-1..4)
# ---------------------------------------------------------------------------


def test_r2_new_p1_1_refinery_lock_no_deadlock_after_reacquire_or_rebind(tmp_path: Path) -> None:
    lock_dir = tmp_path / "locks"
    leases_file = tmp_path / "state" / "leases.json"

    # A4-1: acquire_lock(A) -> release_lease(A) -> acquire_lease(B) -> acquire_lock(B) + release_lock(B)
    rc_a, _ = acquire_lock(lock_dir, "chrome-19922", owner="owner_A", leases_file=leases_file)
    assert rc_a == 0
    rc_ra, _ = release_lease(leases_file, owner_conv_id="owner_A", lease_id="chrome-19922", repo_root=tmp_path)
    assert rc_ra == 0
    rc_ub, _ = acquire_lease(leases_file, owner_conv_id="owner_B", resources=["chrome-19922"], repo_root=tmp_path)
    assert rc_ub == 0

    # Stale owner_A must be blocked by authoritative leases.json on BOTH acquire_lock and release_lock
    rc_aa, res_aa = acquire_lock(lock_dir, "chrome-19922", owner="owner_A", leases_file=leases_file)
    assert rc_aa == 2 and res_aa["reason"] == "LOCK_HELD" and res_aa["holder"] == "owner_B"
    rc_rfa, res_rfa = release_lock(lock_dir, "chrome-19922", owner="owner_A", leases_file=leases_file)
    assert rc_rfa == 2 and res_rfa["reason"] == "NOT_OWNER" and res_rfa["holder"] == "owner_B"

    # Active owner_B must NOT be locked out by stale chrome-19922.lock.json (owner_A)
    rc_ab, res_ab = acquire_lock(lock_dir, "chrome-19922", owner="owner_B", leases_file=leases_file)
    assert rc_ab == 0 and res_ab["acquired"] is True and res_ab["refreshed"] is True and res_ab["owner"] == "owner_B"
    _, st_b = status_locks(lock_dir, "chrome-19922", leases_file=leases_file)
    assert st_b["resources"]["chrome-19922"]["state"] == "HELD"
    assert st_b["resources"]["chrome-19922"]["owner"] == "owner_B"
    rc_rb, res_rb = release_lock(lock_dir, "chrome-19922", owner="owner_B", leases_file=leases_file)
    assert rc_rb == 0 and res_rb["released"] is True and res_rb["previous_owner"] == "owner_B"
    assert not (lock_dir / "chrome-19922.lock.json").exists()

    # A4-2: Direct release_lock(B) immediately after unified release_lease(A) + acquire_lease(B) (without re-calling acquire_lock)
    assert acquire_lock(lock_dir, "chrome-19922", owner="owner_A", leases_file=leases_file)[0] == 0
    assert release_lease(leases_file, owner_conv_id="owner_A", lease_id="chrome-19922", repo_root=tmp_path)[0] == 0
    assert acquire_lease(leases_file, owner_conv_id="owner_B", resources=["chrome-19922"], repo_root=tmp_path)[0] == 0
    rc_direct, res_direct = release_lock(lock_dir, "chrome-19922", owner="owner_B", leases_file=leases_file)
    assert rc_direct == 0 and res_direct["released"] is True and res_direct["previous_owner"] == "owner_B"
    assert not (lock_dir / "chrome-19922.lock.json").exists()

    # A5: acquire_lock(A) -> rebind_lease_owner(A -> B) -> release_lock(B) succeeds while owner_A is rejected
    assert acquire_lock(lock_dir, "git-commit", owner="owner_A", leases_file=leases_file)[0] == 0
    rc_reb, reb = rebind_lease_owner(
        leases_file, lease_id="git-commit", old_owner_conv_id="owner_A", new_owner_conv_id="owner_B"
    )
    assert rc_reb == 0 and reb["rebound"] is True
    rc_ra2, res_ra2 = release_lock(lock_dir, "git-commit", owner="owner_A", leases_file=leases_file)
    assert rc_ra2 == 2 and res_ra2["reason"] == "NOT_OWNER" and res_ra2["holder"] == "owner_B"
    rc_rb2, res_rb2 = release_lock(lock_dir, "git-commit", owner="owner_B", leases_file=leases_file)
    assert rc_rb2 == 0 and res_rb2["released"] is True and res_rb2["previous_owner"] == "owner_B"
    assert not (lock_dir / "git-commit.lock.json").exists()

    # Custom lease_id refresh via acquire_lock does NOT duplicate lease entries in state/leases.json
    assert acquire_lock(lock_dir, "P2", owner="owner_A", leases_file=leases_file)[0] == 0
    assert release_lease(leases_file, owner_conv_id="owner_A", lease_id="P2", repo_root=tmp_path)[0] == 0
    assert (
        acquire_lease(
            leases_file, owner_conv_id="owner_B", resources=["P2"], lease_id="custom-p2", repo_root=tmp_path
        )[0]
        == 0
    )
    assert acquire_lock(lock_dir, "P2", owner="owner_B", ttl_sec=600.0, leases_file=leases_file)[0] == 0
    _, st_ls = status_leases(leases_file)
    p2_active = [x for x in st_ls["active_leases"] if "P2" in (x.get("resources") or [])]
    assert len(p2_active) == 1 and p2_active[0]["lease_id"] == "custom-p2"
    assert release_lock(lock_dir, "P2", owner="owner_B", leases_file=leases_file)[0] == 0

    # Unsynced legacy lock (written with leases_file=None) is still protected
    assert acquire_lock(lock_dir, "P4", owner="legacy_only", leases_file=None)[0] == 0
    rc_unsync, res_unsync = acquire_lock(lock_dir, "P4", owner="intruder", leases_file=leases_file)
    assert rc_unsync == 2 and res_unsync["reason"] == "LOCK_HELD" and res_unsync["holder"] == "legacy_only"


def test_r2_new_p2_1_corrupt_expires_at_ts_and_malformed_leases_entries(tmp_path: Path) -> None:
    now = time.time()
    _seed_isolated_repo(tmp_path, now_ts=now)
    leases_file = tmp_path / "state" / "leases.json"
    lock_dir = tmp_path / "locks"
    state_dir = tmp_path / "hook_state"

    _write_json(
        leases_file,
        {
            "schema_version": "1.0.0",
            "leases": {
                "bad_str": {"expires_at_ts": "bad", "owner_conv_id": "c1", "paths": ["scripts/a.py"]},
                "bad_nan": {"expires_at_ts": "NaN", "owner_conv_id": "c2", "paths": ["scripts/b.py"]},
                "bad_inf": {"expires_at_ts": "Infinity", "owner_conv_id": "c3", "paths": ["scripts/c.py"]},
                "bad_bool": {"expires_at_ts": True, "owner_conv_id": "c4", "paths": ["scripts/d.py"]},
                "bad_types": {"expires_at_ts": now + 300, "owner_conv_id": "c5", "resources": 123, "paths": 42},
                "not_a_dict": "corrupt_string_entry",
                "valid_live": {
                    "lease_id": "valid_live",
                    "kind": "path",
                    "owner_conv_id": "live-owner",
                    "paths": ["scripts/sample_target.py"],
                    "expires_at_ts": now + 600,
                },
            },
        },
    )

    # status_leases, status_locks, check_path_collision, compile_agent_context, and router_hook must ALL survive
    rc_st, st = status_leases(leases_file, include_expired=True, now_ts=now)
    assert rc_st == 0 and st["active_count"] == 2  # bad_types (finite future ts) + valid_live
    assert st["expired_count"] == 4  # bad_str, bad_nan, bad_inf, bad_bool

    rc_lk, _ = status_locks(lock_dir, leases_file=leases_file)
    assert rc_lk == 0

    hit = check_path_collision(leases_file, "scripts/sample_target.py", "other-conv", repo_root=tmp_path, now_ts=now)
    assert hit is not None and hit["owner_conv_id"] == "live-owner"

    ctx = compile_agent_context(role="builder", scope="memory_os", repo_root=tmp_path, now_ts=now, no_refresh=True)
    assert ctx["ok"] is True

    # router_hook PreToolUse + SessionStart must survive corrupt "Infinity"/True/bad entries without OverflowError/ValueError
    env_h = {
        "ROUTER_HOOK_STATE_DIR": str(state_dir),
        "STATION_REPO_ROOT": str(tmp_path),
        "STATION_LEASES_FILE": str(leases_file),
    }
    rc_ss, out_ss, _ = _run_router_hook({"hookEventName": "SessionStart", "cwd": str(tmp_path)}, env_overrides=env_h)
    assert rc_ss == 0 and isinstance(out_ss, dict)
    rc_pt, out_pt, _ = _run_router_hook(
        {
            "hookEventName": "PreToolUse",
            "conversationId": "other-conv",
            "cwd": str(tmp_path),
            "toolCall": {"name": "edit_file", "args": {"Path": "scripts/c.py"}},
        },
        env_overrides=env_h,
    )
    assert rc_pt == 0 and out_pt["decision"] == "allow"

    # acquire_lease safely prunes all corrupt non-finite/non-numeric entries
    rc_acq, acq = acquire_lease(
        leases_file, owner_conv_id="fresh-conv", paths=["scripts/new_file.py"], repo_root=tmp_path, now_ts=now
    )
    assert rc_acq == 0
    for k in ("bad_str", "bad_nan", "bad_inf", "bad_bool", "not_a_dict"):
        assert k in acq["recovered_stale"]

    # Legacy .lock.json with corrupt expires_at_ts="bad" is safely recovered on acquire_lock
    _write_json(lock_dir / "P1.lock.json", {"resource": "P1", "owner": "dead", "expires_at_ts": "bad"})
    rc_p1, res_p1 = acquire_lock(lock_dir, "P1", owner="fresh-conv", leases_file=leases_file)
    assert rc_p1 == 0 and res_p1["acquired"] is True


def test_r2_new_p2_2_relative_symlink_escaping_glob_and_trailing_slash_dotdir(tmp_path: Path) -> None:
    _seed_isolated_repo(tmp_path, now_ts=time.time())
    (tmp_path / "scripts" / "sub").mkdir(parents=True, exist_ok=True)
    os.symlink(tmp_path / "scripts", tmp_path / "alias_scripts")
    os.symlink(tmp_path / "scripts" / "sub", tmp_path / "alias_sub")

    leases_file = tmp_path / "state" / "leases.json"
    state_dir = tmp_path / "hook_state"

    # (a) Relative paths traversing an in-repo symlink normalize identically to real path
    assert normalize_lease_path("alias_scripts/sample_target.py", repo_root=tmp_path) == "scripts/sample_target.py"
    assert normalize_lease_path("alias_sub/../sample_target.py", repo_root=tmp_path) == "scripts/sample_target.py"
    assert patterns_overlap("scripts/sample_target.py", "alias_scripts/sample_target.py", repo_root=tmp_path) is True

    # (b) Relative escaping globs & symlinked globs resolve static prefix segments
    escaping_glob = f"../{tmp_path.name}/scripts/*.py"
    assert normalize_lease_path(escaping_glob, repo_root=tmp_path) == "scripts/*.py"
    assert normalize_lease_path("alias_scripts/*.py", repo_root=tmp_path) == "scripts/*.py"
    assert normalize_lease_path(f"{tmp_path.as_posix()}/alias_scripts/*.py", repo_root=tmp_path) == "scripts/*.py"
    assert patterns_overlap(escaping_glob, "scripts/sample_target.py", repo_root=tmp_path) is True
    assert patterns_overlap("alias_scripts/*.py", "scripts/sample_target.py", repo_root=tmp_path) is True

    # router_hook PreToolUse denies relative symlink path AND escaping-glob lease
    rc_l1, _ = acquire_lease(
        leases_file, owner_conv_id="owner-sym", paths=["scripts/sample_target.py"], repo_root=tmp_path
    )
    assert rc_l1 == 0
    env_h = {
        "ROUTER_HOOK_STATE_DIR": str(state_dir),
        "STATION_REPO_ROOT": str(tmp_path),
        "STATION_LEASES_FILE": str(leases_file),
    }
    for alias_target in ("alias_scripts/sample_target.py", "alias_sub/../sample_target.py"):
        rc_d, out_d, _ = _run_router_hook(
            {
                "hookEventName": "PreToolUse",
                "conversationId": "intruder-sym",
                "cwd": str(tmp_path),
                "toolCall": {"name": "edit_file", "args": {"Path": alias_target}},
            },
            env_overrides=env_h,
        )
        assert rc_d == 0 and out_d["decision"] == "deny", f"Expected deny for {alias_target}: {out_d}"
        rc_a, out_a, _ = _run_router_hook(
            {
                "hookEventName": "PreToolUse",
                "conversationId": "owner-sym",
                "cwd": str(tmp_path),
                "toolCall": {"name": "edit_file", "args": {"Path": alias_target}},
            },
            env_overrides=env_h,
        )
        assert rc_a == 0 and out_a["decision"] == "allow"

    # Lease stored as escaping glob still blocks edit_file in router_hook even if written raw to leases.json
    _write_json(
        leases_file,
        {
            "schema_version": "1.0.0",
            "leases": {
                "raw_esc": {
                    "lease_id": "raw_esc",
                    "kind": "path",
                    "owner_conv_id": "owner-glob",
                    "paths": [escaping_glob],
                    "expires_at_ts": time.time() + 600,
                }
            },
        },
    )
    rc_g, out_g, _ = _run_router_hook(
        {
            "hookEventName": "PreToolUse",
            "conversationId": "intruder-glob",
            "cwd": str(tmp_path),
            "toolCall": {"name": "edit_file", "args": {"Path": "alias_scripts/sample_target.py"}},
        },
        env_overrides=env_h,
    )
    assert rc_g == 0 and out_g["decision"] == "deny"

    # (c) Explicit trailing slash on a non-existent dot-extension directory preserves directory semantics
    assert patterns_overlap("scripts/foo.d/", "scripts/foo.d/bar.py", repo_root=tmp_path) is True
    assert patterns_overlap("scripts/foo.d/bar.py", "scripts/foo.d/", repo_root=tmp_path) is True
    assert patterns_overlap("scripts/foo.d/", "scripts/*/*.py", repo_root=tmp_path) is True
    assert patterns_overlap("scripts/*/*.py", "scripts/foo.d/", repo_root=tmp_path) is True
    assert patterns_overlap("scripts/foo.d/", "scripts/foo.d2/bar.py", repo_root=tmp_path) is False
    # Concrete file without trailing slash remains disjoint from deeper glob
    assert patterns_overlap("scripts/foo.py", "scripts/*/*.py", repo_root=tmp_path) is False

    # Unified acquire_lease collision between 'scripts/foo.d/' and 'scripts/foo.d/bar.py'
    leases_file_c = tmp_path / "state" / "leases_dotdir.json"
    assert acquire_lease(leases_file_c, owner_conv_id="owner-d1", paths=["scripts/foo.d/"], repo_root=tmp_path)[0] == 0
    rc_dc, res_dc = acquire_lease(
        leases_file_c, owner_conv_id="owner-d2", paths=["scripts/foo.d/bar.py"], repo_root=tmp_path
    )
    assert rc_dc == 2 and res_dc["reason"] == "LEASE_COLLISION"


def test_r2_new_p2_3_handoff_relay_symlinked_repo_root_cited_path_validation(tmp_path: Path) -> None:
    real_repo = tmp_path / "real_store" / "Station v2"
    _seed_isolated_repo(real_repo, now_ts=time.time())
    link_parent = tmp_path / "symlink_mount"
    link_parent.mkdir(parents=True, exist_ok=True)
    symlink_repo = link_parent / "Station v2"
    os.symlink(real_repo, symlink_repo)
    hdir = tmp_path / "handoffs"

    # 1. Broken absolute path cited via symlinked --repo-root MUST fail closed with rc=2
    bad_hf = tmp_path / "SYMLINK_BAD.md"
    bad_hf.write_text(
        "# Symlink Bad Path\n"
        "## Goal\nVerify symlinked --repo-root does not bypass broken absolute path validation.\n"
        f"## Verified Done\n- Checked `{symlink_repo.as_posix()}/evals/gold.json` on disk.\n"
        "## Constraints\n- ELEMENTAL_NO_CLIPBOARD=1 active.\n"
        "## Next Step\n- Reject non-existent path.\n",
        encoding="utf-8",
    )
    p_bad = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(bad_hf),
            "--title",
            "Symlink Bad",
            "--repo-root",
            str(symlink_repo),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
            "--no-station-mem",
        ],
        capture_output=True,
        text=True,
    )
    assert p_bad.returncode == 2, f"Symlinked --repo-root bypassed path check: {p_bad.stdout}"
    bad_out = json.loads(p_bad.stdout)
    assert any("evals/gold.json" in err for err in bad_out["validation_errors"])

    # 2. Broken macOS /var/... logical alias (when tmp_path resolves under /private/var/...) MUST also fail closed
    real_str = os.path.realpath(str(real_repo))
    if real_str.startswith("/private/var/"):
        var_alias = real_str[len("/private") :]
        mac_bad_hf = tmp_path / "MACOS_VAR_BAD.md"
        mac_bad_hf.write_text(
            "# macOS Var Alias Bad Path\n"
            "## Goal\nVerify /var symlinked --repo-root rejects missing path.\n"
            f"## Verified Done\n- Cited {var_alias}/evals/gold.json in summary.\n"
            "## Constraints\n- Zero-click lock active.\n"
            "## Next Step\n- Expect rc=2 rejection.\n",
            encoding="utf-8",
        )
        p_mac = subprocess.run(
            [
                sys.executable,
                str(HANDOFF_RELAY),
                "--file",
                str(mac_bad_hf),
                "--title",
                "macOS Var Alias Bad",
                "--repo-root",
                var_alias,
                "--handoff-dir",
                str(hdir),
                "--no-clipboard",
                "--no-notify",
                "--no-station-mem",
            ],
            capture_output=True,
            text=True,
        )
        assert p_mac.returncode == 2, f"/var alias bypassed path check: {p_mac.stdout}"

    # 3. Valid existing file cited through symlinked --repo-root MUST pass with rc=0
    good_hf = tmp_path / "SYMLINK_GOOD.md"
    good_hf.write_text(
        "# Symlink Good Path\n"
        "## Goal\nVerify valid existing path under symlinked --repo-root passes cleanly.\n"
        f"## Verified Done\n- Verified `{symlink_repo.as_posix()}/evals/gold.jsonl#L1-L5` on disk.\n"
        "## Constraints\n- ELEMENTAL_NO_CLIPBOARD=1 active.\n"
        "## Next Step\n- Proceed to next check.\n",
        encoding="utf-8",
    )
    p_good = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(good_hf),
            "--title",
            "Symlink Good",
            "--repo-root",
            str(symlink_repo),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
            "--no-station-mem",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(p_good.stdout)["ok"] is True


def test_r2_new_p2_4_handoff_relay_ephemeral_handoff_dir_never_poisons_ledger(tmp_path: Path) -> None:
    _seed_isolated_repo(tmp_path, now_ts=time.time())
    (tmp_path / "scripts" / "station_mem.py").write_text(STATION_MEM_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")

    hdir = tmp_path / "ephemeral_handoffs"
    hf = tmp_path / "EPHEM_HANDOFF.md"
    hf.write_text(
        "# Ephemeral Guard Test\n"
        "## Goal\nVerify ephemeral --handoff-dir skips station_mem append automatically.\n"
        "## Verified Done\n- Checked `evals/gold.jsonl` on disk.\n"
        "## Constraints\n- Never poison state/decisions.jsonl with temp archive paths.\n"
        "## Next Step\n- Confirm skipped_ephemeral_handoff_dir.\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["ANTIGRAVITY_CONVERSATION_ID"] = "conv-ephem-guard-test"
    env["ELEMENTAL_NO_CLIPBOARD"] = "1"

    # 1. Isolated repo + ephemeral --handoff-dir WITHOUT --no-station-mem -> skips append automatically
    before_iso = (tmp_path / "state" / "decisions.jsonl").read_bytes()
    p_iso = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(hf),
            "--title",
            "Ephemeral Guard Iso",
            "--repo-root",
            str(tmp_path),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    out_iso = json.loads(p_iso.stdout)
    assert out_iso["ok"] is True
    assert out_iso["station_mem_appended"] is False
    assert out_iso["station_mem_detail"] == "skipped_ephemeral_handoff_dir"
    assert (tmp_path / "state" / "decisions.jsonl").read_bytes() == before_iso

    # 2. Real REPO_ROOT + ephemeral --handoff-dir WITHOUT --no-station-mem -> real state/decisions.jsonl 100% UNCHANGED
    real_decisions = REPO_ROOT / "state" / "decisions.jsonl"
    before_real = real_decisions.read_bytes()
    p_real = subprocess.run(
        [
            sys.executable,
            str(HANDOFF_RELAY),
            "--file",
            str(hf),
            "--title",
            "Ephemeral Guard Real Repo",
            "--repo-root",
            str(REPO_ROOT),
            "--handoff-dir",
            str(hdir),
            "--no-clipboard",
            "--no-notify",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    out_real = json.loads(p_real.stdout)
    assert out_real["ok"] is True
    assert out_real["station_mem_appended"] is False
    assert out_real["station_mem_detail"] == "skipped_ephemeral_handoff_dir"
    assert real_decisions.read_bytes() == before_real, "Real state/decisions.jsonl was mutated by ephemeral handoff dir!"
