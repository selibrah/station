#!/usr/bin/env python3
"""
conversation_qa.py — Deterministic Conversational Invariant Gate (Wave A + Wave B)

Pure, zero-dependency, 0-token safety & quality module shared across:
  - block3_closer.py (direct DMs + recovery nudges, both draft time & send time)
  - block4_comments.py (public comment replies + C2DM private replies)
  - buyer_memory.py (DOM chrome noise filtering before ingestion)
  - evals/replay_eval.py & qa_closed_loop.py (14-case conversation Golden Evals)

Enforces formal invariants surfaced by the 10-Agent Deep Closer Audit:
  1. DOM chrome / timestamp / attachment noise stripping + chronological turn coalescing.
  2. US-Relative Proxy Detection & Playbook (breaks the Claudia LatAm refusal loop).
  3. Exact + fuzzy (SequenceMatcher >= 0.78 / 3-gram Jaccard >= 0.72) anti-parrot guard.
  4. Link-card saturation cap (max 1 unasked link card, hard cap 2 per thread).
  5. Known-city no-reask guard & broken-truncation guard (`aquí: ¿De qué ciudad...`).
  6. Medical / weight-loss typo shield (`diabetis`, `diavetes`, `bajar de peso`, `reseta`, ...).
  7. Markup / XML / `<think>` / template-placeholder / gendered-vocative shield.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

# ---------------------------------------------------------------------------
# 1. Text Folding & Spanish Typo Normalization
# ---------------------------------------------------------------------------

def fold_es(text: str) -> str:
    """Accent-folded, whitespace-normalized lowercase Spanish text."""
    raw = str(text or "").replace("\u200b", "").replace("\ufeff", "")
    nfkd = unicodedata.normalize("NFKD", raw)
    stripped = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def fuzzy_es_fold(text: str) -> str:
    """Phonetic Spanish normalizer folding common mobile typos (b/v, s/c/z, ll/y, silent h)."""
    s = fold_es(text)
    if not s:
        return ""
    s = re.sub(r"\bh([aeiou])", r"\1", s)
    s = s.replace("v", "b")
    s = re.sub(r"c(?=[ei])", "s", s)
    s = s.replace("z", "s")
    s = s.replace("ll", "y")
    s = re.sub(r"(.)\1{2,}", r"\1\1", s)
    return s


# ---------------------------------------------------------------------------
# 2. Meta Business Suite DOM Chrome Noise Filter & Timeline Coalescing
# ---------------------------------------------------------------------------

DOM_NOISE_EXACT_LOWER: frozenset[str] = frozenset({
    "attach a file",
    "insert saved reply",
    "post a sticker",
    "create order",
    "send a like",
    "meta ai business assistant",
    "mark as lead",
    "clear status",
    "select option",
    "enable/disable brave shields",
    "manage brave rewards",
    "customize and control google chrome",
    "open the home page",
    "bookmark this page",
    "search",
    "buscar",
    "learn more",
    "not now",
    "connect",
    "move to done",
    "mark as follow up",
    "create messaging ad",
    "automations",
    "messaging insights",
    "available",
    "instagram",
    "whatsapp",
    "facebook",
    "facebook comments",
    "instagram comments",
    "manage",
    "filters",
    "open",
    "assign this conversation",
    "open drop-down",
    "manage lead capture",
    "add note",
    "add label",
    "all messages",
    "messenger",
    "main",
    "done",
    "spam",
    "unread",
    "follow up",
    "view profile",
    "ver perfil",
    "hide",
    "edit",
    "save",
    "cancel",
    "close",
    "cerrar",
    "more",
    "delete",
    "leads",
    "message settings",
    "to-dos",
    "ad replies",
    "notifications",
    "settings",
    "inbox",
    "planner",
    "insights",
    "content",
    "business feed",
    "home",
    "help",
    "saved replies",
    "instant reply",
    "away message",
    "frequently asked questions",
    "activity",
    "labels",
    "outcomes",
    "lead stage",
    "order status",
    "about",
    "facebook profile",
    "manage labels",
    "suggested labels",
    "notes",
    "new customer",
    "keep track of important customer interactions.",
    "view comment",
    "view comment.",
    "ver comentario",
    "ver comentario.",
    "open attachment",
    "meta symbol",
    "today",
    "yesterday",
    "hoy",
    "ayer",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "lunes",
    "martes",
    "miercoles",
    "jueves",
    "viernes",
    "sabado",
    "domingo",
    "like",
    "reply",
    "send message",
    "view original",
    "see translation",
    "ver traduccion",
})

_DOM_NOISE_PREFIXES: tuple[str, ...] = (
    "open attachment",
    "open the home page",
    "move to done",
    "suggested reply",
    "remove from follow up",
    "mark as ",
    "all messages",
    "meta symbol",
    "liked your page",
    "followed your page",
    "you are responding to a user comment",
    "you're replying to",
    "respondiendo a un comentario",
    "view comment",
    "ver comentario",
    "view information about",
    "seen by ",
    "visto por ",
    "you sent ",
    "enviaste ",
    "today's date",
)

_TIME_ONLY_RE = re.compile(
    r"^(?:\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?|"
    r"(?:mon|tue|wed|thu|fri|sat|sun|lun|mar|mie|jue|vie|sab|dom)[a-z]*\s+\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|ene|abr|ago|dic)[a-z]*\s+\d{1,2}(?:,?\s*\d{4})?(?:,?\s*\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?)?|"
    r"see\s+\d+\s+tabs?|"
    r"active\s+\d+\s*[mhd]\s*ago)$",
    re.I,
)

_LINK_ATTACHMENT_CARD_RE = re.compile(
    r"open\s+attachment.*?(?:rootation|berberine|amazon|linktw\.in|linktwin\.co|amzn\.to)",
    re.I,
)


def is_link_attachment_card(text: str) -> bool:
    """Return True when a Meta DOM label represents a collapsed outbound Amazon/Rootation link preview card."""
    s = str(text or "").replace("\u200b", "").strip()
    return bool(s and _LINK_ATTACHMENT_CARD_RE.search(s))


def is_dom_noise_bubble(text: str) -> bool:
    """Return True when a string is Meta Business Suite UI chrome, timestamp, or system notice (never buyer text)."""
    raw = str(text or "").replace("\u200b", "").replace("\ufeff", "").strip()
    if not raw:
        return True
    norm = fold_es(raw)
    if not norm:
        return True
    if norm in DOM_NOISE_EXACT_LOWER:
        return True
    for pref in _DOM_NOISE_PREFIXES:
        if norm.startswith(pref):
            return True
    if _TIME_ONLY_RE.match(norm):
        return True
    return False


def coalesce_bubble_timeline(timeline: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Strip DOM chrome from a y-sorted bubble_timeline and coalesce consecutive same-sender bursts."""
    turns: list[dict[str, Any]] = []
    has_link_card = False

    for b in (timeline or []):
        if not isinstance(b, dict):
            continue
        sender = str(b.get("sender") or "").strip().lower()
        if sender not in ("buyer", "page"):
            continue
        txt = str(b.get("text") or "").replace("\u200b", "").strip()
        if not txt:
            continue
        if is_link_attachment_card(txt):
            has_link_card = True
            continue
        if is_dom_noise_bubble(txt):
            continue
        if turns and turns[-1]["sender"] == sender:
            if txt not in turns[-1]["messages"]:
                turns[-1]["messages"].append(txt)
                turns[-1]["text"] = " ".join(turns[-1]["messages"])
        else:
            turns.append({"sender": sender, "messages": [txt], "text": txt})

    last_sender = turns[-1]["sender"] if turns else ""
    trailing_buyer = list(turns[-1]["messages"]) if last_sender == "buyer" else []
    buyer_msgs = [m for t in turns if t["sender"] == "buyer" for m in t["messages"]]
    page_msgs = [m for t in turns if t["sender"] == "page" for m in t["messages"]]

    transcript_lines: list[str] = []
    for t in turns[-8:]:
        role = "PAGE" if t["sender"] == "page" else "BUYER"
        transcript_lines.append(f"{role}: {t['text'][:240]}")

    return {
        "turns": turns,
        "last_sender": last_sender,
        "trailing_buyer_burst": trailing_buyer,
        "buyer_messages": buyer_msgs,
        "page_messages": page_msgs,
        "has_link_card": has_link_card,
        "interleaved_transcript": "\n".join(transcript_lines),
    }


