#!/usr/bin/env python3
"""
dispatch_worker.py — Station Memory OS v1 Atomic Worker Dispatcher (Zero-Collision, --no-clipboard).

Performs a single atomic dispatch sequence:
  1. Validates model against Elemental v4.0 sanctioned allowlist (fail-closed on retired/banned tiers).
  2. Acquires exclusive hardware and/or code-path/glob leases in state/leases.json via scripts/station_refinery.py.
  3. Compiles a <=10,000-char (<=2,500 est tokens) role-scoped brief via scripts/compile_agent_context.py.
  4. POSTs directly to http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/CreateConversation
     with ELEMENTAL_NO_CLIPBOARD=1 / --no-clipboard enforced.
  5. Rebinds the provisional lease owner to the spawned conversation.id atomically under flock, OR
     cleanly rolls back / releases the lease if dispatch fails (or after --dry-run preview).

Zero external dependencies, zero daemons, $0.00 spend, zero pbcopy calls.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(DEFAULT_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEFAULT_REPO_ROOT))

from scripts.compile_agent_context import HARD_MAX_CHARS, VALID_ROLES, compile_agent_context  # noqa: E402
from scripts.station_refinery import (  # noqa: E402
    DEFAULT_LEASE_TTL_S,
    MANAGED_RESOURCES,
    acquire_lease,
    rebind_lease_owner,
    release_lease,
)

# Strict allowlist of Elemental v4.0 sanctioned tiers (no retired/banned strings in code)
SANCTIONED_MODELS = frozenset(
    {
        "flash",
        "pro",
        "inherit",
        "gemini-4-hydrogen-xhigh",
        "gemini-4-neon-xhigh",
        "gemini-4-neon-high",
        "gemini-4-carbon-high",
    }
)


def _post_create_conversation(
    ls_addr: str,
    csrf_token: str,
    payload: dict[str, Any],
    *,
    timeout_s: float = 10.0,
) -> tuple[dict[str, Any] | None, str | None, int | None]:
    url = f"http://{ls_addr}/product.v1.ConversationService/CreateConversation"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf_token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            code = getattr(resp, "status", 200)
        body = json.loads(raw)
        conv = body.get("conversation") if isinstance(body, dict) else None
        if isinstance(conv, dict) and str(conv.get("id") or "").strip():
            return conv, None, int(code)
        return None, f"Unexpected CreateConversation response (missing conversation.id): {raw[:200]}", int(code)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        return None, f"HTTP {exc.code}: {err_body or exc.reason}", int(exc.code)
    except Exception as exc:
        return None, str(exc), None


def _build_worker_prompt(
    *,
    repo_root: Path,
    role: str,
    brief_markdown: str,
    task_text: str,
    lease_info: dict[str, Any] | None,
) -> str:
    worker_md = (repo_root / "ops" / "worker.md").as_posix()
    lease_lines: list[str] = []
    if lease_info is not None:
        lease_lines.append(
            f"- Active Exclusive Lease: id={lease_info.get('lease_id')} | ttl={int(lease_info.get('ttl_sec') or 0)}s | "
            f"hw={lease_info.get('resources') or []} | paths={lease_info.get('paths') or []}"
        )
    else:
        lease_lines.append("- Active Exclusive Lease: (read-only / no write lease acquired)")

    first_line = f"MANDATORY FIRST READ: Read {worker_md} before anything else."
    brief_body = brief_markdown.strip()
    if brief_body.startswith(first_line):
        brief_body = brief_body[len(first_line) :].lstrip("\n")

    sections = [
        first_line,
        "",
        "## DISPATCH RUNTIME LOCKS (ENFORCED)",
        f"- role: {role}",
        "- clipboard: ELEMENTAL_NO_CLIPBOARD=1 / --no-clipboard (NEVER call pbcopy)",
        "- spend: $0.00 | new_daemons: 0 | git: NEVER commit/push directly to origin/main",
        *lease_lines,
        "",
        brief_body,
        "",
        "## ASSIGNED MISSION TASK",
        task_text.strip(),
        "",
    ]
    return "\n".join(sections)


def dispatch_worker(
    *,
    role: str,
    title: str,
    task_text: str,
    scope: list[str] | None = None,
    paths: list[str] | None = None,
    resources: list[str] | None = None,
    exclude_conv: list[str] | None = None,
    model: str = "flash",
    ttl_sec: float = DEFAULT_LEASE_TTL_S,
    lease_id: str | None = None,
    owner_hint: str | None = None,
    repo_root: Path = DEFAULT_REPO_ROOT,
    leases_file: Path | None = None,
    dry_run: bool = False,
    no_refresh: bool = False,
    timeout_s: float = 10.0,
    now_ts: float | None = None,
) -> tuple[int, dict[str, Any]]:
    """Atomically acquire lease -> compile brief -> POST CreateConversation (with rollback on error)."""
    # Force ELEMENTAL_NO_CLIPBOARD=1 in current process environment for complete safety
    os.environ["ELEMENTAL_NO_CLIPBOARD"] = "1"

    role_norm = str(role or "").strip().lower()
    if role_norm not in VALID_ROLES:
        return 2, {"ok": False, "dispatched": False, "error": f"Invalid role '{role}'; valid={VALID_ROLES}"}

    model_norm = str(model or "").strip().lower()
    if model_norm not in SANCTIONED_MODELS:
        return 2, {
            "ok": False,
            "dispatched": False,
            "error": f"Model '{model}' is not in Elemental v4.0 sanctioned allowlist: {sorted(SANCTIONED_MODELS)}",
        }

    title_clean = str(title or "").strip()
    task_clean = str(task_text or "").strip()
    if not title_clean or not task_clean:
        return 2, {"ok": False, "dispatched": False, "error": "title and task_text must be non-empty"}

    resolved_leases_file = leases_file if leases_file is not None else (repo_root / "state" / "leases.json")
    req_paths = [str(p).strip() for p in (paths or []) if str(p).strip()]
    req_resources = [str(r).strip() for r in (resources or []) if str(r).strip()]
    scope_list = [str(s).strip() for s in (scope or []) if str(s).strip()]
    if not scope_list and (req_paths or req_resources):
        scope_list = [*req_resources, *req_paths]

    provisional_owner = str(owner_hint or "").strip() or f"dispatch_{uuid.uuid4().hex[:10]}"
    acquired_lease: dict[str, Any] | None = None
    needs_lease = bool(req_paths or req_resources)

    def _rollback_lease() -> bool:
        if acquired_lease is None:
            return False
        rc_rel, _ = release_lease(
            resolved_leases_file,
            owner_conv_id=provisional_owner,
            lease_id=str(acquired_lease["lease_id"]),
            repo_root=repo_root,
            now_ts=now_ts,
        )
        return rc_rel == 0

    # Step 1: Atomic lease acquisition (fail-closed on ANY collision BEFORE HTTP POST)
    if needs_lease:
        rc_acq, acq_res = acquire_lease(
            resolved_leases_file,
            owner_conv_id=provisional_owner,
            resources=req_resources,
            paths=req_paths,
            scope=",".join(scope_list)[:120],
            role=role_norm,
            purpose=title_clean[:120],
            ttl_sec=ttl_sec,
            lease_id=lease_id,
            repo_root=repo_root,
            now_ts=now_ts,
        )
        if rc_acq != 0:
            return 2, {
                "ok": False,
                "dispatched": False,
                "stage": "lease_acquire",
                "error": acq_res.get("error") or acq_res.get("reason") or "Lease acquisition failed",
                "lease_result": acq_res,
                "no_clipboard": True,
            }
        acquired_lease = acq_res["lease"]

    # Step 2: Compile scoped brief (roll back lease if compilation fails)
    try:
        compiled = compile_agent_context(
            role=role_norm,
            scope=scope_list,
            exclude_conv=exclude_conv,
            repo_root=repo_root,
            now_ts=now_ts,
            max_chars=HARD_MAX_CHARS,
            no_refresh=no_refresh,
        )
    except Exception as exc:
        rolled_back = _rollback_lease()
        return 2, {
            "ok": False,
            "dispatched": False,
            "stage": "compile_brief",
            "error": str(exc),
            "lease_rolled_back": rolled_back,
            "no_clipboard": True,
        }

    # Step 3: Build CreateConversation payload
    worker_prompt = _build_worker_prompt(
        repo_root=repo_root,
        role=role_norm,
        brief_markdown=compiled["brief_markdown"],
        task_text=task_clean,
        lease_info=acquired_lease,
    )
    project_id = os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()
    ls_addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf_token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()

    http_payload: dict[str, Any] = {
        "title": title_clean,
        "model": model_norm,
        "tags": [f"role-{role_norm}", "station-memory-os", "no-clipboard"],
        "prompt": [{"text": worker_prompt}],
    }
    if project_id:
        http_payload["projectId"] = project_id

    endpoint = f"http://{ls_addr or '$ANTIGRAVITY_LS_ADDRESS'}/product.v1.ConversationService/CreateConversation"

    # Step 4: Dry-run path — release provisional lease cleanly & print payload without HTTP POST
    if dry_run:
        released = _rollback_lease()
        return 0, {
            "ok": True,
            "dry_run": True,
            "dispatched": False,
            "http_posted": False,
            "endpoint": endpoint,
            "role": role_norm,
            "model": model_norm,
            "no_clipboard": True,
            "elemental_no_clipboard_env": os.environ.get("ELEMENTAL_NO_CLIPBOARD"),
            "lease_verified": needs_lease,
            "lease_id": acquired_lease["lease_id"] if acquired_lease else None,
            "lease_released_after_dry_run": released,
            "leases_file": str(resolved_leases_file),
            "brief_chars": compiled["char_count"],
            "brief_est_tokens": compiled["est_tokens"],
            "excluded_conv_ids": compiled["exclude_conv_ids"],
            "excluded_events_count": compiled["excluded_events_count"],
            "payload_preview": http_payload,
        }

    # Step 5: Live HTTP POST (roll back provisional lease on ANY failure!)
    if not ls_addr or not csrf_token:
        rolled_back = _rollback_lease()
        return 2, {
            "ok": False,
            "dispatched": False,
            "stage": "http_preflight",
            "error": "Missing ANTIGRAVITY_LS_ADDRESS or ANTIGRAVITY_CSRF_TOKEN in environment",
            "lease_rolled_back": rolled_back,
            "no_clipboard": True,
        }

    conv, err, status_code = _post_create_conversation(ls_addr, csrf_token, http_payload, timeout_s=timeout_s)
    if conv is None:
        rolled_back = _rollback_lease()
        return 2, {
            "ok": False,
            "dispatched": False,
            "stage": "http_post",
            "http_status": status_code,
            "error": err or "CreateConversation failed",
            "lease_rolled_back": rolled_back,
            "no_clipboard": True,
        }

    new_conv_id = str(conv["id"]).strip()
    rebound_lease: dict[str, Any] | None = None
    rebind_warning: str | None = None
    if acquired_lease is not None:
        rc_reb, reb_res = rebind_lease_owner(
            resolved_leases_file,
            lease_id=str(acquired_lease["lease_id"]),
            old_owner_conv_id=provisional_owner,
            new_owner_conv_id=new_conv_id,
            ttl_sec=ttl_sec,
            now_ts=now_ts,
        )
        if rc_reb == 0:
            rebound_lease = reb_res.get("lease")
        else:
            rebind_warning = f"Lease rebind failed ({reb_res}); provisional owner={provisional_owner}"

    result: dict[str, Any] = {
        "ok": True,
        "dry_run": False,
        "dispatched": True,
        "http_posted": True,
        "http_status": status_code,
        "conversation_id": new_conv_id,
        "conversation_link": f"[{title_clean}](conversation://{new_conv_id})",
        "role": role_norm,
        "model": model_norm,
        "no_clipboard": True,
        "elemental_no_clipboard_env": os.environ.get("ELEMENTAL_NO_CLIPBOARD"),
        "leases_file": str(resolved_leases_file),
        "lease_id": (rebound_lease or acquired_lease or {}).get("lease_id"),
        "lease_owner_conv_id": (rebound_lease or {}).get("owner_conv_id"),
        "brief_chars": compiled["char_count"],
        "brief_est_tokens": compiled["est_tokens"],
        "excluded_conv_ids": compiled["exclude_conv_ids"],
    }
    if rebind_warning:
        result["rebind_warning"] = rebind_warning
    return 0, result


def main() -> int:
    ap = argparse.ArgumentParser(description="Station Memory OS v1 Atomic Worker Dispatcher")
    ap.add_argument("--role", default="builder", choices=VALID_ROLES)
    ap.add_argument("--title", required=True, help="Clean standalone conversation title")
    ap.add_argument("--task", default=None, help="Inline task instructions for the worker")
    ap.add_argument("--task-file", type=Path, default=None, help="Path to markdown/text file with task instructions")
    ap.add_argument("--scope", action="append", default=[], help="Comma-separated or repeatable scope paths/topics")
    ap.add_argument("--path", action="append", default=[], help="Code path or glob pattern to lease exclusively")
    ap.add_argument("--resource", action="append", default=[], choices=MANAGED_RESOURCES, help="Hardware resource to lease exclusively")
    ap.add_argument("--exclude-conv", action="append", default=[], help="Exclude conversation ID(s) for blind verification")
    ap.add_argument("--model", default="flash", help=f"Sanctioned Elemental v4.0 model ({', '.join(sorted(SANCTIONED_MODELS))})")
    ap.add_argument("--ttl", type=float, default=DEFAULT_LEASE_TTL_S, help="Lease TTL in seconds (default 1800s = 30m)")
    ap.add_argument("--lease-id", default=None, help="Optional explicit lease ID")
    ap.add_argument("--owner", default=None, help="Optional provisional lease owner ID")
    ap.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    ap.add_argument("--leases-file", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true", help="Verify lease + compile brief + print payload without HTTP POST")
    ap.add_argument("--no-clipboard", action="store_true", default=True, help="Enforce ELEMENTAL_NO_CLIPBOARD=1 (always active)")
    ap.add_argument("--no-refresh", action="store_true", help="Do not lazily recompile state/world_state.json")
    ap.add_argument("--timeout", type=float, default=10.0, help="HTTP timeout in seconds")
    ap.add_argument("--json", action="store_true", help="Emit JSON receipt (default)")
    args = ap.parse_args()

    task_text = args.task or ""
    if args.task_file is not None:
        if not args.task_file.is_file():
            print(json.dumps({"ok": False, "error": f"task-file not found: {args.task_file}"}))
            return 2
        task_text = args.task_file.read_text(encoding="utf-8", errors="replace")

    rc, res = dispatch_worker(
        role=args.role,
        title=args.title,
        task_text=task_text,
        scope=args.scope,
        paths=args.path,
        resources=args.resource,
        exclude_conv=args.exclude_conv,
        model=args.model,
        ttl_sec=args.ttl,
        lease_id=args.lease_id,
        owner_hint=args.owner,
        repo_root=args.repo_root.resolve(),
        leases_file=args.leases_file.resolve() if args.leases_file is not None else None,
        dry_run=args.dry_run,
        no_refresh=args.no_refresh,
        timeout_s=args.timeout,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
