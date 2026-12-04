# v1 modules archived on the v2 branch

Moved here unchanged, with their tests, as v2 phase 1 strips the package to what v2 keeps (`docs/V2_PLAN.md`).
Nothing here is imported or tested by v2 (`pytest` runs `tests/` only). The full v1 platform stays runnable on
branch `v1` and on `main` until v2 replaces it.

| Date | Modules | What went with them |
|---|---|---|
| 2026-12-04 | `kronos_shadow`, `nottaken`, `exposure`, `weekly`, `swing_replay` | routes `/api/kronos`, `/api/not-taken`, `/api/exposure` (the dashboard already handled them missing); `OPTPLAT_KRONOS` and `Engine.maybe_kronos`. The `kronos_forecasts` table stays in the store so old data is readable. |
