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
| 1 | Strip `v2` to the keep list: archived modules and their tests move to `archive/v1/` (unchanged, out of the package), in the slice order below | `python -m pytest -q` green on `v2` with only kept and reshaped modules in `src/optplat/` |
| 2a | Underlying history from IBKR (free): 3-5 years of SPY/QQQ 1-minute bars into Parquet, `data/<dataset>/<symbol>/<yyyy>/<mm>/<dd>.parquet`, with the quality report | any minute since the start date loads; the gap report is clean |
| 2b | Option-quote history from a paid vendor | **waits for the owner** ("Later", 2026-12-04); CLAUDE.md "no paid data" stands until then |
| 3 | One engine: live loop and replay share one code path; tests that a feature cannot see the future | replaying a day twice gives identical decisions |
| 4 | Research: specs for opening-range breakout and noise-area momentum; signal tests on shares (phase 2a data); options tests once 2b exists | a pass/fail report per spec |
| 5 | Server and screens (US server is "Later" too: build for Docker, run on the Mac until the owner decides); alerts follow the rule below | 10 clean sessions, restore test passes; a no-trade session with a known, fixed cause renders HANDLED, not NEEDS YOU |
| 6 | Paper evidence on the ladder | the paper gate passes or the strategy is demoted |
| 7 | Live micro, owner's written yes only | 50 live trades with slippage inside the model |

Order of work: 1, 2a, 3, 4 (shares), then 5.

## Alerts rule (owner 2026-12-04, board B-20261204-7; acceptance for phase 5)

The system is automated, so the owner is not its debugger. Every alert has exactly one state:

* **NEEDS YOU**: only an owner-only decision (CLAUDE.md) or a host click, with the exact step.
* **HANDLED** (grey): an agent or the system owns it; says what happened, the cause if known, who acts, and when it is
  next checked.
* **RESOLVED**: the system confirmed the fix; the alert disappears.

Alerts never ask the owner to diagnose. One alert appears once on a page. Expected states (a frozen or paused lane, a
closed market, no signal) never raise an alert. Test: a no-trade session with a known, fixed cause renders HANDLED.

## Phase 1 slices (one PR into `v2` each; dependencies checked 2026-12-04)

Keep-list correction: `marketdata` (data provider interfaces) is core and stays; `fallback_data` and `liquidity` stay
until phase 2a replaces them.

- [x] **Slice 1** (2026-12-04): `kronos_shadow`, `nottaken`, `exposure`, `weekly`, `swing_replay` and their routes.
- [x] **Slice 2, research leaves** (2026-12-04, Nightly): `rotation`, `learning`, `entry_replay`, `exit_replay` and
  their routes; the Market and Research pages tolerate the missing routes. `export` stays for now: the Mac's launchd
  job (`deploy/export_push.sh`, `install_mac.sh`, `setup_export.sh`) runs it, so it is reshaped with deploy in phase 5
  (v2 data lives in the phase 2a Parquet store).
- [x] **Slice 3, the committee** (2026-12-05, Nightly): `committee`, `debate`, `decider`, `journal` (outcome scoring)
  and their routes. Entries go strategy -> size cap -> risk; `committee_mode` defaults to `off` and refuses `active`
  (fail closed). Dependencies found on the way: `signals` is imported by `context` and `scanner`, so it moves with
  slice 4; `agents` (rsi/sma used by `regime` and `swing`) and `exit_agent` (an exit option, off by default; removing
  it is an exit change) move with slice 5.
- [ ] **Slice 4, scanner and flow:** `scanner`, `tracker`, `callouts`, `shadow`, `universe`, `context`, `flow`, `gex`,
  `nextsession`, `signals`. Engine scan, flow and next-session hooks go with them; `strategy.py` stops importing `flow`.
- [ ] **Slice 5, v1 lanes:** `optionlanes`, `shortterm`, `swing`, `challenge`, `small_account`, `lane_hypotheses`,
  `account`, `postmortem`, `broker/mirror`, `agents` (its rsi/sma move to a kept module for `regime`), `exit_agent`. Then `alltrades`, `quietday`, `flatcheck` and `lab_lanes` are reshaped
  for the v2 ladder (phase 3). Phase 2b, the server and live are owner decisions.

## Owner decisions (2026-12-04)

| Decision | Answer |
|---|---|
| Start v2 and pause v1 lanes | Yes |
| Pay for options history | Later |
| Move to a US server | Later |
