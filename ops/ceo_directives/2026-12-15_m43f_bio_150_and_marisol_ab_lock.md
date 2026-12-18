---
id: 2026-12-15_m43f_bio_150_and_marisol_ab_lock
issued_at_utc: 2026-12-15T18:20:00Z
expires_at_utc: null
scopes: [p1, p2, p4, bio_plumbing, hq1]
summary: Bio-150% funnel dominance (97.4% Bio vs 2.56% DM); non-frozen ES links route to Amazon /-/es/dp/B0GSP9ZCBF while Marisol ab_es_pdp_marisol_20261214 remains frozen (allow_url_flip=false).
---
# Directive: Bio-150% Spanish PDP Routing & Marisol A/B Freeze Lock

- **Source Evidence:** `plans/ab_test_es_pdp_marisol.json`, `plans/m43d_conversion_architecture_receipt.md`, `scratch/m43f_linktwin_upgrade_report.json`
- **Hard Locks:**
  1. Bio links pay 150% Creator Connections (`97.4%` Bio vs `2.56%` DM); never add `Comenta PRECIO` / `Comment LINK` DM-bait.
  2. Non-frozen ES traffic routes to `/dp/` localized Spanish PDP (`/-/es/dp/B0GSP9ZCBF`).
  3. Marisol (`ab_es_pdp_marisol_20261214`: `eluxqf` vs controls Elena `npgjdi` / Hector `cmgowu`) remains frozen (`allow_url_flip=false`) until statistical resolution.
