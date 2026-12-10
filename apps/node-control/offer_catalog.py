#!/usr/bin/env python3
"""Decoupled Multi-SKU OfferCatalog for Station v2 Fleet Expansion (Post-Berberine / Phone #3 / Carlos).

Replaces scattered hardcoded Rootation/Berberine strings with a single validated catalog schema
so new offers (Phone #3 new SIM or Carlos male 45+ SKU) plug cleanly into block5_links,
block9_strategist, and closer playbooks without cloning code.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
CATALOG_OVERRIDE_FILE = APP_DIR / "data" / "offer_catalog.json"


@dataclass(frozen=True)
class OfferSpec:
    offer_id: str
    brand: str
    product_name: str
    asin: str
    status: str  # active | candidate_research | paused
    target_demographic: str
    target_aov_usd: float
    commission_pct: float
    proof_tokens: tuple[str, ...]
    primary_objections: tuple[str, ...]
    comment_trigger_patterns: tuple[str, ...]
    page_slugs: dict[str, str] = field(default_factory=dict)
    spanish_storefront_url: str = ""
    compliance_notes: str = "Zero medical-cure claims; wellness routine & label facts only."

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["proof_tokens"] = list(self.proof_tokens)
        d["primary_objections"] = list(self.primary_objections)
        d["comment_trigger_patterns"] = list(self.comment_trigger_patterns)
        return d


DEFAULT_OFFERS: dict[str, OfferSpec] = {
    "rootation_berberine_us": OfferSpec(
        offer_id="rootation_berberine_us",
        brand="Rootation",
        product_name="Rootation Berberine Gummies",
        asin="B0GSP9ZCBF",
        status="active",
        target_demographic="US Hispanic 45+ wellness (kitchen routine & Costco value)",
        target_aov_usd=44.78,
        commission_pct=20.0,
        proof_tokens=("0g azúcar", "Canela de Ceilán", "60 gomitas / 1 mes", "Amazon EE. UU. Prime"),
        primary_objections=("amazon_envio", "azucar_ingredientes", "no_credit_card", "authenticity_concern"),
        comment_trigger_patterns=(
            "Protective ritual rule: 'Nunca las tomes en ayunas...' (0.93% comment rate benchmark)",
            "Economic Costco receipt shock: '4 frascos en Costco vs 2 gomitas' (0.41% comment rate benchmark)",
        ),
        page_slugs={
            "sofia": "lpsneg",
            "sofia_ig": "bqwnqy",
            "carlos": "slgfhg",
            "lupita": "zrpgtq",
            "elena": "npgjdi",
            "hector": "cmgowu",
            "marisol": "eluxqf",
        },
        spanish_storefront_url="https://www.amazon.com/-/es/dp/B0GSP9ZCBF",
    ),
    "cluster_a_magnesium_sleep_us": OfferSpec(
        offer_id="cluster_a_magnesium_sleep_us",
        brand="TBD (Market Research Mission 1A)",
        product_name="Sugar-Free Magnesium Glycinate + L-Theanine Gummies/Drops",
        asin="TBD",
        status="candidate_research",
        target_demographic="US Hispanic 45+ evening rest & calm routine",
        target_aov_usd=42.0,
        commission_pct=20.0,
        proof_tokens=("0g azúcar", "Magnesio Glicinato + L-Teanina", "Sin melatonina pesada"),
        primary_objections=("morning_vs_night_timing", "amazon_envio", "azucar_ingredientes"),
        comment_trigger_patterns=(
            "Timing debate: '¿Lo tomas en la mañana o 30 min antes de dormir?'",
            "Pharmacy shelf shock: 'Por qué dejé el magnesio óxido barato de la farmacia'",
        ),
    ),
    "cluster_b_ucii_collagen_joints_us": OfferSpec(
        offer_id="cluster_b_ucii_collagen_joints_us",
        brand="TBD (Market Research Mission 1B)",
        product_name="UC-II Collagen + Turmeric/Boswellia Liquid or Gummies",
        asin="TBD",
        status="candidate_research",
        target_demographic="US Hispanic 45+ physical workers & active abuelos",
        target_aov_usd=48.0,
        commission_pct=20.0,
        proof_tokens=("Colágeno UC-II", "Cúrcuma + Boswellia", "Sin cápsulas gigantes"),
        primary_objections=("pill_size", "amazon_envio", "authenticity_concern"),
        comment_trigger_patterns=(
            "Costco/pharmacy comparison: '4 frascos en la farmacia vs 1 rutina diaria'",
            "Morning stiffness daily-life micro-moment (Hector humor style)",
        ),
    ),
    "cluster_d_mens_vitality_carlos_us": OfferSpec(
        offer_id="cluster_d_mens_vitality_carlos_us",
        brand="TBD (Market Research Mission 1D — Carlos Male 45+ Unlock)",
        product_name="45+ Men's Vitality (Saw Palmetto + Zinc or CoQ10 + Omega-3 Gummies)",
        asin="TBD",
        status="candidate_research",
        target_demographic="US Hispanic 45-60 men (Carlos Costco-receipt audience, 73.7K views)",
        target_aov_usd=46.0,
        commission_pct=20.0,
        proof_tokens=("0g azúcar", "Sin pastillas enormes", "Etiqueta clara Amazon EE. UU."),
        primary_objections=("amazon_envio", "azucar_ingredientes", "skepticism"),
        comment_trigger_patterns=(
            "Costco receipt male-45+ shock: 'Lo que un hombre de 50+ paga de más en la farmacia'",
            "Daily-life shift-worker energy routine (non-medical)",
        ),
    ),
}


def load_offer_catalog(override_file: Path | None = None) -> dict[str, dict[str, Any]]:
    catalog = {k: v.to_dict() for k, v in DEFAULT_OFFERS.items()}
    fp = override_file or CATALOG_OVERRIDE_FILE
    if fp.is_file():
        try:
            raw = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict):
                for oid, val in raw.items():
                    if isinstance(val, dict):
                        catalog[str(oid)] = val
        except Exception:
            pass
    return catalog


def get_offer_for_page(page_key: str, *, override_file: Path | None = None) -> dict[str, Any]:
    pk = str(page_key or "sofia").strip().lower()
    cat = load_offer_catalog(override_file)
    for spec in cat.values():
        slugs = spec.get("page_slugs") or {}
        if pk in slugs:
            return spec
    return cat["rootation_berberine_us"]


def score_candidate_offer(
    *,
    comment_rate_pct: float,
    aov_usd: float,
    commission_pct: float,
    rating: float,
    reviews: int,
    spanish_competition_pct: float,
    has_medical_cure_claims: bool = False,
) -> dict[str, Any]:
    """Deterministic 5-Variable Fleet Filter for Market Research Agents (0 LLM tokens)."""
    reasons: list[str] = []
    passed = True
    if has_medical_cure_claims:
        passed = False
        reasons.append("DISQUALIFIED: medical cure claims violate Meta/Amazon policy")
    if comment_rate_pct < 0.40:
        passed = False
        reasons.append(f"comment_rate_pct {comment_rate_pct:.2f}% < 0.40% floor")
    if not (35.0 <= aov_usd <= 75.0):
        passed = False
        reasons.append(f"aov_usd ${aov_usd:.2f} outside $35-$75 sweet spot")
    if commission_pct < 20.0:
        passed = False
        reasons.append(f"commission_pct {commission_pct:.1f}% < 20% Creator Connections floor")
    if rating < 4.3 or reviews < 500:
        passed = False
        reasons.append(f"social proof weak ({rating} stars / {reviews} reviews; need >=4.3 & >=500)")
    if spanish_competition_pct > 15.0:
        reasons.append(f"warning: crowded Spanish UGC ({spanish_competition_pct:.1f}%)")

    ev_index = round(
        (comment_rate_pct / 0.40)
        * (aov_usd / 44.78)
        * (commission_pct / 20.0)
        * max(0.5, 1.0 - (spanish_competition_pct / 100.0)),
        2,
    )
    return {"passed": passed, "ev_index": ev_index, "reasons": reasons}
