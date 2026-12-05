# v2 plan (owner decision 2026-12-04)

The owner chose to rebuild the platform as v2: one data store, one engine that runs the same code in backtest, paper
and live, one fixed risk layer, and two or three published SPY/QQQ strategies that earn their way to real money on a
promotion ladder. Full blueprint: project doc `claude/BLUEPRINT-V2.md` (Projects tool), also the Claude doc
"Trading System Blueprint v2".

Paper only. Nothing here is evidence of an edge.

## What changes now

* **v1 is frozen from 2026-12-05 09:00 UTC** (`lane_control.V1_FREEZE_AT`, after the 72-hour test's verdict): every
  v1 lane, the main account and every lab lane stop opening trades. Open trades keep their exits. Market-data
  recording, the shadow book and the nightly intraday lab keep running.
* **`main` keeps v1** and takes only fixes that keep open trades exiting correctly and data recording healthy.
* **v1 is saved as branch `v1`** (d1a4608, a fixed snapshot: never commit to it). v2 work happens on the long-lived branch `v2`, through PRs named
  `agent/<yyyy-mm-dd>-v2-<topic>` into `v2`. Same CLAUDE.md hard rules. `v2` merges into `main` only when phase 5 passes.
* The 72-hour test's "PASS unlocks a $1,000 live path for `small-account-1k`" is superseded: real money now comes only
  through the v2 ladder (stage 3, the owner's written yes).

## Phases (each ends in a check anyone can run)

| # | Phase | Done when |
|---|---|---|
| 1 | Strip `v2` to the keep list (blueprint "Keep or delete"): archived modules and their tests move to `archive/v1/`, out of the package | `python -m pytest -q` green on `v2` with only kept and reshaped modules in `src/optplat/` |
| 2a | Underlying history from IBKR (free): 3-5 years of SPY/QQQ 1-minute bars into Parquet, `data/<dataset>/<symbol>/<yyyy>/<mm>/<dd>.parquet`, with the quality report | any minute since the start date loads; the gap report is clean |
| 2b | Option-quote history from a paid vendor | **waits for the owner** ("Later", 2026-12-04); CLAUDE.md "no paid data" stands until then |
| 3 | One engine: live loop and replay share one code path; tests that a feature cannot see the future | replaying a day twice gives identical decisions |
| 4 | Research: specs for opening-range breakout and noise-area momentum; signal tests on shares (phase 2a data); options tests once 2b exists | a pass/fail report per spec |
| 5 | Server and screens (US server is "Later" too: build for Docker, run on the Mac until the owner decides) | 10 clean sessions, restore test passes |
| 6 | Paper evidence on the ladder | the paper gate passes or the strategy is demoted |
| 7 | Live micro, owner's written yes only | 50 live trades with slippage inside the model |

Order of work: 1, 2a, 3, 4 (shares), then 5. Phase 2b, the server and live are owner decisions.

## Owner decisions (2026-12-04)

| Decision | Answer |
|---|---|
| Start v2 and pause v1 lanes | Yes |
| Pay for options history | Later |
| Pay for options history (2026-12-05, owner chat: "do what you think is best") | Yes: ThetaData Options Standard, bought by the owner; download code on `main` (project docs START-HERE, DATA-PLAN-2026-12-05) |
| Move to a US server | Later |
