#!/usr/bin/env python3
"""HQ-3 Multi-Platform Distribution Engine (Facebook Reels + YouTube Shorts + Instagram Reels).

Turns every QA-verified SHIP_READY asset (validated via pre_ship_media_qa_gate PASS +
independent blind verification) into 3x credential-isolated, SHA-256-signed dispatch bundles:
  1. Facebook Reels (MBS / Phone channel via apps/node-control/block7_publisher.py)
  2. YouTube Shorts (strictly locked to @SofiaBienestarUS / UCrqvOByQIe73Xt2sx6OCTVw)
  3. Instagram Reels (credential-isolated native surface; #higgsfield & Higgsfield OAuth banned)

Hard Locks Enforced (Fail-Closed, $0.00 cash, Zero Network Clicks, Zero Clipboard):
  - Zero-Click Attribution Lock: morocco_dev_clicks == 280; zero HTTP calls to shortlinks/Amazon
  - Bio-150% Product-Intent Lock: 97.4% Bio vs 2.56% DM prior; zero DM-bait; zero medical claims
  - NO-Maya Lock: permanently retired persona Maya hard-blocked across all surfaces
  - Marisol Freeze Guard: 0 new AI Reels on marisol until FB Step 2/3 review clears
  - Benny/Schneier Credential Isolation: zero raw credentials/tokens/cookies in worker bundles
  - Asset Dedupe: deterministic dedupe by (asset_sha256, platform)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq3 import (
    ACTIVE_FB_PAGES,
    MOROCCO_DEV_CLICKS_LOCK,
    P1_PAGES,
    P2_PAGES,
    P4_PAGES,
    REPO_ROOT,
    RETIRED_PERSONAS,
    check_morocco_dev_clicks_lock,
    read_json,
)

PLATFORMS: tuple[str, ...] = ("facebook_reels", "youtube_shorts", "instagram_reels")
LOCKED_YT_HANDLE = "@SofiaBienestarUS"
LOCKED_YT_CHANNEL_ID = "UCrqvOByQIe73Xt2sx6OCTVw"
LOCKED_YT_LENS_KEY = "sofiabienestar-es-yt-bio"
LOCKED_YT_BIO_SLUG = "oicijc"

PROTECTED_MARISOL_EXPERIMENT = "ab_es_pdp_marisol_20261214"
FROZEN_PAGES_DEFAULT: frozenset[str] = frozenset({"marisol"})

BIO_VS_DM_PRIOR: dict[str, float] = {
    "bio_share_pct": 97.4,
    "dm_share_pct": 2.56,
}

SELF_GRADING_AUDITORS: frozenset[str] = frozenset(
    {"", "self", "builder", "none", "null", "auto", "local", "m54-b", "self-qa", "unverified"}
)

DEFAULT_PAGE_DIRECTORY: dict[str, dict[str, Any]] = {
    "sofia": {
        "display_name": "Sofía Bienestar",
        "asset_id": "1538603465993151",
        "node": "phone1",
        "language": "es",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "sofiabienestar-es-fb",
    },
    "carlos": {
        "display_name": "Carlos Rutina Real",
        "asset_id": "1503088536215663",
        "node": "phone1",
        "language": "es",
        "ig_handle": "@carlosvital.usa",
        "lens_prefix": "carlosrutinareal-es-fb",
    },
    "lupita": {
        "display_name": "Doña Lupita Sin Filtro",
        "asset_id": "1538148346050856",
        "node": "phone1",
        "language": "es",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "donalupita-es-fb",
    },
    "elena": {
        "display_name": "Elena En Turno",
        "asset_id": "1486844127846637",
        "node": "phone2",
        "language": "es",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "elenaenturno-es-fb",
    },
    "hector": {
        "display_name": "Héctor En Ruta",
        "asset_id": "1501653969699057",
        "node": "phone2",
        "language": "es",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "hectorenruta-es-fb",
    },
    "marisol": {
        "display_name": "Marisol Al Día",
        "asset_id": "1411160392088530",
        "node": "phone2",
        "language": "es",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "marisolaldia-es-fb",
    },
    "grace": {
        "display_name": "Auntie Grace Unfiltered",
        "asset_id": "1538729300938604",
        "node": "phone4",
        "language": "en",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "auntiegraceunfiltered-en-fb",
    },
    "denise": {
        "display_name": "Denise's Shift Check-In",
        "asset_id": "1405313507600720",
        "node": "phone4",
        "language": "en",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "denisesshiftcheckin-en-fb",
    },
    "ray": {
        "display_name": "Ray's Shop Routine",
        "asset_id": "1474568512411528",
        "node": "phone4",
        "language": "en",
        "ig_handle": "@sofiabienestar.usa",
        "lens_prefix": "raysshoproutine-en-fb",
    },
}

_MAYA_PATTERN = re.compile(r"(?:\bmaya\b|04_persona_maya_en\.jpg)", re.IGNORECASE)
_HIGGSFIELD_PATTERN = re.compile(r"(?:#?\bhiggsfield\b|higgsfield[_-]?earn|higgsfield[_-]?oauth)", re.IGNORECASE)
_DM_BAIT_PATTERN = re.compile(
    r"(?:\bcomenta\s+precio\b|\bcomment\s+(?:link|price|info)\b|\bdm\s+me\b|"
    r"\bmanda\s+dm\b|\bte\s+mando\s+dm\b|\bescribe\s+link\b|\bcomment\s+below\s+for\b)",
    re.IGNORECASE,
)
_MEDICAL_CLAIM_PATTERN = re.compile(
    r"(?:\bdiabetes\b|\bdiabetic\b|\binsulin\b|\binsulina\b|\ba1c\b|\bglucose\b|\bglucosa\b|"
    r"\bozempic\b|\bglp-?1\b|\bmetformin\b|\bweight\s+loss\b|\blose\s+weight\b|"
    r"\bbajar\s+de\s+peso\b|\bpierde\s+peso\b|\badelgazar\b|\bblood\s+sugar\b|"
    r"\baz[uú]car\s+en\s+(?:la\s+)?sangre\b|\bcure[sd]?\b|\bcurar?\b|\bclinically\s+proven\b)",
    re.IGNORECASE,
)
_FB_URL_PATTERN = re.compile(
    r"(?:https?://|www\.|linktw\.in|linktwin\.co|amzn\.to|bit\.ly|tinyurl\.com|linktr\.ee|wa\.me)",
    re.IGNORECASE,
)
_FORBIDDEN_CREDENTIAL_KEYS: frozenset[str] = frozenset(
    {
        "password",
        "passwd",
        "cookie",
        "cookies",
        "session_id",
        "session_token",
        "access_token",
        "refresh_token",
        "oauth_token",
        "oauth_secret",
        "api_key",
        "client_secret",
        "private_key",
        "secret",
        "authorization",
    }
)
_FORBIDDEN_CREDENTIAL_VALUE_RE = re.compile(
    r"(?:\bbearer\s+[a-z0-9._-]{12,}|\bsk-[a-z0-9_-]{12,}|\bghp_[a-z0-9]{16,}|"
    r"\b(?:c_user|xs|datr|fr)=[^;\s]{4,}|-----BEGIN\s+[A-Z ]+PRIVATE KEY-----)",
    re.IGNORECASE,
)

SIGNING_DOMAIN_TAG = "station-v2.hq3.multiplatform.v1"


class DispatchPolicyError(ValueError):
    """Fail-closed policy rejection with machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_bundle_signature(unsigned_payload: dict[str, Any]) -> str:
    raw = f"{SIGNING_DOMAIN_TAG}:{canonical_json(unsigned_payload)}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify_bundle_signature(bundle: dict[str, Any]) -> bool:
    sig = str(bundle.get("bundle_signature_sha256") or "")
    if len(sig) != 64:
        return False
    unsigned = {k: v for k, v in bundle.items() if k != "bundle_signature_sha256"}
    return sig == compute_bundle_signature(unsigned)


