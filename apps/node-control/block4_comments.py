#!/usr/bin/env python3
"""
block4_comments.py — Block 4: Native Android Brave Facebook Comments & C2DM Engine

Runs 100% standalone on the phone (0 Meta API, 0 Mac). Shares _BRAVE_LOCK with Block 3
so DM Auto-Closer and Comments/C2DM never collide on Brave.

Hard Safety Invariants:
  1. Strict 0-URL rule in all public Facebook comment replies (enforced by linter).
  2. Strict C2DM ceilings persisted in SQLite (<= 6/hr, <= 60/day, kind='c2dm').
  3. Public comment reply ceilings persisted in SQLite (<= 15/hr, <= 120/day, kind='public_comment').
  4. C2DM Header-Lock inside Meta Business Suite's "Reply in Messenger" modal before pasting/sending.
  5. Strict asset_id=1538603465993151 + PageValidity checkpoint guard.
  6. Auto-ingests Hot commenters into buyer_memory.py (Personas + Clientele DNA).
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import block2_ai
import block3_closer
import buyer_memory

PHONE_STATION_URL = os.environ.get("PHONE_STATION_LOCAL_URL", "http://127.0.0.1:19827").rstrip("/")
POCKET_AI_URL = os.environ.get("POCKET_STATION_URL", "http://127.0.0.1:19830").rstrip("/")
BRAVE_PKG = os.environ.get("ROOTATION_ANDROID_BROWSER", "com.brave.browser")
DEFAULT_ASSET_ID = os.environ.get("ROOTATION_ASSET_ID", "1538603465993151")
DEFAULT_PAGE_NAME = os.environ.get("ROOTATION_PAGE_NAME", "Sofía Bienestar")
BIO_LINK = os.environ.get("ROOTATION_BIO_LINK", "https://linktw.in/lpsneg")

COMMENT_HOT_RE = re.compile(
    r"(precio|cu[aá]nto|cuestan|comprar|consigo|necesito|quiero|d[oó]nde|amazon|amason|"
    r"berberina|verberina|gomita|frasco|dosis|una\s+y\s+t[uú]\s+dices|c[oó]mo\s+se\s+toman|"
    r"az[uú]car|azucar|yes|s[ií]|info|link|enlace|tarjeta|california|texas|florida)",
    re.I,
)
COMMENT_LOW_RE = re.compile(r"^(gracias|am[eé]n|bendiciones|bonito|hermosa|saludos|ok|👍|❤️|🙏)+[\s!?.]*$", re.I)

_COMMENTS_CACHE: dict[str, Any] = {
    "last_scan_ts": 0.0,
    "posts": [],
    "active_post_title": "",
    "comments": [],
    "active_draft": None,
}


def _http_json(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 25.0) -> tuple[bool, int, float, Any]:
    t0 = time.monotonic()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return True, resp.status, round((time.monotonic() - t0) * 1000, 1), json.loads(raw)
    except urllib.error.HTTPError as e:
        return False, e.code, round((time.monotonic() - t0) * 1000, 1), e.read().decode("utf-8", errors="replace")[:240]
    except Exception as e:
        return False, 0, round((time.monotonic() - t0) * 1000, 1), str(e)[:240]


def get_comment_rates(db_path: Path | None = None) -> dict[str, Any]:
    conn = block3_closer.init_db(db_path)
    try:
        now = time.time()
        c2dm_hr = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='c2dm' AND ts>=?", (now - 3600,)).fetchone()[0]
        c2dm_day = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='c2dm' AND ts>=?", (now - 86400,)).fetchone()[0]
        pub_hr = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='public_comment' AND ts>=?", (now - 3600,)).fetchone()[0]
        pub_day = conn.execute("SELECT COUNT(*) FROM brave_sends WHERE kind='public_comment' AND ts>=?", (now - 86400,)).fetchone()[0]
        rows = conn.execute(
            "SELECT ts, kind, buyer_name, reply_text FROM brave_sends WHERE kind IN ('c2dm', 'public_comment') ORDER BY ts DESC LIMIT 12"
        ).fetchall()
        recent_c2dm = {r[2].strip().lower() for r in rows if r[1] == "c2dm" and (now - float(r[0])) < 86400}
        recent_pub = {r[2].strip().lower() for r in rows if r[1] == "public_comment" and (now - float(r[0])) < 86400}
    finally:
        conn.close()

    return {
        "c2dm": {
            "hr_count": c2dm_hr,
            "max_hr": 6,
            "day_count": c2dm_day,
            "max_day": 60,
            "allowed": c2dm_hr < 6 and c2dm_day < 60,
        },
        "public_comment": {
            "hr_count": pub_hr,
            "max_hr": 15,
            "day_count": pub_day,
            "max_day": 120,
            "allowed": pub_hr < 15 and pub_day < 120,
        },
        "recent_actions": [
            {
                "ts": float(r[0]),
                "time": time.strftime("%m-%d %H:%M", time.localtime(float(r[0]))),
                "kind": r[1],
                "author": r[2],
                "text": r[3],
            }
            for r in rows
        ],
        "recent_c2dm_24h": recent_c2dm,
        "recent_pub_24h": recent_pub,
    }


def score_comment(author: str, text: str, *, already_c2dm: bool = False, already_replied: bool = False) -> dict[str, Any]:
    t = (text or "").strip()
    if author.strip().lower() == DEFAULT_PAGE_NAME.lower():
        return {"score": 0, "tier": "page", "c2dm_eligible": False, "needs_reply": False, "reason": "Sofía's own comment"}
    if already_c2dm and already_replied:
        return {"score": 10, "tier": "handled", "c2dm_eligible": False, "needs_reply": False, "reason": "Public + C2DM already sent"}
    if COMMENT_LOW_RE.match(t):
        return {"score": 45, "tier": "warm", "c2dm_eligible": False, "needs_reply": not already_replied, "reason": "Friendly reaction (public reply only, skip C2DM)"}

    hits = COMMENT_HOT_RE.findall(t)
    if hits:
        score = min(98, 82 + len(hits) * 6)
        return {
            "score": score,
            "tier": "hot",
            "c2dm_eligible": not already_c2dm,
            "needs_reply": not already_replied,
            "reason": f"Buying/product intent ({hits[0]})",
        }
    if len(t) >= 6:
        return {
            "score": 68,
            "tier": "warm",
            "c2dm_eligible": False,
            "needs_reply": not already_replied,
            "reason": "Comment inquiry (public reply recommended)",
        }
    return {"score": 40, "tier": "low", "c2dm_eligible": False, "needs_reply": False, "reason": "Short / low signal"}


def lint_public_comment_reply(text: str) -> tuple[bool, list[str]]:
    """Enforce strict 0-URL & short public comment compliance (Meta anti-spam + 150% Bio rule)."""
    clean = block2_ai.sanitize_plain_text(text)
    ok, issues = block2_ai.lint_sofia_text(clean, require_amazon=False, forbid_urls=True)
    if re.search(
        r"(https?://|www\.|linktw\.in|amzn\.to|bit\.ly|tinyurl\.com|amazon\.[a-z]{2,}|\b[a-z0-9-]+\.(com|net|org|co|in|io|ly|to|me|shop|store)(?:/|\b))",
        clean,
        re.I,
    ):
        issues.append("Domain/link pattern blocked in public comments (0 links rule)")
    if len(clean) > 160:
        issues.append(f"Public comment too long ({len(clean)} chars > 160)")
    return len(issues) == 0, issues


def parse_comment_posts(snap: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse left-column Reel/Post list from business.facebook.com/latest/inbox/facebook."""
    els = snap.get("elements") or []
    posts: list[dict[str, Any]] = []
    i = 0
    while i < len(els):
        el = els[i]
        if el.get("role") == "image" and el.get("label") == "Facebook":
            title, snippet, day, ref = "", "", "", ""
            for j in range(i + 1, min(i + 6, len(els))):
                sub = els[j]
                if sub.get("role") == "text":
                    lbl = (sub.get("label") or "").strip()
                    if not title:
                        title = lbl
                        ref = f"@{sub.get('ref')}"
                    elif not snippet:
                        snippet = lbl
                    elif not day:
                        day = lbl
            if title and ref:
                posts.append({
                    "ref": ref,
                    "title": title[:110],
                    "snippet": snippet[:120],
                    "day": day,
                    "has_new": not snippet.startswith(DEFAULT_PAGE_NAME),
                })
        i += 1
    return posts


