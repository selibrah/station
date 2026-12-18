---
id: 2026-12-16_dec16_29_ultra_capital_allocation
issued_at_utc: 2026-12-16T15:57:00Z
expires_at_utc: null
scopes: [ceo, flow, remotion]
summary: Authorizes Google AI Ultra 11,604 cr Dec 16-29 + 25,000 cr Dec 29 renewal pacing (<=3 submits/burst, >=120s cooldown, <=8/day, x4 Best-of-4 tournaments, 0 CAPTCHA bypass) and <12h Flow balance telemetry freshness.
---
# Directive: Dec 16-29 Google AI Ultra Capital Allocation & Pacing

- **Source Evidence:** `plans/dec16_29_11604cr_master_plan.md`, `plans/m54a_final_video_gen_architecture.md`
- **Hard Locks:**
  1. Spend budget = `$0.00` incremental cash; burn prepaid expiring Ultra credits cleanly (`<=3` submits/burst, `>=120s` cooldown, `<=8/day`, `0` CAPTCHA bypass).
  2. `state/flow_balance_latest.json` auto-refreshes via `scripts/flow_balance_hook.py`; any balance `>12h` stale MUST fail-closed to `EXPIRED_REFUSED=null` in `compile_world_state.py`.
