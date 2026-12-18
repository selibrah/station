# CEO_MASTER_CONTEXT.md — ARCHIVED (Station Memory OS v1 Redirect Tombstone)

> **Status:** **DEPRECATED & ARCHIVED** (`2026-12-17`) — Replaced by **Station Memory OS v1** (Zero-Daemon, `$0.00`).
> Do **NOT** read the stale Dec 15 monolith for live metrics, locks, or active fleet state.

## Canonical Live Sources of Truth (Read These Instead)
1. **Constitutional Hard Locks (Mandatory First Read):** [`ops/worker.md`](ops/worker.md) (`MA=280`, `48h` Amazon Orders lag, `P2/P4 wifi_on==0`, `NO-Maya`, `Marisol` freeze, Fleet Video Laws `A+B+C`, `Builder != Verifier`, `ELEMENTAL_NO_CLIPBOARD=1`).
2. **Tier-0 Compiled World State (`<8 KB`, `EXPIRED_REFUSED=null`):** [`state/world_state.json`](state/world_state.json)
   - Refresh anytime (`<2s`, `0` LLM tokens): `python3 scripts/compile_world_state.py --json`
3. **Active Signed CEO Directives Index:** [`ops/directives_index.json`](ops/directives_index.json)
   - Recompile from [`ops/ceo_directives/`](ops/ceo_directives/): `python3 scripts/compile_directives_index.py --json`
4. **Institutional Memory Ledger (SQLite WAL/FTS5, `<50ms`, `0` daemons):** [`state/decisions.jsonl`](state/decisions.jsonl) & [`state/decisions.tsv`](state/decisions.tsv)
   - Query: `python3 scripts/station_mem.py recall "<query>"`
   - Rebuild/verify: `python3 scripts/station_mem.py rebuild && python3 scripts/station_mem.py verify-ledger`
5. **Outcome-Weighted Truth Gate:** `python3 scripts/company_os_gate.py --json` -> [`scratch/company_os_gate_latest.json`](scratch/company_os_gate_latest.json)

## Historical Archive (Read-Only Reference Only)
- Archived Dec 15 snapshot preserved verbatim at: [`docs/archive/CEO_MASTER_CONTEXT.md`](docs/archive/CEO_MASTER_CONTEXT.md)
- Architecture Blueprint: [`ops/architecture/STATION_MEMORY_OS_BLUEPRINT.md`](ops/architecture/STATION_MEMORY_OS_BLUEPRINT.md)
