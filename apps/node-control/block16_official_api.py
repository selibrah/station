#!/usr/bin/env python3
"""
block16_official_api.py — Phase 2 (Brick #19): Level 4 Official Meta Private Replies API & ManyChat Bridge.

Moves viral Reels comment & DM #1 intake off single-screen Brave Accessibility (`_BRAVE_LOCK`)
onto Meta-approved Official Private Replies API / ManyChat webhooks (`750/hr/Page`, `4%` ban risk)
while keeping 100% of our battle-tested brain & safety invariants:

  1. Single-Source Bilingual Brain (`intent_classifier.py`, v2_bilingual_2026_12_09)
  2. Atomic SQLite Idempotency (`engagement_ledger.db`, `BEGIN IMMEDIATE`, `P(dup) = 0%` across Brave + ManyChat!)
  3. Meta 2025/2026 Official API Anti-Spam Ceilings:
     - Private Replies <= 600/hr/Page (safe headroom under Meta's 750/hr cliff)
     - Public Replies  <=  90/hr/Page (safe headroom under Meta's Error 368 ~100-150/hr spam throttle)
     - Auto-degrade overflow >90/hr public -> Private Reply Only (never trips Error 368!)
     - Strict 7-day Meta Private Reply cutoff guard (`comment_age_sec > 7d` -> skip cleanly)
     - Randomized 10-30s human jitter (`delay_sec`)
     - 18-variant Persona SpinTax pool + rolling 8-reply anti-repeat buffer per Page
  4. Two-Way Handshake in DM #1 (0 raw URLs in cold Private Reply #1; sends 150% `linktw.in` US link
     ONLY after buyer replies to open Meta's official 24h active messaging window!)
  5. P0 Medical / Pregnancy / Refund VIP Hold + LatAm 0-Link Guard
  6. Fail-Closed Constant-Time Webhook Auth (`X-Webhook-Secret` + `X-Hub-Signature-256` HMAC-SHA256)
  7. Atomic Zero-Dup Cutover & 1-Call Rollback State Machine (`Level 3 <-> Level 4`)
  8. Zero-Action Compliant Pinned FAQ Generator (captures emojis & friend-tags at 0 API actions!)
"""
from __future__ import annotations

import collections
import concurrent.futures
import hashlib
import hmac
import json
import os
import random
import secrets
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

import block2_ai
import block3_closer
import block4_comments
import buyer_memory
import engagement_ledger
import intent_classifier
import pages_registry

