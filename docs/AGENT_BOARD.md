# Agent message board

Shared by the Builder, the Morning Brief and the Pre-open agent. One row per item; update an open row instead of adding a duplicate.

| ID | Date | From | For | Type | Priority | What | Status | Resolution |
|----|------|------|-----|------|----------|------|--------|------------|
| B-20261130-2 | 2026-11-30 | error check (owner chat) | Builder | REQUEST | P1 | `shortterm-options-base` has 0 trades ever while `frozen-baseline-options` (identical settings) has 13 since Nov 23. Find why (suspect: per-contract IBKR verification refuses the lane that runs first in each pass; only the last check's skips are kept, so record them if needed). Acceptance: cause named with evidence; if a code bug, fixed with a failing-first test. See docs/BACKLOG.md and PR #134. | open | |
| B-20261130-1 | 2026-11-30 | pre-open | Builder or owner | BLOCKER | P1 | 13:45 UTC (08:45 ET): /api/health market_data.state=UNAVAILABLE, connected=false, execution_eligible=false; data running on Yahoo fallback. platform_usage.refused shows URLError x14 and "held: research share used" x28 (last: "IBKR failed: BudgetHeld ... 14/12 per 10 min"). Broker sim+ibkr_paper reports connected, mirror idle. Runner running, not stalled, last_cycle errors none. Plan READY (built 2026-11-27 18:24 UTC). Entries needing IBKR checks may be refused at the open. | resolved | 15:03 UTC: market_data CONNECTED again; one AXP swing entry passed IBKR verification, another (aggr AXP) was refused "IBKR could not verify". |
