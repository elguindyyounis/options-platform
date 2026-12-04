# v1 modules archived on the v2 branch

Moved here unchanged, with their tests, as v2 phase 1 strips the package to what v2 keeps (`docs/V2_PLAN.md`).
Nothing here is imported or tested by v2 (`pytest` runs `tests/` only). The full v1 platform stays runnable on
branch `v1` and on `main` until v2 replaces it.

| Date | Modules | What went with them |
|---|---|---|
| 2026-12-04 | `kronos_shadow`, `nottaken`, `exposure`, `weekly`, `swing_replay` | routes `/api/kronos`, `/api/not-taken`, `/api/exposure` (the dashboard already handled them missing); `OPTPLAT_KRONOS` and `Engine.maybe_kronos`. The `kronos_forecasts` table stays in the store so old data is readable. |
| 2026-12-04 | `rotation`, `learning`, `entry_replay`, `exit_replay` | routes `/api/rotation`, `/api/learning`, `/api/shadow/exits`, `/api/shadow/entries` (the Market and Research pages now show "archived" in their place); the rotation route test from `tests/test_tracker.py` (now `tests/test_rotation_route.py`). Three of these tests call the removed routes and fail if run against v2. |
| 2026-12-05 | `committee`, `debate`, `decider`, `journal` (outcome scoring and summary) | routes `/api/committee`, `/api/decider/compare`, `/api/journal/summary`; the engine's committee vote, decider shadow and weight learning; `Engine._flow_view`. `committee_mode` now defaults to `off`; `active` is refused (saved settings with it fall back to the safe defaults, entries off; `OPTPLAT_COMMITTEE=active` stops start-up). `read_moment` moved to `dataquality` (`signals` uses it). Moved tests: `test_committee`, `test_debate`, `test_decider`, `test_flowagent`, the outcome half of `test_journal`, and the committee test from `test_trades` (`test_trades_committee.py`). The decision journal (`/api/journal`) stays. |