def parse_post_comments(
    snap: dict[str, Any],
    recent_c2dm_24h: set[str] | None = None,
    recent_pub_24h: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Parse individual buyer comments + exact Reply & Send message refs in the right comment pane."""
    els = snap.get("elements") or []
    c2dm_set = recent_c2dm_24h or set()
    pub_set = recent_pub_24h or set()

    # Locate each comment block anchored around its "Reply" + "Send message" action buttons (x >= 440)
    comments: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for i, el in enumerate(els):
        b = el.get("bounds") or [0, 0, 0, 0]
        if el.get("role") == "button" and el.get("label") == "Reply" and b[0] >= 440:
            # Find sibling Send message button right after Reply
            send_msg_ref = ""
            for k in range(i + 1, min(i + 4, len(els))):
                if els[k].get("role") == "button" and els[k].get("label") == "Send message":
                    send_msg_ref = f"@{els[k]['ref']}"
                    break

            # Walk backward 1..7 elements to find author button, age button, and comment text
            author, age, text = "", "", ""
            for k in range(i - 1, max(-1, i - 8), -1):
                prev = els[k]
                pb = prev.get("bounds") or [0, 0, 0, 0]
                plbl = (prev.get("label") or "").strip()
                if pb[0] < 440 or not plbl:
                    continue
                if plbl in ("Like", "React", "Reply", "Send message", "Hide", "See translation"):
                    continue
                if prev.get("role") == "text" and not text:
                    text = plbl
                elif prev.get("role") == "button":
                    if re.match(r"^\d+[smhdw]$", plbl) and not age:
                        age = plbl
                    elif not author and plbl not in ("Newest\ufeff", "View more comments", "Play", "Settings", "Captions"):
                        author = plbl
                        break

            if author and text:
                dedupe = f"{author.lower()}|{text.lower()[:40]}"
                if dedupe in seen_keys:
                    continue
                seen_keys.add(dedupe)
                scored = score_comment(
                    author,
                    text,
                    already_c2dm=(author.lower() in c2dm_set),
                    already_replied=(author.lower() in pub_set),
                )
                comments.append({
                    "author": author,
                    "age": age,
                    "text": text,
                    "reply_ref": f"@{el['ref']}",
                    "c2dm_ref": send_msg_ref,
                    "has_c2dm": bool(send_msg_ref),
                    **scored,
                })

    comments.sort(key=lambda c: (0 if c["c2dm_eligible"] else (1 if c["needs_reply"] else 2), -c["score"]))
    return comments


def _snap_comments_page(navigate: bool = False) -> dict[str, Any]:
    if navigate:
        url = f"https://business.facebook.com/latest/inbox/facebook?asset_id={DEFAULT_ASSET_ID}"
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "open_app", "package": BRAVE_PKG, "url": url}, timeout=10.0)
        time.sleep(3.5)
    ok, _, _, data = _http_json("GET", f"{PHONE_STATION_URL}/snapshot", timeout=10.0)
    return data if (ok and isinstance(data, dict)) else {"ok": False, "error": str(data)}


def scan_facebook_comments(post_ref: str = "") -> dict[str, Any]:
    """Scan Facebook Reels posts & comments directly in Brave (read-only, acquires _BRAVE_LOCK)."""
    with block3_closer._BRAVE_LOCK:
        snap = _snap_comments_page(navigate=False)
        url = block3_closer.extract_url_bar(snap) if snap.get("ok") else ""
        m_open = any("Reply in Messenger" in (e.get("label") or "") for e in (snap.get("elements") or []))
        on_fb_comments = (
            snap.get("ok")
            and not m_open
            and (snap.get("package") or "").lower() == BRAVE_PKG
            and "inbox/facebook" in url
            and DEFAULT_ASSET_ID[:12] in url
        )
        if not on_fb_comments:
            snap = _snap_comments_page(navigate=True)
            for _ in range(5):
                if parse_comment_posts(snap):
                    time.sleep(1.5)
                    snap = _snap_comments_page(navigate=False)
                    break
                time.sleep(1.5)
                snap = _snap_comments_page(navigate=False)

        block3_closer.assert_brave_valid(snap)
        verified_aid = block3_closer.verify_asset_id(snap, DEFAULT_ASSET_ID)

        posts = parse_comment_posts(snap)
        rates = get_comment_rates()

        # Open target post (or first post with new comments) if comments pane isn't showing comments yet
        comments = parse_post_comments(snap, rates["recent_c2dm_24h"], rates["recent_pub_24h"])
        chosen_post_title = _COMMENTS_CACHE.get("active_post_title") or ""
        tap_ref = post_ref
        if not tap_ref and not comments and posts:
            first_new = next((p for p in posts if p["has_new"]), posts[0])
            tap_ref = first_new["ref"]
            chosen_post_title = first_new["title"]
        elif tap_ref:
            m = next((p for p in posts if p["ref"] == tap_ref), None)
            if m:
                chosen_post_title = m["title"]

        if tap_ref:
            _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": tap_ref}, timeout=8.0)
            time.sleep(2.4)
            snap = _snap_comments_page(navigate=False)
            block3_closer.assert_brave_valid(snap)
            comments = parse_post_comments(snap, rates["recent_c2dm_24h"], rates["recent_pub_24h"])
            if not posts:
                posts = parse_comment_posts(snap)

        # Ingest commenters into shared Buyer Memory & Clientele DNA (0 LLM tokens!)
        for c in comments:
            if c["tier"] != "page":
                prof = buyer_memory.ingest_buyer_touchpoint(c["author"], inbound_messages=[c["text"]])
                c["persona_badge"] = prof.get("persona_badge", "Curious")
                c["city_state"] = prof.get("city_state", "")

        _COMMENTS_CACHE["last_scan_ts"] = time.time()
        _COMMENTS_CACHE["posts"] = posts
        _COMMENTS_CACHE["active_post_title"] = chosen_post_title
        _COMMENTS_CACHE["comments"] = comments

        hot_cnt = sum(1 for c in comments if c["tier"] == "hot")
        c2dm_ready = sum(1 for c in comments if c["c2dm_eligible"] and c["has_c2dm"])
        return {
            "ok": True,
            "asset_id_verified": verified_aid,
            "posts_count": len(posts),
            "active_post_title": chosen_post_title,
            "comments_count": len(comments),
            "hot_count": hot_cnt,
            "c2dm_eligible_count": c2dm_ready,
            "posts": posts,
            "comments": comments,
        }


def draft_comment_and_c2dm(author: str, comment_text: str) -> dict[str, Any]:
    """Generate BOTH a 0-link public comment reply AND a compliant C2DM private reply at $0 (sent=False)."""
    author = author.strip()
    comment_text = comment_text.strip()
    if not author or not comment_text:
        return {"ok": False, "error": "author and comment_text are required"}

    prof = buyer_memory.ingest_buyer_touchpoint(author, inbound_messages=[comment_text])
    mem_block = buyer_memory.format_memory_and_persona_for_prompt(author)

    # 1. Public Comment Reply (STRICTLY 0 URLs, <= 125 chars!)
    pub_prompt = (
        f"You are {DEFAULT_PAGE_NAME}, a warm US Hispanic wellness creator (45+) replying publicly to a Facebook Reel comment.\n"
        f"Commenter: {author}\n"
        f"Their comment: \"{comment_text}\"\n\n"
        "STRICT RULES:\n"
        "1. Reply in warm, natural US Spanish in ONE short sentence (<= 115 chars).\n"
        "2. NEVER include ANY URL, link, or domain (ZERO links in public comments!).\n"
        "3. NEVER use medical words (medicina, cura, diabetes, insulina).\n"
        "4. Briefly answer their question (e.g. 2 gummies with dinner, sugar-free berberine + Ceylon cinnamon, on Amazon EE. UU.) and invite them to check their Messenger inbox or bio link.\n"
        "5. Output ONLY the exact plain-text comment."
    )
    p_ok, p_code, p_ms, p_data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": pub_prompt, "max_tokens": 90}, timeout=45.0)
    if not p_ok or not isinstance(p_data, dict) or not p_data.get("ok"):
        time.sleep(1.5)
        p_ok, p_code, p_ms, p_data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": pub_prompt, "max_tokens": 90}, timeout=45.0)
    if not p_ok or not isinstance(p_data, dict) or not p_data.get("ok"):
        return {"ok": False, "error": f"Pocket AI failed on public reply (HTTP {p_code}): {p_data}"}

    pub_text = block2_ai.sanitize_plain_text(str(p_data.get("text") or ""))
    pub_lint_ok, pub_issues = lint_public_comment_reply(pub_text)

    # 2. Private C2DM Reply (includes official Amazon link + persona playbook!)
    dm_prompt = (
        f"You are {DEFAULT_PAGE_NAME}, sending a warm private Messenger reply (C2DM) to someone who just commented on your Facebook Reel.\n"
        f"{mem_block}\n"
        f"Their comment on your Reel: \"{comment_text}\"\n\n"
        "STRICT RULES:\n"
        "1. Reply in warm, friendly US Spanish (2-3 short sentences, <= 320 chars), answering their exact comment naturally.\n"
        "2. NEVER use medical words (medicina, medicamento, cura, curan, sana, diabetes, insulina). Frame strictly as a daily sugar-free berberine + Ceylon cinnamon wellness supplement (2 gummies with dinner).\n"
        "3. Clarify it is sold ONLY on Amazon EE. UU. (~$32-$40 for 60 gummies / 1 month, English listing 'Rootation Berberine Gummies', no phone sales).\n"
        f"4. Include the official raw URL cleanly (no Markdown): {BIO_LINK}\n"
        "5. Output ONLY the exact plain-text Messenger message."
    )
    d_ok, d_code, d_ms, d_data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": dm_prompt, "max_tokens": 160}, timeout=45.0)
    if not d_ok or not isinstance(d_data, dict) or not d_data.get("ok"):
        time.sleep(1.5)
        d_ok, d_code, d_ms, d_data = _http_json("POST", f"{POCKET_AI_URL}/generate", {"prompt": dm_prompt, "max_tokens": 160}, timeout=45.0)
    if not d_ok or not isinstance(d_data, dict) or not d_data.get("ok"):
        return {"ok": False, "error": f"Pocket AI failed on C2DM draft (HTTP {d_code}): {d_data}"}

    dm_text = block2_ai.sanitize_plain_text(str(d_data.get("text") or ""))
    dm_lint_ok, dm_issues = block2_ai.lint_sofia_text(dm_text, require_amazon=True, forbid_urls=False)

    packet = {
        "ok": True,
        "author": author,
        "comment_text": comment_text,
        "persona_badge": prof.get("persona_badge", "Curious"),
        "public_reply": pub_text,
        "public_lint_ok": pub_lint_ok,
        "public_lint_issues": pub_issues,
        "c2dm_reply": dm_text,
        "c2dm_lint_ok": dm_lint_ok,
        "c2dm_lint_issues": dm_issues,
        "ai_latency_ms": int((p_data.get("latency_ms") or p_ms) + (d_data.get("latency_ms") or d_ms)),
        "public_sent": False,
        "c2dm_sent": False,
    }
    _COMMENTS_CACHE["active_draft"] = packet
    return packet


def _ensure_commenter_visible(author: str) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
    """Ensure Brave is on Facebook Comments with `author` visible (recovers cleanly if Block 3 Auto-Closer ran during draft)."""
    snap = _snap_comments_page(navigate=False)
    url = block3_closer.extract_url_bar(snap) if snap.get("ok") else ""
    m_open = any("Reply in Messenger" in (e.get("label") or "") for e in (snap.get("elements") or []))
    on_fb = (
        snap.get("ok")
        and not m_open
        and (snap.get("package") or "").lower() == BRAVE_PKG
        and "inbox/facebook" in url
        and DEFAULT_ASSET_ID[:12] in url
    )
    if on_fb:
        block3_closer.assert_brave_valid(snap)
        verified_aid = block3_closer.verify_asset_id(snap, DEFAULT_ASSET_ID)
        comments = parse_post_comments(snap)
        target = next((c for c in comments if c["author"].lower() == author.strip().lower()), None)
        if target:
            return snap, verified_aid, target

    # Re-open Facebook Comments cleanly and select the Reel containing `author`
    snap = _snap_comments_page(navigate=True)
    for _ in range(5):
        if parse_comment_posts(snap):
            time.sleep(1.5)
            snap = _snap_comments_page(navigate=False)
            break
        time.sleep(1.5)
        snap = _snap_comments_page(navigate=False)

    block3_closer.assert_brave_valid(snap)
    verified_aid = block3_closer.verify_asset_id(snap, DEFAULT_ASSET_ID)
    comments = parse_post_comments(snap)
    target = next((c for c in comments if c["author"].lower() == author.strip().lower()), None)
    if target:
        return snap, verified_aid, target

    posts = parse_comment_posts(snap)
    active_title = (_COMMENTS_CACHE.get("active_post_title") or "").strip().lower()
    first_tok = author.strip().lower().split()[0] if author.strip() else ""
    cand_post = (
        next((p for p in posts if first_tok and first_tok in (p.get("snippet") or "").lower()), None)
        or next((p for p in posts if active_title and active_title[:30] in (p.get("title") or "").lower()), None)
        or (posts[0] if posts else None)
    )
    if cand_post:
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": cand_post["ref"]}, timeout=8.0)
        time.sleep(2.4)
        snap = _snap_comments_page(navigate=False)
        block3_closer.assert_brave_valid(snap)
        comments = parse_post_comments(snap)
        target = next((c for c in comments if c["author"].lower() == author.strip().lower()), None)
    return snap, verified_aid, target


def find_inline_reply_input(snap: dict[str, Any], author: str, reply_bounds: list[int] | None = None) -> str | None:
    """Locate the inline reply box opened by Meta Business Suite after tapping Reply (label switches to author's @mention)."""
    els = snap.get("elements") or []
    a_low = author.strip().lower()
    a_first = a_low.split()[0] if a_low else ""
    ry = (reply_bounds or [0, 0, 0, 0])[1]

    # 1. Exact match: indented input (x >= 520) whose label contains author name or 'Reply as'
    for e in els:
        if e.get("role") != "input" or e.get("resource_id") == "url_bar":
            continue
        b = e.get("bounds") or [0, 0, 0, 0]
        lbl = (e.get("label") or "").strip().lower()
        if b[0] >= 520 and (a_low in lbl or (a_first and a_first in lbl) or "reply as" in lbl):
            return f"@{e['ref']}"

    # 2. Geometric fallback: indented input directly below the tapped Reply button
    if ry > 0:
        for e in els:
            if e.get("role") != "input" or e.get("resource_id") == "url_bar":
                continue
            b = e.get("bounds") or [0, 0, 0, 0]
            if b[0] >= 520 and 0 <= (b[1] - ry) <= 180:
                return f"@{e['ref']}"
    return None


def send_public_comment_reply(author: str, reply_text: str) -> dict[str, Any]:
    """Post a zero-URL verified public reply to the target commenter inside Brave."""
    clean = block2_ai.sanitize_plain_text(reply_text)
    lint_ok, issues = lint_public_comment_reply(clean)
    if not lint_ok:
        return {"ok": False, "sent": False, "error": "0-Link Public Comment Linter blocked: " + "; ".join(issues)}

    rates = get_comment_rates()
    if not rates["public_comment"]["allowed"]:
        return {"ok": False, "sent": False, "error": "Public comment hourly/daily cap reached"}

    with block3_closer._BRAVE_LOCK:
        snap, verified_aid, target = _ensure_commenter_visible(author)
        if not target:
            return {"ok": False, "sent": False, "error": f"Commenter '{author}' not visible on active Reel — re-scan post first"}

        reply_el = next((e for e in (snap.get("elements") or []) if f"@{e.get('ref')}" == target["reply_ref"]), None)
        reply_bounds = (reply_el or {}).get("bounds")

        # Tap commenter's Reply button to open/focus their inline reply box
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": target["reply_ref"]}, timeout=8.0)
        time.sleep(1.2)
        snap2 = _snap_comments_page(navigate=False)
        reply_input = find_inline_reply_input(snap2, author, reply_bounds)
        if not reply_input:
            return {"ok": False, "sent": False, "error": f"Could not locate inline reply input for '{author}'"}

        t0 = time.monotonic()
        ok, code, _, data = _http_json(
            "POST",
            f"{PHONE_STATION_URL}/act",
            {"action": "type", "target": reply_input, "value": clean, "submit": True, "include_snapshot": False},
            timeout=12.0,
        )
        posted = False
        probe = clean[:18].lower()
        for attempt in range(3):
            time.sleep(1.5)
            post_snap = _snap_comments_page(navigate=False)
            els_after = post_snap.get("elements") or []
            if any(probe in (e.get("label") or "").lower() for e in els_after if e.get("role") != "input"):
                posted = True
                break
            # If text is still sitting in the reply box on attempt 0, tap an explicit Comment/Send button near the input
            if attempt == 0:
                submit_btn = next(
                    (
                        f"@{e['ref']}"
                        for e in els_after
                        if e.get("role") == "button"
                        and (e.get("bounds") or [0])[0] >= 520
                        and (e.get("label") or "").strip().lower() in ("comment", "send", "post")
                        and (not reply_bounds or 0 <= ((e.get("bounds") or [0, 0])[1] - reply_bounds[1]) <= 200)
                    ),
                    None,
                )
                if submit_btn:
                    _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": submit_btn, "include_snapshot": False}, timeout=8.0)

        sent_ok = bool(ok and isinstance(data, dict) and data.get("ok") and posted)
        ms = round((time.monotonic() - t0) * 1000, 1)

        if sent_ok:
            conn = block3_closer.init_db()
            try:
                conn.execute(
                    "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                    (time.time(), "public_comment", verified_aid, author.strip(), clean),
                )
                conn.commit()
            finally:
                conn.close()
            if _COMMENTS_CACHE.get("active_draft") and _COMMENTS_CACHE["active_draft"].get("author", "").lower() == author.strip().lower():
                _COMMENTS_CACHE["active_draft"]["public_sent"] = True

        return {"ok": sent_ok, "sent": sent_ok, "author": author, "latency_ms": ms, "error": "" if sent_ok else "Could not confirm public comment posted"}


def send_c2dm_private_reply(author: str, dm_text: str) -> dict[str, Any]:
    """Send a Header-Locked C2DM private reply via Meta Business Suite's 'Reply in Messenger' modal (<=6/hr)."""
    clean = block2_ai.sanitize_plain_text(dm_text)
    lint_ok, issues = block2_ai.lint_sofia_text(clean, require_amazon=True, forbid_urls=False)
    if not lint_ok:
        return {"ok": False, "sent": False, "error": "C2DM Compliance Linter blocked: " + "; ".join(issues)}

    rates = get_comment_rates()
    if not rates["c2dm"]["allowed"]:
        return {"ok": False, "sent": False, "error": f"C2DM cap reached ({rates['c2dm']['hr_count']}/6 hr, {rates['c2dm']['day_count']}/60 day)"}

    with block3_closer._BRAVE_LOCK:
        snap, verified_aid, target = _ensure_commenter_visible(author)
        if not target or not target.get("c2dm_ref"):
            return {"ok": False, "sent": False, "error": f"No 'Send message' button found for '{author}' on current post"}

        t0 = time.monotonic()
        _http_json("POST", f"{PHONE_STATION_URL}/act", {"action": "tap", "target": target["c2dm_ref"]}, timeout=8.0)
        time.sleep(1.5)
        modal_snap = _snap_comments_page(navigate=False)
        block3_closer.assert_brave_valid(modal_snap)
        m_els = modal_snap.get("elements") or []

        # C2DM HEADER-LOCK: Verify modal explicitly says "Reply in Messenger" AND displays target author's exact name!
        has_modal = any("Reply in Messenger" in (e.get("label") or "") for e in m_els)
        name_match = any(author.strip().lower() in (e.get("label") or "").lower() for e in m_els if e.get("role") == "text")
        if not has_modal or not name_match:
            return {"ok": False, "sent": False, "error": f"C2DM HEADER-LOCK ABORT: Modal did not confirm recipient '{author}'"}

        input_ref = next((f"@{e['ref']}" for e in m_els if e.get("role") == "input" and e.get("resource_id") != "url_bar"), None)
        send_ref = next((f"@{e['ref']}" for e in m_els if e.get("role") == "button" and (e.get("label") or "").strip().lower() == "send message"), None)
        if not input_ref or not send_ref:
            return {"ok": False, "sent": False, "error": "C2DM modal input or 'Send Message' button not found"}

        # Paste via v0.5.6-brave-paste, then tap 'Send Message'
        p_ok, _, _, p_data = _http_json(
            "POST",
            f"{PHONE_STATION_URL}/act",
            {"action": "type", "target": input_ref, "value": clean, "submit": False, "include_snapshot": False},
            timeout=12.0,
        )
        if not (p_ok and isinstance(p_data, dict) and p_data.get("ok")):
            return {"ok": False, "sent": False, "error": "Failed pasting C2DM into modal"}

        time.sleep(0.6)
        s_ok, _, _, s_data = _http_json(
            "POST",
            f"{PHONE_STATION_URL}/act",
            {"action": "tap", "target": send_ref, "include_snapshot": False},
            timeout=10.0,
        )
        modal_closed = False
        for _ in range(3):
            time.sleep(1.5)
            after_snap = _snap_comments_page(navigate=False)
            els_after = after_snap.get("elements") or []
            if not any("Reply in Messenger" in (e.get("label") or "") for e in els_after):
                modal_closed = True
                break
        sent_ok = bool(s_ok and isinstance(s_data, dict) and s_data.get("ok") and modal_closed)
        ms = round((time.monotonic() - t0) * 1000, 1)

        if sent_ok:
            conn = block3_closer.init_db()
            try:
                conn.execute(
                    "INSERT INTO brave_sends(ts, kind, asset_id, buyer_name, reply_text, verified) VALUES(?,?,?,?,?,1)",
                    (time.time(), "c2dm", verified_aid, author.strip(), clean),
                )
                conn.commit()
            finally:
                conn.close()
            buyer_memory.ingest_buyer_touchpoint(author.strip(), outbound_messages=[clean])
            if _COMMENTS_CACHE.get("active_draft") and _COMMENTS_CACHE["active_draft"].get("author", "").lower() == author.strip().lower():
                _COMMENTS_CACHE["active_draft"]["c2dm_sent"] = True

        return {"ok": sent_ok, "sent": sent_ok, "author": author, "latency_ms": ms, "error": "" if sent_ok else "Could not confirm C2DM modal closed / sent"}


def build_block4_humanized(rates: dict[str, Any], posts: list[dict[str, Any]], comments: list[dict[str, Any]], last_scan_ts: float) -> dict[str, Any]:
    hot = [c for c in comments if c.get("tier") == "hot"]
    c2dm_ready = [c for c in comments if c.get("c2dm_eligible") and c.get("has_c2dm")]
    c2 = rates["c2dm"]
    pb = rates["public_comment"]

    if not last_scan_ts:
        c_comm = {"chip": "Not scanned", "level": "warn", "headline": "Tap Scan Facebook Comments to load fresh Reel commenters.", "detail": "Reads your Reels comments in Brave with 0 Meta API risk."}
    elif hot:
        names = ", ".join(h["author"].split()[0] for h in hot[:3])
        c_comm = {"chip": f"{len(hot)} hot", "level": "warn", "headline": f"{len(hot)} hot commenters asking about product/price ({len(c2dm_ready)} ready for C2DM).", "detail": f"Active commenters: {names}."}
    else:
        c_comm = {"chip": "Checked", "level": "ok", "headline": f"Scanned {len(posts)} Reel posts ({len(comments)} comments shown).", "detail": "Tap any post in Full Control to inspect older comments."}

    c_c2dm = {
        "chip": "Safe cap" if c2["allowed"] else "Cap hit",
        "level": "ok" if c2["allowed"] else "warn",
        "headline": f"Sent {c2['hr_count']} / {c2['max_hr']} C2DMs this hour ({c2['day_count']} / {c2['max_day']} today).",
        "detail": "Strict 6/hr ceiling keeps cold Comment-to-DM outreach 100% safe from Meta spam filters.",
    }
    c_pub = {
        "chip": "0-Link Guard ON",
        "level": "ok" if pb["allowed"] else "warn",
        "headline": f"Posted {pb['hr_count']} / {pb['max_hr']} public replies this hour ({pb['day_count']} / {pb['max_day']} today).",
        "detail": "Hard linter blocks ALL URLs in public comments so Reels reach stays maxed and commission stays 150%.",
    }
    c_sync = {
        "chip": "Shared Lock",
        "level": "ok",
        "headline": "Coordinates cleanly with Block 3's 24/7 DM Auto-Closer.",
        "detail": "Uses a shared Brave lock and feeds hot commenters directly into your Buyer Memory & Video Fuel.",
    }

    if not c2["allowed"]:
        level, badge = "warn", "C2DM hourly cap reached"
        verdict = "C2DM limit reached (6/hr) — public comments still available."
        explain = "Holding private Comment-to-DM replies until the next hour to protect Sofía's account health."
    elif hot:
        level, badge = "warn", f"{len(hot)} hot commenters ready"
        verdict = f"{len(hot)} people commented with buying questions on your Reels."
        explain = "Draft a 0-link public reply + a private Amazon-link C2DM in one tap at $0 cost."
    else:
        level, badge = "ok", "Comments engine ready"
        verdict = "Facebook Comments & C2DM guard is ready on your S20 FE."
        explain = "Tap Scan Facebook Comments to pull the latest Reel comments directly from Brave."

    return {
        "level": level,
        "badge": badge,
        "verdict": verdict,
        "explain": explain,
        "cards": {"comments": c_comm, "c2dm": c_c2dm, "public": c_pub, "sync": c_sync},
        "footer": f"C2DM {c2['hr_count']}/6 hr · Public {pb['hr_count']}/15 hr · 0-Link Guard Active",
    }


def collect_block4_status() -> dict[str, Any]:
    rates = get_comment_rates()
    posts = list(_COMMENTS_CACHE.get("posts") or [])
    comments = list(_COMMENTS_CACHE.get("comments") or [])
    last_scan_ts = float(_COMMENTS_CACHE.get("last_scan_ts") or 0.0)
    humanized = build_block4_humanized(rates, posts, comments, last_scan_ts)
    return {
        "ok": True,
        "block": 4,
        "timestamp": time.time(),
        "rates": {k: v for k, v in rates.items() if not k.endswith("_24h")},
        "last_scan_ts": last_scan_ts,
        "active_post_title": _COMMENTS_CACHE.get("active_post_title") or "",
        "posts": posts,
        "comments": comments,
        "active_draft": _COMMENTS_CACHE.get("active_draft"),
        "humanized": humanized,
    }