# ---------------------------------------------------------------------------
# 3. US-Relative Proxy Detector & Playbook (Fixes Claudia Beltran Loop)
# ---------------------------------------------------------------------------

_PROXY_RELATIVE_RE = re.compile(
    r"\b("
    r"herman[oa]s?|hij[oa]s?|mam[aá]|pap[aá]|madre|padre|prim[oa]s?|t[ií][oa]s?|"
    r"sobrin[oa]s?|cu[ñn]ad[oa]s?|espos[oa]|marido|pareja|familia(?:r|res)?|"
    r"pariente|conocid[oa]|amig[oa]|ella|el\s+(?:vive|esta|me\s+las)"
    r")\b",
    re.I,
)
_PROXY_US_DEST_RE = re.compile(
    r"\b("
    r"all[aá]|ay[aá]|estados\s+unidos|ee\.?\s*uu\.?|usa|u\.s\.a?\.?|en\s+el\s+norte|"
    r"texas|california|florida|miami|orlando|nueva\s+york|new\s+york|chicago|"
    r"atlanta|georgia|carolina|arizona|nevada|virginia|new\s+jersey|casillero|po\s*box"
    r")\b",
    re.I,
)
_PROXY_ACTION_ASK_RE = re.compile(
    r"\b("
    r"p[aá]samelo|p[aá]same|m[aá]ndamelo|m[aá]ndame|env[ií]amelo|env[ií]ame|"
    r"comp[aá]rteme|link|enlace|"
    r"c[oó]mo\s+(?:h?a[cs]e|le\s+h?a[cs]e|las\s+pide|las\s+compra|las\s+consigue|"
    r"conseguirlas|consegirlas|pedirlas|comprarlas)|"
    r"dime\s+c[oó]mo|s[ií]\s*,?\s*por\s*fa(?:vor)?|por\s*fa(?:vor)?\s+p[aá]same|"
    r"para\s+que\s+(?:ella|el|me\s+las)|me\s+las\s+(?:pida|compre|mande|traiga|envie)"
    r")\b",
    re.I,
)
_PRIOR_OFFERED_FAMILY_RE = re.compile(
    r"\b(si\s+tienes\s+familia|alguien\s+all[aá]|familiar\s+en\s+ee\.?\s*uu\.?|familia\s+all[aá])\b",
    re.I,
)


