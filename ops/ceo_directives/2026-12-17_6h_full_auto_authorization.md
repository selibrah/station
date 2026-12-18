# CEO 6-Hour Full-Auto Sovereign Creative Authorization (`2026-12-17 17:50Z -> 23:50Z`)

**Issued:** `2026-12-17T17:50Z` | **Authority:** Soufiane (Human CEO, via Pinned HQ #2 `Solo Leveling · Soufiane $100K HQ`)
**Target:** Pinned HQ #1 (`CEO Command Center`, `20ba87b2-38c8-4655-86ed-7b13668ac29c`) + Station v2 Fleet (`P1 / P2 / P4`)
**Window:** `~6 hours` (`2026-12-17 17:50 UTC` -> `2026-12-17 23:50 UTC`) — Soufiane is away with mobile text access ONLY (cannot watch videos).
**Status:** `ACTIVE — FULL AUTO (//AUTO)`

---

## 1. Delegated Creative Ship Authority (Zero Waiting on Human Video Watch)

During this 6-hour absence window, **Pinned HQ #1 (`CEO Command Center`)** is explicitly authorized to run **Full Auto (`//AUTO`)** across all **9 existing pages** (`P1 / P2 / P4`) — quarantining defective slots, polishing/re-rendering in `apps/remotion-studio/`, rolling clean replacement native Flow takes (from existing expiring `11,604 cr` balance only), auditing, and scheduling directly to MBS **WITHOUT blocking for Soufiane's manual video approval**, **IF AND ONLY IF** every single video passes the **Héctor Remotion V2 Gold Bar** (fail-closed):

1. **Law A — 100% Native Google Flow Audio (`NO_EDGE_TTS_OVERDUB`):**
   - Zero `edge-tts` / `gtts` / `pyttsx3` / `elevenlabs` or external AI voice/video swaps.
   - Zero hard audio trims (`trim/atrim >= 0.5s`); only `L13` dead-start silence trim (`<0.5s`) + `-14 LUFS`.
   - Complete spoken product & funnel cues clearly audible in native Flow voice (`"Rootation"` + `"Amazon"` + Bio CTA — never skipped/slurred).
2. **Law B — `apps/remotion-studio/` (`UniversalNativeReel`) Minimal Montage Only:**
   - Zero `broadcast_compositor.py` / `master_*.py` overdubbers.
   - Pure stroke+shadow text overlays (NO radial-gradient sticker divs that trip `FLOATING_2D_STICKER_OVERLAY`).
   - Hard safe-zone margins: `BIO_CTA y_bottom <= 0.74`, `x_right <= 0.80`; karaoke `jar_avoided = true` AND `x_right <= 0.81` including pill padding.
   - Zero B-roll jump-cut loops, zero setting mismatches (e.g., Apple MacBook keyboards), zero trailing dead air.
3. **Law C — Dual Independent Fail-Closed Gate (`Builder != Verifier`):**
   - **`PreShipMediaQAGate`:** **`PASS`** (`0` REJECT codes; NEVER relax or bypass `scripts/pre_ship_media_qa_gate.py`).
   - **Independent Fresh Gemini Multimodal Audit (`Model="flash"` / Gemini 4 Hydrogen XHigh calling `read_file` directly on `.mp4`):**
     - `independent_fresh_model == true`
     - **`total_score_100 >= 85`** (matching/beating Héctor Remotion V2's `85/100` benchmark)
     - **`audio_and_lipsync >= 21/25`**
     - **`verdict == "SHIP"`**
     - **`0` hard killers** (zero TTS, zero lip-desync, zero caption-over-jar, zero corrupted jar OCR, zero DM-bait, zero FDA medical/weight-loss claims).

**Auto-Reject Rule:** Any video scoring `< 85/100`, failing `PreShipMediaQAGate`, or returning `FIX_BEFORE_SHIP` / `KILL` MUST NOT ship — auto-quarantine and either:
- **0-credit Remotion polish** (e.g., Wave 5 Slot 2 `Ray` `90/100` — fix `1.50s` OCR frame -> re-verify -> `SHIP`), OR
- **Clean Google Flow native re-roll** (e.g., Wave 5 `Sofía` / `Lupita` + backfilling quarantined 48h slots) -> Remotion `UniversalNativeReel` -> dual gate -> `SHIP`.

---

## 2. Unchanged Hard Red Gates (NEVER Bypass Even in Full-Auto)

- **`$0.00` Cash Spend Lock:** Zero paid APIs, zero paid ads, zero subscriptions (only existing expiring Google Flow credit runway until Dec 29).
- **Zero-Click Attribution Lock (`morocco_dev_clicks == 280`):** Zero `curl`/`HEAD`/clicks/fetches on `linktw.in`, `linktwin.co`, or affiliate Amazon URLs.
- **48-Hour Amazon Orders Attribution Lag Lock:** Zero `KILL`/Bandit downweight/Karpathy `REVERT` on immature `<72h` order data.
- **Fleet & Persona Locks:** `9` existing pages ONLY (`0` new pages), `0` Maya, **`Marisol` strictly FROZEN** (`ab_es_pdp_marisol_20261214` — do NOT alter frozen A/B slots), `P2/P4 wifi_on == 0` always, `geckoview-140-esr` only, `ELEMENTAL_NO_CLIPBOARD=1` / `--no-clipboard`, NEVER push directly to `origin/main`, NEVER edit `scripts/preflight_browser_guard.py` or `scripts/pre_ship_media_qa_gate.py`.
- **Red-Gate Escalation Path:** Pause ONLY on genuine human-only Red Gates (2FA, CAPTCHA, expired login session, `>$0` spend, destructive delete, Hard Lock conflict) and message **Pinned HQ #2 (`0e23f8ea-9ccb-426d-b5e1-2e412f35d38f`)** with a 2-line text escalation so Soufiane can unblock from mobile.

---

## 3. Return-Home Executive Rollup (`~23:50Z`)

Write a concise machine-verifiable JSON rollup to `/Users/rocket/Downloads/Station v2/scratch/ceo_6h_full_auto_rollup_20261217.json` (and ping Pinned HQ #2 on major milestones or completion) containing:
- Total old slots quarantined vs preserved (`Marisol` freeze intact)
- Every new Remotion V2 video shipped (page, scheduled UTC, `PreShip` verdict, independent Gemini score `/100`, file path)
- Flow credits spent vs remaining (`11,604 cr` baseline)
- Any open Red Gate requiring Soufiane's 5-minute unblock on return.
