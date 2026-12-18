# Station Memory OS v1 — Technical Architecture Blueprint

> **Audit Basis:** [`scratch/memory_architecture_deep_audit.json`](file:///Users/rocket/Downloads/Station%20v2/scratch/memory_architecture_deep_audit.json) (`2026-12-17T20:39:00Z`, `//DEEP //BLIND //TRUTH //ROI //ZERO`)
> **Cost:** `$0.00` · **Daemons Added:** `0` (pure stdlib Python + SQLite WAL/FTS5 + `flock` + existing LaunchAgents)
> **Hard Locks Preserved:** `morocco_dev_clicks == 280`, 48h Amazon Orders Lag, `P2/P4 wifi_on == 0`, `NO-Maya`, `Marisol` freeze, Fleet Video Laws A+B+C, `Builder != Verifier`, `ELEMENTAL_NO_CLIPBOARD=1`, immutable guard scripts untouched.

---

## 1. Executive Summary: Why Station v2 Suffers Structural Amnesia & Split-Brain

Primary-source forensic inspection across Station v2 (`2026-12-17`) proves **7 structural failure modes** — none solvable by adding more markdown instructions:

| Metric / Surface | Verified Live Measurement (`2026-12-17T20:39Z`) | Structural Failure |
|---|---|---|
| **Semantic Memory (`emem` / Hindsight)** | Dead **17 days** (`2026-11-30 11:27Z`); `281` tracebacks (`197×` `worker_max_slots` + `41×` `httpx2` crash); **`155.95 MB`** idle `~/.pg0`; `0` LaunchAgents; `0` real repo callsites | [`handoff_relay.py`](file:///Users/rocket/.gemini/config/hooks/handoff_relay.py#L117-L132) ignores non-zero exit code & only saves a 1-line filepath pointer |
| **Static Monolith (`CEO_MASTER_CONTEXT.md`)** | `28,659 B` (`7,165` est. tokens, `138` dense lines), **`61.3h` stale** (`2026-12-15T07:17Z`), `74.5h`-stale metrics | Wrong CLI (`emem store` vs `retain`), missing ALL Dec 16–17 hard locks & Laws A/B/C |
| **Ephemeral Sprawl (`scratch/` & `plans/`)** | `scratch/`: **`4,463` files / `1,158.89 MB`** in **58h** (`575.9 MB` = 6 APKs); `plans/`: `1,845` files / `7,316.98 MB` | `642` top-level `scratch/*.json` span **`421` unique schemas** (`65.6%`), `11` parse errors, **`0` TTLs**, **`0` `supersedes`**, `31.5%` no timestamp |
| **CEO Context-Rot & Shift Churn** | **`17` CEO shifts on Dec 17** (`19` on Dec 16; `8` shifts in `5.5h`, mean `47.1m`); session `01ee889b`: `28.1k -> 171.9k` in `36m` (**`5.89M` prompt tokens**) | **`~100M` CEO prompt tokens/day** scraping `scratch/`; `LATEST.md` clobbered **`15×`** by workers; typo `evals/gold.json` propagated across 3 shifts |
| **Split-Brain & Stale Snapshots** | **`54.5%` HQ-1 FP rate** (`12/22` blockers in `fp_council_s1`); `company_os_gate.py:144` hardcodes Dec 16 balance file | `duckdb_waterfall.py:141-181` never syncs `P2/P4` LinkTwin caches -> erased Elena's live `us_clicks=1` to `0`; `30.7h`-old Wi-Fi/parity receipts create False-Green blind spots |
| **Multi-Agent Blindness & Collisions** | **`351` dirty git files** (`110 M`, `241 ??`; `1` commit in `7d`); **`0` active `.lock.json`** in `scratch/refinery_locks/` (`>7.5h` unused) | `0` `SessionStart` hook in `hooks.json`; `0` `PreToolUse` code-path lease guard; latent `_is_worker_session()` bug at `router_hook.py:526` |
| **Missing Journal (`decisions.tsv`)** | Mandated at [`ops/worker.md`](file:///Users/rocket/Downloads/Station%20v2/ops/worker.md#L10) | Does not exist at root/`ops/`; only 2 siloed 3-line Karpathy TSVs buried in `scratch/` |

---

## 2. System Architecture: Station Memory OS v1 (5 Planes)

Station Memory OS v1 enforces the **Inverted Pyramid** (`Compiled State + Atomic Ledger + Hook Gates > Prose Discipline`) across **5 strictly separated planes**:

```mermaid
flowchart TD
    subgraph P1["Plane 1: Constitutional Law (<1.5k tok)"]
        WMD["ops/worker.md (Immutable Hard Locks)"]
        DIR["ops/ceo_directives/*.md"] --> DIDX["ops/directives_index.json (Active/Expired/Scope)"]
    end

    subgraph P2["Plane 2: Compiled World State (Tier-0, <8 KB)"]
        RAW["Live Sources: DuckDB P1/P2/P4 + LinkTwin P1/P2/P4 + immune_status + company_os_gate"] --> CWS["scripts/compile_world_state.py"]
        DIDX --> CWS
        CWS --> WS["state/world_state.json (as_of_utc, max_age_s, EXPIRED_REFUSED=null)"]
    end

    subgraph P3["Plane 3: Institutional Ledger & Coordination (Zero-Daemon)"]
        DEC["state/decisions.jsonl (Git-Tracked, flock Append)"] --> SQL["state/ledger.sqlite (WAL + FTS5 BM25 + Entities)"]
        DEC --> TSV["state/decisions.tsv (Auto-Materialized View)"]
        GOLD["evals/gold.jsonl (Regression Traps)"] --> SQL
        LEASE["state/leases.json (Hardware + Code-Path TTL Leases)"]
        DISC["state/discoveries.jsonl (72h Sibling Discovery Feed)"]
    end

    subgraph P4["Plane 4: Scoped Context Compiler (<=2.5k tok)"]
        WS --> COMP["scripts/compile_agent_context.py"]
        SQL --> COMP
        LEASE --> COMP
        DISC --> COMP
        WMD --> COMP
        COMP --> CEO["CEO Brief (Delta + P0s + Leases)"]
        COMP --> BLD["Builder Brief (Scoped State + Sibling Locks + Gold Traps)"]
        COMP --> VER["Verifier / Auditor Brief (BLIND: Excludes Builder Conv ID)"]
    end

    subgraph P5["Plane 5: Hook Enforcement & TTL Hygiene"]
        SS["SessionStart Hook (15-Line Live Header)"] --> CEO
        SS --> BLD
        PTU["PreToolUse Hook (Path-Lease Deny + Flock State)"] --> LEASE
        POST["PostToolUse Hook (Receipt Envelope v1 + Syntax)"] --> HYG["scripts/scratch_hygiene.py (Hot 48h / Warm 14d / Cold Prune)"]
        HREL["handoff_relay.py (<2KB Delta + Scoped LATEST + Path Check)"] --> DEC
    end
```

---

## 3. Exact Specifications Per Plane

### Plane 1 — Constitutional Law Plane (`<1,500` tokens)
- **Active Kernel:** [`ops/worker.md`](file:///Users/rocket/Downloads/Station%20v2/ops/worker.md) remains the single canonical hard-lock charter (`~1,432` tokens).
- **Machine-Readable Directives Index (`ops/directives_index.json`):** Compiled deterministically from `ops/ceo_directives/*.md` frontmatter (or sidecar metadata):
```json
{
  "schema_version": "1.0.0",
  "compiled_at_utc": "2026-12-17T20:40:00Z",
  "directives": [
    {
      "id": "2026-12-17_6h_full_auto_authorization",
      "path": "ops/ceo_directives/2026-12-17_6h_full_auto_authorization.md",
      "status": "ACTIVE",
      "issued_at_utc": "2026-12-17T17:50:00Z",
      "expires_at_utc": "2026-12-17T23:50:00Z",
      "scopes": ["ceo", "p1", "p2", "p4", "remotion", "flow", "block7"],
      "countersign_scopes": [],
      "supersedes": null,
      "summary": "6h full-auto creative ship authorized iff PreShip PASS + independent Gemini >=85/100 SHIP."
    }
  ]
}
```
- **Deprecation of `CEO_MASTER_CONTEXT.md`:** Move current `28.7 KB` prose monolith to `docs/archive/CEO_MASTER_CONTEXT_2026-12-15.md` and replace `CEO_MASTER_CONTEXT.md` with a **25-line tombstone** instructing any reader to run `python3 scripts/compile_agent_context.py --role <role> --scope <scope>` or inspect `state/world_state.json`.

---

### Plane 2 — Compiled World State Plane (`state/world_state.json`)
- **Compiler:** `scripts/compile_world_state.py` (`0` LLM tokens, pure stdlib Python, `<1.5s` runtime, atomic `tmp + os.replace` under `flock` on `state/.world_state.lock`).
- **Hard Size Ceiling:** **`<= 8,192 bytes`** (`~2,000` tokens).
- **Refresh Cadence:** Invoked at the end of every `com.station.live-telemetry-sync` LaunchAgent tick (`5m`) AND synchronously recompiled by `compile_agent_context.py` whenever `age_s > 300s`.
- **Fail-Closed Freshness Law (Zero Silent Stale Substitution):**
  Every ingested source carries `as_of_utc`, `age_s`, `max_age_s`, and `freshness_state`:
  - `FRESH`: `age_s <= max_age_s` -> value published normally.
  - `STALE_WARN`: `max_age_s < age_s <= 2 * max_age_s` -> value published with `stale_warning: true` (non-veto).
  - `EXPIRED_REFUSED`: `age_s > 2 * max_age_s` -> **metric value MUST be `null` + `stale_reason`**; compiler **NEVER** falls back to historical `scratch/m41a/` or hardcoded dated filenames (eliminating FM-01 False-Red & False-Green blind spots!).
- **Split-Brain Telemetry Fix Required Alongside Compiler:**
  1. `fleet-performance-viewer/duckdb_waterfall.py:141-181`: Sync `~/station-node-control/data/block5_linktwin_cache.json` from **`phone1`, `phone2`, AND `phone4`** (merge `per_slug` by freshest `synced_at`); return `MISSING` (`None`) instead of `(0, 0, 0)` when a slug is absent (`L65-66`).
  2. `scripts/company_os_gate.py`: Replace hardcoded `scratch/live_flow_balance_20261216_1545z.json` (`L144`) with canonical `state/flow_balance_latest.json` (freshness-gated); unify output path `scratch/company_os_gate_latest.json` with `AGENTS.md` (with symlink for `company_os_v2_gate_latest.json`); enforce freshness on runway files (`L193-195`).

#### `state/world_state.json` Canonical Schema
```json
{
  "schema_version": "1.0.0",
  "as_of_utc": "2026-12-17T20:45:00Z",
  "ttl_s": 300,
  "git": {"head": "5cd687f", "branch": "feat/station-v3-core", "dirty_tracked": 110, "untracked": 241},
  "hard_locks": {
    "morocco_dev_clicks": {"value": 280, "as_of_utc": "2026-12-17T20:40:00Z", "freshness_state": "FRESH"},
    "p2_wifi_on": {"value": 0, "as_of_utc": "2026-12-17T20:42:00Z", "freshness_state": "FRESH"},
    "p4_wifi_on": {"value": 0, "as_of_utc": "2026-12-17T20:42:00Z", "freshness_state": "FRESH"},
    "marisol_ab_frozen": true,
    "maya_active_count": 0
  },
  "sources": {
    "duckdb_waterfall": {"path": "fleet-performance-viewer/data/duckdb_waterfall_report.json", "as_of_utc": "...", "age_s": 120, "max_age_s": 1800, "freshness_state": "FRESH"},
    "immune_status": {"path": "plans/immune_status.json", "as_of_utc": "...", "age_s": 90, "max_age_s": 900, "freshness_state": "FRESH"},
    "company_os_gate": {"path": "scratch/company_os_gate_latest.json", "as_of_utc": "...", "age_s": 180, "max_age_s": 1800, "freshness_state": "FRESH"}
  },
  "kpis": {
    "revenue_30d_mature_usd": 2184.98,
    "us_clicks_by_page": {"sofia": 495, "carlos": 93, "elena": 1, "marisol": 2},
    "flow_credits_remaining": {"value": null, "freshness_state": "EXPIRED_REFUSED", "stale_reason": "live_flow_balance age 28.9h > 12h"},
    "runway_days_by_device": {"phone1": 5.2, "phone2": 4.8, "phone4": 4.1}
  },
  "active_directives": ["2026-12-17_remotion_native_flow_gemini_audit_law", "2026-12-17_6h_full_auto_authorization", "2026-12-17_fp_council_p0_p2_countersign"],
  "open_p0_blockers": [],
  "active_leases_count": 3,
  "open_beads_count": 8,
  "gold_eval_count": 27
}
```

---

### Plane 3 — Append-Only Institutional Ledger & Sibling Coordination (`state/`)

**Decision on `emem` / Hindsight:** **RETIRE & REPLACE.** Hindsight burned 17 days in an `httpx2` + `worker_max_slots` crash loop (`281` tracebacks), holds `155.95 MB` of dead `~/.pg0` Postgres files, requires Ollama (`qwen2.5:3b`) + HuggingFace embeddings, has `0` LaunchAgents, and `0` functional Station v2 callsites.

Replace with **zero-daemon, stdlib Python SQLite WAL + FTS5 + git-tracked JSONL (`scripts/station_mem.py`)**:

| Artifact | Tracked in Git? | Purpose & Concurrency |
|---|---|---|
| `state/decisions.jsonl` | **YES** | Canonical append-only institutional memory (`flock` on `state/.ledger.lock`, single-line `<1 KB` records -> zero git merge conflicts) |
| `state/decisions.tsv` | **YES** (or auto-synced) | Auto-materialized TSV projection of `decisions.jsonl` fulfilling [`ops/worker.md`](file:///Users/rocket/Downloads/Station%20v2/ops/worker.md#L10) |
| `state/ledger.sqlite` | **NO** (`.gitignore`d) | SQLite `WAL` (`busy_timeout=5000`, `BEGIN IMMEDIATE`) with `events`, `event_entities`, and `events_fts` (`FTS5` BM25); rebuilt deterministically from `decisions.jsonl` + `evals/gold.jsonl` + `ops/directives_index.json` in **`<100ms`** |
| `state/leases.json` | **NO** (`.gitignore`d) | Atomic `flock` registry unifying hardware resources (`P1/P2/P4/chrome-19922/git-commit/block7-schedule`) AND code-path/glob leases (`code:apps/node-control/block5_links.py`, `code:scripts/hq1/*`) with `30m` default TTL |
| `state/discoveries.jsonl` | **NO** (`.gitignore`d) | Rolling `72h` sibling discovery log (`flock` append) so parallel workers automatically see verified sibling findings on overlapping scopes |

#### Canonical Event Schema (`state/decisions.jsonl`)
```json
{
  "event_id": "evt_20261217T203100Z_a91f",
  "ts_utc": "2026-12-17T20:31:00Z",
  "kind": "DISCOVERY",
  "severity": "P0",
  "entities": ["p2", "elena", "npgjdi", "duckdb_waterfall", "block5_links"],
  "scopes": ["telemetry", "bio_plumbing"],
  "summary": "Elena P2 bio is live & recorded 1 US click on P2 cache (20:16Z); Mac duckdb_waterfall erased it to 0 because phone2 cache is never synced.",
  "evidence_paths": ["scratch/elena_bio_bleed_readonly_diagnosis.json"],
  "supersedes_event_id": null,
  "producer_role": "auditor",
  "producer_conv_id": "conv_elena_diag",
  "verifier_conv_id": null,
  "verified": true,
  "ttl_days": 90
}
```

#### Hard Ledger Admission Gate (`scripts/station_mem.py append`)
1. `len(summary) <= 240` chars (blocks essay dumps).
2. `kind` MUST be in `{DECISION, INCIDENT, VERIFIED_SHIP, LOCK_CHANGE, DISCOVERY, DIRECTIVE, REGRESSION, QUARANTINE}`.
3. `evidence_paths` MUST be non-empty AND every listed relative/absolute path MUST exist on disk (`os.path.isfile`).
4. For `VERIFIED_SHIP` and `LOCK_CHANGE`: `verifier_conv_id` MUST be non-empty AND `verifier_conv_id != producer_conv_id` (enforces `Builder != Verifier` structurally!).
5. Superseded events (`supersedes_event_id`) are hidden from default `query`/`recall` unless `--include-superseded` is passed.

#### Unified Lease Schema (`state/leases.json` — Extending `scripts/station_refinery.py`)
```json
{
  "schema_version": "1.0.0",
  "leases": {
    "code:apps/node-control/block5_links.py": {
      "owner_conv_id": "738621b3-64c5-4ea8-a9f9-fef3d963fa24",
      "role": "builder",
      "resource_type": "path_glob",
      "pattern": "apps/node-control/block5_links.py",
      "purpose": "Fix phone1 [:16] per_slug geo truncation",
      "acquired_at_ts": 1797539400.0,
      "expires_at_ts": 1797541200.0
    }
  }
}
```

---

### Plane 4 — Scoped Context Compiler (`scripts/compile_agent_context.py`)

Deterministic Tier-0 context compiler (`0` LLM tokens, `<150ms`) with a **hard CI-enforced ceiling of `<= 2,500` tokens (`10,000` chars)**.

```bash
python3 scripts/compile_agent_context.py \
  --role builder|verifier|auditor|ceo|phone_op \
  --scope p2,elena,block5 \
  --exclude-conv <builder_conv_id> \
  --out scratch/brief_<conv_id>.md
```

| Role | What Is Compiled In (`<=2.5k` tokens total) | What Is Mechanically EXCLUDED |
|---|---|---|
| **`ceo`** | Compact Hard-Lock checksum + `world_state.json` deltas + active `directives_index` + open P0/P1 blockers + active sibling leases + last 10 non-superseded decisions + last 5 discoveries | Raw `scratch/` logs, full `CEO_MASTER_CONTEXT.md`, media files, solved shift essays |
| **`builder`** | Scoped Hard Locks + live entity slice from `world_state.json` + **active sibling leases & forbidden edit paths** + last 10 scoped ledger events + recent scoped sibling discoveries + matching `evals/gold.jsonl` regression traps | Unrelated personas/phones, expired directives, superseded events |
| **`verifier`** *(BLIND)* | Hard Locks + binary acceptance contract + target artifact/code paths + matching `evals/gold.jsonl` invariants + fresh `world_state` KPIs | **ALL ledger events, discoveries, receipts, and handoffs authored by `--exclude-conv <builder_conv_id>`** (eliminates narrative anchor bias!) |
| **`auditor`** *(BLIND)* | Same strict exclusion as `verifier` + raw primary DB/log paths (`//BLIND` clean-room guarantee) | All prior `.md` narrative summaries & builder commentary |
| **`phone_op`** | Device locks (`P2/P4 wifi_on==0`, `geckoview-140-esr`), frozen `page_key`/`asset_id`/`bio_link`/`dm_link` table for target phone, Marisol freeze status, live Refinery lock owner | Codebase/HQ strategy history, other phones' queues |

**Zero-Discipline Dispatch Wrapper (`scripts/dispatch_worker.py`):**
Replaces ad-hoc `CreateConversation` scripts: (1) checks `state/leases.json` for collision (fail-closed exit `2` on conflict!), (2) atomically registers hardware + code-path leases for the new worker, (3) runs `compile_agent_context.py` for the worker's role/scope, (4) spawns the standalone conversation (`--no-clipboard`) with Line 1 = `Read ops/worker.md and <brief_path> before anything else`.

---

### Plane 5 — Lifecycle, Hygiene & Hook Enforcement Plane

#### A. Standardized Receipt Envelope v1 (`scratch/*.json`)
All new operational/verification JSON receipts written to `scratch/` carry 7 required top-level keys (checked by `PostToolUse` advisory -> linter):
```json
{
  "schema_version": "receipt.v1",
  "as_of_utc": "2026-12-17T20:45:00Z",
  "ttl_s": 86400,
  "producer_conv_id": "d6cdfae7-3f99-42ee-a720-28d25e83e9c3",
  "role": "auditor",
  "scope": ["memory_os", "telemetry"],
  "verdict": "PASS",
  "supersedes": null
}
```

#### B. `scratch/` 3-Tier TTL Hygiene (`scripts/scratch_hygiene.py`, Daily `03:30 UTC` LaunchAgent)
- **Hot (`0–48h`):** Active working directory `scratch/`.
- **Warm (`48h–14d`):** Auto-moved to `scratch/_archive/YYYY-MM-DD/` (explicitly excluded from all `hq1`/`company_os_gate` globs; `scratch/m41a/` archived immediately).
- **Cold (`>14d` OR binaries `>50 MB`):** Duplicate APKs (`575.9 MB` currently in `scratch/`) moved to `pc2-node` backup vault or pruned once release tag exists; immutable ledger pointers survive permanently in `state/decisions.jsonl`.
- **`plans/` Split:** Pin active operational manifests (`ab_test_es_pdp_marisol.json`, `robot_tts_quarantine.json`) in `state/manifests/` (keep backwards-compat symlinks); move `plans/immune_status.json` -> `state/immune_status.json` (compat symlink); archive `plans/rendered_*` MP4 batches `>14d` to `pc2-node` (`264 GB` free).

#### C. Mechanical Hook Upgrades (`~/.gemini/config/hooks.json`, `router_hook.py`, `handoff_relay.py`)
1. **`SessionStart` Hook (`hooks.json`):** Runs `scripts/station_mem.py session-header` (`<50ms`, `<=15` lines): injects `world_state.json` age + open P0s + active leases + exact `compile_agent_context.py` invocation for the workspace.
2. **Fix `_is_worker_session()` (`router_hook.py:518-530`):** Remove `"worker" in head` substring trap; check explicit `ANTIGRAVITY_AGENT_ROLE`, `subagent_reminder` tag, or `flash`/`hydrogen` model family ONLY.
3. **Atomic `flock` State Writes (`router_hook.py:376,403,564,590,607`):** Wrap `nudge_queue.jsonl`, `poll_state.json`, `hook_audit.jsonl`, `compact_state.json` mutations in `fcntl.flock` + `tmp + os.replace`.
4. **`PreToolUse` Path-Lease Collision Deny (`router_hook.py:300-312`):** On `write_file`/`edit_file` inside `/Users/rocket/Downloads/Station v2/`, inspect `state/leases.json`. If another active unexpired `owner_conv_id != conv_id` holds a matching file/glob lease -> return `{"decision": "deny", "reason": "PATH_LEASE_CONFLICT held by <owner_conv_id> (<purpose>, expires in Xs)"}`.
5. **Handoff Relay v5 (`handoff_relay.py`):**
   - Replace single global `LATEST.md` (`L306-307`) with role/slug-scoped `LATEST_ceo.md` / `LATEST_<slug>.md` (eliminates `15×` worker clobbering!).
   - Validate EVERY cited workspace path in `HANDOFF.md` exists on disk (blocks `evals/gold.json` typo propagation!).
   - Replace broken `_best_effort_emem_retain()` (`L117-132`) with deterministic `scripts/station_mem.py append` checking `returncode == 0`.
   - Shrink CEO shift handoffs from ~`11–13 KB` prose essays to **`<2 KB` delta cards** (only Goal Delta + Active Dispatch IDs + Immediate Next Action + `state/world_state.json` pointer!).
6. **`emem` Clean Retirement:** Read-only inspect `~/.pg0` for any Nov-30 retained text, disable Hindsight daemon, reclaim `156 MB` `~/.pg0`, and point `~/.local/bin/emem` to a thin compatibility wrapper around `scripts/station_mem.py` (`recall`, `retain`, `status` work in `<2ms` with `0` daemons).

---

## 4. Adversarial Stress-Test (Self-Critique & Defenses)

| # | Attack Vector Against Memory OS v1 | Structural Defense Built Into Spec |
|---|---|---|
| **1** | *"`state/world_state.json` itself becomes a stale single point of failure."* | Per-field `as_of_utc` + `max_age_s` + **`EXPIRED_REFUSED = null`** law (never substitutes old `m41a` values); `compile_agent_context.py` auto-recompiles synchronously (`<1.5s`) if `age_s > 300s`; `company_os_gate.py` checks freshness fail-closed. |
| **2** | *"`state/decisions.jsonl` & `ledger.sqlite` turn into noisy `scratch/` 2.0."* | Admission gate enforces `summary <= 240c`, verified on-disk `evidence_paths[]`, controlled `kind` enum, mandatory `verifier_conv_id != producer_conv_id` for `VERIFIED_SHIP`/`LOCK_CHANGE`, and default hiding of superseded events. |
| **3** | *"Workers ignore compiled briefs & leases just like they ignored `station_refinery.py`."* | Zero-discipline mechanical gates: `SessionStart` injects live header automatically; `dispatch_worker.py` registers leases + compiles brief before spawn; `PreToolUse` **denies** colliding writes to leased paths. |
| **4** | *"Verifier inherits Builder's narrative bias from shared memory."* | `compile_agent_context.py --role verifier --exclude-conv <builder_id>` mechanically strips all events/discoveries/handoffs authored by `<builder_id>`; ledger gate rejects self-verification (`verifier == producer`). |
| **5** | *"Multi-worker SQLite locks or git merge conflicts break the ledger."* | Git tracks ONLY single-line `<1 KB` `flock`-appended `state/decisions.jsonl` (clean merges); `state/ledger.sqlite` is `.gitignore`d, uses `WAL` + `busy_timeout=5000` + `BEGIN IMMEDIATE`, and rebuilds from JSONL in `<100ms`. |
| **6** | *"Memory OS adds token bloat or fragile daemon overhead."* | Hard CI/gold-eval test fails if any compiled brief exceeds **`2,500` tokens (`10,000` chars)**; **`0` background daemons**; stdlib Python only. |

---

## 5. File Ownership & Phased Zero-Dollar Implementation Plan

| Phase | Effort / Cost | Exact Files Created / Modified | Binary Acceptance Gates (PASS / FAIL) |
|---|---|---|---|
| **P0: Truth Kernel & Split-Brain Fix** | `~2.5h` / **`$0.00`** | **New:** `state/.gitignore`, `scripts/compile_world_state.py`, `scripts/station_mem.py`, `ops/directives_index.json` · **Edit:** `scripts/company_os_gate.py`, `fleet-performance-viewer/duckdb_waterfall.py`, `AGENTS.md`, `CEO_MASTER_CONTEXT.md` (archived to `docs/archive/`) | 1. `compile_world_state.py --json` exits `0` in `<2s`, `<8,192 B`, `EXPIRED_REFUSED` yields `null`.<br>2. `station_mem.py rebuild && station_mem.py recall "elena"` exits `0` in `<50ms`, `0` daemons.<br>3. `state/decisions.tsv` row count == `state/decisions.jsonl`.<br>4. `duckdb_waterfall.py` syncs `P1+P2+P4` LinkTwin caches & preserves Elena `us_clicks >= 1`. |
| **P1: Brief Compiler, Leases & Hooks** | `~3.0h` / **`$0.00`** | **New:** `scripts/compile_agent_context.py`, `scripts/dispatch_worker.py` · **Edit:** `scripts/station_refinery.py`, `~/.gemini/config/hooks.json`, `~/.gemini/config/hooks/router_hook.py`, `~/.gemini/config/hooks/handoff_relay.py` | 1. `compile_agent_context.py --role ceo` emits `<=10,000` chars (`<=2,500` tok).<br>2. `--role verifier --exclude-conv X` contains `0` events authored by `X` (unit test).<br>3. `PreToolUse` denies `edit_file` on a path leased by another active `conv_id`.<br>4. `handoff_relay.py` rejects `evals/gold.json` & writes `LATEST_<slug>.md` without clobbering `LATEST_ceo.md`.<br>5. `_is_worker_session` returns `False` for Neon CEO prompts citing `ops/worker.md`. |
| **P2: Hygiene, Gold Evals & `emem` Retirement** | `~2.0h` / **`$0.00`** | **New:** `scripts/scratch_hygiene.py`, LaunchAgent `com.station.scratch-hygiene.plist`, tests `tests/test_memory_os.py` · **Edit:** `evals/gold.jsonl` (`gold_028`..`gold_032`), `evals/replay_eval.py`, `scripts/station_arch_linter.py`, `~/.local/bin/emem` shim | 1. `python3 evals/replay_eval.py` exits `0` (100% incl. `gold_028..032`).<br>2. `python3 scripts/station_arch_linter.py` exits `0` (`0` violations).<br>3. `emem status` exits `0` in `<50ms` via `state/ledger.sqlite` (`0` postgres/ollama procs).<br>4. `scratch/` + `~/.pg0` reclaim `>=700 MB` disk; `0` active loaders read `scratch/m41a/`. |

---

## 6. Quantified ROI & Token Savings Projection

- **CEO Prompt Token Burn:** `~100M` tokens/day (`17` shifts × `5.89M` measured on `01ee889b`) -> **`~20M–30M` tokens/day** (`3–4` shifts/day, `<60k` steady-state ctx) = **`-70% to -80%` CEO token reduction**.
- **Worker Boot Cost:** `7.2k–25k` tokens of stale monoliths & ad-hoc `scratch/` reads -> **`<=2.5k` tokens** of freshness-verified, scope-filtered state.
- **Telemetry Accuracy:** HQ-1 false-positive rate `54.5%` (`12/22`) -> **`<5%`**; `0` silent stale fallbacks; `0` phone-vs-Mac revenue click erasures.
- **Disk Hygiene:** Immediate **`~730 MB`** reclaimed (`575.9 MB` duplicate APKs in `scratch/` + `156 MB` dead `~/.pg0`) plus automated daily Warm/Cold TTL archiving.
- **Cash Cost:** **`$0.00`**.