def detect_us_relative_proxy(
    inbound_text: str,
    prior_page_messages: list[str] | None = None,
) -> dict[str, Any]:
    """Detect when a non-US/LatAm buyer asks for the US link for a relative/friend in the US."""
    norm = fold_es(inbound_text)
    if not norm:
        return {"is_us_proxy": False, "relative_hint": "", "reason": ""}

    rel_m = _PROXY_RELATIVE_RE.search(norm)
    dest_m = _PROXY_US_DEST_RE.search(norm)
    act_m = _PROXY_ACTION_ASK_RE.search(norm)
    prior_joined = fold_es(" ".join(prior_page_messages or []))
    page_offered_bridge = bool(_PRIOR_OFFERED_FAMILY_RE.search(prior_joined))

    rel_hint = ""
    if rel_m:
        raw_rel = rel_m.group(1).lower()
        if raw_rel.startswith("herman"):
            rel_hint = "tu hermana" if raw_rel.endswith("a") else "tu hermano"
        elif raw_rel.startswith("hij"):
            rel_hint = "tu hija" if raw_rel.endswith("a") else "tu hijo"
        elif raw_rel in ("mama", "madre"):
            rel_hint = "tu mamá"
        elif raw_rel in ("papa", "padre"):
            rel_hint = "tu papá"
        elif raw_rel.startswith("prim"):
            rel_hint = "tu prima" if raw_rel.endswith("a") else "tu primo"
        elif raw_rel.startswith("ti"):
            rel_hint = "tu tía" if raw_rel.endswith("a") else "tu tío"
        elif raw_rel.startswith("espos") or raw_rel == "marido":
            rel_hint = "tu pareja"
        else:
            rel_hint = "tu familiar"

    if rel_m and (dest_m or act_m):
        return {
            "is_us_proxy": True,
            "relative_hint": rel_hint or "tu familiar",
            "reason": "relative+dest_or_link_ask",
        }
    if page_offered_bridge and act_m:
        return {
            "is_us_proxy": True,
            "relative_hint": rel_hint or "tu familiar",
            "reason": "accepted_family_bridge_offer",
        }
    if dest_m and act_m and re.search(r"\b(vive|viven|esta|estan|tengo|tienen|casillero)\b", norm):
        return {
            "is_us_proxy": True,
            "relative_hint": rel_hint or "tu familiar",
            "reason": "us_contact_or_locker_ask",
        }
    return {"is_us_proxy": False, "relative_hint": "", "reason": ""}