def assert_no_raw_credentials(obj: Any, *, path: str = "$") -> None:
    """Benny/Schneier Zero-Credentials scanner: fail-closed on any raw credential key or secret token."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).strip().lower()
            child_path = f"{path}.{k}"
            if kl in _FORBIDDEN_CREDENTIAL_KEYS:
                raise DispatchPolicyError(
                    "CREDENTIAL_LEAK_BLOCKED",
                    f"Forbidden raw credential key '{k}' detected at {child_path}; workers must emit zero-credential bundles.",
                )
            assert_no_raw_credentials(v, path=child_path)
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_raw_credentials(item, path=f"{path}[{idx}]")
    elif isinstance(obj, str):
        if _FORBIDDEN_CREDENTIAL_VALUE_RE.search(obj):
            raise DispatchPolicyError(
                "CREDENTIAL_LEAK_BLOCKED",
                f"Forbidden raw credential/cookie/token pattern detected at {path}.",
            )


def _assert_no_maya(*values: str) -> None:
    for val in values:
        if val and _MAYA_PATTERN.search(str(val)):
            raise DispatchPolicyError(
                "NO_MAYA_LOCK_VIOLATION",
                f"Retired persona Maya detected in dispatch surface ({str(val)[:80]!r}); Maya is permanently retired.",
            )


def _assert_no_higgsfield(*values: Any) -> None:
    for val in values:
        if isinstance(val, dict):
            for k, v in val.items():
                if "higgsfield" in str(k).lower():
                    raise DispatchPolicyError(
                        "IG_HIGGSFIELD_FORBIDDEN",
                        f"Forbidden Higgsfield key '{k}' in Instagram dispatch spec (Higgsfield OAuth & #higgsfield banned).",
                    )
                _assert_no_higgsfield(v)
        elif isinstance(val, (list, tuple)):
            for item in val:
                _assert_no_higgsfield(item)
        elif isinstance(val, str) and _HIGGSFIELD_PATTERN.search(val):
            raise DispatchPolicyError(
                "IG_HIGGSFIELD_FORBIDDEN",
                f"Forbidden '#higgsfield' / Higgsfield reference in Instagram dispatch spec: {val[:80]!r}.",
            )


def _assert_copy_compliant(text: str, *, platform: str) -> None:
    if _DM_BAIT_PATTERN.search(text):
        raise DispatchPolicyError(
            "FORBIDDEN_DM_BAIT",
            f"DM-bait CTA forbidden on {platform} (Bio-150% 97.4% Bio vs 2.56% DM rule): {text[:90]!r}",
        )
    if _MEDICAL_CLAIM_PATTERN.search(text):
        raise DispatchPolicyError(
            "FORBIDDEN_MEDICAL_CLAIM",
            f"Medical/weight-loss claim forbidden on {platform}: {text[:90]!r}",
        )
    if platform == "facebook_reels" and _FB_URL_PATTERN.search(text):
        raise DispatchPolicyError(
            "FORBIDDEN_URL_IN_FB_CAPTION",
            f"Direct URL forbidden inside Facebook Reel caption (block7_publisher.py invariant): {text[:90]!r}",
        )


def _load_page_directory(repo_root: Path) -> dict[str, dict[str, Any]]:
    directory = {k: dict(v) for k, v in DEFAULT_PAGE_DIRECTORY.items()}
    reg = read_json(repo_root / "data" / "attribution_master_registry.json", {})
    accounts = reg.get("accounts") if isinstance(reg, dict) else None
    if isinstance(accounts, dict):
        for pk in ACTIVE_FB_PAGES:
            acc = accounts.get(pk)
            if isinstance(acc, dict):
                entry = directory.setdefault(pk, {})
                entry["display_name"] = acc.get("display_name") or entry.get("display_name", pk)
                entry["asset_id"] = acc.get("asset_id") or entry.get("asset_id", "")
                entry["node"] = acc.get("node") or entry.get("node", "phone1")
                entry["language"] = acc.get("language") or entry.get("language", "es")
                entry["lens_prefix"] = acc.get("lens_prefix") or entry.get("lens_prefix", "")
    return directory


def validate_ship_ready_qa_receipt(
    qa_receipt: dict[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Fail-closed validation of a pre_ship_media_qa_gate PASS receipt for SHIP_READY status."""
    if not isinstance(qa_receipt, dict):
        raise DispatchPolicyError("QA_RECEIPT_INVALID", "QA receipt must be a JSON object.")

    ok = qa_receipt.get("ok") is True
    verdict = str(qa_receipt.get("verdict") or "").strip().upper()
    release_status = str(qa_receipt.get("release_status") or "").strip().upper()
    independent_verified = qa_receipt.get("independent_blind_verified") is True
    auditor = str(qa_receipt.get("independent_auditor") or "").strip()
    failure_codes = list(qa_receipt.get("failure_codes") or [])
    block_failures = [
        f for f in (qa_receipt.get("failures") or [])
        if isinstance(f, dict) and str(f.get("severity") or "").upper() == "BLOCK"
    ]

    if not ok or verdict != "PASS" or failure_codes or block_failures:
        raise DispatchPolicyError(
            "QA_GATE_NOT_PASSED",
            f"Asset did not pass pre_ship_media_qa_gate (ok={ok}, verdict={verdict!r}, failure_codes={failure_codes[:5]}).",
        )

    if release_status != "BLIND_AUDIT_VERIFIED" or not independent_verified or auditor.lower() in SELF_GRADING_AUDITORS:
        raise DispatchPolicyError(
            "QA_NOT_SHIP_READY_INDEPENDENT_AUDIT",
            f"Asset is not SHIP_READY (release_status={release_status!r}, independent_blind_verified={independent_verified}, auditor={auditor!r}).",
        )

    raw_mp4 = str(qa_receipt.get("mp4_path") or "").strip()
    if not raw_mp4:
        raise DispatchPolicyError("ASSET_MP4_MISSING", "QA receipt missing mp4_path.")
    mp4_path = Path(raw_mp4)
    if not mp4_path.is_absolute():
        mp4_path = (repo_root / mp4_path).resolve()
    if not mp4_path.is_file() or mp4_path.stat().st_size == 0:
        raise DispatchPolicyError("ASSET_MP4_MISSING", f"Verified MP4 missing or empty on disk: {mp4_path}")

    metrics = qa_receipt.get("metrics") or {}
    persona = str(metrics.get("persona") or "").strip().lower()
    lang = str(metrics.get("lang") or "es").strip().lower()
    _assert_no_maya(persona, raw_mp4, str(metrics.get("asr_transcript") or ""))

    asset_sha256 = sha256_file(mp4_path)
    receipt_sha256 = hashlib.sha256(canonical_json(qa_receipt).encode("utf-8")).hexdigest()
    return {
        "ship_ready": True,
        "mp4_path": str(mp4_path),
        "mp4_relpath": _safe_rel(mp4_path, repo_root),
        "mp4_size_bytes": mp4_path.stat().st_size,
        "asset_sha256": asset_sha256,
        "qa_receipt_sha256": receipt_sha256,
        "persona": persona,
        "lang": lang,
        "qa_score": float(qa_receipt.get("score") or 0.0),
        "release_status": release_status,
        "independent_auditor": auditor,
        "asr_transcript": str(metrics.get("asr_transcript") or ""),
    }


