"""HQ-1 Conversion & Revenue Plumbing deterministic Tier-0 engine.

Zero LLM tokens. Zero external shortlink/Amazon network fetches.
Reads only local JSON/SQLite/code artifacts and produces a weighted 0-100
Daily HQ-1 Performance Scorecard across 6 specialized domain gates.
"""
from __future__ import annotations

import ast
import json
import sqlite3
from pathlib import Path
from typing import Any

from scripts.linktwin_domain_guard import (
    LinkTwinDomainGuardError,
    normalize_linktwin_domain,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

ACTIVE_FB_PAGES: tuple[str, ...] = (
    "sofia",
    "carlos",
    "lupita",
    "elena",
    "hector",
    "marisol",
    "ray",
    "denise",
    "grace",
)
ES_FB_PAGES: tuple[str, ...] = ("sofia", "carlos", "lupita", "elena", "hector", "marisol")
EN_FB_PAGES: tuple[str, ...] = ("ray", "denise", "grace")
AB_CONTROL_PAGES: tuple[str, ...] = ("elena", "hector")
AB_TREATMENT_PAGE = "marisol"

NORTH_STAR_MONTHLY_USD = 40000.0
ORDERS_NEEDED_MONTHLY = 576
MOROCCO_DEV_CLICKS_LOCK = 280
BASELINE_TIMESTAMP_UTC = "2026-12-16T13:12:00Z"
BASELINE_SCORE = 28.0

GATE_WEIGHTS: dict[str, float] = {
    "Hormozi": 0.20,
    "Schwartz": 0.18,
    "Cialdini": 0.15,
    "Bezos": 0.17,
    "Kohavi": 0.15,
    "Ohno": 0.15,
}

BLOCKED_EXTERNAL_HOSTS: tuple[str, ...] = ("linktw.in", "linktwin.co", "amazon.com", "amzn.to")


def clamp_score(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, float(value))), 2)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return {} if default is None else default


