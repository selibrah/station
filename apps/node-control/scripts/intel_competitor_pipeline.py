#!/usr/bin/env python3
"""Tier-0 Competitor, Buyer-Objection & Candidate-Offer Intelligence Pipeline (Mac-only, 0 LLM Tokens).

Produces normalized `data/market_intel_brief.json` ready for `block9_strategist.py` and Market Research Agents:
  1. Mines strictly INBOUND buyer messages (`direction='in'`) from local/snapshot SQLite DBs (zero self-echoes).
  2. Filters competitor Spanish/English Reels & TikToks strictly by Comment-Engine threshold (`>=0.40%` cmt rate).
  3. Scores candidate ASINs / next-niche offers against `offer_catalog.score_candidate_offer()` 5-Variable Filter.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import buyer_memory  # noqa: E402
import offer_catalog  # noqa: E402

DEFAULT_OUT = APP_DIR / "data" / "market_intel_brief.json"


def mine_inbound_buyer_objections(db_path: Path) -> dict[str, Any]:
    """Read-only inbound buyer objection mining from `buyer_messages` (`direction='in'` ONLY)."""
    if not db_path.exists():
        return {"ok": False, "error": f"DB not found: {db_path}", "inbound_count": 0, "counts": {}}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "buyer_messages" not in tables:
            return {"ok": False, "error": "buyer_messages table missing", "inbound_count": 0, "counts": {}}
        rows = conn.execute(
            "SELECT buyer_key, body, ts FROM buyer_messages "
            "WHERE LOWER(COALESCE(direction, 'in')) IN ('in', 'inbound', 'buyer') "
            "ORDER BY ts DESC LIMIT 1000"
        ).fetchall()
    finally:
        conn.close()

    counts: Counter[str] = Counter()
    samples: dict[str, list[str]] = {}
    unique_buyers: set[str] = set()
    for bkey, body, _ in rows:
        txt = str(body or "").strip()
        if not txt:
            continue
        unique_buyers.add(str(bkey or ""))
        objs = buyer_memory.detect_objections(txt)
        for o in objs:
            counts[o] += 1
            bucket = samples.setdefault(o, [])
            if len(bucket) < 5 and txt not in bucket:
                bucket.append(txt[:140])

    total_hits = sum(counts.values())
    ranked = [
        {
            "objection": k,
            "count": v,
            "share_pct": round(100.0 * v / total_hits, 1) if total_hits > 0 else 0.0,
            "samples": samples.get(k, []),
        }
        for k, v in counts.most_common()
    ]
    return {
        "ok": True,
        "inbound_messages_scanned": len(rows),
        "unique_buyers": len(unique_buyers),
        "total_objection_hits": total_hits,
        "ranked_objections": ranked,
    }


def filter_comment_engine_competitors(
    videos: list[dict[str, Any]],
    *,
    min_comment_rate_pct: float = 0.40,
    min_comments: int = 20,
) -> dict[str, Any]:
    """Filter competitor Reels/TikToks strictly for high-intent Comment Engines (rejects passive viral views)."""
    winners: list[dict[str, Any]] = []
    rejected_passive = 0
    for v in (videos or []):
        if not isinstance(v, dict):
            continue
        views = int(v.get("views") or 0)
        cmts = int(v.get("comments") or 0)
        rate = round(100.0 * cmts / views, 3) if views > 0 else 0.0
        if cmts >= min_comments and rate >= min_comment_rate_pct:
            item = dict(v)
            item["comment_rate_pct"] = rate
            winners.append(item)
        else:
            rejected_passive += 1
    winners.sort(key=lambda x: (-x["comment_rate_pct"], -int(x.get("comments") or 0)))
    return {
        "total_scanned": len(videos or []),
        "comment_engines_found": len(winners),
        "rejected_passive_count": rejected_passive,
        "comment_engines": winners,
    }


def rank_candidate_offers(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Score and rank candidate next-niche offers using `offer_catalog.score_candidate_offer()`."""
    scored: list[dict[str, Any]] = []
    for c in (candidates or []):
        if not isinstance(c, dict):
            continue
        ev = offer_catalog.score_candidate_offer(
            comment_rate_pct=float(c.get("comment_rate_pct") or 0.0),
            aov_usd=float(c.get("aov_usd") or 0.0),
            commission_pct=float(c.get("commission_pct") or 0.0),
            rating=float(c.get("rating") or 0.0),
            reviews=int(c.get("reviews") or 0),
            spanish_competition_pct=float(c.get("spanish_competition_pct") or 0.0),
            has_medical_cure_claims=bool(c.get("has_medical_cure_claims", False)),
        )
        rec = dict(c)
        rec.update(ev)
        scored.append(rec)
    scored.sort(key=lambda x: (not x["passed"], -float(x["ev_index"])))
    return scored


def build_market_intel_brief(
    *,
    db_path: Path | None = None,
    competitor_videos: list[dict[str, Any]] | None = None,
    candidate_offers: list[dict[str, Any]] | None = None,
    out_file: Path | None = None,
) -> dict[str, Any]:
    brief = {
        "generated_at": time.time(),
        "generated_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "inbound_objections": mine_inbound_buyer_objections(db_path) if db_path else {"ok": False, "skipped": True},
        "competitor_comment_engines": filter_comment_engine_competitors(competitor_videos or []),
        "ranked_candidate_offers": rank_candidate_offers(candidate_offers or []),
        "active_catalog_offers": list(offer_catalog.load_offer_catalog().keys()),
    }
    target = out_file or DEFAULT_OUT
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(target)
    return brief


def main() -> int:
    ap = argparse.ArgumentParser(description="Tier-0 Market Intelligence Pipeline")
    ap.add_argument("--db", type=str, default="", help="Optional path to local brave_transport.db snapshot")
    ap.add_argument("--input", type=str, default="", help="Optional JSON with competitor_videos & candidate_offers")
    ap.add_argument("--out", type=str, default=str(DEFAULT_OUT))
    args = ap.parse_args()
    raw = json.loads(Path(args.input).read_text(encoding="utf-8")) if args.input else {}
    brief = build_market_intel_brief(
        db_path=Path(args.db) if args.db else None,
        competitor_videos=raw.get("competitor_videos") or [],
        candidate_offers=raw.get("candidate_offers") or [],
        out_file=Path(args.out),
    )
    print(json.dumps({
        "ok": True,
        "out": args.out,
        "comment_engines_found": brief["competitor_comment_engines"]["comment_engines_found"],
        "offers_passed": sum(1 for x in brief["ranked_candidate_offers"] if x.get("passed")),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
