---
id: 2026-12-18_mustapha_150_cta_and_jar_lock
issued_at_utc: 2026-12-18T06:30:00Z
expires_at_utc: null
scopes: [ceo, p1, p2, p4, remotion, block7, multimodal_audit, mustapha_150]
summary: Mustapha 150% Commission Lock enforced fail-closed in block7_publisher.py & station_arch_linter.py: >=10.0s product jar on screen + verbatim 'searching Rootation berberine gummies' / 'buscando Rootation berberine gummies' CTA (grandfathered ONLY for Marisol ab_es_pdp_marisol_20261214).
---
# Directive: Mustapha 150% Commission CTA & Jar Visibility Lock (`G-01`)

- **Source Evidence:** `plans/mission9a_discord_shop_button_intel.json` (`#commission-structure` Nov 4 & Nov 8), `scratch/mustapha_150_fleet_audit_20261218.json`
- **Hard Locks (60% Commission Penalty Prevention):**
  1. Show the Rootation jar on screen for at least **`10.0` seconds** (`jar_visible_total_sec >= 10.0`).
  2. Speak the verbatim Amazon search phrase:
     - EN: `"You can find it on Amazon by searching Rootation berberine gummies"`
     - ES: `"Lo encuentras en Amazon buscando Rootation berberine gummies"`
  3. Enforced fail-closed inside `apps/node-control/block7_publisher.py` (`check_gemini_native_multimodal_audit -> check_mustapha_150_lock`) and `scripts/station_arch_linter.py` (`MUSTAPHA_150_LOCK_REQUIRED`).
  4. Grandfathered freeze ONLY for Marisol (`ab_es_pdp_marisol_20261214` with matching Marisol filename).