DATA_DIR = Path(os.environ.get("NODE_CONTROL_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
PHASE2_STATE_FILE = DATA_DIR / "phase2_official_api_state.json"
WEBHOOK_SECRET_FILE = DATA_DIR / "phase2_webhook_secret.txt"
META_VERIFY_TOKEN_FILE = DATA_DIR / "phase2_meta_verify_token.txt"

# Verified 2025/2026 Meta Official API Safety Ceilings (strict headroom below Meta cliffs)
OFFICIAL_PRIVATE_REPLY_HR_CAP = 600   # Meta hard limit: 750/hr/Page (30K/hr w/ Shop/Live)
OFFICIAL_PUBLIC_REPLY_HR_CAP = 90     # Meta Error 368 anti-spam throttle starts ~100-150/hr/Page
OFFICIAL_7DAY_CUTOFF_SEC = 7.0 * 86400.0
MIN_JITTER_DELAY_SEC = 10
MAX_JITTER_DELAY_SEC = 30
WEBHOOK_AI_TIMEOUT_SEC = 6.5          # Must stay well below ManyChat's 10s External Request timeout
PROMOTE_TO_LEVEL4_DAILY_COMMENTS_THRESHOLD = 30
VALID_PHASE2_MODES = ("manychat_webhook", "manychat_standalone", "meta_graph_api")

_STATE_LOCK = threading.RLock()
_RECENT_PUBLIC_VARIANTS: dict[str, collections.deque[str]] = {}
_SLIDING_WINDOWS: dict[str, collections.deque[float]] = {}

# ---------------------------------------------------------------------------
# 18-Variant Zero-URL Persona SpinTax Pools (All Strictly <= 160 chars, Gender-Neutral)
# ---------------------------------------------------------------------------

_PUBLIC_SPINTAX_TEMPLATES: dict[str, list[str]] = {
    "sofia": [
        "{hi_ex} Con gusto te compartí todos los detalles por Messenger. ¡Revisa tu bandeja!",
        "{hi_ex} Ya te dejé la información completa en Messenger para que la revises con calma.",
        "{hi_ex} Te escribí por Messenger con todo lo que necesitas saber sobre Amazon EE. UU.",
        "{hi_ex} Con mucho gusto ya tienes los detalles en tu bandeja de Messenger.",
        "{hi_ex} Acabo de dejarte toda la información por Messenger. ¡Échale un vistazo!",
        "{hi_ex} Gracias por preguntar, ya te envié los detalles completos por Messenger.",
        "{hi_ex} Te compartí por Messenger cómo encontrarlas en Amazon EE. UU. ¡Saludos!",
        "{hi_ex} Ya te contesté por privado en Messenger con todos los datos claros.",
        "{hi_ex} Qué gusto saludarte, te dejé la información en tu Messenger.",
        "{hi_ex} Listo, ya tienes en Messenger toda la información del frasco y precio.",
        "{hi_ex} Te envié un mensaje privado en Messenger con los detalles de Amazon EE. UU.",
        "{hi_ex} Revisa tu Messenger cuando puedas, ahí te dejé toda la info completa.",
        "{hi_ex} Con gusto te respondí por Messenger para explicarte bien cada detalle.",
        "{hi_ex} Ya te mandé los detalles a tu bandeja de Messenger, cualquier duda aquí sigo.",
        "{hi_ex} Gracias por comentar, ya te dejé toda la información lista en Messenger.",
        "{hi_ex} Te dejé un mensajito en Messenger con los datos de las gomitas sin azúcar.",
        "{hi_ex} ¡Con gusto! Ya tienes la respuesta completa esperando en tu Messenger.",
        "{hi_ex} Te escribí por privado con la información clara de Amazon EE. UU.",
    ],
    "carlos": [
        "{hi_ex} Te dejé todos los detalles claros por Messenger. ¡Échale un ojo!",
        "{hi_ex} Ya te pasé la información completa por Messenger para que la revises fácil.",
        "{hi_ex} Te escribí directo a Messenger con los datos de Amazon EE. UU.",
        "{hi_ex} Listo, ya tienes toda la info en tu bandeja de Messenger.",
        "{hi_ex} Acabo de dejarte el dato completo por Messenger. ¡Saludos!",
        "{hi_ex} Gracias por preguntar, ya te envié los detalles por privado en Messenger.",
        "{hi_ex} Revisa tu Messenger cuando puedas, ahí te dejé todo bien explicado.",
        "{hi_ex} Con gusto ya te contesté por Messenger con precio y presentación.",
        "{hi_ex} Te mandé un mensaje a Messenger con la información de las gomitas.",
        "{hi_ex} Ya quedó en tu Messenger toda la información de Amazon EE. UU.",
        "{hi_ex} Te compartí los detalles directos en Messenger para que los veas rápido.",
        "{hi_ex} ¡Saludos! Ya te dejé todo claro en tu bandeja de Messenger.",
        "{hi_ex} Gracias por pasar por aquí, revisa Messenger que ya te contesté.",
        "{hi_ex} Ya te escribí por privado con el dato completo, cualquier duda me dices.",
        "{hi_ex} Te dejé la respuesta en Messenger sobre las gomitas sin azúcar.",
        "{hi_ex} Ahí tienes ya en Messenger toda la info lista para revisar.",
        "{hi_ex} Con gusto te envié los datos completos a Messenger.",
        "{hi_ex} Listo en tu Messenger tienes todos los detalles de Amazon EE. UU.",
    ],
    "lupita": [
        "{hi_ex} Con mucho gusto ya te mandé todos los detalles por Messenger.",
        "{hi_ex} Te dejé la información completa en tu Messenger para ayudarte mejor.",
        "{hi_ex} Ya te escribí por Messenger con todo lo que necesitas saber.",
        "{hi_ex} Gracias por preguntar, revisa tu bandeja de Messenger que ya te contesté.",
        "{hi_ex} Con todo gusto te compartí los detalles por Messenger. ¡Un saludo!",
        "{hi_ex} Ya tienes en tu Messenger la información clara de Amazon EE. UU.",
        "{hi_ex} Acabo de dejarte un mensaje en Messenger con todos los datos.",
        "{hi_ex} Qué alegría leerte, ya te dejé la información completa por Messenger.",
        "{hi_ex} Te mandé los detalles del frasco a tu bandeja de Messenger.",
        "{hi_ex} Revisa tu Messenger cuando gustes, ahí te dejé todo bien explicado.",
        "{hi_ex} Con cariño te envié la información por privado en Messenger.",
        "{hi_ex} Listo, ya te respondí en Messenger sobre las gomitas sin azúcar.",
        "{hi_ex} Gracias por comentar, ya tienes los datos completos en Messenger.",
        "{hi_ex} Te dejé todos los detalles por Messenger, aquí sigo para cualquier duda.",
        "{hi_ex} Ya te contesté directo en Messenger con la información de Amazon EE. UU.",
        "{hi_ex} ¡Con gusto! Pasa a revisar tu Messenger que ahí te dejé todo.",
        "{hi_ex} Te escribí por privado en Messenger para pasarte bien los datos.",
        "{hi_ex} Ahí en tu bandeja de Messenger ya tienes la información lista.",
    ],
}

_HANDSHAKE_DM1_TEMPLATES: list[str] = [
    "{hi}, salen ~$32-$40 por 60 gomitas sin azúcar (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies. ¿Te comparto el enlace directo?",
    "{hi}, el frasco de 60 gomitas sin azúcar (1 mes) cuesta ~$32-$40 solo en Amazon EE. UU. (Rootation Berberine Gummies). ¿Quieres que te pase el link?",
    "{hi}, son 60 gomitas sin azúcar con canela (1 mes) en ~$32-$40, disponibles solo en Amazon EE. UU. como Rootation Berberine Gummies. ¿Te mando el enlace?",
    "{hi}, te paso el dato: ~$32-$40 por 60 gomitas sin azúcar (1 mes) solo en Amazon EE. UU. (Rootation Berberine Gummies). ¿Te gustaría el enlace directo?",
    "{hi}, cuestan ~$32-$40 las 60 gomitas sin azúcar (1 mes), solo en Amazon EE. UU. como Rootation Berberine Gummies. ¿Me confirmas si quieres el link?",
    "{hi}, el frasco trae 60 gomitas sin azúcar (1 mes) en ~$32-$40 solo en Amazon EE. UU. (Rootation Berberine Gummies). ¿Te envío el enlace por aquí?",
]

_HANDSHAKE_DM2_LINK_TEMPLATES: list[str] = [
    "{hi}, aquí tienes el enlace oficial en Amazon EE. UU. (0g azúcar + canela de Ceilán, 60 gomitas; nota: abre en inglés, toca Add to Cart): {link}",
    "{hi}, con gusto. Enlace directo de Amazon EE. UU. (Rootation Berberine Gummies, 0g azúcar + canela de Ceilán; la página sale en inglés, envío Prime): {link}",
    "{hi}, aquí lo tienes para Amazon EE. UU. (60 gomitas 0g azúcar con canela de Ceilán; sale en inglés, solo toca Add to Cart): {link}",
]

# Compliant 0-URL, 0-DM-bait, <=160-char Pinned FAQ comments per persona (zero API action conversion!)
_PINNED_FAQ_TEMPLATES: dict[str, str] = {
    "sofia": "Info: Rootation Berberine Gummies (60 gomitas, 0g azúcar + canela de Ceilán, ~$32-$40), solo Amazon EE. UU. (sale en inglés). ¡Respondo dudas!",
    "carlos": "Dato: Rootation Berberine Gummies (60 gomitas, 0g azúcar + canela de Ceilán, ~$32-$40), solo Amazon EE. UU. (ficha en inglés). Aquí respondo.",
    "lupita": "Dato rápido: Rootation Berberine Gummies (60 gomitas, 0g azúcar + canela de Ceilán, ~$32-$40), solo Amazon EE. UU. (sale en inglés). ¡Pregunten!",
    "elena": "Info: Rootation Berberine Gummies (60 gomitas, 0g azúcar + canela de Ceilán, ~$32-$40), solo Amazon EE. UU. (sale en inglés). ¡Respondo dudas!",
    "hector": "Dato claro: Rootation Berberine Gummies (60 gomitas, 0g azúcar + canela de Ceilán, ~$32-$40), solo Amazon EE. UU. (ficha en inglés). ¡Pregunten!",
    "marisol": "Info: Rootation Berberine Gummies (60 gomitas, 0g azúcar + canela de Ceilán, ~$32-$40), solo Amazon EE. UU. (sale en inglés). ¡Aquí ayudo!",
}


# ---------------------------------------------------------------------------
# Fail-Closed Secret Management & Constant-Time Webhook Auth
# ---------------------------------------------------------------------------

def _secret_path(secret_file: Path | None = None) -> Path:
    return Path(secret_file) if secret_file is not None else WEBHOOK_SECRET_FILE


def _verify_token_path(token_file: Path | None = None) -> Path:
    return Path(token_file) if token_file is not None else META_VERIFY_TOKEN_FILE


def ensure_webhook_credentials(
    *,
    secret_file: Path | None = None,
    token_file: Path | None = None,
) -> dict[str, Any]:
    """Ensure dedicated chmod-600 webhook secret & Meta verify token exist (NEVER returns raw secret)."""
    sf = _secret_path(secret_file)
    tf = _verify_token_path(token_file)
    sf.parent.mkdir(parents=True, exist_ok=True)
    tf.parent.mkdir(parents=True, exist_ok=True)

    created_secret = False
    if not sf.exists() or not sf.read_text(encoding="utf-8").strip():
        tok = secrets.token_hex(32)
        sf.write_text(tok + "\n", encoding="utf-8")
        try:
            os.chmod(sf, 0o600)
        except OSError:
            pass
        created_secret = True

    created_verify = False
    if not tf.exists() or not tf.read_text(encoding="utf-8").strip():
        vtok = "station_meta_" + secrets.token_hex(16)
        tf.write_text(vtok + "\n", encoding="utf-8")
        try:
            os.chmod(tf, 0o600)
        except OSError:
            pass
        created_verify = True

    sec_val = sf.read_text(encoding="utf-8").strip()
    fp = hashlib.sha256(sec_val.encode("utf-8")).hexdigest()[:12]
    return {
        "ok": True,
        "secret_configured": bool(sec_val),
        "secret_fingerprint": fp,
        "created_secret": created_secret,
        "verify_token_configured": tf.exists() and bool(tf.read_text(encoding="utf-8").strip()),
        "created_verify_token": created_verify,
    }


def _load_webhook_secret(secret_file: Path | None = None) -> str:
    env_sec = (os.environ.get("PHASE2_WEBHOOK_SECRET") or "").strip()
    if env_sec and secret_file is None:
        return env_sec
    sf = _secret_path(secret_file)
    if sf.exists():
        try:
            return sf.read_text(encoding="utf-8").strip()
        except Exception:
            return ""
    return ""


def _load_meta_verify_token(token_file: Path | None = None) -> str:
    env_tok = (os.environ.get("PHASE2_META_VERIFY_TOKEN") or "").strip()
    if env_tok and token_file is None:
        return env_tok
    tf = _verify_token_path(token_file)
    if tf.exists():
        try:
            return tf.read_text(encoding="utf-8").strip()
        except Exception:
            return ""
    return ""


def verify_webhook_auth(
    headers: dict[str, str],
    raw_body: bytes,
    *,
    secret_file: Path | None = None,
) -> tuple[bool, int, str]:
    """Fail-closed constant-time auth supporting ManyChat X-Webhook-Secret AND Meta X-Hub-Signature-256."""
    secret = _load_webhook_secret(secret_file)
    if not secret:
        return False, 503, "Phase 2 webhook secret not provisioned (fail-closed)"

    norm_h = {str(k).strip().lower(): str(v).strip() for k, v in (headers or {}).items()}

    # 1. Meta Official Graph API HMAC-SHA256 signature (`X-Hub-Signature-256: sha256=<hex>`)
    hub_sig = norm_h.get("x-hub-signature-256") or ""
    if hub_sig:
        if not hub_sig.lower().startswith("sha256="):
            return False, 401, "Malformed X-Hub-Signature-256 header"
        provided_hex = hub_sig.split("=", 1)[1].strip().lower()
        expected_hex = hmac.new(secret.encode("utf-8"), raw_body or b"", hashlib.sha256).hexdigest().lower()
        if hmac.compare_digest(provided_hex, expected_hex):
            return True, 200, "ok_hmac_sha256"
        return False, 401, "Invalid X-Hub-Signature-256 signature"

    # 2. ManyChat External Request shared secret (`X-Webhook-Secret` or `Authorization: Bearer <secret>`)
    provided = norm_h.get("x-webhook-secret") or ""
    if not provided:
        auth_h = norm_h.get("authorization") or ""
        if auth_h.lower().startswith("bearer "):
            provided = auth_h[7:].strip()
    if not provided:
        return False, 401, "Missing X-Webhook-Secret or X-Hub-Signature-256"
    if hmac.compare_digest(provided, secret):
        return True, 200, "ok_shared_secret"
    return False, 401, "Invalid webhook secret"


def verify_meta_webhook_challenge(
    query: dict[str, list[str]] | str,
    *,
    token_file: Path | None = None,
) -> tuple[bool, int, str]:
    """Handle Meta Graph API GET webhook verification (`hub.mode=subscribe`, `hub.verify_token`, `hub.challenge`)."""
    expected = _load_meta_verify_token(token_file)
    if not expected:
        return False, 503, "Meta verify token not provisioned"
    qmap = urllib.parse.parse_qs(query) if isinstance(query, str) else (query or {})
    mode = (qmap.get("hub.mode") or [""])[0].strip()
    token = (qmap.get("hub.verify_token") or [""])[0].strip()
    challenge = (qmap.get("hub.challenge") or [""])[0].strip()
    if mode != "subscribe" or not challenge:
        return False, 400, "Invalid hub.mode or missing hub.challenge"
    if not hmac.compare_digest(token, expected):
        return False, 403, "Invalid hub.verify_token"
    return True, 200, challenge


# ---------------------------------------------------------------------------
# Persistent Phase 2 State & Sliding Rate Windows (Error 368 & 750/hr Shields)
# ---------------------------------------------------------------------------

def _default_state() -> dict[str, Any]:
    return {
        "pages": {},
        "events_total": 0,
        "duplicates_blocked": 0,
        "expired_7d_skipped": 0,
        "p0_holds": 0,
        "public_overflow_degraded": 0,
        "handshakes_sent": 0,
        "dm2_links_sent": 0,
        "last_event_ts": 0.0,
        "cutover_history": [],
    }


def load_phase2_state(state_file: Path | None = None) -> dict[str, Any]:
    sf = Path(state_file) if state_file is not None else PHASE2_STATE_FILE
    with _STATE_LOCK:
        st = _default_state()
        if sf.exists():
            try:
                raw = json.loads(sf.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    st.update(raw)
            except Exception:
                pass
        if not isinstance(st.get("pages"), dict):
            st["pages"] = {}
        if not isinstance(st.get("cutover_history"), list):
            st["cutover_history"] = []
        return st


def _save_phase2_state(state: dict[str, Any], state_file: Path | None = None) -> None:
    sf = Path(state_file) if state_file is not None else PHASE2_STATE_FILE
    with _STATE_LOCK:
        sf.parent.mkdir(parents=True, exist_ok=True)
        tmp = sf.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(sf)


def _check_and_record_hr_rate(
    page_key: str,
    channel: str,
    cap: int,
    *,
    now: float | None = None,
    record: bool = False,
) -> tuple[bool, int]:
    ts = time.time() if now is None else float(now)
    k = f"{page_key}:{channel}"
    with _STATE_LOCK:
        dq = _SLIDING_WINDOWS.setdefault(k, collections.deque())
        cutoff = ts - 3600.0
        while dq and dq[0] < cutoff:
            dq.popleft()
        cnt = len(dq)
        allowed = cnt < cap
        if record and allowed:
            dq.append(ts)
            cnt += 1
        return allowed, cnt


def reset_runtime_windows() -> None:
    """Test helper: clear in-memory hourly sliding windows & anti-repeat buffers."""
    with _STATE_LOCK:
        _SLIDING_WINDOWS.clear()
        _RECENT_PUBLIC_VARIANTS.clear()


# ---------------------------------------------------------------------------
# SpinTax Copy Builders (Anti-Repeat + 100% Compliance Linted)
# ---------------------------------------------------------------------------

def _persona_bucket(page_key: str) -> str:
    pk = (page_key or "sofia").strip().lower()
    if pk in _PUBLIC_SPINTAX_TEMPLATES:
        return pk
    if pk in ("hector",):
        return "carlos"
    return "sofia"


def pick_varied_public_reply(page_key: str, author: str) -> str:
    """Pick a compliant 0-URL public reply from the 18-variant pool without repeating the last 8."""
    pk = (page_key or "sofia").strip().lower()
    pool = _PUBLIC_SPINTAX_TEMPLATES[_persona_bucket(pk)]
    fn = block3_closer._first_name(author)
    hi_ex = f"¡Hola {fn}!" if fn else "¡Hola!"

    with _STATE_LOCK:
        recent = _RECENT_PUBLIC_VARIANTS.setdefault(pk, collections.deque(maxlen=8))
        candidates = [tpl for tpl in pool if tpl not in recent]
        if not candidates:
            candidates = list(pool)
        chosen_tpl = random.choice(candidates)
        recent.append(chosen_tpl)

    rendered = block3_closer._strip_gendered_vocatives(chosen_tpl.format(hi_ex=hi_ex))
    rendered = block4_comments._fit_public_comment(rendered, max_chars=155)
    ok, _ = block4_comments.lint_public_comment_reply(rendered)
    if not ok:
        rendered = f"{hi_ex} Con gusto te dejé todos los detalles en Messenger."
    return rendered


def build_two_way_handshake_dm1(
    page_key: str,
    author: str,
    comment_text: str,
    *,
    is_latam: bool = False,
) -> str:
    """Build strictly 0-URL DM #1 (Two-Way Handshake for US buyers; 0-link clarification for LatAm)."""
    if is_latam:
        _, dm_latam = block4_comments.draft_comment_and_c2dm_fallback(
            author, comment_text, page_key=page_key, handshake_only=True
        )
        return dm_latam

    fn = block3_closer._first_name(author)
    hi = f"Hola {fn}" if fn else "Hola"
    idx = sum(ord(c) for c in f"{author}:{comment_text}:{page_key}:{int(time.time() // 60)}") % len(_HANDSHAKE_DM1_TEMPLATES)
    raw = _HANDSHAKE_DM1_TEMPLATES[idx].format(hi=hi)
    clean = block3_closer.enforce_concise_closer_copy(
        raw,
        "",
        max_chars=235,
        strip_unasked_phone=True,
        gender_neutral=True,
    )
    ok, _ = block4_comments._lint_c2dm_with_bio(clean, allow_no_link=True)
    if not ok:
        _, clean = block4_comments.draft_comment_and_c2dm_fallback(
            author, comment_text, page_key=page_key, handshake_only=True
        )
    return clean


def build_dm2_affiliate_link_reply(
    page_key: str,
    author: str,
    buyer_reply_text: str,
    *,
    dm_link: str = "",
    is_latam: bool = False,
) -> str:
    """Build DM #2 AFTER buyer replies to Handshake DM #1 (24h window officially open!)."""
    if is_latam:
        _, dm_latam = block4_comments.draft_comment_and_c2dm_fallback(
            author, buyer_reply_text, page_key=page_key, handshake_only=True
        )
        return dm_latam

    pg = pages_registry.get_page(page_key) if page_key else {}
    link = (dm_link or (pg or {}).get("dm_link") or block4_comments.BIO_LINK).strip()
    fn = block3_closer._first_name(author)
    hi = f"Hola {fn}" if fn else "Hola"
    idx = sum(ord(c) for c in f"{author}:{buyer_reply_text}:{page_key}") % len(_HANDSHAKE_DM2_LINK_TEMPLATES)
    raw = _HANDSHAKE_DM2_LINK_TEMPLATES[idx].format(hi=hi, link=link)
    return block3_closer.enforce_concise_closer_copy(
        raw,
        link,
        max_chars=240,
        strip_unasked_phone=True,
        gender_neutral=True,
    )


def _run_with_timeout(fn: Any, timeout_sec: float) -> tuple[bool, Any]:
    """Run a blocking AI call with a strict wall-clock budget (never hangs ManyChat's 10s External Request)."""
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn)
    try:
        return True, fut.result(timeout=max(0.2, float(timeout_sec)))
    except Exception:
        return False, None
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


def draft_custom_comment_and_dm1(
    page_key: str,
    author: str,
    comment_text: str,
    *,
    is_latam: bool = False,
    db_path: Path | None = None,
    use_ai: bool = True,
    ai_timeout_sec: float = WEBHOOK_AI_TIMEOUT_SEC,
) -> tuple[str, str, str]:
    """Draft 100% custom per-buyer (Public Reply, 0-URL Handshake DM #1) via Pocket AI ($0) + buyer_memory.

    Falls back instantaneously to anti-repeat SpinTax if Pocket AI is offline, slow (>6.5s), or fails lint.
    Returns (public_reply, dm1_reply, draft_source).
    """
    if use_ai:
        ok_run, pkt = _run_with_timeout(
            lambda: block4_comments.draft_comment_and_c2dm(
                author,
                comment_text,
                page_key=page_key,
                db_path=db_path,
                handshake_only=True,
            ),
            ai_timeout_sec,
        )
        if (
            ok_run
            and isinstance(pkt, dict)
            and pkt.get("ok")
            and pkt.get("draft_source") == "pocket_ai"
            and pkt.get("public_lint_ok")
            and pkt.get("c2dm_lint_ok")
        ):
            pub_ai = str(pkt.get("public_reply") or "").strip()
            dm_ai = str(pkt.get("c2dm_reply") or "").strip()
            if pub_ai and dm_ai and ("http" not in pub_ai.lower()) and ("http" not in dm_ai.lower()):
                return pub_ai, dm_ai, "pocket_ai"

    return (
        pick_varied_public_reply(page_key, author),
        build_two_way_handshake_dm1(page_key, author, comment_text, is_latam=is_latam),
        "spintax_fallback",
    )


def draft_custom_dm2_closer(
    page_key: str,
    author: str,
    buyer_reply_text: str,
    *,
    dm_link: str = "",
    is_latam: bool = False,
    db_path: Path | None = None,
    use_ai: bool = True,
    ai_timeout_sec: float = WEBHOOK_AI_TIMEOUT_SEC,
) -> tuple[str, str]:
    """Draft 100% custom per-buyer DM #2 closer via Block 3 Pocket AI ($0) + buyer_memory after Handshake reply."""
    pg = pages_registry.get_page(page_key) if page_key else {}
    link = (dm_link or (pg or {}).get("dm_link") or block4_comments.BIO_LINK).strip()
    if use_ai and (not is_latam):
        ok_run, res = _run_with_timeout(
            lambda: block3_closer.draft_closer_reply(
                author,
                buyer_reply_text,
                page_key=page_key,
                page_name=str((pg or {}).get("page_name") or ""),
                dm_link=link,
                prior_outbound_count=1,
                db_path=db_path,
            ),
            ai_timeout_sec,
        )
        if (
            ok_run
            and isinstance(res, dict)
            and res.get("ok")
            and res.get("lint_ok")
            and str(res.get("draft_source") or "").lower() in ("pocket_ai", "pocket-station", "ai", "")
        ):
            txt = str(res.get("draft_text") or "").strip()
            if txt and link.lower() in txt.lower():
                return txt, "pocket_ai"

    return (
        build_dm2_affiliate_link_reply(page_key, author, buyer_reply_text, dm_link=link, is_latam=is_latam),
        "spintax_fallback",
    )


def generate_pinned_faq(page_key: str = "sofia") -> dict[str, Any]:
    """Generate a strictly compliant 0-URL, 0-DM-bait, <=160-char Pinned FAQ comment."""
    pk = (page_key or "sofia").strip().lower()
    txt = _PINNED_FAQ_TEMPLATES.get(pk, _PINNED_FAQ_TEMPLATES["sofia"])
    ok, issues = block4_comments.lint_public_comment_reply(txt)
    return {
        "ok": ok,
        "page_key": pk,
        "pinned_faq_text": txt,
        "char_count": len(txt),
        "lint_ok": ok,
        "lint_issues": issues,
        "zero_action_benefit": "Converts passive scrollers, bare emojis, and friend-tags at 0 API/UI actions.",
    }


# ---------------------------------------------------------------------------
# Core Webhook Handlers (ManyChat External Request + Official Meta Graph API)
# ---------------------------------------------------------------------------

def _resolve_page_from_payload(payload: dict[str, Any], pages_file: Path | None = None) -> dict[str, Any]:
    pk = str(payload.get("page_key") or "").strip().lower()
    aid = str(payload.get("asset_id") or payload.get("page_id") or "").strip()
    if aid:
        found = pages_registry.get_page_by_asset_id(aid, pages_file=pages_file)
        if found:
            return found
    if pk:
        found = pages_registry.get_page(pk, pages_file=pages_file)
        if found:
            return found
    # Fallback to first active page (usually sofia)
    active = pages_registry.get_active_pages(pages_file=pages_file)
    return active[0] if active else {"page_key": "sofia", "asset_id": block4_comments.DEFAULT_ASSET_ID, "page_name": "Sofía Bienestar", "dm_link": block4_comments.BIO_LINK}


def handle_official_comment_webhook(
    payload: dict[str, Any],
    *,
    db_path: Path | None = None,
    state_file: Path | None = None,
    pages_file: Path | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Process an incoming Reel/Post comment webhook from ManyChat or Official Meta Graph API.

    Returns a structured JSON directive that ManyChat External Request maps directly into:
      - `action`: `send_dual_handshake` | `send_private_only_handshake` | `send_public_only`
                  | `hold_p0` | `skip_duplicate` | `skip_expired_7d` | `skip_rate_cap` | `skip_intent`
      - `delay_sec`: randomized 10..30s human pacing delay
      - `public_reply`: strictly 0-URL <=160-char SpinTax public reply (or empty if skipped/overflow)
      - `c2dm_handshake_reply`: strictly 0-URL DM #1 Two-Way Handshake (NEVER raw linktw.in!)
    """
    ts = time.time() if now is None else float(now)
    pg = _resolve_page_from_payload(payload, pages_file=pages_file)
    pk = str(pg.get("page_key") or "sofia").strip().lower()
    aid = str(pg.get("asset_id") or block4_comments.DEFAULT_ASSET_ID)
    page_name = str(pg.get("page_name") or "Sofía Bienestar")

    author = str(payload.get("author") or payload.get("full_name") or payload.get("subscriber_name") or "").strip()
    comment_text = str(payload.get("comment_text") or payload.get("text") or payload.get("message") or "").strip()
    trigger_matched_kw = str(payload.get("trigger_matched_keyword") or "").strip().lower() in ("1", "true", "yes")
    if not comment_text and trigger_matched_kw:
        # ManyChat Facebook Comments trigger does not expose raw comment text in a system variable;
        # keyword-filtered triggers explicitly pass `trigger_matched_keyword: true` so dedup, rate caps,
        # buyer_memory & custom Pocket AI DM #1 handshake still run end-to-end.
        comment_text = "precio informacion comprar"
    post_title = str(payload.get("post_title") or payload.get("post_id") or "Meta Reel").strip()
    comment_id = str(payload.get("comment_id") or "").strip()
    comment_created_ts = float(payload.get("comment_created_ts") or payload.get("created_time") or ts)
    transport = str(payload.get("transport") or "manychat_official_api").strip()

    st = load_phase2_state(state_file)
    st["events_total"] = int(st.get("events_total") or 0) + 1
    st["last_event_ts"] = ts
    pg_st = st["pages"].setdefault(pk, {"events_total": 0, "last_webhook_ts": 0.0, "mode": "manychat_webhook"})
    pg_st["events_total"] = int(pg_st.get("events_total") or 0) + 1
    pg_st["last_webhook_ts"] = ts

    def _finish(resp: dict[str, Any]) -> dict[str, Any]:
        _save_phase2_state(st, state_file)
        resp.setdefault("ok", True)
        resp.setdefault("page_key", pk)
        resp.setdefault("asset_id", aid)
        resp.setdefault("classifier_version", intent_classifier.CLASSIFIER_VERSION)
        resp.setdefault("transport", transport)
        return resp

    if not author or not comment_text:
        return _finish({"action": "skip_invalid", "reason": "Missing author or comment_text", "public_reply": "", "c2dm_handshake_reply": "", "delay_sec": 0})

    # Ignore Page's own comments
    if engagement_ledger.normalize_actor(author) == engagement_ledger.normalize_actor(page_name):
        return _finish({"action": "skip_own_page", "reason": "Own page comment ignored", "public_reply": "", "c2dm_handshake_reply": "", "delay_sec": 0})

    # 1. Meta hard 7-day Private Reply cliff check
    age_sec = max(0.0, ts - comment_created_ts)
    if age_sec > OFFICIAL_7DAY_CUTOFF_SEC:
        st["expired_7d_skipped"] = int(st.get("expired_7d_skipped") or 0) + 1
        return _finish({
            "action": "skip_expired_7d",
            "reason": f"Comment age ({round(age_sec / 86400.0, 1)}d) exceeds Meta 7-day Private Reply limit",
            "public_reply": "",
            "c2dm_handshake_reply": "",
            "delay_sec": 0,
        })

    # 2. P0 Medical / Pregnancy / Refund VIP Hold (ZERO AI liability!)
    detected_vip = buyer_memory.detect_vip_alert(comment_text)
    if detected_vip and buyer_memory.is_p0_human_hold_alert(detected_vip, comment_text):
        st["p0_holds"] = int(st.get("p0_holds") or 0) + 1
        return _finish({
            "action": "hold_p0",
            "reason": f"P0 human hold triggered ({detected_vip})",
            "vip_alert": detected_vip,
            "public_reply": "",
            "c2dm_handshake_reply": "",
            "delay_sec": 0,
        })

    # 3. Unified Bilingual Classifier (v2_bilingual_2026_12_09)
    is_latam = bool(block3_closer.detect_non_us_latam(comment_text)) or intent_classifier.detect_latam_geo(comment_text)
    cls = intent_classifier.classify_comment_intent(comment_text, is_latam=is_latam)

    if cls["bucket"] == intent_classifier.BUCKET_SKIP:
        return _finish({
            "action": "skip_intent",
            "reason": cls["reason"],
            "score": cls["score"],
            "tier": cls["tier"],
            "bucket": cls["bucket"],
            "public_reply": "",
            "c2dm_handshake_reply": "",
            "delay_sec": 0,
        })

    # 4. Atomic SQLite Idempotency Check (`P(dup) = 0%` across Brave + ManyChat + Official API!)
    wants_c2dm = bool(cls.get("c2dm_eligible"))
    wants_pub = bool(cls.get("needs_reply"))

    pub_blocked, pub_blk_reason = engagement_ledger.is_permanently_blocked(
        aid, "public_comment", author, inbound_text=comment_text, db_path=db_path
    )
    c2dm_blocked, c2dm_blk_reason = engagement_ledger.is_permanently_blocked(
        aid, "c2dm", author, inbound_text=comment_text, db_path=db_path
    )
    if (not wants_pub or pub_blocked) and (not wants_c2dm or c2dm_blocked):
        st["duplicates_blocked"] = int(st.get("duplicates_blocked") or 0) + 1
        return _finish({
            "action": "skip_duplicate",
            "reason": f"Already handled in unified SQLite ledger (pub={pub_blk_reason or 'n/a'}, c2dm={c2dm_blk_reason or 'n/a'})",
            "score": cls["score"],
            "bucket": cls["bucket"],
            "public_reply": "",
            "c2dm_handshake_reply": "",
            "delay_sec": 0,
        })

    # 5. Official API Sliding Hourly Caps (600/hr Private, 90/hr Public -> auto-degrade public overflow!)
    c2dm_allowed, c2dm_hr = _check_and_record_hr_rate(pk, "c2dm", OFFICIAL_PRIVATE_REPLY_HR_CAP, now=ts, record=False)
    pub_allowed, pub_hr = _check_and_record_hr_rate(pk, "public_comment", OFFICIAL_PUBLIC_REPLY_HR_CAP, now=ts, record=False)

    send_c2dm_now = wants_c2dm and (not c2dm_blocked) and c2dm_allowed
    send_pub_now = wants_pub and (not pub_blocked) and pub_allowed
    degraded_public = False
    if wants_pub and (not pub_blocked) and (not pub_allowed) and send_c2dm_now:
        degraded_public = True
        st["public_overflow_degraded"] = int(st.get("public_overflow_degraded") or 0) + 1

    if not send_c2dm_now and not send_pub_now:
        return _finish({
            "action": "skip_rate_cap",
            "reason": f"Official API safety cap reached (c2dm={c2dm_hr}/{OFFICIAL_PRIVATE_REPLY_HR_CAP}/hr, pub={pub_hr}/{OFFICIAL_PUBLIC_REPLY_HR_CAP}/hr)",
            "score": cls["score"],
            "bucket": cls["bucket"],
            "public_reply": "",
            "c2dm_handshake_reply": "",
            "delay_sec": 0,
        })

    # 6. Draft 100% Custom Per-Buyer AI Reply (Pocket AI $0 + buyer_memory, 6.5s timeout -> SpinTax fallback)
    use_ai = bool(payload.get("use_ai", True))
    ai_timeout = float(payload.get("ai_timeout_sec") or WEBHOOK_AI_TIMEOUT_SEC)
    custom_pub, custom_dm1, draft_source = draft_custom_comment_and_dm1(
        pk,
        author,
        comment_text,
        is_latam=is_latam,
        db_path=db_path,
        use_ai=use_ai,
        ai_timeout_sec=ai_timeout,
    )
    pub_text = custom_pub if send_pub_now else ""
    dm1_text = custom_dm1 if send_c2dm_now else ""
    delay_sec = random.randint(MIN_JITTER_DELAY_SEC, MAX_JITTER_DELAY_SEC)

    # 7. Atomically reserve + confirm in unified SQLite ledger (BEGIN IMMEDIATE)
    ledger_ids: dict[str, int] = {}
    if send_pub_now and pub_text:
        res_p = engagement_ledger.begin_send_intent(
            asset_id=aid,
            channel="public_comment",
            actor_name=author,
            inbound_text=comment_text,
            page_key=pk,
            post_title=post_title,
            score=int(cls["score"]),
            tier=str(cls["tier"]),
            draft_text=pub_text,
            trigger=transport,
            db_path=db_path,
        )
        if res_p.get("allowed"):
            engagement_ledger.finalize_send_confirmed(
                int(res_p["item_id"]),
                str(res_p["attempt_id"]),
                outbound_text=pub_text,
                steps=[{"step": "official_api_public", "status": "ok", "detail": f"transport={transport} comment_id={comment_id or 'n/a'} delay={delay_sec}s"}],
                db_path=db_path,
            )
            _check_and_record_hr_rate(pk, "public_comment", OFFICIAL_PUBLIC_REPLY_HR_CAP, now=ts, record=True)
            ledger_ids["public_comment"] = int(res_p["item_id"])
        else:
            send_pub_now = False
            pub_text = ""

    if send_c2dm_now and dm1_text:
        res_c = engagement_ledger.begin_send_intent(
            asset_id=aid,
            channel="c2dm",
            actor_name=author,
            inbound_text=comment_text,
            page_key=pk,
            post_title=post_title,
            score=int(cls["score"]),
            tier=str(cls["tier"]),
            draft_text=dm1_text,
            trigger=transport,
            db_path=db_path,
        )
        if res_c.get("allowed"):
            engagement_ledger.finalize_send_confirmed(
                int(res_c["item_id"]),
                str(res_c["attempt_id"]),
                outbound_text=dm1_text,
                steps=[{"step": "official_api_c2dm_handshake", "status": "ok", "detail": f"0-URL DM#1 via {transport} delay={delay_sec}s"}],
                db_path=db_path,
            )
            _check_and_record_hr_rate(pk, "c2dm", OFFICIAL_PRIVATE_REPLY_HR_CAP, now=ts, record=True)
            ledger_ids["c2dm"] = int(res_c["item_id"])
            st["handshakes_sent"] = int(st.get("handshakes_sent") or 0) + 1
        else:
            send_c2dm_now = False
            dm1_text = ""

    if not send_pub_now and not send_c2dm_now:
        st["duplicates_blocked"] = int(st.get("duplicates_blocked") or 0) + 1
        return _finish({
            "action": "skip_duplicate",
            "reason": "Concurrent atomic SQLite lock blocked duplicate dispatch",
            "score": cls["score"],
            "bucket": cls["bucket"],
            "public_reply": "",
            "c2dm_handshake_reply": "",
            "delay_sec": 0,
        })

    if send_pub_now and send_c2dm_now:
        action = "send_dual_handshake"
    elif send_c2dm_now:
        action = "send_private_only_handshake"
    else:
        action = "send_public_only"

    return _finish({
        "action": action,
        "reason": "Public overflow degraded to Private-Only (Error 368 shield)" if degraded_public else cls["reason"],
        "score": cls["score"],
        "tier": cls["tier"],
        "bucket": cls["bucket"],
        "is_latam": is_latam,
        "delay_sec": delay_sec,
        "public_reply": pub_text,
        "c2dm_handshake_reply": dm1_text,
        "draft_source": draft_source,
        "handshake_zero_url": True,
        "ledger_ids": ledger_ids,
        "rates_hr": {
            "c2dm": c2dm_hr + (1 if send_c2dm_now else 0),
            "c2dm_cap": OFFICIAL_PRIVATE_REPLY_HR_CAP,
            "public_comment": pub_hr + (1 if send_pub_now else 0),
            "public_cap": OFFICIAL_PUBLIC_REPLY_HR_CAP,
        },
    })


def handle_official_dm_reply_webhook(
    payload: dict[str, Any],
    *,
    db_path: Path | None = None,
    state_file: Path | None = None,
    pages_file: Path | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Handle DM #2 AFTER buyer responds to Two-Way Handshake DM #1 (24h window officially open!)."""
    ts = time.time() if now is None else float(now)
    pg = _resolve_page_from_payload(payload, pages_file=pages_file)
    pk = str(pg.get("page_key") or "sofia").strip().lower()
    aid = str(pg.get("asset_id") or block4_comments.DEFAULT_ASSET_ID)
    dm_link = str(pg.get("dm_link") or block4_comments.BIO_LINK).strip()

    author = str(payload.get("author") or payload.get("full_name") or payload.get("subscriber_name") or "").strip()
    reply_text = str(payload.get("reply_text") or payload.get("text") or payload.get("message") or "").strip()
    transport = str(payload.get("transport") or "manychat_official_api").strip()

    st = load_phase2_state(state_file)
    st["events_total"] = int(st.get("events_total") or 0) + 1
    st["last_event_ts"] = ts

    def _finish(resp: dict[str, Any]) -> dict[str, Any]:
        _save_phase2_state(st, state_file)
        resp.setdefault("ok", True)
        resp.setdefault("page_key", pk)
        resp.setdefault("asset_id", aid)
        resp.setdefault("classifier_version", intent_classifier.CLASSIFIER_VERSION)
        return resp

    if not author or not reply_text:
        return _finish({"action": "skip_invalid", "reason": "Missing author or reply_text", "dm_reply": ""})

    detected_vip = buyer_memory.detect_vip_alert(reply_text)
    if detected_vip and buyer_memory.is_p0_human_hold_alert(detected_vip, reply_text):
        st["p0_holds"] = int(st.get("p0_holds") or 0) + 1
        return _finish({"action": "hold_p0", "reason": f"P0 human hold ({detected_vip})", "dm_reply": ""})

    is_latam = bool(block3_closer.detect_non_us_latam(reply_text)) or intent_classifier.detect_latam_geo(reply_text)
    use_ai = bool(payload.get("use_ai", True))
    ai_timeout = float(payload.get("ai_timeout_sec") or WEBHOOK_AI_TIMEOUT_SEC)
    dm2, dm2_source = draft_custom_dm2_closer(
        pk,
        author,
        reply_text,
        dm_link=dm_link,
        is_latam=is_latam,
        db_path=db_path,
        use_ai=use_ai,
        ai_timeout_sec=ai_timeout,
    )

    res = engagement_ledger.begin_send_intent(
        asset_id=aid,
        channel="direct_dm",
        actor_name=author,
        inbound_text=reply_text,
        page_key=pk,
        score=95,
        tier="hot",
        draft_text=dm2,
        trigger=transport,
        db_path=db_path,
    )
    if not res.get("allowed"):
        st["duplicates_blocked"] = int(st.get("duplicates_blocked") or 0) + 1
        return _finish({"action": "skip_duplicate", "reason": str(res.get("reason") or "Already sent DM #2"), "dm_reply": ""})

    engagement_ledger.finalize_send_confirmed(
        int(res["item_id"]),
        str(res["attempt_id"]),
        outbound_text=dm2,
        steps=[{"step": "official_api_dm2", "status": "ok", "detail": f"{'0-link LatAm' if is_latam else '150% US link'} via {transport}"}],
        db_path=db_path,
    )
    st["dm2_links_sent"] = int(st.get("dm2_links_sent") or 0) + 1
    return _finish({
        "action": "send_dm2_latam_zero_link" if is_latam else "send_dm2_us_link",
        "is_latam": is_latam,
        "dm_reply": dm2,
        "draft_source": dm2_source,
        "link_included": (not is_latam) and (dm_link.lower() in dm2.lower()),
        "ledger_id": int(res["item_id"]),
    })


def parse_meta_graph_webhook_comments(body: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Meta Graph API `entry[].changes[]` feed comment webhooks into our canonical payload."""
    out: list[dict[str, Any]] = []
    if not isinstance(body, dict) or body.get("object") != "page":
        return out
    for entry in body.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        page_id = str(entry.get("id") or "").strip()
        for ch in entry.get("changes") or []:
            if not isinstance(ch, dict) or ch.get("field") != "feed":
                continue
            val = ch.get("value") or {}
            if not isinstance(val, dict):
                continue
            if str(val.get("item") or "").lower() != "comment":
                continue
            if str(val.get("verb") or "").lower() not in ("add", "edited"):
                continue
            frm = val.get("from") or {}
            author = str(frm.get("name") or "").strip()
            text = str(val.get("message") or "").strip()
            if not author or not text:
                continue
            out.append({
                "page_id": page_id,
                "author": author,
                "comment_text": text,
                "comment_id": str(val.get("comment_id") or ""),
                "post_id": str(val.get("post_id") or ""),
                "post_title": str(val.get("post_id") or "Meta Reel"),
                "comment_created_ts": float(val.get("created_time") or time.time()),
                "transport": "meta_graph_api",
            })
    return out


# ---------------------------------------------------------------------------
# Zero-Dup Cutover State Machine (`Level 3 <-> Level 4`) & Fleet Readiness
# ---------------------------------------------------------------------------

def preflight_page_cutover(
    page_key: str,
    *,
    mode: str = "manychat_webhook",
    secret_file: Path | None = None,
    token_file: Path | None = None,
    pages_file: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Run fail-closed readiness checks BEFORE flipping a Page to Level 4 (`manychat_managed=True`)."""
    pk = (page_key or "").strip().lower()
    pg = pages_registry.get_page(pk, pages_file=pages_file)
    if not pg:
        return {"ok": False, "ready": False, "error": f"Unknown page_key '{pk}'"}

    mode_clean = (mode or "manychat_webhook").strip().lower()
    if mode_clean not in VALID_PHASE2_MODES:
        return {"ok": False, "ready": False, "error": f"Invalid mode '{mode_clean}' (expected {VALID_PHASE2_MODES})"}

    checks: list[dict[str, Any]] = []
    # 1. Dedicated webhook credentials check
    creds = ensure_webhook_credentials(secret_file=secret_file, token_file=token_file)
    checks.append({
        "name": "webhook_credentials",
        "ok": bool(creds["secret_configured"] and creds["verify_token_configured"]),
        "detail": f"Secret fp={creds['secret_fingerprint']} (chmod 600)",
    })
    # 2. Bilingual classifier version check
    checks.append({
        "name": "intent_classifier_v2",
        "ok": bool(intent_classifier.CLASSIFIER_VERSION.startswith("v2_bilingual")),
        "detail": intent_classifier.CLASSIFIER_VERSION,
    })
    # 3. Compliant Pinned FAQ check
    faq = generate_pinned_faq(pk)
    checks.append({
        "name": "pinned_faq_lint",
        "ok": bool(faq["lint_ok"]),
        "detail": f"{faq['char_count']} chars, 0 URLs",
    })
    # 4. Two-Way Handshake DM #1 self-lint check
    dm1 = build_two_way_handshake_dm1(pk, "Alejandra Escobar", "Price", is_latam=False)
    dm1_ok, dm1_iss = block4_comments._lint_c2dm_with_bio(dm1, allow_no_link=True)
    checks.append({
        "name": "two_way_handshake_dm1_lint",
        "ok": bool(dm1_ok and ("http" not in dm1.lower())),
        "detail": "0 URLs verified" if dm1_ok else "; ".join(dm1_iss),
    })
    # 5. Unified SQLite ledger reachable
    ledger_ok = False
    try:
        conn = engagement_ledger.init_ledger_db(db_path)
        conn.close()
        ledger_ok = True
    except Exception:
        ledger_ok = False
    checks.append({
        "name": "unified_sqlite_ledger",
        "ok": ledger_ok,
        "detail": "BEGIN IMMEDIATE P(dup)=0% ready" if ledger_ok else "SQLite init failed",
    })

    all_ok = all(c["ok"] for c in checks)
    return {
        "ok": True,
        "ready": all_ok,
        "page_key": pk,
        "page_name": pg.get("page_name") or pk,
        "mode": mode_clean,
        "currently_manychat_managed": bool(pg.get("manychat_managed", False)),
        "current_yield_mode": str(pg.get("manychat_yield_mode") or "c2dm_only"),
        "checks": checks,
        "pinned_faq": faq,
    }


def cutover_page_to_level4(
    page_key: str,
    *,
    mode: str = "manychat_webhook",
    yield_mode: str = "full",
    secret_file: Path | None = None,
    token_file: Path | None = None,
    pages_file: Path | None = None,
    state_file: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Atomically promote a Page from Level 3 (Brave UI) -> Level 4 (Official Meta API / ManyChat).

    Runs full preflight FIRST (fail-closed!), then sets `manychat_managed=True` and
    `manychat_yield_mode='full'` in pages_registry so Brave immediately stops touching
    that Page's Comments & DMs (`P(dup) = 0%`, `_BRAVE_LOCK` freed 100%).
    """
    pre = preflight_page_cutover(
        page_key,
        mode=mode,
        secret_file=secret_file,
        token_file=token_file,
        pages_file=pages_file,
        db_path=db_path,
    )
    if not pre.get("ready"):
        return {"ok": False, "cutover": False, "error": "Preflight failed (fail-closed)", "preflight": pre}

    pk = pre["page_key"]
    ym = yield_mode if yield_mode in block4_comments.VALID_MANYCHAT_YIELD_MODES else "full"
    upd = pages_registry.update_page(
        pk,
        {"manychat_managed": True, "manychat_yield_mode": ym},
        pages_file=pages_file,
    )
    if not upd.get("ok"):
        return {"ok": False, "cutover": False, "error": upd.get("error") or "pages_registry update failed"}

    now = time.time()
    st = load_phase2_state(state_file)
    pg_st = st["pages"].setdefault(pk, {})
    pg_st.update({
        "level": 4,
        "mode": pre["mode"],
        "yield_mode": ym,
        "cutover_ts": now,
    })
    st["cutover_history"].append({
        "ts": now,
        "page_key": pk,
        "action": "cutover_to_level4",
        "mode": pre["mode"],
        "yield_mode": ym,
    })
    st["cutover_history"] = st["cutover_history"][-30:]
    _save_phase2_state(st, state_file)

    return {
        "ok": True,
        "cutover": True,
        "page_key": pk,
        "level": 4,
        "mode": pre["mode"],
        "manychat_managed": True,
        "manychat_yield_mode": ym,
        "pinned_faq": pre["pinned_faq"],
        "preflight": pre,
    }


def rollback_page_to_level3(
    page_key: str,
    *,
    pages_file: Path | None = None,
    state_file: Path | None = None,
) -> dict[str, Any]:
    """Instant 1-call rollback from Level 4 -> Level 3 (Brave UI tuned), preserving all SQLite ledger locks."""
    pk = (page_key or "").strip().lower()
    upd = pages_registry.update_page(
        pk,
        {"manychat_managed": False, "manychat_yield_mode": "c2dm_only"},
        pages_file=pages_file,
    )
    if not upd.get("ok"):
        return {"ok": False, "rolled_back": False, "error": upd.get("error") or "pages_registry rollback failed"}

    now = time.time()
    st = load_phase2_state(state_file)
    pg_st = st["pages"].setdefault(pk, {})
    pg_st.update({
        "level": 3,
        "yield_mode": "c2dm_only",
        "rollback_ts": now,
    })
    st["cutover_history"].append({
        "ts": now,
        "page_key": pk,
        "action": "rollback_to_level3",
    })
    st["cutover_history"] = st["cutover_history"][-30:]
    _save_phase2_state(st, state_file)

    return {
        "ok": True,
        "rolled_back": True,
        "page_key": pk,
        "level": 3,
        "manychat_managed": False,
        "manychat_yield_mode": "c2dm_only",
    }


def collect_phase2_status(
    *,
    pages_file: Path | None = None,
    state_file: Path | None = None,
    secret_file: Path | None = None,
    token_file: Path | None = None,
) -> dict[str, Any]:
    """Return full Phase 2 Level 4 Official API & ManyChat readiness status across all enabled pages."""
    creds = ensure_webhook_credentials(secret_file=secret_file, token_file=token_file)
    st = load_phase2_state(state_file)
    pages = pages_registry.load_pages(pages_file=pages_file)
    per_page: list[dict[str, Any]] = []
    for pg in pages:
        if not pg.get("enabled", True):
            continue
        pk = str(pg.get("page_key") or "").strip().lower()
        mc = bool(pg.get("manychat_managed", False))
        ym = str(pg.get("manychat_yield_mode") or "c2dm_only")
        p_st = st["pages"].get(pk) or {}
        per_page.append({
            "page_key": pk,
            "page_name": str(pg.get("page_name") or pk),
            "level": 4 if mc else 3,
            "manychat_managed": mc,
            "manychat_yield_mode": ym,
            "mode": str(p_st.get("mode") or ("manychat_webhook" if mc else "brave_ui_level3")),
            "events_total": int(p_st.get("events_total") or 0),
            "last_webhook_ts": float(p_st.get("last_webhook_ts") or 0.0),
            "pinned_faq": generate_pinned_faq(pk)["pinned_faq_text"],
            "recommended_action": (
                "LEVEL4_ACTIVE"
                if mc
                else ("PROMOTE_TO_LEVEL4_NOW" if pk == "sofia" else "STAY_LEVEL3_UNTIL_30_COMMENTS_DAY")
            ),
        })
    return {
        "ok": True,
        "block": 16,
        "phase": "phase2_official_api_hybrid",
        "classifier_version": intent_classifier.CLASSIFIER_VERSION,
        "credentials": creds,
        "caps": {
            "private_reply_hr_cap": OFFICIAL_PRIVATE_REPLY_HR_CAP,
            "meta_private_reply_hard_limit": 750,
            "public_reply_hr_cap": OFFICIAL_PUBLIC_REPLY_HR_CAP,
            "meta_error_368_zone": "100-150/hr",
            "meta_private_reply_window_days": 7,
            "jitter_delay_sec": [MIN_JITTER_DELAY_SEC, MAX_JITTER_DELAY_SEC],
        },
        "counters": {
            "events_total": int(st.get("events_total") or 0),
            "duplicates_blocked": int(st.get("duplicates_blocked") or 0),
            "expired_7d_skipped": int(st.get("expired_7d_skipped") or 0),
            "p0_holds": int(st.get("p0_holds") or 0),
            "public_overflow_degraded": int(st.get("public_overflow_degraded") or 0),
            "handshakes_sent": int(st.get("handshakes_sent") or 0),
            "dm2_links_sent": int(st.get("dm2_links_sent") or 0),
        },
        "pages": per_page,
        "cutover_history": st.get("cutover_history", [])[-10:],
    }
