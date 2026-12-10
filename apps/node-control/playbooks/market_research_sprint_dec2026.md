# Live Market Research Sprint Report (Dec 9, 2026 — Offline Freeze Execution)

> Executed 100% read-only / offline during the 72h freeze (`2026-12-09` -> `2026-12-12 20:42Z`). Zero live Sofia mutations; Phone #2 4G air-gap strictly respected.

---

## 1. Mission 1 — Internal Fleet Inbound Buyer Mining (Phone #1 `brave_transport.db`, Read-Only)
- **Scanned:** `471` total rows in `buyer_messages` -> **`223` strictly inbound** (`134` unique buyers) vs **`248` outbound (`52.7%`) excluded!**
- **Critical Discovery:** Previous `block9_live_objections.json` (`47.4%` `amazon_envio` + `44.6%` `azucar_ingredientes`) was heavily distorted by scanning our own `248` outbound replies + `brave_sends`.
- **True Unpolluted Inbound Signal (`223` inbound messages):**
  - `price_or_how_to_buy`: **85 (`38.1%`)** — *"Qué precio tiene"*, *"como consigo y el precio por favor"*
  - `dosage_timing`: **16 (`7.2%`)** — *"precio de las gomitas"*, *"cuánto vale / cómo se toma"*
  - `amazon_english_shipping`: **8 (`3.6%`)** — *"Disculpe solo en Amazon?, gracias.."*, *"Pidemelo en Amazon"*
  - `non_us_latam`: **7 (`3.1%`)** — Colombia / Argentina price inquiries (filtered cleanly by US handshake!)
  - `authenticity_trust`: **2 (`0.9%`)** — *"En donde lo puedo conseguir el original"*
  - `no_card_cash_store`: **1 (`0.4%`)** — *"Como puedo conseguir uno asi pero no tengo tarjeta"*
- **Note:** `3` rows stored as `direction='in'` contained our own page comment replies (`"¡Hola Rosa! Son 2 gomitas..."`) — future ingestion should tag own page replies as `direction='out'` strictly.

---

## 2. Mission 2 — Amazon Attribution (`maas`), BRB Stacking & Spanish Storefront (`/-/es/dp/`)
- **BRB + Creator Connections Stacking Fact:** You **cannot** double-dip ~10% Amazon Brand Referral Bonus (BRB) on the exact same click as a native Creator Connections link.
- **High-EV Strategic Unlock:**
  - Native **Creator Connections** = **24-hour** last-click window, **0%** BRB for the brand.
  - **Direct Amazon Attribution (`maas_adg_*`) Private Partner Deal** = **14-day** attribution window for Rocket + **~10% BRB referral-fee credit** for Rocket's friend (Rootation owner) + clean compatibility with localized Spanish US URLs (**`https://www.amazon.com/-/es/dp/B0GSP9ZCBF`**)!
- **Post-Freeze Action:** Test one tracked `amazon.com/-/es/dp/B0GSP9ZCBF` Attribution link on a fresh sub-slug at `T+72h` to measure Click->ATC lift vs the English `/dp/` listing (`15.3%` baseline).

---

## 3. Mission 3 — TikTok Shop US Dietary Supplements Compliance (2026 Verified)
- **Category Gate:** Invite-only via TikTok Shop Seller Center / Qualification Center (requires FDA registration + **ISO 17025** batch COA for potency, heavy metals & micro + **21 CFR Part 111 cGMP** third-party cert from NSF/UL/Eurofins/SGS).
- **Content Rules:** Strict ban on weight-loss / GLP-1 / blood-sugar medical claims; mandatory **US Geo-Toggle** enabled by affiliates on every supplement video/LIVE; typical supplement affiliate commission **`10%–30%+`**.
- **Channel Law:** NEVER send FB/IG Reels traffic to TikTok Shop US (breaks attribution). Keep **Amazon Attribution/Creator Connections for FB+IG**; keep **TikTok Shop US strictly for native TikTok Phone #3** once Rootation clears Seller Qualification.

---

## 4. Mission 4 — Next-Niche Market Reality Check (Phone #3 & Carlos Male 45+ Unlock)
Scored against our **5-Variable Fleet Filter** (`>=0.40%` comment-trigger polarity, `\$35–\$75` AOV via 2-pack/clinical blend, `>=20%` Creator Connections, zero medical-cure claims):

1. **#1 WINNER FOR PHONE #3 — Sugar-Free Magnesium Glycinate + L-Theanine Gummies (2-Pack `\$35–\$45`):**
   - *Real Market Proof:* Single bottles `\$20–\$26`, 2-packs **`\$35–\$45`** (Lunakai-tier benchmarks).
   - *Built-In Comment-Engine Polarity:* `"¿Por qué dejé el magnesio citrato (que da dolor de panza) y la melatonina que te deja groggy?"` + `"¿Lo tomas en la mañana o 30 min antes de dormir?"`
   - *Review Objections to Pre-Answer:* Sugar-alcohol sensitivity (`0g` sugar label zoom) + warm-weather clumping.
2. **#2 WINNER FOR CARLOS (`73.7K` Male 45+ Audience) — Men's 50+ CoQ10 + Omega-3 + Saw Palmetto Gummies (180ct / 2-Pack `\$28.50–\$45`):**
   - *Real Market Proof:* 60ct `\$17.50–\$24`, 180ct bulk packs `\$28.50–\$33` (2-pack `\$40–\$48`).
   - *Built-In Comment-Engine Polarity:* `"A los 50+ me harté de tragar 4 pastillas gigantes de aceite de pescado y CoQ10 en Costco"` — exact match for Carlos's Costco-receipt persona!
3. **#3 PREMIUM CLINICAL NICHE — UC-II Collagen (40mg) + Turmeric/Boswellia Mini-Capsules (`\$40–\$60`):**
   - *Critical Reality Check:* Real clinical UC-II (40mg undenatured Type II + ApresFlex/BioPerine) is **1 tiny daily capsule**, NOT a gummy (joint gummies use hydrolyzed collagen instead).
   - *Built-In Comment-Engine Polarity:* `"1 mini-cápsula al día vs 4 pastillas gigantes de glucosamina de la farmacia"` — high AOV (`\$40–\$60`), zero pill-size fatigue!