def build_us_proxy_reply(
    buyer_name: str,
    dm_link: str,
    page_key: str = "sofia",
    *,
    include_link: bool = True,
    relative_hint: str = "",
) -> dict[str, Any]:
    """Build a warm, gender-neutral, actionable Spanish DM for US-relative proxy purchases."""
    pk = (page_key or "sofia").strip().lower()
    if pk not in ("sofia", "carlos", "lupita"):
        pk = "sofia"
    fn = (buyer_name or "").strip().split()[0][:24] if (buyer_name or "").strip() else ""
    hi = f"¡Hola {fn}!" if fn else "¡Hola!"
    rel = (relative_hint or "tu familiar").strip()
    link = (dm_link or "").strip()

    if include_link and link:
        variants = {
            "sofia": (
                f"{hi} Qué alegría que {rel} esté en EE. UU. Solo reenvíale este enlace oficial de Amazon EE. UU. para que pida 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar, envío rápido a su casa): {link}",
                f"{hi} Qué bueno que cuentas con {rel} allá. Reenvíale este enlace de Amazon EE. UU. para que pida 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar) directo a su dirección: {link}",
            ),
            "carlos": (
                f"{hi} Qué bueno que {rel} vive en EE. UU. Solo reenvíale este enlace oficial de Amazon EE. UU. para que pida 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar, envío rápido a su dirección): {link}",
                f"{hi} Perfecto, es muy fácil: reenvíale a {rel} este enlace de Amazon EE. UU. para pedir 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar) directo a su casa en EE. UU.: {link}",
            ),
            "lupita": (
                f"{hi} Qué bendición tener a {rel} en EE. UU. Solo compártele este enlace oficial de Amazon EE. UU. para que pida 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar, envío rápido): {link}",
                f"{hi} Con mucho gusto: reenvíale a {rel} este enlace de Amazon EE. UU. para que pida 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar) directo a su dirección allá: {link}",
            ),
        }
    else:
        variants = {
            "sofia": (
                f"{hi} Solo reenvíale a {rel} el enlace de Amazon EE. UU. de arriba para que pida 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar) directo a su dirección en EE. UU.",
            ),
            "carlos": (
                f"{hi} Es muy fácil: reenvíale a {rel} el enlace de Amazon EE. UU. que te dejé arriba para pedir 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar) directo a su casa allá.",
            ),
            "lupita": (
                f"{hi} Solo compártele a {rel} el enlace de Amazon EE. UU. de arriba para que pida 'Rootation Berberine Gummies' (~$32-$40, 60 gomitas sin azúcar) directo a su dirección allá.",
            ),
        }

    pool = variants[pk]
    idx = sum(ord(ch) for ch in f"{buyer_name}:{rel}:{pk}") % len(pool)
    text = pool[idx]
    return {
        "draft_text": text,
        "allow_no_link": not bool(include_link and link),
        "is_us_proxy": True,
        "relative_hint": rel,
        "draft_source": "deterministic_us_proxy",
    }


# ---------------------------------------------------------------------------
# 4. Canonical Conversational Invariant Validator (Draft-Time + Send-Time)
# ---------------------------------------------------------------------------

URL_DETECT_RE = re.compile(
    r"(https?://\S+|\b(?:linktw\.in|linktwin\.co|amzn\.to|linktr\.ee|bit\.ly)/\S+)",
    re.I,
)

EXPANDED_FORBIDDEN_MEDICAL_RE = re.compile(
    r"\b("
    r"cura(?:r|s|n)?|sana(?:r|s|n)?|medicamento|medicina|tratamiento\s+m[eé]dico|diagn[oó]stico|"
    r"diabetes|diabetis|diavetes|diavet\w*|prediabetes|diab[eé]tic[oa]s?|"
    r"insulina|metformina|ozempic|enfermedad|"
    r"presi[oó]n\s+(?:arterial|alta)|hipertensi[oó]n|colesterol|colesteror|"
    r"glucosa|glucemia|glicemia|az[uú]car\s+en\s+la\s+sangre|h[ií]gado\s+graso|"
    r"remedio|adelgazar|bajar\s+de\s+peso|perder\s+peso|reseta|receta\s+m[eé]dica|"
    r"cure|cures|treat\s+diabetes|replaces\s+medicine"
    r")\b",
    re.I,
)

