#!/usr/bin/env python3
"""ingest_burner_exports.py — Path B: Fail-Closed Manual Burner Inbox Ingest & Radar Refresh.

Accepts --input (.jsonl, .csv, or .txt lines of URLs + optional notes/views/followers).
Fail-closed security locks (exit 2 on violation):
  1. REJECTS linktw.in/*, linktwin.co/*, amazon.com/*, amzn.to/*, a.co/* (Zero-Click Lock).
  2. REJECTS any of the 9 active fleet pages (sofia..ray) or Claire/Valeria/Daniel/Maya as burner handles.

Normalizes valid finds into scratch/burner_manual_ingested.json and refreshes
scratch/hq5_outlier_radar_latest.json + plans/hq5_to_hq2_hook_briefs.json.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq5 import (
    ProtectedBurnerHandleViolation,
    REPO_ROOT,
    ZeroClickAttributionViolation,
    assert_safe_burner_handle,
    assert_zero_click_safe_url,
    find_fda_medical_claims,
    read_json,
)
from scripts.hq5.burner_outlier_radar import (
    classify_hook_archetype,
    infer_cross_niche_lane,
    run_radar,
)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_input_records(input_path: Path) -> list[dict[str, Any]]:
    if not input_path.is_file():
        raise FileNotFoundError(f"Burner inbox file not found: {input_path}")
    suffix = input_path.suffix.lower()
    raw_text = input_path.read_text(encoding="utf-8", errors="replace")
    records: list[dict[str, Any]] = []

    if suffix == ".jsonl":
        for idx, line in enumerate(raw_text.splitlines(), start=1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                raise ValueError(f"Line {idx} in {input_path} is not a JSON object")
            records.append(obj)
    elif suffix == ".csv":
        reader = csv.DictReader(raw_text.splitlines())
        for row in reader:
            records.append(dict(row))
    else:
        for line in raw_text.splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = [p.strip() for p in s.split("|", 3)]
            rec: dict[str, Any] = {"url": parts[0]}
            if len(parts) > 1 and parts[1]:
                rec["hook_text"] = parts[1]
            if len(parts) > 2 and parts[2].isdigit():
                rec["views"] = int(parts[2])
            if len(parts) > 3 and parts[3].isdigit():
                rec["followers"] = int(parts[3])
            records.append(rec)
    return records


def ingest_burner_file(
    input_path: Path,
    *,
    repo_root: Path = REPO_ROOT,
    refresh_radar: bool = True,
) -> dict[str, Any]:
    raw_records = _parse_input_records(input_path)
    normalized: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []

    for idx, rec in enumerate(raw_records, start=1):
        url = str(rec.get("url") or "").strip()
        burner_acct = str(rec.get("burner_account") or rec.get("burner_handle") or "").strip()
        creator = str(rec.get("creator") or rec.get("source_handle") or "").strip()
        notes_blob = f"{rec.get('title', '')} {rec.get('hook_text', '')} {rec.get('notes', '')}"

        try:
            assert_zero_click_safe_url(url)
            assert_zero_click_safe_url(notes_blob)
            if burner_acct:
                assert_safe_burner_handle(burner_acct)
            if creator:
                assert_safe_burner_handle(creator)
        except (ZeroClickAttributionViolation, ProtectedBurnerHandleViolation) as exc:
            rejected.append({"row": str(idx), "url": url, "reason": str(exc)})
            continue

        if not url:
            rejected.append({"row": str(idx), "url": "", "reason": "Missing required URL"})
            continue

        views = int(rec["views"]) if str(rec.get("views") or "").strip().isdigit() else None
        followers = int(rec["followers"]) if str(rec.get("followers") or "").strip().isdigit() else None
        likes = int(rec["likes"]) if str(rec.get("likes") or "").strip().isdigit() else None
        comments = int(rec["comments"]) if str(rec.get("comments") or "").strip().isdigit() else None
        age_days = float(rec["age_days"]) if str(rec.get("age_days") or "").strip() not in ("", "None") else None

        ratio = round((views or 0) / max(500, followers or 10000), 3) if views else None
        item_id = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        fda_hits = find_fda_medical_claims(notes_blob)

        normalized.append(
            {
                "item_id": f"manual_{item_id}",
                "url": url,
                "platform": str(rec.get("platform") or "manual_burner"),
                "creator": creator or "external_creator",
                "title": str(rec.get("title") or rec.get("hook_text") or url)[:160],
                "hook_text": str(rec.get("hook_text") or "")[:240],
                "notes": str(rec.get("notes") or "")[:240],
                "views": views,
                "followers": followers,
                "likes": likes,
                "comments": comments,
                "age_days": age_days,
                "views_to_followers_ratio": ratio,
                "hook_archetype": str(rec.get("hook_archetype") or classify_hook_archetype(notes_blob)),
                "niche_lane": infer_cross_niche_lane(notes_blob, str(rec.get("niche_lane") or "")),
                "fda_flagged_terms": sorted(set(x.lower() for x in fda_hits)),
                "ingested_at_utc": _utc_now_iso(),
            }
        )

    if rejected:
        raise ValueError(f"Fail-closed burner ingest rejected {len(rejected)} row(s): {rejected[0]['reason']}")

    out_path = repo_root / "scratch" / "burner_manual_ingested.json"
    existing = read_json(out_path, {})
    existing_items = existing.get("items") if isinstance(existing, dict) and isinstance(existing.get("items"), list) else []
    by_url: dict[str, dict[str, Any]] = {}
    for row in existing_items:
        if isinstance(row, dict) and row.get("url"):
            assert_zero_click_safe_url(str(row["url"]))
            by_url[str(row["url"])] = row
    for row in normalized:
        by_url[row["url"]] = row

    merged = list(by_url.values())
    payload = {
        "schema_version": "1.0.0",
        "updated_at_utc": _utc_now_iso(),
        "zero_click_lock_verified": True,
        "burner_opsec_verified": True,
        "items_count": len(merged),
        "items": merged,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    radar_summary = None
    if refresh_radar:
        radar_res = run_radar(repo_root, live=False, write_outputs=True)
        radar_summary = radar_res["radar"]["summary"]

    return {
        "ok": True,
        "ingested_count": len(normalized),
        "total_stored": len(merged),
        "output_path": str(out_path),
        "radar_summary": radar_summary,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-5 Path B Fail-Closed Manual Burner Export Ingestor")
    ap.add_argument("--input", required=True, help="Path to .jsonl, .csv, or .txt burner finds file")
    ap.add_argument("--no-refresh", action="store_true", help="Do not refresh radar/hook-briefs after ingest")
    args = ap.parse_args()

    try:
        res = ingest_burner_file(Path(args.input), refresh_radar=not args.no_refresh)
    except (ZeroClickAttributionViolation, ProtectedBurnerHandleViolation, ValueError, FileNotFoundError) as exc:
        print(f"BURNER_INGEST_REJECTED: {exc}", file=sys.stderr)
        return 2

    print(f"BURNER_INGEST_OK ingested={res['ingested_count']} total={res['total_stored']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
