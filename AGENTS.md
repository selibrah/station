# Station v2 Agent Entry Contract (`AGENTS.md`)

**MANDATORY FIRST READ:** Read [`ops/worker.md`](ops/worker.md) (`/Users/rocket/Downloads/Station v2/ops/worker.md`) before anything else.

## Automatic Session Pointer
Every coding, QA, operations, or verification agent working inside `/Users/rocket/Downloads/Station v2` MUST follow the constitutional kernel in [`ops/worker.md`](ops/worker.md):

1. **Zero-Click Attribution Lock (`morocco_dev_clicks == 280`):** NEVER click, `curl`, `HEAD`, or fetch any `linktw.in`, `linktwin.co`, or affiliate `amazon.com` URL.
2. **48-Hour Amazon Orders Attribution Lag Lock:** Inside `T-48h..T0` (`PENDING_48H_LAG`), use ONLY real-time Linktw.in clicks/views. `Orders/Revenue/RPM/KILL`/Bandit downweight/Karpathy `REVERT` require `MATURE <= T-48h` (`T >= 72h`).
3. **Immutable Guard Scripts (Countersign Lock):** NEVER modify `scripts/preflight_browser_guard.py` or `scripts/pre_ship_media_qa_gate.py` without explicit `ROOT_COUNTERSIGN=1` and independent verifier proof.
4. **Hardware & Persona Locks:** `P2/P4 wifi_on == 0` always; `geckoview-140-esr` only; `0` Maya (`MAYA` permanently retired); `Marisol` frozen (`ab_es_pdp_marisol_20261214`); `ELEMENTAL_NO_CLIPBOARD=1` / `--no-clipboard` (zero `pbcopy`); NEVER push directly to `origin/main`.
5. **Source-of-Truth Gate:** Use `scripts/company_os_gate.py --json` (`scratch/company_os_gate_latest.json`) — NOT the deprecated 6-HQ boardroom wrapper.

## Mandatory Pre-Completion & Pre-Commit Gates
Installed automatically at `.git/hooks/pre-commit` (source: `scripts/git_hooks/pre-commit`):
- `python3 scripts/station_arch_linter.py` (0 violations)
- `uv run --offline --with pytest --with duckdb --with pyyaml pytest -q --tb=short tests/test_48h_attribution_lag_lock.py`
- `python3 evals/replay_eval.py`
- `python3 scripts/company_os_gate.py --json`