def read_sqlite_ro(db_path: Path, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Open SQLite in strict read-only URI mode; never mutates database."""
    if not db_path.is_file():
        return []
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2.0)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(query, params)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


def assert_zero_external_fetch(url: str) -> None:
    low = (url or "").strip().lower()
    if any(host in low for host in BLOCKED_EXTERNAL_HOSTS):
        raise ValueError(f"Zero-Click Lock violation: forbidden external URL access attempted: {url}")


def load_linktwin_slug_map(repo_root: Path = REPO_ROOT) -> dict[str, dict[str, Any]]:
    """Merge local read-only LinkTwin snapshots with Day-1 post-update overlay."""
    slugs: dict[str, dict[str, Any]] = {}

    for ph in ("p1", "p2", "p4"):
        cache = read_json(repo_root / "scratch" / "m41a" / ph / "block5_linktwin_cache.json", {})
        for sl, rec in (cache.get("slug_urls") or {}).items():
            if isinstance(rec, dict):
                slugs[str(sl).lower()] = dict(rec)

    forensic = read_json(repo_root / "scratch" / "m43d_forensic_dump.json", {})
    for sl, bundle in (forensic.get("lt_target_slug_details") or {}).items():
        if not isinstance(bundle, dict):
            continue
        lr = bundle.get("list_rec") or {}
        dr = (bundle.get("detail_rec") or {}).get("data") or (bundle.get("detail_rec") or {})
        det = dr.get("details") if isinstance(dr.get("details"), dict) else dr
        merged = dict(slugs.get(str(sl).lower(), {}))
        merged.update({k: v for k, v in lr.items() if v is not None})
        merged.update({k: v for k, v in det.items() if v is not None})
        slugs[str(sl).lower()] = merged

    after = read_json(repo_root / "scratch" / "day1_linktwin_after.json", {})
    for sl, bundle in (after.get("links") or {}).items():
        if not isinstance(bundle, dict):
            continue
        det = bundle.get("details") if isinstance(bundle.get("details"), dict) else {}
        data = bundle.get("data") if isinstance(bundle.get("data"), dict) else {}
        merged = dict(slugs.get(str(sl).lower(), {}))
        merged.update({k: v for k, v in det.items() if v is not None})
        if data:
            merged["data"] = data
        slugs[str(sl).lower()] = merged

    repaired = read_json(repo_root / "scratch" / "wave5_linktwin_repaired.json", {})
    for row in repaired.get("repaired") or []:
        if not isinstance(row, dict):
            continue
        sl = str(row.get("slug") or "").strip().lower()
        if not sl:
            continue
        merged = dict(slugs.get(sl, {}))
        if row.get("after_short"):
            merged["shorturl"] = str(row["after_short"]).strip()
        if row.get("after_domain"):
            merged["domain"] = str(row["after_domain"]).strip()
        slugs[sl] = merged

    return slugs


def load_active_page_links(repo_root: Path = REPO_ROOT) -> dict[str, dict[str, str]]:
    """Load expected `bio_link` & `dm_link` per active FB page from local registries (ZERO network calls)."""
    out: dict[str, dict[str, str]] = {pk: {} for pk in ACTIVE_FB_PAGES}

    # 1. block5_links.py canonical dictionaries (AST-parsed, zero side effects)
    block5_path = repo_root / "apps" / "node-control" / "block5_links.py"
    if block5_path.is_file():
        try:
            tree = ast.parse(block5_path.read_text(encoding="utf-8", errors="replace"))
            for node in tree.body:
                name = None
                val_node = None
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    name = node.target.id
                    val_node = node.value
                elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    name = node.targets[0].id
                    val_node = node.value
                if name in ("CANONICAL_PAGE_BIO_URLS", "LIVE_PHONE_DM_URLS") and val_node is not None:
                    mapping = ast.literal_eval(val_node)
                    if isinstance(mapping, dict):
                        field = "bio_link" if name == "CANONICAL_PAGE_BIO_URLS" else "dm_link"
                        for pk, url in mapping.items():
                            pkl = str(pk).strip().lower()
                            if pkl in out and str(url or "").strip():
                                out[pkl][field] = str(url).strip()
        except Exception:
            pass

    # 2. apps/node-control/pages_registry.py DEFAULT_PAGES
    pr_path = repo_root / "apps" / "node-control" / "pages_registry.py"
    if pr_path.is_file():
        try:
            tree = ast.parse(pr_path.read_text(encoding="utf-8", errors="replace"))
            for node in tree.body:
                name = None
                val_node = None
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    name = node.target.id
                    val_node = node.value
                elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    name = node.targets[0].id
                    val_node = node.value
                if name == "DEFAULT_PAGES" and val_node is not None:
                    rows = ast.literal_eval(val_node)
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, dict):
                                pk = str(row.get("page_key") or "").strip().lower()
                                if pk in out:
                                    if row.get("bio_link"):
                                        out[pk]["bio_link"] = str(row["bio_link"]).strip()
                                    if row.get("dm_link"):
                                        out[pk]["dm_link"] = str(row["dm_link"]).strip()
        except Exception:
            pass

    # 3. Node pages_registry.json snapshots (p1, p2, p4)
    for ph in ("p1", "p2", "p4"):
        rows = read_json(repo_root / "scratch" / "m41a" / ph / "pages_registry.json", [])
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                pk = str(row.get("page_key") or "").strip().lower()
                if pk in out:
                    if row.get("bio_link"):
                        out[pk]["bio_link"] = str(row["bio_link"]).strip()
                    if row.get("dm_link"):
                        out[pk]["dm_link"] = str(row["dm_link"]).strip()

    # 4. fleet-sentinel/latest_status.json live phone page config
    sent = read_json(repo_root / "fleet-sentinel" / "latest_status.json", {})
    for phone in sent.get("phones") or []:
        if not isinstance(phone, dict):
            continue
        for row in phone.get("pages") or []:
            if not isinstance(row, dict):
                continue
            pk = str(row.get("page_key") or "").strip().lower()
            if pk in out:
                if row.get("bio_link"):
                    out[pk]["bio_link"] = str(row["bio_link"]).strip()
                if row.get("dm_link"):
                    out[pk]["dm_link"] = str(row["dm_link"]).strip()

    return out


def parse_count_field(value: Any) -> int:
    """Parse an integer count from int, numeric string, or fraction string like '9/9'."""
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip()
    if not s:
        return 0
    if "/" in s:
        s = s.split("/", 1)[0].strip()
    try:
        return int(s)
    except ValueError:
        return 0


def parse_live_bios_map(live_rec: Any) -> dict[str, bool]:
    """Extract per-page live Bio deployment booleans across v1 ('pages') and v2 ('bios_deployed') schemas."""
    if not isinstance(live_rec, dict):
        return {pk: False for pk in ACTIVE_FB_PAGES}
    source = live_rec.get("bios_deployed")
    if not isinstance(source, dict):
        source = live_rec.get("pages")
    deployed: dict[str, bool] = {}
    if isinstance(source, dict):
        for pk in ACTIVE_FB_PAGES:
            entry = source.get(pk)
            if isinstance(entry, dict):
                status = str(entry.get("status") or "").upper()
                deployed[pk] = bool(
                    entry.get("bio_deployed")
                    or entry.get("ok")
                    or status.startswith("DEPLOYED")
                    or status == "VERIFIED"
                )
            else:
                deployed[pk] = bool(entry)
    else:
        for pk in ACTIVE_FB_PAGES:
            deployed[pk] = False
    return deployed


def parse_live_bios_count(live_rec: Any) -> int:
    """Return verified count of live deployed Bios across Active FB pages."""
    if not isinstance(live_rec, dict):
        return 0
    if isinstance(live_rec.get("bios_deployed"), dict) or isinstance(live_rec.get("pages"), dict):
        return sum(1 for ok in parse_live_bios_map(live_rec).values() if ok)
    return parse_count_field(live_rec.get("bios_deployed_count"))


def parse_live_pinned_faqs(live_rec: Any) -> tuple[int, int]:
    """Return (pinned_count, posted_count) from live FAQ receipt (honest zero-cosplay counting)."""
    if not isinstance(live_rec, dict):
        return (0, 0)
    pf = live_rec.get("pinned_faqs_deployed")
    if isinstance(pf, dict):
        pinned = 0
        posted = 0
        for pk in ACTIVE_FB_PAGES:
            entry = pf.get(pk)
            if isinstance(entry, dict):
                if entry.get("pinned"):
                    pinned += 1
                if entry.get("posted") or entry.get("pinned"):
                    posted += 1
        return (pinned, posted)
    cnt = parse_count_field(live_rec.get("pinned_faqs_deployed_count"))
    return (cnt, cnt)


def is_patty_montero_resolved(live_rec: Any) -> bool:
    """Return True if Phase-2 receipt confirms Patty Montero retry loop is dead-lettered/resolved."""
    if not isinstance(live_rec, dict):
        return False
    if live_rec.get("patty_montero_resolved"):
        return True
    patty = live_rec.get("p2_marisol_patty_status")
    if isinstance(patty, dict):
        new_st = str(patty.get("new_status") or patty.get("status") or "").strip().lower()
        if new_st in ("dead_letter", "sent", "done", "resolved", "skipped"):
            return True
    return False


def build_gate_result(
    *,
    agent: str,
    gate_id: str,
    weight: float,
    score: float,
    status: str,
    checks: dict[str, Any],
    failing_items: list[dict[str, Any]],
    metrics: dict[str, Any],
    veto: bool = False,
) -> dict[str, Any]:
    normalized_items = []
    for item in failing_items:
        rec = dict(item)
        rec.setdefault("owner", agent)
        normalized_items.append(rec)
    return {
        "agent": agent,
        "gate_id": gate_id,
        "weight": round(float(weight), 4),
        "score": clamp_score(score),
        "weighted_contribution": round(clamp_score(score) * float(weight), 2),
        "status": status,
        "veto": bool(veto),
        "checks": checks,
        "failing_items": normalized_items,
        "metrics": metrics,
    }


__all__ = [
    "AB_CONTROL_PAGES",
    "AB_TREATMENT_PAGE",
    "ACTIVE_FB_PAGES",
    "BASELINE_SCORE",
    "BASELINE_TIMESTAMP_UTC",
    "BLOCKED_EXTERNAL_HOSTS",
    "EN_FB_PAGES",
    "ES_FB_PAGES",
    "GATE_WEIGHTS",
    "MOROCCO_DEV_CLICKS_LOCK",
    "NORTH_STAR_MONTHLY_USD",
    "ORDERS_NEEDED_MONTHLY",
    "REPO_ROOT",
    "assert_zero_external_fetch",
    "build_gate_result",
    "clamp_score",
    "is_patty_montero_resolved",
    "load_active_page_links",
    "load_linktwin_slug_map",
    "parse_count_field",
    "parse_live_bios_count",
    "parse_live_bios_map",
    "parse_live_pinned_faqs",
    "read_json",
    "read_sqlite_ro",
]