_MARKUP_OR_LEAK_RE = re.compile(
    r"(<\s*/?\s*(?:think|section|textbox|elicitations|assistant|system|user|prompt|xml|html|div|span|p|br)\b|"
    r"<\|[^|]+\|>|`{1,3}|\*\*|\[[^\]]+\]\(https?://|\{\s*(?:g_name|dm_link|buyer|link|name)\s*\}|\[LINK\]|\[URL\])",
    re.I,
)

_BANNED_VOCATIVE_RE = re.compile(
    r"(?:^|[\s,¡!¿?*\"'])(?:amig[oa]|compa|mij[oa]|coraz[oó]n|mi\s+vida)(?=[\s,!.?*\"']|$)",
    re.I,
)

_CITY_INTERROGATION_RE = re.compile(
    r"¿\s*de\s+qu[eé]\s+ciudad\s+de\s+ee\.?\s*uu\.?\s+me\s+escribes\s*\?",
    re.I,
)

_DANGLING_TRUNCATION_RE = re.compile(
    r"(?::\s*[¿?]|:\s*$|\.\.\.\s*[¿?]|aqu[ií]\s*:\s*¿)",
    re.I,
)

_PUBLIC_OBFUSCATED_DOMAIN_RE = re.compile(
    r"(https?://|www\.|linktw\s*\.\s*in|linktwin\s*\.\s*co|linktr\s*\.\s*ee|"
    r"amzn\s*\.\s*to|bit\s*\.\s*ly|tinyurl\s*\.\s*com|amazon\.[a-z]{2,}|\[\.\]|\(\.\)|"
    r"\b[a-z0-9-]+\s*\.\s*(?:com|net|org|co|in|io|ly|to|me|shop|store|bio|link|app|ee)\b)",
    re.I,
)

_PUBLIC_DM_BAIT_RE = re.compile(
    r"\b(comment\s+(?:link|info|price|yes|me)|comenta\s+(?:precio|link|info|yo|aqu[ií])|"
    r"escribe\s+(?:precio|link|info|yo)|dm\s+me|manda\s+mensaje|te\s+mando\s+el\s+enlace)\b",
    re.I,
)


def _norm_for_similarity(text: str) -> str:
    no_url = URL_DETECT_RE.sub(" ", str(text or ""))
    s = fold_es(no_url)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _word_ngrams(norm_text: str, n: int = 3) -> set[tuple[str, ...]]:
    words = norm_text.split()
    if len(words) < n:
        return set()
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def check_anti_repeat(
    candidate: str,
    prior_outbound_msgs: list[str] | None,
    *,
    seq_threshold: float = 0.78,
    jaccard_threshold: float = 0.72,
) -> tuple[bool, str]:
    """Return (is_duplicate, reason) if candidate repeats any of the last 3 outbound messages."""
    cand_norm = _norm_for_similarity(candidate)
    if not cand_norm:
        return False, ""
    cand_ngrams = _word_ngrams(cand_norm, 3)

    for prev in list(prior_outbound_msgs or [])[-3:]:
        if is_dom_noise_bubble(prev):
            continue
        prev_norm = _norm_for_similarity(prev)
        if not prev_norm or len(prev_norm) < 12:
            continue
        if cand_norm == prev_norm:
            return True, "duplicate_outbound_exact"
        ratio = difflib.SequenceMatcher(None, cand_norm, prev_norm).ratio()
        if ratio >= seq_threshold:
            return True, f"duplicate_outbound_fuzzy(sim={ratio:.2f})"
        if len(cand_norm) >= 40 and len(prev_norm) >= 40 and cand_norm[:40] == prev_norm[:40] and ratio >= 0.65:
            return True, f"duplicate_outbound_prefix(sim={ratio:.2f})"
        prev_ngrams = _word_ngrams(prev_norm, 3)
        if cand_ngrams and prev_ngrams and len(cand_norm.split()) >= 6 and len(prev_norm.split()) >= 6:
            union = cand_ngrams | prev_ngrams
            jacc = len(cand_ngrams & prev_ngrams) / float(len(union)) if union else 0.0
            if jacc >= jaccard_threshold:
                return True, f"duplicate_outbound_ngram(jaccard={jacc:.2f})"
    return False, ""


