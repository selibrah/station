# Station v2 Workspace Instructions (`.gemini/GEMINI.md`)

**MANDATORY FIRST READ:** Read `/Users/rocket/Downloads/Station v2/ops/worker.md` (`ops/worker.md`) before anything else.

This repo-local pointer intentionally replaces modifying global `~/.gemini/config/hooks.json` so Station v2 rules auto-load strictly inside this workspace without risking global `router_hook.py` or leaking into unrelated projects.

## Enforced Constitutional Rules (Summary — Full Spec in `ops/worker.md`)
- **Zero-Click Attribution Lock:** `morocco_dev_clicks == 280` (never fetch/click `linktw.in`, `linktwin.co`, or affiliate `amazon.com`).
- **48h Amazon Orders Attribution Lag Lock:** `T-48h..T0 = PENDING_48H_LAG`; zero premature KILL/downweight/REVERT before `MATURE <= T-48h` (`T >= 72h`).
- **Immutable Guards:** `scripts/preflight_browser_guard.py` and `scripts/pre_ship_media_qa_gate.py` are locked by `.git/hooks/pre-commit` unless `ROOT_COUNTERSIGN=1`.
- **Hardware, Persona & Clipboard Locks:** `P2/P4 wifi_on == 0`, `geckoview-140-esr` only, `0` Maya, `Marisol` frozen (`ab_es_pdp_marisol_20261214`), `ELEMENTAL_NO_CLIPBOARD=1` / `--no-clipboard`, NEVER push directly to `origin/main`.
- **Company OS Truth Gate:** `scripts/company_os_gate.py --json` -> `scratch/company_os_gate_latest.json` (replaces deprecated `scripts/run_all_hqs_boardroom.py`).
