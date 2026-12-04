# Evolution log

One line per run. Columns: date, followed candidates, trading days of shadow book, hypotheses registered / resolved, best verified improvement over the frozen baseline.

| Date | Followed candidates | Shadow-book days | Hypotheses registered / resolved | Best verified improvement |
| --- | --- | --- | --- | --- |
| 2026-11-16 | 0 | 0 | 0 / 0 | none (plan adopted; export code written) |
| 2026-11-16 (run 2) | 0 | 0 | 0 / 0 | none (shadow book code built, not yet running on real data) |
| 2026-11-17 | 0 (no real data from cloud) | 0 | 0 / 0 | none (independent-observation counter added) |
| 2026-11-17 (run 2) | unknown (data repo not attached) | unknown | 0 / 0 | none (exit replay harness added) |
| 2026-11-18 | unknown (data repo not attachable) | unknown | 0 / 0 | none (IV percentile added to shadow book for E2) |
| 2026-11-19 | unknown (data repo not attached) | unknown | 2 / 0 (E6, C1 added to the plan; not runnable yet) | none (callout log built) |
| 2026-11-19 (run 2) | unknown (data repo not attached) | unknown | 0 / 0 | none (shadow book follows each strategy's top picks, for S1) |
| 2026-11-21 | unknown (data repo not attached) | unknown | 0 / 0 | none (days to earnings recorded in shadow book, for E4/E6) |
| 2026-11-21 (UX run) | unknown | unknown | 0 / 0 | none (dashboard Desk/Agents/nav redesign; display only) |
| 2026-11-22 | unknown (data repo not attached) | unknown | 0 / 0 | none (days since earnings and 5-day return recorded in shadow book, for E6) |
| 2026-11-23 | unknown (data repo not attached) | unknown | 0 / 0 | none (options-lane picks followed in shadow book, for S1) |
| 2026-11-24 | unknown | unknown | 0 / 0 (R1 registered 11-23, guard live) | none (market-regime guard on new entries) |
| 2026-11-24 (run 2) | unknown (data repo not attached) | unknown | 0 / 0 (R1 now runnable once data accrues) | none (regime reading recorded per shadow follow, for R1) |
| 2026-11-25 | unknown (data repo not attached) | unknown | 0 / 0 | none (entry replay harness for E1-E4, S1, R1 added) |
| 2026-11-26 | unknown (data repo not attached) | unknown | 0 / 0 | none (E6 entry-replay group added) |
| 2026-11-26 | 35 local shadow follows; 0 shadow points | not established | 0 / 0 | none (read-only IBKR data consumer; fills vetoed until verified BBO time) |
| 2026-11-26 (Claude) | unknown (data repo not attached) | unknown | 2 registered (SW1, ST1), 0 resolved | none |
| 2026-11-27 | unknown (data repo not attached) | unknown | 0 / 0 | none (scanner now records the regime reading per shadow follow, for R1) |
| 2026-11-28 | unknown (data repo not attached) | unknown | 0 / 0 | none (shadow points now store the underlying's 21 daily closes, so X6 can be replayed) |
| 2026-11-29 | unknown (data repo not attached) | unknown | 0 / 0 (X6 criteria written; replay built) | none (X6 exit-agent replay on recorded paths; waits for paths with closes) |
| 2026-11-30 | unknown (data repo not attached) | unknown | 0 / 0 (E5 criteria written; replay built) | none (E5 open-interest confirmation replay in entry_replay; waits for data) |
| 2026-12-03 (Builder) | unknown (no Mac access from the cloud run) | unknown | 0 / 0 | none (intraday lab now reads its whole stored history, up to 400 days, instead of the newest ~64 sessions) |
| 2026-12-04 (Builder) | unknown (no Mac access from the cloud run) | unknown | 0 / 0 | none (short-term and lab trades held past expiry now settle at intrinsic instead of staying open for ever) |
