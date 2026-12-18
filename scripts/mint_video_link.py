#!/usr/bin/env python3
"""
mint_video_link.py — $0 Per-Video LinkTwin Shortlink Minter (Tier-0, Idempotent, Zero-Click)

Looks up an account's independent Amazon Lens `aa_creativeid` URL from
`data/attribution_master_registry.json`, mints a dedicated LinkTwin shortlink via
`POST https://linktw.in/api/url/add` (unlimited links on LinkTwin Small plan),
and persists the 1:1 `video_id -> slug -> aa_creativeid` record back into
`data/attribution_master_registry.json`.

Safety Locks:
  - NEVER opens, curls, HEADs, or clicks any generated `linktw.in`/`linktwin.co` or `amazon.com` URL.
  - NEVER prints, logs, or persists the LinkTwin API key.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import sys
import urllib.parse
import urllib.request
from typing import Any

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
NODE_CONTROL_DIR = ROOT_DIR / "apps" / "node-control"
DEFAULT_REGISTRY_PATH = ROOT_DIR / "data" / "attribution_master_registry.json"
LINKTWIN_API_ADD_URL = "https://linktw.in/api/url/add"
LINKTWIN_UA = "Rootation/4.0-M41C-Minter"

VALID_PLATFORMS = ("fb", "ig", "yt")
VALID_PLACEMENTS = ("yt_pinned", "dm", "caption", "bio")


class ZeroClickGuardError(RuntimeError):
    """Raised if any code attempts an HTTP call outside LinkTwin's /api/ endpoint."""


def assert_linktwin_api_endpoint_only(url: str) -> str:
    """Allow ONLY https://linktw.in/api/... — never any shortlink or Amazon URL."""
    parsed = urllib.parse.urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host != "linktw.in" or not parsed.path.startswith("/api/"):
        raise ZeroClickGuardError(f"Blocked non-API URL by Zero-Click Lock: {url}")
    return url


def load_api_key(key_file: pathlib.Path | None = None) -> str:
    """Load LinkTwin API key using block5_links config or env without ever logging it."""
    env_key = os.environ.get("LINKTWIN_API_KEY", "").strip()
    if env_key:
        return env_key
    candidates: list[pathlib.Path] = []
    if key_file is not None:
        candidates.append(key_file)
    try:
        if str(NODE_CONTROL_DIR) not in sys.path:
            sys.path.insert(0, str(NODE_CONTROL_DIR))
        import block5_links  # type: ignore

        k = block5_links.load_linktwin_api_key(key_file=key_file)
        if k:
            return k
        candidates.append(block5_links.LINKTWIN_KEY_FILE)
    except Exception:
        pass
    candidates.extend([
        NODE_CONTROL_DIR / "data" / "linktwin.key",
        pathlib.Path.home() / "station-node-control" / "data" / "linktwin.key",
    ])
    for cand in candidates:
        try:
            if cand.is_file():
                val = cand.read_text(encoding="utf-8").strip()
                if val:
                    return val
        except OSError:
            continue
    return ""


