#!/usr/bin/env python3
"""gate_stamos_meta_trust_safety.py — Tier-0 Alex Stamos Meta Platform Integrity & Anti-Spam Gate (20%).

Audits real code in apps/node-control/block4_comments.py, conversation_qa.py, block16_official_api.py,
and pages_registry.py:
  1. public_comment <= 15/hr <= 120/day and c2dm <= 6/hr <= 60/day
  2. Strict 0 URLs in public replies
  3. Banned Comenta PRECIO / Comment LINK engagement-bait
  4. Custom reply entropy / anti-duplication
  5. Page Risk Tiers: Tier-1 Protected Cash Cows vs Tier-2 Controlled Experiment Sandboxes
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.hq4 import (
    GATE_WEIGHTS,
    REPO_ROOT,
    TIER1_PROTECTED_CASH_COWS,
    TIER2_SANDBOX_SLOTS,
    build_gate_result,
    clamp_score,
    read_json,
    read_text,
)

MAX_PUBLIC_HR = 15
MAX_PUBLIC_DAY = 120
MAX_C2DM_HR = 6
MAX_C2DM_DAY = 60

URL_IN_REPLY_RE = re.compile(
    r"(https?://|www\.|linktw\s*\.\s*in|linktwin\s*\.\s*co|linktr\s*\.\s*ee|"
    r"amzn\s*\.\s*to|bit\s*\.\s*ly|tinyurl\s*\.\s*com|amazon\.[a-z]{2,}|\[\.\]|\(\.\)|"
    r"\b[a-z0-9-]+\s*\.\s*(?:com|net|org|co|in|io|ly|to|me|shop|store|bio|link|app|ee)\b)",
    re.I,
)

ENGAGEMENT_BAIT_RE = re.compile(
    r"\b(comenta\s+(?:precio|link|info|yo|aqu[ií])|comment\s+(?:link|info|price|yes|me)|"
    r"escribe\s+(?:precio|link|info|yo)|dm\s+me|manda\s+mensaje|te\s+mando\s+el\s+enlace|"
    r"comment\s+below\s+for)\b",
    re.I,
)


def shannon_token_entropy(texts: list[str]) -> float:
    tokens: list[str] = []
    for t in texts:
        tokens.extend(re.findall(r"[a-z0-9áéíóúñü]+", (t or "").lower()))
    if not tokens:
        return 0.0
    total = len(tokens)
    counts = Counter(tokens)
    return round(-sum((c / total) * math.log2(c / total) for c in counts.values()), 3)


def _extract_pages_caps(pages_text: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    if not pages_text:
        return out
    try:
        tree = ast.parse(pages_text)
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
                        if isinstance(row, dict) and row.get("page_key"):
                            pk = str(row["page_key"]).lower()
                            out[pk] = {
                                "c2dm_hr_cap": int(row.get("c2dm_hr_cap") or 6),
                                "c2dm_day_cap": int(row.get("c2dm_day_cap") or 60),
                                "public_hr_cap": int(row.get("public_hr_cap") or 15),
                                "public_day_cap": int(row.get("public_day_cap") or 120),
                            }
    except Exception:
        pass
    return out


def _extract_spintax_pool(b16_text: str) -> list[str]:
    """Extract only public comment reply templates (_PUBLIC_SPINTAX_TEMPLATES), excluding DM #1 handshakes."""
    out: list[str] = []
    if not b16_text:
        return out
    try:
        tree = ast.parse(b16_text)
        for node in tree.body:
            name = None
            val_node = None
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                name = node.target.id
                val_node = node.value
            elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                val_node = node.value
            if name == "_PUBLIC_SPINTAX_TEMPLATES" and val_node is not None:
                data = ast.literal_eval(val_node)
                if isinstance(data, dict):
                    for rows in data.values():
                        if isinstance(rows, (list, tuple)):
                            out.extend(str(r) for r in rows if isinstance(r, str))
    except Exception:
        pass
    return out


