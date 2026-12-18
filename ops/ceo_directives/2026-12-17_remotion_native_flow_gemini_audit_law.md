# CEO Constitutional Directive — Google Flow Native Audio + Remotion Studio + Mandatory Gemini Model Eyes/Ears Gate

**Issued:** `2026-12-17T17:19Z` | **Authority:** Soufiane (Human CEO, Pinned HQ #2 `Solo Leveling · Soufiane $100K HQ`)
**Target:** Pinned HQ #1 (`CEO Command Center`) + Entire Station v2 Production Fleet (`P1 / P2 / P4`)
**Status:** `MANDATORY — EFFECTIVE IMMEDIATELY`

---

## 1. Immediate Execution Orders (Tonight `2026-12-17`)

1. **SHIP Remotion V2 on Phone #2 / Héctor (CEO APPROVED — `85/100` Independent Gemini Multimodal + `10/10` PreShip QA):**
   - Replace `P2_R3_HECTOR_LoncheraCooler_USFlag_ULTRA_1080p.mp4` (`70/100`) with:
     `/Users/rocket/Downloads/Station v2/plans/rendered_phone2_ultra_refill/P2_R3_HECTOR_LoncheraCooler_USFlag/P2_R3_HECTOR_LoncheraCooler_USFlag_REMOTION_V2_1080p.mp4`
   - Audit receipts: [`hector_r3_remotion_v2_gemini_audit.json`](file:///Users/rocket/Downloads/Station%20v2/scratch/hector_r3_remotion_v2_gemini_audit.json) (`85/100`, `SHIP`) + [`hector_r3_remotion_v2_preship_qa.json`](file:///Users/rocket/Downloads/Station%20v2/scratch/hector_r3_remotion_v2_preship_qa.json) (`10.0/10.0 PASS`).
2. **QUARANTINE & CANCEL ALL `edge-tts` ROBOT-DUB MASTERS (`7/7` in `outputs/vault_jan2027/`):**
   - Immediately cancel/hold from MBS schedules:
     - `SOFIA_ES_ROUTINE_HOOK_01_MASTER_1080p.mp4` (`P1 / sofia` — tonight `19:00 UTC`!)
     - `HECTOR_ES_BIO_HOOK_01_MASTER_1080p.mp4` (`P2 / hector` — tonight `21:30 UTC`!)
     - `DENISE_EN_BIO_HOOK_01_TAKE2_MASTER_1080p.mp4` (`P4 / denise` — `12-18 17:00 UTC`)
     - `ELENA_ES_BIO_HOOK_01_MASTER_1080p.mp4` (`P2 / elena` — `12-18 17:30 UTC`)
     - `GRACE_EN_BIO_HOOK_01_MASTER_1080p.mp4` (`P4 / grace` — `12-19 17:00 UTC`)
     - Plus quarantine `lupita_es_x4_bio_hook_01` and `ray_en_x4_bio_hook_01` `edge-tts` masters.

---

## 2. Permanent Fleet-Wide Laws (Zero Exceptions — Apply to ALL Videos)

### Law A — Google Flow ONLY + 100% Native Flow Audio (`NO_EDGE_TTS_OVERDUB`)
- Generate ALL AI video and voice **exclusively with Google Flow** (no other AI video/voice generators, zero `edge-tts`, zero `gtts`, zero robotic overdubs).
- **NEVER modify Google Flow video/voice** beyond:
  1. Trimming cold-start dead silence (`L13`),
  2. Stitching 2 clean clips (e.g. `Reuse Prompt` Flow clip or clean real physical jar B-roll),
  3. EBU R128 loudness normalization (`-14 LUFS`) + crisp safe-zone overlays/captions.
- Every Flow prompt MUST include complete spoken lines from the start (`L20` Frame-1 physical motion + `L21` pain-first hook + `L24` throwaway filler word + literal `"Rootation"` + `"Amazon"` + Bio CTA). If raw audio misses a required word, **fix/re-roll the Flow prompt** — NEVER robot-dub it!

### Law B — Remotion Studio (`apps/remotion-studio/`) as Standard Montage Engine + Speed Optimization Task
- Retire ad-hoc Pillow/FFmpeg hack scripts (`broadcast_compositor.py` / 261-line `master_*.py` overdubbers) in favor of **[`apps/remotion-studio/`](file:///Users/rocket/Downloads/Station%20v2/apps/remotion-studio)**.
- **Engineering Task for Team (Optimize Remotion Pipeline for Speed & Zero Bottlenecks):**
  1. Parameterize `apps/remotion-studio/` into a fast, data-driven single CLI (`--props-json <reel.json> --out <mp4>`) so ANY persona/video renders from 1 JSON config without rewriting TSX per reel.
  2. Fix the exact friction points hit during Hector V2 build:
     - Eliminate symlink copy overhead (serve local assets directly via Remotion HTTP media server or fast staging),
     - Lock pixel format (`yuv420p`) and PNG/JPEG frame strategy + optimal `--concurrency` for Apple Silicon so renders complete in seconds (not minutes),
     - Lock global safe-zone constants (`BIO_CTA y_bottom <= 0.74`, `x_right <= 0.80`; karaoke `jar_avoided = true` AND `x_right <= 0.81` with padding included — fixing Hector V2's minor `x~0.863` pill edge!),
     - Add reusable smart 4K B-roll crop + continuous slow-mo helper (zero MacBook keyboards, zero loop jump-cuts, zero pink-noise hiss).

### Law C — Mandatory Native Gemini Multimodal Model Audit (`Model Eyes & Ears` Gate — NOT Tools Only!)
- **Tools alone (`PreShipMediaQAGate` Whisper/OCR/FFprobe) get fooled (`10/10 PASS` on robotic `edge-tts`!).**
- **Mandatory Pre-Ship Rule for EVERY Video Across the Fleet (New AND Already-Queued):**
  - Before ANY video is approved/scheduled, an **independent fresh Gemini multimodal agent (`Model="flash"` / Gemini 4 Hydrogen XHigh — Builder != Verifier)** MUST call `read_file` directly on the final rendered `.mp4` and **actually WATCH the video and LISTEN to the audio as a multimodal model**, outputting a 6-axis `0–100` score + timeline flaws + binary `SHIP / FIX_BEFORE_SHIP / KILL` verdict JSON:
    1. `hook_0_3s_mute_first` (`/20`)
    2. `audio_and_lipsync` (`/25` — instant `KILL` on any robotic TTS / lip-desync!)
    3. `visual_realism_persona` (`/15` — instant flag on B-roll loop jump-cuts, MacBook/setting mismatches, warping)
    4. `product_jar_fidelity` (`/15` — `>=10s` jar visibility, zero caption-over-jar overlap)
    5. `captions_and_safe_zones` (`/10` — `y <= 0.76`, `x <= 0.82` including background pills)
    6. `sales_and_cta_compliance` (`/15` — pain-first `L21`, US cues `L19`, `"Amazon"` + Bio-150%, zero DM-bait, zero FDA claims)
  - **Retroactive Queue Sweep Required:** Audit EVERY currently queued video across `P1 / P2 / P4` (starting with tonight's `P1_M33_LUPITA_01_ULTRA_1080p.mp4` `22.3/100` and all remaining 48h slots, respecting `Marisol`'s active freeze `ab_es_pdp_marisol_20261214`). Zero videos with these defects may ship!

---

## 3. Codification Reminder
Update `ops/worker.md` and `AGENTS.md` (plus `scripts/station_arch_linter.py` / `evals/gold.jsonl` per the Inverted Pyramid rule) so `NO_EDGE_TTS_OVERDUB`, `REMOTION_MINIMAL_MONTAGE_ONLY`, and `GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED` are structurally enforced across every future session.
