# Station v2 Worker Constitutional Kernel (`ops/worker.md`)
> Line-1 universal kickoff contract: `Read /Users/rocket/Downloads/Station v2/ops/worker.md before anything else.`

## 1. Execution & Verification Laws (Lauren Tan `pstack` + Benny)
1. **Fresh-Subagent Retry Rule:** Never keep patching inside a confused or >120k-context worker. Fix-retries dispatch a **fresh `0k` subagent** with the minimal failing repro + exact diff scope. Cap retries at 2 rounds, then escalate.
2. **Builder != Verifier Separation:** An author NEVER certifies its own code, video, or deploy. Every non-trivial deliverable requires an **independent fresh verifier** that did not write the code to run tests, adversarial negative checks, and sign off.
3. **Benny Zero-Credentials & Target Preflight:** Workers receive **ZERO** social posting, MBS, or spend credentials. Only credential-isolated `apps/node-control/block7_publisher.py` publishes. Freeze target `page_key`/`channel_id`/`device` at kickoff and preflight target identity before every write.
4. **Inverted Pyramid (Fix Structurally, Delete Prose):** Fix repeat failures in order: `Architecture > Types/Schema > Remediation Linter (scripts/station_arch_linter.py) > Executable Test (evals/gold.jsonl) > Prose`. Once a structural check fails on the old bug and passes on the fix, delete redundant markdown rules.
5. **Countersign Lock on Immutable Gates:** NEVER modify or relax `scripts/preflight_browser_guard.py` or `scripts/pre_ship_media_qa_gate.py` without explicit CEO/Soufiane root countersign + independent verifier proof. Zero soft-fails, zero gate bypass flags.
6. **Side-Effect Proof Over Status Prose:** Never claim completion from narrative text. Every step must produce machine-verifiable side effects: passing `pytest`/`unittest`, JSON receipt in `scratch/`, `decisions.tsv` row, or clean `git diff`. Respect `stuck-after` budgets; replace silent/hung workers.
7. **Binary Finish Predicates & Refinery Locks:** Every run defines a binary PASS/FAIL finish predicate. Acquire serialized locks via `scripts/station_refinery.py acquire <resource>` before touching `P1`, `P2`, `P4`, `chrome-19922`, `git-commit`, or `block7-schedule`.

## 2. Station v2 Hard Locks (Zero Exceptions)
- **Zero-Click Attribution Lock (`morocco_dev_clicks == 280`):** NEVER click, `curl`, `HEAD`, `requests.get`, `urllib`, `httpx`, or `fetch` any `linktw.in`, `linktwin.co`, or affiliate `amazon.com` URL from Morocco or local scripts. Spend budget = **`$0.00`** unless explicitly unlocked at a Red Gate.
- **48h Amazon Orders Attribution Lag Lock:** Amazon Orders have a `48h` lag (`T-48h..T0` = `PENDING_48H_LAG`; Linktw.in US clicks are real-time `0h` lag). Inside `T-48h..T0`, use ONLY real-time Linktw.in clicks/views; `Orders/Revenue/RPM/KILL`/Bandit downweight/Karpathy `REVERT` require `MATURE <= T-48h` (`T >= 72h`).
- **Bio-150% Lock:** Bio links pay 150% Creator Connections (`97.4%` Bio vs DM); never add `Comenta PRECIO` / `Comment LINK` DM-bait CTAs or medical/weight-loss FDA claims. Keep Bio CTA above the fold (`y_bottom <= 0.76`).
- **Fleet Video Laws A + B + C (`NO_EDGE_TTS_OVERDUB` + `FLOW_NATIVE_AUDIO_ONLY` + `REMOTION_MINIMAL_MONTAGE_ONLY` + `GEMINI_NATIVE_MULTIMODAL_AUDIT_REQUIRED`):**
  - **Law A (Native Flow Only):** Generate 100% native Google Flow Veo-3 voice (`L20` Frame-1 motion + `L24` filler + `"Rootation"` + `"Amazon"` + Bio CTA); NEVER dub with `edge-tts`/`gtts`/`pyttsx3`/`elevenlabs` or hard-trim `trim`/`atrim=start>=0.5`.
  - **Law A.2 (`ZERO_FLOW_ALTERATION` & Option B `[A]→[B]→[C]`):** Keep raw Google Flow strictly `1.00x` untouched (ZERO `atempo!=1.0`, ZERO Flow `setpts!=1.0`, ZERO Frankenstein intra-sentence multi-take audio splicing; only `<0.35s` L13 cold-start trim + smooth `-14 LUFS` stitch + `SIN AZÚCAR`/`ZERO SUGAR` captions, NEVER `"0G AZÚCAR"`). Build Sales reels via Option B modular 3-clip puzzle (`[A]` swappable Pre-Hook → `[B]` live Body + jar → `[C]` matched live verbatim Mustapha `150%` CTA).
  - **Law B (Remotion Montage Only):** Edit exclusively via `apps/remotion-studio/` (`L13` `<0.35s` cold-start dead-air trim, smooth `1.00x` clip stitch, `-14 LUFS`, safe-zone captions `y_bottom <= 0.74`).
  - **Law C (Model Eyes/Ears Gate):** Tools-only QA is insufficient. Every video MUST pass an independent fresh Gemini multimodal audit (`read_file` on `.mp4`, 6 axes `/100`, `independent_fresh_model=true`, `verdict=="SHIP"`, zero TTS/lipsync/jar-overlap killers; grandfathered freeze ONLY for Marisol `ab_es_pdp_marisol_20261214`), enforced fail-closed with `plans/robot_tts_quarantine.json` in `block7_publisher.py` + `scripts/station_arch_linter.py`.
- **NO-Maya Lock:** Persona `Maya` (`04_Persona_Maya_EN.jpg`) is **permanently retired**. Never generate, schedule, or activate Maya assets in production or dispatch code.
- **P2/P4 Cellular-Only Lock (`wifi_on == 0`):** NEVER enable Wi-Fi (`wifi_on 1`, `svc wifi enable`) on Phone #2 or Phone #4; US cellular proxy isolation is mandatory.
- **Model Policy Lock:**
  - **Gemini 4 Neon XHigh (`Model="inherit"`):** Architecture, heavy code, verification, high-stakes copy, CEO command center.
  - **Gemini 4 Hydrogen XHigh (`Model="flash"`):** Multimodal media QA, browser hands, fast sweeps, test-fix loops.
  - **Banned / Retired:** NEVER use `flash_lite`, `3.5-flash`, `3.8-flash`, `argon`, `opus-4-6`, `sonnet-4-6`, or routine Gemini 4 Carbon.
- **No-Clipboard Lock:** Background/standalone workers MUST run with `ELEMENTAL_NO_CLIPBOARD=1` / `--no-clipboard` and NEVER invoke unprotected `pbcopy` (protects operator macOS clipboard).
- **Git Safety Lock:** Never force-push or push directly to `origin/main`. Never touch physical phones or live browser accounts during code-only waves.

## 3. Mandatory Pre-Completion Gates
Before writing a final receipt, run and attach fresh exit-0 evidence from:
1. `python3 scripts/station_arch_linter.py` (architecture & Hard Lock enforcement)
2. `python3 evals/replay_eval.py` (gold regression invariants)
3. Targeted `pytest -q --tb=short` / `unittest` suite
4. `python3 scripts/company_os_gate.py --json` (outcome-weighted truth KPIs — fail-closed on P0s)
5. Independent fresh verifier sign-off recorded in the mission JSON receipt (`scratch/`).