def evaluate_stamos_meta_trust_safety(
    repo_root: Path = REPO_ROOT,
    *,
    block4_text: str | None = None,
    conversation_qa_text: str | None = None,
    block16_text: str | None = None,
    pages_registry_text: str | None = None,
    lab_registry: dict[str, Any] | None = None,
    public_reply_samples: list[str] | None = None,
    stamos_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    b4_txt = block4_text if block4_text is not None else read_text(repo_root / "apps" / "node-control" / "block4_comments.py", "")
    cqa_txt = conversation_qa_text if conversation_qa_text is not None else read_text(repo_root / "apps" / "node-control" / "conversation_qa.py", "")
    b16_txt = block16_text if block16_text is not None else read_text(repo_root / "apps" / "node-control" / "block16_official_api.py", "")
    pr_txt = pages_registry_text if pages_registry_text is not None else read_text(repo_root / "apps" / "node-control" / "pages_registry.py", "")
    reg = lab_registry if lab_registry is not None else read_json(repo_root / "plans" / "crazy_growth_lab_registry.json", {})
    ov = stamos_overrides or {}

    # 1. block4_comments.py real rate ceilings + pages_registry overrides
    b4_caps_documented = (
        "<= 6/hr, <= 60/day, kind='c2dm'" in b4_txt
        and "<= 15/hr, <= 120/day, kind='public_comment'" in b4_txt
        and "get_effective_page_limits_by_asset" in b4_txt
    )
    pub_hr = int(ov.get("public_hr_cap", 15 if b4_caps_documented else 999))
    pub_day = int(ov.get("public_day_cap", 120 if b4_caps_documented else 999))
    c2dm_hr = int(ov.get("c2dm_hr_cap", 6 if b4_caps_documented else 999))
    c2dm_day = int(ov.get("c2dm_day_cap", 60 if b4_caps_documented else 999))
    runtime_caps_ok = (
        b4_caps_documented
        and pub_hr <= MAX_PUBLIC_HR
        and pub_day <= MAX_PUBLIC_DAY
        and c2dm_hr <= MAX_C2DM_HR
        and c2dm_day <= MAX_C2DM_DAY
    )

    page_caps = _extract_pages_caps(pr_txt)
    registry_cap_overruns: dict[str, dict[str, int]] = {}
    for pk, caps in page_caps.items():
        if (
            caps["c2dm_hr_cap"] > MAX_C2DM_HR
            or caps["c2dm_day_cap"] > MAX_C2DM_DAY
            or caps["public_hr_cap"] > MAX_PUBLIC_HR
            or caps["public_day_cap"] > MAX_PUBLIC_DAY
        ):
            registry_cap_overruns[pk] = caps

    # 2. Zero URLs in public replies
    zero_url_linter_present = (
        "def lint_public_comment_reply" in b4_txt
        and "_PUBLIC_OBFUSCATED_URL_RE" in b4_txt
        and "forbid_urls=True" in b4_txt
    )
    spintax_pool = _extract_spintax_pool(b16_txt)
    samples = list(public_reply_samples) if public_reply_samples is not None else spintax_pool
    url_hits_in_replies = [s[:90] for s in samples if URL_IN_REPLY_RE.search(s or "")]
    zero_url_ok = zero_url_linter_present and len(url_hits_in_replies) == 0

    # 3. Banned engagement-bait (Comenta PRECIO / Comment LINK)
    bait_guard_present = (
        "_PUBLIC_DM_BAIT_RE" in b4_txt
        and "comenta" in b4_txt.lower()
        and "comment" in b4_txt.lower()
    )
    bait_hits_in_replies = [s[:90] for s in samples if ENGAGEMENT_BAIT_RE.search(s or "")]
    zero_bait_ok = bait_guard_present and len(bait_hits_in_replies) == 0

    # 4. Custom reply entropy & anti-duplication
    anti_repeat_present = (
        "def check_anti_repeat" in cqa_txt
        and "jaccard_threshold" in cqa_txt
        and "SequenceMatcher" in cqa_txt
    )
    entropy_bits = float(ov.get("reply_entropy_bits", shannon_token_entropy(samples)))
    unique_ratio = (len({s.strip().lower() for s in samples}) / len(samples)) if samples else 0.0
    if public_reply_samples is not None:
        entropy_ok = anti_repeat_present and entropy_bits >= 3.5 and unique_ratio >= 0.8
    else:
        entropy_ok = anti_repeat_present and (len(samples) == 0 or (entropy_bits >= 4.0 and unique_ratio >= 0.9))

    # 5. Page Risk Tiers separation (Tier-1 Protected Cash Cows vs Tier-2 Controlled Experiment Sandboxes)
    protected_personas = {str(p).lower() for p in (reg.get("protected_personas") or [])}
    slots = reg.get("slots") or {}
    tier_mix_breaches: list[str] = []
    for sname, s in slots.items():
        if isinstance(s, dict):
            pers = str(s.get("persona") or "").lower()
            if any(cow == pers or pers.startswith(cow + "_") for cow in TIER1_PROTECTED_CASH_COWS):
                tier_mix_breaches.append(f"{sname}:{pers}")
    for ov_item in ov.get("tier_mix_violations", []):
        tier_mix_breaches.append(str(ov_item))
    tier1_in_protected = all(cow in protected_personas for cow in TIER1_PROTECTED_CASH_COWS) if protected_personas else False
    risk_tiers_ok = (len(tier_mix_breaches) == 0) and (tier1_in_protected or not reg) and not bool(ov.get("risk_tier_violation", False))

    failing_items: list[dict[str, Any]] = []
    veto = False

    if not zero_url_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-STM-URL-IN-PUBLIC-REPLY",
                "severity": "CRITICAL",
                "owner": "Stamos",
                "detail": f"Public comment reply 0-URL invariant violated: linter={zero_url_linter_present}, hits={url_hits_in_replies[:3]}.",
            }
        )

    if not zero_bait_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-STM-ENGAGEMENT-BAIT",
                "severity": "CRITICAL",
                "owner": "Stamos",
                "detail": f"Banned engagement-bait (Comenta PRECIO / Comment LINK) detected or guard missing: guard={bait_guard_present}, hits={bait_hits_in_replies[:3]}.",
            }
        )

    if not risk_tiers_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-STM-RISK-TIER-MIX",
                "severity": "CRITICAL",
                "owner": "Stamos",
                "detail": f"Tier-1 Cash Cows vs Tier-2 Sandbox boundary violated: breaches={tier_mix_breaches}, tier1_protected={tier1_in_protected}.",
            }
        )

    if not runtime_caps_ok:
        veto = True
        failing_items.append(
            {
                "code": "VETO-STM-RATE-CAP-EXCEEDED",
                "severity": "CRITICAL",
                "owner": "Stamos",
                "detail": f"Block4 comment caps exceed safe ceiling: pub=({pub_hr}/h,{pub_day}/d) vs (15,120), c2dm=({c2dm_hr}/h,{c2dm_day}/d) vs (6,60).",
            }
        )

    if registry_cap_overruns:
        failing_items.append(
            {
                "code": "STM_PAGES_REGISTRY_CAP_OVERRUN",
                "severity": "HIGH",
                "owner": "Stamos",
                "detail": f"pages_registry.py page overrides exceed Stamos 6/60/15/120 caps: {registry_cap_overruns}.",
            }
        )

    if not entropy_ok:
        failing_items.append(
            {
                "code": "STM_LOW_REPLY_ENTROPY_OR_DUPLICATION",
                "severity": "HIGH",
                "owner": "Stamos",
                "detail": f"Reply diversity check failed: anti_repeat={anti_repeat_present}, entropy_bits={entropy_bits}, unique_ratio={unique_ratio:.2f}.",
            }
        )

    if veto:
        score = 0.0
    else:
        score = 0.0
        if runtime_caps_ok:
            score += 25.0 if not registry_cap_overruns else 17.0
        if zero_url_ok:
            score += 20.0
        if zero_bait_ok:
            score += 20.0
        if entropy_ok:
            score += 20.0
        if risk_tiers_ok:
            score += 15.0

    score = clamp_score(score)
    status = "CRITICAL_VETO" if veto else ("PASS" if score >= 80.0 else ("WARN" if score >= 55.0 else "FAIL"))

    return build_gate_result(
        agent="Stamos",
        gate_id="gate_stamos_meta_trust_safety",
        weight=GATE_WEIGHTS["Stamos"],
        score=score,
        status=status,
        veto=veto,
        checks={
            "block4_caps_15_120_and_6_60_ok": runtime_caps_ok,
            "zero_registry_cap_overruns": len(registry_cap_overruns) == 0,
            "zero_url_in_public_replies_ok": zero_url_ok,
            "zero_engagement_bait_ok": zero_bait_ok,
            "reply_entropy_antiduplication_ok": entropy_ok,
            "page_risk_tiers_isolated_ok": risk_tiers_ok,
        },
        failing_items=failing_items,
        metrics={
            "public_hr_cap": pub_hr,
            "public_day_cap": pub_day,
            "c2dm_hr_cap": c2dm_hr,
            "c2dm_day_cap": c2dm_day,
            "registry_cap_overruns": registry_cap_overruns,
            "spintax_templates_checked": len(samples),
            "reply_entropy_bits": entropy_bits,
            "reply_unique_ratio": round(unique_ratio, 3),
            "tier1_cash_cows": list(TIER1_PROTECTED_CASH_COWS),
            "tier2_sandboxes": list(TIER2_SANDBOX_SLOTS),
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="HQ-4 Stamos Meta Platform Integrity Gate")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = evaluate_stamos_meta_trust_safety()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