def _read_json(path: pathlib.Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8", errors="replace"))


def _write_json_atomic(path: pathlib.Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def extract_slug(shorturl: str) -> str:
    s = (shorturl or "").strip().rstrip("/")
    return s.split("/")[-1].lower() if s else ""


def resolve_account_lens_target(
    registry: dict[str, Any],
    account: str,
    placement: str,
    *,
    isolate_bio_dm: bool = False,
) -> dict[str, Any]:
    """Resolve the account's independent `aa_creativeid` and full Amazon Lens URL from the registry."""
    acc_key = (account or "").strip().lower()
    accounts = registry.get("accounts") or {}
    acc = accounts.get(acc_key)
    if not isinstance(acc, dict):
        raise ValueError(f"Unknown account '{account}' in attribution_master_registry.json")

    placements = acc.get("placements") or {}
    bio_creative_id = str(((placements.get("bio_150") or {}).get("aa_creativeid")) or "").strip()
    preferred_keys = {
        "yt_pinned": ["yt_bio_150", "yt_pinned_150", "bio_150", "yt_pinned_150_reuses_fb"],
        "bio": ["bio_150", "yt_bio_150"],
        "dm": (
            ["dm_50_canonical_unused", "dm_bio150_subslug"]
            if isolate_bio_dm
            else ["dm_bio150_subslug", "bio_150", "dm_50_canonical_unused"]
        ),
        "caption": ["caption_shop_100", "bio_150", "yt_bio_150"],
    }.get(placement, ["bio_150", "yt_bio_150"])

    chosen: dict[str, Any] | None = None
    chosen_key = ""
    for pk in preferred_keys:
        cand = placements.get(pk)
        if isinstance(cand, dict) and cand.get("aa_creativeid"):
            cid = str(cand["aa_creativeid"]).strip()
            if isolate_bio_dm and placement == "dm" and bio_creative_id and cid == bio_creative_id:
                continue
            chosen = cand
            chosen_key = pk
            break
    if chosen is None and not (isolate_bio_dm and placement == "dm"):
        for pk, cand in placements.items():
            if isinstance(cand, dict) and cand.get("aa_creativeid"):
                chosen = cand
                chosen_key = pk
                break
    if chosen is None:
        if isolate_bio_dm and placement == "dm":
            raise ValueError(
                f"Isolated DM aa_creativeid missing for account '{acc_key}' "
                "(refusing Bio/DM confounding fallback to bio_150)"
            )
        raise ValueError(f"No independent aa_creativeid found for account '{acc_key}' placement '{placement}'")

    creative_id = str(chosen["aa_creativeid"]).strip()
    lens_key = str(chosen.get("lens_key") or "").strip()
    bio_dm_isolated = not (placement == "dm" and bool(bio_creative_id) and creative_id == bio_creative_id)

    inv_links = ((registry.get("nexus_live_inventory") or {}).get("links") or [])
    share_url = ""
    for item in inv_links:
        if not isinstance(item, dict):
            continue
        if str(item.get("aa_creativeid") or "").strip() == creative_id:
            share_url = str(item.get("share_url") or "").strip()
            if not lens_key:
                lens_key = str(item.get("label") or "").strip()
            break
    if not share_url and lens_key:
        for item in inv_links:
            if isinstance(item, dict) and str(item.get("label") or "").strip() == lens_key:
                share_url = str(item.get("share_url") or "").strip()
                break

    if not share_url or "aa_creativeid=" not in share_url:
        raise ValueError(
            f"Full Amazon Lens share_url with aa_creativeid='{creative_id}' not found in registry nexus_live_inventory"
        )

    return {
        "account": acc_key,
        "aa_creativeid": creative_id,
        "lens_key": lens_key,
        "amazon_lens_url": share_url,
        "placement_source_key": chosen_key,
        "bio_dm_isolated": bio_dm_isolated,
    }


def _post_linktwin_add(
    *,
    long_url: str,
    display_title: str,
    note: str,
    api_key: str,
    endpoint_url: str = LINKTWIN_API_ADD_URL,
) -> dict[str, Any]:
    safe_url = assert_linktwin_api_endpoint_only(endpoint_url)
    payload = {
        "url": long_url,
        "display_title": display_title,
        "note": note,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": LINKTWIN_UA,
    }
    req = urllib.request.Request(
        safe_url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def mint_video_link(
    *,
    video_id: str,
    account: str,
    platform: str,
    placement: str,
    registry_path: pathlib.Path = DEFAULT_REGISTRY_PATH,
    key_file: pathlib.Path | None = None,
    api_key: str = "",
    dry_run: bool = False,
    isolate_bio_dm: bool = False,
) -> dict[str, Any]:
    """Idempotently mint (or return existing) per-video LinkTwin shortlink and persist to master registry."""
    vid = (video_id or "").strip()
    acc = (account or "").strip().lower()
    plat = (platform or "").strip().lower()
    place = (placement or "").strip().lower()

    if not vid:
        raise ValueError("--video-id must be non-empty")
    if plat not in VALID_PLATFORMS:
        raise ValueError(f"--platform must be one of {VALID_PLATFORMS}, got '{platform}'")
    if place not in VALID_PLACEMENTS:
        raise ValueError(f"--placement must be one of {VALID_PLACEMENTS}, got '{placement}'")

    registry = _read_json(registry_path, {})
    if not isinstance(registry, dict) or not registry.get("accounts"):
        raise ValueError(f"Invalid or missing attribution registry at {registry_path}")

    video_links = registry.setdefault("video_links", {})
    if not isinstance(video_links, dict):
        video_links = {}
        registry["video_links"] = video_links

    # Idempotency check: return already-minted record if present for video_id
    existing = video_links.get(vid)
    if isinstance(existing, dict) and existing.get("slug") and existing.get("aa_creativeid"):
        return {
            "ok": True,
            "reused": True,
            "dry_run": bool(dry_run),
            "record": existing,
            "registry_path": str(registry_path),
        }

    target = resolve_account_lens_target(registry, acc, place, isolate_bio_dm=isolate_bio_dm)
    display_title = f"{acc}|{plat}|{vid}"
    note = f"placement={place} aa_creativeid={target['aa_creativeid']} zero_click=true"

    if dry_run:
        digest = hashlib.sha256(f"{acc}:{plat}:{place}:{vid}".encode("utf-8")).hexdigest()[:6]
        slug = f"dry{digest[:4]}"
        shorturl = f"https://linktwin.co/{slug}"
        linktwin_id = f"dryrun_{digest}"
    else:
        key = (api_key or "").strip() or load_api_key(key_file=key_file)
        if not key:
            raise RuntimeError("LinkTwin API key not provisioned (set LINKTWIN_API_KEY or data/linktwin.key)")
        res = _post_linktwin_add(
            long_url=target["amazon_lens_url"],
            display_title=display_title,
            note=note,
            api_key=key,
        )
        if res.get("error"):
            raise RuntimeError(f"LinkTwin API rejected url/add: {res.get('message') or res.get('error')}")
        data_obj = res.get("data") if isinstance(res.get("data"), dict) else {}
        shorturl = str(res.get("shorturl") or data_obj.get("shorturl") or "").strip()
        linktwin_id = str(res.get("id") or data_obj.get("id") or "").strip()
        slug = extract_slug(shorturl)
        if not shorturl or not slug:
            raise RuntimeError(f"Unexpected LinkTwin API response (missing shorturl): {list(res.keys())}")

    record = {
        "video_id": vid,
        "account": acc,
        "platform": plat,
        "placement": place,
        "slug": slug,
        "shorturl": shorturl,
        "linktwin_id": linktwin_id,
        "aa_creativeid": target["aa_creativeid"],
        "lens_key": target["lens_key"],
        "amazon_lens_url": target["amazon_lens_url"],
        "display_title": display_title,
        "clicks": 0,
        "bio_dm_isolated": bool(target.get("bio_dm_isolated", True)),
        "zero_click_verified": True,
        "dry_run": bool(dry_run),
        "minted_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    if not dry_run:
        video_links[vid] = record
        # Enrich matching video catalog row if present
        for vrow in registry.get("videos") or []:
            if not isinstance(vrow, dict):
                continue
            if str(vrow.get("external_post_id") or "") == vid or str(vrow.get("video_uid") or "") == vid:
                vrow["video_link_slug"] = slug
                vrow["video_shorturl"] = shorturl
                if place == "yt_pinned":
                    vrow["pinned_comment_slug"] = slug
                vrow["aa_creativeid"] = target["aa_creativeid"]
                vrow["attribution_mode"] = "direct_video_slug"
        _write_json_atomic(registry_path, registry)

    return {
        "ok": True,
        "reused": False,
        "dry_run": bool(dry_run),
        "record": record,
        "registry_path": str(registry_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mint $0 per-video LinkTwin shortlink & persist to attribution registry")
    parser.add_argument("--video-id", required=True, help="Video ID (e.g. YouTube ID, Reel ID, or job_id)")
    parser.add_argument("--account", required=True, help="Account key in attribution_master_registry.json (e.g. sofia_yt, sofia, carlos_ig)")
    parser.add_argument("--platform", required=True, choices=VALID_PLATFORMS, help="Platform code: fb | ig | yt")
    parser.add_argument("--placement", required=True, choices=VALID_PLACEMENTS, help="Link placement: yt_pinned | dm | caption | bio")
    parser.add_argument("--registry", type=pathlib.Path, default=DEFAULT_REGISTRY_PATH, help="Path to attribution_master_registry.json")
    parser.add_argument("--key-file", type=pathlib.Path, default=None, help="Optional LinkTwin API key file override")
    parser.add_argument("--dry-run", action="store_true", help="Resolve target and simulate mint without calling LinkTwin API or mutating registry")
    parser.add_argument("--json", action="store_true", help="Output compact JSON result")
    args = parser.parse_args(argv)

    result = mint_video_link(
        video_id=args.video_id,
        account=args.account,
        platform=args.platform,
        placement=args.placement,
        registry_path=args.registry,
        key_file=args.key_file,
        dry_run=bool(args.dry_run),
    )
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        rec = result["record"]
        mode = "DRY_RUN" if result["dry_run"] else ("REUSED" if result["reused"] else "MINTED")
        print(
            f"[{mode}] {rec['video_id']} -> {rec['shorturl']} "
            f"(account={rec['account']}, platform={rec['platform']}, placement={rec['placement']}, "
            f"aa_creativeid={rec['aa_creativeid']}, clicks={rec['clicks']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
