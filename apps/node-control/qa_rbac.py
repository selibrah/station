#!/usr/bin/env python3
"""
Phase 2 RBAC, Multi-Operator Account Scoping & Immutable SHA-256 Audit Chain.

Roles:
  - owner: Full fleet, secrets, alerts config, fleet provisioning, RBAC admin, all pages ("*").
  - qa_manager: Scoped strictly to `assigned_pages` (e.g. ["elena", "hector", "marisol"]).
      Can inspect, approve/reject Reels, resolve locked sends, reply to Client Notes,
      reset page breakers, and freeze ONLY their assigned pages. Blocked (403) from
      other operators' pages, secrets, provisioning, and RBAC administration.

Storage:
  - `data/rbac.json` (mode 0600): PBKDF2-HMAC-SHA256 operator credentials + assigned_pages + token_ver.
  - `data/qa_audit.jsonl`: Append-only SHA-256 hash-chained audit trail with full tamper verification.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
RBAC_FILE = DATA_DIR / "rbac.json"
QA_AUDIT_FILE = DATA_DIR / "qa_audit.jsonl"

VALID_ROLES = ("owner", "qa_manager")
GENESIS_HASH = "0" * 64
PBKDF2_ITERATIONS = 120_000

_RBAC_LOCK = threading.Lock()
_AUDIT_LOCK = threading.Lock()


def _now_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if ts is None else ts))


def _hash_secret(secret: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ITERATIONS,
    ).hex()


def _clean_id(val: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "_", str(val or "").strip().lower()).strip("_")[:32]
    return s


def _clean_pages(pages: list[str] | tuple[str, ...] | str | None, role: str) -> list[str]:
    if role == "owner":
        return ["*"]
    if isinstance(pages, str):
        raw_list = [x.strip() for x in pages.split(",") if x.strip()]
    elif isinstance(pages, (list, tuple, set)):
        raw_list = [str(x).strip() for x in pages if str(x).strip()]
    else:
        raw_list = []
    out: list[str] = []
    seen: set[str] = set()
    for p in raw_list:
        pk = re.sub(r"[^a-z0-9_-]+", "", p.lower())[:24]
        if pk and pk not in seen:
            seen.add(pk)
            out.append(pk)
    return out


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64u_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def load_rbac(rbac_file: Path | None = None) -> dict[str, Any]:
    p = Path(rbac_file) if rbac_file is not None else RBAC_FILE
    with _RBAC_LOCK:
        if not p.is_file():
            return {"version": 1, "operators": []}
        try:
            raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict) and isinstance(raw.get("operators"), list):
                return raw
        except Exception:
            pass
        return {"version": 1, "operators": []}


def save_rbac(data: dict[str, Any], rbac_file: Path | None = None) -> None:
    p = Path(rbac_file) if rbac_file is not None else RBAC_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with _RBAC_LOCK:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        os.replace(tmp, p)
        try:
            os.chmod(p, 0o600)
        except Exception:
            pass


def _public_operator(op: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(op.get("id") or ""),
        "name": str(op.get("name") or ""),
        "role": str(op.get("role") or "qa_manager"),
        "assigned_pages": list(op.get("assigned_pages") or []),
        "active": bool(op.get("active", True)),
        "token_ver": int(op.get("token_ver") or 1),
        "created_at": float(op.get("created_at") or 0.0),
        "updated_at": float(op.get("updated_at") or 0.0),
    }


def list_operators(rbac_file: Path | None = None) -> list[dict[str, Any]]:
    data = load_rbac(rbac_file)
    return [_public_operator(op) for op in data.get("operators") or [] if isinstance(op, dict)]


def upsert_operator(
    *,
    operator_id: str = "",
    name: str,
    role: str = "qa_manager",
    assigned_pages: list[str] | str | None = None,
    passphrase: str = "",
    active: bool = True,
    rbac_file: Path | None = None,
) -> dict[str, Any]:
    """Create or update an RBAC operator. Generates a strong passphrase if omitted on create."""
    clean_name = re.sub(r"\s+", " ", str(name or "")).strip()[:60]
    if len(clean_name) < 2:
        return {"ok": False, "error": "Operator name must be at least 2 characters"}
    clean_role = str(role or "qa_manager").strip().lower()
    if clean_role not in VALID_ROLES:
        return {"ok": False, "error": f"Invalid role '{role}' (expected owner or qa_manager)"}

    oid = _clean_id(operator_id) or _clean_id(clean_name) or f"op_{secrets.token_hex(3)}"
    if oid == "owner":
        return {"ok": False, "error": "Reserved operator id 'owner'"}

    pages = _clean_pages(assigned_pages, clean_role)
    if clean_role == "qa_manager" and not pages:
        return {"ok": False, "error": "qa_manager must have at least 1 assigned page_key"}

    data = load_rbac(rbac_file)
    ops = [op for op in data.get("operators") or [] if isinstance(op, dict)]
    existing = next((op for op in ops if op.get("id") == oid), None)
    now = time.time()
    issued_pass = ""

    raw_pass = str(passphrase or "").strip()
    if existing is None:
        if len(raw_pass) < 6:
            raw_pass = "qa-" + secrets.token_urlsafe(8).replace("-", "").replace("_", "")[:10]
        issued_pass = raw_pass
        salt = secrets.token_hex(16)
        rec = {
            "id": oid,
            "name": clean_name,
            "role": clean_role,
            "assigned_pages": pages,
            "salt": salt,
            "pass_hash": _hash_secret(raw_pass, salt),
            "token_ver": 1,
            "active": bool(active),
            "created_at": now,
            "updated_at": now,
        }
        ops.append(rec)
    else:
        existing["name"] = clean_name
        existing["role"] = clean_role
        old_pages = list(existing.get("assigned_pages") or [])
        existing["assigned_pages"] = pages
        existing["active"] = bool(active)
        # Bump token_ver on scope change, deactivation, or password rotation to immediately revoke stale cookies
        if raw_pass:
            if len(raw_pass) < 6:
                return {"ok": False, "error": "Passphrase must be at least 6 characters"}
            salt = secrets.token_hex(16)
            existing["salt"] = salt
            existing["pass_hash"] = _hash_secret(raw_pass, salt)
            existing["token_ver"] = int(existing.get("token_ver") or 1) + 1
            issued_pass = raw_pass
        elif old_pages != pages or not bool(active):
            existing["token_ver"] = int(existing.get("token_ver") or 1) + 1
        existing["updated_at"] = now
        rec = existing

    data["operators"] = ops
    save_rbac(data, rbac_file)
    out = {"ok": True, "operator": _public_operator(rec), "operators": [_public_operator(o) for o in ops]}
    if issued_pass:
        out["issued_passphrase"] = issued_pass
    return out


def revoke_operator(operator_id: str, *, delete: bool = False, rbac_file: Path | None = None) -> dict[str, Any]:
    oid = _clean_id(operator_id)
    if not oid or oid == "owner":
        return {"ok": False, "error": "Cannot revoke primary owner"}
    data = load_rbac(rbac_file)
    ops = [op for op in data.get("operators") or [] if isinstance(op, dict)]
    found = False
    new_ops: list[dict[str, Any]] = []
    for op in ops:
        if op.get("id") == oid:
            found = True
            if not delete:
                op["active"] = False
                op["token_ver"] = int(op.get("token_ver") or 1) + 1
                op["updated_at"] = time.time()
                new_ops.append(op)
        else:
            new_ops.append(op)
    if not found:
        return {"ok": False, "error": f"Operator '{oid}' not found"}
    data["operators"] = new_ops
    save_rbac(data, rbac_file)
    return {"ok": True, "revoked": oid, "operators": [_public_operator(o) for o in new_ops]}


def authenticate_operator_passphrase(
    candidate: str,
    *,
    owner_verify_fn: Any = None,
    rbac_file: Path | None = None,
) -> dict[str, Any] | None:
    """Authenticate against primary Owner passphrase first, then active RBAC operators."""
    cand = str(candidate or "").strip()
    if not cand:
        return None
    if callable(owner_verify_fn) and owner_verify_fn(cand):
        return {
            "id": "owner",
            "name": "Studio Owner",
            "role": "owner",
            "assigned_pages": ["*"],
            "token_ver": 1,
        }
    data = load_rbac(rbac_file)
    for op in data.get("operators") or []:
        if not isinstance(op, dict) or not op.get("active", True):
            continue
        salt = str(op.get("salt") or "")
        phash = str(op.get("pass_hash") or "")
        if not salt or not phash:
            continue
        try:
            calc = _hash_secret(cand, salt)
            if hmac.compare_digest(calc, phash):
                return {
                    "id": str(op.get("id") or ""),
                    "name": str(op.get("name") or op.get("id") or "QA Operator"),
                    "role": str(op.get("role") or "qa_manager"),
                    "assigned_pages": list(op.get("assigned_pages") or []),
                    "token_ver": int(op.get("token_ver") or 1),
                }
        except Exception:
            continue
    return None


def issue_principal_token(
    principal: dict[str, Any],
    *,
    hmac_secret_hex: str,
    ttl_sec: int = 86400 * 14,
) -> str:
    """Issue a tamper-proof HMAC-SHA256 v2 session token encoding role + assigned_pages + token_ver."""
    payload = {
        "id": str(principal.get("id") or "owner"),
        "name": str(principal.get("name") or "Operator"),
        "role": str(principal.get("role") or "qa_manager"),
        "pages": list(principal.get("assigned_pages") or []),
        "ver": int(principal.get("token_ver") or 1),
        "exp": int(time.time()) + int(ttl_sec),
        "n": secrets.token_hex(8),
    }
    raw_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    body = f"v2.{raw_b64}"
    sig = hmac.new(bytes.fromhex(hmac_secret_hex), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_principal_token(
    token: str,
    *,
    hmac_secret_hex: str,
    rbac_file: Path | None = None,
) -> dict[str, Any] | None:
    """Verify v2 principal token OR legacy v1 owner token, enforcing live revocation & token_ver."""
    tok = str(token or "").strip()
    if not tok or tok.count(".") != 2:
        return None
    p1, p2, sig = tok.split(".", 2)
    secret_bytes = bytes.fromhex(hmac_secret_hex)

    # Legacy v1 owner session token: "<exp>.<nonce>.<sig>"
    if p1 != "v2":
        if not p1.isdigit() or int(p1) < int(time.time()):
            return None
        expected = hmac.new(secret_bytes, f"{p1}.{p2}".encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        return {
            "id": "owner",
            "name": "Studio Owner",
            "role": "owner",
            "assigned_pages": ["*"],
            "token_ver": 1,
        }

    # Modern v2 RBAC token
    body = f"v2.{p2}"
    expected = hmac.new(secret_bytes, body.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(_b64u_decode(p2).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or int(payload.get("exp") or 0) < int(time.time()):
        return None

    pid = str(payload.get("id") or "")
    role = str(payload.get("role") or "")
    if pid == "owner" and role == "owner":
        return {
            "id": "owner",
            "name": str(payload.get("name") or "Studio Owner"),
            "role": "owner",
            "assigned_pages": ["*"],
            "token_ver": 1,
        }

    # Live revocation + scope verification against rbac.json
    data = load_rbac(rbac_file)
    op = next((o for o in (data.get("operators") or []) if isinstance(o, dict) and o.get("id") == pid), None)
    if op is None or not op.get("active", True):
        return None
    if int(op.get("token_ver") or 1) != int(payload.get("ver") or 0):
        return None
    return {
        "id": str(op.get("id") or ""),
        "name": str(op.get("name") or pid),
        "role": str(op.get("role") or "qa_manager"),
        "assigned_pages": list(op.get("assigned_pages") or []),
        "token_ver": int(op.get("token_ver") or 1),
    }


def principal_can_access_page(principal: dict[str, Any] | None, page_key: str) -> bool:
    """Return True if principal owns or is assigned `page_key`."""
    if not isinstance(principal, dict):
        return False
    if str(principal.get("role") or "") == "owner":
        return True
    assigned = [str(p).strip().lower() for p in (principal.get("assigned_pages") or [])]
    if "*" in assigned:
        return True
    pk = str(page_key or "").strip().lower()
    if not pk:
        return False
    return pk in assigned


def filter_dashboard_for_principal(dashboard: dict[str, Any], principal: dict[str, Any] | None) -> dict[str, Any]:
    """Server-side strict RBAC projection of /api/v1/qa/dashboard for a qa_manager."""
    if not isinstance(dashboard, dict):
        return dashboard
    out = dict(dashboard)
    out["principal"] = {
        "id": str((principal or {}).get("id") or "owner"),
        "name": str((principal or {}).get("name") or "Studio Owner"),
        "role": str((principal or {}).get("role") or "owner"),
        "assigned_pages": list((principal or {}).get("assigned_pages") or ["*"]),
    }
    if not principal or str(principal.get("role") or "") == "owner" or "*" in (principal.get("assigned_pages") or []):
        return out

    allowed = {str(p).strip().lower() for p in (principal.get("assigned_pages") or []) if str(p).strip()}
    accounts = [
        a for a in (dashboard.get("accounts") or [])
        if isinstance(a, dict) and str(a.get("page_key") or "").strip().lower() in allowed
    ]
    allowed_node_ids = {str(a.get("node_id") or "") for a in accounts if a.get("node_id")}
    allowed_node_eps = {str(a.get("node_endpoint") or "") for a in accounts if a.get("node_endpoint")}

    nodes = [
        n for n in (dashboard.get("nodes") or [])
        if isinstance(n, dict)
        and (
            (n.get("node_id") and str(n.get("node_id") or "") in allowed_node_ids)
            or (n.get("endpoint") and str(n.get("endpoint") or "") in allowed_node_eps)
        )
    ]
    exceptions = [
        e for e in (dashboard.get("exceptions") or [])
        if isinstance(e, dict)
        and (
            str(e.get("page_key") or "").strip().lower() in allowed
            or (
                str(e.get("kind") or "") == "hw_fault"
                and (
                    str(e.get("node_id") or "") in allowed_node_ids
                    or str(e.get("node_endpoint") or "") in allowed_node_eps
                )
            )
        )
    ]
    recent_fb = [
        f for f in (dashboard.get("recent_feedback") or [])
        if isinstance(f, dict) and str(f.get("page_key") or "").strip().lower() in allowed
    ]

    red_cnt = sum(1 for a in accounts if (a.get("aqs") or {}).get("traffic_light") == "red")
    amber_cnt = sum(1 for a in accounts if (a.get("aqs") or {}).get("traffic_light") == "amber")
    green_cnt = sum(1 for a in accounts if (a.get("aqs") or {}).get("traffic_light") == "green")
    avg_aqs = (
        round(sum(int((a.get("aqs") or {}).get("score") or 0) for a in accounts) / len(accounts), 1)
        if accounts
        else 100.0
    )

    out["nodes"] = nodes
    out["accounts"] = accounts
    out["exceptions"] = exceptions
    out["recent_feedback"] = recent_fb
    out["summary"] = {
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
    return out


# ---------------------------------------------------------------------------
# Immutable SHA-256 Hash-Chained Audit Log (`data/qa_audit.jsonl`)
# ---------------------------------------------------------------------------

def _compute_entry_hash(prev_hash: str, body: dict[str, Any]) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((prev_hash + "|" + canonical).encode("utf-8")).hexdigest()


def append_audit_event(
    *,
    principal: dict[str, Any] | None,
    action: str,
    page_key: str = "",
    target_id: str = "",
    details: dict[str, Any] | None = None,
    audit_file: Path | None = None,
) -> dict[str, Any]:
    """Append a SHA-256 hash-chained audit record to `data/qa_audit.jsonl`."""
    af = Path(audit_file) if audit_file is not None else QA_AUDIT_FILE
    af.parent.mkdir(parents=True, exist_ok=True)
    now = time.time()
    p = principal if isinstance(principal, dict) else {}

    with _AUDIT_LOCK:
        prev_hash = GENESIS_HASH
        seq = 1
        if af.is_file():
            lines = [ln for ln in af.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
            if lines:
                try:
                    last = json.loads(lines[-1])
                    prev_hash = str(last.get("hash") or GENESIS_HASH)
                    seq = int(last.get("seq") or len(lines)) + 1
                except Exception:
                    seq = len(lines) + 1

        body = {
            "seq": seq,
            "ts": round(now, 3),
            "ts_iso": _now_iso(now),
            "actor_id": str(p.get("id") or "owner"),
            "actor_name": str(p.get("name") or "Studio Owner"),
            "role": str(p.get("role") or "owner"),
            "action": str(action or "").strip().lower()[:60],
            "page_key": str(page_key or "").strip().lower()[:32],
            "target_id": str(target_id or "").strip()[:96],
            "details": details if isinstance(details, dict) else {},
        }
        entry_hash = _compute_entry_hash(prev_hash, body)
        rec = dict(body, prev_hash=prev_hash, hash=entry_hash)
        with af.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec


def verify_audit_chain(audit_file: Path | None = None) -> dict[str, Any]:
    """Verify full SHA-256 hash chain integrity from genesis to head."""
    af = Path(audit_file) if audit_file is not None else QA_AUDIT_FILE
    if not af.is_file():
        return {"ok": True, "valid": True, "entries": 0, "head_hash": GENESIS_HASH, "broken_seq": None}
    prev_hash = GENESIS_HASH
    count = 0
    with _AUDIT_LOCK:
        lines = [ln for ln in af.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    for idx, ln in enumerate(lines, start=1):
        try:
            rec = json.loads(ln)
        except Exception:
            return {"ok": True, "valid": False, "entries": count, "head_hash": prev_hash, "broken_seq": idx, "error": "Corrupt JSON line"}
        if str(rec.get("prev_hash") or "") != prev_hash:
            return {"ok": True, "valid": False, "entries": count, "head_hash": prev_hash, "broken_seq": idx, "error": "Broken prev_hash link"}
        body = {k: rec[k] for k in ("seq", "ts", "ts_iso", "actor_id", "actor_name", "role", "action", "page_key", "target_id", "details") if k in rec}
        expected = _compute_entry_hash(prev_hash, body)
        if not hmac.compare_digest(str(rec.get("hash") or ""), expected):
            return {"ok": True, "valid": False, "entries": count, "head_hash": prev_hash, "broken_seq": idx, "error": "Hash mismatch (tampered entry)"}
        prev_hash = expected
        count += 1
    return {"ok": True, "valid": True, "entries": count, "head_hash": prev_hash, "broken_seq": None}


def load_audit_entries(
    *,
    limit: int = 50,
    principal: dict[str, Any] | None = None,
    audit_file: Path | None = None,
) -> list[dict[str, Any]]:
    af = Path(audit_file) if audit_file is not None else QA_AUDIT_FILE
    if not af.is_file():
        return []
    is_owner = not principal or str(principal.get("role") or "") == "owner" or "*" in (principal.get("assigned_pages") or [])
    allowed = {str(p).strip().lower() for p in ((principal or {}).get("assigned_pages") or [])}
    out: list[dict[str, Any]] = []
    with _AUDIT_LOCK:
        lines = [ln for ln in af.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    for ln in reversed(lines):
        try:
            rec = json.loads(ln)
        except Exception:
            continue
        if not is_owner:
            pk = str(rec.get("page_key") or "").strip().lower()
            if pk and pk not in allowed:
                continue
        out.append(rec)
        if len(out) >= max(1, int(limit)):
            break
    return out