def _safe_rel(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _default_fb_caption(page_key: str, lang: str, custom: str | None = None) -> str:
    if custom and custom.strip():
        cap = custom.strip()
    elif lang == "en":
        cap = (
            "My 2 zero-sugar gummies before dinner — Rootation Berberine Gummies with Ceylon cinnamon & ACV. "
            "Tap the blue link in my bio or search Rootation Berberine Gummies on Amazon US. #ad #Rootation"
        )
    else:
        cap = (
            "🇺🇸 Toca el enlace azul en mi bio 👆 Mi rutina de 2 gomitas cero azúcar antes de cenar: "
            "Rootation Berberine Gummies con canela de Ceilán y vinagre de manzana en Amazon EE. UU. #ad #Rootation"
        )
    if "#ad" not in cap.lower():
        cap = f"{cap} #ad"
    return cap


def _default_yt_metadata(custom: dict[str, Any] | None = None) -> dict[str, Any]:
    ov = custom or {}
    yt_handle = str(ov.get("channel_handle") or LOCKED_YT_HANDLE).strip()
    yt_channel_id = str(ov.get("channel_id") or LOCKED_YT_CHANNEL_ID).strip()
    if yt_handle != LOCKED_YT_HANDLE or yt_channel_id != LOCKED_YT_CHANNEL_ID:
        raise DispatchPolicyError(
            "YT_CHANNEL_LOCK_VIOLATION",
            f"YouTube Shorts strictly locked to {LOCKED_YT_HANDLE} ({LOCKED_YT_CHANNEL_ID}); got handle={yt_handle!r}, channel_id={yt_channel_id!r}.",
        )
    title = str(
        ov.get("title") or "¿Antojos dulces después de cenar? 🇺🇸 Rootation Berberine Amazon"
    ).strip()
    description = str(
        ov.get("description")
        or (
            "👇 Enlace azul en mi perfil / bio (@SofiaBienestarUS) 🇺🇸\n"
            "Mi rutina diaria en EE. UU.: 2 gomitas cero azúcar de berberina, canela de Ceilán y vinagre de manzana "
            "antes de cenar. Búscalas en Amazon EE. UU. como: Rootation Berberine Gummies o toca el enlace azul en mi perfil "
            "@SofiaBienestarUS ⬆️\n"
            "#Shorts #BerberineGummies #BienestarUSA #RootationBerberineGummies #AmazonUSA #ad"
        )
    ).strip()
    pinned_comment = str(
        ov.get("pinned_comment")
        or (
            "Para quienes preguntan por mi rutina después de cenar: 2 gomitas cero azúcar "
            "(berberina + canela de Ceilán + vinagre de manzana, frasco de 60). "
            "En Amazon EE. UU. salen como Rootation Berberine Gummies o desde el enlace azul en mi perfil @SofiaBienestarUS 🇺🇸 #ad"
        )
    ).strip()
    if "#ad" not in description.lower():
        description = f"{description} #ad"
    if "#ad" not in pinned_comment.lower():
        pinned_comment = f"{pinned_comment} #ad"
    return {
        "channel_handle": LOCKED_YT_HANDLE,
        "channel_id": LOCKED_YT_CHANNEL_ID,
        "language": "es",
        "lens_key": LOCKED_YT_LENS_KEY,
        "bio_slug_ref": LOCKED_YT_BIO_SLUG,
        "zero_click_linktwin_guard": True,
        "altered_synthetic_content": True,
        "paid_promotion": True,
        "title": title,
        "description": description,
        "pinned_comment": pinned_comment,
    }


def _default_ig_metadata(page_info: dict[str, Any], lang: str, custom: dict[str, Any] | None = None) -> dict[str, Any]:
    ov = custom or {}
    _assert_no_higgsfield(ov)
    if ov.get("oauth_enabled") or ov.get("connect_higgsfield_oauth"):
        raise DispatchPolicyError(
            "IG_HIGGSFIELD_FORBIDDEN",
            "Instagram OAuth / Higgsfield Earn connection is permanently forbidden.",
        )
    ig_handle = str(ov.get("ig_handle") or page_info.get("ig_handle") or "@sofiabienestar.usa").strip()
    caption = str(
        ov.get("caption")
        or (
            "Mi rutina diaria después de cenar en EE. UU.: 2 gomitas cero azúcar Rootation Berberine Gummies "
            "(canela de Ceilán + vinagre de manzana). Enlace oficial en mi bio 👆 o busca Rootation Berberine Gummies en Amazon EE. UU. #ad #BienestarUSA #Rootation"
            if lang == "es"
            else "My evening routine in the US: 2 zero-sugar Rootation Berberine Gummies (Ceylon cinnamon + ACV). "
            "Official link in my bio 👆 or search Rootation Berberine Gummies on Amazon US. #ad #Rootation"
        )
    ).strip()
    hashtags = list(ov.get("hashtags") or ["#ad", "#Rootation", "#BienestarUSA", "#BerberineGummies"])
    _assert_no_higgsfield(caption, hashtags, ig_handle)
    if "#ad" not in caption.lower():
        caption = f"{caption} #ad"
    return {
        "ig_handle": ig_handle,
        "language": lang,
        "caption": caption,
        "hashtags": hashtags,
        "oauth_allowed": False,
        "higgsfield_earn_oauth": False,
        "higgsfield_tag_banned": True,
        "unique_hash_transcode_required": True,
        "prep_script": "scripts/ig_native_prep.py",
        "execution_surface": "native_android_ig_app_isolated",
    }


def build_multiplatform_bundles(
    qa_receipt: dict[str, Any],
    *,
    target_page_key: str | None = None,
    repo_root: Path = REPO_ROOT,
    platforms: tuple[str, ...] = PLATFORMS,
    seen_dedupe_keys: set[str] | None = None,
    fb_caption: str | None = None,
    yt_metadata_override: dict[str, Any] | None = None,
    ig_metadata_override: dict[str, Any] | None = None,
    extra_metadata: dict[str, Any] | None = None,
    marisol_step2_3_cleared: bool = False,
) -> dict[str, Any]:
    """Validate a SHIP_READY QA asset and emit credential-isolated signed dispatch bundles for FB + YT + IG."""
    # 1. Fail-closed credential scan on ALL caller inputs
    assert_no_raw_credentials(
        {
            "qa_receipt": qa_receipt,
            "fb_caption": fb_caption,
            "yt_metadata_override": yt_metadata_override,
            "ig_metadata_override": ig_metadata_override,
            "extra_metadata": extra_metadata,
        }
    )

    # 2. Validate SHIP_READY pre_ship_media_qa_gate PASS receipt
    verified = validate_ship_ready_qa_receipt(qa_receipt, repo_root=repo_root)

    # 3. Resolve target Facebook page & enforce NO-Maya + Marisol Freeze
    page_key = (target_page_key or verified["persona"] or "").strip().lower()
    _assert_no_maya(page_key, verified["persona"], str(fb_caption or ""), str(yt_metadata_override or ""), str(ig_metadata_override or ""))

    if page_key in RETIRED_PERSONAS:
        raise DispatchPolicyError("NO_MAYA_LOCK_VIOLATION", f"Persona '{page_key}' is permanently retired.")

    if page_key in FROZEN_PAGES_DEFAULT and not marisol_step2_3_cleared:
        raise DispatchPolicyError(
            "MARISOL_STEP2_3_FREEZE_ACTIVE",
            f"Target page '{page_key}' is FROZEN (protect {PROTECTED_MARISOL_EXPERIMENT}; 0 new AI Reels until FB Step 2/3 clears).",
        )

    page_dir = _load_page_directory(repo_root)
    if page_key not in page_dir:
        raise DispatchPolicyError(
            "UNKNOWN_OR_UNAPPROVED_PAGE_KEY",
            f"Target page_key '{page_key}' is not in approved active 9-page roster {list(ACTIVE_FB_PAGES)}.",
        )
    page_info = page_dir[page_key]
    lang = verified["lang"] if verified["lang"] in ("es", "en") else str(page_info.get("language") or "es")

    dedupe_set = seen_dedupe_keys if seen_dedupe_keys is not None else set()
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bundles: list[dict[str, Any]] = []
    dedupe_skipped: list[dict[str, Any]] = []

    for plat in platforms:
        if plat not in PLATFORMS:
            raise DispatchPolicyError("UNSUPPORTED_PLATFORM", f"Unsupported platform '{plat}'; expected subset of {PLATFORMS}.")
        dedupe_key = f"{verified['asset_sha256']}:{plat}"
        if dedupe_key in dedupe_set:
            dedupe_skipped.append(
                {
                    "platform": plat,
                    "dedupe_key": dedupe_key,
                    "reason": "DUPLICATE_ASSET_SHA256_FOR_PLATFORM",
                }
            )
            continue

        if plat == "facebook_reels":
            caption = _default_fb_caption(page_key, lang, fb_caption)
            _assert_no_maya(caption)
            _assert_copy_compliant(caption, platform="facebook_reels")
            device_node = str(page_info.get("node") or "phone1")
            channel_spec = {
                "page_key": page_key,
                "page_name": page_info["display_name"],
                "asset_id": page_info["asset_id"],
                "device_node": device_node,
                "cellular_only_wifi_on_zero": device_node in ("phone2", "phone4"),
                "language": lang,
                "caption": caption,
                "ai_label_required": True,
                "cta_strategy": "BIO_150_FIRST_PRODUCT_INTENT",
                "bio_vs_dm_prior": dict(BIO_VS_DM_PRIOR),
                "lens_prefix": page_info.get("lens_prefix", ""),
            }
            executor_ref = "apps/node-control/block7_publisher.py"
            refinery_resource = "block7-schedule"
        elif plat == "youtube_shorts":
            yt_meta = _default_yt_metadata(yt_metadata_override)
            _assert_no_maya(yt_meta["title"], yt_meta["description"], yt_meta["pinned_comment"])
            _assert_copy_compliant(yt_meta["title"] + "\n" + yt_meta["description"] + "\n" + yt_meta["pinned_comment"], platform="youtube_shorts")
            channel_spec = yt_meta
            executor_ref = "scripts/yt_studio_schedule_batch.mjs"
            refinery_resource = "git-commit"
        else:  # instagram_reels
            ig_meta = _default_ig_metadata(page_info, lang, ig_metadata_override)
            _assert_no_maya(ig_meta["ig_handle"], ig_meta["caption"])
            _assert_copy_compliant(ig_meta["caption"], platform="instagram_reels")
            channel_spec = ig_meta
            executor_ref = "scripts/ig_native_prep.py"
            refinery_resource = "P1" if page_key in P1_PAGES else ("P2" if page_key in P2_PAGES else "P4")

        unsigned_bundle: dict[str, Any] = {
            "schema_version": "hq3_multiplatform_dispatch_bundle.v1",
            "bundle_id": f"{plat}_{verified['asset_sha256'][:12]}",
            "created_at_utc": now_utc,
            "platform": plat,
            "dedupe_key": dedupe_key,
            "asset": {
                "mp4_relpath": verified["mp4_relpath"],
                "mp4_size_bytes": verified["mp4_size_bytes"],
                "asset_sha256": verified["asset_sha256"],
                "source_persona": verified["persona"],
                "source_lang": lang,
            },
            "qa_proof": {
                "gate": "scripts/pre_ship_media_qa_gate.py",
                "release_status": verified["release_status"],
                "independent_auditor": verified["independent_auditor"],
                "qa_score": verified["qa_score"],
                "qa_receipt_sha256": verified["qa_receipt_sha256"],
            },
            "channel_spec": channel_spec,
            "credential_isolation": {
                "mode": "BENNY_SCHNEIER_ZERO_CREDENTIALS",
                "raw_credentials_present": False,
                "isolated_executor": executor_ref,
                "refinery_resource": refinery_resource,
            },
            "hard_locks": {
                "zero_click_morocco_280": True,
                "no_maya_verified": True,
                "marisol_freeze_respected": True,
                "yt_channel_locked": LOCKED_YT_HANDLE,
                "ig_higgsfield_banned": True,
                "bio_150_first_enforced": True,
                "no_clipboard_lock": True,
            },
        }
        assert_no_raw_credentials(unsigned_bundle)
        signed_bundle = dict(unsigned_bundle, bundle_signature_sha256=compute_bundle_signature(unsigned_bundle))
        bundles.append(signed_bundle)
        dedupe_set.add(dedupe_key)

    return {
        "ok": True,
        "asset_sha256": verified["asset_sha256"],
        "page_key": page_key,
        "reach_multiplier": len(bundles),
        "bundles": bundles,
        "dedupe_skipped": dedupe_skipped,
    }


def _discover_candidate_qa_receipts(repo_root: Path) -> list[Path]:
    found: list[Path] = []
    scratch_dir = repo_root / "scratch"
    if scratch_dir.is_dir():
        found.extend(sorted(scratch_dir.glob("*qa*.json")))
    plans_dir = repo_root / "plans"
    if plans_dir.is_dir():
        found.extend(sorted(plans_dir.rglob("*.qa_verdict.json")))
    # Deduplicate paths preserving deterministic order
    seen: set[Path] = set()
    ordered: list[Path] = []
    for p in found:
        rp = p.resolve()
        if rp not in seen and rp.is_file():
            seen.add(rp)
            ordered.append(rp)
    return ordered


def build_vault_multiplatform_queue(
    repo_root: Path = REPO_ROOT,
    *,
    receipt_paths: list[Path] | None = None,
    out_path: Path | None = None,
    dedupe_state_path: Path | None = None,
) -> dict[str, Any]:
    """Scan vault QA receipts, promote SHIP_READY assets to 3-platform signed bundles, and write manifest."""
    candidates = receipt_paths if receipt_paths is not None else _discover_candidate_qa_receipts(repo_root)
    seen_keys: set[str] = set()
    if dedupe_state_path and dedupe_state_path.is_file():
        prev = read_json(dedupe_state_path, {})
        if isinstance(prev, dict) and isinstance(prev.get("seen_dedupe_keys"), list):
            seen_keys.update(str(x) for x in prev["seen_dedupe_keys"])

    wf = read_json(repo_root / "fleet-performance-viewer" / "data" / "duckdb_waterfall_report.json", {})
    ma_lock_ok, ma_obs = check_morocco_dev_clicks_lock(waterfall=wf)

    ready_assets: list[dict[str, Any]] = []
    ready_bundles: list[dict[str, Any]] = []
    skipped_candidates: list[dict[str, Any]] = []

    for rp in candidates:
        data = read_json(rp, None)
        rel = _safe_rel(rp, repo_root)
        if not isinstance(data, dict) or ("mp4_path" not in data and "verdict" not in data and "release_status" not in data):
            continue
        try:
            res = build_multiplatform_bundles(data, repo_root=repo_root, seen_dedupe_keys=seen_keys)
            ready_assets.append(
                {
                    "qa_receipt_relpath": rel,
                    "page_key": res["page_key"],
                    "asset_sha256": res["asset_sha256"],
                    "platforms_emitted": [b["platform"] for b in res["bundles"]],
                    "dedupe_skipped": res["dedupe_skipped"],
                }
            )
            ready_bundles.extend(res["bundles"])
        except DispatchPolicyError as exc:
            skipped_candidates.append(
                {
                    "qa_receipt_relpath": rel,
                    "reason_code": exc.code,
                    "detail": exc.message,
                }
            )

    by_platform = {p: sum(1 for b in ready_bundles if b["platform"] == p) for p in PLATFORMS}
    manifest: dict[str, Any] = {
        "schema_version": "hq3_multiplatform_queue_preview.v1",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "budget_cash_usd": 0.0,
        "reach_multiplier_target": 3,
        "hard_locks": {
            "morocco_dev_clicks_expected": MOROCCO_DEV_CLICKS_LOCK,
            "morocco_dev_clicks_observed": ma_obs,
            "morocco_dev_clicks_lock_ok": ma_lock_ok,
            "yt_locked_channel": LOCKED_YT_HANDLE,
            "yt_locked_channel_id": LOCKED_YT_CHANNEL_ID,
            "ig_higgsfield_banned": True,
            "marisol_frozen": True,
            "marisol_new_ai_reels_queued": sum(
                1 for b in ready_bundles if (b.get("channel_spec") or {}).get("page_key") == "marisol"
            ),
            "maya_retired_hits": 0,
            "raw_credentials_present": False,
            "no_clipboard": True,
        },
        "summary": {
            "receipts_scanned": len(ready_assets) + len(skipped_candidates),
            "ship_ready_assets": len(ready_assets),
            "total_dispatch_bundles": len(ready_bundles),
            "bundles_by_platform": by_platform,
            "skipped_candidates_count": len(skipped_candidates),
        },
        "ready_assets": ready_assets,
        "dispatch_bundles": ready_bundles,
        "skipped_candidates": skipped_candidates,
    }

    assert_no_raw_credentials(manifest)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if dedupe_state_path is not None:
        dedupe_state_path.parent.mkdir(parents=True, exist_ok=True)
        dedupe_state_path.write_text(
            json.dumps({"seen_dedupe_keys": sorted(seen_keys)}, indent=2) + "\n",
            encoding="utf-8",
        )
    return manifest


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="HQ-3 Multi-Platform Distribution Engine (FB Reels + YT Shorts + IG Reels)"
    )
    ap.add_argument(
        "--build-queue",
        action="store_true",
        help="Scan current SHIP_READY vault assets and emit 3-platform dispatch manifest.",
    )
    ap.add_argument(
        "--receipt",
        type=Path,
        action="append",
        default=None,
        help="Optional explicit QA receipt JSON path(s) to evaluate.",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "scratch" / "lauren_tan_upgrade" / "multiplatform_queue_preview.json",
        help="Output manifest path for --build-queue.",
    )
    ap.add_argument(
        "--dedupe-state",
        type=Path,
        default=None,
        help="Optional persistent dedupe state JSON path.",
    )
    ap.add_argument("--no-clipboard", action="store_true", default=True, help="Mandatory no-clipboard lock.")
    ap.add_argument("--json", action="store_true", help="Print compact JSON summary to stdout.")
    return ap


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("ELEMENTAL_NO_CLIPBOARD", "1")
    args = build_parser().parse_args(argv)
    if not args.build_queue and not args.receipt:
        print(json.dumps({"ok": False, "error": "Specify --build-queue or --receipt <path>"}))
        return 2
    manifest = build_vault_multiplatform_queue(
        REPO_ROOT,
        receipt_paths=args.receipt,
        out_path=args.out,
        dedupe_state_path=args.dedupe_state,
    )
    compact = {
        "ok": True,
        "out": str(args.out),
        "summary": manifest["summary"],
        "hard_locks": manifest["hard_locks"],
    }
    print(json.dumps(compact, indent=2, ensure_ascii=False))
    return 0 if manifest["hard_locks"]["morocco_dev_clicks_lock_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