def count_prior_link_sends(
    prior_outbound_msgs: list[str] | None,
    *,
    dm_link: str = "",
    has_link_card: bool = False,
    db_link_count: int = 0,
) -> int:
    """Count outbound link sends across DOM messages, collapsed attachment cards, and SQLite sends."""
    bio_slug = (dm_link or "").strip().lower().split("://", 1)[-1].rstrip("/")
    dom_cnt = 0
    for msg in (prior_outbound_msgs or []):
        low = str(msg or "").lower()
        if not low:
            continue
        if (
            (bio_slug and bio_slug in low)
            or bool(URL_DETECT_RE.search(low))
            or is_link_attachment_card(msg)
        ):
            dom_cnt += 1
    if has_link_card and dom_cnt == 0:
        dom_cnt = 1
    return max(dom_cnt, int(db_link_count or 0))


def validate_conversational_reply(
    reply_text: str,
    *,
    channel: str = "direct_dm",
    buyer_name: str = "",
    inbound_msgs: list[str] | None = None,
    prior_outbound_msgs: list[str] | None = None,
    city_state: str = "",
    dm_link: str = "",
    non_us_loc: str = "",
    is_us_proxy: bool = False,
    allow_no_link: bool = False,
    buyer_asked_for_link: bool = False,
    link_sends_count: int = 0,
    max_chars: int = 420,
) -> tuple[bool, list[str]]:
    """Run all deterministic Wave A + Wave B conversational invariants against a candidate reply."""
    issues: list[str] = []
    clean = str(reply_text or "").strip()
    ch = str(channel or "direct_dm").strip().lower()

    # 1. Empty / length check
    body_no_url = URL_DETECT_RE.sub("", clean).strip()
    if len(body_no_url) < 12:
        issues.append("Reply body too short (< 12 chars without URL)")
    cap = 160 if ch == "public_comment" else int(max_chars or 420)
    if len(clean) > cap:
        issues.append(f"Reply too long ({len(clean)} chars > {cap})")

    # 2. Markup / XML / prompt leak / placeholder check
    m_leak = _MARKUP_OR_LEAK_RE.search(clean)
    if m_leak:
        issues.append(f"Markup/placeholder leak detected: '{m_leak.group(0)[:24]}'")

    # 3. Gendered / patronizing vocative check
    m_voc = _BANNED_VOCATIVE_RE.search(clean)
    if m_voc:
        issues.append(f"Disallowed gendered/patronizing vocative: '{m_voc.group(0).strip()}'")

    # 4. Expanded medical & weight-loss typo shield
    m_med = EXPANDED_FORBIDDEN_MEDICAL_RE.search(clean)
    if m_med:
        issues.append(f"Blocked medical/weight-loss keyword: '{m_med.group(0)}'")

    # 5. Broken truncation / dangling clause check
    if _DANGLING_TRUNCATION_RE.search(clean):
        issues.append("Broken truncation / dangling clause detected")
    if clean.count("(") != clean.count(")"):
        issues.append("Unbalanced parentheses detected")

    # 6. Anti-parrot repetition check against last 3 outbound messages
    is_dup, dup_reason = check_anti_repeat(clean, prior_outbound_msgs)
    if is_dup:
        issues.append(f"Anti-parrot blocked repeat outbound ({dup_reason})")

    # 7. Known-city no-reask check
    if str(city_state or "").strip() and _CITY_INTERROGATION_RE.search(clean):
        issues.append(f"Re-asked city despite known location ({city_state})")

    # 8. Channel-specific URL & Link-card saturation checks
    has_url = bool(URL_DETECT_RE.search(clean))
    if ch == "public_comment":
        if has_url or _PUBLIC_OBFUSCATED_DOMAIN_RE.search(clean):
            issues.append("URL/domain forbidden in public_comment")
        if _PUBLIC_DM_BAIT_RE.search(clean):
            issues.append("DM-bait CTA forbidden in public_comment")
    else:
        if allow_no_link and has_url:
            issues.append("URL present while allow_no_link=True")
        if not allow_no_link and dm_link:
            slug = dm_link.strip().lower().split("://", 1)[-1].rstrip("/")
            if slug and slug not in clean.lower():
                issues.append(f"Missing required link ({dm_link})")
        if has_url:
            if int(link_sends_count or 0) >= 2 and not buyer_asked_for_link:
                issues.append("Link-card saturation hard cap reached (>= 2 prior links)")
            elif int(link_sends_count or 0) >= 1 and not buyer_asked_for_link and not is_us_proxy:
                issues.append("Duplicate unasked link card blocked (already sent link)")

    return len(issues) == 0, issues
