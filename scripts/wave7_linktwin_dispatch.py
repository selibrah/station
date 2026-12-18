#!/usr/bin/env python3
"""wave7_linktwin_dispatch.py — Wire per-video LinkTwin minting into Wave 7+ manifests (G-17).

Iterates over Wave 7/8 content puzzle or schedule specs, resolves each slot's account/platform/
placement, and calls `scripts/mint_video_link.mint_video_link(...)` idempotently (default `--dry-run`,
$0.00 cash, ZERO live affiliate URL clicks/fetches). Enforces Bio vs DM `aa_creativeid` isolation
so hook-level ATC ROI is never confounded across placements.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import mint_video_link as mvl  # noqa: E402


def _extract_wave_specs(manifest: Any) -> list[dict[str, Any]]:
    if isinstance(manifest, list):
        return [x for x in manifest if isinstance(x, dict)]
    if isinstance(manifest, dict):
        for key in ("specs", "slots", "queue", "items", "videos"):
            val = manifest.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
    return []


def mint_wave7_manifest_links(
    manifest_path: pathlib.Path,
    *,
    registry_path: pathlib.Path = mvl.DEFAULT_REGISTRY_PATH,
    default_platform: str = "fb",
    default_placement: str = "bio",
    isolate_bio_dm: bool = True,
    dry_run: bool = True,
    api_key: str = "",
) -> dict[str, Any]:
    """Idempotently mint (or dry-run) per-video LinkTwin shortlinks for every slot in a Wave 7+ manifest."""
    mp = pathlib.Path(manifest_path)
    if not mp.is_file():
        raise FileNotFoundError(f"Wave 7+ manifest not found: {mp}")
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    specs = _extract_wave_specs(manifest)

    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for idx, spec in enumerate(specs):
        vid = str(
            spec.get("video_id")
            or spec.get("clip_id")
            or spec.get("mission_id")
            or spec.get("id")
            or f"wave7_slot_{idx + 1}"
        ).strip()
        account = str(
            spec.get("attribution_account")
            or spec.get("account")
            or spec.get("page_key")
            or spec.get("persona")
            or ""
        ).strip().lower()
        platform = str(spec.get("platform") or default_platform).strip().lower()
        placement = str(spec.get("placement") or default_placement).strip().lower()
        if not account:
            errors.append({"video_id": vid, "error": "missing account/page_key/persona"})
            continue
        try:
            res = mvl.mint_video_link(
                video_id=vid,
                account=account,
                platform=platform,
                placement=placement,
                registry_path=registry_path,
                api_key=api_key,
                dry_run=bool(dry_run),
                isolate_bio_dm=bool(isolate_bio_dm),
            )
            results.append(
                {
                    "video_id": vid,
                    "account": account,
                    "platform": platform,
                    "placement": placement,
                    "ok": True,
                    "reused": bool(res.get("reused")),
                    "dry_run": bool(res.get("dry_run")),
                    "slug": res["record"]["slug"],
                    "shorturl": res["record"]["shorturl"],
                    "aa_creativeid": res["record"]["aa_creativeid"],
                    "bio_dm_isolated": bool(res["record"].get("bio_dm_isolated", True)),
                }
            )
        except Exception as exc:
            errors.append({"video_id": vid, "account": account, "error": str(exc)})

    return {
        "ok": len(errors) == 0,
        "manifest_path": str(mp),
        "registry_path": str(registry_path),
        "dry_run": bool(dry_run),
        "isolate_bio_dm": bool(isolate_bio_dm),
        "total_specs": len(specs),
        "minted_or_reused": len(results),
        "error_count": len(errors),
        "results": results,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Wave 7+ Per-Video LinkTwin Dispatch Minter (Zero-Click)")
    ap.add_argument("--manifest", type=pathlib.Path, required=True, help="Path to Wave 7/8 manifest JSON")
    ap.add_argument("--registry", type=pathlib.Path, default=mvl.DEFAULT_REGISTRY_PATH)
    ap.add_argument("--platform", default="fb", choices=mvl.VALID_PLATFORMS)
    ap.add_argument("--placement", default="bio", choices=mvl.VALID_PLACEMENTS)
    ap.add_argument("--live", action="store_true", help="Call LinkTwin /api/url/add live (default is dry-run)")
    ap.add_argument("--allow-shared-bio-dm", action="store_true", help="Allow DM placement to fall back to bio_150 creative ID")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    out = mint_wave7_manifest_links(
        args.manifest,
        registry_path=args.registry,
        default_platform=args.platform,
        default_placement=args.placement,
        isolate_bio_dm=not args.allow_shared_bio_dm,
        dry_run=not args.live,
    )
    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(
            f"WAVE7_LINKTWIN_DISPATCH {'OK' if out['ok'] else 'ERROR'} | "
            f"dry_run={out['dry_run']} minted_or_reused={out['minted_or_reused']}/{out['total_specs']} errors={out['error_count']}"
        )
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
